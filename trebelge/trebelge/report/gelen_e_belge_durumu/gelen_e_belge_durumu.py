# Copyright (c) 2026, Framras AS-Izmir and contributors
# For license information, please see license.txt

"""Gelen e-Belge Durumu: each received e-Belge side by side with the ERPNext document it is linked to,
its state, and what is in the way, so the user knows what to do. Reads only; changes nothing.

One row per received record and linked ERPNext document (a record with no ERPNext document yet has
one row with the ERPNext side empty). Every finding has a severity (Hata, Uyarı, Bilgi) and says what
to do about it.
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, date_diff, flt, getdate, today

DOCTYPE = "TR GIB Gelen e-Belge"
# The ERPNext documents a received record links to: link field, party field, amount, number field.
ERP_LINKS = {
    "purchase_invoice": ("Purchase Invoice", "supplier", "grand_total", "bill_no"),
    "sales_invoice": ("Sales Invoice", "customer", "grand_total", None),
    "purchase_receipt": ("Purchase Receipt", "supplier", "total_qty", "supplier_delivery_note"),
    "delivery_note": ("Delivery Note", "customer", "total_qty", None),
    "stock_entry": ("Stock Entry", None, None, None),
}
QTY_FIELDS = {"total_qty"}
SEVERITY = {"Hata": 3, "Uyarı": 2, "Bilgi": 1, "": 0}
DOCSTATUS = {0: _("Taslak"), 1: _("Gönderildi"), 2: _("İptal")}


def execute(filters: dict | None = None):
    filters = frappe._dict(filters or {})
    records = _records(filters)
    names = [r.name for r in records]
    lines = _line_stats(names)
    erp = _erp_documents(records)
    parties = _party_tax_ids(records, erp)

    data = []
    for record in records:
        pairs = [(field, record[field]) for field in ERP_LINKS if record.get(field)] or [(None, None)]
        for field, erp_name in pairs:
            row = _row(record, field, erp_name, lines.get(record.name, {}), erp, parties)
            if filters.only_open and not row["findings"]:
                continue
            if filters.severity and SEVERITY[row["severity"]] < SEVERITY[filters.severity]:
                continue
            data.append(row)
    data.sort(key=lambda r: (-SEVERITY[r["severity"]], str(r["issue_date"] or ""), r["record"]))
    return _columns(), data, None, None, _summary(data)


def _records(filters) -> list:
    conditions = {}
    for key in ("company", "document_type", "status", "erp_status", "supplier", "integrator"):
        if filters.get(key):
            conditions[key] = filters[key]
    if filters.from_date and filters.to_date:
        conditions["issue_date"] = ["between", [filters.from_date, filters.to_date]]
    elif filters.from_date:
        conditions["issue_date"] = [">=", filters.from_date]
    elif filters.to_date:
        conditions["issue_date"] = ["<=", filters.to_date]
    fields = [
        "name", "company", "document_type", "invoice_type_code", "profile_id", "invoice_number", "issue_date",
        "despatch_date", "received_on", "sender_vkn", "supplier_name", "supplier", "customer", "payable_amount",
        "currency", "status", "erp_status", "result", "answer", "answer_state", "answer_deadline", "answer_error", "error", "ubl_invoice",
        "ubl_despatch", "ubl_receipt", "integrator", *ERP_LINKS,
    ]
    return frappe.get_all(DOCTYPE, filters=conditions, fields=fields, order_by="issue_date desc", limit_page_length=0)


def _line_stats(names: list[str]) -> dict:
    """Per record: line count, lines without an item, lines without a tax template, quantities."""
    stats: dict = defaultdict(lambda: defaultdict(float))
    if not names:
        return stats
    for child, qty in (("TR GIB Gelen e-Belge Satiri", "qty"), ("TR GIB Gelen e-Belge Irsaliye Satiri", "delivered_qty")):
        fields = ["parent", "item_code", qty + " as qty"]
        if child == "TR GIB Gelen e-Belge Satiri":
            fields.append("item_tax_template")
        for line in frappe.get_all(child, filters={"parent": ["in", names], "parenttype": DOCTYPE}, fields=fields, limit_page_length=0):
            s = stats[line.parent]
            s["lines"] += 1
            s["qty"] += flt(line.qty)
            s["no_item"] += not line.item_code
            s["no_template"] += child == "TR GIB Gelen e-Belge Satiri" and not line.get("item_tax_template")
    return stats


def _erp_documents(records: list) -> dict:
    """The linked ERPNext documents, by (doctype, name); a missing one is not in the result."""
    wanted = defaultdict(set)
    for record in records:
        for field, (doctype, *_rest) in ERP_LINKS.items():
            if record.get(field):
                wanted[doctype].add(record[field])
    found = {}
    for field, (doctype, party, amount, number) in ERP_LINKS.items():
        names = list(wanted.get(doctype, ()))
        if not names:
            continue
        meta = frappe.get_meta(doctype)
        fields = ["name", "docstatus", "posting_date", "company"]
        fields += [f for f in (party, amount, number, "currency", "is_return", "amended_from") if f and meta.has_field(f)]
        for doc in frappe.get_all(doctype, filters={"name": ["in", names]}, fields=fields, limit_page_length=0):
            found[(doctype, doc.name)] = doc
        # The amendment of a cancelled document: the user is told which one to link.
        if meta.has_field("amended_from"):
            for doc in frappe.get_all(doctype, filters={"amended_from": ["in", names], "docstatus": ["<", 2]}, fields=["name", "amended_from"], limit_page_length=0):
                found[(doctype, "amended:" + doc.amended_from)] = doc.name
    return found


def _party_tax_ids(records: list, erp: dict) -> dict:
    wanted = defaultdict(set)
    for record in records:
        if record.supplier:
            wanted["Supplier"].add(record.supplier)
        if record.customer:
            wanted["Customer"].add(record.customer)
    for (doctype, _name), doc in erp.items():
        if isinstance(doc, dict):
            for party_type in ("supplier", "customer"):
                if doc.get(party_type):
                    wanted[party_type.title()].add(doc[party_type])
    result = {}
    for party_type, names in wanted.items():
        for party in frappe.get_all(party_type, filters={"name": ["in", list(names)]}, fields=["name", "tax_id"], limit_page_length=0):
            result[(party_type, party.name)] = _vkn(party.tax_id)
    return result


def _vkn(value) -> str:
    return "".join((value or "").split())


def _row(record, field, erp_name, lines, erp, parties) -> dict:
    findings: list[tuple[str, str]] = []
    add = lambda severity, text: findings.append((severity, text))  # noqa: E731
    is_return = (record.invoice_type_code or "") in ("IADE", "TEVKIFATIADE")

    # The UBL side: was it read, answered, and whose is it.
    if record.status == "Okunamadı":
        add("Hata", _("Belge okunamadı: {0}. Sebebi giderilince kayıttaki “Yeniden Oku” ile okutun.").format((record.error or "").strip()[:300] or _("sebep yok")))
    elif record.error:
        add("Uyarı", _("Okurken not düşüldü: {0}").format(record.error.strip()[:300]))
    if record.answer_error:
        add("Hata", _("Yanıt gönderilemedi: {0}. Yanıtı yeniden gönderin.").format(record.answer_error.strip()[:300]))
    party_type, party = ("Customer", record.customer) if is_return and record.customer else ("Supplier", record.supplier)
    if record.document_type != "İrsaliye Yanıtı":
        if not party:
            add("Hata", _("Gönderen VKN/TCKN {0} ({1}) hiçbir tedarikçide yok: tedarikçiyi bu vergi numarasıyla tanımlayın.").format(record.sender_vkn or "-", (record.supplier_name or "").strip()))
        elif record.sender_vkn and parties.get((party_type, party)) != _vkn(record.sender_vkn):
            add("Uyarı", _("{0} {1} vergi numarası ({2}) gönderen VKN/TCKN {3} ile aynı değil: {0} kaydını düzeltin.").format(
                _(party_type), party, parties.get((party_type, party)) or _("boş"), record.sender_vkn))
    if lines.get("no_item"):
        add("Uyarı", _("{0} satırda ERPNext ürünü eşleşmedi: kayıtta ürünleri seçin.").format(cint(lines["no_item"])))
    if lines.get("no_template") and not is_return:
        add("Bilgi", _("{0} satırda vergi şablonu yok.").format(cint(lines["no_template"])))

    # The ERPNext side.
    erp_doctype = ERP_LINKS[field][0] if field else None
    doc = erp.get((erp_doctype, erp_name)) if field else None
    amount_field = ERP_LINKS[field][2] if field else None
    ubl_value = lines.get("qty") if amount_field in QTY_FIELDS else record.payable_amount
    erp_value = doc.get(amount_field) if doc and amount_field else None
    if field and not doc:
        add("Hata", _("Bağlı {0} {1} artık yok (silinmiş): doğru belgeyi bağlayın ya da yeniden oluşturun.").format(_(erp_doctype), erp_name))
    elif doc:
        if doc.docstatus == 2:
            amended = erp.get((erp_doctype, "amended:" + erp_name))
            add("Uyarı", _("Bağlı {0} {1} iptal edildi{2}.").format(
                _(erp_doctype), erp_name, _(": düzeltilmiş belge {0} bağlanmalı").format(amended) if amended else _("; yeni belgeyi bağlayın")))
        elif doc.docstatus == 0:
            add("Bilgi", _("{0} {1} taslak: kontrol edip gönderin.").format(_(erp_doctype), erp_name))
        if erp_value is not None and ubl_value is not None and doc.docstatus < 2:
            same_currency = amount_field in QTY_FIELDS or not doc.get("currency") or doc.currency == record.currency
            if same_currency and abs(abs(flt(erp_value)) - abs(flt(ubl_value))) > 0.01:
                what = _("miktar") if amount_field in QTY_FIELDS else _("tutar")
                add("Uyarı", _("ERPNext {0} {1}, e-Belgede {2}: farkı kontrol edin.").format(what, flt(erp_value, 2), flt(ubl_value, 2)))
        number_field = ERP_LINKS[field][3]
        if number_field and doc.get(number_field) and record.invoice_number and doc.get(number_field).strip() != record.invoice_number.strip():
            add("Uyarı", _("ERPNext belge numarası {0}, e-Belge numarası {1}.").format(doc.get(number_field), record.invoice_number))
        erp_party_field = ERP_LINKS[field][1]
        if erp_party_field and doc.get(erp_party_field) and record.sender_vkn:
            erp_vkn = parties.get((erp_party_field.title(), doc.get(erp_party_field)))
            if erp_vkn and erp_vkn != _vkn(record.sender_vkn):
                add("Uyarı", _("ERPNext belgesinin tarafı {0} (VKN {1}) gönderen değil ({2}).").format(doc.get(erp_party_field), erp_vkn, record.sender_vkn))
        if is_return and erp_doctype == "Sales Invoice" and not doc.get("is_return"):
            add("Uyarı", _("İade faturası iade olmayan bir satış faturasına bağlı."))
    elif record.status != "Okunamadı" and record.document_type != "İrsaliye Yanıtı":
        age = date_diff(today(), getdate(record.received_on)) if record.received_on else None
        add("Bilgi" if (age or 0) < 7 else "Uyarı", _("ERPNext belgesi yok{0}: kayıttan oluşturun ya da var olanı bağlayın.").format(
            _(" ({0} gündür)").format(age) if age is not None else ""))

    severity = max((s for s, _t in findings), key=SEVERITY.get, default="")
    return {
        "severity": severity,
        "findings": "\n".join(f"{s}: {t}" for s, t in sorted(findings, key=lambda f: -SEVERITY[f[0]])),
        "record": record.name,
        "document_type": record.document_type,
        "invoice_type_code": record.invoice_type_code,
        "invoice_number": record.invoice_number,
        "issue_date": record.issue_date or record.despatch_date,
        "sender_vkn": record.sender_vkn,
        "sender_name": (record.supplier_name or "").strip(),
        "party": party,
        "status": record.status,
        "erp_status": record.erp_status,
        "answer": record.answer or record.answer_state,
        "answer_deadline": record.answer_deadline,
        "ubl_value": ubl_value,
        "currency": record.currency,
        "line_count": cint(lines.get("lines")),
        "erp_doctype": erp_doctype,
        "erp_name": erp_name,
        "erp_state": DOCSTATUS.get(doc.docstatus) if doc else (_("Yok") if field else ""),
        "erp_date": doc.get("posting_date") if doc else None,
        "erp_value": erp_value,
        "difference": flt(abs(flt(erp_value)) - abs(flt(ubl_value)), 2) if erp_value is not None and ubl_value is not None else None,
        "company": record.company,
    }


def _columns() -> list[dict]:
    return [
        {"fieldname": "severity", "label": _("Önem"), "fieldtype": "Data", "width": 80},
        {"fieldname": "findings", "label": _("Yapılacaklar"), "fieldtype": "Small Text", "width": 360},
        {"fieldname": "record", "label": _("Gelen e-Belge"), "fieldtype": "Link", "options": DOCTYPE, "width": 150},
        {"fieldname": "document_type", "label": _("Tür"), "fieldtype": "Data", "width": 90},
        {"fieldname": "invoice_type_code", "label": _("Tip"), "fieldtype": "Data", "width": 80},
        {"fieldname": "invoice_number", "label": _("Belge No"), "fieldtype": "Data", "width": 140},
        {"fieldname": "issue_date", "label": _("Belge Tarihi"), "fieldtype": "Date", "width": 95},
        {"fieldname": "sender_vkn", "label": _("Gönderen VKN"), "fieldtype": "Data", "width": 105},
        {"fieldname": "sender_name", "label": _("Gönderen"), "fieldtype": "Data", "width": 180},
        {"fieldname": "party", "label": _("Taraf"), "fieldtype": "Data", "width": 110},
        {"fieldname": "status", "label": _("e-Belge Durumu"), "fieldtype": "Data", "width": 110},
        {"fieldname": "answer", "label": _("Yanıt"), "fieldtype": "Data", "width": 100},
        {"fieldname": "answer_deadline", "label": _("Yanıt Son Tarihi"), "fieldtype": "Datetime", "width": 140},
        {"fieldname": "line_count", "label": _("Satır"), "fieldtype": "Int", "width": 55},
        {"fieldname": "ubl_value", "label": _("e-Belge Tutar/Miktar"), "fieldtype": "Float", "precision": 2, "width": 125},
        {"fieldname": "currency", "label": _("Para Birimi"), "fieldtype": "Link", "options": "Currency", "width": 70},
        {"fieldname": "erp_status", "label": _("ERPNext Durumu"), "fieldtype": "Data", "width": 105},
        {"fieldname": "erp_doctype", "label": _("ERPNext Türü"), "fieldtype": "Link", "options": "DocType", "width": 125},
        {"fieldname": "erp_name", "label": _("ERPNext Belgesi"), "fieldtype": "Dynamic Link", "options": "erp_doctype", "width": 150},
        {"fieldname": "erp_state", "label": _("Belge Durumu"), "fieldtype": "Data", "width": 90},
        {"fieldname": "erp_date", "label": _("ERPNext Tarihi"), "fieldtype": "Date", "width": 95},
        {"fieldname": "erp_value", "label": _("ERPNext Tutar/Miktar"), "fieldtype": "Float", "precision": 2, "width": 125},
        {"fieldname": "difference", "label": _("Fark"), "fieldtype": "Float", "precision": 2, "width": 90},
        {"fieldname": "company", "label": _("Şirket"), "fieldtype": "Link", "options": "Company", "width": 120},
    ]


def _summary(data: list[dict]) -> list[dict]:
    count = lambda test: sum(1 for row in data if test(row))  # noqa: E731
    return [
        {"value": len({row["record"] for row in data}), "label": _("Gelen e-Belge"), "datatype": "Int", "indicator": "Blue"},
        {"value": count(lambda r: r["severity"] == "Hata"), "label": _("Hata"), "datatype": "Int", "indicator": "Red"},
        {"value": count(lambda r: r["severity"] == "Uyarı"), "label": _("Uyarı"), "datatype": "Int", "indicator": "Orange"},
        {"value": count(lambda r: r["erp_status"] == "İşlenmedi"), "label": _("ERPNext'e işlenmedi"), "datatype": "Int", "indicator": "Grey"},
        {"value": count(lambda r: r["erp_status"] == "İşlendi"), "label": _("İşlendi"), "datatype": "Int", "indicator": "Green"},
    ]
