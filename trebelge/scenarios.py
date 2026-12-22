# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Scenarios (ProfileID) and document types, decided from the GİB code lists.

GİB's rules sit on the code lists (``codelists.sync_scenario_rules`` writes them from
``gib/kod_listeleri/scenarios.json`` and GİB's schematron lists):
- UBL TR ProfileID: the document kind it is for (e-Fatura, e-Arşiv, e-İrsaliye), whether a return
  (IADE) may use it, the invoice types it is limited to;
- UBL TR InvoiceTypeCode: a return type or not, the scenarios it is limited to;
- UBL TR TaxExemptionReasonCode: the tax it exempts, GİB's group, the invoice types it allows, the
  scenario it needs.
Each also says whether trebelge can produce it yet ("trebelge Üretebilir"): the sets below are the
only place that says so. A value it cannot produce is refused when the document is made and warned
about when it is saved.

The scenario is chosen: on the document, else the customer's, else its customer group's for the
company, else the e-Belge series', else TICARIFATURA (e-İrsaliye: TEMELIRSALIYE); a Tax Category with
the goods export code 301 proposes IHRACAT. A customer not registered for e-Fatura gets e-Arşiv (EARSIVFATURA, its
only scenario), unless the scenario goes to GİB's fixed receiver (IHRACAT, YOLCUBERABERFATURA: the
Ministry of Trade). A return keeps the chosen
scenario when GİB allows returns in it, else TEMELFATURA.
"""

from __future__ import annotations

import re

import frappe
from frappe import _

PROFILE_DOCTYPE = "UBL TR ProfileID"
TYPE_DOCTYPE = "UBL TR InvoiceTypeCode"
EXEMPTION_DOCTYPE = "UBL TR TaxExemptionReasonCode"
EFATURA, EARSIV, EIRSALIYE = "e-Fatura", "e-Arşiv", "e-İrsaliye"
DEFAULT_PROFILE = "TICARIFATURA"
RETURN_PROFILE = "TEMELFATURA"
EARCHIVE_PROFILE = "EARSIVFATURA"
EXPORT_PROFILE = "IHRACAT"
DESPATCH_PROFILE = "TEMELIRSALIYE"
# e-İrsaliye types (GİB DespatchAdviceTypeCodeList): an e-İrsaliye made for a printed delivery note
# carries the printed note's number and date.
DESPATCH_TYPE, PRINTED_DESPATCH_TYPE = "SEVK", "MATBUDAN"
PRINTED_DOCUMENT_TYPE = "MATBU"

# What trebelge can produce today; the others come with the scenario packages.
TAXFREE_PROFILE = "YOLCUBERABERFATURA"
TAXFREE_CODE = "501"
SUPPORTED_PROFILES = frozenset({"TICARIFATURA", "TEMELFATURA", "IHRACAT", "YOLCUBERABERFATURA", "KAMU", "YATIRIMTESVIK", "ENERJI", "HKS", "IDIS", "EARSIVFATURA",
                                "TEMELIRSALIYE", "HKSIRSALIYE", "IDISIRSALIYE"})
SUPPORTED_INVOICE_TYPES = frozenset({
    "SATIS", "IADE", "ISTISNA", "IHRACKAYITLI", "TEVKIFAT", "SGK", "OZELMATRAH", "KONAKLAMAVERGISI",
    "SARJ", "SARJANLIK", "TEKNOLOJIDESTEK", "YTBSATIS", "YTBIADE", "YTBISTISNA", "YTBTEVKIFAT", "HKSSATIS",
    "TEVKIFATIADE", "YTBTEVKIFATIADE",
})
# Types a receiver's own type (SGK) takes the place of; others (IHRACKAYITLI, OZELMATRAH) to it are refused.
RECEIVER_TYPE_REPLACES = frozenset({"SATIS", "ISTISNA"})
# Exemption codes that need a tax or scenario not produced yet (by GİB group, and single codes).
PENDING_GROUPS = frozenset({"DIGER"})
PENDING_CODES: frozenset[str] = frozenset()

# Only with an app that supplies the lines' IDs (medical devices: trsbuts).
MEDICINE_PROFILE = "ILAC_TIBBICIHAZ"


def supported_profiles() -> frozenset[str]:
    """The scenarios trebelge can produce on this site, with the apps installed on it."""
    from trebelge.outgoing.medicine import HOOK

    return SUPPORTED_PROFILES | {MEDICINE_PROFILE} if frappe.get_hooks(HOOK) else SUPPORTED_PROFILES


# Values of the former e-Fatura Senaryosu select (converted by background work "scenario_values").
LEGACY = {"Ticari": "TICARIFATURA", "Temel": "TEMELFATURA"}
FIELD = "efatura_scenario"
DESPATCH_FIELD = "eirsaliye_scenario"


def exemption_supported(code: str, group: str | None) -> bool:
    return code not in PENDING_CODES and group not in PENDING_GROUPS


def profile_of(value: str | None) -> str | None:
    """A stored scenario value, the former Ticari / Temel included."""
    return LEGACY.get(value, value) or None


def profile_rule(profile: str) -> frappe._dict:
    values = frappe.db.get_value(
        PROFILE_DOCTYPE,
        profile,
        ["name", "document_kind", "allows_return", "invoice_types", "receiver_tax_id", "receiver_alias",
         "requires_iban", "trebelge_supported", "disabled", "standard_disabled"],
        as_dict=True,
    )
    return values or frappe._dict(name=None)


def type_rule(invoice_type: str) -> frappe._dict:
    values = frappe.db.get_value(
        TYPE_DOCTYPE,
        invoice_type,
        ["name", "is_return", "profiles", "receiver_tax_id", "receiver_profile", "trebelge_supported", "chosen_on_invoice"],
        as_dict=True,
    )
    return values or frappe._dict(name=None)


def receiver_type(tax_id: str | None) -> frappe._dict | None:
    """The invoice type GİB requires for invoices to ``tax_id`` (SGK, rule 525), else None."""
    tax_id = (tax_id or "").strip()
    if not tax_id:
        return None
    name = frappe.db.get_value(TYPE_DOCTYPE, {"receiver_tax_id": tax_id}, "name")
    return type_rule(name) if name else None


def customer_tax_id(doc) -> str | None:
    if doc.get("tax_id"):
        return doc.tax_id
    return frappe.db.get_value("Customer", doc.customer, "tax_id") if doc.get("customer") else None


def _listed(value: str | None) -> list[str]:
    return [part.strip() for part in (value or "").split(",") if part.strip()]


# Choosing the scenario ---------------------------------------------------------------------------


def chosen(doc, field: str = FIELD) -> str | None:
    """The scenario chosen for ``doc``: its own, else (e-Fatura) IHRACAT when its Tax Category has the
    goods export code 301, YOLCUBERABERFATURA when it has the tax-free code 501, YATIRIMTESVIK when it
    has an investment incentive certificate (YTB No; on e-Arşiv the YTB invoice types), the scenario of
    the type chosen on it (e-Belge Fatura Tipi: SARJ → ENERJI, TEKNOLOJIDESTEK → e-Arşiv), else the customer's, the
    customer group's for the company, the one the receiver's guide wants (SGK: TEMELFATURA), else the
    e-Belge series'."""
    from trebelge.outgoing.preview import _group_scenario, _series_scenario

    own = profile_of(doc.get(field))
    if own:
        return own
    from trebelge.outgoing.export import EXPORT_CODE

    code = _category_code(doc) if field == FIELD else None
    if code == EXPORT_CODE:  # goods export: proposed, the user may change it
        return EXPORT_PROFILE
    if code == TAXFREE_CODE:  # tax-free sale to a tourist: proposed likewise
        return TAXFREE_PROFILE
    if field == FIELD and (doc.get("ytb_no") or "").strip():  # an investment incentive certificate: likewise
        return ytb_rules()["profile"]
    if field == FIELD and doc.get("ebelge_invoice_type"):  # a type chosen on the invoice: its scenario
        return _type_profile(doc.ebelge_invoice_type)
    customer = frappe._dict()
    if field == FIELD and doc.get("customer"):
        customer = frappe.db.get_value("Customer", doc.customer, [field, "customer_group"], as_dict=True) or customer
    if field == FIELD:
        return (
            profile_of(customer.get(field))
            or profile_of(_group_scenario(customer.get("customer_group"), doc.company))
            or _receiver_profile(doc)
            or profile_of(_series_scenario(doc))
        )
    return profile_of(_series_scenario(doc, EIRSALIYE))


