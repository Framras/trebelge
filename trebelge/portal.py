# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""GİB Portal: e-Fatura the company uploads itself on GİB's e-Fatura portal ("Belge Yükle").

The company picks "GİB Portal" (id ``gib_portal``) as its Entegratör. A submitted e-Fatura then gets a signed ZIP
that the portal accepts as it is:

- the number comes from the invoice's series (prefix and starting counter on "Seriler"); trebelge
  continues after the highest number of that prefix and year already in "Fatura No", so numbers
  the company gave elsewhere (by hand, another integrator) are not reused, and each year starts
  again at 1. The number is written to "Fatura No".
- the XML is signed with the company's mali mühür (Sunucu İmzası, trebelge.signing) and zipped
  as ``<number>.zip`` holding ``<number>.xml``; the ZIP is attached to the invoice, and asking
  again gives the same file.

GİB's portal takes uploads only with the prefix "FYS" (it refuses others, also the account's own
"Fatura Ön Eki"); another prefix is allowed here but warned about. e-Arşiv invoices cannot be
uploaded as XML on GİB's e-Arşiv portal, so they are refused.
"""

from __future__ import annotations

import io
import re
import zipfile

import frappe
from frappe import _
from frappe.utils import cint

from trebelge.integrators import SETTINGS_DOCTYPE, Integrator

NAME = "gib_portal"
PORTAL_PREFIX = "FYS"
NUMBER_FIELD = "fatura_no"  # Sales Invoice → Fatura No (trtaxoffices)
# Where each document keeps its GİB number (fields from trtaxoffices).
NUMBER_FIELDS = {
    "Sales Invoice": NUMBER_FIELD,
    "Delivery Note": "custom_irsaliye_no",
    # İrsaliye Yanıtı sent by Doğrudan Entegrasyon: numbered on the incoming despatch it answers.
    "TR GIB Gelen Irsaliye": "receipt_number",
}


class GibPortal(Integrator):
    """The GİB Portal method; its sender mailbox comes from GİB's GB list alone."""

    label = "GİB Portal"

    def sender_aliases(self) -> dict[str, list[str]]:
        return {}


def warn_portal_prefix(settings) -> None:
    """Company settings: with GİB Portal, an e-Fatura series without the FYS prefix is warned about."""
    if settings.get("integrator") != NAME:
        return
    other = [row.prefix for row in settings.get("series") or [] if row.document_type == "e-Fatura" and row.prefix != PORTAL_PREFIX]
    if other:
        frappe.msgprint(
            _("GİB Portalı yalnız {0} önekli faturaları kabul ediyor; {1} serisiyle yükleme reddedilir.").format(
                PORTAL_PREFIX, ", ".join(other)
            ),
            title=_("GİB Portal"),
            indicator="orange",
        )


# Numbers --------------------------------------------------------------------------------------


def _counters(company: str, prefix: str, doctype: str = "Sales Invoice") -> dict[int, int]:
    """Highest counter per year of ``prefix`` in the company's numbers of ``doctype`` ("Fatura
    No", "İrsaliye No"; stray spaces ignored)."""
    field = NUMBER_FIELDS[doctype]
    if not frappe.get_meta(doctype).has_field(field):
        return {}
    numbers = frappe.get_all(doctype, filters={"company": company, field: ["like", f"%{prefix}%"]}, pluck=field)
    pattern = re.compile(rf"^{re.escape(prefix)}(\d{{4}})(\d{{9}})$")
    highest: dict[int, int] = {}
    for number in numbers:
        match = pattern.match((number or "").strip())
        if match:
            year, counter = int(match.group(1)), int(match.group(2))
            highest[year] = max(highest.get(year, 0), counter)
    return highest


def next_number(company: str, row, year: int, doctype: str = "Sales Invoice") -> str:
    """The next number of the series in ``year``: after the highest already used that year, and
    not below the starting counter in the series' first year; a later year starts at 1."""
    counters = _counters(company, row.prefix, doctype)
    first_year = not any(used < year for used in counters)
    floor = max(cint(row.start_counter), 1) if first_year else 1
    counter = max(counters.get(year, 0) + 1, floor)
    return f"{row.prefix}{year}{counter:09d}"


