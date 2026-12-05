# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Sending a Sales Invoice as e-Fatura or e-Arşiv through the company's Entegratör, the same way
for every integrator: the integrator app gives only its web service (trebelge.integrators).

- ``send_sales_invoice`` queues a submitted invoice on a "TR GIB Giden e-Belge" record, once the
  chosen integrator may send its type (``may_send``). An integrator that does not number gets
  its number here, as the GİB Portal would; the ETTN is kept for every attempt.
- ``process`` (background job) builds the UBL-TR, checks it against GİB's XSD and schematron and
  hands it to the integrator. Before an invoice is sent again the integrator is asked whether it
  already holds it (an earlier answer lost), so it is never issued twice. What is sent is kept
  first (trebelge.archive). The number goes into the invoice's Fatura No.
- ``check_open`` (scheduler) asks the integrator about sent invoices.

No HTTP call happens inside a document event or a web request; both run on a worker.
"""

from __future__ import annotations

import uuid

import frappe
from frappe import _
from frappe.utils import add_to_date, get_datetime, now_datetime

from trebelge.closed import refuse_closed
from trebelge.integrators import Integrator, Outgoing

RECORD = "TR GIB Giden e-Belge"
QUEUED, SENT, FAILED = "Kuyrukta", "Gönderildi", "Hata"
STATUS_INTERVAL_MINUTES = 25
STATUS_BATCH = 100
SAVEPOINT = "trebelge_sending"
COMMERCIAL = "TICARIFATURA"  # the buyer may still accept or reject it once it is delivered
# Records of documents no integrator sends, so none is asked about them: a GİB Portal package
# (trebelge.portal) and a document sent from another system, matched by "Eşleştir" (trebelge.assign_sent).
PORTAL, MATCHED = "gib_portal", "eslestir"
NO_STATUS = (PORTAL, MATCHED)
LINK_FIELDS = {"Sales Invoice": "sales_invoice", "Delivery Note": "delivery_note"}


def record_without_integrator(source, kind: str, document_type: str, status: str, number: str, ettn: str, profile: str):
    """The sending record of ``source`` (Sales Invoice, Delivery Note) when no integrator sends it
    (``kind``: PORTAL or MATCHED). Its archive copies hold the e-Belge's XML and PDF."""
    return frappe.get_doc(
        {
            "doctype": RECORD,
            LINK_FIELDS[source.doctype]: source.name,
            "company": source.company,
            "customer": source.get("customer"),
            "integrator": kind,
            "status": status,
            "document_type": document_type,
            "profile_id": profile,
            "invoice_number": number,
            "ettn": ettn,
            "sent_at": now_datetime(),
        }
    ).insert(ignore_permissions=True)


# Entry point ------------------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def send_sales_invoice(sales_invoice: str) -> str:
    """Queue a submitted Sales Invoice for its integrator; returns the record."""
    from trebelge import portal, series

    si = frappe.get_doc("Sales Invoice", sales_invoice)
    si.check_permission("submit")
    if si.docstatus != 1:
        frappe.throw(_("Yalnız onaylanmış faturalar gönderilebilir."), title=_("e-Belge"))
    refuse_closed(si)
    document_type = series.document_type(si)
    key, integrator = _integrator(si.company, document_type)

    name = frappe.db.get_value(RECORD, {"sales_invoice": si.name})
    record = frappe.get_doc(RECORD, name) if name else frappe.new_doc(RECORD)
    if name and record.status != FAILED:
        frappe.throw(_("{0} zaten gönderimde: {1}.").format(si.name, _(record.status)), title=_("e-Belge"))
    if not record.ettn:
        record.ettn = str(uuid.uuid4()).upper()
    if not integrator.assigns_numbers and not record.invoice_number:
        record.invoice_number = portal.assign_number(si, _("e-Belge"))
    record.update(
        {
            "sales_invoice": si.name,
            "company": si.company,
            "customer": si.customer,
            "integrator": key,
            "document_type": document_type,
            "status": QUEUED,
            "error": None,
        }
    )
    record.save(ignore_permissions=True)
    frappe.enqueue("trebelge.sending.process", queue="long", record=record.name, enqueue_after_commit=True)
    return record.name


