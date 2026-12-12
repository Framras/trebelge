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
company, else the e-Belge series', else TICARIFATURA (e-İrsaliye: TEMELIRSALIYE); a line with the goods
export code 301 proposes IHRACAT. A customer not registered for e-Fatura gets e-Arşiv (EARSIVFATURA, its
only scenario), unless the scenario goes to GİB's fixed receiver (IHRACAT, YOLCUBERABERFATURA: the
Ministry of Trade). A return keeps the chosen
scenario when GİB allows returns in it, else TEMELFATURA.
"""

from __future__ import annotations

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
SUPPORTED_PROFILES = frozenset({"TICARIFATURA", "TEMELFATURA", "IHRACAT", "YOLCUBERABERFATURA", "KAMU", "YATIRIMTESVIK", "ENERJI", "HKS", "ILAC_TIBBICIHAZ", "IDIS", "EARSIVFATURA",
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
    """The scenario chosen for ``doc``: its own, else (e-Fatura) IHRACAT when a line carries the goods
    export code 301, YOLCUBERABERFATURA when one carries the tax-free code 501, YATIRIMTESVIK when it
    has an investment incentive certificate (YTB No; on e-Arşiv the YTB invoice types), the scenario of
    the type chosen on it (e-Belge Fatura Tipi: SARJ → ENERJI, TEKNOLOJIDESTEK → e-Arşiv), else the customer's, the
    customer group's for the company, the one the receiver's guide wants (SGK: TEMELFATURA), else the
    e-Belge series'."""
    from trebelge.outgoing.preview import _group_scenario, _series_scenario

    own = profile_of(doc.get(field))
    if own:
        return own
    if field == FIELD and _has_export_lines(doc):  # goods export: proposed, the user may change it
        return EXPORT_PROFILE
    if field == FIELD and _has_lines_of(doc, TAXFREE_CODE):  # tax-free sale to a tourist: proposed likewise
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


def _templates_of(code: str) -> list[str]:
    """Item Tax Templates bound to the exemption ``code``."""
    from trebelge.bindings import BINDING, TABLE

    return frappe.get_all(
        BINDING,
        filters={"parenttype": EXEMPTION_DOCTYPE, "parentfield": TABLE, "parent": code, "reference_doctype": "Item Tax Template"},
        pluck="reference_name",
    )


def _export_templates() -> list[str]:
    """Item Tax Templates bound to the goods export code (301)."""
    from trebelge.outgoing.export import EXPORT_CODE

    return _templates_of(EXPORT_CODE)


def _line_templates(doc) -> set[str]:
    return {item.get("item_tax_template") for item in doc.get("items") or [] if item.get("item_tax_template")}


def _has_lines_of(doc, code: str) -> bool:
    templates = _line_templates(doc)
    return bool(templates and templates & set(_templates_of(code)))


def _has_export_lines(doc) -> bool:
    templates = _line_templates(doc)
    return bool(templates and templates & set(_export_templates()))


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
    """validate on Sales Invoice, Sales Order and Delivery Note: say now what would stop the
    e-Belge later. Nothing is blocked here; the user decides and corrects."""
    if doc.docstatus != 0 or doc.get("ebelge_closed") or not doc.get("customer"):
        return
    messages = warnings(doc)
    if messages:
        frappe.msgprint(
            "<br>".join(frappe.utils.escape_html(m) for m in dict.fromkeys(messages)),
            title=_("e-Belge Uyarısı"),
            indicator="orange",
        )


