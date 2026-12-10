# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

""""e-Belge Durumu" (``ebelge_status``) on the documents that are sent as e-Belge: Sales Invoice,
Delivery Note, Purchase Invoice (return e-Fatura) and Stock Entry (e-İrsaliye).

UBL-TR carries no status in the document: GİB's system responses and the buyer's answer come
separately, and each integrator reports them in its own words. So the field is read-only text: the
status of the document's newest sending record, as that record has it (Kuyrukta, Gönderildi,
Tamamlandı, Kabul Edildi, Reddedildi, Hata, İptal Edildi...).

A sending record follows its document with ``follow`` on ``on_change``: trebelge's own
("TR GIB Giden e-Belge") here, an integrator app's in that app's hooks. An export invoice's
customs declaration that GTB reported back (GÇB Tescil No, Fiili İhracat Tarihi) follows the same
way, read-only on the Sales Invoice.
"""

from __future__ import annotations

import frappe

from trebelge.sent import LINKS

FIELD = "ebelge_status"
# Sending record field -> Sales Invoice field (the same names), shown on an export invoice.
CUSTOMS = ("gcb_tescil_no", "fiili_ihracat_tarihi")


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
        set_customs(doctype, source, doc)


def copy_reported_customs() -> None:
    """Every sent export invoice's reported customs declaration onto its Sales Invoice (after the
    update that added the fields; trebelge.background)."""
    record = "TR GIB Giden e-Belge"
    names = frappe.get_all(
        record,
        filters={"sales_invoice": ["is", "set"]},
        or_filters={"gcb_tescil_no": ["is", "set"], "fiili_ihracat_tarihi": ["is", "set"]},
        order_by="creation asc",
        pluck="name",
    )
    for name in names:
        doc = frappe.get_doc(record, name)
        newest = frappe.get_all(record, filters={"sales_invoice": doc.sales_invoice}, order_by="creation desc", limit=1, pluck="name")
        if newest and newest[0] == name and frappe.db.exists("Sales Invoice", doc.sales_invoice):
            set_customs("Sales Invoice", doc.sales_invoice, doc)


def set_customs(doctype: str, name: str, record) -> None:
    """The customs declaration of an export invoice on the document, once reported (never cleared:
    a later status check without it keeps what GTB gave)."""
    from frappe.utils import getdate

    meta = frappe.get_meta(doctype)
    values = {}
    for field in CUSTOMS:
        value = record.get(field) if record.meta.has_field(field) else None
        if not value or not meta.has_field(field):
            continue
        if meta.get_field(field).fieldtype == "Date":
            try:
                value = getdate(value)
            except Exception:
                continue  # not a date: kept on the sending record only
        values[field] = value
    current = frappe.db.get_value(doctype, name, list(values), as_dict=True) if values else None
    changed = {field: value for field, value in values.items() if str(current.get(field) or "") != str(value)}
    if changed:
        frappe.db.set_value(doctype, name, changed, update_modified=False)


def set_status(doctype: str, name: str, status: str | None) -> None:
    """Write ``status`` into the document's "e-Belge Durumu" (read-only), without touching its
    modified time."""
    if not frappe.get_meta(doctype).has_field(FIELD):
        return
    value = (status or "").strip()[:140] or None
    if frappe.db.get_value(doctype, name, FIELD) != value:
        frappe.db.set_value(doctype, name, FIELD, value, update_modified=False)