def _type_profile(invoice_type: str) -> str | None:
    """The scenario of a type chosen on the invoice: its e-Fatura scenario (SARJ: ENERJI), else
    e-Arşiv (TEKNOLOJIDESTEK). A customer who is no e-Fatura user gets e-Arşiv anyway (invoice_profile)."""
    profiles = _listed(type_rule(invoice_type).profiles)
    efatura = [p for p in profiles if profile_rule(p).document_kind == EFATURA]
    return efatura[0] if efatura else EARCHIVE_PROFILE if profiles else None


def _receiver_profile(doc) -> str | None:
    """The scenario the receiver's guide wants (SGK: TEMELFATURA), proposed when nothing is chosen."""
    receiver = receiver_type(customer_tax_id(doc))
    return receiver.receiver_profile if receiver else None


def _category_code(doc) -> str | None:
    """The exemption code of the document's Tax Category."""
    from trebelge.bindings import code_for

    return code_for(EXEMPTION_DOCTYPE, "Tax Category", doc.get("tax_category"))


def invoice_profile(si) -> str:
    """The Sales Invoice's scenario (see the module docstring)."""
    profile = chosen(si) or DEFAULT_PROFILE
    if profile_rule(profile).receiver_alias:  # goes to GİB's fixed receiver (IHRACAT: the Ministry of Trade)
        return profile
    if not frappe.db.get_value("Customer", si.customer, "is_efatura_user"):
        return EARCHIVE_PROFILE
    if si.is_return and not profile_rule(profile).allows_return:
        return RETURN_PROFILE
    return profile