def assign_number(source, title: str) -> str:
    """Number a submitted document of its series (first time only; the caller keeps the number
    for every later attempt) and write it into its number field. A document that already has a
    number may have gone by another route, so it is refused."""
    from trebelge import series
    from trebelge.integrators import SETTINGS_DOCTYPE

    number_field = NUMBER_FIELDS[source.doctype]
    if (source.get(number_field) or "").strip():
        frappe.throw(
            _("Bu belgenin numarası zaten var ({0}); başka yoldan gönderilmiş olabilir.").format(source.get(number_field).strip()),
            title=title,
        )
    # One number at a time per company: lock its settings until this request ends.
    frappe.db.get_value(SETTINGS_DOCTYPE, {"company": source.company}, "name", for_update=True)
    number = next_number(source.company, series.document_series(source), cint(str(source.posting_date)[:4]), source.doctype)
    source.db_set(number_field, number)
    return number


# Export ---------------------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def portal_package(sales_invoice: str) -> dict:
    """"GİB Portal Paketi": the signed ZIP of a submitted e-Fatura, numbered on first request."""
    from trebelge import series, signing, xades
    from trebelge.gib_validation import validate_schematron, validate_xsd
    from trebelge.outgoing.invoice_xml import _is_signature_placeholder

    doc = frappe.get_doc("Sales Invoice", sales_invoice)
    doc.check_permission("write")
    if doc.docstatus != 1:
        frappe.throw(_("Yalnız onaylanmış faturalar GİB Portalına hazırlanır."), title=_("GİB Portal"))

    from trebelge.integrators import may_send

    may_send(doc.company, series.EFATURA, NAME, doc.doctype, throw=True)
    number = (doc.get(NUMBER_FIELD) or "").strip()
    if number:
        existing = frappe.db.get_value(
            "File",
            {"attached_to_doctype": "Sales Invoice", "attached_to_name": doc.name, "file_name": f"{number}.zip"},
            "file_url",
        )
        if existing:
            return {"number": number, "file_url": existing}
        frappe.throw(
            _("Bu faturanın numarası zaten var ({0}); başka yoldan gönderilmiş olabilir.").format(number),
            title=_("GİB Portal"),
        )

    if series.document_type(doc) != series.EFATURA:
        frappe.throw(
            _("e-Arşiv faturaları GİB Portalına XML olarak yüklenemez; e-Arşiv Portalında elle düzenlenir."),
            title=_("GİB Portal"),
        )
    row = series.document_series(doc)
    # One number at a time per company: lock its settings until this request ends.
    frappe.db.get_value(SETTINGS_DOCTYPE, {"company": doc.company}, "name", for_update=True)
    number = next_number(doc.company, row, cint(str(doc.posting_date)[:4]))

    xml = series._xml(doc, number, series.series_template(row))
    problems = [f for f in validate_xsd(xml) if not _is_signature_placeholder(f)] + validate_schematron(xml)
    if problems:
        frappe.throw("<br>".join(frappe.utils.escape_html(f.message) for f in problems), title=_("GİB doğrulama hataları"))
    with signing.server_signer(doc.company) as signer:
        signed = xades.sign(xml, signer)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{number}.xml", signed)
    doc.db_set(NUMBER_FIELD, number)
    file = frappe.get_doc(
        {
            "doctype": "File",
            "file_name": f"{number}.zip",
            "attached_to_doctype": "Sales Invoice",
            "attached_to_name": doc.name,
            "is_private": 1,
            "content": buffer.getvalue(),
        }
    ).insert(ignore_permissions=True)
    doc.add_comment("Info", _("GİB Portal paketi hazırlandı: {0}").format(number))
    return {"number": number, "file_url": file.file_url}
