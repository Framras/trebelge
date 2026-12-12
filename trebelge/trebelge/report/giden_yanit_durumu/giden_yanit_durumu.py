# Copyright (c) 2026, Framras AS-Izmir and contributors
# For license information, please see license.txt

"""Giden Yanıt Durumu: the answers we owe or gave to received e-Belge, by period of arrival.

One row per received record that takes an answer (TICARIFATURA e-Fatura: KABUL / RED in 8 days;
e-İrsaliye: İrsaliye Yanıtı in 7 days), with its answer and the state of the answer's sending:
Gönderildi, Kuyrukta, Hata (to send again), Bekliyor (still in time), Süre Doldu (no answer given in
time: TTK 21/2 counts the invoice accepted). Reads only.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import get_datetime, now_datetime

from trebelge.answers import EXPIRED, WAITING

DOCTYPE = "TR GIB Gelen e-Belge"
OUTGOING = "TR GIB Giden e-Belge"
SENT = ("Gönderildi", "Tamamlandı", "Kabul Edildi", "Reddedildi")
RESULTS = ("Gönderildi", "Kuyrukta", "Hata", "Bekliyor", "Süre Doldu")


def execute(filters: dict | None = None):
    filters = frappe._dict(filters or {})
    records = _records(filters)
    answers = _answers(records)
    data = []
    for record in records:
        row = _row(record, answers.get(record.answer_record))
        if filters.result and row["result"] != filters.result:
            continue
        data.append(row)
    return _columns(), data, None, None, _summary(data)


def _records(filters) -> list:
    conditions = {"answer_state": ["is", "set"]}
    for key in ("company", "document_type"):
        if filters.get(key):
            conditions[key] = filters[key]
    if filters.from_date and filters.to_date:
        conditions["received_on"] = ["between", [filters.from_date, f"{filters.to_date} 23:59:59"]]
    elif filters.from_date:
        conditions["received_on"] = [">=", filters.from_date]
    elif filters.to_date:
        conditions["received_on"] = ["<=", f"{filters.to_date} 23:59:59"]
    return frappe.get_all(
        DOCTYPE,
        filters=conditions,
        fields=[
            "name", "company", "document_type", "invoice_number", "supplier_name", "received_on", "answer_state",
            "answer_deadline", "answer", "answer_record", "answered_on", "answer_error", "receipt_number",
        ],
        order_by="received_on desc",
        limit_page_length=0,
    )


def _answers(records: list) -> dict:
    names = [r.answer_record for r in records if r.answer_record]
    if not names:
        return {}
    return {
        row.name: row
        for row in frappe.get_all(
            OUTGOING, filters={"name": ["in", names]}, fields=["name", "status", "document_type", "error"], limit_page_length=0
        )
    }


def result(record, answer) -> str:
    """Gönderildi, Kuyrukta, Hata, Bekliyor or Süre Doldu."""
    if answer:
        if answer.status in SENT:
            return "Gönderildi"
        if answer.status == "Hata":
            return "Hata"
        return "Kuyrukta"
    if record.answer_error:
        return "Hata"
    if record.answer_state == WAITING and (
        not record.answer_deadline or get_datetime(record.answer_deadline) >= now_datetime()
    ):
        return "Bekliyor"
    if record.answer_state in (WAITING, EXPIRED):
        return "Süre Doldu"
    return "Gönderildi"  # answered through the integrator (no outgoing record of ours)


def _row(record, answer) -> dict:
    return {
        "result": result(record, answer),
        "record": record.name,
        "document_type": record.document_type,
        "invoice_number": record.invoice_number,
        "sender_name": (record.supplier_name or "").strip(),
        "received_on": record.received_on,
        "answer_deadline": record.answer_deadline,
        "answer_state": record.answer_state,
        "answer": record.answer or (_("İrsaliye Yanıtı") if record.receipt_number else None),
        "answer_record": record.answer_record,
        "answer_status": answer.status if answer else None,
        "answered_on": record.answered_on,
        "error": ((answer.error if answer else None) or record.answer_error or "").strip()[:300],
        "company": record.company,
    }


def _columns() -> list[dict]:
    return [
        {"fieldname": "result", "label": _("Sonuç"), "fieldtype": "Data", "width": 100},
        {"fieldname": "record", "label": _("Gelen e-Belge"), "fieldtype": "Link", "options": DOCTYPE, "width": 150},
        {"fieldname": "document_type", "label": _("Tür"), "fieldtype": "Data", "width": 90},
        {"fieldname": "invoice_number", "label": _("Belge No"), "fieldtype": "Data", "width": 140},
        {"fieldname": "sender_name", "label": _("Gönderen"), "fieldtype": "Data", "width": 180},
        {"fieldname": "received_on", "label": _("Geliş"), "fieldtype": "Datetime", "width": 140},
        {"fieldname": "answer_deadline", "label": _("Yanıt Son Tarihi"), "fieldtype": "Datetime", "width": 140},
        {"fieldname": "answer_state", "label": _("Yanıt Durumu"), "fieldtype": "Data", "width": 110},
        {"fieldname": "answer", "label": _("Yanıt"), "fieldtype": "Data", "width": 100},
        {"fieldname": "answer_record", "label": _("Yanıt Kaydı"), "fieldtype": "Link", "options": OUTGOING, "width": 150},
        {"fieldname": "answer_status", "label": _("Gönderim Durumu"), "fieldtype": "Data", "width": 110},
        {"fieldname": "answered_on", "label": _("Yanıtlandı"), "fieldtype": "Datetime", "width": 140},
        {"fieldname": "error", "label": _("Hata"), "fieldtype": "Small Text", "width": 250},
        {"fieldname": "company", "label": _("Şirket"), "fieldtype": "Link", "options": "Company", "width": 120},
    ]


def _summary(data: list[dict]) -> list[dict]:
    count = lambda test: sum(1 for row in data if test(row))  # noqa: E731
    colours = {"Gönderildi": "Green", "Kuyrukta": "Orange", "Hata": "Red", "Bekliyor": "Orange", "Süre Doldu": "Grey"}
    summary = [
        {"value": count(lambda r, a=a: r["answer"] == a and r["result"] == "Gönderildi"), "label": _("{0} gönderildi").format(a), "datatype": "Int", "indicator": "Green"}
        for a in ("KABUL", "RED")
    ]
    summary += [
        {"value": count(lambda r, s=s: r["result"] == s), "label": _(s), "datatype": "Int", "indicator": colours[s]}
        for s in RESULTS[1:]
    ]
    return summary
