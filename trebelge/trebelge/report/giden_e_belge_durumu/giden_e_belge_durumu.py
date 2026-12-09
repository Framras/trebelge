# Copyright (c) 2026, Framras AS-Izmir and contributors
# For license information, please see license.txt

"""Giden e-Belge Durumu: each ERPNext document that goes out as an e-Belge, side by side with its
newest sending record, and what is in the way, so the user knows what to do. Reads only; changes
nothing. The counterpart of "Gelen e-Belge Durumu".

The documents: submitted (and cancelled) Sales Invoices, Purchase Invoice returns, Delivery Notes and
hot-sale Stock Entries (a Material Transfer with a driver or plate, or one already sent). A
document closed to e-Belge sending is left out unless asked for. A sending record whose ERPNext
document is gone is listed too. Every finding has a severity (Hata, Uyarı, Bilgi) and says what to do.
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, date_diff, flt, get_datetime, getdate, now_datetime, time_diff_in_hours, today

from trebelge.closed import FIELD as CLOSED
from trebelge.portal import NUMBER_FIELD

RECORD = "TR GIB Giden e-Belge"
# ERPNext DocType -> (link field on the sending record, party field, amount field)
SOURCES = {
	"Sales Invoice": ("sales_invoice", "customer", "grand_total"),
	"Purchase Invoice": ("purchase_invoice", "supplier", "grand_total"),
	"Delivery Note": ("delivery_note", "customer", "grand_total"),
	"Stock Entry": ("stock_entry", None, None),
}
SEVERITY = {"Hata": 3, "Uyarı": 2, "Bilgi": 1, "": 0}
DOCSTATUS = {0: _("Taslak"), 1: _("Onaylı"), 2: _("İptal")}
SENT = ("Gönderildi", "Tamamlandı", "Kabul Edildi", "Reddedildi")  # reached GİB / the receiver
INVOICE_DAYS = 7  # VUK 509: an e-Fatura / e-Arşiv is issued within 7 days of delivery
QUEUE_HOURS = 1  # a send normally leaves the queue within minutes
CHECK_DAYS = 2  # a sent document's status is normally final within a day or two


def execute(filters: dict | None = None):
	filters = frappe._dict(filters or {})
	documents = _documents(filters)
	records = _newest_records(documents, filters)
	data = []
	for (doctype, name), doc in documents.items():
		record = records.pop((doctype, name), None)
		if not record and doc.docstatus == 1:
			doc.sent_elsewhere = _sent_elsewhere(doctype, doc)
		data.append(_row(doctype, doc, record))
	for (doctype, name), record in records.items():  # their ERPNext document is gone
		data.append(_row(doctype, None, record, name))
	if filters.only_open:
		data = [row for row in data if row["findings"]]
	if filters.severity:
		data = [row for row in data if SEVERITY[row["severity"]] >= SEVERITY[filters.severity]]
	if filters.ebelge_status:
		data = [row for row in data if (row["ebelge_status"] or _("Gönderilmedi")) == filters.ebelge_status]
	data.sort(key=lambda r: (-SEVERITY[r["severity"]], str(r["posting_date"] or ""), r["erp_name"] or ""))
	return _columns(), data, None, None, _summary(data)


def _documents(filters) -> dict:
	"""The ERPNext documents that go out as e-Belge, by (doctype, name)."""
	found = {}
	for doctype, (_link, party, amount) in SOURCES.items():
		if filters.erp_doctype and filters.erp_doctype != doctype:
			continue
		meta = frappe.get_meta(doctype)
		conditions = {"docstatus": ["in", [1, 2]]}
		if filters.company:
			conditions["company"] = filters.company
		if filters.from_date and filters.to_date:
			conditions["posting_date"] = ["between", [filters.from_date, filters.to_date]]
		elif filters.from_date:
			conditions["posting_date"] = [">=", filters.from_date]
		elif filters.to_date:
			conditions["posting_date"] = ["<=", filters.to_date]
		if doctype == "Purchase Invoice":
			conditions["is_return"] = 1
		if doctype == "Stock Entry":
			conditions["purpose"] = "Material Transfer"
		if not filters.include_closed and meta.has_field(CLOSED):
			conditions[CLOSED] = 0
		if doctype in ("Sales Invoice", "Purchase Invoice") and not filters.include_closed:
			conditions["is_opening"] = ["!=", "Yes"]
		fields = ["name", "docstatus", "posting_date", "company"]
		fields += [f for f in (party, f"{party}_name" if party else None, amount, "currency", "is_return", CLOSED, "driver", "vehicle_no", "ebelge_ettn", NUMBER_FIELD)
			if f and meta.has_field(f)]
		for doc in frappe.get_all(doctype, filters=conditions, fields=fields, order_by="posting_date desc", limit_page_length=0):
			found[(doctype, doc.name)] = doc
	_drop_stock_entries_not_sent_as_despatch(found)
	return found


def _sent_elsewhere(doctype: str, doc) -> bool:
	"""Sent without a trebelge sending record: by another app (its copy is in the e-Belge archive),
	with an assigned e-Belge ETTN, or as a GİB Portal package (trebelge.sent.is_sent)."""
	from trebelge.sent import is_sent

	return is_sent(frappe._dict(doc, doctype=doctype))


def _drop_stock_entries_not_sent_as_despatch(found: dict) -> None:
	"""A Material Transfer is a hot-sale e-İrsaliye only with transport (driver or plate) or once sent."""
	entries = [name for (doctype, name) in found if doctype == "Stock Entry"]
	if not entries:
		return
	sent = set(frappe.get_all(RECORD, filters={"stock_entry": ["in", entries]}, pluck="stock_entry"))
	for name in entries:
		doc = found[("Stock Entry", name)]
		if name not in sent and not (doc.get("driver") or doc.get("vehicle_no")):
			del found[("Stock Entry", name)]


def _newest_records(documents: dict, filters) -> dict:
	"""The newest sending record per ERPNext document, with the number of attempts; also records in
	the date range whose document is gone."""
	fields = ["name", "status", "status_code", "status_description", "document_type", "profile_id", "invoice_number",
		"ettn", "integrator", "sent_at", "attempted_at", "checked_at", "creation", "error", "email_to", "email_sent_on",
		"email_error", "receipt_result", "company", *[s[0] for s in SOURCES.values()]]
	conditions = {}
	if filters.company:
		conditions["company"] = filters.company
	if filters.from_date:
		conditions["creation"] = [">=", filters.from_date]
	result, attempts = {}, defaultdict(int)
	for record in frappe.get_all(RECORD, filters=conditions, fields=fields, order_by="creation desc", limit_page_length=0):
		for doctype, (link, *_rest) in SOURCES.items():
			if filters.erp_doctype and filters.erp_doctype != doctype:
				continue
			source = record.get(link)
			if not source:
				continue
			key = (doctype, source)
			attempts[key] += 1
			if key not in result:
				result[key] = record
	# Records of documents outside the list: keep only those whose document no longer exists.
	for key in [k for k in result if k not in documents]:
		doctype, name = key
		if frappe.db.exists(doctype, name):
			del result[key]
	for key, record in result.items():
		record.attempts = attempts[key]
	return result


def _row(doctype: str, doc, record, missing_name: str | None = None) -> dict:
	findings: list[tuple[str, str]] = []
	add = lambda severity, text: findings.append((severity, text))  # noqa: E731
	kind = _("e-İrsaliye") if doctype in ("Delivery Note", "Stock Entry") else _("e-Fatura / e-Arşiv")
	status = record.status if record else None

	if doc is None:
		add("Hata", _("Gönderim kaydının bağlı olduğu {0} {1} artık yok (silinmiş): e-Belge gönderilmişse ERPNext'te karşılığı yok; doğru belgeyi oluşturup bağlayın.").format(_(doctype), missing_name))
	elif doc.docstatus == 2:
		if status in SENT and status != "Reddedildi":
			add("Hata", _("{0} ERPNext'te iptal edildi ama e-Belge gönderildi ({1}): e-Arşiv ise e-Belgeyi de iptal edin; e-Fatura / e-İrsaliye ise alıcıyla ret ya da iade belgesi yoluyla kapatın.").format(doc.name, status))
	elif not record and doc.get("sent_elsewhere"):
		pass  # sent by another app or the GİB Portal: nothing to do here
	elif not record:
		age = date_diff(today(), getdate(doc.posting_date)) if doc.posting_date else 0
		if doctype in ("Delivery Note", "Stock Entry"):
			add("Hata" if age > 0 else "Uyarı", _("e-İrsaliye gönderilmedi{0}: mal çıkmadan önce gönderilmeli. Belgeden gönderin ya da başka sistemden gönderildiyse e-Belge gönderimine kapatın.").format(
				_(" ({0} gündür)").format(age) if age else ""))
		else:
			add("Hata" if age >= INVOICE_DAYS else "Uyarı", _("{0} gönderilmedi ({1} gündür; yasal süre {2} gün): belgeden gönderin ya da başka sistemden gönderildiyse e-Belge gönderimine kapatın.").format(
				kind, age, INVOICE_DAYS))
	if record:
		detail = " ".join(filter(None, ((record.status_description or "").strip(), (record.error or "").strip())))[:300]
		if status == "Hata":
			add("Hata", _("Gönderim hata verdi: {0}. Sebebi giderip yeniden gönderin.").format(detail or _("sebep yok")))
		elif status == "Reddedildi":
			add("Hata", _("Alıcı reddetti{0}: belgeyi düzeltip yeni belge düzenleyin ya da iptal/iade sürecini başlatın.").format(f" ({detail})" if detail else ""))
		elif status == "Kuyrukta":
			queued = record.attempted_at or record.creation
			hours = time_diff_in_hours(now_datetime(), get_datetime(queued)) if queued else 0
			if hours >= QUEUE_HOURS:
				add("Uyarı", _("{0} saattir kuyrukta: arka plan işleri ve entegratör bağlantısı kontrol edilmeli.").format(cint(hours)))
		elif status == "Gönderildi":
			since = record.sent_at or record.creation
			days = date_diff(today(), getdate(since)) if since else 0
			if days >= CHECK_DAYS:
				add("Uyarı", _("{0} gündür sonuçlanmadı (GİB/alıcı yanıtı yok): kayıttan durumu sorgulayın.").format(days))
		elif status == "İptal Edildi" and doc and doc.docstatus == 1:
			add("Uyarı", _("e-Belge iptal edildi ama ERPNext belgesi geçerli: belgeyi iptal edin ya da yeniden gönderin."))
		if record.email_error:
			add("Uyarı", _("e-Arşiv e-postası gönderilemedi: {0}").format(record.email_error.strip()[:200]))
		elif record.email_to and not record.email_sent_on and status in ("Tamamlandı", "Gönderildi"):
			add("Bilgi", _("e-Arşiv e-postası henüz gönderilmedi ({0}).").format(record.email_to))
		if record.receipt_result and record.receipt_result not in ("Kabul", "Kabul Edildi"):
			add("Uyarı", _("İrsaliye yanıtı: {0}").format(record.receipt_result))
		if cint(record.attempts) > 1:
			add("Bilgi", _("{0} gönderim denemesi var; gösterilen en sonuncusu.").format(record.attempts))

	link, party_field, amount_field = SOURCES[doctype]
	severity = max((s for s, _t in findings), key=SEVERITY.get, default="")
	return {
		"severity": severity,
		"findings": "\n".join(f"{s}: {t}" for s, t in sorted(findings, key=lambda f: -SEVERITY[f[0]])),
		"erp_doctype": doctype,
		"erp_name": doc.name if doc else missing_name,
		"posting_date": doc.posting_date if doc else None,
		"doc_state": DOCSTATUS.get(doc.docstatus) if doc else _("Yok"),
		"party": doc.get(party_field) if doc and party_field else None,
		"party_name": doc.get(f"{party_field}_name") if doc and party_field else None,
		"amount": doc.get(amount_field) if doc and amount_field else None,
		"currency": doc.get("currency") if doc else None,
		"closed": cint(doc.get(CLOSED)) if doc else 0,
		"ebelge_status": status or (_("Başka Yoldan Gönderildi") if doc and doc.get("sent_elsewhere") else None),
		"document_type": record.document_type if record else None,
		"profile_id": record.profile_id if record else None,
		"invoice_number": record.invoice_number if record else None,
		"ettn": record.ettn if record else None,
		"record": record.name if record else None,
		"status_detail": " ".join(filter(None, (record.status_code, (record.status_description or "").strip()))) if record else None,
		"sent_at": record.sent_at if record else None,
		"checked_at": record.checked_at if record else None,
		"integrator": record.integrator if record else None,
		"company": doc.company if doc else (record.company if record else None),
	}


def _columns() -> list[dict]:
	return [
		{"fieldname": "severity", "label": _("Önem"), "fieldtype": "Data", "width": 80},
		{"fieldname": "findings", "label": _("Yapılacaklar"), "fieldtype": "Small Text", "width": 360},
		{"fieldname": "erp_doctype", "label": _("ERPNext Türü"), "fieldtype": "Link", "options": "DocType", "width": 120},
		{"fieldname": "erp_name", "label": _("ERPNext Belgesi"), "fieldtype": "Dynamic Link", "options": "erp_doctype", "width": 150},
		{"fieldname": "posting_date", "label": _("Tarih"), "fieldtype": "Date", "width": 95},
		{"fieldname": "doc_state", "label": _("Belge Durumu"), "fieldtype": "Data", "width": 90},
		{"fieldname": "party_name", "label": _("Taraf"), "fieldtype": "Data", "width": 180},
		{"fieldname": "amount", "label": _("Tutar"), "fieldtype": "Float", "precision": 2, "width": 110},
		{"fieldname": "currency", "label": _("Para Birimi"), "fieldtype": "Link", "options": "Currency", "width": 70},
		{"fieldname": "ebelge_status", "label": _("e-Belge Durumu"), "fieldtype": "Data", "width": 115},
		{"fieldname": "document_type", "label": _("e-Belge Türü"), "fieldtype": "Data", "width": 95},
		{"fieldname": "profile_id", "label": _("Senaryo"), "fieldtype": "Data", "width": 110},
		{"fieldname": "invoice_number", "label": _("e-Belge No"), "fieldtype": "Data", "width": 140},
		{"fieldname": "record", "label": _("Gönderim Kaydı"), "fieldtype": "Link", "options": RECORD, "width": 150},
		{"fieldname": "status_detail", "label": _("Durum Açıklaması"), "fieldtype": "Data", "width": 200},
		{"fieldname": "sent_at", "label": _("Gönderildi"), "fieldtype": "Datetime", "width": 140},
		{"fieldname": "checked_at", "label": _("Son Sorgu"), "fieldtype": "Datetime", "width": 140},
		{"fieldname": "integrator", "label": _("Entegratör"), "fieldtype": "Data", "width": 90},
		{"fieldname": "ettn", "label": _("ETTN"), "fieldtype": "Data", "width": 120},
		{"fieldname": "closed", "label": _("Kapalı"), "fieldtype": "Check", "width": 60},
		{"fieldname": "company", "label": _("Şirket"), "fieldtype": "Link", "options": "Company", "width": 120},
	]


def _summary(data: list[dict]) -> list[dict]:
	count = lambda test: sum(1 for row in data if test(row))  # noqa: E731
	return [
		{"value": len(data), "label": _("Belge"), "datatype": "Int", "indicator": "Blue"},
		{"value": count(lambda r: r["severity"] == "Hata"), "label": _("Hata"), "datatype": "Int", "indicator": "Red"},
		{"value": count(lambda r: r["severity"] == "Uyarı"), "label": _("Uyarı"), "datatype": "Int", "indicator": "Orange"},
		{"value": count(lambda r: not r["ebelge_status"] and r["doc_state"] == _("Onaylı")), "label": _("Gönderilmedi"), "datatype": "Int", "indicator": "Grey"},
		{"value": count(lambda r: r["ebelge_status"] in ("Tamamlandı", "Kabul Edildi")), "label": _("Tamamlandı"), "datatype": "Int", "indicator": "Green"},
	]
