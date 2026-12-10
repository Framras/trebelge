"""D1: the side of a tax (sales / purchase) is the Tax Category's e-Belge Yönü; "GİB Alış Şablonu"
on Item Tax Template is retired. The Custom Field is deleted, so the form no longer shows it;
Frappe keeps the column and its values. Carrying the marks over to the categories is recorded here
and done on the background runner (trebelge.tax_direction.convert_purchase_marks), never inside
migrate."""

import frappe

FIELD = "Item Tax Template-gib_purchase_template"


def execute() -> None:
    from trebelge.background import add

    add("purchase_marks")
    if frappe.db.exists("Custom Field", FIELD):
        frappe.delete_doc("Custom Field", FIELD, ignore_permissions=True, force=True)
