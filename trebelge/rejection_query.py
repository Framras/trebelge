# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

""""Red Durumlarını Sorgula": every commercial e-Fatura (TICARIFATURA) of the company since a chosen
date, in both directions, is asked about at the integrator again, and the ERPNext invoice of each
rejected one is cancelled (user, 11 December 2026; trebelge.rejections).

- Sent: the status of each of our e-Faturas (``Integrator.invoice_status``), also those already
  accepted and those matched with "Eşleştir" or sent as a GİB Portal package (asked through the
  company's integrator; for those only a rejection is written, nothing else of their record changes).
- Received: the answer given to each received e-Fatura that has none on record
  (``Integrator.received_answer``), e.g. a RED given in the integrator's portal.

Then every rejected one since the date, newly found or known before, has its invoice cancelled if
it is still submitted; one that cannot be is noted on both documents and the users are alerted. An
administrative action: a button on the company's "TR GIB eBelge Company Settings", for those who
may change them. It runs on a worker, one invoice at a time (each kept as it is done); the user who
asked is told the result.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import getdate, today

from trebelge.incoming_refetch import _company, _tell
from trebelge.integrators import get_integrator
from trebelge.rejections import COMMERCIAL, RECEIVED, RECEIVED_LINKS, REJECTED, SENT

TITLE = _("Red Durumlarını Sorgula")
EFATURA = "e-Fatura"


@frappe.whitelist(methods=["POST"])
def query(settings: str, start_date: str) -> str:
    """Queue the query for the company of ``settings``; returns the message shown."""
    company = _company(settings)
    if not get_integrator(company):
        frappe.throw(_("{0} için entegratör seçilmemiş (e-Belge Şirket Ayarları).").format(company), title=TITLE)
    start = getdate(start_date)
    if start > getdate(today()):
        frappe.throw(_("Başlangıç tarihi bugünden sonra olamaz."), title=TITLE)
    frappe.enqueue(
        "trebelge.rejection_query.run",
        queue="long",
        timeout=4 * 3600,
        job_id=f"trebelge_rejection_query::{company}",
        deduplicate=True,
        enqueue_after_commit=True,
        company=company,
        start_date=str(start),
        user=frappe.session.user,
    )
    return _(
        "{0} için {1} tarihinden bugüne gönderilen ve gelen ticari e-Faturaların red durumu entegratörden "
        "sorgulanıyor; reddedilenlerin faturaları iptal edilir. Bitince bildirilir."
    ).format(company, frappe.format(start, {"fieldtype": "Date"}))


def run(company: str, start_date: str, user: str) -> None:
    """The job: ask about both directions, cancel the rejected ones' invoices, tell the user."""
    from frappe.utils import now_datetime

    start = getdate(start_date)
    started = now_datetime()
    counts = frappe._dict(sent=0, received=0, failed=0)
    try:
        integrator = get_integrator(company)
        for name in _sent(company, start):
            counts.sent += 1
            _ask_sent(name, integrator, counts)
        for name in _received(company, start):
            counts.received += 1
            _ask_received(name, counts)
        result = _cancel_rejected(company, start, started)
    except Exception:
        frappe.db.rollback()
        frappe.log_error(title=_("{0}: {1}").format(TITLE, company))
        _tell(user, _("{0}: red durumları sorgulanamadı; ayrıntı Hata Günlüğü'nde.").format(company), "red")
        return
    _tell(user, _report(company, start, counts, result), "orange" if counts.failed or result.left else "green")


# Asking ----------------------------------------------------------------------------------------


def _sent(company: str, start) -> list[str]:
    """Our commercial e-Faturas sent since ``start`` whose buyer's answer may still change what we know."""
    filters = {"company": company, "document_type": EFATURA, "profile_id": COMMERCIAL, "status": ["!=", REJECTED]}
    since = frappe.get_all(SENT, filters={**filters, "sent_at": [">=", start]}, pluck="name", order_by="sent_at asc")
    undated = frappe.get_all(
        SENT, filters={**filters, "sent_at": ["is", "not set"], "creation": [">=", start]}, pluck="name", order_by="creation asc"
    )
    return since + undated


def _ask_sent(name: str, integrator, counts) -> None:
    from trebelge.sending import CANCELLED, FAILED, NO_STATUS, QUEUED, refresh

    doc = frappe.get_doc(SENT, name)
    if doc.status in (QUEUED, FAILED, CANCELLED):
        return  # never reached the buyer
    try:
        if doc.integrator not in NO_STATUS:
            refresh(name)  # the record's own integrator; a rejection cancels the invoice (on_change)
        else:
            status = integrator.invoice_status(doc.document_type, doc.profile_id, doc.ettn)
            if status.status == REJECTED:  # only a rejection is written on a matched / portal record
                doc.update({"status": REJECTED, "status_code": status.code, "status_description": status.description})
                doc.save(ignore_permissions=True)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()
        counts.failed += 1
        frappe.log_error(title=_("{0}: {1}").format(TITLE, name))


