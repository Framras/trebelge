# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import frappe
from frappe.tests import UnitTestCase

EXPECTED = {
    "Purchase Invoice": {("TR GIB Gelen e-Belge", "purchase_invoice"), ("TR GIB Giden e-Belge", "purchase_invoice")},
    "Purchase Receipt": {("TR GIB Gelen e-Belge", "purchase_receipt")},
    "Sales Invoice": {("TR GIB Giden e-Belge", "sales_invoice"), ("TR GIB Gelen e-Belge", "sales_invoice")},
    "Delivery Note": {("TR GIB Giden e-Belge", "delivery_note"), ("TR GIB Gelen e-Belge", "delivery_note")},
    "Stock Entry": {("TR GIB Giden e-Belge", "stock_entry"), ("TR GIB Gelen e-Belge", "stock_entry")},
}


class TestOriginLinks(UnitTestCase):
    """Y3: ERPNext documents show their e-Belge records under Connections → e-Belge."""

    def test_connections(self):
        for doctype, links in EXPECTED.items():
            with self.subTest(doctype):
                found = {(l.link_doctype, l.link_fieldname) for l in frappe.get_meta(doctype).links if l.group == "e-Belge"}
                self.assertEqual(found, links)

    def test_link_fields_exist(self):
        for links in EXPECTED.values():
            for target, field in links:
                self.assertTrue(frappe.get_meta(target).has_field(field), (target, field))
