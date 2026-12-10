# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Invoices to the Social Security Institution (SGK, VKN 7750409379; invoice type SGK).

GİB rule 525: an invoice to SGK is of type SGK or TEVKIFAT (UBL TR InvoiceTypeCode → Alıcı VKN).
SGK's e-Fatura Teknik Doküman (v1.0) adds its own fields, kept in scenarios.json → sgk:
- İlave Fatura Tipi (the group: SAGLIK_HAS, …, MAL_HIZMET, DIGER) → cbc:AccountingCost;
- Mükellef Kodu, Mükellef Adı, Dosya No → cac:AdditionalDocumentReference, DocumentTypeCode
  MUKELLEF_KODU / MUKELLEF_ADI / DOSYA_NO, the value as DocumentType, its label as
  DocumentDescription; which ones a group needs is in the rules;
- Dönem → cac:InvoicePeriod (StartDate, EndDate), for the groups that have one.
The values are entered on the Sales Invoice (Kamu ve SGK Bilgileri).
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document

GROUP = "sgk_invoice_group"
FIELDS = {"MUKELLEF_KODU": "sgk_party_code", "MUKELLEF_ADI": "sgk_party_name", "DOSYA_NO": "sgk_file_no"}
START, END = "sgk_period_start", "sgk_period_end"


def groups() -> dict[str, dict]:
    from trebelge.codelists import scenario_rules

    return scenario_rules()["sgk"]["groups"]


def receiver(si: Document) -> frappe._dict | None:
    """SGK's type rule when the invoice goes to it, else None."""
    from trebelge.scenarios import customer_tax_id, receiver_type

    return receiver_type(customer_tax_id(si)) if si.get("customer") else None


def problems(si: Document) -> list[str]:
    """What SGK needs and the invoice lacks (empty: it can be sent)."""
    if not receiver(si):
        return []
    group = si.get(GROUP)
    if not group:
        return [_("SGK faturasında İlave Fatura Tipi seçilmeli (Kamu ve SGK Bilgileri).")]
    rule = groups().get(group)
    if not rule:
        return [_("İlave Fatura Tipi {0} SGK'nın listesinde yok.").format(group)]
    found = []
    missing = [_(label) for code, label in rule["fields"].items() if not (si.get(FIELDS[code]) or "").strip()]
    if missing:
        found.append(_("SGK faturasında ({0}) eksik: {1}.").format(rule["label"], ", ".join(missing)))
    if rule["period"] and not (si.get(START) and si.get(END)):
        found.append(_("SGK faturasında ({0}) dönemin başı ve sonu girilmeli.").format(rule["label"]))
    elif si.get(START) and si.get(END) and str(si.get(START)) > str(si.get(END)):
        found.append(_("SGK faturasında dönemin başı sonundan sonra olamaz."))
    return found


def check(si: Document, invoice_type: str) -> None:
    found = problems(si)
    if found:
        frappe.throw("<br>".join(found), title=_("SGK Faturası"))


def add_fields(invoice: Document, si: Document) -> None:
    """SGK's fields onto the UBL TR Invoice (nothing for other receivers)."""
    from trebelge.outgoing.sales_invoice import _insert

    if not receiver(si) or not si.get(GROUP):
        return
    rule = groups()[si.get(GROUP)]
    invoice.accountingcost = si.get(GROUP)
    for code, label in rule["fields"].items():
        value = (si.get(FIELDS[code]) or "").strip()
        if not value:
            continue
        reference = _insert(
            "UBL TR DocumentReference",
            {
                "id": invoice.uuid,
                "issuedate": str(si.posting_date),
                "documenttypecode": code,
                "documenttype": value,
                "documentdescription": [{"note": label}],
            },
        )
        invoice.append("additionaldocumentreference", {"documentreference": reference})
    if rule["period"]:
        invoice.startdate, invoice.enddate = si.get(START), si.get(END)
