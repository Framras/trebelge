# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The customer's order line of a Delivery Note or Sales Invoice row (cac:OrderLineReference).

- LineID: the customer's own line number, from the row or its Sales Order row; without one, the
  row number on the Sales Order.
- SalesOrderLineID: the row number on the Sales Order.
- OrderReference: the customer's order number and date on that Sales Order, when both are filled,
  and the Sales Order's name (SalesOrderID). An e-Fatura or e-İrsaliye names a single order once,
  at the top (``order_on_top``), and its lines leave it out; one from several orders names each
  line's order on the line.

The order deadline is the Sales Order row's delivery date (Delivery/LatestDeliveryDate,
``latest_delivery_dates``).

The customer's line number is the optional field ``custom_po_line_no`` of the item rows, which a
site or app adds; nothing depends on it.
"""

from __future__ import annotations

import frappe
from frappe.model.document import Document

PO_LINE_NO = "custom_po_line_no"


def order_line_references(items: list[Document], orders_on_lines: bool = True) -> dict[str, str]:
    """Item row -> UBL TR OrderLineReference; rows without an order line are left out.

    With ``orders_on_lines`` off the references carry no OrderReference (the document names it)."""
    from trebelge.outgoing.sales_invoice import _insert, _record

    order_rows, orders = _sales_orders(items)
    order_references: dict[str, str] = {}
    found = {}
    for item in items:
        row = order_rows.get(item.get("so_detail")) or frappe._dict()
        line_id = _text(item.get(PO_LINE_NO)) or _text(row.get(PO_LINE_NO)) or _text(row.idx)
        if not line_id:
            continue
        order = orders.get(row.parent)
        if orders_on_lines and _named(order) and order.name not in order_references:
            order_references[order.name] = _insert(
                "UBL TR OrderReference",
                {"id": order.po_no, "salesorderid": order.name, "issuedate": order.po_date},
            )
        found[item.name] = _record(
            "UBL TR OrderLineReference",
            {
                "lineid": line_id,
                "salesorderlineid": _text(row.idx),
                "orderreference": order_references.get(row.parent),
            },
        )
    return found


def order_on_top(doc: Document) -> dict | None:
    """The order an e-Fatura or e-İrsaliye names at the top (OrderReference), or None.

    Number and date are the document's own ERPNext fields ``po_no`` and ``po_date`` (both filled).
    When its lines come from Sales Orders, only if they are one customer order: from several, each
    line names its own (ERPNext joins their numbers in ``po_no`` as "A, B", which is not one
    order). SalesOrderID is the Sales Order's name when that order is one Sales Order. Returns
    name no order on their lines, so they keep the document's own."""
    if not (doc.po_no and doc.po_date):
        return None
    if doc.get("is_return") or not any(item.get("so_detail") for item in doc.items):
        return {"id": doc.po_no, "issuedate": doc.po_date}
    orders = customer_orders(doc.items)
    if len(orders) > 1:
        return None
    sales_orders = next(iter(orders.values()), [])
    return {
        "id": doc.po_no,
        "issuedate": doc.po_date,
        "salesorderid": sales_orders[0] if len(sales_orders) == 1 else None,
    }


def customer_orders(items: list[Document]) -> dict[tuple[str, object], list[str]]:
    """The customer's orders (number, date) of the rows' Sales Orders, in row order, each with its
    Sales Orders' names. Only orders with both number and date count, as only those are written."""
    order_rows, orders = _sales_orders(items)
    found: dict[tuple[str, object], list[str]] = {}
    for item in items:
        order = orders.get((order_rows.get(item.get("so_detail")) or frappe._dict()).parent)
        if _named(order):
            names = found.setdefault((order.po_no, order.po_date), [])
            if order.name not in names:
                names.append(order.name)
    return found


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


def _sales_orders(items: list[Document]) -> tuple[dict, dict]:
    """(Sales Order rows, Sales Orders) of the item rows, by name."""
    so_details = {item.so_detail for item in items if item.get("so_detail")}
    if not so_details:
        return {}, {}
    fields = ["name", "parent", "idx", "delivery_date"]
    if frappe.get_meta("Sales Order Item").has_field(PO_LINE_NO):
        fields.append(PO_LINE_NO)
    rows = frappe.get_all("Sales Order Item", filters={"name": ["in", list(so_details)]}, fields=fields)
    orders = frappe.get_all(
        "Sales Order",
        filters={"name": ["in", list({row.parent for row in rows})]},
        fields=["name", "po_no", "po_date"],
    )
    return {row.name: row for row in rows}, {order.name: order for order in orders}


def _text(value) -> str | None:
    return str(value or "").strip() or None
