# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

""""Gelen e-Belgeleri Yeniden Al": the company's integrator lists its received e-Fatura or
e-İrsaliye again from a chosen date, and the ones the system does not hold are stored.

For when received documents are missing (deleted, or never stored): the integrator keeps them, so
they can be taken again. Documents already in the system are left as they are. An administrative
action: a button on the company's "TR GIB eBelge Company Settings", for those who may change them.
The integrator does the work (``Integrator.refetch_incoming``) on a worker; the user who asked is
told the result.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import getdate, today

from trebelge.integrators import SETTINGS_DOCTYPE, Integrator, get_integrator

TITLE = _("Gelen e-Belgeleri Yeniden Al")


@frappe.whitelist()
def document_types(settings: str) -> list[str]:
    """The received document types the company's integrator can list again; empty when none."""
    company = _company(settings)
    integrator = get_integrator(company)
    return list(integrator.incoming_types) if integrator else []


@frappe.whitelist(methods=["POST"])
def refetch(settings: str, document_type: str, start_date: str) -> str:
    """Queue the re-fetch for the company of ``settings``; returns the message shown."""
    company = _company(settings)
    _integrator(company, document_type)
    start = getdate(start_date)
    if start > getdate(today()):
        frappe.throw(_("Başlangıç tarihi bugünden sonra olamaz."), title=TITLE)
    frappe.enqueue(
        "trebelge.incoming_refetch.run",
        queue="long",
        timeout=3600,
        job_id=f"trebelge_refetch::{company}::{document_type}",
        deduplicate=True,
        enqueue_after_commit=True,
        company=company,
        document_type=document_type,
        start_date=str(start),
        user=frappe.session.user,
    )
    return _("{0} için {1} tarihinden bugüne gelen {2} belgeleri entegratörden yeniden alınıyor; bitince bildirilir.").format(
        company, frappe.format(start, {"fieldtype": "Date"}), document_type
    )


def run(company: str, document_type: str, start_date: str, user: str) -> None:
    """The job: ask the integrator, then tell the user."""
    try:
        result = _integrator(company, document_type).refetch_incoming(document_type, getdate(start_date))
    except Exception:
        frappe.log_error(title=_("{0}: {1} {2}").format(TITLE, company, document_type))
        _tell(user, _("{0} {1} belgeleri yeniden alınamadı; ayrıntı Hata Günlüğü'nde.").format(company, document_type), "red")
        return
    lines = [
        _("{0}: entegratör {1} {2} belgesi listeledi; {3} tanesi sisteme eklendi, diğerleri zaten vardı.").format(
            company, result.listed, document_type, result.added
        )
    ]
    if result.failed:
        lines.append(_("{0} belge kaydedilemedi; ayrıntı Hata Günlüğü'nde.").format(result.failed))
    if result.incomplete_days:
        lines.append(
            _("Şu günler entegratörün bir seferde verdiği sayıyı doldurdu, eksik kalmış olabilir: {0}.").format(
                ", ".join(result.incomplete_days)
            )
        )
    _tell(user, "<br>".join(lines), "orange" if result.failed or result.incomplete_days else "green")


def _company(settings: str) -> str:
    """The company of the settings the user may change (System Manager)."""
    doc = frappe.get_doc(SETTINGS_DOCTYPE, settings)
    doc.check_permission("write")
    return doc.company


def _integrator(company: str, document_type: str) -> Integrator:
    integrator = get_integrator(company)
    if not integrator:
        frappe.throw(_("{0} için entegratör seçilmemiş (e-Belge Şirket Ayarları).").format(company), title=TITLE)
    if document_type not in integrator.incoming_types:
        frappe.throw(
            _("{0} entegratörü {1} belgelerini yeniden alamıyor.").format(integrator.label or company, document_type), title=TITLE
        )
    return integrator


def _tell(user: str, message: str, indicator: str) -> None:
    """On screen if the user is there, and in their notifications."""
    frappe.publish_realtime("msgprint", {"title": TITLE, "message": message, "indicator": indicator}, user=user)
    frappe.get_doc(
        {"doctype": "Notification Log", "for_user": user, "type": "Alert", "subject": TITLE, "email_content": message}
    ).insert(ignore_permissions=True)
