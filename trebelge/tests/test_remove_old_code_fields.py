"""C4: the old GİB code fields on ERPNext doctypes are gone; their values were bound first."""

import json
import os
from unittest.mock import patch

from frappe.tests import UnitTestCase

from trebelge.patches.v16 import remove_old_code_fields

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestRemoveOldCodeFields(UnitTestCase):
    def test_the_custom_fields_that_exist_are_deleted(self):
        with (
            patch.object(remove_old_code_fields.frappe.db, "exists", side_effect=lambda dt, name: "Mode of Payment" in name),
            patch.object(remove_old_code_fields.frappe, "delete_doc") as delete_doc,
        ):
            remove_old_code_fields.execute()
        delete_doc.assert_called_once_with("Custom Field", "Mode of Payment-gib_payment_means", ignore_permissions=True, force=True)

    def test_the_values_are_bound_before_the_fields_go(self):
        with open(os.path.join(APP, "patches.txt"), encoding="utf-8") as handle:
            order = [line.strip() for line in handle if line.strip().startswith("trebelge.")]
        removal = order.index("trebelge.patches.v16.remove_old_code_fields")
        for binding in ("bind_payment_means", "bind_tax_codes"):
            self.assertLess(order.index(f"trebelge.patches.v16.{binding}"), removal)

    def test_no_field_definition_is_shipped(self):
        folder = os.path.join(APP, "trebelge", "custom")
        shipped = {
            field["fieldname"]
            for name in os.listdir(folder)
            if name.endswith(".json")
            for field in json.load(open(os.path.join(folder, name), encoding="utf-8")).get("custom_fields", [])
        }
        self.assertFalse(shipped & {"gib_payment_means", "gib_tax_exemption_reason", "gib_withholding_code"})
        self.assertNotIn("gib_purchase_template", shipped)  # D1: the side is the Tax Category's
