# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge.outgoing import order_lines


class TestOrderLines(UnitTestCase):
    """Which order line a row gets, with two Sales Orders in place of the database."""

    ROWS = {
        "R1": frappe._dict(name="R1", parent="SO-1", idx=3, custom_po_line_no="00030"),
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
            patch("trebelge.outgoing.sales_invoice._insert", side_effect=lambda _doctype, values: values["id"]),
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
                "1": ("10/2", "3", "PO-1"),
                "2": ("00030", "3", "PO-1"),
                "3": ("2", "2", None),
                "4": ("40", None, None),
            },
        )
