# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Received e-documents -> draft ERPNext purchase documents.

- e-Fatura (UBL TR Invoice) -> Purchase Invoice: supplier, bill no / date, one row per line.
  The item is the one whose "Item Supplier" part number is the line's seller item id, else the
  one the supplier's item name was matched to before (``supplier_item_names``); a line
  without such an item is a description line on the company's default expense account. Net
  line amounts become rates; a line's stated discounts show as the row's discount on the sender's
  price. Each line's Item Tax Template is the user's choice, else the one of its KDV rate. The
  taxes are the ones the e-Fatura states (``incoming_taxes``).
- e-İrsaliye (UBL TR Despatch Advice) -> Purchase Receipt: the lines the caller passes (item,
  received and rejected quantity), with the despatch number as the supplier's delivery note.

Both are drafts for the user to check and submit. Nothing is posted.
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate, nowdate

from trebelge import incoming_diib
from trebelge.bindings import record_for
from trebelge.incoming_taxes import differs, keep_stated_taxes, suggested_templates, taxes_from_ubl
from trebelge.tax_direction import purchase_tax_category
from trebelge.precision import amount_precision, unit_precision
from trebelge.supplier_item_names import as_kept, items_by_name

# Largest difference between the draft's grand total and the e-invoice's payable amount
# accepted without a warning.
TOTAL_TOLERANCE = 0.05


def purchase_invoice_from_ubl(
    ubl_invoice: str,
    company: str,
    supplier: str,
    items: dict[str, str | None] | None = None,
    templates: dict[str, str | None] | None = None,
    earlier: dict[str, frappe._dict] | None = None,
) -> Document:
    """Insert a draft Purchase Invoice for a received e-Fatura and return it.

    ``items``: UBL TR InvoiceLine -> Item as the user matched them; without it they are matched by code.
    ``templates``: UBL TR InvoiceLine -> Item Tax Template as the user chose them; a line without one
    gets the template of its KDV rate when the invoice has several rates.
    ``earlier``: UBL TR InvoiceLine -> the Purchase Receipt or Purchase Order row it bills
    (trebelge.earlier_documents); the invoice row is made against it, as ERPNext makes one.
    """
    from trebelge.incoming_sales_return import RETURN_TYPES

    inv = frappe.get_doc("UBL TR Invoice", ubl_invoice)
    if inv.invoicetypecode in RETURN_TYPES:
        frappe.throw(
            _("{0} bir iade faturası ({1}): alış faturası değil, satış iadesi olarak işlenir.").format(
                inv.id, inv.invoicetypecode
            )
        )
    lines = [frappe.get_doc("UBL TR InvoiceLine", row.invoiceline) for row in inv.invoicelinesummary]
    if not lines:
        frappe.throw(_("{0} faturasının satırları okunamamış.").format(inv.id))
    if items is None:
        items = _items_by_part_no(supplier, lines)
    # The supplier's tax category, else the company's purchase one (e-Belge Yönü Alış): ERPNext picks
    # the items' templates by it, as on any Purchase Invoice.
    tax_category = purchase_tax_category(company, supplier)
    taxes, templates = taxes_from_ubl(inv, lines, company, chosen=templates, items=items, tax_category=tax_category)

    # The ERPNext currency the received code is bound to; the code itself when none is.
    currency = record_for("UBL TR CurrencyCode", inv.documentcurrencycode) or inv.documentcurrencycode
    pi = frappe.new_doc("Purchase Invoice")
    pi.update(
        {
            "company": company,
            "supplier": supplier,
            "bill_no": inv.id,
            "bill_date": inv.issuedate,
            "posting_date": nowdate(),
            "currency": currency,
            "tax_category": tax_category,
            "ebelge_taxes": 1,
        }
    )
    _set_due_date(pi, inv)
    if currency != frappe.get_cached_value("Company", company, "default_currency"):
        rate = flt(inv.get("pricingcalculationrate"))
        if rate:
            pi.conversion_rate = rate
    # Our own DİİB (702 bought under it): the line code on the row, the DİİB when the company has one.
    diib_codes = incoming_diib.line_codes([line.name for line in lines])
    permits = incoming_diib.company_permits(company) if diib_codes else []
    for line in lines:
        row = _invoice_item(line, items.get(line.name), templates.get(line.name), company)
        row.update(against_earlier((earlier or {}).get(line.name), "Purchase Invoice"))
        row.update(incoming_diib.row_values(diib_codes.get(line.name), permits))
        pi.append("items", row)
    for row in taxes:
        pi.append("taxes", row)
    pi.flags.ebelge_draft = True  # compared with the e-Fatura once it is complete
    # A tax without a known account is left to the user, who needs it to save the draft again.
    pi.insert(ignore_mandatory=any(not row["account_head"] for row in taxes))
    keep_stated_taxes(pi)
    pi.flags.ebelge_draft = False

    _note_setup(pi, ubl_invoice, company, supplier)
    incoming_diib.note(pi, diib_codes, permits)
    difference = flt(flt(pi.grand_total) - flt(inv.payableamount), amount_precision(pi.currency))
    if abs(difference) > TOTAL_TOLERANCE:
        pi.add_comment(
            "Comment",
            _("Uyarı: taslağın genel toplamı e-faturadaki ödenecek tutardan {0} farklı ({1} / {2}).").format(
                difference, pi.grand_total, inv.payableamount
            ),
        )
    return pi


