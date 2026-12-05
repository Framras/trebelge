"""C4: the GİB code fields on ERPNext doctypes are replaced by the code lists' bindings
(patches bind_payment_means and bind_tax_codes, which run before this one, copied their values).

The Custom Fields are deleted, so the forms no longer show them. Frappe keeps the columns and
their values in the database.
"""

import frappe

FIELDS = (
    "Mode of Payment-gib_payment_means",
    "Item Tax Template-gib_tax_exemption_reason",
    "Item Tax Template-gib_withholding_code",
)


def execute() -> None:
    for name in FIELDS:
        if frappe.db.exists("Custom Field", name):
            frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)
