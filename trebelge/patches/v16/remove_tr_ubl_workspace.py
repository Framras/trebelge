"""The old private workspace "TR UBL" is gone from trebelge; e-Belge is the one menu.

Migrate removes a standard public workspace whose file is gone, but not this private one, so it is
removed here: one menu record, no data."""

import frappe


def execute() -> None:
    frappe.delete_doc_if_exists("Workspace", "TR UBL")