@frappe.whitelist()
def sends(company: str) -> bool:
    """Does ``company``'s integrator send invoices by web service (the "Entegratöre Gönder" button)?"""
    from trebelge.integrators import SETTINGS_DOCTYPE, may_send
    from trebelge.series import EARSIV, EFATURA

    frappe.has_permission("Sales Invoice", "read", throw=True)
    key = frappe.db.get_value(SETTINGS_DOCTYPE, {"company": company}, "integrator")
    if not key:
        return False
    try:
        integrator = _load(key, company)
    except frappe.ValidationError:
        return False
    if type(integrator).send_invoice is Integrator.send_invoice:
        return False
    return any(may_send(company, document_type, key, "Sales Invoice") for document_type in (EFATURA, EARSIV))


# Worker -----------------------------------------------------------------------------------------


def process(record: str) -> None:
    """Build, check and send one queued invoice (background job)."""
    doc = frappe.get_doc(RECORD, record)
    if doc.status != QUEUED:
        return
    frappe.db.savepoint(SAVEPOINT)
    try:
        _send(doc)
    except Exception as e:
        frappe.db.rollback(save_point=SAVEPOINT)
        frappe.log_error(title=_("e-Belge gönderimi: {0}").format(doc.name))
        doc.reload()
        doc.update({"status": FAILED, "error": str(e) or type(e).__name__})
        doc.save(ignore_permissions=True)


def _send(doc) -> None:
    from trebelge import archive

    si = frappe.get_doc("Sales Invoice", doc.sales_invoice)
    key, integrator = _integrator(si.company, doc.document_type)
    if key != doc.integrator:
        frappe.throw(_("{0} için Entegratör değişti; faturayı yeniden gönderin.").format(si.company), title=_("e-Belge"))
    outgoing = outgoing_invoice(si, doc, integrator)
    # An attempt whose answer never came: the integrator may hold the invoice already. (One
    # it accepted that failed later at GİB is sent again with its number and ETTN.)
    unanswered = doc.attempted_at and (not doc.sent_at or get_datetime(doc.attempted_at) > get_datetime(doc.sent_at))
    number = integrator.find_invoice(outgoing) if unanswered else None
    if not number:
        archive.keep_sent(doc, si.name, outgoing)
        # The integrator may have it from here on: asked before the next attempt.
        doc.db_set("attempted_at", now_datetime())
        # The copy and the attempt stay, whatever happens to this job while it is being sent.
        if not frappe.in_test:
            frappe.db.commit()
        frappe.db.savepoint(SAVEPOINT)
        number = integrator.send_invoice(outgoing)
    doc.update(
        {
            "status": SENT,
            "profile_id": outgoing.profile,
            "invoice_number": number,
            "receiver_alias": outgoing.receiver_alias,
            "sent_at": now_datetime(),
            "error": None,
        }
    )
    doc.save(ignore_permissions=True)
    archive.write_number(doc, number)
    _write_number(si, number)


def outgoing_invoice(si, doc, integrator: Integrator) -> Outgoing:
    """The UBL-TR of ``si`` as the integrator gets it, checked against GİB's rules."""
    from trebelge import aliases, series
    from trebelge.integrators import SETTINGS_DOCTYPE
    from trebelge.outgoing import export
    from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned
    from trebelge.outgoing.preview import invoice_profile
    from trebelge.outgoing.sales_invoice import ELECTRONIC, buyer_contact, make_ubl_invoice, sending_type

    profile = invoice_profile(si)
    row = series.document_series(si)
    number = doc.invoice_number or series.placeholder(row, si.posting_date)
    # The integrator numbers it only the first time; a number once given stays.
    prefix = row.prefix if integrator.assigns_numbers and not doc.invoice_number else None
    if frappe.db.exists("UBL TR Invoice", doc.ettn):  # left from an earlier attempt
        frappe.delete_doc("UBL TR Invoice", doc.ettn, force=True, ignore_permissions=True)
    ubl = make_ubl_invoice(si.name, number, profile, _original_number(si) if si.is_return else None, ettn=doc.ettn)
    xml = invoice_xml(ubl, xslt=series.series_template(row))
    problems, _expected = validate_unsigned(xml, profile)
    if problems:
        frappe.throw("<br>".join(frappe.utils.escape_html(f.message) for f in problems[:20]), title=_("GİB doğrulama hataları"))

    efatura = doc.document_type == series.EFATURA
    if profile == export.EXPORT_PROFILE:  # to the Ministry of Trade's customs mailbox
        receiver_tax_id, receiver_alias = export.GTB_VKN, export.GTB_ALIAS
    else:
        receiver_tax_id = (si.get("tax_id") or frappe.db.get_value("Customer", si.customer, "tax_id") or "").strip()
        receiver_alias = aliases.receiver_alias(si) if efatura else None
        if efatura and not receiver_alias:
            frappe.throw(_("{0} carisinin e-Fatura posta kutusu yok.").format(si.customer), title=_("Posta Kutusu"))
    email = buyer_contact(si)[0] if not efatura and sending_type(si) == ELECTRONIC else None
    return Outgoing(
        document_type=doc.document_type,
        profile=profile,
        xml=xml,
        ettn=doc.ettn,
        number=number,
        prefix=prefix,
        sender_tax_id=(frappe.get_cached_value("Company", si.company, "tax_id") or "").strip(),
        sender_alias=frappe.db.get_value(SETTINGS_DOCTYPE, {"company": si.company}, "efatura_sender_alias") if efatura else None,
        receiver_tax_id=receiver_tax_id,
        receiver_alias=receiver_alias,
        emails=[email] if email else [],
        template=row.template,
    )


