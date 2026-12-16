# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The e-Belge fields of a document (mailbox, series, scenario) stay editable after submit, until it
is sent. A document counts as sent while the archive holds a copy of it whose sending record has not
failed or been cancelled, whichever app sent it; once its GİB Portal package is made; or once the
XML it was sent with from another system is assigned to it (its "e-Belge ETTN", trebelge.assign_sent)."""

from __future__ import annotations

import frappe
from frappe import _

# The link field of a sending record to the document it sends.
LINKS = {
    "Sales Invoice": "sales_invoice",
    "Purchase Invoice": "purchase_invoice",
    "Delivery Note": "delivery_note",
    "Stock Entry": "stock_entry",
}
FIELDS = (
    "efatura_alias",
    "eirsaliye_alias",
    "ebelge_series",
    "ebelge_send_lots",
    "efatura_scenario",
    "eirsaliye_scenario",
    "eirsaliye_type",
    "printed_despatch_no",
    "printed_despatch_date",
)
NOT_SENT = ("Hata", "İptal Edildi")


def is_sent(doc) -> bool:
    from trebelge.archive import ARCHIVE

    if doc.get("ebelge_ettn"):
        return True
    link = LINKS[doc.doctype]
    copies = frappe.get_all(
        ARCHIVE,
        filters={"source_name": doc.name, "docstatus": 1},
        fields=["record_doctype", "record_name"],
        distinct=True,
        order_by=None,
    )
    for copy in copies:
        # The sending app may have been uninstalled; names of different doctypes may be the same.
        if not frappe.db.exists("DocType", copy.record_doctype) or not frappe.get_meta(copy.record_doctype).has_field(link):
            continue
        if frappe.db.exists(copy.record_doctype, {"name": copy.record_name, link: doc.name, "status": ["not in", NOT_SENT]}):
            return True
    return _has_portal_package(doc)


def _has_portal_package(doc) -> bool:
    """A GİB Portal package made before packages got a sending record: its ZIP is on the invoice.
    Packages made since have a sending record and an archive copy, found above."""
    from trebelge.portal import NUMBER_FIELD

    number = (doc.get(NUMBER_FIELD) or "").strip() if doc.doctype == "Sales Invoice" else None
    return bool(
        number
        and frappe.db.exists(
            "File", {"attached_to_doctype": doc.doctype, "attached_to_name": doc.name, "file_name": f"{number}.zip"}
        )
    )


def lock_fields(doc, method=None) -> None:
    """before_update_after_submit: refuse a change of the e-Belge fields of a sent document."""
    before = doc.get_doc_before_save()
    if not before:
        return
    from trebelge.portal import NUMBER_FIELDS

    # The number field (Fatura No, İrsaliye No) too: it holds the number the document was sent with.
    fields = (*FIELDS, NUMBER_FIELDS[doc.doctype]) if doc.doctype in NUMBER_FIELDS else FIELDS
    changed = [f for f in fields if doc.meta.has_field(f) and (doc.get(f) or "") != (before.get(f) or "")]
    if changed and is_sent(before):
        frappe.throw(
            _("{0} e-belge olarak gönderildi; {1} değiştirilemez.").format(
                doc.name, ", ".join(_(doc.meta.get_label(f)) for f in changed)
            ),
            title=_("e-Belge"),
        )


def onload(doc, method=None) -> None:
    """For the form: the e-Belge fields of a sent document are read-only."""
    if doc.docstatus == 1:
        doc.set_onload("ebelge_sent", is_sent(doc))