def purchase_receipt_from_ubl(
    ubl_despatch: str, company: str, supplier: str, lines: list[dict], rejected_warehouse: str | None = None
) -> Document:
    """Insert a draft Purchase Receipt for a received e-İrsaliye.

    ``lines``: ``{"item_code", "received_qty", "rejected_qty", "unit"}`` per despatch line, and
    optionally the sender's ``ebelge_item`` and ``delivered_qty`` (shown read-only on the row) and
    ``earlier``, the Purchase Order row it delivers (trebelge.earlier_documents).
    """
    despatch = frappe.get_doc("UBL TR Despatch Advice", ubl_despatch)
    missing = [str(i) for i, line in enumerate(lines, start=1) if not line.get("item_code")]
    if missing:
        frappe.throw(_("İrsaliye satırı {0}: ERPNext kalemi seçilmemiş.").format(", ".join(missing)))
    pr = frappe.new_doc("Purchase Receipt")
    pr.update(
        {
            "company": company,
            "supplier": supplier,
            "supplier_delivery_note": despatch.id,
            "posting_date": nowdate(),
        }
    )
    if pr.meta.has_field("irsaliye_tarihi"):
        # trtaxoffices: the supplier's despatch date is mandatory on a Purchase Receipt.
        pr.irsaliye_tarihi = despatch.issuedate
    made_from = []  # the despatch line of each receipt row
    for index, line in enumerate(lines):
        received, rejected = flt(line.get("received_qty")), flt(line.get("rejected_qty"))
        if not received and not rejected:
            continue
        uom = _uom(line.get("unit"))
        row = {
            "item_code": line["item_code"],
            "received_qty": received + rejected,
            "qty": received,
            "rejected_qty": rejected,
            "ebelge_item": line.get("ebelge_item"),
            "ebelge_qty": flt(line.get("delivered_qty")) or None,
            "ebelge_uom": _unit_label(line.get("unit"), uom),
        }
        if uom:
            row["uom"] = uom
        row.update(against_earlier(line.get("earlier"), "Purchase Receipt"))
        if rejected:
            row["rejected_warehouse"] = rejected_warehouse
        pr.append("items", row)
        made_from.append(index)
    if not pr.items:
        frappe.throw(_("Teslim alınan satır yok."))
    _add_despatch_lots(pr, despatch, lines, made_from)
    pr.insert()
    return pr


# Lines ----------------------------------------------------------------------------------------


def against_earlier(earlier: frappe._dict | None, doctype: str) -> dict:
    """The fields that make a Purchase Invoice or Purchase Receipt row one made against an earlier
    document's row, as ERPNext's own mapping sets them: the row's document, the row itself, and
    for an invoice row billing a receipt row made from an order, the order row too. The item and
    unit are the earlier row's, which ERPNext requires."""
    if not earlier:
        return {}
    fields = {"item_code": earlier.item_code, "uom": earlier.uom}
    if earlier.parenttype == "Purchase Order":
        detail = "po_detail" if doctype == "Purchase Invoice" else "purchase_order_item"
        return {**fields, "purchase_order": earlier.parent, detail: earlier.name}
    fields.update({"purchase_receipt": earlier.parent, "pr_detail": earlier.name})
    if earlier.get("purchase_order_item"):
        fields.update({"purchase_order": earlier.purchase_order, "po_detail": earlier.purchase_order_item})
    return fields


