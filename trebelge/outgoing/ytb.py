# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Investment incentive invoices (Yatırım Teşvik Belgesi, YTB).

GİB's Yatırım Teşvik Kapsamında Yapılan Teslimlere İlişkin Fatura Teknik Kılavuzu (v1.1), its
schematron rules (318, 370, 378, 468-500) and samples YTB_*.xml; the rules are in scenarios.json → ytb:
- an invoice with a certificate number (Sales Invoice → Yatırım Teşvik Belge No, from the customer)
  is sent as YATIRIMTESVIK on e-Fatura, and on e-Arşiv as EARSIVFATURA with the YTB types (YTBSATIS,
  YTBISTISNA, …: trebelge.scenarios.final_type);
- the certificate is ContractDocumentReference: ID schemeID="YTBNO" (6 digits) and its date;
- every line has an expense type (Item → YTB Harcama Tipi, 01-04) as CommodityClassification; type
  01 also the machine (ModelName, ItemInstance SerialID and ProductTraceID);
- KDV: a sale that is not a return carries KDV on every line. The exemptions 308 (01) and 339 (02)
  make an ISTISNA invoice: no KDV is charged (the Item Tax Template is 0%), but the forgone KDV is
  written at the template's Vazgeçilen KDV Oranı, with CalculationSequenceNumeric -1, and is not
  added to the totals (forgo).
"""

from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

CERTIFICATE = re.compile(r"^\d{6}$")  # rule 378
FORGONE_SEQUENCE = -1  # rule 480: not added to the invoice amounts


def rules() -> dict:
    from trebelge.scenarios import ytb_rules

    return ytb_rules()


def applies(si: Document, profile: str | None = None) -> bool:
    """An investment incentive invoice: it has a certificate number, or its scenario is YATIRIMTESVIK."""
    return bool((si.get("ytb_no") or "").strip()) or profile == rules()["profile"]


def base_type(invoice_type: str) -> str:
    """SATIS for YTBSATIS, … (the type trebelge builds by); others unchanged."""
    back = {sent: base for base, sent in rules()["earchive_types"].items()}
    return back.get(invoice_type, invoice_type)


def forgone_codes() -> set[str]:
    return set(frappe.get_all("UBL TR TaxExemptionReasonCode", filters={"tax_forgone": 1}, pluck="name"))


def forgone_rate(item) -> float:
    return flt(frappe.db.get_value("Item Tax Template", item.item_tax_template, "ytb_forgone_rate")) if item.get("item_tax_template") else 0.0


def problems(si: Document, profile: str, invoice_type: str, exemptions: dict[str, dict]) -> list[str]:
    """What GİB needs for an investment incentive invoice and is missing (empty: it can be sent)."""
    if not applies(si, profile):
        return []
    found = []
    # GİB's schematron refuses these two itself: said on save, not refused here.
    number = (si.get("ytb_no") or "").strip()
    if not CERTIFICATE.match(number):
        found.append(_("Yatırım teşvik faturasında 6 haneli Yatırım Teşvik Belge No gerekir (bulunan: {0}).").format(number or "-"))
    expense_types = rules()["expense_types"]
    for item in si.get("items") or []:
        if item.get("ytb_expense_type") not in expense_types:
            found.append(_("Kalem {0}: YTB Harcama Tipi seçilmeli ({1}).").format(item.idx, ", ".join(expense_types)))
    return found + own_problems(si, profile, invoice_type, exemptions)


def own_problems(si: Document, profile: str, invoice_type: str, exemptions: dict[str, dict]) -> list[str]:
    """Those GİB's schematron does not refuse, or not in words a user understands."""
    if not applies(si, profile):
        return []
    found = []
    if not si.get("ytb_date"):
        found.append(_("Yatırım teşvik faturasında belgenin tarihi gerekir."))
    expense_types = rules()["expense_types"]
    forgone = forgone_codes()
    exempt_type = base_type(invoice_type) == "ISTISNA"
    for item in si.get("items") or []:
        kind = item.get("ytb_expense_type")
        code = (exemptions.get(item.name) or {}).get("code")
        rule = expense_types.get(kind)
        if not rule:
            continue
        if exempt_type and rule.get("exemption") != code:
            found.append(
                _("Kalem {0}: istisna faturasında harcama tipi 01 (kod 308) ya da 02 (kod 339) olmalı ve şablonun kodu buna uymalı.").format(item.idx)
                if not rule.get("exemption")
                else _("Kalem {0}: harcama tipi {1} istisnada {2} kodunu ister (Vergi Kategorisinin kodu: {3}).").format(item.idx, kind, rule["exemption"], code or "-")
            )
        if code in forgone and not forgone_rate(item):
            found.append(_("Kalem {0}: {1} kodlu şablonda (Item Tax Template) Vazgeçilen KDV Oranı girilmeli.").format(item.idx, code))
        if rule.get("machine") and not ((item.get("ytb_machine_id") or "").strip() and (item.get("ytb_machine_trace_no") or "").strip()):
            found.append(_("Kalem {0}: harcama tipi 01'de YTB Makine ID ve Makine Teçhizat Sıra No girilmeli.").format(item.idx))
    return found


