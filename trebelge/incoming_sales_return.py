# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Received return invoice (IADE / TEVKIFATIADE) from a customer -> draft Sales Invoice return.

A customer returning goods sends a return invoice naming the invoice it returns against
(BillingReference). For the seller that is a sales return: the draft is made with ERPNext's own
return mapper (``make_sales_return``) from the original Sales Invoice, so prices, item tax
templates (KDV, withholding) and accounts are the original ones; only the returned lines are
kept, with the returned quantities.

Return lines are matched to the original invoice's lines, in this order:
1. the line's buyer item id (BuyersItemIdentification) is the item code (customers often echo
   the code the seller wrote as seller item id);
2. the line's seller item id is the customer's own code for the item (Item > Customer Items,
   "Ref Code");
3. the line's seller item id is the item code;
4. the line's name is the original line's item name.
A line that matches none, or more than the original quantity, stops the conversion: the user
then makes the return by hand.
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.model.document import Document

from trebelge.precision import amount_precision
from frappe.utils import flt, nowdate

TOTAL_TOLERANCE = 0.05
RETURN_TYPES = ("IADE", "TEVKIFATIADE")


def returned_invoice_numbers(ubl_invoice: str) -> list[str]:
    """Numbers of the invoices a received return invoice is against (BillingReference)."""
    references = frappe.get_all(
        "UBL TR BillingReferences",
        filters={"parent": ubl_invoice, "parenttype": "UBL TR Invoice"},
        pluck="billingreference",
    )
    documents = frappe.get_all(
        "UBL TR BillingReference", filters={"name": ["in", references or [""]]}, pluck="invoice"
    )
    return sorted(
        set(frappe.get_all("UBL TR DocumentReference", filters={"name": ["in", documents or [""]]}, pluck="id"))
    )


def sales_return_from_ubl(ubl_invoice: str, sales_invoice: str) -> Document:
    """Insert a draft Sales Invoice return against ``sales_invoice`` for a received return invoice."""
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

    inv = frappe.get_doc("UBL TR Invoice", ubl_invoice)
    if inv.invoicetypecode not in RETURN_TYPES:
        frappe.throw(_("{0} bir iade faturası değil ({1}).").format(inv.id, inv.invoicetypecode))
    original = frappe.get_doc("Sales Invoice", sales_invoice)
    if original.docstatus != 1 or original.is_return:
        frappe.throw(_("İade edilen {0} onaylı bir satış faturası değil.").format(sales_invoice))
    lines = [frappe.get_doc("UBL TR InvoiceLine", row.invoiceline) for row in inv.invoicelinesummary]
    if not lines:
        frappe.throw(_("{0} faturasının satırları okunamamış.").format(inv.id))
    returned = _returned_quantities(lines, original)

    ret = make_sales_return(original.name)
    ret.items = [row for row in ret.items if row.sales_invoice_item in returned]
    for idx, row in enumerate(ret.items, start=1):
        row.idx = idx
        row.qty = -returned[row.sales_invoice_item]
        row.stock_qty = flt(row.qty * flt(row.conversion_factor or 1))
    ret.posting_date = nowdate()
    ret.set_posting_time = 1
    ret.remarks = _("Müşterinin iade faturası {0} ({1}).").format(inv.id, inv.issuedate)
    ret.insert()

    difference = flt(abs(flt(ret.grand_total)) - flt(inv.payableamount), amount_precision(ret.currency))
    if abs(difference) > TOTAL_TOLERANCE:
        ret.add_comment(
            "Comment",
            _("Uyarı: taslağın genel toplamı iade faturasındaki ödenecek tutardan {0} farklı ({1} / {2}).").format(
                difference, abs(flt(ret.grand_total)), inv.payableamount
            ),
        )
    return ret


def _returned_quantities(lines: list[Document], original: Document) -> dict[str, float]:
    """Original Sales Invoice row -> returned quantity."""
    items = {
        row.name: row
        for row in frappe.get_all(
            "UBL TR Item",
            filters={"name": ["in", [line.item for line in lines]]},
            fields=["name", "itemname", "buyersitemid", "sellersitemid"],
        )
    }
    ids = dict(
        frappe.get_all(
            "UBL TR ItemIdentification",
            filters={
                "name": ["in", [i.buyersitemid for i in items.values() if i.buyersitemid]
                + [i.sellersitemid for i in items.values() if i.sellersitemid] or [""]]
            },
            fields=["name", "id"],
            as_list=True,
        )
    )
    customer_codes = dict(
        frappe.get_all(
            "Item Customer Detail",
            filters={"customer_name": original.customer, "parenttype": "Item"},
            fields=["ref_code", "parent"],
            as_list=True,
        )
    )
    remaining = {row.name: flt(row.qty) for row in original.items}
    by_code: dict[str, list[str]] = defaultdict(list)
    by_name: dict[str, list[str]] = defaultdict(list)
    for row in original.items:
        by_code[row.item_code].append(row.name)
        by_name[(row.item_name or "").strip().casefold()].append(row.name)

    returned: dict[str, float] = defaultdict(float)
    unmatched, excess = [], []
    for line in lines:
        item = items.get(line.item) or frappe._dict()
        buyer_id = ids.get(item.buyersitemid) if item.buyersitemid else None
        seller_id = ids.get(item.sellersitemid) if item.sellersitemid else None
        candidates = (
            by_code.get(buyer_id or "")
            or by_code.get(customer_codes.get(seller_id or "", ""))
            or by_code.get(seller_id or "")
            or by_name.get((item.itemname or "").strip().casefold())
        )
        if not candidates:
            unmatched.append(f"{line.id} ({item.itemname})")
            continue
        qty = flt(line.invoicedquantity)
        for name in candidates:
            take = min(qty, remaining[name])
            if take > 0:
                returned[name] += take
                remaining[name] -= take
                qty -= take
            if qty <= 0:
                break
        if qty > 0.000001:
            excess.append(f"{line.id} ({item.itemname})")
    if unmatched:
        frappe.throw(
            _("İade satırı {0} {1} faturasının kalemleriyle eşleşmedi; iadeyi elle oluşturun.").format(
                ", ".join(unmatched), original.name
            )
        )
    if excess:
        frappe.throw(
            _("İade satırı {0}: iade miktarı {1} faturasındaki miktarı aşıyor.").format(", ".join(excess), original.name)
        )
    return dict(returned)
