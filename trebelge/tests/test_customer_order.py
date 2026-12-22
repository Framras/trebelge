# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from trebelge import customer_order
from trebelge.customer_order import MARK, ORDER, PROPERTY


class TestConditions(UnitTestCase):
    def _conditions(self, *rows):
        with patch("frappe.get_all", return_value=[frappe._dict(row) for row in rows]):
            return customer_order.conditions()

    def test_none_when_no_company_asks(self):
        self.assertEqual(self._conditions(), {"po_no": None, "po_date": None})

    def test_only_for_the_companies_that_ask(self):
        found = self._conditions({"company": "FİA", "customer_order_line_field": "item_code"})
        self.assertEqual(found["po_date"], f'eval:{MARK} ["FİA"].includes(doc.company) && doc.po_no')
        self.assertIn("doc.po_date || (doc.items || []).some((row) => row.item_code)", found["po_no"])


class TestPropertySetters(IntegrationTestCase):
    def setUp(self):
        frappe.db.delete("Property Setter", {"doc_type": ORDER, "property": PROPERTY})
        frappe.clear_cache(doctype=ORDER)

    def _value(self, field):
        return frappe.db.get_value("Property Setter", {"doc_type": ORDER, "field_name": field, "property": PROPERTY}, "value")

    def test_written_and_taken_away_again(self):
        ours = {"po_no": f"eval:{MARK} doc.po_date", "po_date": f"eval:{MARK} doc.po_no"}
        with patch.object(customer_order, "conditions", return_value=ours):
            customer_order.apply_conditions()
        self.assertEqual(frappe.get_meta(ORDER).get_field("po_date").mandatory_depends_on, ours["po_date"])
        with patch.object(customer_order, "conditions", return_value={"po_no": None, "po_date": None}):
            customer_order.apply_conditions()
        self.assertIsNone(self._value("po_no"))

    def test_the_users_own_condition_stays(self):
        frappe.make_property_setter(
            {"doctype": ORDER, "fieldname": "po_no", "property": PROPERTY, "value": "eval:doc.x", "property_type": "Code"},
            validate_fields_for_doctype=False,
        )
        for wanted in (f"eval:{MARK} 1", None):
            with patch.object(customer_order, "conditions", return_value={"po_no": wanted}):
                customer_order.apply_conditions()
            self.assertEqual(self._value("po_no"), "eval:doc.x")


class TestSubmit(UnitTestCase):
    """Refused at submit too: the form's "Mandatory Depends On" does not see an import or the API."""

    def _submit(self, required=1, **values):
        settings = frappe._dict(customer_order_date_required=required, customer_order_line_field="line_no")
        doc = frappe._dict(company="C", **values)
        with patch.object(customer_order.frappe.db, "get_value", return_value=settings):
            customer_order.check_submit(doc)

    def test_together_or_not_at_all(self):
        self._submit()
        self._submit(po_no="P1", po_date="2026-12-01")
        for values in ({"po_no": "P1"}, {"po_date": "2026-12-01"}, {"items": [frappe._dict(line_no="10")]}):
            with self.assertRaises(frappe.ValidationError):
                self._submit(**values)

    def test_not_asked_for(self):
        self._submit(required=0, po_no="P1")
