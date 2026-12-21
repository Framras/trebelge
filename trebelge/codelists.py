"""GİB / UBL-TR code lists.

Read path: unknown codes are logged and parsing continues.
Production path: ``validate_for_production`` throws and the document is not produced.
Code lists are filled on install and migrate from ``code_lists``, ``gib/kod_listeleri`` and GİB's
``UBL-TR_Codelist.xml``. They belong to the users: only missing codes and empty names are filled.

Two flags on every code list:
- "Devre Dışı" (``disabled``) is the user's. Updates never change it.
- "Standart Dışı" (``standard_disabled``, read-only) is ours: ``sync_standard_disabled`` sets it on
  the codes in ``gib/kod_listeleri/withdrawn.json`` and clears it on the others.
A code with either flag is not offered on forms (``search``) and not produced (``validate_for_production``);
reading a received document only logs it.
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
    "TransportModeCode": ("UBL TR TransportModeCode", None),
}
CODE_LIST_DOCTYPES = tuple(sorted({doctype for doctype, _field in _DOCTYPES.values()}))
_KOD_LISTELERI = os.path.join(os.path.dirname(__file__), "gib", "kod_listeleri")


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


def is_usable(kind: str, code: str | None) -> bool:
    """Known, and neither "Devre Dışı" nor "Standart Dışı"."""
    if not is_known(kind, code):
        return False
    doctype, field = _DOCTYPES[kind]
    return bool(frappe.db.exists(doctype, {field or "name": str(code).strip(), "disabled": 0, "standard_disabled": 0}))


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
    elif not is_usable(kind, code):
        logger.warning("Devre dışı veya standart dışı %s kodu: %s. Okuma devam ediyor.", kind, str(code).strip())


def validate_for_production(kind: str, code: str | None) -> None:
    """Reject an unknown code on the production path. The document must not be produced."""
    if kind not in _DOCTYPES:
        frappe.throw(_("{0} kod listesi tanımsız, belge üretilmedi").format(kind))
    if code is None or str(code).strip() == "":
        frappe.throw(_("{0} kodu boş, belge üretilmedi").format(kind))
    if not is_known(kind, code):
        frappe.throw(_("{0} kodu listede yok, belge üretilmedi: {1}").format(kind, str(code).strip()))
    if not is_usable(kind, code):
        frappe.throw(
            _("{0} kodu devre dışı veya standart dışı, belge üretilmedi: {1}").format(kind, str(code).strip())
        )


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


def tax_types() -> dict[str, dict]:
    """Code -> {"code", "name", "short_name"} from GİB's code list guide (VERGİ KODLARI LİSTESİ)."""
    path = os.path.join(os.path.dirname(__file__), "gib", "kod_listeleri", "tax_types.json")
    with open(path, encoding="utf-8") as handle:
        return {row["code"]: row for row in json.load(handle)["codes"]}


def sync_tax_type_names() -> None:
    """Fill the empty names of UBL TR TaxTypeCode entries from GİB's code list guide (after_migrate):
    a tax code its name and short name, a withholding code (GİB writes it in the same element) its
    name from the withholding list. A name the user wrote is never changed."""
    official = tax_types()
    withholding = withholding_codes()
    for row in frappe.get_all("UBL TR TaxTypeCode", fields=["name", "taxtypename", "taxtypeshortname"]):
        found = official.get(row.name) or withholding.get(row.name) or {}
        values = {}
        if found.get("name") and not row.taxtypename:
            values["taxtypename"] = found["name"]
        if found.get("short_name") and not row.taxtypeshortname:
            values["taxtypeshortname"] = found["short_name"]
        if values:
            frappe.db.set_value("UBL TR TaxTypeCode", row.name, values)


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


def withdrawn_codes() -> dict[str, set[str]]:
    """DocType -> codes GİB withdrew (``gib/kod_listeleri/withdrawn.json``)."""
    with open(os.path.join(_KOD_LISTELERI, "withdrawn.json"), encoding="utf-8") as handle:
        return {doctype: set(codes) for doctype, codes in json.load(handle)["codes"].items()}


def sync_standard_disabled() -> None:
    """Set "Standart Dışı" on withdrawn codes and clear it on the others (after_migrate).
    A withdrawn code the site does not have is added, so that older documents using it can be read.
    "Devre Dışı" is the user's and is not touched."""
    withdrawn = withdrawn_codes()
    for doctype in CODE_LIST_DOCTYPES:
        codes = withdrawn.get(doctype, set())
        _add_withdrawn(doctype, codes)
        flagged = set(frappe.get_all(doctype, filters={"standard_disabled": 1}, pluck="name"))
        table = frappe.qb.DocType(doctype)
        stored = set(frappe.get_all(doctype, filters={"name": ["in", sorted(codes)]}, pluck="name")) if codes else set()
        if mark := sorted(stored - flagged):
            frappe.qb.update(table).set(table.standard_disabled, 1).where(table.name.isin(mark)).run()
        if clear := sorted(flagged - codes):
            frappe.qb.update(table).set(table.standard_disabled, 0).where(table.name.isin(clear)).run()


