# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from frappe.tests import UnitTestCase

from trebelge import hooks


class TestInstall(UnitTestCase):
    def test_code_lists_load_on_install(self):
        """A new install must not wait for its first migrate to have GİB's code lists."""
        self.assertTrue(hooks.after_migrate)
        self.assertEqual(list(hooks.after_install), list(hooks.after_migrate))

    def test_fixtures_carry_official_names(self):
        """Frappe loads fixtures after after_install; a fixture without the name would blank it."""
        import json
        from pathlib import Path

        from trebelge.codelists import tax_exemption_reasons

        fixtures = Path(hooks.__file__).parent / "fixtures"
        official = tax_exemption_reasons()
        rows = json.loads((fixtures / "ubl_tr_taxexemptionreasoncode.json").read_text())
        missing = [r["name"] for r in rows if official.get(r["name"], {}).get("name") and not r.get("taxexemptionreasoncodename")]
        self.assertEqual(missing, [])
        withholding = json.loads((fixtures / "ubl_tr_withholdingtaxcode.json").read_text())
        self.assertTrue(any(r.get("description") for r in withholding))
