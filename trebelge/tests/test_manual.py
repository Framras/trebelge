# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import re
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import hooks, manual

PAGES = Path(frappe.get_app_path("trebelge", "www"))


class TestManual(UnitTestCase):
    def test_every_help_item_and_link_has_a_page(self):
        routes = {item["route"] for item in hooks.standard_help_items}
        for page in (PAGES / "kilavuz").glob("*.md"):
            routes |= set(re.findall(r"\]\((/kilavuz/e-belge[^)#]*)", page.read_text()))
        for route in routes:
            with self.subTest(route=route):
                self.assertTrue((PAGES / f"{route.strip('/')}.md").exists())

    def test_only_erpnext_users_may_read_it(self):
        with patch.object(frappe, "get_cached_value", return_value="Website User"):
            self.assertRaises(frappe.PermissionError, manual.get_context, frappe._dict(path="kilavuz/e-belge"))
