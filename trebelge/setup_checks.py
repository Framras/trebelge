# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Is the setup behind each exemption code in place? Warnings only: the user decides.

Sales documents (on save, and listed in the send confirmation), for every row whose Item Tax
Template is bound to an exemption code (GİB Kod Listeleri → İstisna → ERPNext Kayıtları):

1. the document has a Tax Category, and that category states its side (e-Belge Yönü);
2. ERPNext gives the row's item that template for the category (Item / Item Group → Item Tax),
   so the template is not one typed by hand on the row only;
3. the template has the shape its code asks for (the code list's own rules): an
   export-registered code (IHRACKAYITLI) adds the KDV and takes it back (+rate and -rate);
   a code with no tax charged has KDV 0 %; a forgone-tax code (308, 339) has a Vazgeçilen KDV
   Oranı; the KDV row carries its GİB Vergi Kodu.

Received documents (``received_problems``), for every exemption and withholding code of a received
e-Fatura:

1. the code is bound to an Item Tax Template (else the draft gets no template suggestion);
2. a bound template is listed under a purchase category (e-Belge Yönü Alış) on Items or Item Groups;
3. the template's rows carry a GİB Vergi Kodu (the suggestion compares by it);
4. the company has an Alış Vergi Kategorisi or the supplier a tax category (the draft's category).
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt

from trebelge.tax_direction import FIELD as DIRECTION
from trebelge.tax_direction import PURCHASE, SETTING, SETTINGS, template_directions

KDV = "0015"
EXEMPTION = "UBL TR TaxExemptionReasonCode"
WITHHOLDING = "UBL TR Withholdingtaxcode"
EXPORT_REGISTERED = "IHRACKAYITLI"


# Sales ----------------------------------------------------------------------------------------


def sales_problems(doc, exemptions: dict[str, dict]) -> list[str]:
    """The setup warnings of a sales document's exemption rows (row name -> {"code", ...})."""
    rows = [row for row in doc.get("items") or [] if row.name in exemptions and row.get("item_tax_template")]
    if not rows:
        return []
    problems = []
    category = doc.get("tax_category")
    if not category:
        problems.append(
            _("Belgede Vergi Kategorisi yok: istisna kodlu kalemlerin şablonunu ERPNext kategoriye göre seçemez.")
        )
    elif not frappe.get_cached_value("Tax Category", category, DIRECTION):
        problems.append(_("Vergi Kategorisi {0} için e-Belge Yönü girilmemiş (Satış / Alış).").format(category))
    if category:
        problems += _not_erpnext_choice(doc, rows, category)
    problems += [problem for _template, problem in template_shapes({row.item_tax_template: exemptions[row.name]["code"] for row in rows})]
    return problems


def _not_erpnext_choice(doc, rows: list, category: str) -> list[str]:
    from erpnext.stock.get_item_details import get_item_tax_template

    problems = []
    for row in rows:
        found = get_item_tax_template(
            frappe._dict(
                item_code=row.item_code,
                company=doc.company,
                tax_category=category,
                child_doctype=f"{doc.doctype} Item",
                transaction_date=doc.get("posting_date") or doc.get("transaction_date"),
                base_net_rate=row.get("base_net_rate"),
            )
        )
        expected = found if isinstance(found, str) else None
        if expected != row.item_tax_template:
            problems.append(
                _(
                    "Kalem {0} ({1}): {2} kategorisinde ERPNext bu kaleme {3} veriyor, satırda {4} var. "
                    "Şablon elle seçildiyse doğruluğunu kontrol edin; değilse kalemin Item Tax tablosuna "
                    "bu kategoriyle şablonu ekleyin."
                ).format(row.idx, row.item_code, category, expected or _("şablon vermiyor"), row.item_tax_template)
            )
    return problems


def template_shapes(codes: dict[str, str]) -> list[tuple[str, str]]:
    """Template -> its exemption code: does the template fit the code's rules? (template, problem)"""
    if not codes:
        return []
    rules = {
        row.name: row
        for row in frappe.get_all(
            EXEMPTION,
            filters={"name": ["in", sorted(set(codes.values()))]},
            fields=["name", "invoicetypecode", "tax_type", "tax_charged", "tax_forgone"],
        )
    }
    details = _template_rows(list(codes))
    forgone = {}
    if frappe.get_meta("Item Tax Template").has_field("ytb_forgone_rate"):
        forgone = dict(
            frappe.get_all(
                "Item Tax Template", filters={"name": ["in", list(codes)]}, fields=["name", "ytb_forgone_rate"], as_list=True
            )
        )
    problems: list[tuple[str, str]] = []
    for template, code in sorted(codes.items()):
        rule = rules.get(code)
        if not rule:
            continue
        rows = details.get(template, [])
        if not any(row.gib_tax_code for row in rows):
            message = _("Şablon {0} ({1} kodlu): satırlarında GİB Vergi Kodu yok (Item Tax Template → Vergi Oranları).")
            problems.append((template, message.format(template, code)))
            continue
        if KDV in _tax_codes(rule.tax_type):
            kdv = [flt(row.tax_rate) for row in rows if row.gib_tax_code == KDV]
            if rule.invoicetypecode == EXPORT_REGISTERED:
                if not any(rate > 0 and -rate in kdv for rate in kdv):
                    message = _(
                        "Şablon {0} ({1}, ihraç kayıtlı): KDV hesaplanır ama tahsil edilmez; şablonda KDV oranı ve "
                        "aynı oranın eksisi (tecil hesabına) iki satır olmalı."
                    )
                    problems.append((template, message.format(template, code)))
            elif not rule.tax_charged and any(kdv):
                message = _("Şablon {0} ({1}): bu kodda KDV hesaplanmaz; şablonun KDV oranı 0 olmalı.")
                problems.append((template, message.format(template, code)))
        if rule.tax_forgone and flt(forgone.get(template)) <= 0:
            message = _("Şablon {0} ({1}): vazgeçilen KDV yazılır; şablonda Vazgeçilen KDV Oranı girilmeli.")
            problems.append((template, message.format(template, code)))
    return problems


def _template_rows(templates: list[str]) -> dict[str, list]:
    found = defaultdict(list)
    if templates:
        for row in frappe.get_all(
            "Item Tax Template Detail",
            filters={"parenttype": "Item Tax Template", "parent": ["in", templates]},
            fields=["parent", "tax_rate", "gib_tax_code"],
        ):
            found[row.parent].append(row)
    return found


def _tax_codes(tax_type: str | None) -> set[str]:
    from trebelge.outgoing import tax_types

    return set(tax_types.codes_of(tax_type))


# Received -------------------------------------------------------------------------------------


def received_codes(ubl_invoice: str) -> dict[str, set[str]]:
    """The exemption codes (TaxSubtotal → TaxExemptionReasonCode) and withholding codes
    (WithholdingTaxTotal → TaxTypeCode) of a received UBL TR Invoice, header and lines."""
    lines = frappe.get_all(
        "UBL TR InvoiceLine Summary", filters={"parent": ubl_invoice, "parenttype": "UBL TR Invoice"}, pluck="invoiceline"
    )
    parents = [ubl_invoice, *lines]
    totals = frappe.get_all(
        "UBL TR TaxTotals",
        filters={"parent": ["in", parents], "parentfield": ["in", ["taxtotal", "withholdingtaxtotal"]]},
        fields=["taxtotal", "parentfield"],
    )
    withheld = {row.taxtotal for row in totals if row.parentfield == "withholdingtaxtotal"}
    links = frappe.get_all(
        "UBL TR TaxSubtotals",
        filters={"parent": ["in", [row.taxtotal for row in totals] or [""]], "parenttype": "UBL TR TaxTotal"},
        fields=["parent", "taxsubtotal"],
    )
    links += frappe.get_all(
        "UBL TR TaxSubtotals",
        filters={"parent": ["in", lines or [""]], "parenttype": "UBL TR InvoiceLine"},
        fields=["parent", "taxsubtotal"],
    )
    subtotals = {
        row.name: row
        for row in frappe.get_all(
            "UBL TR TaxSubtotal",
            filters={"name": ["in", [link.taxsubtotal for link in links] or [""]]},
            fields=["name", "taxtypecode", "taxexemptionreasoncode"],
        )
    }
    codes = {"exemption": set(), "withholding": set()}
    for link in links:
        subtotal = subtotals.get(link.taxsubtotal)
        if not subtotal:
            continue
        if link.parent in withheld:
            if subtotal.taxtypecode:
                codes["withholding"].add(subtotal.taxtypecode)
        elif subtotal.taxexemptionreasoncode:
            codes["exemption"].add(subtotal.taxexemptionreasoncode)
    return codes


def received_problems(codes: dict[str, set[str]], company: str, supplier: str | None) -> list[str]:
    """The setup warnings for the codes of a received e-Fatura: {"exemption": {...}, "withholding": {...}}."""
    from trebelge.bindings import codes_for

    problems = []
    if not (supplier and frappe.get_cached_value("Supplier", supplier, "tax_category")) and not frappe.db.get_value(
        SETTINGS, company, SETTING
    ):
        problems.append(
            _(
                "{0} şirketinde Alış Vergi Kategorisi yok ve tedarikçinin vergi kategorisi boş: taslak faturanın "
                "şablonları ERPNext'in kategori seçimiyle önerilemez (TR GIB eBelge Company Settings)."
            ).format(company)
        )
    for doctype, kind in ((EXEMPTION, "exemption"), (WITHHOLDING, "withholding")):
        wanted = sorted(code for code in codes.get(kind) or () if code)
        if not wanted:
            continue
        bound = _bound_templates(doctype, wanted, codes_for)
        for code in wanted:
            templates = bound.get(code, [])
            if not templates:
                problems.append(
                    _(
                        "Kod {0} hiçbir Item Tax Template'e bağlı değil: satırların şablonu önerilemez "
                        "(GİB Kod Listeleri → kodun kaydı → ERPNext Kayıtları)."
                    ).format(code)
                )
                continue
            directions = template_directions(templates)
            if not any(PURCHASE in directions.get(template, set()) for template in templates):
                problems.append(
                    _(
                        "Kod {0}: bağlı şablonlar ({1}) hiçbir kalemde e-Belge Yönü Alış olan bir vergi kategorisiyle "
                        "listelenmemiş (Item → Item Tax)."
                    ).format(code, ", ".join(templates))
                )
            rows = _template_rows(templates)
            missing = [template for template in templates if not any(row.gib_tax_code for row in rows.get(template, []))]
            if missing:
                problems.append(
                    _("Kod {0}: şablonların satırlarında GİB Vergi Kodu yok: {1}.").format(code, ", ".join(missing))
                )
    return problems


def _bound_templates(doctype: str, codes: list[str], codes_for) -> dict[str, list[str]]:
    """Code -> the Item Tax Templates bound to it."""
    templates = frappe.get_all("Item Tax Template", filters={"disabled": 0}, pluck="name")
    bound = defaultdict(list)
    for template, code in (codes_for(doctype, "Item Tax Template", templates) or {}).items():
        key = _code_key(doctype, code)
        if key in codes:
            bound[key].append(template)
    return bound


def _code_key(doctype: str, name: str) -> str:
    """Withholding entries are named "603-70": a received invoice gives the code "603"."""
    if doctype == WITHHOLDING:
        return frappe.get_cached_value(WITHHOLDING, name, "code") or name
    return name
