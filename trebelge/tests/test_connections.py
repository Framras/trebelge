# Copyright (c) 2026, Framras AS and contributors
# For license information, please see license.txt

"""The "e-Belge" group in the Connections of Customer and Supplier."""

import frappe
from frappe.tests import UnitTestCase

from trebelge import connections, hooks


class TestConnections(UnitTestCase):
	def test_customer_shows_sent_ebelge_records(self):
		self.assertEqual(hooks.override_doctype_dashboards["Customer"], "trebelge.connections.customer_dashboard")
		data = connections.customer_dashboard({"fieldname": "customer", "transactions": [{"label": "Orders", "items": ["Sales Order"]}]})
		self.assertEqual(
			data["transactions"][-1], {"label": "e-Belge", "items": ["TR GIB Giden e-Belge", "TR GIB Gelen e-Belge"]}
		)

	def test_supplier_shows_sent_and_received_ebelge_records(self):
		self.assertEqual(hooks.override_doctype_dashboards["Supplier"], "trebelge.connections.supplier_dashboard")
		data = connections.supplier_dashboard({"fieldname": "supplier", "transactions": []})
		self.assertEqual(data["transactions"], [{"label": "e-Belge", "items": ["TR GIB Giden e-Belge", "TR GIB Gelen e-Belge"]}])

	def test_records_are_found_by_the_dashboard_fieldname(self):
		self.assertTrue(frappe.get_meta("TR GIB Giden e-Belge").has_field("customer"))
		self.assertTrue(frappe.get_meta("TR GIB Gelen e-Belge").has_field("customer"))
		self.assertTrue(frappe.get_meta("TR GIB Gelen e-Belge").has_field("supplier"))
		self.assertTrue(frappe.get_meta("TR GIB Giden e-Belge").has_field("supplier"))

	def test_another_app_adds_to_the_same_group_once(self):
		data = connections.customer_dashboard({"transactions": []})
		connections.add_items(data, ["Izibiz Company Settings", "TR GIB Giden e-Belge"])
		self.assertEqual(
			data["transactions"],
			[{"label": "e-Belge", "items": ["TR GIB Giden e-Belge", "TR GIB Gelen e-Belge", "Izibiz Company Settings"]}],
		)
