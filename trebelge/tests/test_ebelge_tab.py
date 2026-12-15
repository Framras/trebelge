import frappe
from frappe.tests import IntegrationTestCase

from trebelge import layout


class TestEbelgeTab(IntegrationTestCase):
    def test_every_ebelge_field_is_in_our_own_section_or_tab(self):
    	"""trebelge's fields sit in "e-Belge Bilgileri" (filled in before submit) or on the "e-Belge" tab (shown after
    	it), not among the document's own fields."""
    	info = layout.info_blocks()
    	for doctype, block in layout.tab_blocks().items():
    		with self.subTest(doctype=doctype):
    			fields = [(df.fieldname, df.fieldtype) for df in frappe.get_meta(doctype).fields]
    			self.assertEqual(layout.outside_tab(fields, block), [])
    			self.assertEqual(layout.outside_info(fields, *info.get(doctype, ([], None))), [])
