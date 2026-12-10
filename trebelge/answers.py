# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Answer deadlines of received e-Belge, and the user's decision to book a commercial invoice.

A received TICARIFATURA e-Fatura is answered with KABUL or RED within 8 days of reaching the
company's mailbox; a received e-İrsaliye with an İrsaliye Yanıtı within 7 days (GİB e-Fatura
Uygulaması Entegrasyon Kılavuzu: the sender's system takes no later answer). Without an answer in
time a commercial invoice counts as accepted (Türk Ticaret Kanunu 21/2). The deadline counts from
``received_on``, the moment the integrator says the document reached the mailbox.

The record shows its deadline and answer state ("Yanıt Durumu"); a scheduled job marks the ones whose
deadline passed and reminds the users two days before it.

trebelge decides nothing for the user: booking a commercial invoice that is not accepted (rejected,
or unanswered within its deadline) is the user's decision; one unanswered past its deadline counts
as accepted (TTK 21/2) and is booked without asking. The Purchase Invoice asks for it before
submit; the decision is kept on the received record (who, when, the answer state then) and written
as a comment on both documents.
"""

from __future__ import annotations

from datetime import datetime

import frappe
from frappe import _
from frappe.utils import add_days, get_datetime, now_datetime

INVOICE_ANSWER_DAYS = 8  # TICARIFATURA: KABUL / RED (TTK 21/2, GİB Entegrasyon Kılavuzu)
DESPATCH_ANSWER_DAYS = 7  # e-İrsaliye: İrsaliye Yanıtı (GİB Entegrasyon Kılavuzu)
REMIND_DAYS = 2
WAITING, ANSWERED, EXPIRED = "Yanıt Bekliyor", "Yanıtlandı", "Süre Doldu"
ACCEPTED = "Kabul Edildi"
ANSWER_PROFILE = "TICARIFATURA"
OPEN_STATUSES = ("Alındı", "Okunamadı")


# Deadline and state ------------------------------------------------------------------------------


def answer_days(doc) -> int | None:
    """Days the document is answered in, or None when it is not answered at all."""
    if doc.get("document_type") == "e-Fatura" and doc.get("profile_id") == ANSWER_PROFILE:
        return INVOICE_ANSWER_DAYS
    if doc.get("document_type") == "e-İrsaliye":
        return DESPATCH_ANSWER_DAYS
    return None


def deadline(doc) -> datetime | None:
    days = answer_days(doc)
    return add_days(get_datetime(doc.received_on), days) if days and doc.get("received_on") else None


def answer_state(doc, now: datetime | None = None) -> str | None:
    """Yanıt Bekliyor / Yanıtlandı / Süre Doldu; None for documents that are not answered."""
    if not answer_days(doc):
        return None
    if doc.get("status") not in OPEN_STATUSES:
        return ANSWERED
    end = deadline(doc)
    if end and (now or now_datetime()) > end:
        return EXPIRED
    return WAITING


def fill(doc) -> None:
    """validate of the received record: its deadline and answer state."""
    doc.answer_deadline = deadline(doc)
    doc.answer_state = answer_state(doc)


def refuse_late(doc) -> None:
    """GİB takes no answer after its deadline: say so before trying to send one."""
    end = deadline(doc)
    if end and now_datetime() > end:
        frappe.throw(
            _("Yanıt süresi {0} tarihinde doldu ({1} gün); sistem üzerinden yanıt verilemez.").format(
                frappe.format(end, {"fieldtype": "Datetime"}), answer_days(doc)
            )
        )


# Scheduled -------------------------------------------------------------------------------------


def expire() -> None:
    """Hourly: records still waiting whose deadline passed are "Süre Doldu"."""
    from trebelge.received import DOCTYPE

    table = frappe.qb.DocType(DOCTYPE)
    (
        frappe.qb.update(table)
        .set(table.answer_state, EXPIRED)
        .where((table.answer_state == WAITING) & (table.answer_deadline < now_datetime()))
    ).run()


def remind() -> None:
    """Daily: tell the users who can answer about the records whose deadline is within two days."""
    from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
    from frappe.permissions import get_doctype_roles
    from frappe.utils.user import get_users_with_role

    from trebelge.received import DOCTYPE

    records = frappe.get_all(
        DOCTYPE,
        filters={"answer_state": WAITING, "answer_deadline": ["<=", add_days(now_datetime(), REMIND_DAYS)]},
        fields=["name", "document_type", "invoice_number", "supplier_name", "answer_deadline"],
        order_by="answer_deadline asc",
    )
    if not records:
        return
    users = sorted(
        {user for role in get_doctype_roles(DOCTYPE, "write") for user in get_users_with_role(role)} - {"Administrator", "Guest"}
    )
    if not users:
        return
    for record in records:
        subject = _("{0} {1} ({2}) için yanıt süresi {3} tarihinde doluyor.").format(
            record.document_type,
            record.invoice_number or record.name,
            record.supplier_name or "-",
            frappe.format(record.answer_deadline, {"fieldtype": "Datetime"}),
        )
        enqueue_create_notification(
            users,
            {
                "type": "Alert",
                "subject": subject,
                "document_type": DOCTYPE,
                "document_name": record.name,
                "dedupe_on": ["document_type", "document_name", "subject"],
            },
        )


def fill_all(cursor: str) -> None:
    """Background work (trebelge.background): deadline and answer state of the records kept before
    these fields; quick, in one go."""
    from trebelge.received import DOCTYPE

    records = frappe.get_all(
        DOCTYPE,
        filters={"document_type": ["in", ["e-Fatura", "e-İrsaliye"]], "answer_state": ["is", "not set"]},
        fields=["name", "document_type", "profile_id", "status", "received_on"],
    )
    now = now_datetime()
    for record in records:
        state = answer_state(record, now)
        if state:
            frappe.db.set_value(
                DOCTYPE, record.name, {"answer_deadline": deadline(record), "answer_state": state}, update_modified=False
            )
    return None


# The decision to book a commercial invoice -----------------------------------------------------------


def needs_decision(record, now: datetime | None = None) -> bool:
    """A commercial invoice not accepted, whose booking the user has not decided yet: rejected, or
    unanswered within its deadline. One left unanswered past its deadline counts as accepted
    (Türk Ticaret Kanunu 21/2): nothing to decide."""
    if not (
        record
        and record.get("document_type") == "e-Fatura"
        and record.get("profile_id") == ANSWER_PROFILE
        and record.get("answer") != "KABUL"
        and record.get("status") != ACCEPTED
        and not record.get("booking_decision_on")
    ):
        return False
    rejected = record.get("status") == "Reddedildi" or record.get("answer") == "RED"
    return rejected or not deemed_accepted(record, now)


def deemed_accepted(record, now: datetime | None = None) -> bool:
    """Unanswered past its deadline: accepted by law (Türk Ticaret Kanunu 21/2)."""
    end = deadline(record)
    return bool(
        record.get("status") in OPEN_STATUSES
        and record.get("answer") != "RED"
        and end
        and (now or now_datetime()) > end
    )


def situation(record) -> str:
    """The facts the user decides on, in one sentence."""
    end = deadline(record)
    when = frappe.format(end, {"fieldtype": "Datetime"}) if end else "-"
    if record.get("status") == "Reddedildi" or record.get("answer") == "RED":
        return _("{0} numaralı ticari faturaya RED yanıtı verildi.").format(record.invoice_number)
    if end and now_datetime() > end:
        return _(
            "{0} numaralı ticari faturaya {1} tarihine kadar yanıt verilmedi; Türk Ticaret Kanunu 21/2 gereği "
            "kabul edilmiş sayılır, sistem üzerinden artık yanıt verilemez."
        ).format(record.invoice_number, when)
    return _("{0} numaralı ticari faturaya henüz yanıt verilmedi; yanıt için son: {1}.").format(record.invoice_number, when)


def _record_fields() -> list[str]:
    return [
        "name",
        "document_type",
        "profile_id",
        "status",
        "answer",
        "received_on",
        "invoice_number",
        "booking_decision_on",
    ]


def record_for_purchase_invoice(pi) -> frappe._dict | None:
    """The received e-Fatura of a Purchase Invoice: linked to it, else the one its bill number and
    supplier name (as trebelge.received.link_by_number links it on save)."""
    from trebelge.received import DOCTYPE, EFATURA, _free_records

    record = frappe.db.get_value(DOCTYPE, {"purchase_invoice": pi.name}, _record_fields(), as_dict=True)
    if record or not (pi.get("bill_no") or "").strip() or not pi.get("supplier") or pi.get("is_return"):
        return record
    tax_id = frappe.db.get_value("Supplier", pi.supplier, "tax_id")
    candidates = [
        candidate.name
        for candidate in _free_records(EFATURA, {"company": pi.company, "invoice_number": pi.bill_no.strip()})
        if candidate.supplier == pi.supplier or (tax_id and candidate.sender_vkn == tax_id)
    ]
    if len(candidates) != 1:
        return None
    return frappe.db.get_value(DOCTYPE, candidates[0], _record_fields(), as_dict=True)


def _question(record) -> dict:
    return {
        "record": record.name,
        "invoice_number": record.invoice_number,
        "message": situation(record),
    }


@frappe.whitelist(methods=["POST"])
def decision_for_received(name: str) -> dict | None:
    """"Alış Faturası Oluştur": the question to ask first, or None."""
    from trebelge.received import DOCTYPE

    frappe.has_permission(DOCTYPE, "read", doc=name, throw=True)
    record = frappe.db.get_value(DOCTYPE, name, _record_fields(), as_dict=True)
    return _question(record) if needs_decision(record) else None


@frappe.whitelist(methods=["POST"])
def decision_for_purchase_invoice(name: str) -> dict | None:
    """Submit of a Purchase Invoice: the question to ask first, or None."""
    pi = frappe.get_doc("Purchase Invoice", name)
    pi.check_permission("read")
    record = record_for_purchase_invoice(pi)
    return _question(record) if needs_decision(record) else None


@frappe.whitelist(methods=["POST"])
def record_decision(record: str, purchase_invoice: str | None = None) -> None:
    """The user chose to book the invoice: keep who, when and the answer state then; comment on the
    received record and on the Purchase Invoice."""
    from trebelge.received import DOCTYPE

    if purchase_invoice:
        frappe.has_permission("Purchase Invoice", "submit", doc=purchase_invoice, throw=True)
    else:
        frappe.has_permission("Purchase Invoice", "create", throw=True)
    doc = frappe.get_doc(DOCTYPE, record)
    doc.check_permission("read")
    if not needs_decision(doc):
        return
    text = situation(doc)
    frappe.db.set_value(
        DOCTYPE,
        doc.name,
        {"booking_decision_by": frappe.session.user, "booking_decision_on": now_datetime(), "booking_decision_note": text},
        update_modified=False,
    )
    comment = _("Kayıt kararı: {0} Kullanıcı faturayı yine de kaydetmeye karar verdi.").format(text)
    doc.add_comment("Info", comment)
    if purchase_invoice:
        frappe.get_doc("Purchase Invoice", purchase_invoice).add_comment("Info", comment)


def comment_on_new_purchase_invoice(record, purchase_invoice: str) -> None:
    """A Purchase Invoice made from a record whose booking was decided carries the decision too."""
    if record.get("booking_decision_on") and record.get("booking_decision_note"):
        frappe.get_doc("Purchase Invoice", purchase_invoice).add_comment(
            "Info", _("Kayıt kararı ({0}): {1}").format(record.booking_decision_by, record.booking_decision_note)
        )


def before_submit(pi, method=None) -> None:
    """Purchase Invoice: a commercial invoice not accepted is booked only once the user has decided
    (the form asks before submit; a submit from elsewhere is sent to the form)."""
    record = record_for_purchase_invoice(pi)
    if needs_decision(record):
        frappe.throw(
            _("{0} Faturayı formdan onaylayın: onaylarken kararınız sorulur.").format(situation(record)),
            title=_("Ticari Fatura Yanıtı"),
        )

