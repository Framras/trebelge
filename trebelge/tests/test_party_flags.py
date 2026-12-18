# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from trebelge.tests.site_fields import ignore_other_apps_mandatory_fields


class TestEbelgeFlags(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ignore_other_apps_mandatory_fields(cls)

    def setUp(self):
        name = "_Test eBelge Bayrak Müşteri"
        if not frappe.db.exists("Customer", name):
            frappe.get_doc(
                {
                    "doctype": "Customer",
                    "customer_name": name,
                    "customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}),
                    "territory": frappe.db.get_value("Territory", {"is_group": 0}),
                }
            ).insert()
        frappe.db.set_value("Customer", name, "is_efatura_user", 0)
        self.customer = frappe.get_doc("Customer", name)

    def test_only_system_manager_changes_the_flags(self):
        self.customer.is_efatura_user = 1
        with patch("frappe.get_roles", return_value=["Sales User", "Accounts User"]):
            with self.assertRaises(frappe.PermissionError):
                self.customer.save()

        self.customer.reload()
        self.customer.is_efatura_user = 1
        with patch("frappe.get_roles", return_value=["System Manager"]):
            self.customer.save()
        self.assertEqual(frappe.db.get_value("Customer", self.customer.name, "is_efatura_user"), 1)

    def test_other_changes_and_the_list_update_are_not_blocked(self):
        with patch("frappe.get_roles", return_value=["Sales User"]):
            self.customer.customer_details = "not a flag"
            self.customer.save()
        # The GİB list / integrator updates write the flags directly.
        frappe.db.set_value("Customer", self.customer.name, "is_efatura_user", 1)
        self.assertEqual(frappe.db.get_value("Customer", self.customer.name, "is_efatura_user"), 1)
