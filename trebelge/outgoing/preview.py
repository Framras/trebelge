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


SCENARIO = "efatura_scenario"  # on Customer (the default) and Sales Invoice (the choice)
SCENARIO_PROFILES = {"Ticari": "TICARIFATURA", "Temel": "TEMELFATURA"}


def invoice_profile(si) -> str:
    """Profile for a Sales Invoice: IHRACAT for goods export (exemption code 301), e-Arşiv for a
    customer not registered for e-Fatura, TEMELFATURA for a return, else the scenario chosen on
    the invoice or, when empty, the customer's (Ticari unless set)."""
    from trebelge.outgoing import export
    from trebelge.outgoing.sales_invoice import _exemptions

    if export.is_export(_exemptions(si)):
        return export.EXPORT_PROFILE
    if not frappe.db.get_value("Customer", si.customer, "is_efatura_user"):
        return "EARSIVFATURA"
    if si.is_return:
        return "TEMELFATURA"
    return SCENARIO_PROFILES[si.get(SCENARIO) or _customer_scenario(si.customer)]


def _customer_scenario(customer: str) -> str:
    return frappe.db.get_value("Customer", customer, SCENARIO) or "Ticari"


def fill_scenario(doc, method=None) -> None:
    """validate on Sales Invoice: the customer's scenario unless another is chosen; none on a return."""
    if doc.is_return:
        doc.set(SCENARIO, None)
    elif doc.customer and not doc.get(SCENARIO):
        doc.set(SCENARIO, _customer_scenario(doc.customer))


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