def despatch_profile(dn) -> str:
    return chosen(dn, DESPATCH_FIELD) or DESPATCH_PROFILE


# Checks (thrown when a document is made; warned about on save) ------------------------------------


def check_profile(profile: str, kind: str, is_return: bool = False, invoice_type: str | None = None) -> None:
    """Refuse a scenario GİB does not allow here or trebelge cannot produce yet."""
    from trebelge.codelists import validate_for_production

    validate_for_production("ProfileID", profile)
    rule = profile_rule(profile)
    if rule.document_kind and rule.document_kind != kind:
        frappe.throw(_("{0} bir {1} senaryosu, {2} için kullanılamaz.").format(profile, _(rule.document_kind), _(kind)))
    if not rule.trebelge_supported:
        frappe.throw(_("{0} senaryosu henüz e-Belgeye aktarılamıyor.").format(profile))
    if is_return and kind != EIRSALIYE and not rule.allows_return:
        frappe.throw(_("GİB iade faturasını {0} senaryosunda kabul etmez.").format(profile))
    allowed = _listed(rule.invoice_types)
    if invoice_type and allowed and invoice_type not in allowed:
        frappe.throw(
            _("{0} senaryosunda fatura tipi {1} olamaz; olabilecekler: {2}.").format(profile, invoice_type, ", ".join(allowed))
        )
    if invoice_type:
        check_invoice_type(invoice_type, profile)


def ytb_rules() -> dict:
    """GİB's investment incentive rules (scenarios.json → ytb)."""
    from trebelge.codelists import scenario_rules

    return scenario_rules()["ytb"]


def _ytb_earchive(profile: str | None, invoice_type: str | None) -> bool:
    """An e-Arşiv invoice of a YTB type: the incentive codes (308, 339) are allowed there (rule 318)."""
    return profile == EARCHIVE_PROFILE and invoice_type in set(ytb_rules()["earchive_types"].values())


