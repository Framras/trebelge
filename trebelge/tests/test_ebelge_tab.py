import frappe
from frappe.tests import IntegrationTestCase

from trebelge import layout


class TestEbelgeTab(IntegrationTestCase):
    def test_every_ebelge_field_is_in_its_tab(self):
        """trebelge's fields sit on the "e-Belge" tab (the ÜTS fields on "ÜTS"), not among the document's own fields."""
        for tab in layout.TABS:
            for doctype, block in layout.tab_blocks(tab).items():
                with self.subTest(doctype=doctype, tab=tab):
                    fields = [(df.fieldname, df.fieldtype) for df in frappe.get_meta(doctype).fields]
                    self.assertEqual(layout.outside_tab(fields, block), [])