def _received(company: str, start) -> list[str]:
    """Received commercial e-Faturas since ``start`` with no answer on record."""
    from trebelge.answers import OPEN_STATUSES

    return frappe.get_all(
        RECEIVED,
        filters={
            "company": company,
            "document_type": EFATURA,
            "profile_id": COMMERCIAL,
            "status": ["in", OPEN_STATUSES],
            "issue_date": [">=", start],
        },
        pluck="name",
        order_by="issue_date asc",
    )


def _ask_received(name: str, counts) -> None:
    from trebelge.answer_check import applied, ask

    try:
        doc = frappe.get_doc(RECEIVED, name)
        found = ask(doc)
        if found:
            applied(doc, found)  # a RED cancels the invoice made from it (on_change)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()
        counts.failed += 1
        frappe.log_error(title=_("{0}: {1}").format(TITLE, name))


# Cancelling ------------------------------------------------------------------------------------


def _cancel_rejected(company: str, start, started) -> frappe._dict:
    """Every rejected one since ``start``: its invoice cancelled if still submitted. Returns the
    rejected count, the invoices cancelled by this run (also those cancelled as their rejection was
    found) and those left open (could not be cancelled, or drafts)."""
    from trebelge.rejections import _cancel_source, cancel
    from trebelge.sending import LINK_FIELDS

    result = frappe._dict(rejected=0, cancelled=[], left=[])

    def classify(doctype, name):
        docstatus, modified = frappe.db.get_value(doctype, name, ["docstatus", "modified"]) or (None, None)
        if docstatus == 2 and modified and modified >= started:
            result.cancelled.append(name)
        elif docstatus in (0, 1):
            result.left.append(name)

    for name in frappe.get_all(
        SENT, filters={"company": company, "document_type": EFATURA, "profile_id": COMMERCIAL, "status": REJECTED}, pluck="name"
    ):
        doc = frappe.get_doc(SENT, name)
        if getdate(doc.sent_at or doc.creation) < start:
            continue
        result.rejected += 1
        sources = [(dt, doc.get(f)) for dt, f in LINK_FIELDS.items() if doc.meta.has_field(f) and doc.get(f)]
        sources = [(dt, n) for dt, n in sources if frappe.db.exists(dt, n)]
        if any(frappe.db.get_value(dt, n, "docstatus") == 1 for dt, n in sources):
            _cancel_source(doc, _("Alıcı e-Belgeyi reddetti ({0}).").format(doc.invoice_number or doc.name))
            frappe.db.commit()
        for doctype, source in sources:
            classify(doctype, source)

    for name in frappe.get_all(
        RECEIVED,
        filters={"company": company, "document_type": EFATURA, "status": REJECTED, "issue_date": [">=", start]},
        pluck="name",
    ):
        doc = frappe.get_doc(RECEIVED, name)
        result.rejected += 1
        why = _("e-Faturayı reddettik ({0}).").format(doc.invoice_number or doc.name)
        for field, doctype in RECEIVED_LINKS.items():
            source = doc.get(field)
            if not source or not frappe.db.exists(doctype, source):
                continue
            if frappe.db.get_value(doctype, source, "docstatus") == 1:
                cancel(doctype, source, doc, why)
                frappe.db.commit()
            classify(doctype, source)
    return result


def _report(company: str, start, counts, result) -> str:
    lines = [
        _("{0}: {1} tarihinden bugüne gönderilen {2} ve gelen {3} ticari e-Fatura sorgulandı.").format(
            company, frappe.format(start, {"fieldtype": "Date"}), counts.sent, counts.received
        ),
        _("Bu dönemde reddedilen: {0}. Faturası şimdi iptal edilen: {1}.").format(result.rejected, len(result.cancelled)),
    ]
    if result.cancelled:
        lines.append(", ".join(result.cancelled))
    if result.left:
        lines.append(
            _("İptal edilemeyen (yorumlarında nedeni var, elle iptal edin): {0}").format(", ".join(result.left))
        )
    if counts.failed:
        lines.append(_("{0} belge sorgulanamadı; ayrıntı Hata Günlüğü'nde.").format(counts.failed))
    return "<br>".join(lines)
