# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""An invoice dated before the last e-Belge sent in its series.

The numbers of a series follow the invoice dates, and an integrator may refuse an older one ("Son
gönderdiğiniz fatura tarihinden daha eski tarihli bir fatura gönderemezsiniz"). That answer comes after
the submit, when the date can only be changed by cancelling and amending; so it is said on save. Only a
warning: whether and when the invoice is sent is the user's decision.

The numbers start again each year, so only e-Belge of the invoice's own year count.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.query_builder.functions import Coalesce
from frappe.utils import formatdate, getdate

RECORD = "TR GIB Giden e-Belge"
NOT_SENT = ("Kuyrukta", "Hata")


def last_sent(company: str, document_type: str, prefix: str, year: int) -> frappe._dict | None:
    """The latest dated invoice sent with series ``prefix`` in ``year``: ``number`` and ``date``."""
    record = frappe.qb.DocType(RECORD)
    sale, purchase = frappe.qb.DocType("Sales Invoice"), frappe.qb.DocType("Purchase Invoice")
    date = Coalesce(sale.posting_date, purchase.posting_date)
    rows = (
        frappe.qb.from_(record)
        .left_join(sale)
        .on(sale.name == record.sales_invoice)
        .left_join(purchase)
        .on(purchase.name == record.purchase_invoice)
        .select(record.invoice_number.as_("number"), date.as_("date"))
        .where(record.company == company)
        .where(record.document_type == document_type)
        .where(record.invoice_number.like(f"{prefix}{year}%"))
        .where(record.status.notin(NOT_SENT))
        .where(date.isnotnull())
        .orderby(date, order=frappe.qb.desc)
        .orderby(record.invoice_number, order=frappe.qb.desc)
        .limit(1)
    ).run(as_dict=True)
    return rows[0] if rows else None


def hint(doc) -> str | None:
    """The warning for a Sales Invoice or a Purchase Invoice return that trebelge sends, or None."""
    from trebelge.series import document_series
    from trebelge.submit_check import is_sent_here

    if doc.doctype not in ("Sales Invoice", "Purchase Invoice") or not doc.get("posting_date") or not is_sent_here(doc):
        return None
    series = document_series(doc)
    date = getdate(doc.posting_date)
    last = last_sent(doc.company, series.document_type, series.prefix, date.year)
    if not last or date >= getdate(last.date):
        return None
    return _(
        "Fatura tarihi ({0}), {1} serisinden gönderilen son e-Belgenin tarihinden ({2}, {3}) eski. Entegratör, son"
        " gönderilenden eski tarihli faturayı kabul etmeyebilir. Tarihi değiştirecekseniz faturayı onaylamadan önce"
        " değiştirin."
    ).format(formatdate(date), series.prefix, formatdate(last.date), last.number)
