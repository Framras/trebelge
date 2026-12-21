"""The ÜTS fields of Item and Sales Invoice Item, and their tab, belong to trsbuts.

The Custom Fields are deleted, so the forms no longer show them. Frappe keeps the columns and their values in
the database; trsbuts takes them over from there (its patch take_ids_from_trebelge).
"""

import frappe

FIELDS = (
	"Item-gib_tracking_kind",
	"Item-uts_tab",
	"Sales Invoice Item-gib_tracking_ids",
	"Sales Invoice Item-gib_tracking_kind",
	"Sales Invoice Item-uts_tab",
)


def execute() -> None:
	for name in FIELDS:
		# Only ours: another app may have a field of the same name.
		if frappe.db.get_value("Custom Field", name, "module") == "Trebelge":
			frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)
