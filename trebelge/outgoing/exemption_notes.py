# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Legal notes per exemption code: a Jinja template on the code's GİB code list record
(UBL TR TaxExemptionReasonCode → e-Belge Notu Şablonu), empty by default.

Every invoice row carrying a code with a template gives one note; identical wordings are written
once. The template sees:

- ``doc``: the invoice; ``row``: the item row; ``code``: the exemption code;
- ``diib``: the row's DİİB (TR DIIB: ``belge_no``, ``belge_tarihi`` as the company's country writes
  dates, ``party_type``, ``party``, ``party_name``, ``tax_id``) or None; ``line_code``: the row's DİİB
  line code (11 digits, as GİB gets it); ``line_code_dotted``: the same as the DİİB prints it
  (26.2.06176.013);
- ``diib_tanim``: the item's DİİB Tanım for the customer (Item → Customer Items);
- ``gtip``: the item's GTİP (customs tariff number);
- ``format_date(value)``, ``format_number(value, precision=2)``: any other date or number as the
  company's country writes it (trebelge.company_format).
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document

from trebelge import company_format
from trtaxoffices.dahilde_isleme.lines import dotted_line_code

TEMPLATE = "ebelge_note_template"
CODE_DOCTYPE = "UBL TR TaxExemptionReasonCode"


def templates(codes: list[str]) -> dict[str, str]:
    """Code -> its note template, for the codes having one."""
    codes = sorted({code for code in codes if code})
    if not codes:
        return {}
    return {
        row.name: row.get(TEMPLATE)
        for row in frappe.get_all(CODE_DOCTYPE, filters={"name": ["in", codes]}, fields=["name", TEMPLATE])
        if (row.get(TEMPLATE) or "").strip()
    }


def template_notes(doc: Document, codes: dict[str, str]) -> list[str]:
    """The notes of the rows' codes (item row name -> exemption code), in row order, once each.

    A template that cannot be rendered is refused with its code: the user corrects the template."""
    found = templates(list(codes.values()))
    if not found:
        return []
    rows = [row for row in doc.get("items") or [] if codes.get(row.name) in found]
    company = doc.get("company")
    diibs = _diibs(rows, company)
    tanim = _diib_tanim(doc, rows)
    gtip = _gtip(doc, rows)
    notes: list[str] = []
    for row in rows:
        code = codes[row.name]
        context = {
            "doc": doc,
            "row": row,
            "code": code,
            "diib": diibs.get(row.get("diib")),
            "line_code": (row.get("gib_diib_line_code") or "").replace(" ", ""),
            "line_code_dotted": dotted_line_code(row.get("gib_diib_line_code")),
            "diib_tanim": tanim.get(row.item_code),
            "gtip": gtip.get(row.item_code),
            # Other dates and numbers as the company's country writes them (trebelge.company_format).
            "format_date": lambda value: company_format.format_date(value, company),
            "format_number": lambda value, precision=2: company_format.format_number(value, company, precision),
        }
        try:
            note = frappe.render_template(found[code], context).strip()
        except Exception as error:
            frappe.throw(
                _("Muafiyet kodu {0} için e-Belge Notu Şablonu işlenemedi (kalem {1}): {2}").format(code, row.idx, error),
                title=_("e-Belge"),
            )
        if note and note not in notes:
            notes.append(note)
    return notes


def _diibs(rows: list, company: str | None = None) -> dict[str, frappe._dict]:
    """The rows' DİİBs, their date (belge_tarihi) as the company's country writes it."""
    names = sorted({row.get("diib") for row in rows if row.get("diib")})
    if not names or not frappe.db.table_exists("TR DIIB"):
        return {}
    diibs = {
        row.name: row
        for row in frappe.get_all(
            "TR DIIB",
            filters={"name": ["in", names]},
            fields=["name", "belge_no", "belge_tarihi", "party_type", "party", "party_name", "tax_id"],
        )
    }
    for diib in diibs.values():
        diib.belge_tarihi = company_format.format_date(diib.belge_tarihi, company)
    return diibs


def _diib_tanim(doc: Document, rows: list) -> dict[str, str]:
    customer = doc.get("customer")
    items = sorted({row.item_code for row in rows if row.get("item_code")})
    if not customer or not items or not frappe.get_meta("Item Customer Detail").has_field("diib_tanim"):
        return {}
    return {
        row.parent: row.diib_tanim
        for row in frappe.get_all(
            "Item Customer Detail",
            filters={"parenttype": "Item", "parent": ["in", items], "customer_name": customer},
            fields=["parent", "diib_tanim"],
        )
        if row.diib_tanim
    }


def _gtip(doc: Document, rows: list) -> dict[str, str]:
    from trebelge.outgoing.export import gtip_codes

    return gtip_codes(frappe._dict(items=rows)) if rows else {}  # gtip_codes reads .get("items")