def _note_setup(pi: Document, ubl_invoice: str, company: str, supplier: str) -> None:
    """The received record's setup warnings, on the draft too: the user checks its templates."""
    from trebelge.setup_checks import received_problems

    found = received_problems(ubl_invoice, company, supplier)
    if found:
        pi.add_comment("Comment", _("Kurulum uyarıları:") + "<br>" + "<br>".join(frappe.utils.escape_html(m) for m in found))


def _invoice_item(line: Document, item_code: str | None, template: str | None, company: str) -> dict:
    qty = flt(line.invoicedquantity) or 1
    item = frappe.get_doc("UBL TR Item", line.item)
    uom = _uom(line.invoicedquantityunitcode)
    row = {
        "qty": qty,
        "rate": flt(flt(line.lineextensionamount) / qty, unit_precision()),
        "item_tax_template": template,
        "description": item.description or item.itemname,
        # What the sender wrote, kept read-only on the row: the user matches the ERPNext item by it.
        "ebelge_item": ebelge_item_label(item),
        "ebelge_item_name": as_kept(item.itemname),
        "ebelge_qty": qty,
        "ebelge_uom": _unit_label(line.invoicedquantityunitcode, uom),
        "ebelge_lots": ebelge_lots(item, company),
        "ebelge_item_ids": ebelge_item_ids(item),
    }
    row["ebelge_rate"] = row["rate"]
    row.update(_line_discount(line))
    if item_code:
        row["item_code"] = item_code
        if uom:
            row["uom"] = uom
        return row
    expense = frappe.get_cached_value("Company", company, "default_expense_account")
    if not expense:
        frappe.throw(
            _(
                "Satır {0} ({1}) bir ERPNext kalemine eşleşmedi ve {2} şirketinin varsayılan gider hesabı yok. "
                "Kalemin tedarikçi parça numarasını girin ya da şirkete varsayılan gider hesabı tanımlayın."
            ).format(line.id, item.itemname, company)
        )
    row.update(
        {
            "item_name": (item.itemname or _("Satır {0}").format(line.id))[:140],
            "uom": uom or frappe.db.get_single_value("Stock Settings", "stock_uom") or "Nos",
            "conversion_factor": 1,
            "expense_account": expense,
        }
    )
    return row


def _line_discount(line: Document) -> dict:
    """The sender's unit price before the line's discounts and charges, when the line states any:
    ERPNext shows its difference to the net rate as the row's discount (or margin)."""
    price = flt(line.priceamount) / (flt(line.basequantity) or 1)
    if not line.get("allowancecharge") or not price:
        return {}
    return {"price_list_rate": flt(price, unit_precision())}


def ebelge_lots(item: Document, company: str | None = None) -> str | None:
    """The sender's lots of an e-document item, read-only on the row: "LOT-A (SKT 31-01-2027), LOT-B",
    the date as the company's country writes it. Creating ERPNext Batches from them is left to the user."""
    from trebelge.company_format import format_date

    names = [row.iteminstance for row in item.get("iteminstance") or [] if row.iteminstance]
    if not names:
        return None
    instances = {
        i.name: i
        for i in frappe.get_all(
            "UBL TR ItemInstance", filters={"name": ["in", names]}, fields=["name", "lotidentification", "lotexpirydate"]
        )
    }
    lots = []
    for name in names:
        instance = instances.get(name)
        if not instance or not instance.lotidentification:
            continue
        lot = instance.lotidentification
        if instance.lotexpirydate:
            lot += " " + _("(SKT {0})").format(format_date(instance.lotexpirydate, company))
        lots.append(lot)
    return ", ".join(lots) or None


def ebelge_item_ids(item: Document) -> str | None:
    """The sender's additional ids of an e-document item, read-only on the row, with their kind:
    "KUNYENO 1231231231231231123, TELEFON 356938035643809"."""
    names = [row.itemidentification for row in item.get("additionalitemid") or [] if row.itemidentification]
    if not names:
        return None
    found = {
        row.name: " ".join(part for part in (row.idschemeid, row.id) if part)
        for row in frappe.get_all("UBL TR ItemIdentification", filters={"name": ["in", names]}, fields=["name", "id", "idschemeid"])
    }
    return ", ".join(found[name] for name in names if found.get(name)) or None


