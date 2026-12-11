"""E1: File.content_hash is indexed (Property Setter search_index in trebelge/custom/file.json), so the
e-Belge file upload finds already kept files in one query. Frappe syncs customization files after the
patches and applies their schema only when they have custom fields; so the same Property Setter is set
here first and the table synced (``updatedb`` adds only what is missing: running it again changes
nothing)."""

import frappe
from frappe.custom.doctype.property_setter.property_setter import make_property_setter


def execute() -> None:
    make_property_setter("File", "content_hash", "search_index", "1", "Check", validate_fields_for_doctype=False)
    frappe.clear_cache(doctype="File")
    frappe.db.updatedb("File")
