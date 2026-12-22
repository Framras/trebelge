# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The customer's order of a Delivery Note or Sales Invoice (cac:OrderReference) and of each row
(cac:OrderLineReference).

- LineID: the customer's own line number, from the row or its Sales Order row, in the field the
  company chose (TR GIB eBelge Company Settings, "Satır No Alanı": any app may add one). Without a
  number nothing is written for it; only where GİB's schema demands a LineID (the line names its
  order, or is an e-İrsaliye line) the row number on the Sales Order stands in.
- SalesOrderLineID: the row number on the Sales Order.
- OrderReference: the customer's order number and date on that Sales Order, when both are filled
  (GİB's schema refuses a number without its date), and the Sales Order's name (SalesOrderID).
  Every line names its own order; the document names it too when all lines are of one customer
  order (``order_on_top``). Which of the two is shown is the XSLT's choice.

The order deadline is the Sales Order row's delivery date (Delivery/LatestDeliveryDate,
``latest_delivery_dates``).
"""

from __future__ import annotations

import frappe
from frappe.model.document import Document


def line_no_field(company: str | None) -> str | None:
    """The item rows' field with the customer's order line number, as the company chose it."""
    from trebelge.series import SETTINGS

    return frappe.db.get_value(SETTINGS, {"company": company}, "customer_order_line_field") or None if company else None


def order_line_references(doc: Document, line_id_required: bool = False) -> dict[str, str]:
    """Item row -> UBL TR OrderLineReference; rows with nothing to say are left out.

    ``line_id_required``: the document's lines must have a LineID (e-İrsaliye), so a row of a Sales
    Order always gets one."""
    from trebelge.outgoing.sales_invoice import _insert, _record

    items = doc.get("items")
    field = line_no_field(doc.get("company"))
    order_rows, orders = _sales_orders(items, field)
    order_references: dict[str, str] = {}
    found = {}
    for item in items:
        row = order_rows.get(item.get("so_detail")) or frappe._dict()
        order = orders.get(row.parent)
        number = (_text(item.get(field)) or _text(row.get(field))) if field else None
        if not number and (_named(order) or line_id_required):
            number = _text(row.idx)
        if not number:
            continue
        if _named(order) and order.name not in order_references:
            order_references[order.name] = _insert(
                "UBL TR OrderReference",
                {"id": order.po_no, "salesorderid": order.name, "issuedate": order.po_date},
            )
        found[item.name] = _record(
            "UBL TR OrderLineReference",
            {
                "lineid": number,
                "salesorderlineid": _text(row.idx),
                "orderreference": order_references.get(row.parent),
            },
        )
    return found


def order_on_top(doc: Document) -> dict | None:
    """The order an e-Fatura or e-İrsaliye names at the top (OrderReference), or None.

    Number and date are the document's own ERPNext fields ``po_no`` and ``po_date`` (both filled).
    When rows come from Sales Orders, only if every row is of the same customer order: from several
    ERPNext joins the numbers in ``po_no`` as "A, B", which is not one order, and a row of no order
    is not part of it. SalesOrderID is the Sales Order's name when that order is one Sales Order."""
    if not (doc.get("po_no") and doc.get("po_date")):
        return None
    items = doc.get("items") or []
    top = {"id": doc.get("po_no"), "issuedate": doc.get("po_date")}
    if not any(item.get("so_detail") for item in items):
        return top
    order_rows, orders = _sales_orders(items)
    of_rows = [orders.get((order_rows.get(item.get("so_detail")) or frappe._dict()).parent) for item in items]
    if not all(of_rows) or len({(order.po_no, order.po_date) for order in of_rows}) > 1:
        return None
    sales_orders = {order.name for order in of_rows}
    return {**top, "salesorderid": sales_orders.pop() if len(sales_orders) == 1 else None}


def numbers_written(doc: Document) -> set[str]:
    """The customer's order numbers the document's e-Belge names, at the top or on its lines."""
    order_rows, orders = _sales_orders(doc.get("items") or [])
    numbers = {order.po_no.strip() for order in orders.values() if _named(order)}
    top = order_on_top(doc)
    return numbers | {top["id"].strip()} if top else numbers


def is_repeated_remark(doc: Document) -> bool:
    """Are the Remarks ERPNext's own "Against Customer Order …" (``SalesInvoice.add_remarks`` fills empty
    Remarks on submit, in the user's language; an amended invoice keeps them), with numbers the e-Belge
    names in its order fields? A remark the user wrote or changed never is."""
    from frappe import _
    from frappe.utils import formatdate

    from trebelge.outgoing.sales_invoice import company_language

    if doc.get("doctype") != "Sales Invoice" or not (doc.get("po_no") and doc.get("remarks")):
        return False
    written = []
    for language in {frappe.local.lang, company_language(doc.company), "en"}:
        text = _("Against Customer Order {0}", lang=language).format(doc.po_no)
        if doc.get("po_date"):
            text += " " + _("dated {0}", lang=language).format(formatdate(doc.po_date))
        written.append(text.split())
    if doc.remarks.split() not in written:
        return False
    # Part of a number is enough: an order's number may have been extended since ("P1" -> "P1 İADE").
    named = " ".join(numbers_written(doc))
    return all(number.strip() in named for number in doc.po_no.split(","))


def latest_delivery_dates(items: list[Document]) -> dict[str, object]:
    """Item row -> its Sales Order row's delivery date (the order deadline); rows without one are
    left out."""
    order_rows, _orders = _sales_orders(items)
    found = {}
    for item in items:
        row = order_rows.get(item.get("so_detail"))
        if row and row.delivery_date:
            found[item.name] = row.delivery_date
    return found


def _named(order: dict | None) -> bool:
    return bool(order and order.po_no and order.po_date)


def _sales_orders(items: list[Document], line_no: str | None = None) -> tuple[dict, dict]:
    """(Sales Order rows, Sales Orders) of the item rows, by name; the rows with the field ``line_no``
    when Sales Order Item has it."""
    so_details = {item.get("so_detail") for item in items if item.get("so_detail")}
    if not so_details:
        return {}, {}
    fields = ["name", "parent", "idx", "delivery_date"]
    if line_no and frappe.get_meta("Sales Order Item").has_field(line_no):
        fields.append(line_no)
    rows = frappe.get_all("Sales Order Item", filters={"name": ["in", list(so_details)]}, fields=fields)
    orders = frappe.get_all(
        "Sales Order",
        filters={"name": ["in", list({row.parent for row in rows})]},
        fields=["name", "po_no", "po_date"],
    )
    return {row.name: row for row in rows}, {order.name: order for order in orders}


def _text(value) -> str | None:
    return str(value or "").strip() or None