def _add_despatch_lots(pr: Document, despatch: Document, lines: list[dict], made_from: list[int]) -> None:
    """The sender's lots on each receipt row, from the despatch line it was made from. The lines
    given are the despatch's lines in order; when their number differs, no lots are written."""
    summary = despatch.get("despatchline") or []
    if len(summary) != len(lines):
        return
    for row, index in zip(pr.items, made_from):
        item = frappe.db.get_value("UBL TR DespatchLine", summary[index].despatchline, "item")
        if item:
            ubl_item = frappe.get_doc("UBL TR Item", item)
            row.ebelge_lots = ebelge_lots(ubl_item, pr.company)
            row.ebelge_item_ids = ebelge_item_ids(ubl_item)


def ebelge_item_label(item: Document) -> str:
    """The sender's item as it reads on the e-document: "seller code — name (buyer code ...)"."""
    def identification(name):
        return frappe.db.get_value("UBL TR ItemIdentification", name, "id") if name else None

    seller = identification(item.sellersitemid)
    buyer = identification(item.buyersitemid)
    parts = [p for p in (seller, item.itemname) if p]
    label = " — ".join(parts) or _("(adsız kalem)")
    if buyer:
        label += " " + _("(alıcı kodu {0})").format(buyer)
    return label[:140]


def _unit_label(unit_code: str | None, uom: str | None) -> str | None:
    if not unit_code:
        return None
    return f"{unit_code} ({uom})" if uom and uom != unit_code else unit_code


def _items_by_part_no(supplier: str, lines: list[Document]) -> dict[str, str]:
    """Invoice line -> ERPNext Item (``match_items``)."""
    return match_items(supplier, {line.name: line.item for line in lines if line.item})


def match_items(supplier: str, lines: dict[str, str]) -> dict[str, str]:
    """Line -> ERPNext Item, for ``lines`` (line -> its UBL TR Item), matched only exactly, in this
    order (U-B): the buyer's code the sender wrote (BuyersItemIdentification: our item code, an
    enabled Item), the barcode (AdditionalItemIdentification without a GİB scheme: the Item Barcode
    of exactly one enabled Item), the supplier's part number (SellersItemIdentification: Item ->
    Supplier Items), the supplier's name for it matched before (trebelge.supplier_item_names).
    A line without an exact match is left to the user, who sees the sender's item on the row."""
    keys = _item_keys(list(set(lines.values())))
    matched: dict[str, str] = {}

    def rest(field: str) -> dict[str, object]:
        return {line: keys[item][field] for line, item in lines.items() if line not in matched and item in keys and keys[item][field]}

    buyer_ids = rest("buyer")
    if buyer_ids:
        existing = set(frappe.get_all("Item", filters={"name": ["in", list(set(buyer_ids.values()))], "disabled": 0}, pluck="name"))
        matched.update({line: code for line, code in buyer_ids.items() if code in existing})
    barcodes = rest("barcodes")
    if barcodes:
        found = defaultdict(set)
        for row in frappe.get_all(
            "Item Barcode",
            filters={"parenttype": "Item", "barcode": ["in", list({code for codes in barcodes.values() for code in codes})]},
            fields=["parent", "barcode"],
        ):
            found[row.barcode].add(row.parent)
        enabled = set(
            frappe.get_all("Item", filters={"name": ["in", list({i for items in found.values() for i in items})], "disabled": 0}, pluck="name")
        ) if found else set()
        for line, codes in barcodes.items():
            items = {item for code in codes for item in found.get(code, ()) if item in enabled}
            if len(items) == 1:
                matched[line] = items.pop()
    seller_ids = rest("seller")
    if seller_ids:
        by_part = {}
        for row in frappe.get_all(
            "Item Supplier",
            filters={"supplier": supplier, "supplier_part_no": ["in", list(set(seller_ids.values()))]},
            fields=["parent", "supplier_part_no"],
        ):
            by_part.setdefault(row.supplier_part_no, row.parent)
        matched.update({line: by_part[code] for line, code in seller_ids.items() if code in by_part})
    unmatched = {line: item for line, item in lines.items() if line not in matched}
    if unmatched:
        names = {
            item.name: item.itemname
            for item in frappe.get_all(
                "UBL TR Item", filters={"name": ["in", list(set(unmatched.values()))]}, fields=["name", "itemname"]
            )
        }
        matched.update(items_by_name(supplier, {line: names.get(item) for line, item in unmatched.items()}))
    return matched


