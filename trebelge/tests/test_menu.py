import json
from pathlib import Path

import frappe
from frappe.modules import scrub
from frappe.tests import IntegrationTestCase

APP = Path(frappe.get_app_path("trebelge"))
SIDEBAR = APP / "trebelge/sidebar/e_belge/e_belge.json"
WORKSPACE = APP / "trebelge/workspace/e_belge/e_belge.json"
DOCK = APP / "dock/trebelge/trebelge.json"


def _exists(doctype: str, name: str) -> bool:
    """In the site, or defined in an app's files (for an app not installed on the test site)."""
    if frappe.db.exists(doctype, name):
        return True
    folder = {"DocType": "doctype", "Page": "page", "Workspace": "workspace"}.get(doctype)
    return bool(folder) and any(APP.glob(f"*/{folder}/{scrub(name)}/{scrub(name)}.json"))


class TestMenu(IntegrationTestCase):
    def test_every_menu_entry_opens_something_that_exists(self):
        """A renamed or removed DocType/page must not leave a dead menu entry."""
        items = json.loads(SIDEBAR.read_text())["items"]
        for item in items:
            if item["type"] != "Link":
                continue
            with self.subTest(item=item["label"]):
                doctype = "Page" if item["link_type"] == "Page" else item["link_type"]
                self.assertTrue(_exists(doctype, item["link_to"]), item["link_to"])

    def test_the_rail_opens_the_menu(self):
        sidebar = json.loads(SIDEBAR.read_text())["name"]
        self.assertIn(sidebar, [item["link_to"] for item in json.loads(DOCK.read_text())["items"]])

    def test_every_workspace_shortcut_and_card_link_opens_something_that_exists(self):
        workspace = json.loads(WORKSPACE.read_text())
        targets = [(row["type"], row["link_to"]) for row in workspace["shortcuts"]]
        targets += [(row["link_type"], row["link_to"]) for row in workspace["links"] if row["type"] == "Link"]
        for doctype, name in targets:
            with self.subTest(target=name):
                self.assertTrue(_exists(doctype, name), name)

    def test_every_received_and_sent_type_has_its_own_entry(self):
        """e-Belge is the one menu: each document type opens its list already filtered."""
        entries = [json.loads(item["filters"]) for item in json.loads(SIDEBAR.read_text())["items"] if item.get("filters")]

        def opens(entry: list, doctype: str, option: str) -> bool:
            return all(
                f[0] == doctype
                and f[1] == "document_type"
                and {"=": option == f[3], "!=": option != f[3], "in": option in f[3]}[f[2]]
                for f in entry
            )

        for doctype in ("TR GIB Gelen e-Belge", "TR GIB Giden e-Belge"):
            options = frappe.get_meta(doctype).get_field("document_type").options.split("\n")
            with self.subTest(doctype=doctype):
                for option in filter(None, options):
                    self.assertTrue(any(opens(entry, doctype, option) for entry in entries), f"{doctype}: {option}")

    def test_shortcut_counts_filter_on_existing_fields(self):
        for row in json.loads(WORKSPACE.read_text())["shortcuts"]:
            if not row.get("stats_filter"):
                continue
            meta = frappe.get_meta(row["link_to"])
            for field in json.loads(row["stats_filter"]):
                with self.subTest(shortcut=row["label"], field=field):
                    self.assertTrue(field in ("docstatus", "name") or meta.has_field(field), field)

    def test_the_home_page_shows_every_shortcut(self):
        workspace = json.loads(WORKSPACE.read_text())
        shown = {b["data"]["shortcut_name"] for b in json.loads(workspace["content"]) if b["type"] == "shortcut"}
        self.assertEqual(shown, {row["label"] for row in workspace["shortcuts"]})