def final_type(doc, profile: str, invoice_type: str) -> str:
    """The invoice type as sent: an investment incentive invoice (YTB No) on e-Arşiv takes the YTB
    type of its type (SATIS → YTBSATIS, …); on e-Fatura it keeps it under YATIRIMTESVIK. Likewise an
    invoice chosen as HKS takes on e-Arşiv the HKS type (SATIS → HKSSATIS)."""
    if profile != EARCHIVE_PROFILE or doc.doctype != "Sales Invoice":
        return invoice_type
    if (doc.get("ytb_no") or "").strip():
        return ytb_rules()["earchive_types"].get(invoice_type, invoice_type)
    from trebelge.outgoing import hks

    if chosen(doc) == hks.rules()["profile"]:
        return hks.earchive_type(invoice_type)
    return invoice_type


def check_invoice_type(invoice_type: str, profile: str | None = None) -> None:
    rule = type_rule(invoice_type)
    limited = _listed(rule.profiles)
    if profile and limited and profile not in limited:
        frappe.throw(_("{0} tipi fatura yalnız {1} senaryosunda düzenlenir.").format(invoice_type, ", ".join(limited)))
    if rule.name and not rule.trebelge_supported:
        frappe.throw(_("{0} tipi faturalar henüz e-Belgeye aktarılamıyor.").format(invoice_type))


def exemption_rules(codes) -> dict[str, frappe._dict]:
    """Code -> its GİB rules (tax, tax charged, group, allowed invoice types, scenario needed, supported)."""
    codes = sorted({code for code in codes if code})
    if not codes:
        return {}
    return {
        row.name: row
        for row in frappe.get_all(
            EXEMPTION_DOCTYPE,
            filters={"name": ["in", codes]},
            fields=["name", "taxexemptionreasoncodename", "invoicetypecode", "tax_type", "tax_charged", "gib_group",
                    "allowed_invoice_types", "required_profile", "trebelge_supported"],
        )
    }


def check_exemptions(exemptions: dict[str, dict], invoice_type: str, profile: str | None = None) -> None:
    """Every exemption code is one trebelge produces, allowed in the invoice type and scenario."""
    rules = exemption_rules(e["code"] for e in exemptions.values())
    for code, rule in sorted(rules.items()):
        if not rule.trebelge_supported:
            frappe.throw(
                _("Muafiyet kodu {0} ({1}, {2}) henüz e-Belgeye aktarılamıyor.").format(
                    code, rule.tax_type or "-", rule.taxexemptionreasoncodename or "-"
                )
            )
        if rule.required_profile and profile and profile != rule.required_profile and not _ytb_earchive(profile, invoice_type):
            frappe.throw(_("Muafiyet kodu {0} yalnız {1} senaryosunda kullanılır.").format(code, rule.required_profile))
        allowed = _listed(rule.allowed_invoice_types)
        if allowed and invoice_type not in allowed:
            frappe.throw(
                _("Muafiyet kodu {0} {1} tipi faturada kullanılamaz; olabilecekler: {2}.").format(
                    code, invoice_type, ", ".join(allowed)
                )
            )


# Warnings on save -------------------------------------------------------------------------------


def warn(doc, method=None) -> None:
    """validate on Sales Invoice, Sales Order, Delivery Note and Stock Entry: say now what would stop the
    e-Belge later. Nothing is blocked here; the user decides and corrects."""
    if doc.docstatus != 0 or doc.get("ebelge_closed") or not (doc.get("customer") or doc.doctype == "Stock Entry"):
        return
    _show(warnings(doc))


def warn_return(doc, method=None) -> None:
    """validate on Purchase Invoice: a return dated before the last e-Belge sent in its series. The other
    checks are said when it is sent (``send_warnings``)."""
    from trebelge import date_order

    if doc.docstatus == 0 and doc.get("is_return"):
        _show(_said([lambda: date_order.hint(doc)]))


def _show(messages: list[str]) -> None:
    if messages:
        frappe.msgprint(
            "<br>".join(frappe.utils.escape_html(m) for m in messages),
            title=_("e-Belge Uyarısı"),
            indicator="orange",
        )


def warnings(doc) -> list[str]:
    """What the save warnings say about the document, each once."""
    return _said(_checks(doc))


def _said(checks) -> list[str]:
    messages = []
    log = frappe.local.message_log
    shown = len(log)
    for check in checks:
        try:
            message = check()
        except frappe.ValidationError as e:
            message = str(e)
        if message:
            messages.append(message)
    del log[shown:]  # what the checks threw is returned instead
    return list(dict.fromkeys(messages))


