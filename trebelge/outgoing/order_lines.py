# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The customer's order line of a Delivery Note or Sales Invoice row (cac:OrderLineReference).

- LineID: the customer's own line number, from the row or its Sales Order row; without one, the
  row number on the Sales Order.
- SalesOrderLineID: the row number on the Sales Order.
- OrderReference: the customer's order number and date on that Sales Order, when both are filled.
  An e-Fatura or e-İrsaliye names a single order once, at the top (``order_on_top``), and its lines
  leave it out; one from several orders names each line's order on the line.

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

    order_rows, orders = _sales_orders({item.so_detail for item in items if item.get("so_detail")})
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
                "UBL TR OrderReference", {"id": order.po_no, "issuedate": order.po_date}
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


def order_on_top(doc: Document) -> tuple[str | None, object]:
    """The order an e-Fatura or e-İrsaliye names at the top (OrderReference): the one customer order
    of its lines' Sales Orders. From several orders none: each line names its own (ERPNext joins
    their numbers in ``po_no`` as "A, B", which is not one order). Without Sales Orders the
    document's own order number and date; on returns too, as their lines name no order."""
    if not doc.get("is_return") and any(item.get("so_detail") for item in doc.items):
        orders = customer_orders(doc.items)
        return orders[0] if len(orders) == 1 else (None, None)
    return doc.po_no, doc.po_date


def customer_orders(items: list[Document]) -> list[tuple[str, object]]:
    """The customer's orders (number, date) of the rows' Sales Orders, each once, in row order.

    Only orders with both number and date count, as only those are written."""
    order_rows, orders = _sales_orders({item.so_detail for item in items if item.get("so_detail")})
    found: list[tuple[str, object]] = []
    for item in items:
        order = orders.get((order_rows.get(item.get("so_detail")) or frappe._dict()).parent)
        if _named(order) and (order.po_no, order.po_date) not in found:
            found.append((order.po_no, order.po_date))
    return found


def _named(order: dict | None) -> bool:
    return bool(order and order.po_no and order.po_date)


def _sales_orders(so_details: set[str]) -> tuple[dict, dict]:
    """(Sales Order rows, Sales Orders) by name."""
    if not so_details:
        return {}, {}
    fields = ["name", "parent", "idx"]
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
