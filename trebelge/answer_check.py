# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Asking the integrator whether a received document has been answered.

A received commercial invoice (TICARIFATURA) or e-İrsaliye asks for an answer. It may have been
answered outside ERPNext, in the integrator's portal; then the received record still says
"Alındı". "Yanıtı Entegratörden Sorgula" (on the received record, and on the Purchase Invoice or
Purchase Receipt made from it) asks the integrator the document came by
(``Integrator.received_answer``); a daily job asks about every record still waiting, on the
background runner.

An answer found is written to the received record (status, answer, its time) with a comment, and,
when the integrator gives the answer document, kept as an outgoing e-Belge (trebelge.sent_answers).
Without an answer the user is told where the document stands: the time left to answer, or, past
its deadline, that a commercial invoice counts as accepted (Türk Ticaret Kanunu 21/2).
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import now_datetime

from trebelge.answers import EXPIRED, OPEN_STATUSES, answer_days, deadline, deemed_accepted
from trebelge.integrators import ReceivedAnswer

DOCTYPE = "TR GIB Gelen e-Belge"
EFATURA, EIRSALIYE = "e-Fatura", "e-İrsaliye"
ANSWERS = {"KABUL": "Kabul Edildi", "RED": "Reddedildi"}
CHECK_WORK = "check_answers"


def waiting(record) -> bool:
    """A received document that asks for an answer and has none on record."""
    if not answer_days(record):
        return False
    if record.get("document_type") == EIRSALIYE:
        return record.get("status") == "Alındı"
    return record.get("status") in OPEN_STATUSES


@frappe.whitelist(methods=["POST"])
def check_answer(name: str) -> str:
    """"Yanıtı Entegratörden Sorgula": ask now; returns what was found, for the user."""
    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("write")
    if not waiting(doc):
        return _("Bu belgenin yanıtı kayıtlı: {0}.").format(_(doc.status))
    found = ask(doc)
    return applied(doc, found) if found else unanswered(doc)


@frappe.whitelist(methods=["POST"])
def check_answer_of(doctype: str, name: str) -> str:
    """The same from the Purchase Invoice or Purchase Receipt made from the received document."""
    record = record_of(doctype, name)
    if not record:
        frappe.throw(_("{0} belgesine bağlı, yanıt bekleyen gelen e-Belge yok.").format(name))
    return check_answer(record)


@frappe.whitelist()
def record_of(doctype: str, name: str) -> str | None:
    """The received record of a Purchase Invoice / Purchase Receipt that still waits for an answer."""
    from trebelge.answers import record_for_purchase_invoice

    if doctype not in ("Purchase Invoice", "Purchase Receipt"):
        return None
    doc = frappe.get_doc(doctype, name)
    doc.check_permission("read")
    if doctype == "Purchase Invoice":
        found = record_for_purchase_invoice(doc)
        record = found and found.name
    else:
        record = frappe.db.get_value(DOCTYPE, {"purchase_receipt": name}, "name")
    if not record:
        return None
    values = frappe.db.get_value(DOCTYPE, record, ["name", "document_type", "profile_id", "status"], as_dict=True)
    return record if waiting(values) else None


def ask(doc) -> ReceivedAnswer | None:
    """The integrator's answer for the received record ``doc`` (None: no answer yet)."""
    from trebelge.integrators import integrator_by_id
    from trebelge.sent_answers import offers

    integrator = integrator_by_id(doc.company, doc.integrator)
    if not offers(integrator, "received_answer"):
        frappe.throw(
            _("{0} entegratörü gelen belgelerin yanıtını sorgulamıyor.").format(integrator.label or doc.integrator),
            title=_("Yanıt Sorgulama"),
        )
    try:
        return integrator.received_answer(doc.document_type, doc.uuid)
    except NotImplementedError:
        frappe.throw(
            _("{0} entegratörü {1} yanıtını sorgulamıyor.").format(integrator.label or doc.integrator, doc.document_type),
            title=_("Yanıt Sorgulama"),
        )


def applied(doc, found: ReceivedAnswer) -> str:
    """Write the answer found to the record; returns what it says, for the user."""
    from trebelge.sent_answers import keep_found

    code = (found.answer or "").upper()
    if doc.document_type == EIRSALIYE:
        doc.update({"status": "Yanıtlandı", "receipt_uuid": found.ettn, "receipt_number": found.number})
    else:
        if code not in ANSWERS:
            frappe.throw(_("Entegratörün bildirdiği yanıt anlaşılamadı: {0}.").format(found.answer))
        doc.update({"status": ANSWERS[code], "answer": code, "answer_description": found.description})
    doc.update({"answered_on": found.answered_on or now_datetime(), "answer_error": None, "answer_checked_on": now_datetime()})
    if found.ettn and found.xml:
        try:
            keep_found(doc, found)
        except Exception:
            frappe.log_error(title=_("Entegratörden alınan yanıt saklanamadı: {0}").format(doc.name))
    doc.save(ignore_permissions=True)
    message = _("Entegratöre göre bu belgeye {0} yanıtı verilmiş ({1}).").format(
        code or _("İrsaliye Yanıtı"), frappe.format(doc.answered_on, {"fieldtype": "Datetime"})
    )
    doc.add_comment("Info", message)
    return message


def unanswered(doc) -> str:
    """No answer at the integrator: the time left, or what the deadline passing means."""
    doc.db_set("answer_checked_on", now_datetime(), update_modified=False)
    end = deadline(doc)
    when = frappe.format(end, {"fieldtype": "Datetime"}) if end else "-"
    if deemed_accepted(doc) and doc.document_type == EFATURA:
        if doc.answer_state != EXPIRED:
            doc.db_set("answer_state", EXPIRED, update_modified=False)
        return _(
            "Entegratöre göre yanıt verilmemiş ve yanıt süresi {0} tarihinde doldu: Türk Ticaret Kanunu 21/2 gereği "
            "fatura kabul edilmiş sayılır; sistem üzerinden yanıt verilemez."
        ).format(when)
    if end and now_datetime() > end:
        return _("Entegratöre göre yanıt verilmemiş; yanıt süresi {0} tarihinde doldu, yanıt verilemez.").format(when)
    left = (end - now_datetime()) if end else None
    days = f"{left.days} gün {left.seconds // 3600} saat" if left else "-"
    return _("Entegratöre göre henüz yanıt verilmemiş. Yanıt için son: {0} ({1} kaldı).").format(when, days)


# Scheduled -------------------------------------------------------------------------------------


def queue_all() -> None:
    """Daily: ask about every received record still waiting, on the background runner."""
    from trebelge.background import add

    add(CHECK_WORK)


def check_one(name: str) -> None:
    """Background work: ask about one record; an integrator that cannot tell is skipped."""
    from trebelge.integrators import FILE, integrator_by_id
    from trebelge.sent_answers import offers

    doc = frappe.get_doc(DOCTYPE, name)
    if not waiting(doc) or not doc.integrator or doc.integrator == FILE:
        return
    integrator = integrator_by_id(doc.company, doc.integrator)
    if not offers(integrator, "received_answer"):
        return
    try:
        found = integrator.received_answer(doc.document_type, doc.uuid)
    except NotImplementedError:
        return
    if found:
        applied(doc, found)
    else:
        unanswered(doc)


def waiting_filters() -> dict:
    return {"answer_state": ["in", ["Yanıt Bekliyor", EXPIRED]], "status": ["in", list(OPEN_STATUSES)]}
