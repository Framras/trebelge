# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Preview the UBL-TR XML of a Sales Invoice without saving anything."""

from __future__ import annotations

import frappe
from frappe import _

from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned
from trebelge.outgoing.sales_invoice import make_ubl_invoice

# Placeholder numbers; the integrator assigns the real ones when the invoice is sent.
PREVIEW_PREFIX = "TSK"


def preview_profile(customer: str, is_return: bool) -> str:
    """Profile the integrator would most likely use: e-Fatura for registered users, else e-Arşiv."""
    if not frappe.db.get_value("Customer", customer, "is_efatura_user"):
        return "EARSIVFATURA"
    return "TEMELFATURA" if is_return else "TICARIFATURA"


@frappe.whitelist(methods=["POST"])
def preview_sales_invoice_xml(sales_invoice: str) -> dict:
    si = frappe.get_doc("Sales Invoice", sales_invoice)
    si.check_permission("read")
    profile = preview_profile(si.customer, si.is_return)
    year = str(si.posting_date)[:4]
    invoice_id = f"{PREVIEW_PREFIX}{year}000000001"
    original_id = f"{PREVIEW_PREFIX}{year}000000000" if si.is_return else None

    savepoint = "trebelge_preview"
    frappe.db.savepoint(savepoint)
    try:
        xml = invoice_xml(make_ubl_invoice(si.name, invoice_id, profile, original_id))
    finally:
        frappe.db.rollback(save_point=savepoint)

    errors, expected = validate_unsigned(xml, profile)
    return {
        "xml": xml.decode("utf-8"),
        "profile": profile,
        "invoice_id": invoice_id,
        "errors": [{"location": f.location, "message": f.message} for f in errors],
        "expected": [_("e-İmza alanı boş; imzayı entegratör ekler.")] if expected else [],
    }
