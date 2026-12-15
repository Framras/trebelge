# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""GİB's check (XSD and schematron) when an ERPNext document is submitted.

The sending job checks the same XML (``trebelge.sending``), but by then the document is submitted and in
the ledgers. Here its XML is built inside the submit itself: a finding refuses the submit with GİB's own
message, the whole submit is undone and the document stays a draft the user can correct.

Checked: a Sales Invoice, a Purchase Invoice return and a Delivery Note of a company that sends that
document type through trebelge. Not checked, because trebelge sends no e-Belge for them: a document closed
to sending (``trebelge.closed``), and a return whose e-Belge was received from the other party. A Stock
Entry is not checked either: nothing on it says whether a transfer goes as an e-İrsaliye.

When the XML cannot be built (an address part is missing, ...) there is nothing to check: the reason is
shown and the document is submitted, as before; sending it still needs the correction.
"""

from __future__ import annotations

import frappe
from frappe import _

from trebelge.closed import is_closed

SAVEPOINT = "trebelge_submit_check"
TITLE = "GİB doğrulaması yapılamadı"


def check(doc, method=None) -> None:
    """on_submit: refuse the submit of a document whose e-Belge GİB's XSD or schematron refuses."""
    from trebelge import sending

    frappe.db.savepoint(SAVEPOINT)
    try:
        if not is_sent_here(doc):
            return
        xml, profile = _unsigned_xml(doc)
    except frappe.ValidationError as e:
        frappe.db.rollback(save_point=SAVEPOINT)
        frappe.clear_last_message()  # said below, as a warning
        _not_checked(str(e))
        return
    except Exception:
        # A fault of ours, not of the document: the submit does not wait for its correction.
        trace = frappe.get_traceback()
        frappe.db.rollback(save_point=SAVEPOINT)
        frappe.log_error(title=f"{TITLE}: {doc.name}", message=trace)
        _not_checked(_("Ayrıntı Error Log kaydında."))
        return
    frappe.db.rollback(save_point=SAVEPOINT)  # the UBL records built for the check are not kept
    sending._check(xml, profile)


def is_sent_here(doc) -> bool:
    """Does trebelge send an e-Belge for ``doc``?"""
    from trebelge import portal, received, sending, series
    from trebelge.direct import sends_directly
    from trebelge.integrators import SETTINGS_DOCTYPE

    if is_closed(doc):
        return False
    if doc.doctype == "Purchase Invoice" and not doc.get("is_return"):
        return False
    if doc.doctype == "Delivery Note" and doc.get("is_return"):
        return False  # the sender of the goods issues its e-İrsaliye
    link = received.LINKS.get(doc.doctype)
    if link and doc.get("is_return") and frappe.db.exists(received.DOCTYPE, {link: doc.name}):
        return False
    document_type = series.document_type(doc)
    if sending.sends(doc.company, doc.doctype) or sends_directly(doc.company, document_type, doc.doctype):
        return True
    # GİB Portal: only e-Fatura of Sales Invoices (trebelge.portal)
    return (
        doc.doctype == "Sales Invoice"
        and document_type == series.EFATURA
        and frappe.db.get_value(SETTINGS_DOCTYPE, {"company": doc.company}, "integrator") == portal.NAME
    )


def _unsigned_xml(doc) -> tuple[bytes, str]:
    """(XML, its ProfileID) with a placeholder number: the real one is given when it is sent."""
    from trebelge import series
    from trebelge.outgoing.preview import PREVIEW_PREFIX, invoice_profile

    if doc.doctype == "Delivery Note":
        from trebelge.scenarios import despatch_profile

        profile = despatch_profile(doc)
    elif doc.doctype == "Purchase Invoice":
        from trebelge.outgoing.purchase_return import return_profile

        profile = return_profile(doc)
    else:
        profile = invoice_profile(doc)
    number = f"{PREVIEW_PREFIX}{str(doc.posting_date)[:4]}000000001"
    return series._xml(doc, number, None), profile


def _not_checked(reason: str) -> None:
    frappe.msgprint(reason, title=_(TITLE), indicator="orange")
