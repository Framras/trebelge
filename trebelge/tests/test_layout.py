# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import json

import frappe
from frappe.tests import IntegrationTestCase

from trebelge import hooks, layout

SETTER = {"doc_type": "Sales Invoice", "property": "field_order", "doctype_or_field": "DocType"}


class TestEbelgeTab(IntegrationTestCase):
	def test_runs_after_every_migrate(self):
		self.assertIn("trebelge.layout.keep_ebelge_fields_in_tab", hooks.after_migrate)

	def test_every_tab_field_is_in_the_block(self):
		blocks = layout.tab_blocks()
		self.assertEqual(blocks["Sales Invoice"][0], "ebelge_tab")
		self.assertIn("efatura_scenario", blocks["Sales Invoice"])
		self.assertIn("fiili_ihracat_tarihi", blocks["Sales Invoice"])
		self.assertEqual(len(blocks["Sales Invoice"]), len(set(blocks["Sales Invoice"])))
		for doctype in ("Sales Invoice", "Purchase Invoice", "Delivery Note", "Stock Entry", "Customer"):
			self.assertIn(doctype, blocks)

	def test_an_order_with_the_fields_in_the_tab_is_kept(self):
		types = {"a": "Data", "ebelge_tab": "Tab Break", "x": "Data", "y": "Data", "t2": "Tab Break", "z": "Data"}
		self.assertEqual(layout.ordered_with_tab(["a", "ebelge_tab", "x", "t2", "z"], ["ebelge_tab", "x", "y"], types), ["a", "ebelge_tab", "x", "t2", "z"])
		self.assertEqual(layout.ordered_with_tab(["a", "x", "y", "t2", "z"], ["ebelge_tab", "x", "y"], types), ["a", "t2", "z"])
		self.assertEqual(layout.ordered_with_tab(["a", "y", "ebelge_tab", "x", "t2"], ["ebelge_tab", "x", "y"], types), ["a", "ebelge_tab", "x", "t2"])

	def test_an_old_saved_order_gets_the_fields_back_into_the_tab(self):
		"""The fields saved under the customer (older trebelge) move to the e-Belge tab; the rest keeps its order."""
		meta = frappe.get_meta("Sales Invoice", cached=False)
		names = [df.fieldname for df in meta.fields]
		block = layout.tab_blocks()["Sales Invoice"]
		moved = [n for n in block[1:] if n in names]
		old = [n for n in names if n not in moved]
		at = old.index("customer") + 1
		old = old[:at] + moved + old[at:]

		existing = frappe.db.get_value("Property Setter", SETTER, "name")
		if existing:
			frappe.db.set_value("Property Setter", existing, "value", json.dumps(old))
		else:
			frappe.make_property_setter(
				{"doctype": "Sales Invoice", "doctype_or_field": "DocType", "property": "field_order", "value": json.dumps(old), "property_type": "Data"},
				validate_fields_for_doctype=False,
			)
		frappe.clear_cache(doctype="Sales Invoice")

		layout.keep_ebelge_fields_in_tab()

		new = json.loads(frappe.db.get_value("Property Setter", SETTER, "value"))
		self.assertEqual(new, [n for n in old if n not in moved])

		meta = frappe.get_meta("Sales Invoice", cached=False)
		order = [df.fieldname for df in meta.fields]
		tab_at = order.index("ebelge_tab")
		self.assertEqual(order[order.index("customer") + 1], [n for n in old if n not in moved][old.index("customer") + 1])
		for name in moved:
			self.assertGreater(order.index(name), tab_at, name)
		next_tab = next(i for i, df in enumerate(meta.fields) if i > tab_at and df.fieldtype == "Tab Break")
		self.assertTrue(all(order.index(name) < next_tab for name in moved))

		# a second run changes nothing
		layout.keep_ebelge_fields_in_tab()
		self.assertEqual(json.loads(frappe.db.get_value("Property Setter", SETTER, "value")), new)
		frappe.db.rollback()
		frappe.clear_cache(doctype="Sales Invoice")
