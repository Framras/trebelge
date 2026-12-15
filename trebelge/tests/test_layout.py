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
		self.assertIn("ebelge_status", blocks["Sales Invoice"])
		self.assertIn("fiili_ihracat_tarihi", blocks["Sales Invoice"])
		self.assertEqual(len(blocks["Sales Invoice"]), len(set(blocks["Sales Invoice"])))
		for doctype in ("Sales Invoice", "Purchase Invoice", "Delivery Note", "Stock Entry", "Customer"):
			self.assertIn(doctype, blocks)

	def test_outside_and_full_order(self):
		block = ["ebelge_tab", "x", "y"]
		self.assertEqual(layout.outside_tab(TYPES, block), [])
		broken = [("a", "Data"), ("x", "Data"), ("anchor", "Check"), ("ebelge_tab", "Tab Break"), ("y", "Data"), ("b", "Data"), ("t2", "Tab Break"), ("z", "Data")]
		self.assertEqual(layout.outside_tab(broken, block), ["x", "ebelge_tab"])
		self.assertEqual(layout.outside_tab([("a", "Data"), ("ebelge_tab", "Tab Break"), ("x", "Data"), ("y", "Data"), ("t2", "Tab Break")], block), ["ebelge_tab"])
		# the block goes to the end of the anchor's tab, everything else keeps its order
		self.assertEqual(layout.full_order(broken, block, "anchor"), ["a", "anchor", "b", "ebelge_tab", "x", "y", "t2", "z"])
		self.assertEqual(layout.full_order(broken, block, "gone"), ["a", "anchor", "b", "t2", "z", "ebelge_tab", "x", "y"])

	def test_what_is_filled_in_before_submit_is_not_in_the_tab(self):
		"""The tab shows only after submit; GİB's check on submit may ask for these."""
		info, tabs = layout.info_blocks(), layout.tab_blocks()
		for doctype, needed in {
			"Sales Invoice": {"efatura_scenario", "ebelge_series", "gib_transport_mode", "ebelge_closed", "ytb_no"},
			"Purchase Invoice": {"ebelge_series", "efatura_alias", "ebelge_closed"},
			"Delivery Note": {"eirsaliye_scenario", "eirsaliye_type", "ebelge_closed"},
			"Stock Entry": {"driver", "vehicle_no", "ebelge_closed"},
		}.items():
			fields, _anchor = info[doctype]
			self.assertLessEqual(needed, set(fields))
			self.assertFalse(set(fields) & set(tabs[doctype]))
			with open(f"{layout.CUSTOM_DIR}/{frappe.scrub(doctype)}.json", encoding="utf-8") as f:
				tab = next(cf for cf in json.load(f)["custom_fields"] if cf["fieldname"] == layout.TAB)
			self.assertEqual(tab["depends_on"], "eval:doc.docstatus > 0")
		self.assertNotIn("Customer", info)

	def test_info_saved_in_the_tab_moves_out_of_it(self):
		info, block = ["s", "x"], ["ebelge_tab", "y"]
		old = [("a", "Data"), ("t2", "Tab Break"), ("anchor", "Data"), ("s", "Section Break"), ("t3", "Tab Break"), ("z", "Data"),
			("ebelge_tab", "Tab Break"), ("x", "Data"), ("y", "Data"), ("t4", "Tab Break")]
		self.assertEqual(layout.outside_info(old, info, "anchor"), ["x"])
		order = layout.full_order(old, block, "anchor", info, "anchor")
		# the e-Belge tab stays where it is, behind t3
		self.assertEqual(order, ["a", "t2", "anchor", "s", "x", "t3", "z", "ebelge_tab", "y", "t4"])
		types = dict(old)
		self.assertEqual(layout.outside_info([(n, types[n]) for n in order], info, "anchor"), [])
		self.assertEqual(layout.full_order(old, block, "gone", info, "gone"), ["a", "t2", "anchor", "t3", "z", "s", "x", "ebelge_tab", "y", "t4"])

	def test_fields_and_tab_saved_under_the_customer_go_back_into_the_tab(self):
		"""A saved order with the tab break and its fields under the customer (seen on a customer's system)."""
		meta = frappe.get_meta("Sales Invoice", cached=False)
		names = [df.fieldname for df in meta.fields]
		info, anchor = layout.info_blocks()["Sales Invoice"]
		tab_block = [n for n in layout.tab_blocks()["Sales Invoice"] if n in names]
		block = [n for n in info if n in names] + tab_block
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
		self.assertEqual(layout.outside_info(fields, info, anchor), [])
		self.assertEqual([n for n in order if n not in block], rest)
		self.assertEqual(order[order.index("ebelge_tab"):order.index("ebelge_tab") + len(tab_block)], tab_block)

		# a second run writes nothing
		value = frappe.db.get_value("Property Setter", SETTER, "value")
		layout.keep_ebelge_fields_in_tab()
		self.assertEqual(frappe.db.get_value("Property Setter", SETTER, "value"), value)
		frappe.db.rollback()
		frappe.clear_cache(doctype="Sales Invoice")
