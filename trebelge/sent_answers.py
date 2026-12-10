# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Our answers to received e-Belge, kept as outgoing e-Belge ("TR GIB Giden e-Belge").

An answer is a UBL-TR document of its own, with its own ETTN: the Uygulama Yanıtı (KABUL / RED to a
received commercial invoice, trebelge.outgoing.application_response) and the İrsaliye Yanıtı (to a
received e-İrsaliye, trebelge.outgoing.receipt_advice). Once the integrator has taken it, its record
is kept like any sent document: named by its ETTN, linked to the received record it answers
("Yanıtlanan Gelen e-Belge"; that record links back, "Giden Yanıt"), its status followed through the
integrator (``Integrator.answer_status``), and its XML and PDF in the archive and on its UBL record.

An integrator that cannot send an answer trebelge built (no ``send_application_response``) answers
a commercial invoice with one it builds itself (``answer_invoice``), whose ETTN trebelge does not
know: that answer stays on the received record only.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import now_datetime

from trebelge.integrators import Integrator, Outgoing, Status

RECORD = "TR GIB Giden e-Belge"
RESPONSE, RECEIPT_ANSWER = "Uygulama Yanıtı", "İrsaliye Yanıtı"
ANSWER_TYPES = (RESPONSE, RECEIPT_ANSWER)
SENT = "Gönderildi"
UBL_DOCTYPES = {RESPONSE: "UBL TR Application Response", RECEIPT_ANSWER: "UBL TR Receipt Advice"}


def offers(integrator: Integrator, method: str) -> bool:
    return getattr(type(integrator), method) is not getattr(Integrator, method)


def keep(received, outgoing: Outgoing, number: str, integrator: str) -> str:
    """The sent answer ``outgoing`` to the received record ``received``: its outgoing record, the
    archive copy (XML and PDF, also on the UBL record), the number on its UBL record, and the link
    from the received record. Returns the record's name (the answer's ETTN)."""
    from trebelge import archive
    from trebelge.files import attach

    now = now_datetime()
    record = frappe.get_doc(
        {
            "doctype": RECORD,
            "ettn": outgoing.ettn,
            "answered": received.name,
            "company": received.company,
            "supplier": received.get("supplier"),
            "integrator": integrator,
            "status": SENT,
            "document_type": outgoing.document_type,
            "profile_id": outgoing.profile,
            "invoice_number": number,
            "attempted_at": now,
            "sent_at": now,
        }
    ).insert(ignore_permissions=True)
    frappe.db.set_value(UBL_DOCTYPES[outgoing.document_type], outgoing.ettn, "id", number)
    archive.keep_sent(record, received.name, outgoing)
    archive.write_number(record, number)
    attach(RECORD, record.name, f"{number}.xml", outgoing.xml)
    received.answer_record = record.name  # the caller saves the received record
    frappe.db.set_value(received.doctype, received.name, "answer_record", record.name, update_modified=False)
    return record.name


def keep_found(received, found) -> str:
    """An answer the integrator gave back for a received record (trebelge.answer_check), sent
    through trebelge or its portal: its outgoing record with the signed copy, unless kept already."""
    from trebelge import archive
    from trebelge.visual import pdf, render_received

    document_type = RECEIPT_ANSWER if received.document_type == "e-İrsaliye" else RESPONSE
    if frappe.db.exists(RECORD, found.ettn):
        received.answer_record = found.ettn
        return found.ettn
    record = frappe.get_doc(
        {
            "doctype": RECORD,
            "ettn": found.ettn,
            "answered": received.name,
            "company": received.company,
            "supplier": received.get("supplier"),
            "integrator": received.integrator,
            "status": SENT,
            "document_type": document_type,
            "profile_id": received.profile_id,
            "invoice_number": found.number,
            "sent_at": found.answered_on,
        }
    ).insert(ignore_permissions=True)
    name = archive.keep_signed(
        record, received.name, document_type, found.ettn, found.number or found.ettn, found.xml, pdf(render_received(found.xml))
    )
    record.db_set("signed_copy", name, update_modified=False)
    record.add_comment("Info", _("Yanıt entegratörden alındı (trebelge dışında, örneğin entegratör portalında verilmiş olabilir)."))
    received.answer_record = record.name  # the caller saves the received record
    return record.name


def refresh(doc, integrator: Integrator) -> None:
    """Status of a sent answer from its integrator; one that does not report it is left as it is."""
    if not offers(integrator, "answer_status"):
        doc.db_set("checked_at", now_datetime(), update_modified=False)
        return
    status: Status = integrator.answer_status(doc.document_type, doc.ettn)
    doc.update(
        {"status": status.status, "status_code": status.code, "status_description": status.description, "checked_at": now_datetime()}
    )
    doc.save(ignore_permissions=True)


def check_permission(doc) -> None:
    """Asking about an answer: write permission on the record it answers."""
    frappe.has_permission("TR GIB Gelen e-Belge", "write", doc=doc.answered, throw=True)


# Answers sent before they were kept as outgoing e-Belge ---------------------------------------------


def keep_earlier(name: str) -> None:
    """Background work (trebelge.background): an İrsaliye Yanıtı sent before this release (its ETTN
    and number on the received record ``name``, its XML attached there) gets its outgoing record.
    A KABUL / RED sent then was built by the integrator; its ETTN is not known, so it has none."""
    from trebelge.received import DOCTYPE

    _keep_earlier_receipt(frappe.get_doc(DOCTYPE, name))


def _keep_earlier_receipt(received) -> None:
    from trebelge.files import attach

    ettn = received.receipt_uuid
    if frappe.db.exists(RECORD, ettn):
        frappe.db.set_value(received.doctype, received.name, "answer_record", ettn, update_modified=False)
        return
    record = frappe.get_doc(
        {
            "doctype": RECORD,
            "ettn": ettn,
            "answered": received.name,
            "company": received.company,
            "supplier": received.get("supplier"),
            "integrator": received.integrator,
            "status": SENT,
            "document_type": RECEIPT_ANSWER,
            "profile_id": received.profile_id,
            "invoice_number": received.receipt_number,
            "sent_at": received.answered_on,
        }
    ).insert(ignore_permissions=True)
    xml = _attached_xml(received, received.receipt_number)
    if xml:
        attach(RECORD, record.name, f"{received.receipt_number}.xml", xml)
    frappe.db.set_value(received.doctype, received.name, "answer_record", record.name, update_modified=False)
    record.add_comment("Info", _("Önceki sürümde gönderilmiş yanıt; kaydı sonradan oluşturuldu."))


def _attached_xml(doc, number: str | None) -> bytes | None:
    if not number:
        return None
    file_url = frappe.db.get_value(
        "File", {"attached_to_doctype": doc.doctype, "attached_to_name": doc.name, "file_name": f"{number}.xml"}, "file_url"
    )
    if not file_url:
        return None
    return frappe.get_doc("File", {"file_url": file_url}).get_content()
