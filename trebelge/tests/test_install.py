# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

from frappe.tests import UnitTestCase

from trebelge import background, bindings, hooks


class TestInstall(UnitTestCase):
    def test_code_lists_load_on_install(self):
        """A new install must not wait for its first migrate to have GİB's code lists."""
        self.assertTrue(hooks.after_migrate)
        # The tab layout waits for the migrate: an install syncs the custom fields after these hooks.
        # The Sales Order's mandatory condition comes from settings a new install does not have yet.
        later = ["trebelge.layout.keep_ebelge_fields_in_tab", "trebelge.customer_order.apply_conditions"]
        # A new install runs no patches: its units are bound on the worker instead.
        units = ["trebelge.bindings.bind_units_later"]
        self.assertEqual(list(hooks.after_install), list(hooks.after_migrate)[: -len(later)] + units)
        self.assertEqual(list(hooks.after_migrate)[-len(later) :], later)

    def test_units_are_only_recorded_as_pending(self):
        with patch.object(background, "_save") as save, patch.object(background, "pending_work", return_value={}), patch.object(
            bindings, "bind_units_by_common_code"
        ) as bind:
            bindings.bind_units_later()
            bind.assert_not_called()
            save.assert_called_once_with({"unit_bindings": ""})
            self.assertIsNone(background.works()["unit_bindings"](""))
            bind.assert_called_once_with()

    def test_initial_sets_carry_official_names(self):
        import json
        from pathlib import Path

        from trebelge.codelists import tax_exemption_reasons

        code_lists = Path(hooks.__file__).parent / "code_lists"
        official = tax_exemption_reasons()
        rows = json.loads((code_lists / "ubl_tr_taxexemptionreasoncode.json").read_text())
        missing = [r["name"] for r in rows if official.get(r["name"], {}).get("name") and not r.get("taxexemptionreasoncodename")]
        self.assertEqual(missing, [])
        withholding = json.loads((code_lists / "ubl_tr_withholdingtaxcode.json").read_text())
        self.assertTrue(any(r.get("description") for r in withholding))