@frappe.whitelist()
def send_warnings(doctype: str, name: str) -> list[str]:
    """The save warnings of a document about to be sent, for the send confirmation; with them, where
    the e-Belge Notları the user edited differ from the document, and the orders without a date."""
    from trebelge.customer_order import missing_dates
    from trebelge.notes import differences

    if doctype not in ("Sales Invoice", "Delivery Note", "Purchase Invoice"):
        return []
    doc = frappe.get_doc(doctype, name)
    doc.check_permission("read")
    if doctype == "Purchase Invoice" and not doc.get("is_return"):
        return []
    found = warnings(doc) + differences(doc)
    return found if doctype == "Purchase Invoice" else found + missing_dates(doc)


@frappe.whitelist()
def log_sent_warnings(doctype: str, name: str, record: str, messages: list[str] | str) -> None:
    """The user sent the document despite the warnings: say so on the document and its sending record."""
    if isinstance(messages, str):
        messages = frappe.parse_json(messages)
    if not messages:
        return
    doc = frappe.get_doc(doctype, name)
    doc.check_permission("read")
    text = _("Uyarılara rağmen gönderildi ({0}):").format(frappe.session.user) + "<br>" + "<br>".join(
        frappe.utils.escape_html(m) for m in messages
    )
    doc.add_comment("Comment", text)
    if frappe.db.exists("TR GIB Giden e-Belge", record):
        frappe.get_doc("TR GIB Giden e-Belge", record).add_comment("Comment", text)


def _checks(doc):
    if doc.doctype == "Delivery Note":
        if not doc.is_return:
            yield lambda: check_profile(despatch_profile(doc), EIRSALIYE)
            yield lambda: printed_despatch_problem(doc)
            yield lambda: hks_problem(doc, despatch_profile(doc))
            yield lambda: receiver_hint(doc)
            yield lambda: transport_hint(doc)
        return
    if doc.doctype == "Stock Entry":
        yield lambda: transport_hint(doc)
        return
    from trebelge import date_order
    from trebelge.outgoing.sales_invoice import _exemptions, _invoice_type, _withholdings

    exemptions = _exemptions(doc, check=False)

    def invoice_checks():
        withholdings = _withholdings(doc)
        if doc.doctype != "Sales Invoice":
            check_exemptions(exemptions, _invoice_type(doc, exemptions, withholdings))
            return None
        profile = invoice_profile(doc)
        kind = EARSIV if profile == EARCHIVE_PROFILE else EFATURA
        invoice_type = final_type(doc, profile, _invoice_type(doc, exemptions, withholdings))
        check_profile(profile, kind, bool(doc.is_return), invoice_type)
        check_exemptions(exemptions, invoice_type, profile)
        from trebelge.outgoing import energy, hks, idis, medicine, special_base, technology, ytb

        found = [
            *ytb.problems(doc, profile, invoice_type, exemptions),
            *special_base.problems(doc, exemptions),
            *energy.problems(doc, invoice_type),
            *technology.problems(doc, invoice_type),
            *hks.problems(doc, profile, invoice_type),
            *idis.problems(doc, profile),
            *medicine.problems(doc, profile),
        ]
        return " ".join(found) or None

    yield invoice_checks
    yield lambda: withholding_hint(doc)
    yield lambda: export_hint(doc, exemptions)
    yield lambda: diib_hint(doc, exemptions)
    yield lambda: taxfree_hint(doc, exemptions)
    yield lambda: public_hint(doc)
    yield lambda: tax_direction_hint(doc)
    yield lambda: setup_hint(doc, exemptions)
    yield lambda: date_order.hint(doc)


def setup_hint(doc, exemptions) -> str | None:
    """Is the setup behind the exemption codes in place (tax category, ERPNext's template, its shape)?"""
    from trebelge.setup_checks import sales_problems

    return " ".join(sales_problems(doc, exemptions)) or None


def hks_problem(doc, profile: str) -> str | None:
    """HKSIRSALIYE (künye) and IDISIRSALIYE (shipment and label numbers) of a delivery note."""
    from trebelge.outgoing import hks, idis

    return " ".join([*hks.problems(doc, profile), *idis.problems(doc, profile)]) or None


