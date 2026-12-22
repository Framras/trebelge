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

    def _references(self, *items: dict, field: str | None = "custom_po_line_no", **options) -> dict:
        doc = frappe._dict(company="C")
        doc["items"] = [frappe._dict(name=str(n), **item) for n, item in enumerate(items, start=1)]
        with (
            patch.object(order_lines, "line_no_field", return_value=field),
            patch.object(order_lines, "_sales_orders", return_value=(self.ROWS, self.ORDERS)),
            patch("trebelge.outgoing.sales_invoice._insert", side_effect=lambda _doctype, values: values),
            patch("trebelge.outgoing.sales_invoice._record", side_effect=lambda _doctype, values: tuple(values.values())),
        ):
            return order_lines.order_line_references(doc, **options)

    SO_1 = {"id": "PO-1", "salesorderid": "SO-1", "issuedate": "2026-01-02"}

    def test_customers_number_and_order_on_every_line(self):
        self.assertEqual(
            self._references(
                {"so_detail": "R1", "custom_po_line_no": " 10/2 "},  # on the row itself
                {"so_detail": "R1"},  # on the Sales Order row
                {"so_detail": "R2"},  # no number, and an order without date is not named: nothing to say
                {"custom_po_line_no": "40"},  # no Sales Order
                {},
            ),
            {"1": ("10/2", "3", self.SO_1), "2": ("00030", "3", self.SO_1), "4": ("40", None, None)},
        )

    def test_sales_order_row_number_only_where_the_schema_needs_one(self):
        # No field chosen: a named order needs a LineID (XSD), and so does every e-İrsaliye line.
        self.assertEqual(self._references({"so_detail": "R1"}, {"so_detail": "R2"}, field=None), {"1": ("3", "3", self.SO_1)})
        self.assertEqual(self._references({"so_detail": "R2"}, field=None, line_id_required=True), {"1": ("2", "2", None)})

    def test_order_deadline_from_the_sales_order_row(self):
        items = [frappe._dict(name="1", so_detail="R1"), frappe._dict(name="2", so_detail="R2"), frappe._dict(name="3")]
        with patch.object(order_lines, "_sales_orders", return_value=(self.ROWS, self.ORDERS)):
            self.assertEqual(order_lines.latest_delivery_dates(items), {"1": "2026-02-01"})


class TestOrderOnTop(UnitTestCase):
    """Which order an e-Fatura or e-İrsaliye names at the top: only the one order all its lines are of."""

    ROWS = {f"R{n}": frappe._dict(name=f"R{n}", parent=f"SO-{n}", idx=1) for n in (1, 2, 3, 4)}
    ORDERS = {
        "SO-1": frappe._dict(name="SO-1", po_no="PO-1", po_date="2026-01-02"),
        "SO-2": frappe._dict(name="SO-2", po_no="PO-2", po_date="2026-01-03"),
        "SO-3": frappe._dict(name="SO-3", po_no="PO-3", po_date=None),
        "SO-4": frappe._dict(name="SO-4", po_no="PO-1", po_date="2026-01-02"),  # same customer order as SO-1
    }

    def _doc(self, *so_details, **values):
        doc = frappe._dict({"po_no": "PO-1", "po_date": "2026-01-02", **values})
        doc["items"] = [frappe._dict(so_detail=d) for d in so_details]
        return doc

    def _top(self, *so_details, **values) -> dict | None:
        with patch.object(order_lines, "_sales_orders", return_value=(self.ROWS, self.ORDERS)):
            return order_lines.order_on_top(self._doc(*so_details, **values))

    def test_one_order_from_the_documents_fields(self):
        self.assertEqual(
            self._top("R1", "R1", po_no="PO-1 (edited)"),
            {"id": "PO-1 (edited)", "issuedate": "2026-01-02", "salesorderid": "SO-1"},
        )

    def test_one_order_from_two_sales_orders_names_no_sales_order(self):
        self.assertEqual(self._top("R1", "R4"), {"id": "PO-1", "issuedate": "2026-01-02", "salesorderid": None})

    def test_none_with_several_orders_an_undated_one_or_a_row_without_order(self):
        self.assertIsNone(self._top("R1", "R2", po_no="PO-1, PO-2"))
        self.assertIsNone(self._top("R1", "R3", po_no="PO-1, PO-3"))
        self.assertIsNone(self._top("R1", None))

    def test_without_sales_orders_the_documents_own_order(self):
        self.assertEqual(self._top(None, po_no="PO-9"), {"id": "PO-9", "issuedate": "2026-01-02"})

    def test_a_return_follows_the_same_rule(self):
        self.assertIsNone(self._top("R1", "R2", po_no="PO-1, PO-2", is_return=1))

    def test_number_and_date_both_needed(self):
        self.assertIsNone(self._top("R1", po_date=None))

    def test_numbers_the_ebelge_names(self):
        with patch.object(order_lines, "_sales_orders", return_value=({}, {k: self.ORDERS[k] for k in ("SO-1", "SO-3")})):
            self.assertEqual(order_lines.numbers_written(self._doc("R1", "R3", po_no="PO-1, PO-3")), {"PO-1"})


class TestRepeatedRemark(UnitTestCase):
    """ERPNext's own "Against Customer Order …" is no note when the order fields name the orders."""

    def _repeated(self, remarks, named, **values):
        doc = frappe._dict(doctype="Sales Invoice", company="C", po_no="P1, P2", remarks=remarks, **values)
        with (
            patch.object(order_lines, "numbers_written", return_value=set(named)),
            patch("trebelge.outgoing.sales_invoice.company_language", return_value="tr"),
        ):
            return order_lines.is_repeated_remark(doc)

    def test_left_out_only_when_every_number_is_named(self):
        self.assertTrue(self._repeated("Against Customer Order P1, P2", {"P1 İADE", "P2"}))
        self.assertFalse(self._repeated("Against Customer Order P1, P2", {"P2"}))

    def test_with_the_date(self):
        date = frappe.utils.formatdate("2026-12-16")
        self.assertTrue(self._repeated(f"Against Customer Order P1, P2 dated {date}", {"P1", "P2"}, po_date="2026-12-16"))

    def test_the_users_remark_stays(self):
        self.assertFalse(self._repeated("P1, P2 kapıda teslim", {"P1", "P2"}))