def received_invoice_lines(ubl_invoice: str) -> list[dict]:
    """The lines of a received e-Fatura as the sender wrote them, for the user to match to Items."""
    summary = frappe.get_all(
        "UBL TR InvoiceLine Summary",
        filters={"parent": ubl_invoice, "parenttype": "UBL TR Invoice"},
        fields=["invoiceline", "itemname"],
        order_by="idx",
    )
    lines = {
        line.name: line
        for line in frappe.get_all(
            "UBL TR InvoiceLine",
            filters={"name": ["in", [row.invoiceline for row in summary]]},
            fields=["name", "id", "item", "invoicedquantity", "invoicedquantityunitcode", "lineextensionamount"],
        )
    }
    codes = _item_codes([line.item for line in lines.values()])
    rows = []
    for row in summary:
        line = lines.get(row.invoiceline)
        if not line:
            continue
        qty = flt(line.invoicedquantity) or 1
        rows.append(
            {
                "ubl_line": line.name,
                "line_id": line.id,
                "seller_code": codes.get(line.item, (None, None))[0],
                "item_name": row.itemname,
                "qty": qty,
                "unit": line.invoicedquantityunitcode,
                "rate": flt(flt(line.lineextensionamount) / qty, unit_precision()),
                "amount": flt(line.lineextensionamount),
            }
        )
    return rows


def templates_for_invoice(
    company: str, ubl_lines: list[str], items: dict[str, str | None] | None = None, supplier: str | None = None
) -> dict[str, str]:
    """UBL TR InvoiceLine -> the Item Tax Template that fits the taxes it states, for the user to
    check; of several, the one ERPNext gives the matched item for the draft's tax category."""
    return suggested_templates(company, ubl_lines, items=items, tax_category=purchase_tax_category(company, supplier))


def items_by_part_no_for_invoice(supplier: str, ubl_lines: list[str]) -> dict[str, str]:
    """UBL TR InvoiceLine -> Item, matched by code or by the supplier's item name."""
    return _items_by_part_no(
        supplier, frappe.get_all("UBL TR InvoiceLine", filters={"name": ["in", ubl_lines]}, fields=["name", "item"])
    )


def items_by_part_no_for_despatch(supplier: str, ubl_despatch: str) -> dict[str, str]:
    """Despatch line id -> Item, matched as an invoice line is (``match_items``)."""
    despatch = frappe.get_doc("UBL TR Despatch Advice", ubl_despatch)
    lines = frappe.get_all(
        "UBL TR DespatchLine",
        filters={"name": ["in", [row.despatchline for row in despatch.despatchline]]},
        fields=["id", "item"],
    )
    return match_items(supplier, {line.id: line.item for line in lines if line.item})


def _item_codes(names: list[str]) -> dict[str, tuple[str | None, str | None]]:
    """UBL TR Item -> (seller's code, buyer's code), as the sender wrote them."""
    items = frappe.get_all(
        "UBL TR Item", filters={"name": ["in", names]}, fields=["name", "sellersitemid", "buyersitemid"]
    )
    identifications = {i.sellersitemid for i in items} | {i.buyersitemid for i in items}
    written = {
        row.name: row.id
        for row in frappe.get_all(
            "UBL TR ItemIdentification",
            filters={"name": ["in", [name for name in identifications if name]]},
            fields=["name", "id"],
        )
    }
    return {
        item.name: (
            written.get(item.sellersitemid) or item.sellersitemid,
            written.get(item.buyersitemid) or item.buyersitemid,
        )
        for item in items
    }


# GİB's AdditionalItemIdentification schemes (UBL-TR code lists, IDIS): not barcodes.
GIB_ITEM_SCHEMES = {"KUNYENO", "ILAC", "TIBBICIHAZ", "TELEFON", "TABLET_PC", "DIGER", "ETIKETNO"}


