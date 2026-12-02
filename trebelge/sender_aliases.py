# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The company's own sender mailboxes (GİB gönderici birim etiketi, GB alias).

"Gönderici Etiketlerini Doldur" on "TR GIB eBelge Company Settings":
1. GİB's sender list (``newUserGbList.xml`` or ``.zip``, in the same folder as the receiver list)
   is read first and its active mailboxes are written;
2. when the company has an integrator, the integrator is asked too, and its answer wins where
   it differs.

A mailbox already on the settings is kept while it is still active; otherwise the newest active
one is taken. Without an active mailbox the field stays as it is.
"""

from __future__ import annotations

import os

import frappe
from frappe import _

from trebelge.aliases import EFATURA, EIRSALIYE, user_details
from trebelge.integrators import SETTINGS_DOCTYPE, get_integrator

GB_LIST_FILES = ("newUserGbList.xml", "newUserGbList.zip")
FIELDS = {EFATURA: "efatura_sender_alias", EIRSALIYE: "eirsaliye_sender_alias"}
EVENT = "trebelge_sender_aliases"


def gb_list_path() -> str | None:
    """The site's GİB sender-list file (xml, else zip), or None."""
    from trebelge.api import USER_LIST_DIR

    for name in GB_LIST_FILES:
        path = frappe.get_site_path(*USER_LIST_DIR, name)
        if os.path.isfile(path):
            return path
    return None


@frappe.whitelist(methods=["POST"])
def fill_sender_aliases(settings: str) -> str:
    """Start the fill on a worker (the GİB file is large)."""
    frappe.has_permission(SETTINGS_DOCTYPE, "write", doc=settings, throw=True)
    company = frappe.db.get_value(SETTINGS_DOCTYPE, settings, "company")
    if not (frappe.db.get_value("Company", company, "tax_id") or "").strip():
        frappe.throw(_("{0} şirketinin vergi numarası (Tax ID) girilmemiş.").format(company))
    if not gb_list_path() and not frappe.db.get_value(SETTINGS_DOCTYPE, settings, "integrator"):
        frappe.throw(_("GİB gönderici listesi dosyası yok ve entegratör seçilmemiş."), title=_("Gönderici Etiketleri"))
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

    path = gb_list_path()
    if path:
        changed |= _apply(doc, gib_sender_aliases(tax_id, path), _("GİB listesi"), messages)
    else:
        messages.append(_("GİB gönderici listesi dosyası yok."))

    integrator = get_integrator(doc.company)
    if integrator:
        changed |= _apply(doc, integrator.sender_aliases() or {}, doc.integrator, messages)

    if changed:
        doc.save()
    else:
        messages.append(_("Gönderici etiketleri değişmedi."))
    if user:
        frappe.publish_realtime(EVENT, {"settings": settings, "messages": messages}, user=user)
    return messages


def gib_sender_aliases(tax_id: str, path: str) -> dict[str, list[str]]:
    """The active mailboxes of ``tax_id`` in GİB's sender list, newest first, per document type."""
    details = user_details(tax_id, path)
    found: dict[str, list[tuple[str, str]]] = {}
    for box in (details or {}).get("mailboxes", []):
        if box["active"] and box["alias"]:
            found.setdefault(box["document_type"], []).append((box["creation_time"] or "", box["alias"]))
    return {kind: [alias for _time, alias in sorted(rows, reverse=True)] for kind, rows in found.items()}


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
