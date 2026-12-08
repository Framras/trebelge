"""The company e-Belge settings get the draft banner message (Taslak Afiş Mesajı) of the field's
default where they have none, so the PDF preview keeps its banner after the field is added."""

import frappe

SETTINGS = "TR GIB eBelge Company Settings"


def execute():
    default = frappe.get_meta(SETTINGS).get_field("preview_banner").default
    if not default:
        return
    for name in frappe.get_all(SETTINGS, filters={"preview_banner": ["is", "not set"]}, pluck="name"):
        frappe.db.set_value(SETTINGS, name, "preview_banner", default, update_modified=False)
