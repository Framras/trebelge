import frappe
from frappe.tests import IntegrationTestCase

from trebelge import layout


class TestEbelgeTab(IntegrationTestCase):
    def test_every_ebelge_field_is_in_its_tab(self):
        """trebelge's fields sit on the "e-Belge" tab, not among the document's own fields."""
        for doctype, block in layout.tab_blocks().items():
            with self.subTest(doctype=doctype):
                fields = [(df.fieldname, df.fieldtype) for df in frappe.get_meta(doctype).fields]
                self.assertEqual(layout.outside_tab(fields, block), [])
