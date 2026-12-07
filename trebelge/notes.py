"""e-Belge Notları: the notes (cbc:Note) of a Sales Invoice, a purchase return or a Delivery Note,
shown as rows on its e-Belge tab.

- Automatic rows ("Otomatik") are built from the document on every save, the same notes the
  e-Belge gets: for an invoice ``trebelge.outgoing.sales_invoice._notes`` (and the app hook
  ``trebelge_invoice_notes``), for a Delivery Note its Remarks. The user cannot change them; they
  change with the document.
- Manual rows ("Elle") are the user's own notes, kept after the automatic ones, also after submit.
- Once the document is sent, the rows are fixed.

The e-Belge is written with the automatic notes built at sending time followed by the manual rows.
"""

from __future__ import annotations

import frappe
from frappe import _

TABLE = "ebelge_notes"
AUTOMATIC = "Otomatik"
MANUAL = "Elle"


def automatic_notes(doc) -> list[str]:
    """The notes the document's e-Belge gets from the document itself."""
    # A despatch (Delivery Note, hot-sale Stock Entry) carries no taxes: its remarks only.
    if doc.doctype in ("Delivery Note", "Stock Entry"):
        remarks = (doc.get("remarks") or "").strip()
        return [remarks] if remarks and remarks != "No Remarks" else []
    from trebelge.outgoing.sales_invoice import _exemptions, _notes

    exemptions = _exemptions(doc)
    line_taxes = {
        name: [{"code": exemption["code"], "reason": exemption["name"]}] for name, exemption in exemptions.items()
    }
    return _notes(doc, line_taxes)


def manual_notes(doc) -> list[str]:
    return [row.note.strip() for row in doc.get(TABLE) or [] if row.source != AUTOMATIC and (row.note or "").strip()]


def ebelge_notes(doc, automatic: list[str]) -> list[str]:
    """The e-Belge's notes: ``automatic`` (built when sending), then the user's rows."""
    return [note for note in automatic if note] + manual_notes(doc)


def rows_after(rows: list, automatic: list[str]) -> list[dict]:
    """The table after a save: the automatic notes, then the user's rows in their order."""
    manual = [
        {"note": row.note, "source": MANUAL}
        for row in rows
        if row.source != AUTOMATIC and (row.note or "").strip()
    ]
    return [{"note": note, "source": AUTOMATIC} for note in automatic if note] + manual


def _applies(doc) -> bool:
    if not doc.meta.has_field(TABLE):
        return False
    return doc.doctype != "Purchase Invoice" or bool(doc.get("is_return"))


def refresh(doc, method=None) -> None:
    """validate / before_update_after_submit: rebuild the automatic rows, keep the user's."""
    if not _applies(doc):
        return
    if doc.docstatus == 1:
        from trebelge.sent import is_sent

        if is_sent(doc):
            return
    muted = frappe.flags.mute_messages
    try:
        # A note that cannot be built yet (e.g. an exemption code still in test) must not stop
        # the save; sending builds the notes again and reports the problem there.
        frappe.flags.mute_messages = True
        automatic = automatic_notes(doc)
    except frappe.ValidationError:
        automatic = [row.note for row in doc.get(TABLE) or [] if row.source == AUTOMATIC]
    finally:
        frappe.flags.mute_messages = muted
    doc.set(TABLE, rows_after(doc.get(TABLE) or [], automatic))


def _rows(doc) -> list[tuple[str, str]]:
    return [(row.source, (row.note or "").strip()) for row in doc.get(TABLE) or []]


def lock(doc, method=None) -> None:
    """before_update_after_submit: the notes of a sent document cannot change."""
    if not doc.meta.has_field(TABLE):
        return
    before = doc.get_doc_before_save()
    if not before or _rows(before) == _rows(doc):
        return
    from trebelge.sent import is_sent

    if is_sent(before):
        frappe.throw(
            _("{0} e-belge olarak gönderildi; e-Belge Notları değiştirilemez.").format(doc.name), title=_("e-Belge")
        )