def taxed_line_problems(si: Document, invoice_type: str, item_rates: dict[str, set], exemptions: dict[str, dict]) -> list[str]:
    """Rules 496 and 500: a YTB sale that is not a return has KDV on every line (the forgone KDV of
    308 / 339 counts)."""
    if si.get("is_return"):
        return []
    forgone = forgone_codes()
    return [
        _("Kalem {0}: yatırım teşvik faturasında her kalemde KDV olmalı (%0 yalnız 308 / 339 istisnasıyla).").format(item.idx)
        for item in si.get("items") or []
        if (exemptions.get(item.name) or {}).get("code") not in forgone and not any(rate > 0 for rate in item_rates.get(item.name, set()))
    ]


def check(si: Document, profile: str, invoice_type: str, exemptions: dict[str, dict], item_rates: dict[str, set]) -> None:
    found = own_problems(si, profile, invoice_type, exemptions)
    if applies(si, profile):
        found += taxed_line_problems(si, invoice_type, item_rates, exemptions)
    if found:
        frappe.throw("<br>".join(found), title=_("Yatırım Teşvik Faturası"))


def forgo(si: Document, line_taxes: dict[str, list[dict]], exemptions: dict[str, dict], precision: int) -> None:
    """The KDV rows of the 308 / 339 lines carry the forgone KDV: the template's Vazgeçilen KDV Oranı
    and the amount at that rate, marked as forgone (CalculationSequenceNumeric -1, out of the totals)."""
    forgone = forgone_codes()
    for item in si.get("items") or []:
        if (exemptions.get(item.name) or {}).get("code") not in forgone:
            continue
        rate = forgone_rate(item)
        for row in line_taxes.get(item.name, []):
            if row.get("code") in forgone:
                row.update(rate=rate, tax=flt(row["taxable"] * rate / 100, precision), forgone=True)


def contract_reference(si: Document) -> str:
    from trebelge.outgoing.sales_invoice import _insert

    return _insert(
        "UBL TR DocumentReference",
        {"id": si.ytb_no.strip(), "idschemeid": rules()["certificate_scheme"], "issuedate": str(si.ytb_date)},
    )


def item_values(item) -> tuple[dict, list[dict]]:
    """The line's UBL TR Item additions: ModelName and the expense type (CommodityClassification),
    and for type 01 the machine (ItemInstance)."""
    from trebelge.outgoing.sales_invoice import _record

    kind = item.get("ytb_expense_type")
    if not kind:
        return {}, []
    values = {"commodityclass": [{"commodityclassification": _record("UBL TR CommodityClassification", {"itemclassificationcode": kind})}]}
    instances = []
    if rules()["expense_types"].get(kind, {}).get("machine"):
        values["modelname"] = (item.get("ytb_machine_name") or item.item_name).strip()
        instances.append(
            _record(
                "UBL TR ItemInstance",
                {"serialid": (item.get("ytb_machine_id") or "").strip(), "producttraceid": (item.get("ytb_machine_trace_no") or "").strip()},
            )
        )
    return values, instances
