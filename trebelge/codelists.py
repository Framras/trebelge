"""GİB / UBL-TR code lists.

Read path: unknown codes are logged and parsing continues.
Production path: ``validate_for_production`` throws and the document is not produced.
Code lists are filled on install and migrate from ``code_lists``, ``gib/kod_listeleri`` and GİB's
``UBL-TR_Codelist.xml``. They belong to the users: only missing codes and empty names are filled.
"""

from __future__ import annotations

import json
import os
import re

import frappe
from frappe import _

# kind -> (DocType, filter field or None when the document name is the code)
_DOCTYPES: dict[str, tuple[str, str | None]] = {
    "ProfileID": ("UBL TR ProfileID", None),
    "InvoiceTypeCode": ("UBL TR InvoiceTypeCode", None),
    "PaymentMeansCode": ("UBL TR Paymentmeanscode", None),
    "TaxExemptionReasonCode": ("UBL TR TaxExemptionReasonCode", None),
    "WithholdingTaxCode": ("UBL TR Withholdingtaxcode", "code"),
    "UnitCode": ("UBL TR Unitcodes", None),
    "CurrencyCode": ("UBL TR CurrencyCode", None),
    "CountryCode": ("UBL TR Country", None),
    "TaxTypeCode": ("UBL TR TaxTypeCode", None),
    "PartyIdentificationScheme": ("UBL TR PartyIdentification Scheme", None),
}


def is_known(kind: str, code: str | None) -> bool:
    if code is None or kind not in _DOCTYPES:
        return False
    code = str(code).strip()
    if code == "":
        return False
    doctype, field = _DOCTYPES[kind]
    if not frappe.db.exists("DocType", doctype):
        return False
    if field:
        return bool(frappe.db.exists(doctype, {field: code}))
    return bool(frappe.db.exists(doctype, code))


def warn_on_read(kind: str, code: str | None) -> None:
    """Log an unknown code. Never raises, so the parser keeps going."""
    if code is None or str(code).strip() == "":
        return
    logger = frappe.logger("trebelge")
    try:
        known = is_known(kind, code)
    except Exception:
        logger.warning("Kod listesi kontrol edilemedi (%s %s); okuma devam ediyor", kind, code)
        return
    if not known:
        logger.warning("Bilinmeyen %s kodu: %s. Okuma devam ediyor.", kind, str(code).strip())


def validate_for_production(kind: str, code: str | None) -> None:
    """Reject an unknown code on the production path. The document must not be produced."""
    if kind not in _DOCTYPES:
        frappe.throw(_("{0} kod listesi tanımsız, belge üretilmedi").format(kind))
    if code is None or str(code).strip() == "":
        frappe.throw(_("{0} kodu boş, belge üretilmedi").format(kind))
    if not is_known(kind, code):
        frappe.throw(_("{0} kodu listede yok, belge üretilmedi: {1}").format(kind, str(code).strip()))


def load_code_lists() -> None:
    """Insert the rows of the initial sets that are not already stored. Does not update or delete."""
    folder = frappe.get_app_path("trebelge", "code_lists")
    if not folder or not os.path.isdir(folder):
        return
    for fname in sorted(os.listdir(folder)):
        if not fname.endswith(".json"):
            continue
        path = os.path.join(folder, fname)
        with open(path, encoding="utf-8") as handle:
            rows = json.load(handle)
        if isinstance(rows, dict):
            rows = [rows]
        for row in rows:
            doctype = row.get("doctype")
            name = row.get("name")
            if not doctype or not name or not frappe.db.exists("DocType", doctype):
                continue
            if frappe.db.exists(doctype, name):
                continue
            frappe.get_doc(row).insert(ignore_permissions=True)