def warnings(doc) -> list[str]:
    """What the save warnings say about the document, each once."""
    messages = []
    log = frappe.local.message_log
    shown = len(log)
    for check in _checks(doc):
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
    """The save warnings of a document about to be sent, for the send confirmation."""
    if doctype not in ("Sales Invoice", "Delivery Note", "Purchase Invoice"):
        return []
    doc = frappe.get_doc(doctype, name)
    doc.check_permission("read")
    if doctype == "Purchase Invoice" and not doc.get("is_return"):
        return []
    return warnings(doc)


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
        return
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
    yield lambda: export_hint(doc, exemptions)
    yield lambda: diib_hint(doc, exemptions)
    yield lambda: taxfree_hint(doc, exemptions)
    yield lambda: public_hint(doc)
    yield lambda: mixed_hint(doc, exemptions)
    yield lambda: diib_mixed_hint(doc, exemptions)
    yield lambda: tax_direction_hint(doc)
    yield lambda: setup_hint(doc, exemptions)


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
        return _("Kalemlerde mal ihracatı kodu ({0}) var ama senaryo {1}. İhracat faturasıysa e-Fatura Senaryosu'nu {2} seçin.").format(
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
            # Proposed from the 501 lines: choosing it shows the Yolcu Beraberi section to fill.
            found.insert(0, _("Senaryo {0} önerildi; e-Fatura Senaryosu'nda seçince Yolcu Beraberi bölümü açılır.").format(TAXFREE_PROFILE))
        return " ".join(found) or None
    if any(e["code"] == TAXFREE_CODE for e in exemptions.values()):
        return _("Kalemlerde yolcu beraberi eşya kodu ({0}) var ama senaryo {1}. Tax Free satışsa e-Fatura Senaryosu'nu {2} seçin.").format(
            TAXFREE_CODE, profile, TAXFREE_PROFILE
        )
    return None


def mixed_hint(doc, exemptions) -> str | None:
    rules = exemption_rules(e["code"] for e in exemptions.values())
    exempt = [name for name, e in exemptions.items() if (rules.get(e["code"]) or {}).get("invoicetypecode")]
    if exempt and len(exempt) != len(doc.get("items") or []):
        return _(
            "Bu faturada istisnalı ve vergili kalemler birlikte var. GİB'de fatura tipi tek olur ({0}); vergili kalemler "
            "bu tipte normal KDV ile yazılır. Doğruysa devam edin, değilse faturayı ayırın."
        ).format(rules[exemptions[exempt[0]]["code"]].invoicetypecode)
    return None


def diib_mixed_hint(doc, exemptions) -> str | None:
    """702 (DİİB / geçici kabul) lines next to any other line: KDV Genel Uygulama Tebliği II/A-9.5
    wants separate invoices for the deliveries under the deferral and those outside it. A warning:
    the user decides."""
    from trebelge.outgoing.export import DIIB_CODE

    rows = doc.get("items") or []
    diib = [row for row in rows if (exemptions.get(row.name) or {}).get("code") == DIIB_CODE]
    others = [row for row in rows if row not in diib]
    if not diib or not others:
        return None
    return _(
        "Kalem {0} {1} kodlu (DİİB / geçici kabul), kalem {2} değil. KDV Genel Uygulama Tebliği (II/A-9.5): "
        "tecil-terkin kapsamına giren ve girmeyen teslimler için ayrı ayrı fatura düzenlenir. Doğruysa devam edin, "
        "değilse faturayı ayırın."
    ).format(", ".join(str(row.idx) for row in diib), DIIB_CODE, ", ".join(str(row.idx) for row in others))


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
    templates = _export_templates()
    if templates:
        item = frappe.qb.DocType("Sales Invoice Item")
        invoice = frappe.qb.DocType("Sales Invoice")
        names = (
            frappe.qb.from_(invoice)
            .join(item)
            .on(item.parent == invoice.name)
            .select(invoice.name)
            .distinct()
            .where(item.item_tax_template.isin(templates))
            .where(invoice.docstatus < 2)
            .where(invoice.is_return == 0)
            .where((invoice.ebelge_ettn.isnull()) | (invoice.ebelge_ettn == ""))
            .run(pluck=True)
        )
        if names:
            frappe.qb.update(invoice).set(invoice[FIELD], EXPORT_PROFILE).where(invoice.name.isin(names)).run()