def _item_keys(names: list[str]) -> dict[str, dict]:
    """UBL TR Item -> {seller, buyer, barcodes}: the codes the sender wrote; barcodes are its
    AdditionalItemIdentification without one of GİB's schemes (KUNYENO, ILAC, ... are not barcodes)."""
    if not names:
        return {}
    items = frappe.get_all("UBL TR Item", filters={"name": ["in", names]}, fields=["name", "sellersitemid", "buyersitemid"])
    additional = defaultdict(list)
    for row in frappe.get_all(
        "UBL TR ItemIdentifications",
        filters={"parent": ["in", names], "parenttype": "UBL TR Item", "parentfield": "additionalitemid"},
        fields=["parent", "itemidentification"],
        order_by="idx",
    ):
        additional[row.parent].append(row.itemidentification)
    identifications = {i.sellersitemid for i in items} | {i.buyersitemid for i in items} | {n for ids in additional.values() for n in ids}
    written = {
        row.name: row
        for row in frappe.get_all(
            "UBL TR ItemIdentification",
            filters={"name": ["in", [name for name in identifications if name]]},
            fields=["name", "id", "idschemeid"],
        )
    }

    def code(name: str | None) -> str | None:
        return ((written[name].id if name in written else name) or "").strip() or None

    return {
        item.name: {
            "seller": code(item.sellersitemid),
            "buyer": code(item.buyersitemid),
            "barcodes": [
                code(name) for name in additional.get(item.name, [])
                if code(name) and not (written.get(name) and (written[name].idschemeid or "").upper() in GIB_ITEM_SCHEMES)
            ],
        }
        for item in items
    }


def _uom(unit_code: str | None) -> str | None:
    """The UOM a received unit code is bound to (the Varsayılan row when several)."""
    return record_for("UBL TR Unitcodes", unit_code)


# Dates and differences --------------------------------------------------------------------------


def _set_due_date(pi, inv) -> None:
    """Due date of a purchase invoice drafted from an e-invoice, counted from the invoice's date.

    The draft is posted today, but an invoice may arrive late: ERPNext would count the supplier's
    payment terms from today and then refuse a due date past the terms counted from the
    supplier's invoice date. The e-invoice's own due date wins when it states one (the supplier's
    default terms are then not applied); otherwise the terms are counted from the invoice date.
    """
    from erpnext.accounts.party import get_due_date

    stated = None
    if inv.get("paymentterms"):
        stated = frappe.db.get_value("UBL TR PaymentTerms", inv.paymentterms, "paymentduedate")
    if stated:
        pi.ignore_default_payment_terms_template = 1
        pi.payment_terms_template = None
        pi.due_date = max(getdate(stated), getdate(inv.issuedate))
        return
    pi.due_date = get_due_date(inv.issuedate, "Supplier", pi.supplier, pi.company, inv.issuedate) or inv.issuedate


def warn_ebelge_differences(doc, method=None) -> None:
    """validate on Purchase Invoice: a row drafted from an e-document whose price or quantity no
    longer matches the e-document is pointed out (never refused: the user may correct on purpose)."""
    if (doc.get("flags") or {}).get("ebelge_draft"):
        return
    rows = []
    for row in doc.get("items") or []:
        if not row.get("ebelge_item"):
            continue
        if (row.get("ebelge_rate") and abs(flt(row.rate) - flt(row.ebelge_rate)) > 0.005) or (
            row.get("ebelge_qty") and abs(flt(row.qty) - flt(row.ebelge_qty)) > 0.000001
        ):
            rows.append(str(row.idx))
    if doc.get("ebelge_taxes"):
        changed = [str(tax.idx) for tax in doc.get("taxes") or [] if differs(tax)]
        if changed:
            frappe.msgprint(
                _("Vergi satırı {0}: tutar e-belgedekinden farklı.").format(", ".join(changed)),
                indicator="orange",
                title=_("e-Belge"),
            )
    if rows:
        frappe.msgprint(
            _("Satır {0}: miktar ya da birim fiyat e-belgedekinden farklı (e-Belge alanlarına bakın).").format(
                ", ".join(rows)
            ),
            indicator="orange",
            title=_("e-Belge"),
        )

