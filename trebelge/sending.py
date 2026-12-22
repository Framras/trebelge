# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Outgoing e-documents, the same way for every integrator. trebelge never transfers a document
itself: it builds the UBL-TR, checks it, keeps it and its state, and hands it (``Outgoing``: the XML
and its envelope data) to the company's integrator app, which implements the transfer in both
directions (trebelge.integrators; received documents come back the same way, trebelge.received).

- A submitted Sales Invoice (e-Fatura, e-Arşiv), Purchase Invoice return (e-Fatura, e-Arşiv to the
  supplier), Delivery Note or Stock Entry (e-İrsaliye) is queued on a "TR GIB Giden e-Belge"
  record, named by its ETTN, once the chosen integrator may send its type (``may_send``). An
  integrator that does not number gets its number here, as the GİB Portal would.
- ``process`` (background job) builds the UBL-TR, checks it against GİB's XSD and schematron and
  hands it to the integrator. Before a document is sent again the integrator is asked whether it
  already holds it (an earlier answer lost), so it is never issued twice. What is sent is kept
  first (trebelge.archive). The number goes into the document's number field.
- ``check_open`` (scheduler) asks the integrator about sent documents; a signed e-Arşiv invoice is
  e-mailed to the buyer when the integrator leaves that to us; ``keep_signed_copies`` keeps the
  signed originals.
- An e-İrsaliye whose buyer is no e-İrsaliye user goes to GİB's virtual receiver, which passes it to
  nobody: once GİB has completed it, ERPNext e-mails its PDF to the buyer (``send_despatch_mail``).

