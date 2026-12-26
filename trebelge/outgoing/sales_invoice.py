# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Sales Invoice -> UBL TR Invoice records (outgoing e-Fatura / e-Arşiv).

Scope: SATIS, IADE, IHRACKAYITLI, ISTISNA and TEVKIFAT invoices with KDV (tax type 0015). The rate of each line
comes from ERPNext's item-wise tax details, so it may come from an Item Tax Template while the
tax row itself has rate 0; a KDV row may be "On Net Total" or "Actual". Export (IHRACAT) is
handled in ``export``; other taxes are refused with a clear message.

The GİB exemption code of a line is the one its Item Tax Template is bound to (GİB Kod Listeleri →
İstisna → ERPNext Kayıtları); the
code's family sets the invoice type. Export-registered sales (ihraç kayıtlı, code 701): KDV is
calculated but not collected, so the template adds the KDV and takes it back on a deferral
account (+rate and -rate); the e-invoice shows the calculated KDV with the code, and the payable
amount without it. Exemptions (istisna): the line's KDV is 0 % and carries the code; an
invoice whose lines all carry ISTISNA codes is an ISTISNA invoice. Code 351 ("KDV - İstisna
Olmayan Diğer") marks a 0 % line on an ordinary SATIS invoice. A line whose KDV comes out 0
without any code (goods given free, at price 0, under an ordinary rate) gets 351 too: GİB
requires a reason on every KDV of amount 0.

Withholding (tevkifat): the Item Tax Template carries the GİB withholding code and percentage
("GİB Tevkifat Kodu", e.g. 603-70) and, next to the KDV row, a row that takes the withheld part
off at minus (KDV rate x percentage), e.g. +20 % and -14 %. The invoice is TEVKIFAT: the KDV is
shown in full, the withheld part in WithholdingTaxTotal, the payable amount without it.

Mapping follows GİB's TICARIFATURA sample (UBL-TR 1.2.1):
- line: Price = price list rate; AllowanceCharge = line discount plus the share of the document
  discount ERPNext spread onto the line; LineExtensionAmount = net amount;
- header: LineExtensionAmount = gross (price x quantity), AllowanceTotalAmount = all line
  discounts, TaxExclusiveAmount = net total, TaxInclusiveAmount = grand total.

Line KDV is in the document currency. ERPNext keeps item-wise tax in company currency, so for
other currencies it is net amount x rate, rounded; the kuruş difference to the header tax goes
to the largest line, so the lines always add up to the header.

A KDV row entered as an amount ("Actual") is written as ERPNext booked it: ERPNext spreads the
amount over the lines by net amount, each line keeps its share, and its percentage is the share
over the line's net amount (e.g. 10 for 1988.75 on 19887.50). GİB does not tie a line's KDV
amount to its percentage, so nothing ERPNext allows is refused here.

The invoice number and profile come from the caller (the integrator app), so trebelge stays
integrator-independent. Records without child tables are reused when an identical one exists,
as the reader does; records with child tables are always new.
"""

from __future__ import annotations

import re
import uuid
from collections import defaultdict

import frappe
from frappe import _
from frappe.model import no_value_fields, table_fields
from frappe.model.document import Document
from pypika.terms import ExistsCriterion
from frappe.utils import cint, flt, get_time

from trebelge.bindings import code_for, codes_for
from trebelge.closed import closed_names, refuse_closed
from trebelge.codelists import is_usable, validate_for_production
from trebelge.iban import clean_iban
from trebelge.notes import ebelge_notes
from trebelge import scenarios
from trebelge.outgoing import energy, export, hks, idis, kamu, medicine, sgk, special_base, tax_types, taxfree, technology, ytb
from trebelge.outgoing.order_lines import is_repeated_remark, latest_delivery_dates, order_line_references, order_on_top
from trebelge.party import supplier_address
from trebelge.precision import amount_precision, smallest_fraction, unit_precision

UBL_VERSION = "2.1"
CUSTOMIZATION_ID = "TR1.2"
KDV = "0015"
# GİB invoice number: 3 characters, 4-digit year, 9-digit sequence.
INVOICE_ID = re.compile(r"^[A-Z0-9]{3}\d{4}\d{9}$")
# IADE is not allowed on TICARIFATURA (GİB schematron).
RETURN_PROFILES = ("TEMELFATURA", "EARSIVFATURA")
# The rate comes from the item-wise tax details (Item Tax Template or the row's own rate).
TAX_CHARGE_TYPES = ("On Net Total", "Actual")
# GİB's identities for unnamed buyers: a Turkish person whose TCKN is not known, a foreign buyer.
UNNAMED_TAX_IDS = ("11111111111", "2222222222")
EXPORT_REGISTERED = "IHRACKAYITLI"
EXEMPT = "ISTISNA"
WITHHOLDING = "TEVKIFAT"
# A return of a withholding invoice: each line shows the original KDV rate but only the KDV collected
# (KDV - withheld) and no WithholdingTaxTotal, as the purchase return writes it (purchase_return).
WITHHOLDING_RETURN = "TEVKIFATIADE"
# Codes not bound to an invoice type that may mark a 0 % line on a SATIS invoice: KDV (351), ÖTV (151)
# "İstisna Olmayan Diğer".
UNBOUND_ZERO_RATE_CODES = {"351", "151"}
ACTUAL = "Actual"
# GİB's "KDV - İstisna Olmayan Diğer": the reason for a KDV of amount 0 that is not an exemption.
NOT_EXEMPT_CODE = "351"


def row_rate(row: Document, tax: Document, item: Document) -> float:
    """KDV percentage of an item-wise tax row; for an "Actual" row, the line's share over its net
    amount (both in company currency), since ERPNext stores no rate for typed amounts."""
    if tax.charge_type != ACTUAL:
        return flt(row.rate)
    base = flt(item.base_net_amount)
    if not base:
        return 0.0
    percent = flt(row.amount) / base * 100
    return float(round(percent)) if abs(percent - round(percent)) < 0.005 else flt(percent, 2)


def sent_despatches(si: Document) -> list[tuple[str, object]]:
    """(number, date) of the e-İrsaliye of the invoice's Delivery Notes, from their İrsaliye No.

    A Delivery Note without a GİB number (paper despatch, or none needed) is not referenced; one
    whose e-İrsaliye is not sent yet stops the invoice, which must name it. Apps that send
    e-İrsaliye name their sending records (fields delivery_note, status) in the hook
    ``trebelge_despatch_records``.
    """
    from trebelge.portal import NUMBER_FIELDS

    delivery_notes = sorted({item.delivery_note for item in si.items if item.delivery_note})
    number_field = NUMBER_FIELDS["Delivery Note"]
    if not delivery_notes or not frappe.get_meta("Delivery Note").has_field(number_field):
        return []
    unsent = set()
    for doctype in frappe.get_hooks("trebelge_despatch_records"):
        filters = {"delivery_note": ["in", delivery_notes], "status": ["in", ("Kuyrukta", "Hata")]}
        unsent.update(frappe.get_all(doctype, filters=filters, pluck="delivery_note"))
    unsent -= closed_names("Delivery Note", sorted(unsent))  # sent elsewhere, or no e-İrsaliye
    if unsent:
        frappe.throw(
            _("Faturadaki irsaliyelerin e-İrsaliyesi henüz gönderilmedi: {0}.").format(", ".join(sorted(unsent))),
            title=_("e-İrsaliye"),
        )
    rows = frappe.get_all(
        "Delivery Note",
        filters={"name": ["in", delivery_notes]},
        fields=[number_field, "posting_date"],
        order_by="name",
    )
    return [
        (row[number_field].strip(), row.posting_date) for row in rows if INVOICE_ID.match((row[number_field] or "").strip())
    ]


def despatch_line_references(si: Document, numbers: set[str]) -> dict[str, str]:
    """Invoice row -> UBL TR LineReference of the e-İrsaliye line it bills: the line of its Delivery
    Note row (our e-İrsaliye numbers its lines by the row's No) on the e-İrsaliye named ``numbers``
    (the invoice's DespatchDocumentReference), with that e-İrsaliye's number and date."""
    from trebelge.portal import NUMBER_FIELDS

    rows = {item.name: item.dn_detail for item in si.items if item.get("dn_detail") and item.get("delivery_note")}
    number_field = NUMBER_FIELDS["Delivery Note"]
    if not rows or not numbers or not frappe.get_meta("Delivery Note").has_field(number_field):
        return {}
    dn_rows = {row.name: row for row in frappe.get_all("Delivery Note Item", filters={"name": ["in", list(rows.values())]}, fields=["name", "parent", "idx"])}
    notes = {
        row.name: row
        for row in frappe.get_all(
            "Delivery Note", filters={"name": ["in", list({row.parent for row in dn_rows.values()})]}, fields=["name", number_field, "posting_date"]
        )
    }
    found = {}
    for item_name, dn_detail in rows.items():
        dn_row = dn_rows.get(dn_detail)
        note = notes.get(dn_row.parent) if dn_row else None
        number = ((note or {}).get(number_field) or "").strip()
        if number not in numbers:
            continue
        document = _record("UBL TR DocumentReference", {"id": number, "issuedate": str(note.posting_date)})
        found[item_name] = _record("UBL TR LineReference", {"lineid": str(dn_row.idx), "documentreference": document})
    return found


def make_ubl_invoice(
    sales_invoice: str,
    invoice_id: str,
    profile_id: str,
    original_invoice_id: str | None = None,
    despatch_references: list[tuple[str, object]] | None = None,
    ettn: str | None = None,
) -> str:
    """Create the UBL TR Invoice for a submitted Sales Invoice and return its name (UUID).

    ``original_invoice_id``: GİB number of the invoice a return is against; required for returns.
    ``despatch_references``: (number, date) of the e-İrsaliye the goods went with; those of the
    invoice's Delivery Notes (``sent_despatches``) unless the caller gives them.
    ``ettn``: the UUID to use, when an invoice the integrator already holds is sent again (it
    must keep its number and ETTN); a new one otherwise.
    """
    si: Document = frappe.get_doc("Sales Invoice", sales_invoice)
    refuse_closed(si)
    exemptions = _exemptions(si)
    withholdings = _withholdings(si)
    sent_type = _check(si, invoice_id, profile_id, original_invoice_id, exemptions, withholdings)
    invoice_type = ytb.base_type(sent_type)  # YTBSATIS is built as SATIS, …
    si.flags.ebelge_ytb = ytb.applies(si, profile_id)  # read by every line (_item)
    si.flags.ebelge_sent_type = sent_type  # likewise (charging unit, device, künye)
    si.flags.ebelge_profile = profile_id
    if invoice_type == WITHHOLDING_RETURN:
        from trebelge.outgoing.purchase_return import _collected_only

        line_taxes = _line_taxes(si, exemptions)
        _collected_only(si, line_taxes, withholdings)
    else:
        line_taxes = _line_taxes(si, exemptions, withholdings)
    ytb.forgo(si, line_taxes, exemptions, amount_precision(si.currency))  # 308 / 339: the forgone KDV
    special_base.apply(si, line_taxes, exemptions, amount_precision(si.currency))  # 801-812: KDV on the special base
    is_export = profile_id == export.EXPORT_PROFILE
    is_taxfree = profile_id == taxfree.PROFILE
    is_diib = export.is_diib(exemptions)
    gtip = export.gtip_codes(si) if is_export or is_diib else {}
    si.flags.ebelge_gtip_in_delivery = bool(gtip)  # read by every line (_item): GTİP is in its Delivery

    currency = _currency_code(si.currency)
    precision = amount_precision(si.currency)
    si.flags.ebelge_currency_code = currency  # read by every line (_invoice_line)
    invoice = frappe.get_doc(
        {
            "doctype": "UBL TR Invoice",
            "uuid": ettn or str(uuid.uuid4()).upper(),
            "ublversionid": UBL_VERSION,
            "customizationid": CUSTOMIZATION_ID,
            "profileid": profile_id,
            "id": invoice_id,
            "copyindicator": "false",
            "issuedate": si.posting_date,
            "issuetime": get_time(si.posting_time).strftime("%H:%M:%S"),
            "invoicetypecode": sent_type,
            "documentcurrencycode": currency,
            "linecountnumeric": len(si.items),
            "accountingsupplierparty": _supplier_party(si, idis.supplier_identifications(si, profile_id)),
            # IHRACAT and YOLCUBERABERFATURA go to the Ministry of Trade; the buyer is named apart.
            "accountingcustomerparty": export.gtb_party()
            if is_export or is_taxfree
            else _customer_party(si, identifications=energy.identifications(si, sent_type)),
            "buyercustomerparty": export.buyer_party(si)
            if is_export
            else taxfree.buyer_party(si)
            if is_taxfree
            else kamu.buyer_party(si)
            if profile_id == kamu.PROFILE
            else None,
            "taxrepresentativeparty": taxfree.representative_party(si) if is_taxfree else None,
            "note": [{"note": n} for n in ebelge_notes(si, _notes(si, line_taxes))],
        }
    )
    target = _currency_code(company_currency(si))
    if currency != target:
        invoice.update(
            {
                "pricingsourcecurrencycode": currency,
                "pricingtargetcurrencycode": target,
                "pricingcalculationrate": si.conversion_rate,
                "pricingcurrencydate": si.posting_date,
            }
        )
    top_order = order_on_top(si)
    if top_order:
        invoice.orderreference = _insert("UBL TR OrderReference", top_order)
    add_sending_type(invoice, si, profile_id)
    sgk.add_fields(invoice, si)
    energy.add_fields(invoice, si, sent_type)
    if is_diib:
        export.add_counter_permits(invoice, si)
    if not (invoice.get("startdate") or invoice.get("enddate")) and si.get("from_date") and si.get("to_date"):
        # The period the invoice covers (ERPNext: From Date / To Date, e.g. a subscription's).
        invoice.startdate, invoice.enddate = si.from_date, si.to_date
    if si.flags.ebelge_ytb and (si.get("ytb_no") or "").strip():
        invoice.append("contractdocumentreference", {"documentreference": ytb.contract_reference(si)})
    # Export lines carry the delivery address themselves.
    delivery_address = None if is_export else _delivery_address(si)
    if delivery_address:
        invoice.append("delivery", {"delivery": _insert("UBL TR Delivery", {"deliveryaddress": delivery_address})})
    means_list = _payment_means(si)
    if scenarios.profile_rule(profile_id).requires_iban:
        means_list = kamu.with_iban(si, means_list)  # KAMU: a TR IBAN, rule 536
    for means in means_list:
        invoice.append("paymentmeans", {"paymentmeans": means})
    terms = _payment_terms(si)
    if terms:
        invoice.paymentterms = _record("UBL TR PaymentTerms", terms)
    if si.is_return:
        invoice.append("billingreference", {"billingreference": _return_reference(si, original_invoice_id)})
    if despatch_references is None:
        despatch_references = sent_despatches(si)
    for number, issue_date in despatch_references:
        invoice.append(
            "despatchdocumentreference",
            {"documentreference": _insert("UBL TR DocumentReference", {"id": number, "issuedate": str(issue_date)})},
        )

    order_lines = order_line_references(si)
    despatch_lines = despatch_line_references(si, {number for number, _date in despatch_references})
    delivery_dates = {} if si.is_return else _line_delivery_dates(si)
    line_total = 0.0
    for item in si.items:
        dates = delivery_dates.get(item.name)
        delivery = None
        if is_export:
            delivery = export.line_delivery(si, item, gtip[item.item_code], dates)
        elif is_diib:
            delivery = export.diib_line_delivery(si, item, gtip[item.item_code], dates)
        elif dates:
            delivery = _insert("UBL TR Delivery", dates)
        line, amount = _invoice_line(
            si, item, line_taxes[item.name], delivery, order_lines.get(item.name), despatch_lines.get(item.name)
        )
        line_total += amount
        invoice.append(
            "invoicelinesummary",
            {
                "itemname": item.item_name,
                "invoiced": f"{abs(item.qty)} {_unit_code(item)}",
                "price": f"{_price(item, precision)[0]} {currency}",
                "lineextension": f"{abs(flt(item.amount, precision))} {currency}",
                "invoiceline": line,
            },
        )

    invoice.append("taxtotal", {"taxtotal": _tax_total(si, line_taxes)})
    payable = si.rounded_total or si.grand_total
    tax_inclusive = si.grand_total
    if invoice_type == WITHHOLDING:
        invoice.append("withholdingtaxtotal", {"taxtotal": _withholding_total(si, line_taxes)})
        # The withheld KDV is paid by the buyer to the tax office: grand total = net + KDV - withheld.
        tax_inclusive = flt(si.net_total, precision) + sum(t["tax"] for taxes in line_taxes.values() for t in taxes if not t.get("forgone"))
    if deferred_tax(invoice_type, exemptions):
        # The KDV is shown but not collected (also on its return): the payable amount (grand total) excludes it.
        tax_inclusive = flt(si.net_total, precision) + sum(t["tax"] for taxes in line_taxes.values() for t in taxes if not t.get("forgone"))
    document_discount = add_document_discount(invoice, si, line_total, currency)
    for field, value in (
        ("lineextensionamount", line_total),
        ("allowancetotalamount", document_discount),
        ("taxexclusiveamount", si.net_total),
        ("taxinclusiveamount", tax_inclusive),
        ("payableroundingamount", si.rounding_adjustment),
        ("payableamount", payable),
    ):
        invoice.set(field, abs(flt(value, precision)))
        invoice.set(f"{field}currencyid", currency)
    invoice.insert(ignore_permissions=True)
    return invoice.name


# Checks ------------------------------------------------------------------------------------


def deferred_tax(invoice_type: str, exemptions: dict[str, dict]) -> bool:
    """Is the tax calculated but not collected (ihraç kayıtlı): an IHRACKAYITLI invoice, or its return
    (IADE) whose coded lines are all export-registered?"""
    if invoice_type == EXPORT_REGISTERED:
        return True
    return (
        invoice_type == "IADE"
        and bool(exemptions)
        and all(e.get("family") == EXPORT_REGISTERED for e in exemptions.values())
    )


def _check(
    si: Document,
    invoice_id: str,
    profile_id: str,
    original_invoice_id: str | None,
    exemptions: dict[str, dict],
    withholdings: dict[str, dict],
) -> str:
    """Refuse what cannot be sent; return the GİB invoice type."""
    if si.docstatus != 1:
        frappe.throw(_("{0} onaylanmamış; e-belgesi oluşturulamaz.").format(si.name))
    validate_for_production("ProfileID", profile_id)
    if not INVOICE_ID.match(invoice_id or "") or invoice_id[3:7] != str(si.posting_date)[:4]:
        frappe.throw(
            _("Fatura numarası {0} geçersiz: 3 karakter, fatura yılı ve 9 haneli sıra olmalı.").format(
                invoice_id
            )
        )
    if si.is_return and not INVOICE_ID.match(original_invoice_id or ""):
        frappe.throw(
            _("İade edilen {0} faturasının e-belge numarası verilmeli.").format(si.return_against)
        )
    invoice_type = _invoice_type(si, exemptions, withholdings)
    sent_type = scenarios.final_type(si, profile_id, invoice_type)
    kind = scenarios.EARSIV if profile_id == scenarios.EARCHIVE_PROFILE else scenarios.EFATURA
    scenarios.check_profile(profile_id, kind, bool(si.is_return), sent_type)
    scenarios.check_exemptions(exemptions, sent_type, profile_id)
    if profile_id == export.EXPORT_PROFILE:
        export.check(si, exemptions)
    if profile_id == taxfree.PROFILE:
        taxfree.check(si, exemptions)
    if scenarios.profile_rule(profile_id).requires_iban:
        kamu.check(si)
    sgk.check(si, invoice_type)
    if export.is_diib(exemptions):
        export.check_diib(si)
    if not si.taxes:
        frappe.throw(
            _(
                "{0} faturasında KDV satırı yok. KDV'siz (istisna) satışta %0 KDV'li bir kalem vergi şablonu "
                "ve GİB muafiyet koduna bağlı bir Vergi Kategorisi kullanın."
            ).format(si.name)
        )
    types = tax_types.row_types(si)
    tax_types.check_codes(types)
    rates = defaultdict(set)
    item_rates: dict[str, float] = defaultdict(float)  # every tax: ihraç kayıtlı takes all back
    item_rate_sets: dict[str, set] = defaultdict(set)  # KDV
    other_rates: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))  # ÖTV, Konaklama Vergisi, …
    items = {item.name: item for item in si.items}
    taxes = {tax.name: tax for tax in si.taxes}
    for row in si.get("item_wise_tax_details") or []:
        item, tax = items.get(row.item_row), taxes.get(row.tax_row)
        rate = row_rate(row, tax, item) if item and tax else flt(row.rate)
        rates[row.tax_row].add(rate)
        item_rates[row.item_row] += rate
        if types.get(row.tax_row, KDV) == KDV:
            item_rate_sets[row.item_row].add(rate)
        else:
            other_rates[row.item_row][types[row.tax_row]].add(rate)
    for tax in si.taxes:
        label = tax.description or tax.account_head
        allowed = TAX_CHARGE_TYPES + ((tax_types.PREVIOUS_ROW_TOTAL,) if types[tax.name] == KDV else ())
        if tax.charge_type not in allowed:
            frappe.throw(
                _(
                    "Satır {0} ({1}): vergi net toplam üzerinden ya da tutar olarak girilmeli (KDV ayrıca "
                    "önceki satır toplamı üzerinden, ör. ÖTV'nin üstüne). Hesabın GİB vergi tipi: {2}."
                ).format(tax.idx, label, types[tax.name])
            )
        negative = [rate < 0 for rate in rates[tax.name]]
        if any(negative) and (
            not (deferred_tax(invoice_type, exemptions) or invoice_type in (WITHHOLDING, WITHHOLDING_RETURN))
            or not all(negative)
        ):
            frappe.throw(
                _(
                    "Satır {0} ({1}): eksi oranlı KDV yalnız ihraç kayıtlı satışta (701–704 koduna bağlı "
                    "Vergi Kategorisi) ya da tevkifatta (GİB tevkifat kodu) kullanılabilir."
                ).format(tax.idx, label)
            )
        if not rates[tax.name]:
            frappe.throw(_("Satır {0} ({1}): kalem bazında KDV bilgisi yok.").format(tax.idx, label))
    if invoice_type in (WITHHOLDING, WITHHOLDING_RETURN):
        _check_withholding_rates(si, withholdings)
    charged = {code for code, rule in scenarios.exemption_rules(e.get("code") for e in exemptions.values()).items() if rule.tax_charged}
    for item in si.items:
        exemption = exemptions.get(item.name) or {}
        code = exemption.get("code")
        on_kdv = KDV in exemption.get("types", {KDV})
        other = _other_tax_problem(item, exemption, other_rates.get(item.name, {}))
        if other:
            frappe.throw(other)
        if code in charged:
            problem = tax_charged_problem(item.idx, code, item_rate_sets.get(item.name, set()))
            if problem:
                frappe.throw(problem)
            continue
        # A code for another tax (ÖTV, Konaklama Vergisi) leaves the line's KDV as without a code.
        zero_rate_code = bool(code) and on_kdv and (
            exemption["family"] in (EXEMPT, special_base.INVOICE_TYPE) or code in UNBOUND_ZERO_RATE_CODES
        )
        line_rates = item_rate_sets.get(item.name, set())
        # 351 (not an exemption) is for the category's 0 % lines only; the others are ordinary lines.
        if zero_rate_code and line_rates != {0.0} and code not in UNBOUND_ZERO_RATE_CODES:
            frappe.throw(
                _("Kalem {0}: Vergi Kategorisi muafiyet kodu {1} taşıyor; kalemin KDV oranı %0 olmalı.").format(item.idx, code)
            )
        if 0.0 in line_rates and not zero_rate_code:
            frappe.throw(
                _(
                    "Kalem {0}: KDV %0 ama faturanın Vergi Kategorisi bir GİB muafiyet koduna bağlı değil "
                    "(GİB Kod Listeleri → İstisna: istisna kodu ya da istisna değilse 351)."
                ).format(item.idx)
            )
    if deferred_tax(invoice_type, exemptions):
        collected = [name for name, rate in item_rates.items() if abs(rate) > 0.000001]
        if collected:
            frappe.throw(
                _(
                    "İhraç kayıtlı satışta KDV hesaplanır ama tahsil edilmez: kalem vergi şablonu KDV'yi "
                    "tecil hesabına eksi oranla geri almalı (satır {0})."
                ).format(", ".join(str(item.idx) for item in si.items if item.name in collected))
            )
    special_base.check(si, exemptions)
    energy.check(si, sent_type)
    technology.check(si, sent_type)
    medicine.check(si, profile_id)
    ytb.check(si, profile_id, sent_type, exemptions, item_rate_sets)
    return sent_type


def _exemptions(si: Document, check: bool = True) -> dict[str, dict]:
    """Item row -> {"code", "name", "family", "types"} from the exemption code the document's Tax Category
    is bound to (GİB Kod Listeleri → İstisna → ERPNext Kayıtları): every line has the same one. "types":
    the GİB tax types the code is for (its Vergi: KDV, ÖTV, Konaklama Vergisi). ``check``: refuse a
    closed code."""
    code = code_for("UBL TR TaxExemptionReasonCode", "Tax Category", si.get("tax_category")) or _returned_code(si)
    if not code:
        return {}
    if check:
        validate_for_production("TaxExemptionReasonCode", code)
    detail = frappe.db.get_value(
        "UBL TR TaxExemptionReasonCode", code, ["taxexemptionreasoncodename", "invoicetypecode", "tax_type"], as_dict=True
    )
    exemption = {
        "code": code,
        "name": detail.taxexemptionreasoncodename,
        "family": detail.invoicetypecode,
        "types": tax_types.codes_of(detail.tax_type),
    }
    return {item.name: dict(exemption) for item in si.items}


def _returned_code(doc: Document) -> str | None:
    """A return under a return category of its own, whose lines still take the KDV back: the
    export-registered code (701-704) of the invoice it returns (GİB rule 324)."""
    if not (doc.get("is_return") and doc.get("return_against")):
        return None
    if not any(flt(row.rate) < 0 for row in doc.get("item_wise_tax_details") or []):
        return None
    category = frappe.db.get_value(doc.doctype, doc.return_against, "tax_category")
    code = code_for("UBL TR TaxExemptionReasonCode", "Tax Category", category)
    family = code and frappe.db.get_value("UBL TR TaxExemptionReasonCode", code, "invoicetypecode")
    return code if family == EXPORT_REGISTERED else None


def _withholdings(si: Document) -> dict[str, dict]:
    """Item row -> {"code", "percent"} from the withholding code its Item Tax Template is bound to
    (GİB Kod Listeleri → Tevkifat → ERPNext Kayıtları)."""
    templates = sorted({item.item_tax_template for item in si.items if item.item_tax_template})
    codes = codes_for("UBL TR Withholdingtaxcode", "Item Tax Template", templates)
    if not codes:
        return {}
    details = {
        row.name: row
        for row in frappe.get_all(
            "UBL TR Withholdingtaxcode",
            filters={"name": ["in", list(set(codes.values()))]},
            fields=["name", "code", "percent", "disabled", "standard_disabled"],
        )
    }
    # Checked by entry ("603-70"), not by code: validate_for_production looks codes up by "603".
    for name, row in sorted(details.items()):
        if row.disabled or row.standard_disabled:
            frappe.throw(_("{0} kodu devre dışı veya standart dışı, belge üretilmedi: {1}").format("WithholdingTaxCode", name))
    return {
        item.name: {
            "code": details[codes[item.item_tax_template]].code,
            "percent": flt(details[codes[item.item_tax_template]].percent),
        }
        for item in si.items
        if codes.get(item.item_tax_template)
    }


def _check_withholding_rates(si: Document, withholdings: dict[str, dict]) -> None:
    """The template's negative row must take off exactly KDV rate x withholding percentage."""
    positive: dict[str, float] = defaultdict(float)
    negative: dict[str, float] = defaultdict(float)
    for row in si.get("item_wise_tax_details") or []:
        target = positive if flt(row.rate) > 0 else negative
        target[row.item_row] += flt(row.rate)
    for item in si.items:
        expected = -positive[item.name] * withholdings[item.name]["percent"] / 100 if item.name in withholdings else 0
        if abs(negative[item.name] - expected) > 0.000001:
            frappe.throw(
                _(
                    "Kalem {0}: tevkifat satırı %{1} olmalı (KDV %{2} x tevkifat %{3}), şablonda %{4}."
                ).format(
                    item.idx,
                    flt(expected, 6),
                    flt(positive[item.name], 6),
                    flt((withholdings.get(item.name) or {}).get("percent"), 6),
                    flt(negative[item.name], 6),
                )
            )


def _invoice_type(si: Document, exemptions: dict[str, dict], withholdings: dict[str, dict] | None = None) -> str:
    """The one GİB invoice type: TEVKIFAT with withholding codes; else the type a receiver needs (SGK:
    UBL TR InvoiceTypeCode → Alıcı VKN), else the family (the invoice type GİB binds the code to) of
    the exemption code of the document's Tax Category; else SATIS / IADE.
    What trebelge cannot produce yet is refused from the code lists (trebelge.scenarios).

    A type nothing on the invoice derives (SARJ, SARJANLIK, TEKNOLOJIDESTEK) is the one chosen on it
    (e-Belge Fatura Tipi); an invoice with Konaklama Vergisi is KONAKLAMAVERGISI."""
    chosen = (si.get("ebelge_invoice_type") or "").strip()
    if chosen and (withholdings or si.get("is_return")):
        frappe.throw(_("{0} tipi seçili faturada tevkifat ya da iade henüz e-Belgeye aktarılamıyor.").format(chosen))
    if withholdings:
        if exemptions:
            frappe.throw(_("Bir faturada hem tevkifat hem muafiyet kodu olamaz (fatura tipi tek olabilir)."))
        if not si.get("is_return"):
            return WITHHOLDING
        receiver = scenarios.receiver_type(scenarios.customer_tax_id(si)) if si.get("customer") else None
        if receiver:  # GİB rule 525, as below
            frappe.throw(_("{0} alıcısına iade faturası gönderilemez: GİB bu alıcıya yalnız {0} ya da TEVKIFAT tipini kabul eder.").format(receiver.name))
        return WITHHOLDING_RETURN
    rules = scenarios.exemption_rules(e["code"] for e in exemptions.values())
    for code, rule in sorted(rules.items()):
        if not rule.trebelge_supported:
            frappe.throw(
                _("Muafiyet kodu {0} ({1}, {2}) henüz e-Belgeye aktarılamıyor.").format(
                    code, rule.tax_type or "-", rule.taxexemptionreasoncodename or "-"
                )
            )
        if not rule.invoicetypecode and code not in UNBOUND_ZERO_RATE_CODES:
            frappe.throw(_("Muafiyet kodu {0} henüz e-Belgeye aktarılamıyor.").format(code))
    families = {rules[e["code"]].invoicetypecode for e in exemptions.values() if rules.get(e["code"]) and rules[e["code"]].invoicetypecode}
    if si.get("is_return") and families:
        # GİB rule 324: the export-registered codes (701-704) may stand on an IADE invoice.
        if families != {EXPORT_REGISTERED}:
            frappe.throw(_("Muafiyet kodlu kalemleri olan iade faturaları henüz e-belgeye aktarılamıyor."))
        families = set()
    family = families.pop() if families else "IADE" if si.get("is_return") else "SATIS"
    if chosen:
        if not scenarios.type_rule(chosen).get("chosen_on_invoice"):
            frappe.throw(_("{0} faturada seçilen bir tip değil (GİB Kod Listeleri → Fatura Tipi → Faturada Seçilir).").format(chosen))
        if family != "SATIS":
            frappe.throw(_("Bir faturada tek fatura tipi olur: seçili {0}, Vergi Kategorisi {1} istiyor.").format(chosen, family))
        family = chosen
    if tax_types.has_accommodation_tax(si):
        accommodation = tax_types.accommodation_rules()["invoice_type"]
        if family not in ("SATIS", "IADE", accommodation):
            frappe.throw(_("Bir faturada tek fatura tipi olur: Konaklama Vergisi {0}, faturanın tipi {1}.").format(accommodation, family))
        if family == "SATIS":
            family = accommodation
    receiver = scenarios.receiver_type(scenarios.customer_tax_id(si)) if si.get("customer") else None
    if receiver:
        # GİB rule 525: an invoice to SGK is of its type (or TEVKIFAT, above).
        if si.get("is_return"):
            frappe.throw(_("{0} alıcısına iade faturası gönderilemez: GİB bu alıcıya yalnız {0} ya da TEVKIFAT tipini kabul eder.").format(receiver.name))
        if family not in scenarios.RECEIVER_TYPE_REPLACES:
            frappe.throw(_("{0} alıcısına {1} tipinde fatura henüz e-Belgeye aktarılamıyor.").format(receiver.name, family))
        family = receiver.name
    if family in ("SATIS", "IADE"):
        return family
    scenarios.check_invoice_type(family)
    return family


# Lines and taxes ---------------------------------------------------------------------------


def company_currency(doc: Document) -> str:
    """The document's company currency (Company → Default Currency): what ERPNext books in."""
    return frappe.get_cached_value("Company", doc.company, "default_currency")


def _line_taxes(
    si: Document, exemptions: dict[str, dict], withholdings: dict[str, dict] | None = None, skip: set[str] = frozenset()
) -> dict[str, list[dict]]:
    """Per item row: [{type, rate, taxable, tax, code, reason}] in the document currency, summing to
    the header. ``type`` is the row's GİB tax type (trebelge.outgoing.tax_types: KDV unless its account
    is bound to another). Rows that take the tax back (negative rate, ihraç kayıtlı) are not tax of
    the line, nor are the tax rows in ``skip`` (a withholding typed as an amount,
    trebelge.outgoing.purchase_return). A KDV "On Previous Row Total" (KDV over ÖTV) has the net amount
    and the line's earlier taxes as its base."""
    items = {item.name: item for item in si.items}
    types = tax_types.row_types(si)
    in_company_currency = si.currency == company_currency(si)
    precision = amount_precision(si.currency)
    # Largest per-line rounding gap accepted: one smallest fraction of the currency.
    tolerance = smallest_fraction(si.currency)
    conversion = 1.0 if in_company_currency else flt(si.conversion_rate) or 1.0
    details: dict[str, dict[str, Document]] = defaultdict(dict)
    for row in si.get("item_wise_tax_details") or []:
        if row.item_row in items:
            details[row.tax_row][row.item_row] = row
    # Tax row -> item row -> its amount in the document currency: the base of later "previous row" rows.
    amounts: dict[str, dict[str, float]] = defaultdict(dict)
    by_tax: dict[str, dict[str, dict]] = defaultdict(dict)
    for tax in sorted(si.taxes, key=lambda tax: tax.idx):
        earlier = tax_types.earlier_rows(si, tax) if tax.charge_type == tax_types.PREVIOUS_ROW_TOTAL else None
        for item_name, row in details.get(tax.name, {}).items():
            item = items[item_name]
            rate = row_rate(row, tax, item)
            taxable = flt(item.net_amount, precision)
            if earlier is not None:
                taxable = flt(taxable + sum(amounts[name].get(item_name, 0.0) for name in earlier), precision)
            if tax.charge_type == ACTUAL or in_company_currency:
                # As ERPNext booked it (company currency); an "Actual" row: the line's share of the amount.
                amount = flt(flt(row.amount) / conversion, precision)
            else:
                amount = flt(taxable * rate / 100, precision)
            amounts[tax.name][item_name] = amount
            if flt(row.rate) < 0:
                continue
            exemption = exemptions.get(item_name) or {}
            # An exemption code is written on the tax it is for (KDV, ÖTV, Konaklama Vergisi).
            applies = types[tax.name] in exemption.get("types", {tax_types.KDV}) and not (
                amount and exemption.get("code") in UNBOUND_ZERO_RATE_CODES  # 351: 0 % lines only
            )
            by_tax[tax.name][item_name] = {
                "type": types[tax.name],
                "rate": rate,
                "taxable": taxable,
                "tax": amount,
                "code": exemption.get("code") if applies else None,
                "reason": exemption.get("name") if applies else None,
            }

    line_taxes: dict[str, list[dict]] = {name: [] for name in items}
    deferrals = {row.tax_row for row in si.get("item_wise_tax_details") or [] if flt(row.rate) < 0} | set(skip)
    for tax in si.taxes:
        if tax.name in deferrals:
            continue
        rows = by_tax.get(tax.name, {})
        if not rows:
            frappe.throw(_("Satır {0}: kalem bazında KDV bilgisi yok.").format(tax.idx))
        header = flt(tax.tax_amount_after_discount_amount, precision)
        if tax.charge_type == ACTUAL and not header and any(flt(other.tax_amount) for other in si.taxes):
            continue  # an account kept at 0 next to the real KDV
        difference = flt(header - sum(r["tax"] for r in rows.values()), precision)
        if tax.charge_type != ACTUAL and abs(difference) > tolerance * len(rows):
            frappe.throw(
                _("Satır {0}: kalem KDV'leri toplamı başlıktan {1} farklı.").format(tax.idx, difference)
            )
        if difference:
            largest = max(rows, key=lambda name: abs(rows[name]["taxable"]))
            rows[largest]["tax"] = flt(rows[largest]["tax"] + difference, precision)
        for name, row in rows.items():
            if not row["tax"] and not row["code"]:
                if row["type"] != tax_types.KDV:
                    continue  # no ÖTV (or other tax) on this line
                row["code"], row["reason"] = NOT_EXEMPT_CODE, _not_exempt_reason()
            line_taxes[name].append(row)
    if withholdings:
        _withheld(si, line_taxes, withholdings, deferrals)
    return line_taxes


def _not_exempt_reason() -> str:
    return frappe.db.get_value(
        "UBL TR TaxExemptionReasonCode", NOT_EXEMPT_CODE, "taxexemptionreasoncodename"
    ) or "KDV - İstisna Olmayan Diğer"


def _withheld(si: Document, line_taxes: dict, withholdings: dict[str, dict], deferrals: set) -> None:
    """Add the withheld KDV to each line's KDV, summing to the template's minus rows."""
    precision = amount_precision(si.currency)
    for name, taxes in line_taxes.items():
        withholding = withholdings.get(name)
        for tax in taxes:
            kdv = tax.get("type", tax_types.KDV) == tax_types.KDV  # only KDV is withheld
            tax["withheld"] = flt(tax["tax"] * withholding["percent"] / 100, precision) if withholding and kdv else 0.0
            tax["withholding_code"] = withholding and withholding["code"]
            tax["withholding_percent"] = withholding and withholding["percent"]
    header = abs(sum(flt(tax.tax_amount_after_discount_amount, precision) for tax in si.taxes if tax.name in deferrals))
    rows = [tax for taxes in line_taxes.values() for tax in taxes if tax["withheld"]]
    difference = flt(header - sum(tax["withheld"] for tax in rows), precision)
    if abs(difference) > smallest_fraction(si.currency) * max(len(rows), 1):
        frappe.throw(_("Tevkifat satırlarının toplamı kalemlerden {0} farklı.").format(difference))
    if difference and rows:
        largest = max(rows, key=lambda tax: tax["withheld"])
        largest["withheld"] = flt(largest["withheld"] + difference, precision)


def _withholding_total(si: Document, line_taxes: dict[str, list[dict]]) -> str:
    precision = amount_precision(si.currency)
    groups: dict[tuple, dict] = defaultdict(lambda: {"taxable": 0.0, "tax": 0.0})
    for taxes in line_taxes.values():
        for tax in taxes:
            if not tax.get("withheld"):
                continue
            group = groups[(tax["withholding_code"], tax["withholding_percent"])]
            group["taxable"] += tax["tax"]
            group["tax"] += tax["withheld"]
    subtotals = [
        {
            "taxsubtotal": _record(
                "UBL TR TaxSubtotal",
                {
                    "taxableamount": flt(t["taxable"], precision),
                    "taxableamountcurrencyid": si.currency,
                    "taxamount": flt(t["tax"], precision),
                    "taxamountcurrencyid": si.currency,
                    "percent": percent,
                    "taxtypecode": code,
                },
            )
        }
        for (code, percent), t in sorted(groups.items())
    ]
    return _insert(
        "UBL TR TaxTotal",
        {
            "taxamount": flt(sum(t["tax"] for t in groups.values()), precision),
            "taxamountcurrencyid": si.currency,
            "taxsubtotal": subtotals,
        },
    )


def _price(item: Document, precision: int) -> tuple[float, float, float]:
    """(unit price, line amount, line discount) for a line, all positive, amounts to ``precision``
    decimals (the currency's).

    The line amount is quantity × rate: after the line's own discount (percentage or amount), before
    the invoice's discount, which the e-document shows in its totals (``add_document_discount``).
    With a discount the unit price is the list price and the discount is the line's allowance.
    """
    qty = abs(flt(item.qty))
    amount = abs(flt(item.amount, precision))
    list_price = abs(flt(item.price_list_rate))
    gross = flt(list_price * qty, precision)
    if not list_price or gross <= amount:
        # No price list, no line discount, or sold above the list price.
        return abs(flt(item.rate)), amount, 0.0
    return list_price, gross, flt(gross - amount, precision)


def _discount_ratio(percentage: float, allowance: float, base: float) -> str:
    """MultiplierFactorNumeric: the percentage entered, else the amount over its base."""
    ratio = flt(percentage) / 100 if flt(percentage) else (allowance / base if base else 0)
    return str(flt(ratio, unit_precision()))


def add_document_discount(invoice: Document, doc: Document, line_total: float, currency: str) -> float:
    """The invoice's own discount (ERPNext's Additional Discount) as a document-level allowance.

    The lines add up to ``line_total``; the discount is what separates it from the net total, so it
    is the same whether the discount was entered on the net or on the grand total.
    """
    precision = amount_precision(doc.currency)
    discount = flt(line_total - abs(flt(doc.net_total, precision)), precision)
    if discount <= 0:
        return 0.0
    percentage = doc.additional_discount_percentage if doc.apply_discount_on == "Net Total" else 0
    invoice.append(
        "allowancecharge",
        {
            "allowancecharge": _record(
                "UBL TR AllowanceCharge",
                {
                    "chargeindicator": "false",
                    "multiplierfactornumeric": _discount_ratio(percentage, discount, line_total),
                    "amount": discount,
                    "amountcurrencyid": currency,
                    "baseamount": flt(line_total, precision),
                    "baseamountcurrencyid": currency,
                },
            )
        },
    )
    return discount


def _supplier_part_no(doc: Document, item: Document) -> str | None:
    """On a purchase return the buyer is the supplier: its own code for the item."""
    if doc.get("doctype") != "Purchase Invoice":
        return None
    from trebelge.outgoing.item_ids import supplier_part_no

    return supplier_part_no(item.get("item_code"), doc.get("supplier"))


def _invoice_line(
    si: Document,
    item: Document,
    taxes: list[dict],
    delivery: str | None = None,
    order_line: str | None = None,
    despatch_line: str | None = None,
) -> tuple[str, float]:
    """The e-document line and its LineExtensionAmount (after the line's discount)."""
    currency = si.flags.get("ebelge_currency_code") or _currency_code(si.currency)
    precision = amount_precision(si.currency)
    price, gross, allowance = _price(item, precision)
    amount = abs(flt(item.amount, precision))
    line = frappe.get_doc(
        {
            "doctype": "UBL TR InvoiceLine",
            "id": str(item.idx),
            "item": _item(
                item,
                investment_incentive=bool(si.flags.get("ebelge_ytb")),
                additional_ids=[
                    *technology.item_ids(item, si.flags.get("ebelge_sent_type")),
                    *hks.item_ids(item, si.flags.get("ebelge_profile"), si.flags.get("ebelge_sent_type")),
                    *medicine.item_ids(item, si.flags.get("ebelge_profile")),
                    *idis.item_ids(item, si.flags.get("ebelge_profile")),
                ],
                instances=energy.line_instances(si, si.flags.get("ebelge_sent_type")),
                buyer_code=_supplier_part_no(si, item),
                gtip=not si.flags.get("ebelge_gtip_in_delivery"),
                # Only a Sales Invoice has the choice.
                send_lots=si.doctype != "Sales Invoice" or bool(si.get("ebelge_send_lots")),
            ),
            "invoicedquantity": abs(flt(item.qty)),
            "invoicedquantityunitcode": _unit_code(item),
            "priceamount": price,
            "priceamountcurrencyid": currency,
            "lineextensionamount": amount,
            "lineextensionamountcurrencyid": currency,
            # A forgone KDV (308 / 339) is shown, not added.
            "taxamount": abs(sum(t["tax"] for t in taxes if not t.get("forgone"))),
            "taxamountcurrencyid": currency,
            "taxsubtotals": [{"taxsubtotal": _tax_subtotal(t, currency)} for t in taxes],
        }
    )
    if order_line:
        line.append("orderlinereference", {"orderlinereference": order_line})
    if despatch_line:
        line.append("despatchlinereference", {"linereference": despatch_line})
    if delivery:
        line.append("delivery", {"delivery": delivery})
    if allowance:
        line.append(
            "allowancecharge",
            {
                "allowancecharge": _record(
                    "UBL TR AllowanceCharge",
                    {
                        "chargeindicator": "false",
                        "multiplierfactornumeric": _discount_ratio(item.discount_percentage, allowance, gross),
                        "amount": allowance,
                        "amountcurrencyid": currency,
                        "baseamount": gross,
                        "baseamountcurrencyid": currency,
                    },
                )
            },
        )
    line.insert(ignore_permissions=True)
    return line.name, amount


def tax_charged_problem(idx: int, code: str, rates: set) -> str | None:
    """A line whose exemption code calculates the KDV (501, yolcu beraberi eşya) needs a rate above 0."""
    if not rates or any(rate <= 0 for rate in rates):
        return _("Kalem {0}: muafiyet kodu {1} ile KDV hesaplanır; seçili şablonda KDV oranı %0'dan büyük olmalı.").format(idx, code)
    return None


def _other_tax_problem(item: Document, exemption: dict, rates: dict[str, set]) -> str | None:
    """A line whose exemption code is for another tax than KDV (ÖTV 101-108 / 151, Konaklama Vergisi
    001) needs a row of that tax at 0 % (its template row coded with the tax type) to carry the code; 703 / 704
    (ihraç kayıtlı with ÖTV) take the ÖTV back like the KDV instead."""
    code = exemption.get("code")
    others = exemption.get("types", {KDV}) - {KDV}
    if not code or not others or exemption.get("family") == EXPORT_REGISTERED:
        return None
    found = {kind: line for kind, line in rates.items() if kind in others}
    if not found or any(line != {0.0} for line in found.values()):
        return _(
            "Kalem {0}: muafiyet kodu {1} {2} için; kalemin vergi şablonunda bu GİB Vergi Kodlu %0 oranlı bir satır, "
            "faturada da o hesabın vergi satırı olmalı."
        ).format(item.idx, code, ", ".join(sorted(others)))
    return None


def _tax_subtotal(tax: dict, currency: str) -> str:
    return _record(
        "UBL TR TaxSubtotal",
        {
            "taxableamount": abs(tax["taxable"]),
            "taxableamountcurrencyid": currency,
            "taxamount": abs(tax["tax"]),
            "taxamountcurrencyid": currency,
            "percent": tax["rate"],
            "taxtypecode": tax.get("type") or KDV,
            "taxschemename": tax_types.scheme_name(tax.get("type") or KDV),
            "taxexemptionreasoncode": tax.get("code"),
            "taxexemptionreason": tax.get("reason"),
            "calculationsequencenumeric": ytb.FORGONE_SEQUENCE if tax.get("forgone") else None,
        },
    )


def _tax_total(si: Document, line_taxes: dict[str, list[dict]]) -> str:
    precision = amount_precision(si.currency)
    # One subtotal per tax type, rate and exemption code.
    by_rate: dict[tuple, dict] = defaultdict(lambda: {"taxable": 0.0, "tax": 0.0})
    for taxes in line_taxes.values():
        for tax in taxes:
            kind = tax.get("type") or KDV
            group = by_rate[(kind, tax["rate"], tax.get("code") or "", bool(tax.get("forgone")))]
            group.update(type=kind, rate=tax["rate"], code=tax.get("code"), reason=tax.get("reason"), forgone=tax.get("forgone"))
            group["taxable"] += tax["taxable"]
            group["tax"] += tax["tax"]
    subtotals = [
        {
            "taxsubtotal": _tax_subtotal(
                dict(t, taxable=flt(t["taxable"], precision), tax=flt(t["tax"], precision)), si.currency
            )
        }
        for _key, t in sorted(by_rate.items())
    ]
    return _insert(
        "UBL TR TaxTotal",
        {
            "taxamount": abs(flt(sum(t["tax"] for t in by_rate.values() if not t.get("forgone")), precision)),
            "taxamountcurrencyid": si.currency,
            "taxsubtotal": subtotals,
        },
    )


def _item(
    item: Document,
    investment_incentive: bool = False,
    additional_ids: list[tuple[str, str]] | tuple = (),
    instances: list[str] | tuple = (),
    buyer_code: str | None = None,
    gtip: bool = True,
    send_lots: bool = True,
) -> str:
    """The goods, identified as trebelge.outgoing.item_ids says (our item code, the buyer's and the
    manufacturer's codes, barcodes, brand, country of origin, GTİP); on an investment incentive
    invoice also its expense type and machine (trebelge.outgoing.ytb).
    ``additional_ids``: (ID, schemeID) of AdditionalItemIdentification (a Teknoloji Destek device, an
    HKS künye number);
    ``instances``: more UBL TR ItemInstance (a charging unit's serial number);
    ``buyer_code``: the buyer's code when the row has none (a purchase return: the supplier's part
    number); ``gtip``: False when the line writes GTİP elsewhere (IHRACAT, DİİB: in its Delivery);
    ``send_lots``: False when the user leaves the batches out (Sales Invoice "Lot Numarasını Gönder")."""
    from trebelge.outgoing import item_ids

    found = item_ids.identification(item, buyer_code=buyer_code, gtip=gtip and not investment_incentive)

    def identification(code: str | None, scheme: str | None = None) -> str | None:
        if not code:
            return None
        return _named_record("UBL TR ItemIdentification", code, {"id": code, **({"idschemeid": scheme} if scheme else {})})

    description = item.description if item.description and item.description != item.item_name else None
    values = {
        "itemname": item.item_name,
        "description": description,
        "brandname": found["brand"],
        "buyersitemid": identification(found["buyers"]),
        "sellersitemid": identification(item.item_code),
        "manufacturersitemid": identification(found["manufacturers"]),
        "origincountry": found["origin"],
    }
    written = {code for code, _scheme in additional_ids}
    additional_ids = [*additional_ids, *((code, None) for code in found["barcodes"] if code not in written)]
    lots = [
        _record(
            "UBL TR ItemInstance",
            {"lotidentification": batch_id, "lotexpirydate": expiry, "manufactureddate": manufactured},
        )
        for batch_id, expiry, manufactured in (_batches(item) if send_lots else ())
    ] + [_record("UBL TR ItemInstance", {"serialid": serial}) for serial in _serials(item)]
    extra, machines = ytb.item_values(item) if investment_incentive else ({}, [])
    machines = [*machines, *instances]
    if additional_ids:
        extra = {
            **extra,
            "additionalitemid": [{"itemidentification": identification(code, scheme)} for code, scheme in additional_ids],
        }
    if found["gtip"]:
        extra = {
            **extra,
            "commodityclass": [
                {"commodityclassification": _record("UBL TR CommodityClassification", {"itemclassificationcode": found["gtip"]})}
            ],
        }
    if extra or machines:
        return _insert("UBL TR Item", {**values, **extra, "iteminstance": [{"iteminstance": i} for i in machines + lots]})
    if not lots:
        return _record("UBL TR Item", values)
    return _insert("UBL TR Item", {**values, "iteminstance": [{"iteminstance": lot} for lot in lots]})


# Where an invoice row that did not move stock finds its batches: the row it was made from.
_BATCH_SOURCES = (("dn_detail", "Delivery Note Item"), ("pr_detail", "Purchase Receipt Item"))


def _bundle_and_batch(item: Document) -> tuple[str | None, str | None]:
    """The row's Serial and Batch Bundle and Batch No; an invoice row without either takes those of
    the delivery note or purchase receipt row it was made from."""
    bundle, batch = item.get("serial_and_batch_bundle"), item.get("batch_no")
    for field, doctype in _BATCH_SOURCES:
        if not bundle and not batch and item.get(field):
            bundle, batch = frappe.db.get_value(doctype, item.get(field), ["serial_and_batch_bundle", "batch_no"]) or (None, None)
    return bundle, batch


def _serials(item: Document) -> list[str]:
    """The row's serial numbers, in the order picked: its Serial and Batch Bundle, else its Serial No
    (one per line), else those of the row it was made from. Written as cac:ItemInstance/cbc:SerialID."""
    bundle, _batch = _bundle_and_batch(item)
    if bundle:
        serials = frappe.get_all(
            "Serial and Batch Entry", filters={"parent": bundle, "serial_no": ["is", "set"]}, pluck="serial_no", order_by="idx"
        )
    else:
        text = item.get("serial_no") or ""
        for field, doctype in _BATCH_SOURCES:
            if not text and item.get(field) and frappe.get_meta(doctype).has_field("serial_no"):
                text = frappe.db.get_value(doctype, item.get(field), "serial_no") or ""
        serials = [line.strip() for line in text.splitlines()]
    return list(dict.fromkeys(serial for serial in serials if serial))


def _batches(item: Document) -> list[tuple[str, object, object]]:
    """(Batch ID, expiry date, manufacturing date) of each batch of the row, in the order picked: its
    Serial and Batch Bundle, else its Batch No (see _bundle_and_batch). Written as
    cac:ItemInstance (ManufactureDate, LotIdentification)."""
    bundle, batch = _bundle_and_batch(item)
    if bundle:
        names = frappe.get_all(
            "Serial and Batch Entry",
            filters={"parent": bundle, "batch_no": ["is", "set"]},
            pluck="batch_no",
            order_by="idx",
        )
    else:
        names = [batch] if batch else []
    names = list(dict.fromkeys(names))  # a batch picked twice is written once
    if not names:
        return []
    found = {
        row.name: row
        for row in frappe.get_all(
            "Batch", filters={"name": ["in", names]}, fields=["name", "batch_id", "expiry_date", "manufacturing_date"]
        )
    }
    return [
        (
            (found[name].batch_id or name) if name in found else name,
            found[name].expiry_date if name in found else None,
            found[name].manufacturing_date if name in found else None,
        )
        for name in names
    ]


def _unit_code(item: Document) -> str:
    """The GİB unit code the line's UOM is bound to (e-Belge → GİB Kod Listeleri → Birim)."""
    code = code_for("UBL TR Unitcodes", "UOM", item.uom)
    if not code:
        frappe.throw(
            _("{0} birimi bir GİB birim koduna bağlı değil (GİB Kod Listeleri → Birim → ERPNext Kayıtları). Satır {1}.").format(
                item.uom, item.idx
            )
        )
    validate_for_production("UnitCode", code)
    return code


# Parties -----------------------------------------------------------------------------------


def _supplier_party(si: Document, identifications: list[dict] | tuple = ()) -> str:
    """Seller of a document: the company; ``identifications``: more of its PartyIdentification (an
    IDIS shipment number)."""
    from erpnext.setup.doctype.company.company import get_default_company_address

    company = frappe.get_cached_doc("Company", si.company)
    # A Purchase Invoice keeps the company's address in billing_address.
    address = si.get("company_address") or si.get("billing_address") or get_default_company_address(si.company)
    if not address:
        frappe.throw(_("{0} şirketinin adresi yok.").format(si.company))
    return _party(
        tax_id=company.tax_id,
        name=company.company_name,
        address=address,
        tax_office=company.get("vergi_dairesi"),
        telephone=company.phone_no,
        email=company.email,
        telefax=company.get("fax"),
        label=_("Şirket {0}").format(si.company),
        **_seller_details(company, identifications),
    )


def _seller_details(company: Document, identifications: list[dict] | tuple = ()) -> dict:
    """MERSİS no, trade registry no and website of the company; what is empty is not written."""
    numbers = {"MERSISNO": company.get("mersis_no"), "TICARETSICILNO": company.get("ticaret_sicil_no")}
    website = (company.website or "").strip()
    return {
        "identifications": [
            *({"id": number, "schemeid": scheme} for scheme, number in numbers.items() if number),
            *identifications,
        ],
        "website": website if "." in website else None,  # else not an address
    }


def _customer_party(si: Document, identifications: list[dict] | tuple = ()) -> str:
    """Buyer of an invoice or delivery note; ``identifications``: more of its PartyIdentification
    (a charged vehicle's plate).

    For GİB's placeholder customers (unnamed buyers, see UNNAMED_TAX_IDS) the tax number stays the
    placeholder, and the buyer's name comes from the contact selected on the document, if any.
    """
    customer = frappe.get_cached_doc("Customer", si.customer)
    if not si.customer_address:
        frappe.throw(_("{0} belgesinde müşteri adresi seçilmemiş.").format(si.name))
    name, person = si.customer_name or customer.customer_name, None
    if (customer.tax_id or "").strip() in UNNAMED_TAX_IDS and si.get("contact_person"):
        first, last = frappe.db.get_value("Contact", si.contact_person, ["first_name", "last_name"])
        if first and last:
            name, person = f"{first} {last}", (first, last)
    return _party(
        tax_id=customer.tax_id,
        name=name,
        person=person,
        address=si.customer_address,
        tax_office=customer.get("vergi_dairesi"),
        telephone=si.get("contact_mobile"),
        email=si.get("contact_email"),
        label=_("Müşteri {0}").format(si.customer),
        identifications=(*customer_identifications(customer), *identifications),
    )


def customer_identifications(customer: Document) -> list[dict]:
    """The buyer's MERSİS no and our customer number (MUSTERINO): the Customer's ID, when Selling
    Settings → Customer Naming By makes it a code (a naming series or auto name) rather than its
    name. What is empty is not written."""
    found = []
    mersis = (customer.get("mersis_no") or "").strip()
    if mersis:
        found.append({"id": mersis, "schemeid": "MERSISNO"})
    naming = frappe.db.get_single_value("Selling Settings", "cust_master_name")
    if naming and naming != "Customer Name" and (customer.name or "").strip():
        found.append({"id": customer.name, "schemeid": "MUSTERINO"})
    return found


def _party(
    *, tax_id, name, address, tax_office, telephone, email, label, person=None, identifications=(), website=None, telefax=None
) -> str:
    tax_id = (tax_id or "").strip()
    if not tax_id.isdigit() or len(tax_id) not in (10, 11):
        frappe.throw(_("{0}: vergi numarası 10 haneli VKN ya da 11 haneli TCKN olmalı.").format(label))
    scheme = "VKN" if len(tax_id) == 10 else "TCKN"
    values = {
        "partyname": name if scheme == "VKN" else None,
        "postaladdress": _address(address, label),
        # The tax number first: the signature takes it from there.
        "partyidentification": [{"id": tax_id, "schemeid": scheme}, *identifications],
        "websiteuri": website,
    }
    if scheme == "TCKN":
        if person:
            first, family = person
        else:
            first, _sep, family = (name or "").strip().rpartition(" ")
        if not first or not family:
            frappe.throw(_("{0}: TCKN'li kişi için ad ve soyad gerekli ({1}).").format(label, name))
        values["person"] = _record("UBL TR Person", {"firstname": first, "familyname": family})
    if tax_office:
        values["taxschemename"] = frappe.db.get_value("TR Tax Offices", tax_office, "tax_office_name")
    if telephone or email or telefax:
        values["contact"] = _record(
            "UBL TR Contact", {"telephone": telephone, "telefax": telefax or None, "electronicmail": email}
        )
    return _insert("UBL TR Party", values)


def _line_delivery_dates(si: Document) -> dict[str, dict]:
    """Item row -> its InvoiceLine/Delivery dates: ActualDeliveryDate, the posting date of the
    Delivery Note the row was delivered with (the invoice's own when it updates stock), and
    LatestDeliveryDate, the order deadline (Sales Order row's delivery date)."""
    notes = list({item.delivery_note for item in si.items if item.get("delivery_note")})
    posting_dates = (
        dict(frappe.get_all("Delivery Note", filters={"name": ["in", notes]}, fields=["name", "posting_date"], as_list=True))
        if notes
        else {}
    )
    deadlines = latest_delivery_dates(si.items)
    found = {}
    for item in si.items:
        dates = {}
        if item.get("delivery_note") in posting_dates:
            dates["actualdeliverydate"] = posting_dates[item.delivery_note]
        elif si.get("update_stock") and not item.get("delivered_by_supplier"):
            dates["actualdeliverydate"] = si.posting_date
        if deadlines.get(item.name):
            dates["latestdeliverydate"] = deadlines[item.name]
        if dates:
            found[item.name] = dates
    return found


def _delivery_address(si: Document) -> str | None:
    """The shipping address when it differs from the buyer's; none on returns (the goods come back).

    It is optional for GİB, so one GİB would refuse is left out with a warning.
    """
    if si.is_return or not si.shipping_address_name or si.shipping_address_name == si.customer_address:
        return None
    label = _("Teslimat adresi")
    values = _address_values(si.shipping_address_name)
    problem = _address_problem(si.shipping_address_name, label, values)
    if problem:
        frappe.msgprint(_("{0} Teslimat adresi e-faturaya yazılmadı.").format(problem), indicator="orange")
        return None
    # Identical addresses share one record.
    address = _address_record(values)
    return address if address != _address(si.customer_address, _("Müşteri {0}").format(si.customer)) else None


def _address_values(name: str) -> dict:
    """The UBL-TR fields of an Address.

    An app may change them through the hook ``trebelge_address``: a function ``(address, values)
    -> dict``. ``values`` are trebelge's own (fields of UBL TR Address; "country" is the two-letter
    code, "buildingnumber" a text); what it returns is written. The last app's hook wins.
    """
    address = frappe.get_cached_doc("Address", name)
    # The GİB code the address's country is bound to (GİB Kod Listeleri → Ülke).
    country = code_for("UBL TR Country", "Country", address.country) or ""
    values = {
        "streetname": " ".join(filter(None, (address.address_line1, address.address_line2))),
        # GİB requires a district (CitySubdivisionName); abroad there is often none, so the city stands in.
        "citysubdivisionname": address.county or (address.city if country and country != "TR" else None),
        "cityname": address.city,
        "postalzone": address.pincode,
        "region": (address.get("state") or "").strip() or None,
        "country": country,
    }
    hooks = frappe.get_hooks("trebelge_address")
    return frappe.get_attr(hooks[-1])(address, values) if hooks else values


def _address_problem(name: str, label: str, values: dict) -> str | None:
    """Why GİB would refuse the address; None when it is fine."""
    missing = [
        _(field)
        for field, key in (("City", "cityname"), ("County", "citysubdivisionname"), ("Country", "country"))
        if not values.get(key)
    ]
    country = frappe.get_cached_value("Address", name, "country")
    if not values.get("country") and country:
        return _("{0}: {1} ülkesi bir GİB ülke koduna bağlı değil (GİB Kod Listeleri → Ülke).").format(label, country)
    if missing:
        return _("{0}: {1} adresinde eksik alan: {2}.").format(label, name, ", ".join(missing))
    if not frappe.db.exists("UBL TR Country", values["country"]):
        return _("{0}: {1} ülkesinin GİB kodu bulunamadı.").format(label, values["country"])
    if not is_usable("CountryCode", values["country"]):
        return _("{0}: {1} ülke kodu devre dışı veya standart dışı.").format(label, values["country"])
    return None


def _address(name: str, label: str) -> str:
    values = _address_values(name)
    problem = _address_problem(name, label, values)
    if problem:
        frappe.throw(problem)
    return _address_record(values)


def _address_record(values: dict) -> str:
    """Name of an identical UBL TR Address, created if missing."""
    number = values.get("buildingnumber")
    numbers = [str(number)] if number else []
    values = {key: value for key, value in values.items() if key != "buildingnumber"}
    same = frappe.get_all("UBL TR Address", filters=_same_values("UBL TR Address", values), pluck="name")
    found: dict[str, list[str]] = {name: [] for name in same}
    if same:
        for row in frappe.get_all(
            "UBL TR BuildingNumber",
            filters={"parent": ["in", same], "parenttype": "UBL TR Address"},
            fields=["parent", "buildingnumber"],
        ):
            found[row.parent].append(row.buildingnumber)
    for name, its_numbers in found.items():
        if its_numbers == numbers:
            return name
    return _insert("UBL TR Address", {**values, "buildingnumber": [{"buildingnumber": n} for n in numbers]})


# References and notes ----------------------------------------------------------------------


def _payment_means(si: Document) -> list[str]:
    """How and to which accounts the invoice is paid: one record per payment code and account.

    The modes come from the payment schedule (from the payments of a POS invoice); their codes from
    GİB Kod Listeleri → Ödeme Şekli → ERPNext Kayıtları. A mode bound to no code is not written.
    A mode of type Bank is written once per account of the company's bank list (``bank_list``).
    Each payment schedule row gives its due date (PaymentDueDate) and its description
    (InstructionNote); a POS invoice's payments have neither.
    """
    if si.is_return:
        return []
    rows = si.payments if si.is_pos else si.payment_schedule
    names = sorted({row.mode_of_payment for row in rows if row.mode_of_payment})
    codes = codes_for("UBL TR Paymentmeanscode", "Mode of Payment", names)
    types = dict(
        frappe.get_all("Mode of Payment", filters={"name": ["in", list(codes)]}, fields=["name", "type"], as_list=True)
    ) if codes else {}
    accounts = {}  # mode -> payee accounts: a mode on several rows is looked up once
    found = {}
    for row in rows:
        code = codes.get(row.mode_of_payment)
        if not code:
            continue
        validate_for_production("PaymentMeansCode", code)
        mode = row.mode_of_payment
        # Only a mode of type Bank is paid into bank accounts.
        if mode not in accounts:
            accounts[mode] = _payee_accounts(si, mode) if types.get(mode) == "Bank" else []
        due_date = None if si.is_pos else row.get("due_date")
        note = None if si.is_pos else ((row.get("description") or "").strip() or None)
        for account in accounts[mode] or [None]:
            found[code, due_date, note, account] = None
    return [
        _record(
            "UBL TR PaymentMeans",
            {"paymentmeanscode": code, "paymentduedate": due_date, "instructionnote": note, "payeefinancialaccount": account},
        )
        for code, due_date, note, account in found
    ]


def _payment_terms(si: Document) -> dict | None:
    """PaymentTerms of the invoice: its due date and, as the Note, its Payment Terms Template."""
    note = (si.get("payment_terms_template") or "").strip() or None
    if not si.due_date and not note:
        return None
    return {"paymentduedate": si.due_date, "note": note}


def _currency_code(currency: str) -> str:
    """The GİB code an ERPNext currency is bound to (GİB Kod Listeleri → Para Birimi)."""
    code = code_for("UBL TR CurrencyCode", "Currency", currency)
    if not code:
        frappe.throw(_("{0} para birimi bir GİB para birimi koduna bağlı değil (GİB Kod Listeleri → Para Birimi).").format(currency))
    validate_for_production("CurrencyCode", code)
    return code


def bank_account(si: Document, mode_of_payment: str | None = None) -> frappe._dict | None:
    """The company's bank account the invoice is paid into ({iban, account}), the first with an IBAN
    of: the invoice's "Ödeme Banka Hesabı", the customer's "Company Bank Account", the one of the mode
    of payment's account, the company's default one (the default payment IBAN of the e-Belge), unless
    its currency is known to differ from the company currency. Disabled accounts are never used."""
    of_company = {"company": si.company, "is_company_account": 1, "disabled": 0, "iban": ["is", "set"]}
    customer_choice = frappe.db.get_value("Customer", si.customer, "default_bank_account")
    mode_account = mode_of_payment and frappe.db.get_value(
        "Mode of Payment Account", {"parent": mode_of_payment, "company": si.company}, "default_account"
    )
    for choice in (
        si.get("ebelge_bank_account") and {"name": si.ebelge_bank_account},
        customer_choice and {"name": customer_choice},
        mode_account and {"account": mode_account},
        {"is_default": 1},
    ):
        bank = choice and frappe.db.get_value(
            "Bank Account", {**of_company, **choice}, ["iban", "account", "bank", "branch_code"], as_dict=True
        )
        if bank and choice.get("is_default") and _in_other_currency(si.company, bank.account):
            bank = None
        if bank:
            bank.iban = clean_iban(bank.iban)
            return bank
    return None


def _in_other_currency(company: str, account: str | None) -> bool:
    """Is the ledger Account (a Bank Account's currency) known to be in another currency than the
    company's? An unknown currency (no ledger account, or none on it) is not another currency."""
    currency = frappe.get_cached_value("Account", account, "account_currency") if account else None
    return bool(currency) and currency != frappe.get_cached_value("Company", company, "default_currency")


def payee_banks(si: Document, mode_of_payment: str | None = None) -> list[frappe._dict]:
    """The company's bank accounts a bank payment goes to ({iban, currency, bank, branch, swift}):
    the invoice's own "Ödeme Banka Hesabı" when chosen, else the company's bank list
    (``bank_list``); when that lists no account for this invoice, the single account of
    ``bank_account``. What the e-Belge writes and what KAMU checks (rule 536) both come from here."""
    from trebelge.outgoing import bank_list

    listed = [] if si.get("ebelge_bank_account") else bank_list.accounts(si)
    if listed:
        return listed
    bank = bank_account(si, mode_of_payment)
    if not bank:
        return []
    currency = frappe.get_cached_value("Account", bank.account, "account_currency") if bank.account else None
    # The same rule as the list: a customer billed in another country gets the bank's SWIFT code.
    swift = bank_list.swift_codes({bank.bank}).get(bank.bank) if bank.get("bank") and bank_list.with_swift(si) else None
    return [frappe._dict(iban=bank.iban, currency=currency, bank=bank.get("bank"), branch=bank.get("branch_code"), swift=swift)]


def _payee_accounts(si: Document, mode_of_payment: str | None) -> list[str]:
    """The UBL TR FinancialAccounts of ``payee_banks``."""
    from trebelge.outgoing.bank_list import SWIFT_NOTE

    return [
        _financial_account(row.iban, row.currency, row.bank, row.branch, SWIFT_NOTE.format(row.swift) if row.swift else None)
        for row in payee_banks(si, mode_of_payment)
    ]


def _financial_account(
    iban: str, currency: str | None, bank: str | None = None, branch: str | None = None, note: str | None = None
) -> str:
    """UBL TR FinancialAccount: IBAN, currency, PaymentNote and the branch with its bank's name."""
    institution = _record("UBL TR FinancialInstitution", {"financialinstitution": bank}) if bank else None
    branch_record = (
        _record("UBL TR Branch", {"branchname": (branch or "").strip() or None, "financialinstitution": institution})
        if institution or (branch or "").strip()
        else None
    )
    return _record(
        "UBL TR FinancialAccount",
        {
            "id": iban,
            "currencycode": _currency_code(currency) if currency else None,
            "paymentnote": note,
            "financialinstitutionbranch": branch_record,
        },
    )


def _return_reference(si: Document, original_invoice_id: str) -> str:
    issue_date = frappe.db.get_value("Sales Invoice", si.return_against, "posting_date")
    document = _insert(
        "UBL TR DocumentReference",
        {"id": original_invoice_id, "issuedate": str(issue_date), "documenttypecode": "IADE"},
    )
    return _insert("UBL TR BillingReference", {"invoice": document})


def _notes(si: Document, line_taxes: dict[str, list[dict]] | None = None) -> list[str]:
    """Invoice notes (cbc:Note): the amount in words and the Remarks (not ERPNext's own sentence with
    order numbers the e-Belge already names, ``order_lines.is_repeated_remark``).

    An app may supply the notes itself through the hook ``trebelge_invoice_notes``: a function
    ``(invoice, context) -> list[str]``. ``context`` holds "amount_in_words", "remarks" (or None)
    and "exemptions": item row -> (GİB code, reason) as written on the lines. The last app's
    hook wins; empty notes are dropped. The exemption codes' legal notes
    (``trebelge.outgoing.exemption_notes``) follow in either case.
    """
    from trebelge.outgoing.exemption_notes import template_notes

    words = amount_in_words(si)
    remarks = si.remarks if si.remarks and si.remarks != "No Remarks" and not is_repeated_remark(si) else None
    exemptions = {
        name: (tax["code"], tax["reason"])
        for name, taxes in (line_taxes or {}).items()
        for tax in taxes
        if tax.get("code")
    }
    # The legal note of each row's exemption code (its e-Belge Notu Şablonu), after the others.
    legal = template_notes(si, {name: code for name, (code, _reason) in exemptions.items()})
    hooks = frappe.get_hooks("trebelge_invoice_notes")
    if not hooks:
        return ([words, remarks] if remarks else [words]) + legal
    context = {"amount_in_words": words, "remarks": remarks, "exemptions": exemptions}
    notes = [note for note in frappe.get_attr(hooks[-1])(si, context) if note]
    return notes + [note for note in legal if note not in notes]


EARCHIVE_PROFILE = "EARSIVFATURA"
ELECTRONIC, PAPER = "ELEKTRONIK", "KAGIT"


def buyer_contact(doc: Document) -> tuple[str | None, str | None]:
    """(e-mail, mobile) of the invoice's buyer.

    E-mail, in this order: the billing address's e-mail (the invoice's address, else the party's
    default billing address; a supplier's as in ``party.supplier_address``), the party's default e-mail, the invoice contact's e-mail. Mobile: the
    invoice contact's, else the party's.
    """
    if doc.doctype == "Purchase Invoice":
        party_type, party, address_field, primary_field = "Supplier", doc.supplier, "supplier_address", "supplier_primary_address"
    else:
        party_type, party, address_field, primary_field = "Customer", doc.customer, "customer_address", "customer_primary_address"
    own = frappe.db.get_value(party_type, party, ["email_id", "mobile_no", primary_field], as_dict=True) if party else None
    own = own or frappe._dict()
    if party_type == "Supplier" and party:
        address = supplier_address(party, doc.get(address_field))
    else:
        address = doc.get(address_field) or own.get(primary_field)
    address_email = frappe.db.get_value("Address", address, "email_id") if address else None
    email = next((e.strip() for e in (address_email, own.email_id, doc.get("contact_email")) if (e or "").strip()), None)
    mobile = next((m.strip() for m in (doc.get("contact_mobile"), own.mobile_no) if (m or "").strip()), None)
    return email, mobile


def sending_type(doc: Document) -> str:
    """e-Arşiv gönderim şekli: electronic when the buyer has an e-mail or mobile number, else paper."""
    return ELECTRONIC if any(buyer_contact(doc)) else PAPER


def add_sending_type(invoice: Document, doc: Document, profile_id: str) -> None:
    """e-Arşiv: the gönderim şekli as an AdditionalDocumentReference (SendingType)."""
    if profile_id != EARCHIVE_PROFILE:
        return
    reference = _insert(
        "UBL TR DocumentReference",
        {
            "id": invoice.uuid,
            "issuedate": str(doc.posting_date),
            "documenttypecode": "SendingType",
            "documenttype": sending_type(doc),
        },
    )
    invoice.append("additionaldocumentreference", {"documentreference": reference})


def amount_in_words(si: Document) -> str:
    """Payable amount in words, always in the company language.

    The invoice's own print language does not change the e-document.
    """
    from frappe.translate import print_language
    from frappe.utils import money_in_words

    amount = abs(flt(si.rounded_total or si.grand_total, amount_precision(si.currency)))
    language = company_language(si.company)
    if language == "tr":
        return turkish_amount_in_words(amount, si.currency)
    with print_language(language):
        return money_in_words(amount, si.currency)


def turkish_amount_in_words(amount: float, currency: str) -> str:
    """Money in words as Turkish documents write it: "Yalnız Kırküçbindörtyüzyirmibeş TL Seksen Kuruş".

    The number is one word (no spaces between its parts), the currency follows the whole part
    and its fraction the fractional part, and "İ" / "I" are capitalised the Turkish way.
    """
    from num2words import num2words

    # The fraction is counted in the currency's smallest unit: 100 kuruş to the TL.
    units = 10 ** amount_precision(currency)
    whole, fraction = divmod(cint(flt(abs(flt(amount)) * units, 0)), units)
    unit, fraction_unit = ("TL", "Kuruş") if currency == "TRY" else (
        currency,
        frappe.get_cached_value("Currency", currency, "fraction") or "",
    )
    parts = ["Yalnız"]
    if whole or not fraction:
        parts += [_turkish_capitalize(num2words(int(whole), lang="tr")), unit]
    if fraction:
        parts += [_turkish_capitalize(num2words(int(fraction), lang="tr")), fraction_unit]
    return " ".join(part for part in parts if part)


def _turkish_capitalize(word: str) -> str:
    """Capitalise the first letter the Turkish way: i -> İ, ı -> I."""
    if not word:
        return word
    first = {"i": "İ", "ı": "I"}.get(word[0], word[0].upper())
    return first + word[1:]


def company_language(company: str) -> str:
    """Language of the company's country: its first official language (CLDR data, via babel)
    that is enabled in Frappe; the system language when none is."""
    from babel.languages import get_official_languages

    country = frappe.get_cached_value("Company", company, "country")
    code = (frappe.get_cached_value("Country", country, "code") or "").upper() if country else ""
    enabled = set(frappe.get_all("Language", filters={"enabled": 1}, pluck="name"))
    for language in get_official_languages(code, de_facto=True) if code else ():
        if language in enabled:
            return language
    return frappe.db.get_single_value("System Settings", "language")


# Records -----------------------------------------------------------------------------------


def _record(doctype: str, values: dict) -> str:
    """Name of an identical record, created if missing. ``values`` has no child tables; a record with rows
    in one (another line's lots or künye numbers) is not identical and is not shared."""
    query = frappe.qb.get_query(doctype, filters=_same_values(doctype, values), fields=["name"], limit=1)
    record = frappe.qb.DocType(doctype)
    for field in frappe.get_meta(doctype).get_table_fields():
        child = frappe.qb.DocType(field.options)
        rows = (
            frappe.qb.from_(child)
            .select(child.name)
            .where((child.parent == record.name) & (child.parenttype == doctype) & (child.parentfield == field.fieldname))
        )
        query = query.where(ExistsCriterion(rows).negate())
    found = query.run(pluck="name")
    return found[0] if found else _insert(doctype, values)


def _same_values(doctype: str, values: dict) -> dict:
    """Filters for the records with exactly ``values`` (child tables aside)."""
    filters = {}
    for df in frappe.get_meta(doctype).fields:
        if df.fieldtype in no_value_fields or df.fieldtype in table_fields:
            continue
        value = values.get(df.fieldname)
        filters[df.fieldname] = value if value not in (None, "") else ["is", "not set"]
    return filters


def _named_record(doctype: str, name: str, values: dict) -> str:
    """Record named by its code (code lists, item identifications), created if missing."""
    if not frappe.db.exists(doctype, name):
        _insert(doctype, values)
    return name


def _insert(doctype: str, values: dict) -> str:
    return frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True).name