def tax_direction_hint(doc) -> str | None:
    from trebelge.tax_direction import sales_hint

    return sales_hint(doc)


def export_hint(doc, exemptions) -> str | None:
    from trebelge.outgoing.export import EXPORT_CODE

    if doc.doctype != "Sales Invoice" or not any(e["code"] == EXPORT_CODE for e in exemptions.values()):
        return None
    profile = invoice_profile(doc)
    if profile != EXPORT_PROFILE:
        return _("Vergi Kategorisi mal ihracatı kodu ({0}) taşıyor ama senaryo {1}. İhracat faturasıysa e-Fatura Senaryosu'nu {2} seçin.").format(
            EXPORT_CODE, profile, EXPORT_PROFILE
        )
    return None


def diib_hint(doc, exemptions) -> str | None:
    """What a 702 (export-registered under a DİİB) sales document still lacks on its lines."""
    from trebelge.outgoing import export

    if not export.is_diib(exemptions):
        return None
    return " ".join(export.diib_problems(doc)) or None


def public_hint(doc) -> str | None:
    """What a KAMU invoice (IBAN, paying unit) or an invoice to SGK (its fields) still lacks."""
    from trebelge.outgoing import kamu, sgk

    if doc.doctype != "Sales Invoice":
        return None
    found = sgk.problems(doc)
    if profile_rule(invoice_profile(doc)).requires_iban:
        found = kamu.problems(doc) + found
    return " ".join(found) or None


def taxfree_hint(doc, exemptions) -> str | None:
    """A tax-free sale (code 501) on another scenario, or what a YOLCUBERABERFATURA still lacks."""
    from trebelge.outgoing import taxfree

    if doc.doctype != "Sales Invoice":
        return None
    profile = invoice_profile(doc)
    if profile == TAXFREE_PROFILE:
        found = taxfree.problems(doc, exemptions)
        if found and profile_of(doc.get(FIELD)) != TAXFREE_PROFILE:
            # Proposed from code 501: choosing it shows the Yolcu Beraberi section to fill.
            found.insert(0, _("Senaryo {0} önerildi; e-Fatura Senaryosu'nda seçince Yolcu Beraberi bölümü açılır.").format(TAXFREE_PROFILE))
        return " ".join(found) or None
    if any(e["code"] == TAXFREE_CODE for e in exemptions.values()):
        return _("Vergi Kategorisi yolcu beraberi eşya kodu ({0}) taşıyor ama senaryo {1}. Tax Free satışsa e-Fatura Senaryosu'nu {2} seçin.").format(
            TAXFREE_CODE, profile, TAXFREE_PROFILE
        )
    return None


def receiver_hint(dn) -> str | None:
    """The buyer is no e-İrsaliye user: GİB's virtual receiver gets the e-İrsaliye, the buyer does not.
    Said only when an integrator sends the company's e-İrsaliye."""
    from trebelge.sending import VIRTUAL_RECEIVER, despatch_email, despatch_receiver, sends

    if not sends(dn.company, "Delivery Note") or despatch_receiver(dn.customer) != VIRTUAL_RECEIVER:
        return None
    text = _("Müşteri e-İrsaliye kullanıcısı değil: e-İrsaliye GİB'in sanal alıcısına gider, müşteriye iletilmez.")
    email = despatch_email(dn)
    if email:
        return f"{text} " + _("GİB tamamladıktan sonra {0} adresine e-postalanacak.").format(email)
    return f"{text} " + _("Müşterinin e-posta adresi yok: çıktısını malla birlikte verin.")


# GİB's own messages (gib/schematron/UBL-TR_Common_Schematron.xml), relayed as they are.
GIB_POSTAL_CODE_MESSAGE = (
    "Hatalı Posta Kodu :'{0}' DespatchAdvice boş değer içermeyen geçerli bir "
    "cac:Shipment/cac:Delivery/cac:DeliveryAddress/cbc:PostalZone elemanı içermelidir."
)
GIB_WITHHOLDING_MESSAGE = (
    "Geçersiz cac:TaxCategory/cac:TaxScheme/cbc:TaxTypeCode elemanı : '{0}'. Geçerli değerler için kod listesine bakınız."
)
POSTAL_CODE = re.compile(r"^(0[1-9]|[1-7][0-9]|8[01])[0-9]{3}$")  # GİB's pattern (DespatchAddressCheck)


