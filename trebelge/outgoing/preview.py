# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Preview the UBL-TR XML of a Sales Invoice or Delivery Note without saving anything."""

from __future__ import annotations

import frappe
from frappe import _

from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned
from trebelge.outgoing.sales_invoice import make_ubl_invoice
from trebelge.series import series_problem

# Placeholder numbers; the integrator assigns the real ones when the invoice is sent.
PREVIEW_PREFIX = "TSK"


def preview_profile(customer: str, is_return: bool) -> str:
    """Profile the integrator would most likely use: e-Fatura for registered users, else e-Arşiv."""
    if not frappe.db.get_value("Customer", customer, "is_efatura_user"):
        return "EARSIVFATURA"
    return "TEMELFATURA" if is_return else "TICARIFATURA"


def invoice_profile(si) -> str:
    """Profile for a Sales Invoice: IHRACAT for goods export (exemption code 301), else as above."""
    from trebelge.outgoing import export
    from trebelge.outgoing.sales_invoice import _exemptions

    if export.is_export(_exemptions(si)):
        return export.EXPORT_PROFILE
    return preview_profile(si.customer, si.is_return)


@frappe.whitelist(methods=["POST"])
def preview_sales_invoice_xml(sales_invoice: str) -> dict:
    si = frappe.get_doc("Sales Invoice", sales_invoice)
    si.check_permission("read")
    profile = invoice_profile(si)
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
        "document_id": invoice_id,
        "series_problem": series_problem(si),
        "errors": [{"location": f.location, "message": f.message} for f in errors],
        "expected": [_("e-İmza alanı boş; imzayı entegratör ekler.")] if expected else [],
    }


@frappe.whitelist(methods=["POST"])
def preview_delivery_note_xml(delivery_note: str) -> dict:
    from trebelge.outgoing.delivery_note import DESPATCH_PROFILE, make_ubl_despatch
    from trebelge.outgoing.despatch_xml import despatch_xml

    dn = frappe.get_doc("Delivery Note", delivery_note)
    dn.check_permission("read")
    despatch_id = f"{PREVIEW_PREFIX}{str(dn.posting_date)[:4]}000000001"

    savepoint = "trebelge_preview"
    frappe.db.savepoint(savepoint)
    try:
        xml = despatch_xml(make_ubl_despatch(dn.name, despatch_id))
    finally:
        frappe.db.rollback(save_point=savepoint)

    errors, expected = validate_unsigned(xml, DESPATCH_PROFILE)
    return {
        "xml": xml.decode("utf-8"),
        "profile": DESPATCH_PROFILE,
        "document_id": despatch_id,
        "series_problem": series_problem(dn),
        "errors": [{"location": f.location, "message": f.message} for f in errors],
        "expected": [_("e-İmza alanı boş; imzayı entegratör ekler.")] if expected else [],
    }
