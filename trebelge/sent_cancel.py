# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""A System Manager cancels by hand a document whose e-Belge was sent (user, 17 December 2026).

trebelge.sending.block_cancel refuses the cancel of a sent document: the e-Belge at the integrator and
GİB stays valid. A System Manager may still cancel the ERPNext document after a warning that says so
(public/js/ebelge_sent_cancel.js); the cancel carries trebelge.sending.CONFIRMED_CANCEL. Code never does
it on its own: a rejected invoice's sent delivery note waits for this (trebelge.rejected_delivery).
Nothing of the e-Belge is changed: the sending record, its state and its archive stay.

Delivery Note, Stock Entry and Purchase Invoice (return). The Sales Invoice has the same in fiaerp
(fiaerp.sent_invoice_cancel); for the Delivery Note this warning is the one kept (user, 18 December 2026).
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import format_datetime, get_fullname, now_datetime

from trebelge.sending import CANCELLED, CONFIRMED_CANCEL, FAILED, NO_STATUS, QUEUED, RECORD, newest_record

DOCTYPES = ("Delivery Note", "Stock Entry", "Purchase Invoice")


@frappe.whitelist()
def find_sent(doctype: str, name: str) -> dict | None:
    """The sending record that makes trebelge refuse the cancel (the rule of sending.block_cancel), or None."""
    if doctype not in DOCTYPES:
        return None
    frappe.has_permission(doctype, "read", doc=name, throw=True)
    record = newest_record(doctype, name)
    if not record or record.status in (FAILED, CANCELLED, QUEUED) or record.integrator in NO_STATUS:
        return None
    return frappe.db.get_value(RECORD, record.name, ["name", "invoice_number", "ettn", "document_type"], as_dict=True)


@frappe.whitelist(methods=["POST"])
def cancel_sent(doctype: str, name: str) -> None:
    """Cancels the document after the System Manager confirmed the warning."""
    frappe.only_for("System Manager")
    if doctype not in DOCTYPES:
        frappe.throw(_("{0} burada iptal edilmez.").format(_(doctype)))
    frappe.has_permission(doctype, "cancel", doc=name, throw=True)
    if frappe.db.get_value(doctype, name, "docstatus") != 1:
        frappe.throw(_("{0} {1} onaylanmış değil.").format(_(doctype), name))
    sent = find_sent(doctype, name)
    if not sent:
        frappe.throw(_("{0} için gönderilmiş bir e-Belge yok; İptal ile iptal edin.").format(name))
    doc = frappe.get_doc(doctype, name)
    doc.add_comment(
        "Info",
        _("{0}, {1}: e-Belge {2} (ETTN {3}). Sistem Yöneticisi uyarıyı onaylayarak iptal etti.").format(
            get_fullname(frappe.session.user), format_datetime(now_datetime()), sent.invoice_number or sent.name, sent.ettn
        ),
    )
    doc.flags[CONFIRMED_CANCEL] = True
    doc.cancel()