def transport_hint(doc) -> str | None:
    """A Delivery Note or Stock Entry that goes as an e-İrsaliye: the postal code of its delivery address,
    and plates that are not Turkish (they are written as foreign ones; GİB cannot tell a mistyped one)."""
    from trebelge.outgoing.delivery_note import TURKISH_PLATE, plain_plate
    from trebelge.outgoing.sales_invoice import _address_values
    from trebelge.submit_check import is_sent_here

    if not is_sent_here(doc):
        return None
    found = []
    address = doc.get("target_warehouse_address") if doc.doctype == "Stock Entry" else doc.get("shipping_address_name") or doc.get("customer_address")
    if address:
        code = str(_address_values(address).get("postalzone") or "")
        if not POSTAL_CODE.match(code):
            found.append(_("Teslimat adresi {0}: {1}").format(address, GIB_POSTAL_CODE_MESSAGE.format(code)))
    for field, label in (("vehicle_no", _("Araç Plakası")), ("gib_trailer_plate", _("Dorse Plakası"))):
        plate = plain_plate(doc.get(field))
        if plate and not TURKISH_PLATE.match(plate):
            found.append(_("{0} {1} Türk plakası biçiminde değil, yabancı plaka olarak yazılır. Türk plakasıysa düzeltin.").format(label, plate))
    return " ".join(found) or None


def withholding_hint(doc) -> str | None:
    """Withholding codes GİB lists with a percentage but refuses, as its code list lacks them (650)."""
    from trebelge.codelists import gib_code_lists
    from trebelge.outgoing.sales_invoice import _withholdings

    codes = {str(row["code"]) for row in _withholdings(doc).values()}
    refused = codes - set(gib_code_lists().get("WithholdingTaxType", [])) if codes else ()
    return " ".join(GIB_WITHHOLDING_MESSAGE.format(code) for code in sorted(refused)) or None


def printed_despatch_problem(dn) -> str | None:
    if dn.get("eirsaliye_type") == PRINTED_DESPATCH_TYPE and not (dn.get("printed_despatch_no") and dn.get("printed_despatch_date")):
        return _("Matbudan e-İrsaliyede matbu irsaliyenin numarası ve tarihi girilmeli.")
    return None


# Converting the former Ticari / Temel values (background work, after the update) -----------------


def convert_legacy_values(cursor: str | None = None) -> None:
    """Ticari / Temel -> TICARIFATURA / TEMELFATURA wherever the scenario is stored, and IHRACAT on the
    invoices not sent yet that carry code 301 (quick: in one go)."""
    for doctype in ("Sales Invoice", "Customer", "Party Account", "TR GIB eBelge Series"):  # where it is stored
        if not frappe.db.has_column(doctype, FIELD):
            continue
        table = frappe.qb.DocType(doctype)
        for old, new in LEGACY.items():
            frappe.qb.update(table).set(table[FIELD], new).where(table[FIELD] == old).run()
    # Until now code 301 sent an invoice as IHRACAT whatever its scenario said: invoices not sent yet
    # keep that, as their chosen scenario.
    from trebelge.bindings import BINDING
    from trebelge.outgoing.export import EXPORT_CODE

    categories = frappe.get_all(
        BINDING,
        filters={"parenttype": EXEMPTION_DOCTYPE, "parent": EXPORT_CODE, "reference_doctype": "Tax Category"},
        pluck="reference_name",
    )
    if categories:
        invoice = frappe.qb.DocType("Sales Invoice")
        (
            frappe.qb.update(invoice)
            .set(invoice[FIELD], EXPORT_PROFILE)
            .where(invoice.tax_category.isin(categories))
            .where(invoice.docstatus < 2)
            .where(invoice.is_return == 0)
            .where((invoice.ebelge_ettn.isnull()) | (invoice.ebelge_ettn == ""))
            .run()
        )
