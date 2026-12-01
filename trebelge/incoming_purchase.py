# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Received e-documents -> draft ERPNext purchase documents.

- e-Fatura (UBL TR Invoice) -> Purchase Invoice: supplier, bill no / date, one row per line.
  The item is the one whose "Item Supplier" part number is the line's seller item id; a line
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

KDV = "0015"
PRECISION = 2
# Largest difference between the draft's grand total and the e-invoice's payable amount
# accepted without a warning.
TOTAL_TOLERANCE = 0.05


def purchase_invoice_from_ubl(ubl_invoice: str, company: str, supplier: str) -> Document:
    """Insert a draft Purchase Invoice for a received e-Fatura and return it."""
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
    withholding = _single_withholding(inv)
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
    used_templates = set()
    for line in lines:
        rate, exemption = _line_kdv(line, header_rate)
        template = _template_for(templates, rate, withholding, exemption, line)
        used_templates.add(template)
        pi.append("items", _invoice_item(line, items.get(line.name), template, company))
    for account, description in _tax_accounts(used_templates):
        pi.append(
            "taxes",
            {"charge_type": "On Net Total", "account_head": account, "description": description, "rate": 0},
        )
    pi.insert()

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

    ``lines``: ``{"item_code", "received_qty", "rejected_qty", "unit"}`` per despatch line.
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
        row = {
            "item_code": line["item_code"],
            "received_qty": received + rejected,
            "qty": received,
            "rejected_qty": rejected,
        }
        uom = _uom(line.get("unit"))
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
    row = {
        "qty": qty,
        "rate": flt(flt(line.lineextensionamount) / qty, 6),
        "item_tax_template": template,
        "description": item.description or item.itemname,
    }
    uom = _uom(line.invoicedquantityunitcode)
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


def _items_by_part_no(supplier: str, lines: list[Document]) -> dict[str, str]:
    """Invoice line -> Item whose Item Supplier part number is the line's seller item id."""
    part_nos = {}
    for line in lines:
        seller_id = frappe.db.get_value("UBL TR Item", line.item, "sellersitemid")
        if seller_id:
            part_nos[line.name] = frappe.db.get_value("UBL TR ItemIdentification", seller_id, "id") or seller_id
    if not part_nos:
        return {}
    rows = frappe.get_all(
        "Item Supplier",
        filters={"supplier": supplier, "supplier_part_no": ["in", list(set(part_nos.values()))]},
        fields=["parent", "supplier_part_no"],
    )
    by_part = {row.supplier_part_no: row.parent for row in rows}
    return {name: by_part[part] for name, part in part_nos.items() if part in by_part}


def items_by_part_no_for_despatch(supplier: str, ubl_despatch: str) -> dict[str, str]:
    """Despatch line id -> Item matched by the supplier's part number."""
    despatch = frappe.get_doc("UBL TR Despatch Advice", ubl_despatch)
    out = {}
    for row in despatch.despatchline:
        line = frappe.db.get_value("UBL TR DespatchLine", row.despatchline, ["id", "item"], as_dict=True)
        seller_id = frappe.db.get_value("UBL TR Item", line.item, "sellersitemid") if line else None
        if not seller_id:
            continue
        part = frappe.db.get_value("UBL TR ItemIdentification", seller_id, "id") or seller_id
        item = frappe.db.get_value("Item Supplier", {"supplier": supplier, "supplier_part_no": part}, "parent")
        if item:
            out[line.id] = item
    return out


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
            ["percent", "taxtypecode", "taxexemptionreasoncode"],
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


def _single_withholding(inv: Document) -> str | None:
    """Withholding code-percent ("603-70") when the invoice has one; None without withholding."""
    pairs = {f"{s.taxtypecode}-{int(flt(s.percent))}" for row in inv.withholdingtaxtotal for s in _subtotals(row.taxtotal)}
    if len(pairs) > 1:
        frappe.throw(_("Faturada birden çok tevkifat kodu var; taslak elle oluşturulmalı."))
    return pairs.pop() if pairs else None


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

