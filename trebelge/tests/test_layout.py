# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import json

import frappe
from frappe.tests import IntegrationTestCase

from trebelge import hooks, layout

SETTER = {"doc_type": "Sales Invoice", "property": "field_order", "doctype_or_field": "DocType"}
TYPES = [("a", "Data"), ("anchor", "Check"), ("b", "Data"), ("t2", "Tab Break"), ("z", "Data"),
	("ebelge_tab", "Tab Break"), ("x", "Data"), ("y", "Data")]


class TestEbelgeTab(IntegrationTestCase):
	def test_runs_after_every_migrate(self):
		self.assertIn("trebelge.layout.keep_ebelge_fields_in_tab", hooks.after_migrate)

	def test_every_tab_field_is_in_the_block(self):
		blocks = layout.tab_blocks()
		self.assertEqual(blocks["Sales Invoice"][0], "ebelge_tab")
		# what is filled in before submit is in the tab too, after what became of the e-Belge
		for field in ("ebelge_status", "fiili_ihracat_tarihi", "ebelge_info_section", "efatura_scenario", "ebelge_closed", "ytb_no"):
			self.assertIn(field, blocks["Sales Invoice"])
		self.assertLess(blocks["Sales Invoice"].index("ebelge_status"), blocks["Sales Invoice"].index("ebelge_info_section"))
		self.assertEqual(len(blocks["Sales Invoice"]), len(set(blocks["Sales Invoice"])))
		for doctype in ("Sales Invoice", "Purchase Invoice", "Delivery Note", "Stock Entry", "Customer", "Sales Invoice Item", "Item", "Company"):
			self.assertIn(doctype, blocks)

	def test_no_uts_field_on_any_document(self):
		"""ÜTS belongs to trsbuts: trebelge ships no field for it and leaves none on the site."""
		names = {"uts_tab", "gib_tracking_kind", "gib_tracking_ids"}
		for doctype, fields in layout._custom_fields().items():
			self.assertFalse(names & {cf["fieldname"] for cf in fields}, doctype)
		self.assertEqual(frappe.get_all("Custom Field", {"fieldname": ["in", list(names)], "module": "Trebelge"}), [])

	def test_every_trebelge_field_is_in_a_tab_shown_on_drafts(self):
		import glob

		for path in glob.glob(f"{layout.CUSTOM_DIR}/*.json"):
			with open(path, encoding="utf-8") as f:
				data = json.load(f)
			fields = data.get("custom_fields") or []
			if not fields:
				continue
			with self.subTest(doctype=data["doctype"]):
				placed = set(layout.tab_blocks().get(data["doctype"], []))
				self.assertEqual({cf["fieldname"] for cf in fields} - placed, set())
				for cf in fields:
					if cf["fieldname"] == layout.TAB:
						self.assertFalse(cf.get("depends_on"))

	def test_outside_and_full_order(self):
		block = ["ebelge_tab", "x", "y"]
		self.assertEqual(layout.outside_tab(TYPES, block), [])
		broken = [("a", "Data"), ("x", "Data"), ("anchor", "Check"), ("ebelge_tab", "Tab Break"), ("y", "Data"), ("b", "Data"), ("t2", "Tab Break"), ("z", "Data")]
		self.assertEqual(layout.outside_tab(broken, block), ["x", "ebelge_tab"])
		# a document (a child table) with no tab of its own: the tab after its last field is right
		self.assertEqual(layout.outside_tab([("a", "Data"), ("ebelge_tab", "Tab Break"), ("x", "Data"), ("y", "Data"), ("t2", "Tab Break")], block), [])
		# the block goes to the end of the anchor's tab, everything else keeps its order
		self.assertEqual(layout.full_order(broken, block, "anchor"), ["a", "anchor", "b", "ebelge_tab", "x", "y", "t2", "z"])
		self.assertEqual(layout.full_order(broken, block, "gone"), ["a", "anchor", "b", "t2", "z", "ebelge_tab", "x", "y"])

	def test_fields_and_tab_saved_under_the_customer_go_back_into_the_tab(self):
		"""A saved order with the tab break and its fields under the customer (seen on a customer's system)."""
		meta = frappe.get_meta("Sales Invoice", cached=False)
		names = [df.fieldname for df in meta.fields]
		tab_block = [n for n in layout.tab_blocks()["Sales Invoice"] if n in names]
		block = tab_block
		rest = [n for n in names if n not in block]
		at = rest.index("customer") + 1
		broken = rest[:at] + block + rest[at:]
		existing = frappe.db.get_value("Property Setter", SETTER, "name")
		if existing:
			frappe.db.set_value("Property Setter", existing, "value", json.dumps(broken))
		else:
			frappe.make_property_setter(
				{"doctype": "Sales Invoice", "doctype_or_field": "DocType", "property": "field_order", "value": json.dumps(broken), "property_type": "Data"},
				validate_fields_for_doctype=False,
			)
		frappe.clear_cache(doctype="Sales Invoice")
		self.assertTrue(layout.outside_tab([(df.fieldname, df.fieldtype) for df in frappe.get_meta("Sales Invoice", cached=False).fields], tab_block))

		layout.keep_ebelge_fields_in_tab()

		meta = frappe.get_meta("Sales Invoice", cached=False)
		fields = [(df.fieldname, df.fieldtype) for df in meta.fields]
		order = [f for f, _ in fields]
		self.assertEqual(layout.outside_tab(fields, tab_block), [])
		self.assertEqual([n for n in order if n not in block], rest)
		self.assertEqual(order[order.index("ebelge_tab"):order.index("ebelge_tab") + len(tab_block)], tab_block)

		# a second run writes nothing
		value = frappe.db.get_value("Property Setter", SETTER, "value")
		layout.keep_ebelge_fields_in_tab()
		self.assertEqual(frappe.db.get_value("Property Setter", SETTER, "value"), value)
		frappe.db.rollback()
		frappe.clear_cache(doctype="Sales Invoice")

	def test_the_update_clears_the_tabs_old_condition(self):
		"""The tab was shown only after submit. Frappe's sync writes just the keys in the file, so the file has to
		state the empty condition: left out, the old one stayed and the series could not be changed on a draft."""
		from unittest.mock import patch

		from frappe.modules.utils import sync_customizations_for_doctype

		folder = frappe.get_app_path("trebelge", "trebelge", "custom")
		for doctype in ("Sales Invoice", "Purchase Invoice", "Delivery Note", "Stock Entry"):
			with self.subTest(doctype=doctype):
				field = f"{doctype}-ebelge_tab"
				frappe.db.set_value("Custom Field", field, "depends_on", "eval:doc.docstatus > 0")
				with open(f"{folder}/{frappe.scrub(doctype)}.json", encoding="utf-8") as f:
					data = json.load(f)
				data["property_setters"], data["links"], data["custom_perms"] = [], [], []
				with patch.object(frappe.db, "updatedb"):
					sync_customizations_for_doctype(data, folder)
				self.assertFalse(frappe.db.get_value("Custom Field", field, "depends_on"))
		frappe.db.rollback()
		frappe.clear_cache()