# GİB code list (schematron ``sch:let`` name) -> (DocType, code field)
GIB_CODE_LISTS: dict[str, tuple[str, str]] = {
    "ProfileIDType": ("UBL TR ProfileID", "profileid"),
    "ProfileIDTypeEarchive": ("UBL TR ProfileID", "profileid"),
    "ProfileIDTypeDespatchAdvice": ("UBL TR ProfileID", "profileid"),
    "InvoiceTypeCodeList": ("UBL TR InvoiceTypeCode", "invoicetypecode"),
    "CurrencyCodeList": ("UBL TR CurrencyCode", "currencycode"),
    "CountryCodeList": ("UBL TR Country", "identificationcode"),
    "TaxType": ("UBL TR TaxTypeCode", "taxtypecode"),
    "PartyIdentificationIDType": ("UBL TR PartyIdentification Scheme", "schemeid"),
    # DİİB line codes of export-registered sales with code 702.
    "IhracKayitliPartyIdentificationIDType": ("UBL TR PartyIdentification Scheme", "schemeid"),
    "UnitCodeList": ("UBL TR Unitcodes", "unitcode"),
    # GİB writes withholding codes into TaxTypeCode under WithholdingTaxTotal.
    "WithholdingTaxType": ("UBL TR TaxTypeCode", "taxtypecode"),
}
# Schemes GİB's rules require but its scheme list does not name (IHRACAT / YOLCUBERABERFATURA buyer).
EXTRA_PARTY_SCHEMES = ("PARTYTYPE",)
# Short name GİB's samples use in TaxScheme/Name.
TAX_TYPE_SHORT_NAMES = {"0015": "KDV"}
# GİB writes most lists as value="..." but UnitCodeList as value ="...".
_LET = re.compile(r'<sch:let\s+name="(\w+)"\s+value\s*=\s*"(.*?)"\s*/>', re.S)


def gib_code_lists() -> dict[str, list[str]]:
    """Code lists from GİB's ``UBL-TR_Codelist.xml`` (vendored in ``trebelge/gib``)."""
    path = os.path.join(os.path.dirname(__file__), "gib", "schematron", "UBL-TR_Codelist.xml")
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    return {
        match.group(1): [code for code in match.group(2).strip("'").split(",") if code]
        for match in _LET.finditer(text)
    }


def sync_gib_code_lists() -> None:
    """Insert codes from GİB's current code list that are not stored yet. Never updates or deletes."""
    lists = gib_code_lists()
    countries = {c.code.upper(): c.name for c in frappe.get_all("Country", fields=["name", "code"]) if c.code}
    currencies = {c.name: c.currency_name for c in frappe.get_all("Currency", fields=["name", "currency_name"])}
    for list_name, (doctype, field) in GIB_CODE_LISTS.items():
        existing = set(frappe.get_all(doctype, pluck="name"))
        for code in lists.get(list_name, []):
            if code in existing:
                continue
            row = {"doctype": doctype, field: code}
            if doctype == "UBL TR Country":
                row.update(country=countries.get(code), countryname=countries.get(code))
            elif doctype == "UBL TR CurrencyCode":
                row["currencyname"] = currencies.get(code)
            elif doctype == "UBL TR TaxTypeCode":
                row["taxtypeshortname"] = TAX_TYPE_SHORT_NAMES.get(code)
            elif doctype == "UBL TR Unitcodes":
                row["type"] = "GİB UnitCodeList"
            frappe.get_doc(row).insert(ignore_permissions=True)
            existing.add(code)
    for scheme in EXTRA_PARTY_SCHEMES:
        if not frappe.db.exists("UBL TR PartyIdentification Scheme", scheme):
            frappe.get_doc({"doctype": "UBL TR PartyIdentification Scheme", "schemeid": scheme}).insert(
                ignore_permissions=True
            )


# Official names come from GİB's code list guide (vendored in gib/kod_listeleri); the family
# (the invoice type a code may be used with) from GİB's schematron lists.
EXEMPTION_FAMILIES = {
    "istisnaTaxExemptionReasonCodeType": "ISTISNA",
    "ihracExemptionReasonCodeType": "IHRACKAYITLI",
    "ozelMatrahTaxExemptionReasonCodeType": "OZELMATRAH",
}


def tax_exemption_reasons() -> dict[str, dict]:
    """Code -> {"code", "name", "group"} from GİB's code list guide."""
    path = os.path.join(os.path.dirname(__file__), "gib", "kod_listeleri", "tax_exemption_reasons.json")
    with open(path, encoding="utf-8") as handle:
        return {row["code"]: row for row in json.load(handle)["codes"]}


