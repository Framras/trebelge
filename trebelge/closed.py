# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Documents closed to e-document sending: "e-Belge Gönderimine Kapalı" (``ebelge_closed``).

A document entered when the system went live, or sent as an e-document from another system, must
not be sent again. The user ticks the box on the form (it stays editable after submit) or closes
many at once from the list. An opening invoice (``is_opening`` = Yes) is always closed. Its return
is not: ERPNext copies ``is_opening`` into it, but a return made now is issued as an e-document.

Every way of sending builds the e-document with trebelge's ``make_ubl_*``; they call
``refuse_closed``, so no integrator, Doğrudan Entegrasyon or GİB Portal package sends a closed one.
A sent document cannot be closed (nor opened again): what was issued stays as it was.
"""

from __future__ import annotations

import frappe
from frappe import _

FIELD = "ebelge_closed"
DOCTYPES = ("Sales Invoice", "Purchase Invoice", "Delivery Note", "Stock Entry")
INVOICES = ("Sales Invoice", "Purchase Invoice")
SAVEPOINT = "trebelge_closed"
BULK_INLINE = 20  # more than this many documents are closed by a background job


def is_opening(doc) -> bool:
    """An opening invoice, not a return against one."""
    return doc.doctype in INVOICES and doc.get("is_opening") == "Yes" and not doc.get("is_return")


def is_closed(doc) -> bool:
    return bool(doc.get(FIELD)) or is_opening(doc)


def refuse_closed(doc) -> None:
    """Refuse to build the e-document of a closed document."""
    if is_closed(doc):
        frappe.throw(
            _("{0} e-belge gönderimine kapalı; e-belge olarak gönderilmez.").format(doc.name),
            title=_("e-Belge"),
        )


def closed_names(doctype: str, names: list[str]) -> set[str]:
    """Those of ``names`` that are closed (opening invoices included)."""
    if not names:
        return set()
    filters = {"name": ["in", names]}
    closed = set(frappe.get_all(doctype, filters={**filters, FIELD: 1}, pluck="name"))
    if doctype in INVOICES:
        opening = {**filters, "is_opening": "Yes", "is_return": 0}
        closed.update(frappe.get_all(doctype, filters=opening, pluck="name"))
    return closed


def validate(doc, method=None) -> None:
    """validate and before_update_after_submit: an opening invoice is closed; a sent one keeps its state."""
    if is_opening(doc):
        doc.set(FIELD, 1)
    before = doc.get_doc_before_save()
    if not before or bool(before.get(FIELD)) == bool(doc.get(FIELD)):
        return
    from trebelge.sent import LINKS, is_sent

    if doc.doctype in LINKS and is_sent(before):
        frappe.throw(
            _("{0} e-belge olarak gönderildi; e-belge gönderimine kapatılamaz ya da açılamaz.").format(doc.name),
            title=_("e-Belge"),
        )


@frappe.whitelist(methods=["POST"])
def set_closed(doctype: str, names: list[str] | str, closed: int | str = 1) -> dict:
    """Close (or, with ``closed`` = 0, open) many documents at once: the list's bulk action.

    Each document is saved, so the same rules as on the form apply. A few are done at once and
    their results returned; more go to a background job, which reports when done."""
    if doctype not in DOCTYPES:
        frappe.throw(_("{0} e-belge gönderilen bir belge türü değil.").format(_(doctype)), title=_("e-Belge"))
    names = frappe.parse_json(names) if isinstance(names, str) else names
    names = sorted(set(names or []))
    frappe.has_permission(doctype, "write", throw=True)
    if len(names) > BULK_INLINE:
        frappe.enqueue(
            "trebelge.closed.apply",
            queue="long",
            doctype=doctype,
            names=names,
            closed=frappe.utils.cint(closed),
            user=frappe.session.user,
            enqueue_after_commit=True,
        )
        return {"queued": len(names)}
    return apply(doctype, names, frappe.utils.cint(closed))


def apply(doctype: str, names: list[str], closed: int, user: str | None = None) -> dict:
    """Set ``ebelge_closed`` on each document the user may change; returns what was done."""
    if user:
        frappe.set_user(user)
    rows = frappe.get_all(
        doctype, filters={"name": ["in", names]}, fields=["name", "docstatus", FIELD], order_by="name"
    )
    changed, unchanged, failed = [], [], {}
    for row in rows:
        if row.docstatus == 2 or bool(row.get(FIELD)) == bool(closed):
            unchanged.append(row.name)
            continue
        frappe.db.savepoint(SAVEPOINT)
        try:
            doc = frappe.get_doc(doctype, row.name)
            doc.check_permission("write")
            doc.set(FIELD, closed)
            doc.save()
            if bool(doc.get(FIELD)) != bool(closed):  # an opening invoice stays closed
                unchanged.append(row.name)
            else:
                changed.append(row.name)
        except Exception as e:
            frappe.db.rollback(save_point=SAVEPOINT)  # this document only
            frappe.clear_last_message()
            failed[row.name] = frappe.utils.strip_html(str(e)) or type(e).__name__
    result = {"changed": changed, "unchanged": unchanged, "failed": failed}
    if user:
        frappe.db.commit()  # background job
        frappe.publish_realtime("msgprint", _summary(result), user=user)
    return result


def _summary(result: dict) -> str:
    lines = [_("e-Belge gönderimi: {0} belge değişti, {1} belge zaten öyleydi.").format(len(result["changed"]), len(result["unchanged"]))]
    lines += [f"{name}: {error}" for name, error in result["failed"].items()]
    return "<br>".join(frappe.utils.escape_html(line) for line in lines)
