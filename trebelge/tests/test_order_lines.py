# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge.outgoing import order_lines


class TestOrderLines(UnitTestCase):
    """Which order line a row gets, with two Sales Orders in place of the database."""

    ROWS = {
        "R1": frappe._dict(name="R1", parent="SO-1", idx=3, custom_po_line_no="00030", delivery_date="2026-02-01"),
        "R2": frappe._dict(name="R2", parent="SO-2", idx=2),
    }
    ORDERS = {
        "SO-1": frappe._dict(name="SO-1", po_no="PO-1", po_date="2026-01-02"),
        "SO-2": frappe._dict(name="SO-2", po_no="PO-2", po_date=None),
    }

    def _references(self, *items: dict) -> dict:
        rows = [frappe._dict(name=str(n), **item) for n, item in enumerate(items, start=1)]
        with (
            patch.object(order_lines, "_sales_orders", return_value=(self.ROWS, self.ORDERS)),
            patch("trebelge.outgoing.sales_invoice._insert", side_effect=lambda _doctype, values: values),
            patch("trebelge.outgoing.sales_invoice._record", side_effect=lambda _doctype, values: tuple(values.values())),
        ):
            return order_lines.order_line_references(rows)

    def test_customers_number_then_sales_order_row(self):
        self.assertEqual(
            self._references(
                {"so_detail": "R1", "custom_po_line_no": " 10/2 "},  # on the row itself
                {"so_detail": "R1"},  # on the Sales Order row
                {"so_detail": "R2"},  # none: the Sales Order row's number; an order without date is not named
                {"custom_po_line_no": "40"},  # no Sales Order
                {},
            ),
            {
                "1": ("10/2", "3", {"id": "PO-1", "salesorderid": "SO-1", "issuedate": "2026-01-02"}),
                "2": ("00030", "3", {"id": "PO-1", "salesorderid": "SO-1", "issuedate": "2026-01-02"}),
                "3": ("2", "2", None),
                "4": ("40", None, None),
            },
        )

    def test_lines_without_order_when_the_document_names_it(self):
        rows = [frappe._dict(name="1", so_detail="R1")]
        with (
            patch.object(order_lines, "_sales_orders", return_value=(self.ROWS, self.ORDERS)),
            patch("trebelge.outgoing.sales_invoice._insert", side_effect=lambda _doctype, values: values["id"]),
            patch("trebelge.outgoing.sales_invoice._record", side_effect=lambda _doctype, values: tuple(values.values())),
        ):
            self.assertEqual(order_lines.order_line_references(rows, orders_on_lines=False), {"1": ("00030", "3", None)})

    def test_customer_orders_each_once_with_number_and_date(self):
        rows = {**self.ROWS, "R3": frappe._dict(name="R3", parent="SO-3", idx=1), "R4": frappe._dict(name="R4", parent="SO-4", idx=1)}
        orders = {
            **self.ORDERS,
            "SO-3": frappe._dict(name="SO-3", po_no="PO-3", po_date="2026-01-05"),
            "SO-4": frappe._dict(name="SO-4", po_no="PO-1", po_date="2026-01-02"),  # same customer order as SO-1
        }
        items = [frappe._dict(so_detail=d) for d in ("R1", "R2", "R4", "R3", "R1")] + [frappe._dict()]
        with patch.object(order_lines, "_sales_orders", return_value=(rows, orders)):
            self.assertEqual(
                order_lines.customer_orders(items),
                {("PO-1", "2026-01-02"): ["SO-1", "SO-4"], ("PO-3", "2026-01-05"): ["SO-3"]},
            )

    def test_order_deadline_from_the_sales_order_row(self):
        items = [frappe._dict(name="1", so_detail="R1"), frappe._dict(name="2", so_detail="R2"), frappe._dict(name="3")]
        with patch.object(order_lines, "_sales_orders", return_value=(self.ROWS, self.ORDERS)):
            self.assertEqual(order_lines.latest_delivery_dates(items), {"1": "2026-02-01"})


class TestOrderOnTop(UnitTestCase):
    """Which order an e-Fatura or e-İrsaliye names at the top: one order there, several on the lines.
    Number and date are the document's own ERPNext fields."""

    def _top(self, orders: dict, **si) -> dict | None:
        values = {"is_return": 0, "po_no": "PO-1", "po_date": "2026-01-02", "items": [frappe._dict(so_detail="R1")]}
        doc = SimpleNamespace(**{**values, **si})  # a dict's "items" is its method
        doc.get = lambda field: getattr(doc, field, None)
        with patch.object(order_lines, "customer_orders", return_value=orders):
            return order_lines.order_on_top(doc)

    def test_one_order_at_the_top_from_the_documents_fields(self):
        self.assertEqual(
            self._top({("PO-1", "2026-01-02"): ["SO-1"]}, po_no="PO-1 (edited)"),
            {"id": "PO-1 (edited)", "issuedate": "2026-01-02", "salesorderid": "SO-1"},
        )

    def test_one_order_from_two_sales_orders_names_no_sales_order(self):
        self.assertEqual(
            self._top({("PO-1", "2026-01-02"): ["SO-1", "SO-4"]}),
            {"id": "PO-1", "issuedate": "2026-01-02", "salesorderid": None},
        )

    def test_several_orders_none_at_the_top(self):
        orders = {("PO-1", "2026-01-02"): ["SO-1"], ("PO-2", "2026-01-03"): ["SO-2"]}
        self.assertIsNone(self._top(orders, po_no="PO-1, PO-2"))

    def test_without_sales_orders_the_documents_own_order(self):
        self.assertEqual(self._top({}, items=[frappe._dict()], po_no="PO-9"), {"id": "PO-9", "issuedate": "2026-01-02"})
        self.assertEqual(self._top({}, is_return=1, po_no="PO-9"), {"id": "PO-9", "issuedate": "2026-01-02"})

    def test_number_and_date_both_needed(self):
        self.assertIsNone(self._top({("PO-1", "2026-01-02"): ["SO-1"]}, po_date=None))

    def test_delivery_note_without_is_return_value(self):
        self.assertEqual(self._top({("PO-1", "2026-01-02"): ["SO-1"]}, is_return=None)["id"], "PO-1")
