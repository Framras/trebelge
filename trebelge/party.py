# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The e-Fatura / e-İrsaliye user flags of Customers and Suppliers.

The flags decide whether an invoice goes as e-Fatura or e-Arşiv and where an e-İrsaliye is
sent. They are kept current from GİB's user list (``trebelge.api``) or an integrator, which
write them directly. A person may change them only with the System Manager role: on the form
they are read-only for everyone else, and a change through the form, Data Import or the API is
refused.
"""

from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.utils import cint

FLAGS = ("is_efatura_user", "is_eirsaliye_user")
FLAG_ROLE = "System Manager"


def guard_ebelge_flags(doc, method=None) -> None:
    """Refuse a change of the flags by anyone without the System Manager role."""
    changed = [
        field
        for field in FLAGS
        if doc.meta.has_field(field)
        and (cint(doc.get(field)) if doc.is_new() else doc.has_value_changed(field))
    ]
    if changed and FLAG_ROLE not in frappe.get_roles():
        frappe.throw(
            _("{0} yalnız {1} rolüyle değiştirilebilir; GİB kullanıcı listesinden güncellenir.").format(
                ", ".join(_(doc.meta.get_label(field)) for field in changed), _(FLAG_ROLE)
            ),
            frappe.PermissionError,
        )


def check_company_numbers(doc, method=None) -> None:
    """validate on Company: the MERSİS no has 16 digits (written on its e-documents)."""
    doc.mersis_no = re.sub(r"\s", "", doc.get("mersis_no") or "")
    doc.ticaret_sicil_no = (doc.get("ticaret_sicil_no") or "").strip()
    if doc.mersis_no and not re.fullmatch(r"[0-9]{16}", doc.mersis_no):
        frappe.throw(_("MERSİS No 16 haneli olmalı."))
