# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""What trebelge and the integrator apps need to know about Doğrudan Entegrasyon (the app
dogrudan_erpnext): which documents a company sends to GİB itself, and what GİB's zarf codes mean."""

from __future__ import annotations

import frappe

COMPLETED = {1300, 1235}  # delivered; 1235: delivered, then made subject to cancellation


def sends_directly(company: str, document_type: str, doctype: str = "Sales Invoice") -> bool:
    """Does ``company`` send ``document_type`` made from ``doctype`` to GİB itself, not by its
    Entegratör? Answered by the hook ``trebelge_sends_directly`` (functions with these arguments)."""
    return any(
        frappe.get_attr(method)(company, document_type, doctype)
        for method in frappe.get_hooks("trebelge_sends_directly")
    )


def outcome(code: int | None) -> str:
    """The record's status for a zarf status code."""
    if code in COMPLETED:
        return "Tamamlandı"
    if code is not None and (1110 <= code < 1200 or code in (1215, 1230)):
        return "Hata"
    return "Gönderildi"
