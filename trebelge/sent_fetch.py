# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

""""Gönderilmiş e-Belgeleri Al ve Eşleştir": the integrator lists what the company sent, and each
document is matched like an uploaded file (trebelge.ebelge_files).

A document issued on the integrator's own portal, or sent by another system, is otherwise unknown
here until the user uploads its XML. The integrator (``Integrator.fetch_sent``) gives the signed
XML of every e-Fatura, e-Arşiv or e-İrsaliye the company sent in a period; trebelge queues them as
"TR GIB e-Belge Dosyasi" rows with the integrator's id, and the background runner matches them:
- already kept (same file, or the ETTN of a sending or UBL record) → "Zaten Var", nothing changes;
- exactly one document of the same number and party → matched: ETTN written, the document closed
  for sending, the e-Belge kept; its sending record names the integrator (not ``eslestir``), so its
  status is followed and a buyer's RED is caught like for one trebelge sent;
- none or several → "Eşleşmedi" with the candidate documents of the party; the user picks one or
  leaves it. Nothing creates or closes an ERPNext document by itself.

From a button on the integrator app's own company settings (the dialog in
``public/js/sent_fetch_dialog.js``), for those who may change the company's "TR GIB eBelge Company
Settings"; and, when "Gönderilmiş e-Belgeleri Her Gün Al (gün)" is set there, every day for the
last that many days (off by default).
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import add_days, cint, getdate, now_datetime, today

from trebelge.incoming_refetch import _check, _tell
from trebelge.integrators import SETTINGS_DOCTYPE, Integrator, integrator_by_id

TITLE = _("Gönderilmiş e-Belgeleri Al")
BATCH = 200  # XMLs queued per commit
MAX_DAYS = 366


@frappe.whitelist()
def document_types(company: str, integrator: str) -> list[str]:
    """The sent document types the integrator can list for the company; empty when none."""
    _check(company)
    return list(integrator_by_id(company, integrator).sent_types)


@frappe.whitelist(methods=["POST"])
def fetch(company: str, integrator: str, document_type: str, start_date: str, end_date: str | None = None) -> str:
    """Queue the fetch of what ``company`` sent through ``integrator`` (its id) from ``start_date`` to
    ``end_date`` (today when empty); returns the message shown."""
    _check(company)
    _integrator(company, integrator, document_type)
    start, end = _period(start_date, end_date)
    enqueue(company, integrator, document_type, start, end, frappe.session.user)
    return _("{0} için {1} – {2} arasında gönderilmiş {3} belgeleri entegratörden alınıyor; eşleştirme bitince bildirilir.").format(
        company, frappe.format(start, {"fieldtype": "Date"}), frappe.format(end, {"fieldtype": "Date"}), document_type
    )


def enqueue(company: str, integrator: str, document_type: str, start, end, user: str | None) -> None:
    frappe.enqueue(
        "trebelge.sent_fetch.run",
        queue="long",
        timeout=3600,
        job_id=f"trebelge_sent_fetch::{company}::{integrator}::{document_type}",
        deduplicate=True,
        enqueue_after_commit=True,
        company=company,
        integrator=integrator,
        document_type=document_type,
        start_date=str(start),
        end_date=str(end),
        user=user,
    )


def run(company: str, integrator: str, document_type: str, start_date: str, end_date: str, user: str | None) -> None:
    """The job: take the documents from the integrator and queue them for matching."""
    from trebelge import background
    from trebelge.ebelge_files import SETTINGS, WORK, extract_files

    upload_id = f"{integrator}-{now_datetime().strftime('%Y%m%d%H%M%S')}"
    try:
        found = _integrator(company, integrator, document_type).fetch_sent(document_type, getdate(start_date), getdate(end_date))
        lines, files, total = [], [], 0
        for item in found:
            files.append(item)
            if len(files) >= BATCH:
                total += len(files)
                lines += extract_files(files, upload_id, integrator)[1:]
                files = []
                frappe.db.commit()  # a long period is not one transaction
        if files:
            total += len(files)
            lines += extract_files(files, upload_id, integrator)[1:]
    except Exception:
        frappe.db.rollback()
        frappe.log_error(title=_("{0}: {1} {2}").format(TITLE, company, document_type))
        if user:
            _tell(user, _("{0} gönderilmiş {1} belgeleri alınamadı; ayrıntı Hata Günlüğü'nde.").format(company, document_type), "red")
        return
    summary = _("{0}: entegratör {1} gönderilmiş {2} belgesi verdi; eşleştirme için sıraya alındı.").format(company, total, document_type)
    values = {"assign_result": "\n".join([summary, *lines]), "last_upload": upload_id, "last_run": now_datetime()}
    if user:
        values["last_upload_by"] = user
    frappe.db.set_single_value(SETTINGS, values)
    background.add(WORK)
    frappe.db.commit()
    if user:
        _tell(user, summary, "blue")


def daily() -> None:
    """For each company with "Gönderilmiş e-Belgeleri Her Gün Al (gün)" set: the last that many days,
    every sent type its integrator can list. Off (0) by default."""
    for row in frappe.get_all(
        SETTINGS_DOCTYPE, filters={"fetch_sent_days": [">", 0]}, fields=["company", "integrator", "fetch_sent_days"]
    ):
        if not row.integrator:
            continue
        try:
            types = integrator_by_id(row.company, row.integrator).sent_types
        except Exception:
            frappe.log_error(title=_("{0}: {1}").format(TITLE, row.company))
            continue
        end = getdate(today())
        start = add_days(end, -min(cint(row.fetch_sent_days), MAX_DAYS))
        for document_type in types:
            enqueue(row.company, row.integrator, document_type, start, end, None)


def _period(start_date: str, end_date: str | None):
    start, end = getdate(start_date), getdate(end_date or today())
    if end > getdate(today()):
        frappe.throw(_("Bitiş tarihi bugünden sonra olamaz."), title=TITLE)
    if start > end:
        frappe.throw(_("Başlangıç tarihi bitişten sonra olamaz."), title=TITLE)
    if (end - start).days > MAX_DAYS:
        frappe.throw(_("En çok {0} günlük dönem alınabilir.").format(MAX_DAYS), title=TITLE)
    return start, end


def _integrator(company: str, key: str, document_type: str) -> Integrator:
    integrator = integrator_by_id(company, key)
    if document_type not in integrator.sent_types:
        frappe.throw(
            _("{0} entegratörü gönderilmiş {1} belgelerini veremiyor.").format(integrator.label or key, document_type), title=TITLE
        )
    return integrator
