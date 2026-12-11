# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

""""Gelen e-Belgeleri Yeniden Al": an integrator lists its received e-Fatura or e-İrsaliye of a
company again from a chosen date, and the ones the system does not hold are stored.

For when received documents are missing (deleted, or never stored): the integrator keeps them, so
they can be taken again. Documents already in the system are left as they are. An action on the
integrator (user, 11 December 2026): a button on the integrator app's own company settings (e.g.
"Izibiz Company Settings") opens the dialog trebelge gives (``public/js/refetch_dialog.js``) with the
company and the integrator's id. For those who may change the company's "TR GIB eBelge Company
Settings". That integrator does the work (``Integrator.refetch_incoming``) on a worker; the user who
asked is told the result.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import getdate, today

from trebelge.integrators import SETTINGS_DOCTYPE, Integrator, integrator_by_id

TITLE = _("Gelen e-Belgeleri Yeniden Al")


@frappe.whitelist()
def document_types(company: str, integrator: str) -> list[str]:
    """The received document types the integrator can list again for the company; empty when none."""
    _check(company)
    return list(integrator_by_id(company, integrator).incoming_types)


@frappe.whitelist(methods=["POST"])
def refetch(company: str, integrator: str, document_type: str, start_date: str) -> str:
    """Queue the re-fetch from ``integrator`` (its id) for ``company``; returns the message shown."""
    _check(company)
    _integrator(company, integrator, document_type)
    start = getdate(start_date)
    if start > getdate(today()):
        frappe.throw(_("Başlangıç tarihi bugünden sonra olamaz."), title=TITLE)
    frappe.enqueue(
        "trebelge.incoming_refetch.run",
        queue="long",
        timeout=3600,
        job_id=f"trebelge_refetch::{company}::{integrator}::{document_type}",
        deduplicate=True,
        enqueue_after_commit=True,
        company=company,
        integrator=integrator,
        document_type=document_type,
        start_date=str(start),
        user=frappe.session.user,
    )
    return _("{0} için {1} tarihinden bugüne gelen {2} belgeleri entegratörden yeniden alınıyor; bitince bildirilir.").format(
        company, frappe.format(start, {"fieldtype": "Date"}), document_type
    )


def run(company: str, integrator: str, document_type: str, start_date: str, user: str) -> None:
    """The job: ask the integrator, then tell the user."""
    try:
        result = _integrator(company, integrator, document_type).refetch_incoming(document_type, getdate(start_date))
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


def _check(company: str) -> None:
    """Those who may change the company's e-Belge settings (System Manager)."""
    name = frappe.db.get_value(SETTINGS_DOCTYPE, {"company": company}, "name")
    if not name:
        frappe.throw(_("{0} için e-Belge Şirket Ayarları yok.").format(company), title=TITLE)
    frappe.get_doc(SETTINGS_DOCTYPE, name).check_permission("write")


def _integrator(company: str, key: str, document_type: str) -> Integrator:
    integrator = integrator_by_id(company, key)
    if document_type not in integrator.incoming_types:
        frappe.throw(
            _("{0} entegratörü {1} belgelerini yeniden alamıyor.").format(integrator.label or key, document_type), title=TITLE
        )
    return integrator


def _tell(user: str, message: str, indicator: str) -> None:
    """On screen if the user is there, and in their notifications."""
    frappe.publish_realtime("msgprint", {"title": TITLE, "message": message, "indicator": indicator}, user=user)
    frappe.get_doc(
        {"doctype": "Notification Log", "for_user": user, "type": "Alert", "subject": TITLE, "email_content": message}
    ).insert(ignore_permissions=True)
