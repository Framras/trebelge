# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The delivery notes of a Sales Invoice cancelled because its buyer rejected it (user, 17 December 2026).

The buyer's RED cancels the invoice (trebelge.rejections). Then each submitted Delivery Note of the
invoice (its lines' ``delivery_note``, or delivery note lines ``against_sales_invoice`` it):
- still billed by another submitted invoice: left, with a comment;
- sent as e-İrsaliye (an e-Belge is bound to it, trebelge.sent.is_sent): never cancelled by code. The
  System Managers get a ToDo on it; one of them cancels (and may delete) it by hand. The ToDo closes
  when the delivery note is cancelled or deleted (``close_todos``);
- otherwise (no e-Belge bound): cancelled. One that cannot be is left, with the reason, and the
  e-Belge users are told.
The report "Reddedilen Faturaların İrsaliyeleri" shows every delivery note of a rejected invoice and
what became of it.
"""

from __future__ import annotations

import frappe
from frappe import _

DN = "Delivery Note"
SAVEPOINT = "trebelge_rejected_delivery"
ROLE = "System Manager"
TODO_MARK = "Reddedilen faturanın irsaliyesi"
# What became of a delivery note of a rejected invoice (the report's "Durum").
CANCELLED, WITH_ADMIN, BILLED_ELSEWHERE, NOT_CANCELLED = (
    "İptal Edildi", "Sistem Yöneticisinde", "Başka Faturada", "İptal Edilemedi"
)


def delivery_notes(invoice: str, docstatus: tuple[int, ...] = (1,)) -> list[str]:
    """The Delivery Notes of ``invoice``, in either direction of linking."""
    names = set(
        frappe.get_all("Sales Invoice Item", filters={"parent": invoice, "delivery_note": ["is", "set"]}, pluck="delivery_note")
    )
    names |= set(frappe.get_all("Delivery Note Item", filters={"against_sales_invoice": invoice}, pluck="parent"))
    if not names:
        return []
    return frappe.get_all(DN, filters={"name": ["in", sorted(names)], "docstatus": ["in", docstatus]}, pluck="name", order_by="name asc")


def billed_elsewhere(delivery_note: str, invoice: str) -> list[str]:
    """The other submitted Sales Invoices that bill ``delivery_note``."""
    found = set(
        frappe.get_all(
            "Sales Invoice Item",
            filters={"delivery_note": delivery_note, "parent": ["!=", invoice], "docstatus": 1},
            pluck="parent",
        )
    )
    against = frappe.get_all(
        "Delivery Note Item",
        filters={"parent": delivery_note, "against_sales_invoice": ["not in", ["", invoice]]},
        pluck="against_sales_invoice",
    )
    if against:
        found |= set(frappe.get_all("Sales Invoice", filters={"name": ["in", against], "docstatus": 1}, pluck="name"))
    return sorted(found)


def state(delivery_note: str, invoice: str) -> str:
    """What became of a delivery note of a rejected invoice."""
    from trebelge.sent import is_sent

    doc = frappe.get_doc(DN, delivery_note)
    if doc.docstatus == 2:
        return CANCELLED
    if billed_elsewhere(delivery_note, invoice):
        return BILLED_ELSEWHERE
    if is_sent(doc):
        return WITH_ADMIN
    return NOT_CANCELLED


def handle(invoice: str, record, why: str) -> None:
    """After the rejected ``invoice`` was cancelled: its delivery notes (see the module)."""
    from trebelge.rejections import _alert
    from trebelge.sent import is_sent

    for name in delivery_notes(invoice):
        doc = frappe.get_doc(DN, name)
        others = billed_elsewhere(name, invoice)
        if others:
            _comment(doc, record, _("{0} iptal edilmedi: {1} faturasında da var. {2}").format(name, ", ".join(others), why))
        elif is_sent(doc):
            message = _("{0}: {1} e-İrsaliye olarak gönderildi; kod iptal etmez. Sistem Yöneticisi isterse İptal ile (uyarıyı onaylayarak) iptal eder. {2}").format(
                TODO_MARK, name, why
            )
            _assign(name, message)
            _comment(doc, record, message)
        else:
            _cancel(doc, record, why, _alert)


def _cancel(doc, record, why: str, alert) -> None:
    frappe.db.savepoint(SAVEPOINT)
    try:
        doc.flags.ignore_permissions = True
        doc.cancel()
    except Exception as e:
        frappe.db.rollback(save_point=SAVEPOINT)
        frappe.clear_messages()
        frappe.log_error(title=_("Reddedilen faturanın irsaliyesi iptal edilemedi: {0}").format(doc.name))
        reason = frappe.utils.strip_html(str(e)) or type(e).__name__
        message = _("{0} iptal edilemedi; elle iptal edin. {1} Neden: {2}").format(doc.name, why, reason)
        _comment(doc, record, message)
        alert(record, message)
        return
    _comment(doc, record, _("{0} iptal edildi (e-Belgesi yok). {1}").format(doc.name, why))


def _comment(doc, record, message: str) -> None:
    doc.add_comment("Info", message)
    record.add_comment("Info", message)


def _assign(delivery_note: str, message: str) -> None:
    """A ToDo on the delivery note for every enabled System Manager (Administrator when there is none)."""
    from frappe.desk.form.assign_to import _add
    from frappe.utils.user import get_users_with_role

    users = sorted(set(get_users_with_role(ROLE)) - {"Administrator", "Guest"}) or ["Administrator"]
    _add({"assign_to": users, "doctype": DN, "name": delivery_note, "description": message}, ignore_permissions=True)


def close_todos(doc, method=None) -> None:
    """on_cancel / on_trash of a Delivery Note: its open ToDos about the rejected invoice are closed."""
    for name in frappe.get_all(
        "ToDo",
        filters={"reference_type": DN, "reference_name": doc.name, "status": "Open", "description": ["like", f"%{TODO_MARK}%"]},
        pluck="name",
    ):
        frappe.db.set_value("ToDo", name, "status", "Closed")
