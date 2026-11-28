# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""SGK is an InvoiceTypeCode in GİB's code list, not a ProfileID; remove the wrong ProfileID row.

UBL TR documents store ProfileID as text, so no link points at this record.
"""

import frappe


def execute() -> None:
    if frappe.db.exists("UBL TR ProfileID", "SGK"):
        frappe.delete_doc("UBL TR ProfileID", "SGK", ignore_permissions=True, force=True)
