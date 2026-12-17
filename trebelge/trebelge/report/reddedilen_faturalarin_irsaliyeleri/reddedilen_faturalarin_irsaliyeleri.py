# Copyright (c) 2026, Framras AS-Izmir and contributors
# For license information, please see license.txt

"""Reddedilen Faturaların İrsaliyeleri: every Delivery Note of a Sales Invoice its buyer rejected, and what
became of it (trebelge.rejected_delivery): İptal Edildi, Sistem Yöneticisinde (sent as e-İrsaliye: a
System Manager cancels it by hand), Başka Faturada, İptal Edilemedi. Reads only; changes nothing."""

from __future__ import annotations

import frappe
from frappe import _

from trebelge.rejected_delivery import BILLED_ELSEWHERE, NOT_CANCELLED, WITH_ADMIN, billed_elsewhere, delivery_notes, state

RECORD = "TR GIB Giden e-Belge"
OPEN = (WITH_ADMIN, NOT_CANCELLED)


def execute(filters: dict | None = None) -> tuple[list[dict], list[dict]]:
	filters = frappe._dict(filters or {})
	return columns(), data(filters)


def columns() -> list[dict]:
	return [
		{"fieldname": "sales_invoice", "label": _("Fatura"), "fieldtype": "Link", "options": "Sales Invoice", "width": 170},
		{"fieldname": "invoice_number", "label": _("e-Fatura No"), "fieldtype": "Data", "width": 150},
		{"fieldname": "customer", "label": _("Müşteri"), "fieldtype": "Link", "options": "Customer", "width": 160},
		{"fieldname": "rejected_on", "label": _("Red Görüldü"), "fieldtype": "Datetime", "width": 150},
		{"fieldname": "delivery_note", "label": _("İrsaliye"), "fieldtype": "Link", "options": "Delivery Note", "width": 170},
		{"fieldname": "despatch_number", "label": _("e-İrsaliye No"), "fieldtype": "Data", "width": 150},
		{"fieldname": "state", "label": _("Durum"), "fieldtype": "Data", "width": 150},
		{"fieldname": "note", "label": _("Açıklama"), "fieldtype": "Data", "width": 260},
	]


def data(filters) -> list[dict]:
	record_filters = {"status": "Reddedildi", "sales_invoice": ["is", "set"]}
	if filters.company:
		record_filters["company"] = filters.company
	if filters.from_date:
		record_filters["checked_at"] = [">=", filters.from_date]
	records = frappe.get_all(
		RECORD, filters=record_filters, fields=["sales_invoice", "invoice_number", "customer", "checked_at"], order_by="checked_at desc"
	)
	rows = []
	for record in records:
		for name in delivery_notes(record.sales_invoice, docstatus=(1, 2)):
			found = state(name, record.sales_invoice)
			if filters.open_only and found not in OPEN:
				continue
			despatch = frappe.get_all(
				RECORD, filters={"delivery_note": name}, fields=["invoice_number"], order_by="creation desc", limit=1, pluck="invoice_number"
			)
			rows.append(
				{
					"sales_invoice": record.sales_invoice,
					"invoice_number": record.invoice_number,
					"customer": record.customer,
					"rejected_on": record.checked_at,
					"delivery_note": name,
					"despatch_number": (despatch[0] if despatch else None) or frappe.db.get_value("Delivery Note", name, "ebelge_ettn"),
					"state": _(found),
					"note": _note(found, name, record.sales_invoice),
				}
			)
	return rows


def _note(found: str, delivery_note: str, invoice: str) -> str:
	if found == WITH_ADMIN:
		return _("e-İrsaliye gönderildi; Sistem Yöneticisi elle iptal eder.")
	if found == BILLED_ELSEWHERE:
		return _("Başka faturada da var: {0}.").format(", ".join(billed_elsewhere(delivery_note, invoice)))
	if found == NOT_CANCELLED:
		return _("İptal edilemedi; nedeni irsaliyenin yorumlarında.")
	return ""
