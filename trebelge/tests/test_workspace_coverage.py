# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import glob
import json
import os

import frappe
from frappe.tests import UnitTestCase

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _json(path: str) -> dict:
    with open(os.path.join(APP, path)) as f:
        return json.load(f)


class TestWorkspaceCoverage(UnitTestCase):
    """Every trebelge DocType and Report is reachable from the e-Belge sidebar or workspace."""

    def test_everything_has_an_entry(self):
        sidebar = _json("trebelge/sidebar/e_belge/e_belge.json")
        workspace = _json("trebelge/workspace/e_belge/e_belge.json")
        linked = {item.get("link_to") for item in sidebar["items"]}
        linked |= {link.get("link_to") for link in workspace["links"]}
        linked |= {shortcut.get("link_to") for shortcut in workspace["shortcuts"]}
        missing = []
        for kind in ("doctype", "report"):
            for path in glob.glob(os.path.join(APP, "trebelge", kind, "*", "*.json")):
                with open(path) as f:
                    doc = json.load(f)
                if doc.get("doctype") in ("DocType", "Report") and not doc.get("istable") and doc["name"] not in linked:
                    missing.append(doc["name"])
        self.assertEqual(missing, [])

    def test_sidebar_is_loaded(self):
        if not frappe.db.exists("Sidebar", "e-Belge"):
            self.skipTest("sidebar not synced on this site")
        sidebar = _json("trebelge/sidebar/e_belge/e_belge.json")
        rows = frappe.get_all("Sidebar Item", filters={"parent": "e-Belge"}, pluck="link_to")
        self.assertEqual(len(rows), len(sidebar["items"]))