def sync_tax_exemption_reasons() -> None:
    """Add GİB's exemption codes that are missing, and official names where empty (after_migrate)."""
    lists = gib_code_lists()
    family = {code: kind for list_name, kind in EXEMPTION_FAMILIES.items() for code in lists.get(list_name, [])}
    official = tax_exemption_reasons()
    codes = set(lists.get("TaxExemptionReasonCodeType", [])) | set(official)
    stored = {
        row.name: row
        for row in frappe.get_all(
            "UBL TR TaxExemptionReasonCode", fields=["name", "taxexemptionreasoncodename", "invoicetypecode"]
        )
    }
    for code in sorted(codes):
        name = official.get(code, {}).get("name")
        if code not in stored:
            frappe.get_doc(
                {
                    "doctype": "UBL TR TaxExemptionReasonCode",
                    "id": code,
                    "taxexemptionreasoncodename": name,
                    "invoicetypecode": family.get(code, ""),
                    "list": family.get(code, ""),
                }
            ).insert(ignore_permissions=True)
        elif name and not stored[code].taxexemptionreasoncodename:
            frappe.db.set_value("UBL TR TaxExemptionReasonCode", code, "taxexemptionreasoncodename", name)


def withholding_codes() -> dict[str, dict]:
    """Code -> {"code", "name", "ratio"} from GİB's code list guide."""
    path = os.path.join(os.path.dirname(__file__), "gib", "kod_listeleri", "withholding_codes.json")
    with open(path, encoding="utf-8") as handle:
        return {row["code"]: row for row in json.load(handle)["codes"]}


def sync_withholding_codes() -> None:
    """Every code / percent pair GİB accepts as a UBL TR Withholdingtaxcode ("603-70"), with the
    official name (after_migrate)."""
    official = withholding_codes()
    stored = {
        row.name: row.description
        for row in frappe.get_all("UBL TR Withholdingtaxcode", fields=["name", "description"])
    }
    for pair in gib_code_lists().get("WithholdingTaxTypeWithPercent", []):
        code, percent = pair[:3], int(pair[3:])
        name = f"{code}-{percent}"
        description = official.get(code, {}).get("name")
        if name not in stored:
            frappe.get_doc(
                {
                    "doctype": "UBL TR Withholdingtaxcode",
                    "withholdingtaxcode": name,
                    "code": code,
                    "percent": percent,
                    "rate": f"{percent // 10}/10",
                    "description": description,
                }
            ).insert(ignore_permissions=True)
        elif description and not stored[name]:
            frappe.db.set_value("UBL TR Withholdingtaxcode", name, "description", description)


def sync_transport_modes() -> None:
    """GİB's transport mode codes (TransportModeCodeList) with the guide's names (after_migrate)."""
    path = os.path.join(os.path.dirname(__file__), "gib", "kod_listeleri", "transport_modes.json")
    with open(path, encoding="utf-8") as handle:
        names = {row["code"]: row["name"] for row in json.load(handle)["codes"]}
    stored = dict(frappe.get_all("UBL TR TransportModeCode", fields=["name", "transportmodename"], as_list=True))
    for code in gib_code_lists().get("TransportModeCodeList", []):
        if code not in stored:
            frappe.get_doc(
                {"doctype": "UBL TR TransportModeCode", "code": code, "transportmodename": names.get(code)}
            ).insert(ignore_permissions=True)
        elif names.get(code) and not stored[code]:
            frappe.db.set_value("UBL TR TransportModeCode", code, "transportmodename", names[code])


def sync_payment_means() -> None:
    """The initial set of payment codes (after_migrate). What users wrote or added stays."""
    path = os.path.join(os.path.dirname(__file__), "gib", "kod_listeleri", "payment_means.json")
    with open(path, encoding="utf-8") as handle:
        codes = json.load(handle)["codes"]
    doctype = "UBL TR Paymentmeanscode"
    stored = {row.name: row for row in frappe.get_all(doctype, fields=["name", "description", "explanation"])}
    for row in codes:
        initial = {"description": row["name"], "explanation": row["official"]}
        if row["code"] not in stored:
            frappe.get_doc({"doctype": doctype, "paymentmeanscode": row["code"], **initial}).insert(
                ignore_permissions=True
            )
            continue
        empty = {field: value for field, value in initial.items() if not stored[row["code"]][field]}
        if empty:
            frappe.db.set_value(doctype, row["code"], empty)
