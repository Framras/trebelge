# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from frappe.tests import UnitTestCase

from trebelge import hooks


class TestInstall(UnitTestCase):
    def test_code_lists_load_on_install(self):
        """A new install must not wait for its first migrate to have GİB's code lists."""
        self.assertTrue(hooks.after_migrate)
        self.assertEqual(list(hooks.after_install), list(hooks.after_migrate))
