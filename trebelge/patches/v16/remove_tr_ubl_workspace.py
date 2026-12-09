"""The old private workspace "TR UBL" is gone from trebelge; e-Belge is the one menu.

Migrate removes a standard public workspace whose file is gone, but not this private one, so it is
removed here: menu records only, no data.

Sites that used it before Frappe's new sidebar also hold a "Workspace Sidebar" archive of the old
navigation named after it, and archive rows can point at it. Frappe refuses to delete a workspace
that an archive row links to, so the archive of this workspace and the rows naming it go first. The
workspace's own on_trash removes it from the new sidebars."""

import frappe

WORKSPACE = "TR UBL"


def execute() -> None:
    if not frappe.db.exists("Workspace", WORKSPACE):
    	return

    frappe.delete_doc_if_exists("Workspace Sidebar", WORKSPACE)
    frappe.db.delete("Workspace Sidebar Item", {"link_type": "Workspace", "link_to": WORKSPACE})
    frappe.delete_doc("Workspace", WORKSPACE, ignore_permissions=True)
