# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Received e-documents -> draft ERPNext purchase documents.

- e-Fatura (UBL TR Invoice) -> Purchase Invoice: supplier, bill no / date, one row per line.
  The item is the one whose "Item Supplier" part number is the line's seller item id, else the
  one the supplier's item name was matched to before (``supplier_item_names``); a line
  without such an item is a description line on the company's default expense account. Net
  line amounts become rates. KDV, withholding and exemptions come from the company's Item Tax
  Templates marked "GİB Alış Şablonu", chosen by rate, withholding code and exemption code;
  the header gets one rate-0 row per tax account of those templates (a common setup).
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

from trebelge.supplier_item_names import as_kept, items_by_name

KDV = "0015"
PRECISION = 2
# Largest difference between the draft's grand total and the e-invoice's payable amount
# accepted without a warning.
TOTAL_TOLERANCE = 0.05


def purchase_invoice_from_ubl(
    ubl_invoice: str, company: str, supplier: str, items: dict[str, str | None] | None = None
) -> Document:
    """Insert a draft Purchase Invoice for a received e-Fatura and return it.

    ``items``: UBL TR InvoiceLine -> Item as the user matched them; without it they are matched by code.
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
    header_rate = _single_header_rate(inv)
    if items is None:
        items = _items_by_part_no(supplier, lines)
    templates = _purchase_templates(company)

    pi = frappe.new_doc("Purchase Invoice")
    pi.update(
        {
            "company": company,
            "supplier": supplier,
            "bill_no": inv.id,
            "bill_date": inv.issuedate,
            "posting_date": nowdate(),
            "currency": inv.documentcurrencycode,
        }
    )
    _set_due_date(pi, inv)
    if inv.documentcurrencycode != frappe.get_cached_value("Company", company, "default_currency"):
        rate = flt(inv.get("pricingcalculationrate"))
        if rate:
            pi.conversion_rate = rate
    kdv = {line.name: _line_kdv(line, header_rate) for line in lines}
    withholdings, unplaced = _line_withholdings(inv, lines, kdv)
    # The accounts of a withholding the user has to place are on the draft already.
    used_templates = {t["name"] for t in templates if t["withholding"] in unplaced}
    for line in lines:
        rate, exemption = kdv[line.name]
        template = _template_for(templates, rate, withholdings.get(line.name), exemption, line)
        used_templates.add(template)
        pi.append("items", _invoice_item(line, items.get(line.name), template, company))
    for account, description in _tax_accounts(used_templates):
        pi.append(
            "taxes",
            {"charge_type": "On Net Total", "account_head": account, "description": description, "rate": 0},
        )
    pi.insert()

    if unplaced:
        pi.add_comment(
            "Comment",
            _(
                "Uyarı: e-faturada tevkifatın ({0}) hangi satırlara ait olduğu belli değil; o satırlarda "
                "tevkifatlı kalem vergi şablonunu seçin."
            ).format(", ".join(unplaced)),
        )
    difference = flt(flt(pi.grand_total) - flt(inv.payableamount), PRECISION)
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
    optionally the sender's ``ebelge_item`` and ``delivered_qty`` (shown read-only on the row).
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
    for line in lines:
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
        if rejected:
            row["rejected_warehouse"] = rejected_warehouse
        pr.append("items", row)
    if not pr.items:
        frappe.throw(_("Teslim alınan satır yok."))
    pr.insert()
    return pr


# Lines ----------------------------------------------------------------------------------------


def _invoice_item(line: Document, item_code: str | None, template: str | None, company: str) -> dict:
    qty = flt(line.invoicedquantity) or 1
    item = frappe.get_doc("UBL TR Item", line.item)
    uom = _uom(line.invoicedquantityunitcode)
    row = {
        "qty": qty,
        "rate": flt(flt(line.lineextensionamount) / qty, 6),
        "item_tax_template": template,
        "description": item.description or item.itemname,
        # What the sender wrote, kept read-only on the row: the user matches the ERPNext item by it.
        "ebelge_item": ebelge_item_label(item),
        "ebelge_item_name": as_kept(item.itemname),
        "ebelge_qty": qty,
        "ebelge_uom": _unit_label(line.invoicedquantityunitcode, uom),
    }
    row["ebelge_rate"] = row["rate"]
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
    """Invoice line -> ERPNext Item, matched only exactly: the item whose Item Supplier part number is
    the line's seller item id, else the item whose code is the line's buyer item id, else the item the
    supplier's name for it was matched to before. A line without an exact match is left to the user,
    who sees the sender's item on the row."""
    codes = _item_codes([line.item for line in lines])
    seller_ids = {line.name: codes[line.item][0] for line in lines if line.item in codes and codes[line.item][0]}
    buyer_ids = {line.name: codes[line.item][1] for line in lines if line.item in codes and codes[line.item][1]}
    matched = {}
    if seller_ids:
        rows = frappe.get_all(
            "Item Supplier",
            filters={"supplier": supplier, "supplier_part_no": ["in", list(set(seller_ids.values()))]},
            fields=["parent", "supplier_part_no"],
        )
        by_part = {row.supplier_part_no: row.parent for row in rows}
        matched = {name: by_part[code] for name, code in seller_ids.items() if code in by_part}
    rest = {name: code for name, code in buyer_ids.items() if name not in matched}
    if rest:
        existing = set(
            frappe.get_all("Item", filters={"name": ["in", list(set(rest.values()))], "disabled": 0}, pluck="name")
        )
        matched.update({name: code for name, code in rest.items() if code in existing})
    unmatched = {line.name: line.item for line in lines if line.name not in matched}
    if unmatched:
        names = {
            item.name: item.itemname
            for item in frappe.get_all(
                "UBL TR Item", filters={"name": ["in", list(unmatched.values())]}, fields=["name", "itemname"]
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
                "rate": flt(flt(line.lineextensionamount) / qty, 6),
                "amount": flt(line.lineextensionamount),
            }
        )
    return rows


