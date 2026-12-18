# Copyright (c) 2026, Framras AS-Izmir and contributors
# For license information, please see license.txt

"""e-Belge Kurulum Kontrolü: everything the setup lacks for the exemption and withholding codes in
use, before a document fails. One row per finding: the record to open and what to do."""

from __future__ import annotations

import frappe
from frappe import _

from trebelge import setup_checks
from trebelge.bindings import codes_for, exemption_templates
from trebelge.tax_direction import FIELD as DIRECTION
from trebelge.tax_direction import SETTING, SETTINGS


def execute(filters: dict | None = None):
    filters = frappe._dict(filters or {})
    columns = [
        {"fieldname": "subject", "label": _("Konu"), "fieldtype": "Data", "width": 140},
        {"fieldname": "doctype", "label": _("Kayıt Türü"), "fieldtype": "Data", "hidden": 1},
        {"fieldname": "record", "label": _("Kayıt"), "fieldtype": "Dynamic Link", "options": "doctype", "width": 220},
        {"fieldname": "problem", "label": _("Eksik"), "fieldtype": "Small Text", "width": 700},
    ]
    return columns, findings(filters.company)


def findings(company: str | None = None) -> list[dict]:
    rows = []
    companies = [company] if company else frappe.get_all("Company", pluck="name")
    for name in companies:
        if not frappe.db.get_value(SETTINGS, name, SETTING):
            rows.append(_row(_("Şirket"), SETTINGS, name, _(
                "Alış Vergi Kategorisi girilmemiş: gelen faturaların taslağında şablonlar, tedarikçinin vergi "
                "kategorisi yoksa, ERPNext'in kategori seçimiyle önerilemez."
            )))
    used = frappe.get_all("Item Tax", filters={"parenttype": ["in", ["Item", "Item Group"]], "tax_category": ["is", "set"]}, pluck="tax_category")
    for category in sorted(set(used)):
        if not frappe.get_cached_value("Tax Category", category, DIRECTION):
            rows.append(_row(_("Vergi Kategorisi"), "Tax Category", category, _(
                "e-Belge Yönü (Satış / Alış) girilmemiş; kalemlerin Item Tax satırlarında kullanılıyor."
            )))
    templates = frappe.get_all("Item Tax Template", filters={"disabled": 0} | ({"company": company} if company else {}), pluck="name")
    for template, code in sorted(exemption_templates().items()):
        rows.append(_row(_("Muafiyet kodu"), setup_checks.EXEMPTION, code, _(
            "Kod hâlâ {0} kalem vergi şablonuna bağlı; artık okunmuyor. ERPNext Kayıtları'nda şablonun satırını silip "
            "kodun Vergi Kategorisi'ni ekleyin."
        ).format(template)))
    exemptions = codes_for(setup_checks.EXEMPTION, "Tax Category", frappe.get_all("Tax Category", pluck="name"))
    for category, code in sorted(exemptions.items()):
        under = set(frappe.get_all(
            "Item Tax", filters={"parenttype": ["in", ["Item", "Item Group"]], "tax_category": category}, pluck="item_tax_template"
        )) & set(templates)
        if not under:
            rows.append(_row(_("Vergi Kategorisi"), "Tax Category", category, _(
                "Kod {0} bu kategoriye bağlı ama kategori hiçbir kalemin ya da kalem grubunun Item Tax tablosunda yok: "
                "ERPNext kalem vergi şablonunu kendisi getirmez."
            ).format(code)))
        for template, problem in setup_checks.template_shapes(dict.fromkeys(under, code)):
            rows.append(_row(_("Şablon"), "Item Tax Template", template, problem))
    withholdings = codes_for(setup_checks.WITHHOLDING, "Item Tax Template", templates)
    details = setup_checks._template_rows(list(withholdings))
    for template, code in sorted(withholdings.items()):
        if not any(row.gib_tax_code for row in details.get(template, [])):
            rows.append(_row(_("Şablon"), "Item Tax Template", template, _(
                "Tevkifat kodu {0}: şablonun satırlarında GİB Vergi Kodu yok."
            ).format(code)))
    listed = set(frappe.get_all("Item Tax", filters={"parenttype": ["in", ["Item", "Item Group"]]}, pluck="item_tax_template"))
    for template, code in sorted(withholdings.items()):
        if template not in listed:
            rows.append(_row(_("Şablon"), "Item Tax Template", template, _(
                "Kod {0} bu şablona bağlı ama şablon hiçbir kalemin ya da kalem grubunun Item Tax tablosunda yok: "
                "ERPNext onu belgelere kendisi getirmez."
            ).format(code)))
    return rows


def _row(subject: str, doctype: str, record: str | None, problem: str) -> dict:
    return {"subject": subject, "doctype": doctype, "record": record, "problem": problem}
