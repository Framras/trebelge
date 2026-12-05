# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

""""e-Belge Durumu" (``ebelge_status``) on the documents that are sent as e-Belge: Sales Invoice,
Delivery Note, Purchase Invoice (return e-Fatura) and Stock Entry (e-İrsaliye).

UBL-TR carries no status in the document: GİB's system responses and the buyer's answer come
separately, and each integrator reports them in its own words. So the field is read-only text: the
status of the document's newest sending record, as that record has it (Kuyrukta, Gönderildi,
Tamamlandı, Kabul Edildi, Reddedildi, Hata, İptal Edildi...).

A sending record follows its document with ``follow`` on ``on_change``: trebelge's own
("TR GIB Giden e-Belge") here, an integrator app's in that app's hooks.
"""

from __future__ import annotations

import frappe

from trebelge.sent import LINKS

FIELD = "ebelge_status"


def follow(doc, method=None) -> None:
    """on_change of a sending record: its status on the document it sends, when it is that
    document's newest record (an older one changing later does not overwrite it)."""
    for doctype, link in LINKS.items():
        source = doc.get(link)
        if not source or not doc.meta.has_field(link):
            continue
        newest = frappe.get_all(doc.doctype, filters={link: source}, order_by="creation desc", limit=1, pluck="name")
        if newest and newest[0] != doc.name:
            continue
        set_status(doctype, source, doc.get("status"))


def set_status(doctype: str, name: str, status: str | None) -> None:
    """Write ``status`` into the document's "e-Belge Durumu" (read-only), without touching its
    modified time."""
    if not frappe.get_meta(doctype).has_field(FIELD):
        return
    value = (status or "").strip()[:140] or None
    if frappe.db.get_value(doctype, name, FIELD) != value:
        frappe.db.set_value(doctype, name, FIELD, value, update_modified=False)