def items_by_part_no_for_invoice(supplier: str, ubl_lines: list[str]) -> dict[str, str]:
    """UBL TR InvoiceLine -> Item, matched by code or by the supplier's item name."""
    return _items_by_part_no(
        supplier, frappe.get_all("UBL TR InvoiceLine", filters={"name": ["in", ubl_lines]}, fields=["name", "item"])
    )


def items_by_part_no_for_despatch(supplier: str, ubl_despatch: str) -> dict[str, str]:
    """Despatch line id -> Item matched by the supplier's part number."""
    despatch = frappe.get_doc("UBL TR Despatch Advice", ubl_despatch)
    lines = frappe.get_all(
        "UBL TR DespatchLine",
        filters={"name": ["in", [row.despatchline for row in despatch.despatchline]]},
        fields=["id", "item"],
    )
    codes = _item_codes([line.item for line in lines])
    seller_ids = {line.id: codes[line.item][0] for line in lines if line.item in codes and codes[line.item][0]}
    by_part = {}
    for row in frappe.get_all(
        "Item Supplier",
        filters={"supplier": supplier, "supplier_part_no": ["in", list(set(seller_ids.values()))]},
        fields=["parent", "supplier_part_no"],
    ):
        by_part.setdefault(row.supplier_part_no, row.parent)
    return {line_id: by_part[code] for line_id, code in seller_ids.items() if code in by_part}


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


def _uom(unit_code: str | None) -> str | None:
    if not unit_code:
        return None
    return frappe.db.get_value("UOM", {"common_code": unit_code}, "name")


# Taxes ----------------------------------------------------------------------------------------


def _subtotals(total_name: str) -> list[dict]:
    total = frappe.get_doc("UBL TR TaxTotal", total_name)
    return [
        frappe.db.get_value(
            "UBL TR TaxSubtotal",
            row.taxsubtotal,
            ["percent", "taxtypecode", "taxexemptionreasoncode", "taxamount"],
            as_dict=True,
        )
        for row in total.taxsubtotal
    ]


def _single_header_rate(inv: Document) -> tuple[float, str | None] | None:
    """(rate, exemption code) when the invoice has one KDV rate; used for lines without their own."""
    kdv = {
        (flt(s.percent), s.taxexemptionreasoncode or None)
        for row in inv.taxtotal
        for s in _subtotals(row.taxtotal)
        if (s.taxtypecode or KDV) == KDV
    }
    return kdv.pop() if len(kdv) == 1 else None


def _line_withholdings(inv: Document, lines: list[Document], kdv: dict) -> tuple[dict[str, str], list[str]]:
    """(invoice line -> withholding "603-70", withholdings whose lines are not known)."""
    stated = {}
    for line in lines:
        for row in line.withholdingtaxtotal:
            for subtotal in _subtotals(row.taxtotal):
                stated[line.name] = _withholding_key(subtotal)
    if stated:
        return stated, []
    withheld_kdv: dict[str, float] = defaultdict(float)
    for row in inv.withholdingtaxtotal:
        for subtotal in _subtotals(row.taxtotal):
            # The KDV it was taken from; suppliers write different things as its taxable amount.
            withheld_kdv[_withholding_key(subtotal)] += flt(subtotal.taxamount) * 100 / (flt(subtotal.percent) or 100)
    amounts = {line.name: flt(line.lineextensionamount) * kdv[line.name][0] / 100 for line in lines}
    return _place_withholdings(withheld_kdv, amounts)


def _withholding_key(subtotal) -> str:
    return f"{subtotal.taxtypecode}-{int(flt(subtotal.percent))}"


