# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from frappe.tests import UnitTestCase

from trebelge import hooks


class TestHooks(UnitTestCase):
    def test_trtaxoffices_is_required(self):
        """The writers read vergi_dairesi, a trtaxoffices field; installing without it must fail."""
        self.assertIn("trtaxoffices", hooks.required_apps)
