"""e-Belge Notları: the notes (cbc:Note) of a Sales Invoice, a purchase return or a Delivery Note,
shown as rows on its e-Belge tab.

- Automatic rows ("Otomatik") are built from the document on every save, the same notes the
  e-Belge gets: for an invoice ``trebelge.outgoing.sales_invoice._notes`` (and the app hook
  ``trebelge_invoice_notes``), for a Delivery Note its Remarks.
- Manual rows ("Elle") are the user's own notes, kept after the automatic ones, also after submit.
- The user may edit or delete an automatic row. From then on ("Notlar Elle Düzenlendi" is ticked)
  no row is built again: the e-Belge gets the rows as they are. Where they
  differ from the document (an earlier total, a deleted line) the user is warned on save, on submit
  and before sending; nothing is changed. Unticking the box
  builds the automatic rows again.
- Once the document is sent, the rows are fixed.

Otherwise the e-Belge is written with the automatic notes built at sending time followed by the
manual rows.
"""

from __future__ import annotations

import frappe
from frappe import _

TABLE = "ebelge_notes"
EDITED = "ebelge_notes_edited"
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
    """The e-Belge's notes: ``automatic`` (built when sending), then the user's rows; the rows as
    they are when the user has edited them."""
    if doc.get(EDITED):
        return [row.note.strip() for row in doc.get(TABLE) or [] if (row.note or "").strip()]
    return [note for note in automatic if note] + manual_notes(doc)


def rows_after(rows: list, automatic: list[str]) -> list[dict]:
    """The table after a save: the automatic notes, then the user's rows in their order."""
    manual = [
        {"note": row.note, "source": MANUAL}
        for row in rows
        if row.source != AUTOMATIC and (row.note or "").strip()
    ]
    return [{"note": note, "source": AUTOMATIC} for note in automatic if note] + manual


def automatic_rows_changed(before, doc) -> bool:
    """Did the user edit or delete an automatic row since ``before``, the document as last saved?"""
    now = {row.name: (row.note or "").strip() for row in doc.get(TABLE) or []}
    return any(
        now.get(row.name) != (row.note or "").strip() for row in before.get(TABLE) or [] if row.source == AUTOMATIC
    )


def _built(doc) -> list[str] | None:
    """The automatic notes; None when one cannot be built yet (e.g. an exemption code still in test):
    that must not stop the save; sending builds the notes again and reports the problem there."""
    muted = frappe.flags.mute_messages
    try:
        frappe.flags.mute_messages = True
        return automatic_notes(doc)
    except frappe.ValidationError:
        return None
    finally:
        frappe.flags.mute_messages = muted


def differences(doc) -> list[str]:
    """Where the notes the user edited differ from what the document gives now: an automatic row it
    no longer gives (edited, or an earlier total), a note of the document that is not among the rows."""
    if not doc.get(EDITED):
        return []
    automatic = _built(doc)
    if automatic is None:
        return []
    automatic = [note.strip() for note in automatic if (note or "").strip()]
    rows = [(row.source, (row.note or "").strip()) for row in doc.get(TABLE) or []]
    texts = {note for _source, note in rows}
    return [
        _("e-Belge Notu belgeyle uyuşmuyor: {0}").format(note)
        for source, note in rows
        if source == AUTOMATIC and note and note not in automatic
    ] + [_("Belgeden oluşan not e-Belgede yok: {0}").format(note) for note in automatic if note not in texts]


def warn_differences(before, doc) -> None:
    """Said when a save changes the differences, and on submit; the send confirmation lists them too
    (trebelge.scenarios.send_warnings). Nothing is blocked or changed: the user decides."""
    found = differences(doc)
    if not found or doc.get("ebelge_closed"):
        return
    submitting = doc.docstatus == 1 and before and before.docstatus == 0
    if not submitting and before and differences(before) == found:
        return
    frappe.msgprint(
        "<br>".join(frappe.utils.escape_html(message) for message in found),
        title=_("e-Belge Notları"),
        indicator="orange",
    )


def _applies(doc) -> bool:
    if not doc.meta.has_field(TABLE):
        return False
    return doc.doctype != "Purchase Invoice" or bool(doc.get("is_return"))


def refresh(doc, method=None) -> None:
    """validate / before_update_after_submit: rebuild the automatic rows, keep the user's; leave the
    rows as they are once the user has edited or deleted an automatic one."""
    if not _applies(doc):
        return
    if doc.docstatus == 1:
        from trebelge.sent import is_sent

        if is_sent(doc):
            return
    before = doc.get_doc_before_save()
    if before and not before.get(EDITED) and not doc.get(EDITED) and automatic_rows_changed(before, doc):
        doc.set(EDITED, 1)
    if doc.get(EDITED):
        warn_differences(before, doc)
        return
    automatic = _built(doc)
    if automatic is None:
        automatic = [row.note for row in doc.get(TABLE) or [] if row.source == AUTOMATIC]
    doc.set(TABLE, rows_after(doc.get(TABLE) or [], automatic))


def _rows(doc) -> tuple:
    return bool(doc.get(EDITED)), [(row.source, (row.note or "").strip()) for row in doc.get(TABLE) or []]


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