def _place_withholdings(withheld_kdv: dict[str, float], amounts: dict[str, float]) -> tuple[dict[str, str], list[str]]:
    """Find the lines of withholdings stated only as totals, by the lines' KDV ``amounts``: the one
    line with that KDV, or all the lines left when one withholding is left. Nothing is guessed."""
    tolerance = TOTAL_TOLERANCE + 0.01 * len(amounts)
    left = {line: amount for line, amount in amounts.items() if amount}
    placed: dict[str, str] = {}
    unplaced = sorted(withheld_kdv)
    if len(unplaced) > 1 or abs(sum(left.values()) - sum(withheld_kdv.values())) > tolerance:
        fits = {
            key: [line for line, amount in left.items() if abs(amount - withheld_kdv[key]) <= tolerance]
            for key in unplaced
        }
        for key, found in fits.items():
            if len(found) == 1 and not any(found[0] in other for k, other in fits.items() if k != key):
                placed[found[0]] = key
        unplaced = [key for key in unplaced if key not in placed.values()]
        left = {line: amount for line, amount in left.items() if line not in placed}
    if len(unplaced) == 1 and left and abs(sum(left.values()) - withheld_kdv[unplaced[0]]) <= tolerance:
        placed.update(dict.fromkeys(left, unplaced[0]))
        unplaced = []
    return placed, unplaced


def _line_kdv(line: Document, header: tuple | None) -> tuple[float, str | None]:
    subtotals = [
        frappe.db.get_value(
            "UBL TR TaxSubtotal", row.taxsubtotal, ["percent", "taxtypecode", "taxexemptionreasoncode"], as_dict=True
        )
        for row in line.taxsubtotals
    ]
    kdv = [s for s in subtotals if (s.taxtypecode or KDV) == KDV]
    if kdv:
        return flt(kdv[0].percent), kdv[0].taxexemptionreasoncode or None
    if header is None:
        frappe.throw(_("Satır {0}: KDV oranı faturada yok.").format(line.id))
    return header


def _purchase_templates(company: str) -> list[dict]:
    """The company's Item Tax Templates marked for received e-documents, with their rates."""
    names = frappe.get_all(
        "Item Tax Template",
        filters={"company": company, "gib_purchase_template": 1, "disabled": 0},
        fields=["name", "gib_withholding_code", "gib_tax_exemption_reason"],
    )
    rows = frappe.get_all(
        "Item Tax Template Detail",
        filters={"parent": ["in", [t.name for t in names] or [""]], "parenttype": "Item Tax Template"},
        fields=["parent", "tax_type", "tax_rate"],
    )
    positive = defaultdict(float)
    for row in rows:
        if flt(row.tax_rate) > 0:
            positive[row.parent] += flt(row.tax_rate)
    return [
        {
            "name": t.name,
            "rate": positive[t.name],
            "withholding": t.gib_withholding_code or None,
            "exemption": t.gib_tax_exemption_reason or None,
        }
        for t in names
    ]


def _template_for(templates, rate: float, withholding: str | None, exemption: str | None, line) -> str:
    matches = [
        t["name"]
        for t in templates
        if abs(t["rate"] - rate) < 0.000001 and t["withholding"] == withholding and t["exemption"] == exemption
    ]
    if len(matches) != 1:
        frappe.throw(
            _(
                "Satır {0}: KDV %{1}{2}{3} için \"GİB Alış Şablonu\" işaretli {4} kalem vergi şablonu bulundu; "
                "tam bir tane olmalı."
            ).format(
                line.id,
                flt(rate, 2),
                _(", tevkifat {0}").format(withholding) if withholding else "",
                _(", muafiyet {0}").format(exemption) if exemption else "",
                len(matches),
            )
        )
    return matches[0]


def _tax_accounts(templates: set[str]) -> list[tuple[str, str]]:
    accounts = frappe.get_all(
        "Item Tax Template Detail",
        filters={"parent": ["in", list(templates)], "parenttype": "Item Tax Template"},
        fields=["tax_type"],
        distinct=True,
        order_by="tax_type",
    )
    return [(row.tax_type, row.tax_type) for row in accounts]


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
    rows = []
    for row in doc.get("items") or []:
        if not row.get("ebelge_item"):
            continue
        if (row.get("ebelge_rate") and abs(flt(row.rate) - flt(row.ebelge_rate)) > 0.005) or (
            row.get("ebelge_qty") and abs(flt(row.qty) - flt(row.ebelge_qty)) > 0.000001
        ):
            rows.append(str(row.idx))
    if rows:
        frappe.msgprint(
            _("Satır {0}: miktar ya da birim fiyat e-belgedekinden farklı (e-Belge alanlarına bakın).").format(
                ", ".join(rows)
            ),
            indicator="orange",
            title=_("e-Belge"),
        )

