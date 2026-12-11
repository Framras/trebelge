# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""ERPNext documents of a rejected e-Belge are cancelled (user, 11 December 2026).

Both directions:
- Outward: the receiver rejects our document: our commercial e-Fatura (TICARIFATURA) is answered
  RED (its sending record turns "Reddedildi"), or our e-İrsaliye is answered with an İrsaliye
  Yanıtı that accepts nothing ("Red"). The Sales Invoice, Purchase Invoice (return) or Delivery
  Note it was sent for is cancelled. A rejected document can also be cancelled by hand
  (trebelge.sending.block_cancel lets it through).
- Inward: we reject a received document: our RED to a commercial e-Fatura (sent through
  trebelge, or found at the integrator, e.g. given in its portal), or our İrsaliye Yanıtı that
  accepts nothing. The Purchase Invoice, Purchase Receipt or Sales Invoice return made from it is
  cancelled. While a received document waits for our answer, none is made from it
  (``refuse_while_waiting``).

Cancelled, never deleted. A document that cannot be cancelled (a payment, a return or a later
document is linked to it, ...) is left as it is: a comment on it and on the e-Belge record, and a
notification to the users who work on e-Belge, say why; a draft gets the same note. Each rule runs
once, when the rejection arrives (a status that changes), never again on later saves or re-reads.
"""

from __future__ import annotations

import frappe
from frappe import _

RECEIVED, SENT = "TR GIB Gelen e-Belge", "TR GIB Giden e-Belge"
REJECTED = "Reddedildi"
RECEIPT_REJECTED = "Red"  # İrsaliye Yanıtı that accepts nothing (trebelge.received.receipt_result)
COMMERCIAL = "TICARIFATURA"
# Received record field -> the ERPNext document made from it
RECEIVED_LINKS = {"purchase_invoice": "Purchase Invoice", "purchase_receipt": "Purchase Receipt", "sales_invoice": "Sales Invoice"}
SAVEPOINT = "trebelge_rejected"


# Outward ----------------------------------------------------------------------------------------


def sent_changed(doc, method=None) -> None:
    """on_change of a sending record: our commercial e-Fatura answered RED by its buyer."""
    from trebelge.sent_answers import ANSWER_TYPES

    if doc.document_type in ANSWER_TYPES or doc.get("profile_id") != COMMERCIAL:
        return
    if doc.status != REJECTED or not doc.has_value_changed("status"):
        return
    _cancel_source(doc, _("Alıcı e-Belgeyi reddetti ({0}).").format(doc.invoice_number or doc.name))


def sent_despatch_answered(sent: str, result: str | None, earlier: str | None) -> None:
    """A received İrsaliye Yanıtı linked to our e-İrsaliye (trebelge.received): nothing accepted."""
    if result != RECEIPT_REJECTED or earlier == RECEIPT_REJECTED:
        return
    doc = frappe.get_doc(SENT, sent)
    _cancel_source(doc, _("Alıcı irsaliyeyi İrsaliye Yanıtı ile reddetti ({0}).").format(doc.invoice_number or doc.name))


def _cancel_source(record, why: str) -> None:
    from trebelge.sending import LINK_FIELDS

    for doctype, link in LINK_FIELDS.items():
        name = record.get(link) if record.meta.has_field(link) else None
        if not name:
            continue
        newest = frappe.get_all(SENT, filters={link: name}, order_by="creation desc", limit=1, pluck="name")
        if newest and newest[0] == record.name:  # an older record does not decide for a newer one
            cancel(doctype, name, record, why)


def rejected_sent(record) -> bool:
    """A sending record whose document the receiver rejected (it may be cancelled)."""
    return record.get("status") == REJECTED or record.get("receipt_result") == RECEIPT_REJECTED


# Inward -----------------------------------------------------------------------------------------


def received_changed(doc, method=None) -> None:
    """on_change of a received record: our rejection reached the integrator."""
    from trebelge.received import EIRSALIYE, receipt_result

    if not doc.has_value_changed("status"):
        return
    if doc.document_type == EIRSALIYE:
        if doc.status != "Yanıtlandı" or receipt_result(doc.despatch_lines) != RECEIPT_REJECTED:
            return
        why = _("İrsaliyeyi İrsaliye Yanıtı ile reddettik ({0}).").format(doc.invoice_number or doc.name)
    elif doc.status == REJECTED:
        why = _("e-Faturayı reddettik ({0}).").format(doc.invoice_number or doc.name)
    else:
        return
    for field, doctype in RECEIVED_LINKS.items():
        name = doc.get(field)
        if name and frappe.db.exists(doctype, name):
            cancel(doctype, name, doc, why)


def waiting_for_answer(doc) -> bool:
    """A received document that asks for our answer, before the answer is sent and its deadline passes."""
    from trebelge.answers import WAITING, answer_state

    return doc.get("status") == "Yanıt Kuyrukta" or answer_state(doc) == WAITING


def refuse_while_waiting(doc) -> None:
    """Nothing is made from a received document waiting for our answer (user, 11 December 2026)."""
    if not waiting_for_answer(doc):
        return
    when = frappe.format(doc.answer_deadline, {"fieldtype": "Datetime"}) if doc.get("answer_deadline") else "-"
    frappe.throw(
        _(
            "Bu e-Belge yanıt bekliyor (son yanıt: {0}). Önce yanıtı gönderin; yanıtsız süresi dolarsa da "
            "oluşturulabilir."
        ).format(when),
        title=_("Yanıt bekleniyor"),
    )


# Cancelling -------------------------------------------------------------------------------------


def cancel(doctype: str, name: str, record, why: str) -> bool:
    """Cancel a submitted document of a rejected e-Belge; one that cannot be is left, with a note."""
    doc = frappe.get_doc(doctype, name)
    if doc.docstatus == 2:
        return True
    if doc.docstatus == 0:
        _note(doc, record, _("{0} {1} taslak; iptal edilecek bir şey yok, gerekmiyorsa silin. {2}").format(_(doctype), name, why))
        return False
    frappe.db.savepoint(SAVEPOINT)
    try:
        doc.flags.ignore_permissions = True
        doc.cancel()
    except Exception as e:
        frappe.db.rollback(save_point=SAVEPOINT)
        frappe.clear_messages()
        frappe.log_error(title=_("Reddedilen e-Belgenin belgesi iptal edilemedi: {0}").format(name))
        reason = frappe.utils.strip_html(str(e)) or type(e).__name__
        _note(doc, record, _("{0} {1} iptal edilemedi; elle iptal edin. {2} Neden: {3}").format(_(doctype), name, why, reason))
        return False
    message = _("{0} {1} iptal edildi. {2}").format(_(doctype), name, why)
    doc.add_comment("Info", message)
    record.add_comment("Info", message)
    return True


def _note(doc, record, message: str) -> None:
    doc.add_comment("Info", message)
    record.add_comment("Info", message)
    _alert(record, message)


def _alert(record, subject: str) -> None:
    """Notify the users who work on the e-Belge record."""
    from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
    from frappe.permissions import get_doctype_roles
    from frappe.utils.user import get_users_with_role

    users = sorted(
        {user for role in get_doctype_roles(record.doctype, "write") for user in get_users_with_role(role)}
        - {"Administrator", "Guest"}
    )
    if not users:
        return
    try:
        enqueue_create_notification(
            users,
            {"type": "Alert", "subject": subject, "document_type": record.doctype, "document_name": record.name},
        )
    except Exception:
        # The comments carry the note; a notification that cannot be queued does not undo them.
        frappe.log_error(title=_("Reddedilen e-Belge bildirimi gönderilemedi: {0}").format(record.name))