Apps that want to know about a sent or checked record use the hook ``trebelge_document_update``.
No HTTP call happens inside a document event or a web request; both run on a worker.
"""

from __future__ import annotations

import uuid

import frappe
from frappe import _
from frappe.utils import add_days, add_to_date, get_datetime, now_datetime

from trebelge import sent_answers
from trebelge.closed import refuse_closed
from trebelge.integrators import Integrator, Outgoing
from trebelge.sent_answers import ANSWER_TYPES

RECORD = "TR GIB Giden e-Belge"
QUEUED, SENT, COMPLETED, FAILED, CANCELLED = "Kuyrukta", "Gönderildi", "Tamamlandı", "Hata", "İptal Edildi"
# The document is at GİB (sent or answered): it is followed, and cannot be sent again or cancelled.
AT_GIB = (SENT, COMPLETED, "Kabul Edildi", "Reddedildi")
STATUS_INTERVAL_MINUTES = 25
STATUS_BATCH = 100
SIGNED_COPY_DAYS = 30
# A commercial invoice already answered whose Uygulama Yanıtı could not be kept yet is asked about again
# (``check_open``) for this many days after it was sent (live, 18.12.2026: the first fetches failed).
BUYER_RESPONSE_DAYS = 90
SIGNED_COPY_BATCH = 50
DESPATCH_MAIL_DAYS = 7  # an e-İrsaliye e-mail that failed is tried again hourly for this many days
SAVEPOINT = "trebelge_sending"
COMMERCIAL = "TICARIFATURA"  # the buyer may still accept or reject it once it is delivered
# Answered after delivery, so asked about until answered: a commercial invoice by its buyer, an
# export invoice by the Ministry of Trade (GTB), whose answer has no time limit (trebelge.outgoing.export).
ANSWERED_PROFILES = (COMMERCIAL, "IHRACAT")
# Records of documents no integrator sends, so none is asked about them: a GİB Portal package
# (trebelge.portal) and a document sent from another system, matched by "Eşleştir" (trebelge.assign_sent).
PORTAL, MATCHED = "gib_portal", "eslestir"
NO_STATUS = (PORTAL, MATCHED)
# Document -> (its link field on the record, its party: DocType and field)
SOURCES = {
    "Sales Invoice": ("sales_invoice", "Customer", "customer"),
    "Purchase Invoice": ("purchase_invoice", "Supplier", "supplier"),
    "Delivery Note": ("delivery_note", "Customer", "customer"),
    "Stock Entry": ("stock_entry", None, None),
}
LINK_FIELDS = {doctype: link for doctype, (link, _party, _field) in SOURCES.items()}
HOOK = "trebelge_document_update"
# Set on a document (``doc.flags``) by an app that lets a System Manager cancel the ERPNext document
# after a warning: the document is cancelled, its sending record and the e-Belge stay as they are.
CONFIRMED_CANCEL = "ebelge_cancel_confirmed"

# GİB e-İrsaliye Uygulama Kılavuzu (v1.2, 8 and 15.29): a receiver that is not an e-İrsaliye user,
# and GİB's placeholder buyers, get the despatch through GİB's virtual receiver (Sanal Alıcı).
VIRTUAL_RECEIVER = "3900892152"
VIRTUAL_RECEIVER_ALIAS = "urn:mail:irsaliyepk@gib.gov.tr"
PLACEHOLDER_TAX_IDS = ("11111111111", "2222222222", "5555555555")


def record_without_integrator(source, kind: str, document_type: str, status: str, number: str, ettn: str, profile: str):
    """The sending record of ``source`` (Sales Invoice, Purchase Invoice return, Delivery Note, Stock
    Entry) when no integrator sends it (``kind``: PORTAL or MATCHED; for a sent e-Belge fetched from
    an integrator, that integrator's id, trebelge.sent_fetch). Its archive copies hold the
    e-Belge's XML and PDF."""
    return frappe.get_doc(
        {
            "doctype": RECORD,
            LINK_FIELDS[source.doctype]: source.name,
            "company": source.company,
            "customer": source.get("customer"),
            "supplier": source.get("supplier"),
            "integrator": kind,
            "status": status,
            "document_type": document_type,
            "profile_id": profile,
            "invoice_number": number,
            "ettn": ettn,
            "sent_at": now_datetime(),
        }
    ).insert(ignore_permissions=True)


# Entry points -----------------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def send_sales_invoice(sales_invoice: str) -> str:
    """Queue a submitted Sales Invoice for its integrator; returns the record."""
    return _queue(frappe.get_doc("Sales Invoice", sales_invoice))


@frappe.whitelist(methods=["POST"])
def send_purchase_return(purchase_invoice: str) -> str:
    """Queue a submitted Purchase Invoice return as a return invoice to the supplier; returns the record."""
    pi = frappe.get_doc("Purchase Invoice", purchase_invoice)
    if not pi.is_return:
        frappe.throw(_("Yalnız alış iadeleri tedarikçiye iade faturası olarak gönderilir."), title=_("e-Belge"))
    return _queue(pi)


@frappe.whitelist(methods=["POST"])
def send_delivery_note(delivery_note: str) -> str:
    """Queue a submitted Delivery Note as e-İrsaliye; returns the record."""
    return _queue(frappe.get_doc("Delivery Note", delivery_note))


@frappe.whitelist(methods=["POST"])
def send_stock_entry(stock_entry: str) -> str:
    """Queue a submitted hot-sale Stock Entry as e-İrsaliye; returns the record."""
    from trebelge.outgoing.stock_entry import TRANSFER

    se = frappe.get_doc("Stock Entry", stock_entry)
    if se.purpose != TRANSFER:
        frappe.throw(_("Yalnız sıcak satış yüklemesi (Malzeme Transferi) e-İrsaliye olarak gönderilir."), title=_("e-Belge"))
    return _queue(se)


def _queue(source) -> str:
    from trebelge import aliases, portal, series

    source.check_permission("submit")
    if source.docstatus != 1:
        frappe.throw(_("Yalnız onaylanmış belgeler gönderilebilir."), title=_("e-Belge"))
    refuse_closed(source)
    if source.doctype in aliases.DOCUMENTS:
        aliases.check_mailbox_before_sending(source)
    document_type = series.document_type(source)
    key, integrator = _integrator(source.company, document_type, source.doctype)

    link, _party_type, party_field = SOURCES[source.doctype]
    last = newest_record(source.doctype, source.name)
    if last and last.status != FAILED:
        frappe.throw(_("{0} zaten gönderimde: {1}.").format(source.name, _(last.status)), title=_("e-Belge"))
    if last and not (document_type == series.EIRSALIYE and last.sent_at):
        # Sent again under the same ETTN (an invoice keeps its number and ETTN, as GİB requires).
        record = frappe.get_doc(RECORD, last.name)
    else:
        # The first attempt, or an e-İrsaliye GİB refused after it was sent: a new document.
        record = frappe.new_doc(RECORD)
        record.ettn = str(uuid.uuid4()).upper()
    if not integrator.assigns_numbers and not record.invoice_number:
        if source.doctype not in portal.NUMBER_FIELDS:
            frappe.throw(_("{0} {1} belgesini numaralamıyor.").format(integrator.label or key, _(source.doctype)), title=_("e-Belge"))
        record.invoice_number = portal.assign_number(source, _("e-Belge"))
    record.update(
        {
            link: source.name,
            "company": source.company,
            "customer": source.get("customer") if party_field == "customer" else None,
            "supplier": source.get("supplier") if party_field == "supplier" else None,
            "integrator": key,
            "document_type": document_type,
            "status": QUEUED,
            "error": None,
            "email_to": _email_to(source, document_type, integrator),
        }
    )
    record.save(ignore_permissions=True)
    frappe.enqueue("trebelge.sending.process", queue="long", record=record.name, enqueue_after_commit=True)
    return record.name


@frappe.whitelist()
def sends(company: str, doctype: str = "Sales Invoice") -> bool:
    """Does ``company``'s integrator send ``doctype`` by web service (the "Entegratöre Gönder" button)?"""
    from trebelge.integrators import SETTINGS_DOCTYPE, may_send
    from trebelge.series import EARSIV, EFATURA, EIRSALIYE

    if doctype not in SOURCES:
        return False
    frappe.has_permission(doctype, "read", throw=True)
    key = frappe.db.get_value(SETTINGS_DOCTYPE, {"company": company}, "integrator")
    if not key:
        return False
    try:
        integrator = _load(key, company)
    except frappe.ValidationError:
        return False
    despatch = doctype in ("Delivery Note", "Stock Entry")
    if not _offers(integrator, "send_despatch" if despatch else "send_invoice"):
        return False
    types = (EIRSALIYE,) if despatch else (EFATURA, EARSIV)
    return any(may_send(company, document_type, key, doctype) for document_type in types)


def newest_record(doctype: str, name: str):
    """The newest sending record of a document, or None."""
    rows = frappe.get_all(
        RECORD,
        filters={LINK_FIELDS[doctype]: name},
        fields=["name", "status", "sent_at", "invoice_number", "document_type", "integrator", "receipt_result"],
        order_by="creation desc",
        limit=1,
    )
    return rows[0] if rows else None


# Worker -----------------------------------------------------------------------------------------


def process(record: str) -> None:
    """Build, check and send one queued document (background job)."""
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
    from trebelge import archive, series

    source = source_of(doc)
    key, integrator = _integrator(source.company, doc.document_type, source.doctype)
    if key != doc.integrator:
        frappe.throw(_("{0} için Entegratör değişti; belgeyi yeniden gönderin.").format(source.company), title=_("e-Belge"))
    despatch = doc.document_type == series.EIRSALIYE
    row = series.document_series(source)
    # An attempt whose answer never came: the integrator may hold the document already. (An
    # invoice it accepted that failed later at GİB is sent again with its number and ETTN.)
    # Asked with the copy that was sent, before anything is built again: when it is found, that copy
    # is the e-Belge, whatever has changed on the document since.
    unanswered = doc.attempted_at and (not doc.sent_at or get_datetime(doc.attempted_at) > get_datetime(doc.sent_at))
    outgoing = archive.last_sent(doc) if unanswered else None
    number = None
    if outgoing:
        number = integrator.find_despatch(outgoing) if despatch else integrator.find_invoice(outgoing)
    if not number:
        outgoing = (outgoing_despatch if despatch else outgoing_invoice)(source, doc, integrator, row)
        archive.keep_sent(doc, source.name, outgoing)
        # The integrator may have it from here on: asked before the next attempt. The mailbox is in
        # neither the XML nor the archive.
        doc.db_set({"attempted_at": now_datetime(), "receiver_alias": outgoing.receiver_alias})
        # The copy and the attempt stay, whatever happens to this job while it is being sent.
        if not frappe.in_test:
            frappe.db.commit()
        frappe.db.savepoint(SAVEPOINT)
        number = integrator.send_despatch(outgoing) if despatch else integrator.send_invoice(outgoing)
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
    # Sent: from here on nothing may undo it.
    try:
        frappe.db.set_value("UBL TR Despatch Advice" if despatch else "UBL TR Invoice", doc.ettn, "id", number)
        archive.write_number(doc, number)
        _attach(RECORD, doc.name, f"{number}.xml", outgoing.xml)
    except Exception:
        frappe.log_error(title=_("e-Belge kaydı: {0}").format(doc.name))
    _write_number(source, number)
    _warn_below_start(source, row, number)
    try:
        series.record_number(doc.company, doc.document_type, number)  # the series' counter (master data)
    except Exception:
        frappe.log_error(title=_("Seri son numarası yazılamadı: {0}").format(number))
    run_update_hooks(doc)


def outgoing_invoice(source, doc, integrator: Integrator, row=None) -> Outgoing:
    """The UBL-TR invoice of a Sales Invoice, or of a Purchase Invoice return, as the integrator
    gets it, checked against GİB's rules."""
    from trebelge import aliases, series
    from trebelge.outgoing.invoice_xml import invoice_xml

    row = row or series.document_series(source)
    number = doc.invoice_number or series.placeholder(row, source.posting_date)
    # The integrator numbers it only the first time; a number once given stays.
    prefix = row.prefix if integrator.assigns_numbers and not doc.invoice_number else None
    if frappe.db.exists("UBL TR Invoice", doc.ettn):  # left from an earlier attempt
        frappe.delete_doc("UBL TR Invoice", doc.ettn, force=True, ignore_permissions=True)
    if source.doctype == "Purchase Invoice":
        from trebelge.outgoing.purchase_return import make_ubl_purchase_return, return_profile

        profile = return_profile(source)
        ubl = make_ubl_purchase_return(source.name, number, profile, ettn=doc.ettn)
        party_type, party = "Supplier", source.supplier
    else:
        from trebelge.outgoing.preview import invoice_profile
        from trebelge.outgoing.sales_invoice import make_ubl_invoice

        profile = invoice_profile(source)
        original = _original_number(source) if source.is_return else None
        ubl = make_ubl_invoice(
            source.name, number, profile, original, despatch_references=despatch_references(source), ettn=doc.ettn
        )
        party_type, party = "Customer", source.customer
    xml = invoice_xml(ubl, xslt=series.series_template(row))
    _check(xml, profile)

    efatura = doc.document_type == series.EFATURA
    from trebelge.scenarios import profile_rule

    fixed = profile_rule(profile)
    if fixed.receiver_alias:  # IHRACAT, YOLCUBERABERFATURA: to the Ministry of Trade's mailbox (UBL TR ProfileID)
        receiver_tax_id, receiver_alias = fixed.receiver_tax_id, fixed.receiver_alias
    else:
        receiver_tax_id = (source.get("tax_id") or frappe.db.get_value(party_type, party, "tax_id") or "").strip()
        receiver_alias = aliases.receiver_alias(source) if efatura else None
        if efatura and not receiver_alias and integrator.needs_receiver_alias:
            frappe.throw(_("{0} carisinin e-Fatura posta kutusu yok.").format(party), title=_("Posta Kutusu"))
    email = _earchive_email(source) if doc.document_type == series.EARSIV and not integrator.emails_after_signing else None
    return Outgoing(
        document_type=doc.document_type,
        profile=profile,
        xml=xml,
        ettn=doc.ettn,
        number=number,
        prefix=prefix,
        sender_tax_id=(frappe.get_cached_value("Company", source.company, "tax_id") or "").strip(),
        sender_alias=_sender_alias(source.company, series.EFATURA) if efatura else None,
        receiver_tax_id=receiver_tax_id,
        receiver_alias=receiver_alias,
        emails=[email] if email else [],
        template=row.template,
    )


def outgoing_despatch(source, doc, integrator: Integrator, row=None) -> Outgoing:
    """The UBL-TR despatch of a Delivery Note, or of a hot-sale Stock Entry, as the integrator
    gets it, checked against GİB's rules."""
    from trebelge import aliases, series
    from trebelge.outgoing.delivery_note import make_ubl_despatch
    from trebelge.outgoing.despatch_xml import despatch_xml

    row = row or series.document_series(source)
    number = doc.invoice_number or series.placeholder(row, source.posting_date)
    prefix = row.prefix if integrator.assigns_numbers and not doc.invoice_number else None
    if frappe.db.exists("UBL TR Despatch Advice", doc.ettn):  # left from an earlier attempt
        frappe.delete_doc("UBL TR Despatch Advice", doc.ettn, force=True, ignore_permissions=True)
    if source.doctype == "Stock Entry":
        from trebelge.outgoing.stock_entry import make_ubl_despatch_from_stock_entry

        ubl = make_ubl_despatch_from_stock_entry(source.name, number, ettn=doc.ettn)
        receiver = VIRTUAL_RECEIVER  # "Muhtelif Müşteriler" (Kılavuz 8, 15.37)
    else:
        ubl = make_ubl_despatch(source.name, number, ettn=doc.ettn)
        receiver = despatch_receiver(source.customer)
    alias = VIRTUAL_RECEIVER_ALIAS if receiver == VIRTUAL_RECEIVER else aliases.receiver_alias(source)
    xml = despatch_xml(ubl, xslt=series.series_template(row))
    profile = frappe.db.get_value("UBL TR Despatch Advice", ubl, "profileid")
    _check(xml, profile)
    return Outgoing(
        document_type=series.EIRSALIYE,
        profile=profile,
        xml=xml,
        ettn=doc.ettn,
        number=number,
        prefix=prefix,
        sender_tax_id=(frappe.get_cached_value("Company", source.company, "tax_id") or "").strip(),
        sender_alias=_sender_alias(source.company, series.EIRSALIYE),
        receiver_tax_id=receiver,
        receiver_alias=alias,
        template=row.template,
    )


def despatch_receiver(customer: str) -> str:
    """VKN the e-İrsaliye goes to: the customer when it is an e-İrsaliye user, else GİB's virtual receiver."""
    tax_id, registered = frappe.db.get_value("Customer", customer, ["tax_id", "is_eirsaliye_user"])
    if registered and (tax_id or "").strip() not in PLACEHOLDER_TAX_IDS:
        return tax_id.strip()
    return VIRTUAL_RECEIVER


def despatch_references(si) -> list[tuple[str, object]]:
    """(number, date) of the e-İrsaliye sent for the invoice's Delivery Notes.

    A Delivery Note with no e-İrsaliye (paper despatch, or none needed) is not referenced; one whose
    e-İrsaliye is not at GİB yet stops the invoice, which must name it."""
    references, unsent = [], []
    for delivery_note in sorted({item.delivery_note for item in si.items if item.get("delivery_note")}):
        record = newest_record("Delivery Note", delivery_note)
        if not record or record.document_type != "e-İrsaliye":
            continue
        if record.status not in AT_GIB:
            unsent.append(delivery_note)
            continue
        date = frappe.db.get_value("UBL TR Despatch Advice", record.name, "issuedate") or frappe.db.get_value(
            "Delivery Note", delivery_note, "posting_date"
        )
        references.append((record.invoice_number, date))
    if unsent:
        frappe.throw(_("Faturadaki irsaliyelerin e-İrsaliyesi henüz gönderilmedi: {0}.").format(", ".join(unsent)), title=_("e-Belge"))
    return references


# Status -----------------------------------------------------------------------------------------


def check_open() -> None:
    """Scheduler: ask the integrators about sent documents not asked recently; a commercial or
    export invoice also after delivery, until the buyer (GTB) answers."""
    cutoff = add_to_date(now_datetime(), minutes=-STATUS_INTERVAL_MINUTES)
    names = frappe.get_all(
        RECORD,
        filters={"status": ["in", (SENT, COMPLETED)], "integrator": ["not in", NO_STATUS]},
        or_filters=[["checked_at", "<", cutoff], ["checked_at", "is", "not set"]],
        fields=["name", "status", "profile_id", "document_type"],
        order_by="checked_at asc",
        limit=STATUS_BATCH,
    )
    for row in names:
        # Only a commercial or export invoice is answered after GİB delivered it; an answer is not.
        if row.status == COMPLETED and (row.profile_id not in ANSWERED_PROFILES or row.document_type in ANSWER_TYPES):
            continue
        try:
            refresh(row.name)
        except Exception:
            frappe.log_error(title=_("e-Belge durum sorgusu: {0}").format(row.name))
    for name in frappe.get_all(
        RECORD,
        filters={
            "status": ["in", ("Kabul Edildi", "Reddedildi")],
            "profile_id": COMMERCIAL,
            "buyer_response": ["is", "not set"],
            "integrator": ["not in", NO_STATUS],
            "document_type": ["not in", ANSWER_TYPES],
            "sent_at": [">", add_days(now_datetime(), -BUYER_RESPONSE_DAYS)],
        },
        or_filters=[["checked_at", "<", cutoff], ["checked_at", "is", "not set"]],
        order_by="checked_at asc",
        limit=STATUS_BATCH,
        pluck="name",
    ):
        try:
            keep_buyer_response(name)
        except Exception:
            frappe.log_error(title=_("Alıcının uygulama yanıtı sorgulanamadı: {0}").format(name))


def keep_buyer_response(record: str) -> None:
    """An answered commercial invoice without its kept Uygulama Yanıtı: ask the integrator for it again.
    Only the answer is fetched and kept; the record's status does not change here."""
    doc = frappe.get_doc(RECORD, record)
    frappe.db.set_value(RECORD, record, "checked_at", now_datetime(), update_modified=False)
    status = _load(doc.integrator, doc.company).invoice_status(doc.document_type, doc.profile_id, doc.ettn)
    _keep_buyer_response(doc, status.response_xml)


@frappe.whitelist(methods=["POST"])
def refresh_status(record: str) -> str:
    """Ask the integrator about one record now (from its form); runs on a worker."""
    doc = frappe.get_doc(RECORD, record)
    doc.check_permission("read")
    if doc.document_type in ANSWER_TYPES:
        sent_answers.check_permission(doc)
    elif source := linked_source(doc):
        frappe.has_permission(source[0], "submit", doc=source[1], throw=True)
    else:  # its document was deleted (trebelge.deleting): the record's own right
        doc.check_permission("write")
    if doc.status not in (SENT, COMPLETED) or doc.integrator in NO_STATUS:
        frappe.throw(_("{0} durumundaki e-belge sorgulanmaz.").format(_(doc.status)), title=_("e-Belge"))
    frappe.enqueue("trebelge.sending.refresh", record=record, enqueue_after_commit=True)
    return doc.status


def refresh(record: str) -> str:
    from trebelge.series import EARSIV, EIRSALIYE

    doc = frappe.get_doc(RECORD, record)
    integrator = _load(doc.integrator, doc.company)
    if doc.document_type in ANSWER_TYPES:  # our answer to a received e-Belge (trebelge.sent_answers)
        sent_answers.refresh(doc, integrator)
        return doc.status
    if doc.document_type == EIRSALIYE:
        status = integrator.despatch_status(doc.ettn)
    else:
        status = integrator.invoice_status(doc.document_type, doc.profile_id, doc.ettn)
    doc.update(
        {"status": status.status, "status_code": status.code, "status_description": status.description, "checked_at": now_datetime()}
    )
    doc.update({field: value for field, value in _details(doc, status).items() if value and doc.meta.has_field(field)})
    doc.save(ignore_permissions=True)
    _keep_buyer_response(doc, status.response_xml)
    if status.signed and doc.document_type == EARSIV:
        _queue_signed(doc)
    if doc.document_type == EIRSALIYE and doc.status == COMPLETED and doc.email_to and not doc.email_sent_on:
        frappe.enqueue(
            "trebelge.sending.send_despatch_mail", queue="long", record=doc.name,
            job_id=f"trebelge_despatch_mail::{doc.name}", deduplicate=True, enqueue_after_commit=True,
        )
    _attach_pdf(doc, integrator)
    run_update_hooks(doc)
    return doc.status


def _details(doc, status) -> dict:
    """The values GİB reported back for the record: an export invoice's customs declaration from
    GTB's answer (its XML when the integrator gives it, then the integrator's own values), the
    export date as YYYY-MM-DD; a RED's reason as the description when the integrator gave none."""
    from trebelge.outgoing import export

    details = {}
    reason = buyer_reason(status.response_xml)
    # (An export invoice: GTB's answer is read below.)
    if reason and status.status == "Reddedildi" and doc.profile_id != export.EXPORT_PROFILE and reason not in (status.description or ""):
        details["status_description"] = " — ".join(filter(None, (status.description, _("Alıcı: {0}").format(reason))))
    if doc.profile_id == export.EXPORT_PROFILE:
        answer = export.answer_details(status.response_xml)
        if answer.get("note") and not status.description and answer.get("answer") == "RED":
            details["status_description"] = answer["note"]
        details.update({field: answer[field] for field in export.ANSWER_IDS.values() if answer.get(field)})
    details.update({field: value for field, value in (status.details or {}).items() if value})
    if details.get("fiili_ihracat_tarihi"):
        details["fiili_ihracat_tarihi"] = export.export_date(details["fiili_ihracat_tarihi"])
    return details


def buyer_reason(xml: bytes | None) -> str | None:
    """The reason the buyer wrote in their Uygulama Yanıtı (its notes and the response's description)."""
    from lxml import etree

    from trebelge.incoming import APPLICATION_RESPONSE_TAG, CAC, CBC

    if not xml:
        return None
    try:
        root = etree.fromstring(xml, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError:
        return None
    if root.tag != APPLICATION_RESPONSE_TAG:
        return None
    ns = {"cbc": CBC[1:-1], "cac": CAC[1:-1]}
    texts = [n.text for n in root.iterfind("cac:DocumentResponse/cac:Response/cbc:Description", ns)]
    texts += [n.text for n in root.iterfind("cbc:Note", ns)]
    found = []
    for text in texts:
        text = (text or "").strip()
        if text and text not in found:
            found.append(text)
    return " ".join(found) or None


def _keep_buyer_response(doc, xml: bytes | None) -> None:
    """The buyer's Uygulama Yanıtı (KABUL / RED) to our document, kept once as a received e-Belge linked
    to the sending record (trebelge.received.store_application_response). A failure is logged; it is
    tried again by ``check_open`` (``keep_buyer_response``) while the answer is missing."""
    from trebelge.received import store_application_response

    if not xml or doc.status not in ("Kabul Edildi", "Reddedildi") or doc.get("buyer_response"):
        return
    try:
        kept = store_application_response(doc.company, doc.integrator, xml, doc.name)
    except Exception:
        frappe.log_error(title=_("Alıcının uygulama yanıtı saklanamadı: {0}").format(doc.name))
        return
    if kept:
        doc.buyer_response = kept.name
        doc.add_comment("Info", _("Alıcının uygulama yanıtı ({0}) gelen e-Belge olarak saklandı: {1}").format(_(doc.status), kept.name))


def _queue_signed(doc) -> None:
    """A signed e-Arşiv invoice: its signed copy is kept and the buyer e-mailed, in the background
    (once each)."""
    if not doc.signed_copy:
        frappe.enqueue(
            "trebelge.sending.keep_signed_copy", queue="long", record=doc.name,
            job_id=f"trebelge_signed_copy::{doc.name}", deduplicate=True, enqueue_after_commit=True,
        )
    if doc.email_to and not doc.email_sent_on:
        frappe.enqueue(
            "trebelge.sending.send_earchive_mail", queue="long", record=doc.name,
            job_id=f"trebelge_earchive_mail::{doc.name}", deduplicate=True, enqueue_after_commit=True,
        )


def send_earchive_mail(record: str) -> None:
    """Worker: the integrator e-mails the signed e-Arşiv invoice to the buyer; a failure is noted and
    tried again on the next status check."""
    doc = frappe.get_doc(RECORD, record)
    if not doc.email_to or doc.email_sent_on or doc.status not in AT_GIB:
        return
    try:
        _load(doc.integrator, doc.company).email_invoice(doc.document_type, doc.ettn, [doc.email_to])
    except Exception as e:
        frappe.db.set_value(RECORD, record, "email_error", str(e)[:500], update_modified=False)
        frappe.log_error(title=_("e-Arşiv e-postası: {0}").format(record))
        return
    frappe.db.set_value(RECORD, record, {"email_sent_on": now_datetime(), "email_error": None}, update_modified=False)


def send_despatch_mails() -> None:
    """Worker, hourly: the e-İrsaliye e-mails that could not be sent yet, for ``DESPATCH_MAIL_DAYS`` days."""
    from trebelge.series import EIRSALIYE

    for name in frappe.get_all(
        RECORD,
        filters={
            "document_type": EIRSALIYE,
            "status": COMPLETED,
            "integrator": ["not in", NO_STATUS],
            "email_to": ["is", "set"],
            "email_sent_on": ["is", "not set"],
            "sent_at": [">", add_days(now_datetime(), -DESPATCH_MAIL_DAYS)],
        },
        pluck="name",
        order_by="sent_at asc",
        limit=STATUS_BATCH,
    ):
        send_despatch_mail(name)
        if not frappe.in_test:
            frappe.db.commit()  # an e-mail that is queued stays queued, whatever happens to the rest


def send_despatch_mail(record: str) -> None:
    """Worker: ERPNext e-mails the completed e-İrsaliye's PDF to a buyer who is no e-İrsaliye user, once,
    as a Communication on the Delivery Note. A failure is noted on the record and tried again hourly."""
    from frappe.core.doctype.communication.email import _make

    doc = frappe.get_doc(RECORD, record, for_update=True)  # one e-mail, also when two jobs meet
    if not doc.email_to or doc.email_sent_on or doc.status != COMPLETED or not doc.delivery_note:
        return
    source = frappe.get_doc("Delivery Note", doc.delivery_note)
    if source.docstatus != 1:
        return
    frappe.db.savepoint("trebelge_despatch_mail")
    try:
        integrator = _load(doc.integrator, doc.company)
        pdf = integrator.document_pdf(doc.document_type, doc.ettn, "OUT")
        if not pdf:
            xml = integrator.signed_xml(doc.document_type, doc.ettn)
            pdf = _render(xml) if xml else None
        if not pdf:
            frappe.throw(_("e-İrsaliyenin PDF'i entegratörden henüz alınamadı."))
        _make(
            doctype=source.doctype,
            name=source.name,
            recipients=doc.email_to,
            subject=_("{0} e-İrsaliyesi: {1}").format(source.company, doc.invoice_number),
            content=_("Sayın {0},<br><br>{1} tarihli ve {2} numaralı e-İrsaliyeniz ektedir.<br><br>{3}").format(
                *map(
                    frappe.utils.escape_html,
                    (source.customer_name or source.customer, frappe.utils.formatdate(source.posting_date), doc.invoice_number, source.company),
                )
            ),
            attachments=[{"fname": f"{doc.invoice_number}.pdf", "fcontent": pdf}],
            communication_type="Communication",
            send_email=True,
            add_signature=False,
        )
    except Exception as e:
        frappe.db.rollback(save_point="trebelge_despatch_mail")
        error = str(e)[:500]
        if error != doc.email_error:  # the same failure is logged once, not every hour
            frappe.log_error(title=_("e-İrsaliye e-postası: {0}").format(record))
        frappe.db.set_value(RECORD, record, "email_error", error, update_modified=False)
        return
    frappe.db.set_value(RECORD, record, {"email_sent_on": now_datetime(), "email_error": None}, update_modified=False)


@frappe.whitelist(methods=["POST"])
def cancel_earchive(record: str, note: str | None = None) -> str:
    """Cancel a sent e-Arşiv invoice at the integrator (reported to GİB as cancelled); afterwards the
    invoice can be cancelled too. The buyer is told by e-mail when the invoice has one."""
    from trebelge.series import EARSIV

    doc = frappe.get_doc(RECORD, record)
    doc.check_permission("write")
    source = source_of(doc)
    source.check_permission("cancel")
    if doc.document_type != EARSIV or doc.status not in (SENT, COMPLETED) or doc.integrator in NO_STATUS:
        frappe.throw(_("Yalnız gönderilmiş bir e-Arşiv faturası iptal edilebilir."), title=_("e-Arşiv"))
    email = _earchive_email(source)
    _load(doc.integrator, doc.company).cancel_invoice(doc.document_type, doc.ettn, doc.invoice_number, note, [email] if email else [])
    doc.update({"status": CANCELLED, "status_description": note or _("e-Arşiv iptal edildi."), "error": None})
    doc.save(ignore_permissions=True)
    run_update_hooks(doc)
    return doc.status


# Signed copies ----------------------------------------------------------------------------------


def queue_signed_copies() -> None:
    """Scheduler: fetching takes long, so it runs on the long queue, one job at a time."""
    frappe.enqueue("trebelge.sending.keep_signed_copies", queue="long", job_id="trebelge_signed_copies", deduplicate=True)
    frappe.enqueue("trebelge.sending.send_despatch_mails", queue="long", job_id="trebelge_despatch_mails", deduplicate=True)


def keep_signed_copies() -> None:
    """Keep the signed originals of the documents GİB has completed, for ``SIGNED_COPY_DAYS`` days
    after sending (an integrator may not have one at once)."""
    for name in frappe.get_all(
        RECORD,
        filters={
            "status": ["in", (COMPLETED, "Kabul Edildi", "Reddedildi", CANCELLED)],
            "integrator": ["not in", NO_STATUS],
            "signed_copy": ["is", "not set"],
            "sent_at": [">", add_days(now_datetime(), -SIGNED_COPY_DAYS)],
        },
        pluck="name",
        order_by="sent_at desc",
        limit=SIGNED_COPY_BATCH,
    ):
        frappe.db.savepoint("trebelge_signed_copy")
        try:
            keep_signed_copy(name)
        except Exception:
            frappe.db.rollback(save_point="trebelge_signed_copy")
            frappe.log_error(title=_("İmzalı e-belge saklanamadı: {0}").format(name))
        if not frappe.in_test:
            frappe.db.commit()  # each copy stays, whatever happens to the rest


def keep_signed_copy(record: str) -> None:
    from trebelge import archive

    doc = frappe.get_doc(RECORD, record)
    if doc.signed_copy or not doc.invoice_number:
        return
    integrator = _load(doc.integrator, doc.company)
    xml = integrator.signed_xml(doc.document_type, doc.ettn)
    if not xml:
        return
    pdf = integrator.document_pdf(doc.document_type, doc.ettn, "OUT") or _render(xml)
    source = linked_source(doc)
    name = archive.keep_signed(doc, source[1] if source else "", doc.document_type, doc.ettn, doc.invoice_number, xml, pdf)
    frappe.db.set_value(RECORD, doc.name, "signed_copy", name, update_modified=False)


# Document events --------------------------------------------------------------------------------


def block_cancel(doc, method=None) -> None:
    """before_cancel: a document at GİB is not cancelled here (GİB has no cancellation; an e-Arşiv
    invoice is cancelled at the integrator first)."""
    from trebelge.rejections import rejected_sent
    from trebelge.series import EARSIV

    if doc.flags.get(CONFIRMED_CANCEL) and "System Manager" in frappe.get_roles():
        return
    record = newest_record(doc.doctype, doc.name)
    # A GİB Portal package or a matched document: the user handles it at GİB.
    if not record or record.status in (FAILED, CANCELLED) or record.integrator in NO_STATUS:
        return
    # Rejected by its receiver: cancelled, also by hand (trebelge.rejections).
    if rejected_sent(record):
        return
    if record.status == QUEUED:
        frappe.throw(_("{0} e-belge olarak gönderilmek üzere kuyrukta; iptal edilemez.").format(doc.name), title=_("e-Belge"))
    if record.document_type == EARSIV:
        frappe.throw(
            _("{0} e-Arşiv olarak gönderildi ({1}); önce {2} kaydında e-Arşiv İptal ile iptal edin.").format(
                doc.name, record.invoice_number or record.name, record.name
            ),
            title=_("e-Belge"),
        )
    frappe.throw(
        _("{0} e-belge olarak gönderildi ({1}); iptal edilemez. Düzeltme için iade belgesi kesin.").format(
            doc.name, record.invoice_number or record.name
        ),
        title=_("e-Belge"),
    )


def run_update_hooks(record) -> None:
    """Tell other apps a record was sent or its status checked (hook ``trebelge_document_update``,
    e.g. to archive its files); a failing app never stops sending."""
    for method in frappe.get_hooks(HOOK):
        try:
            frappe.get_attr(method)(record)
        except Exception:
            frappe.log_error(title=_("{0}: {1}").format(HOOK, record.name))


# Helpers ----------------------------------------------------------------------------------------


def linked_source(doc) -> tuple[str, str] | None:
    """(DocType, name) of the document a record sends, or None when it was deleted and the record
    kept (trebelge.deleting): the record still follows the e-Belge at GİB."""
    for doctype, link in LINK_FIELDS.items():
        if doc.get(link):
            return doctype, doc.get(link)
    return None


def source_of(doc):
    """The document a record sends."""
    for doctype, link in LINK_FIELDS.items():
        if doc.get(link):
            return frappe.get_doc(doctype, doc.get(link))
    frappe.throw(_("{0} kaydının belgesi yok.").format(doc.name), title=_("e-Belge"))


def _integrator(company: str, document_type: str, doctype: str = "Sales Invoice") -> tuple[str, Integrator]:
    """(id, instance) of the company's integrator, when it may send ``document_type`` here."""
    from trebelge.integrators import SETTINGS_DOCTYPE, may_send
    from trebelge.series import EIRSALIYE

    key = frappe.db.get_value(SETTINGS_DOCTYPE, {"company": company}, "integrator")
    if not key:
        frappe.throw(_("{0} için Entegratör seçilmemiş.").format(company), title=_("e-Belge"))
    may_send(company, document_type, key, doctype, throw=True)
    integrator = _load(key, company)
    if not _offers(integrator, "send_despatch" if document_type == EIRSALIYE else "send_invoice"):
        frappe.throw(_("{0} {1} belgesini web servisle göndermiyor.").format(integrator.label or key, document_type), title=_("e-Belge"))
    return key, integrator


def _offers(integrator: Integrator, method: str) -> bool:
    return getattr(type(integrator), method) is not getattr(Integrator, method)


def _load(key: str, company: str) -> Integrator:
    from trebelge.integrators import integrator_by_id

    return integrator_by_id(company, key)


def _check(xml: bytes, profile: str) -> None:
    from trebelge.outgoing.invoice_xml import validate_unsigned

    problems, _expected = validate_unsigned(xml, profile)
    if problems:
        frappe.throw("<br>".join(frappe.utils.escape_html(f.message) for f in problems[:20]), title=_("GİB doğrulama hataları"))


def _sender_alias(company: str, document_type: str) -> str | None:
    from trebelge.integrators import SETTINGS_DOCTYPE
    from trebelge.sender_aliases import FIELDS

    return frappe.db.get_value(SETTINGS_DOCTYPE, {"company": company}, FIELDS[document_type]) or None


def _email_to(source, document_type: str, integrator: Integrator) -> str | None:
    """The buyer's address the signed document is e-mailed to; None: nobody is e-mailed by us."""
    from trebelge.series import EARSIV, EIRSALIYE

    if document_type == EARSIV:
        return _earchive_email(source) if integrator.emails_after_signing else None
    return despatch_email(source) if document_type == EIRSALIYE else None


def despatch_email(source) -> str | None:
    """The e-mail of a Delivery Note's buyer who is no e-İrsaliye user (found as for e-Arşiv)."""
    from trebelge.outgoing.sales_invoice import buyer_contact

    if source.doctype != "Delivery Note" or despatch_receiver(source.customer) != VIRTUAL_RECEIVER:
        return None
    return buyer_contact(source)[0]


def _earchive_email(source) -> str | None:
    """The buyer's e-mail for an e-Arşiv invoice sent electronically."""
    if source.doctype != "Sales Invoice":
        return None
    from trebelge.outgoing.sales_invoice import ELECTRONIC, buyer_contact, sending_type

    return buyer_contact(source)[0] if sending_type(source) == ELECTRONIC else None


def _original_number(si) -> str:
    from trebelge import portal

    if not si.return_against:
        frappe.throw(
            _("{0} iadesi bir faturaya bağlı değil (İade Edilen Fatura boş); e-belge iadesi aslının numarasını taşır.").format(si.name),
            title=_("e-Belge"),
        )
    number = (frappe.db.get_value("Sales Invoice", si.return_against, portal.NUMBER_FIELD) or "").strip()
    if not number:
        frappe.throw(_("İade edilen faturanın ({0}) e-belge numarası yok.").format(si.return_against), title=_("e-Belge"))
    return number


def _write_number(source, number: str) -> None:
    """The number into the document's number field (Fatura No, İrsaliye No; e-Belge No of a Purchase
    Invoice return and a Stock Entry); one another document holds is reported, not written (the
    document is sent either way)."""
    from trebelge import portal
    from trebelge.assign_sent import NUMBER

    field = portal.NUMBER_FIELDS.get(source.doctype) or (NUMBER if source.doctype in ("Purchase Invoice", "Stock Entry") else None)
    if not field or not source.meta.has_field(field) or (source.get(field) or "").strip() == number:
        return
    try:
        holder = frappe.db.get_value(source.doctype, {field: number, "name": ["!=", source.name]}, "name")
        if holder:
            message = _("Entegratör {0} numarasını verdi ama bu numara {1} belgesinde; seri sayacını kontrol edin.").format(number, holder)
            source.add_comment("Comment", message)
            frappe.log_error(title=_("Belge numarası çakışması: {0}").format(number), message=message)
            return
        source.db_set(field, number)
    except Exception:
        frappe.log_error(title=_("Belge numarası yazılamadı: {0}").format(source.name))


def _warn_below_start(source, row, number: str) -> None:
    """The integrator returned a number below the series' starting counter: its counter and the
    series disagree; noted on the document, never an error (it is sent)."""
    from trebelge.series import counter_below_start

    if counter_below_start(row, number):
        message = _("Entegratör {0} numarasını verdi; {1} serisinin başlangıç sayacı {2}. Entegratör sayacını kontrol edin.").format(
            number, row.prefix, row.start_counter
        )
        source.add_comment("Comment", message)
        frappe.log_error(title=_("Seri sayacı: {0}").format(number), message=message)


def _attach(doctype: str, name: str, file_name: str, content: bytes) -> None:
    from trebelge.files import attach

    if not frappe.db.exists("File", {"attached_to_doctype": doctype, "attached_to_name": name, "file_name": file_name}):
        attach(doctype, name, file_name, content)


def _attach_pdf(doc, integrator: Integrator) -> None:
    """The integrator's PDF of the sent document on the record and on the document, once it has one
    (the ERPNext document gets only the PDF)."""
    if doc.status not in AT_GIB or not doc.invoice_number:
        return
    file_name = f"{doc.invoice_number}.pdf"
    if frappe.db.exists("File", {"attached_to_doctype": RECORD, "attached_to_name": doc.name, "file_name": file_name}):
        return
    try:
        pdf = integrator.document_pdf(doc.document_type, doc.ettn, "OUT")
        if pdf:
            _attach(RECORD, doc.name, file_name, pdf)
            source = linked_source(doc)
            if source:
                _attach(*source, file_name, pdf)
    except Exception:
        frappe.log_error(title=_("e-Belge PDF eklenemedi: {0}").format(doc.name))


def _render(xml: bytes) -> bytes | None:
    from trebelge.visual import received_pdf

    try:
        return received_pdf(xml)
    except Exception:
        frappe.log_error(title=_("e-Belge PDF çizilemedi"))
        return None