def _add_withdrawn(doctype: str, codes: set[str]) -> None:
    """Insert the withdrawn codes a site does not have, already marked Standart Dışı."""
    meta = frappe.get_meta(doctype)
    autoname = meta.autoname or ""
    if not codes or not autoname.startswith("field:"):
        return
    # Bound to nothing: an empty Link would otherwise take the site default (TRL the default Currency TRY).
    links = {df.fieldname: "" for df in meta.fields if df.fieldtype == "Link"}
    stored = set(frappe.get_all(doctype, filters={"name": ["in", sorted(codes)]}, pluck="name"))
    for code in sorted(codes - stored):
        frappe.get_doc(
            {"doctype": doctype, **links, autoname.removeprefix("field:"): code, "standard_disabled": 1}
        ).insert(ignore_permissions=True)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def search(
    doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | None = None, as_dict: bool = False
) -> list:
    """Link search on a code list: only codes neither the user nor GİB closed."""
    if doctype not in CODE_LIST_DOCTYPES:
        frappe.throw(_("{0} bir GİB kod listesi değil").format(doctype))
    meta = frappe.get_meta(doctype)
    fields = list(dict.fromkeys(["name", *([meta.title_field] if meta.title_field else []), *meta.get_search_fields()]))
    fields = [f for f in fields if f == "name" or meta.has_field(f)]
    return frappe.get_list(
        doctype,
        filters={**(filters if isinstance(filters, dict) else {}), "disabled": 0, "standard_disabled": 0},
        or_filters=[[field, "like", f"%{txt}%"] for field in fields] if txt else None,
        fields=fields,
        order_by="name",
        limit_start=start,
        limit_page_length=page_len,
        as_list=not as_dict,
    )


def scenario_rules() -> dict:
    """GİB's rules on scenarios, invoice types and exemption codes (``gib/kod_listeleri/scenarios.json``)."""
    with open(os.path.join(_KOD_LISTELERI, "scenarios.json"), encoding="utf-8") as handle:
        return json.load(handle)


def _joined(values) -> str:
    return ",".join(values or [])


def sync_scenario_rules() -> None:
    """Write GİB's rules and what trebelge can produce onto the profile, invoice type and exemption code
    lists (after_migrate). These fields are ours and read-only; the user's flags are not touched."""
    from trebelge import scenarios

    rules = scenario_rules()
    supported = scenarios.supported_profiles()
    for code, rule in rules["profiles"].items():
        if frappe.db.exists("UBL TR ProfileID", code):
            frappe.db.set_value(
                "UBL TR ProfileID",
                code,
                {
                    "document_kind": rule["kind"],
                    "allows_return": int(bool(rule.get("allows_return"))),
                    "invoice_types": _joined(rule.get("invoice_types")),
                    "receiver_tax_id": rule.get("receiver_tax_id"),
                    "receiver_alias": rule.get("receiver_alias"),
                    "requires_iban": int(bool(rule.get("requires_iban"))),
                    "trebelge_supported": int(code in supported),
                },
                update_modified=False,
            )
    for code, rule in rules["invoice_types"].items():
        if frappe.db.exists("UBL TR InvoiceTypeCode", code):
            frappe.db.set_value(
                "UBL TR InvoiceTypeCode",
                code,
                {
                    "is_return": int(bool(rule.get("is_return"))),
                    "profiles": _joined(rule.get("profiles")),
                    "receiver_tax_id": rule.get("receiver_tax_id"),
                    "receiver_profile": rule.get("receiver_profile") if frappe.db.exists("UBL TR ProfileID", rule.get("receiver_profile") or "") else None,
                    "trebelge_supported": int(code in scenarios.SUPPORTED_INVOICE_TYPES),
                    "chosen_on_invoice": int(bool(rule.get("chosen"))),
                },
                update_modified=False,
            )
    lists = gib_code_lists()
    allowed: dict[str, list[str]] = {}
    for list_name, types in rules["exemption_invoice_types"].items():
        for code in lists.get(list_name, []):
            allowed.setdefault(code, [])
            allowed[code] += [t for t in types if t not in allowed[code]]
    profile = {code: p for list_name, p in rules["exemption_profiles"].items() for code in lists.get(list_name, [])}
    official = tax_exemption_reasons()
    tax_types = rules["exemption_tax_types"]
    charged = set(rules.get("exemption_tax_charged", {}).get("codes", []))
    forgone = set(rules.get("exemption_tax_forgone", {}).get("codes", []))
    for code in frappe.get_all("UBL TR TaxExemptionReasonCode", pluck="name"):
        group = official.get(code, {}).get("group")
        values = {
            "tax_type": tax_types["codes"].get(code) or tax_types.get(group) or tax_types["default"],
            "tax_charged": int(code in charged),
            "tax_forgone": int(code in forgone),
            "gib_group": group,
            "allowed_invoice_types": _joined(allowed.get(code)),
            "required_profile": profile.get(code) if profile.get(code) and frappe.db.exists("UBL TR ProfileID", profile[code]) else None,
            "trebelge_supported": int(scenarios.exemption_supported(code, group)),
        }
        frappe.db.set_value("UBL TR TaxExemptionReasonCode", code, values, update_modified=False)
