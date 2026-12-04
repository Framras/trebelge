# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The company's own sender mailboxes (GİB gönderici birim etiketi, GB alias).

"Gönderici Etiketlerini Doldur" on "TR GIB eBelge Company Settings":
1. the company's record in GİB's user list (``newUserPkList.xml``) is read first. What it says is
   shown read-only on the settings; its sender (GB) mailboxes are taken, receiver (PK) ones never;
2. when the company has an integrator that reports sender mailboxes, its answer wins where it differs.

A mailbox already on the settings is kept while it is still active; otherwise the newest active
one is taken. Without an active mailbox the field stays as it is.
"""

from __future__ import annotations

import frappe
from frappe import _

from trebelge.aliases import EFATURA, EIRSALIYE, user_details
from trebelge.api import user_list_path
from trebelge.integrators import SETTINGS_DOCTYPE, get_integrator

FIELDS = {EFATURA: "efatura_sender_alias", EIRSALIYE: "eirsaliye_sender_alias"}
# What GİB's list says about the company, read-only
GIB_FIELDS = {EFATURA: "gib_efatura_aliases", EIRSALIYE: "gib_eirsaliye_aliases"}
EVENT = "trebelge_sender_aliases"


@frappe.whitelist(methods=["POST"])
def fill_sender_aliases(settings: str) -> str:
    """Start the fill on a worker (the GİB file is large)."""
    frappe.has_permission(SETTINGS_DOCTYPE, "write", doc=settings, throw=True)
    company, integrator = frappe.db.get_value(SETTINGS_DOCTYPE, settings, ["company", "integrator"])
    if not (frappe.db.get_value("Company", company, "tax_id") or "").strip():
        frappe.throw(_("{0} şirketinin vergi numarası (Tax ID) girilmemiş.").format(company))
    if not integrator and not user_list_path():
        frappe.throw(
            _("GİB kullanıcı listesi dosyası yok ve entegratör seçilmemiş."), title=_("Gönderici Etiketleri")
        )
    frappe.enqueue(
        "trebelge.sender_aliases.update_sender_aliases",
        queue="long",
        settings=settings,
        user=frappe.session.user,
        job_id=f"trebelge_sender_aliases::{settings}",
        deduplicate=True,
    )
    return _("Gönderici etiketleri aranıyor; bitince gösterilir.")


def update_sender_aliases(settings: str, user: str | None = None) -> list[str]:
    """Worker: GİB's list first, then the integrator; returns (and sends ``user``) what was done."""
    doc = frappe.get_doc(SETTINGS_DOCTYPE, settings)
    tax_id = (frappe.db.get_value("Company", doc.company, "tax_id") or "").strip()
    messages, changed = [], False

    path = user_list_path()
    if path:
        listed = gib_aliases(tax_id, path)
        for kind, field in GIB_FIELDS.items():
            text = "\n".join(listed.get(kind) or [])
            changed |= text != (doc.get(field) or "")
            doc.set(field, text)
        senders = {kind: [alias for alias in aliases if is_sender(alias)] for kind, aliases in listed.items()}
        _apply(doc, senders, _("GİB listesi"), messages)

    integrator = get_integrator(doc.company)
    if integrator:
        _apply(doc, integrator.sender_aliases() or {}, doc.integrator, messages)

    if changed or messages:
        doc.save()
    if not messages:
        messages.append(_("Gönderici etiketleri değişmedi."))
    if user:
        frappe.publish_realtime(EVENT, {"settings": settings, "messages": messages}, user=user)
    return messages


def gib_aliases(tax_id: str, path: str) -> dict[str, list[str]]:
    """The active mailboxes of ``tax_id`` in GİB's list, newest first, per document type."""
    found: dict[str, list[tuple[str, str]]] = {}
    for box in (user_details(tax_id, path) or {}).get("mailboxes", []):
        if box["active"] and box["alias"]:
            found.setdefault(box["document_type"], []).append((box["creation_time"] or "", box["alias"]))
    return {kind: [alias for _time, alias in sorted(rows, reverse=True)] for kind, rows in found.items()}


def is_sender(alias: str) -> bool:
    """A sender mailbox by its name: "urn:mail:defaultgb@..."; the list itself does not say."""
    return alias.lower().split("@")[0].endswith("gb")


def choose(current: str | None, active: list[str]) -> str | None:
    """Keep ``current`` while it is active, else the newest active one; nothing active: keep it."""
    if not active or current in active:
        return current
    return active[0]


def _apply(doc, found: dict[str, list[str]], source: str, messages: list[str]) -> bool:
    changed = False
    for kind, field in FIELDS.items():
        current = doc.get(field)
        new = choose(current, found.get(kind) or [])
        if new != current:
            doc.set(field, new)
            messages.append(_("{0} gönderici etiketi: {1} ({2})").format(kind, new, source))
            changed = True
    return changed
