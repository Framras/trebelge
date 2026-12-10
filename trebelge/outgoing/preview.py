# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Preview the UBL-TR XML of a Sales Invoice or Delivery Note without saving anything."""

from __future__ import annotations

import frappe
from frappe import _

from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned
from trebelge.outgoing.sales_invoice import make_ubl_invoice
from trebelge.series import series_problem

# A preview carries no number: the document is built and checked with a placeholder (GİB's schema
# requires one), and the placeholder is shown as NO_NUMBER. The integrator gives the real number.
PREVIEW_PREFIX = "TSK"
NO_NUMBER = "-"
CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"


def without_number(xml: bytes, *placeholders: str | None) -> bytes:
    """``xml`` with the placeholder numbers shown as NO_NUMBER."""
    from lxml import etree

    placeholders = {p for p in placeholders if p}
    root = etree.fromstring(xml)
    for element in root.iter(f"{{{CBC}}}ID"):
        if (element.text or "").strip() in placeholders:
            element.text = NO_NUMBER
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def original_number(si) -> str | None:
    """The returned invoice's own e-Belge number, when it has one."""
    from trebelge import portal

    if not si.get("return_against"):
        return None
    return (frappe.db.get_value("Sales Invoice", si.return_against, portal.NUMBER_FIELD) or "").strip() or None


# On Sales Invoice (the choice) and, as its default: Customer, Customer Group (per company), series.
# A Link to UBL TR ProfileID; the rules are in trebelge.scenarios.
SCENARIO = "efatura_scenario"


def invoice_profile(si) -> str:
    from trebelge.scenarios import invoice_profile as profile

    return profile(si)


def default_scenario(si) -> str:
    """The customer's scenario, else its group's for the company, else the series', else TICARIFATURA."""
    from trebelge.scenarios import DEFAULT_PROFILE, chosen

    return chosen(frappe._dict(si.as_dict(), **{SCENARIO: None})) or DEFAULT_PROFILE


def _group_scenario(customer_group: str | None, company: str) -> str | None:
    """From the group's row of the company, where ERPNext keeps the group's accounts."""
    return customer_group and frappe.db.get_value(
        "Party Account", {"parenttype": "Customer Group", "parent": customer_group, "company": company}, SCENARIO
    )


def _series_scenario(doc, document_type: str = "e-Fatura") -> str | None:
    """From the document's e-Belge series of ``document_type``, else the company's default one."""
    from trebelge.series import FIELD, company_series

    rows = [row for row in company_series(doc.company) if row.document_type == document_type]  # default first
    row = next((row for row in rows if row.prefix == doc.get(FIELD)), None) or (rows[0] if rows else None)
    return row and row.get(SCENARIO)


def fill_scenario(doc, method=None) -> None:
    """validate on Sales Invoice: the default scenario unless another is chosen (a former Ticari / Temel
    becomes its code); a return keeps only a scenario GİB allows returns in."""
    from trebelge.scenarios import profile_of, profile_rule

    doc.set(SCENARIO, profile_of(doc.get(SCENARIO)))
    if doc.is_return:
        if doc.get(SCENARIO) and not profile_rule(doc.get(SCENARIO)).allows_return:
            doc.set(SCENARIO, None)
    elif doc.customer and not doc.get(SCENARIO):
        doc.set(SCENARIO, default_scenario(doc))


@frappe.whitelist(methods=["POST"])
def preview_sales_invoice_xml(sales_invoice: str) -> dict:
    si = frappe.get_doc("Sales Invoice", sales_invoice)
    si.check_permission("read")
    profile = invoice_profile(si)
    year = str(si.posting_date)[:4]
    invoice_id = f"{PREVIEW_PREFIX}{year}000000001"
    original_id = (original_number(si) or f"{PREVIEW_PREFIX}{year}000000000") if si.is_return else None

    savepoint = "trebelge_preview"
    frappe.db.savepoint(savepoint)
    try:
        xml = invoice_xml(make_ubl_invoice(si.name, invoice_id, profile, original_id))
    finally:
        frappe.db.rollback(save_point=savepoint)

    errors, expected = validate_unsigned(xml, profile)
    return {
        "xml": without_number(xml, invoice_id, original_id if (original_id or "").startswith(PREVIEW_PREFIX) else None).decode("utf-8"),
        "profile": profile,
        "document_id": NO_NUMBER,
        "series_problem": series_problem(si),
        "errors": [{"location": f.location, "message": f.message} for f in errors],
        "expected": [_("e-İmza alanı boş; imzayı entegratör ekler.")] if expected else [],
    }


@frappe.whitelist(methods=["POST"])
def preview_delivery_note_xml(delivery_note: str) -> dict:
    from trebelge.outgoing.delivery_note import make_ubl_despatch
    from trebelge.outgoing.despatch_xml import despatch_xml
    from trebelge.scenarios import despatch_profile

    dn = frappe.get_doc("Delivery Note", delivery_note)
    dn.check_permission("read")
    despatch_id = f"{PREVIEW_PREFIX}{str(dn.posting_date)[:4]}000000001"
    profile = despatch_profile(dn)

    savepoint = "trebelge_preview"
    frappe.db.savepoint(savepoint)
    try:
        xml = despatch_xml(make_ubl_despatch(dn.name, despatch_id))
    finally:
        frappe.db.rollback(save_point=savepoint)

    errors, expected = validate_unsigned(xml, profile)
    return {
        "xml": without_number(xml, despatch_id).decode("utf-8"),
        "profile": profile,
        "document_id": NO_NUMBER,
        "series_problem": series_problem(dn),
        "errors": [{"location": f.location, "message": f.message} for f in errors],
        "expected": [_("e-İmza alanı boş; imzayı entegratör ekler.")] if expected else [],
    }