# Status -----------------------------------------------------------------------------------------


def check_open() -> None:
    """Scheduler: ask the integrators about sent invoices not asked recently; a commercial
    invoice also after delivery, until the buyer answers."""
    cutoff = add_to_date(now_datetime(), minutes=-STATUS_INTERVAL_MINUTES)
    names = frappe.get_all(
        RECORD,
        filters={"status": ["in", (SENT, "Tamamlandı")], "integrator": ["not in", NO_STATUS]},
        or_filters=[["checked_at", "<", cutoff], ["checked_at", "is", "not set"]],
        fields=["name", "status", "profile_id"],
        order_by="checked_at asc",
        limit=STATUS_BATCH,
    )
    for row in names:
        if row.status == "Tamamlandı" and row.profile_id != COMMERCIAL:
            continue
        try:
            refresh(row.name)
        except Exception:
            frappe.log_error(title=_("e-Belge durum sorgusu: {0}").format(row.name))


def refresh(record: str) -> str:
    doc = frappe.get_doc(RECORD, record)
    status = _load(doc.integrator, doc.company).invoice_status(doc.document_type, doc.profile_id, doc.ettn)
    doc.update(
        {"status": status.status, "status_code": status.code, "status_description": status.description, "checked_at": now_datetime()}
    )
    doc.save(ignore_permissions=True)
    return doc.status


# Helpers ----------------------------------------------------------------------------------------


def _integrator(company: str, document_type: str) -> tuple[str, Integrator]:
    """(id, instance) of the company's integrator, when it may send ``document_type`` here."""
    from trebelge.integrators import SETTINGS_DOCTYPE, may_send

    key = frappe.db.get_value(SETTINGS_DOCTYPE, {"company": company}, "integrator")
    if not key:
        frappe.throw(_("{0} için Entegratör seçilmemiş.").format(company), title=_("e-Belge"))
    may_send(company, document_type, key, "Sales Invoice", throw=True)
    integrator = _load(key, company)
    if type(integrator).send_invoice is Integrator.send_invoice:
        frappe.throw(_("{0} faturayı web servisle göndermiyor.").format(integrator.label or key), title=_("e-Belge"))
    return key, integrator


def _load(key: str, company: str) -> Integrator:
    from trebelge.integrators import integrators

    path = integrators().get(key)
    if not path:
        frappe.throw(_("{0} entegratörü kurulu değil.").format(key), title=_("e-Belge"))
    return frappe.get_attr(path)(company)


def _original_number(si) -> str:
    from trebelge import portal

    number = (frappe.db.get_value("Sales Invoice", si.return_against, portal.NUMBER_FIELD) or "").strip()
    if not number:
        frappe.throw(_("İade edilen faturanın ({0}) e-belge numarası yok.").format(si.return_against), title=_("e-Belge"))
    return number


def _write_number(si, number: str) -> None:
    """The number into the invoice's Fatura No; one another invoice holds is reported, not
    written (the invoice is sent either way)."""
    from trebelge import portal

    field = portal.NUMBER_FIELD
    if not si.meta.has_field(field) or (si.get(field) or "").strip() == number:
        return
    holder = frappe.db.get_value("Sales Invoice", {field: number, "name": ["!=", si.name]}, "name")
    if holder:
        message = _("Entegratör {0} numarasını verdi ama bu numara {1} faturasında; seri sayacını kontrol edin.").format(number, holder)
        si.add_comment("Comment", message)
        frappe.log_error(title=_("Fatura numarası çakışması: {0}").format(number), message=message)
        return
    si.db_set(field, number)
