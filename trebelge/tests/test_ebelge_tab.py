import json
from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase

CUSTOM = Path(frappe.get_app_path("trebelge")) / "trebelge" / "custom"
DOCTYPES = ("Sales Invoice", "Purchase Invoice", "Delivery Note", "Stock Entry")


class TestEbelgeTab(IntegrationTestCase):
    def test_every_ebelge_field_is_on_the_ebelge_tab(self):
    	"""trebelge's fields sit on their own "e-Belge" tab, not among the document's own fields."""
    	for doctype in DOCTYPES:
    		ours = {
    			f["fieldname"]
    			for f in json.loads((CUSTOM / f"{frappe.scrub(doctype)}.json").read_text())["custom_fields"]
    		}
    		with self.subTest(doctype=doctype):
    			self.assertIn("ebelge_tab", ours)
    			tab = None
    			for df in frappe.get_meta(doctype).fields:
    				if df.fieldtype == "Tab Break":
    					tab = df.fieldname
    				elif df.fieldname in ours:
    					self.assertEqual(tab, "ebelge_tab", df.fieldname)
