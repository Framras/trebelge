# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Purchase Invoice return (debit note) -> UBL TR Invoice: the return invoice to the supplier.

In Turkish practice the party that returns goods issues the return invoice. When the company returns
purchased goods, the ERPNext Purchase Invoice return becomes an e-Fatura (TEMELFATURA, supplier
registered for e-Fatura) or e-Arşiv invoice from the company to the supplier:
- AccountingSupplierParty = the company, AccountingCustomerParty = the supplier;
- BillingReference = the supplier's invoice being returned: the original Purchase Invoice's
  "Supplier Invoice No" and date, document type IADE;
- type IADE, or TEVKIFATIADE when lines carry a withholding (Item Tax Template "GİB Tevkifat
  Kodu"). A TEVKIFATIADE shows on each line the original KDV rate but only the KDV the supplier
  collected (KDV - withheld part), and no WithholdingTaxTotal (GİB schematron); the payable
  amount is net + that KDV, as on the debit note.
Lines, taxes and totals are written as for Sales Invoices (``sales_invoice``).
"""

from __future__ import annotations

import uuid

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_time

from trebelge.closed import refuse_closed
from trebelge.codelists import validate_for_production
from trebelge.outgoing.sales_invoice import (
    COMPANY_CURRENCY,
    CUSTOMIZATION_ID,
    INVOICE_ID,
    LINE_ROUNDING_TOLERANCE,
    PRECISION,
    RETURN_PROFILES,
    UBL_VERSION,
    _check_withholding_rates,
    _exemptions,
    _insert,
    _invoice_line,
    _line_taxes,
    _notes,
    _party,
    _price,
    _supplier_party,
    _tax_total,
    _unit_code,
    _withholdings,
    add_sending_type,
)

RETURN = "IADE"
WITHHOLDING_RETURN = "TEVKIFATIADE"


def return_profile(pi: Document) -> str:
    """e-Fatura (TEMELFATURA) to a supplier registered for e-Fatura, else e-Arşiv."""
    if frappe.db.get_value("Supplier", pi.supplier, "is_efatura_user"):
        return "TEMELFATURA"
    return "EARSIVFATURA"


def original_invoice(pi: Document) -> tuple[str, object]:
    """(number, date) of the supplier's invoice the return is against."""
    bill_no, bill_date = frappe.db.get_value(
        "Purchase Invoice", pi.return_against, ["bill_no", "bill_date"]
    ) or (None, None)
    number = (bill_no or "").strip()
    if not INVOICE_ID.match(number):
        frappe.throw(
            _(
                "İade edilen {0} alış faturasının tedarikçi fatura numarası (Supplier Invoice No) "
                "16 karakterlik e-belge numarası olmalı: {1}."
            ).format(pi.return_against, number or "-")
        )
    if not bill_date:
        frappe.throw(_("İade edilen {0} alış faturasının tedarikçi fatura tarihi girilmemiş.").format(pi.return_against))
    return number, bill_date


def make_ubl_purchase_return(
    purchase_invoice: str, invoice_id: str, profile_id: str, ettn: str | None = None
) -> str:
    """Create the UBL TR Invoice for a submitted Purchase Invoice return and return its UUID."""
    pi: Document = frappe.get_doc("Purchase Invoice", purchase_invoice)
    refuse_closed(pi)
    exemptions = _exemptions(pi)
    withholdings = _withholdings(pi)
    invoice_type = _check(pi, invoice_id, profile_id, exemptions, withholdings)
    original_id, original_date = original_invoice(pi)
    line_taxes = _line_taxes(pi, exemptions)
    if invoice_type == WITHHOLDING_RETURN:
        _collected_only(pi, line_taxes, withholdings)

    currency = pi.currency
    invoice = frappe.get_doc(
        {
            "doctype": "UBL TR Invoice",
            "uuid": ettn or str(uuid.uuid4()).upper(),
            "ublversionid": UBL_VERSION,
            "customizationid": CUSTOMIZATION_ID,
            "profileid": profile_id,
            "id": invoice_id,
            "copyindicator": "false",
            "issuedate": pi.posting_date,
            "issuetime": get_time(pi.posting_time).strftime("%H:%M:%S"),
            "invoicetypecode": invoice_type,
            "documentcurrencycode": currency,
            "linecountnumeric": len(pi.items),
            "accountingsupplierparty": _supplier_party(pi),
            "accountingcustomerparty": _supplier_as_customer(pi),
            "note": [{"note": n} for n in _notes(pi, line_taxes)],
        }
    )
    add_sending_type(invoice, pi, profile_id)
    if currency != COMPANY_CURRENCY:
        invoice.update(
            {
                "pricingsourcecurrencycode": currency,
                "pricingtargetcurrencycode": COMPANY_CURRENCY,
                "pricingcalculationrate": pi.conversion_rate,
                "pricingcurrencydate": pi.posting_date,
            }
        )
    reference = _insert(
        "UBL TR DocumentReference",
        {"id": original_id, "issuedate": str(original_date), "documenttypecode": "IADE"},
    )
    invoice.append("billingreference", {"billingreference": _insert("UBL TR BillingReference", {"invoice": reference})})

    gross_total = allowance_total = 0.0
    for item in pi.items:
        line, gross, allowance = _invoice_line(pi, item, line_taxes[item.name])
        gross_total += gross
        allowance_total += allowance
        invoice.append(
            "invoicelinesummary",
            {
                "itemname": item.item_name,
                "invoiced": f"{abs(item.qty)} {_unit_code(item)}",
                "price": f"{_price(item)[0]} {currency}",
                "lineextension": f"{abs(flt(item.net_amount, PRECISION))} {currency}",
                "invoiceline": line,
            },
        )
    invoice.append("taxtotal", {"taxtotal": _tax_total(pi, line_taxes)})
    tax_inclusive = abs(flt(pi.net_total, PRECISION)) + sum(
        abs(t["tax"]) for taxes in line_taxes.values() for t in taxes
    )
    payable = abs(flt(pi.rounded_total or pi.grand_total, PRECISION))
    if abs(flt(tax_inclusive - abs(flt(pi.grand_total, PRECISION)), PRECISION)) > LINE_ROUNDING_TOLERANCE:
        frappe.throw(
            _("{0}: genel toplam {1}, e-belgedeki vergiler dahil tutardan ({2}) farklı.").format(
                pi.name, abs(flt(pi.grand_total, PRECISION)), flt(tax_inclusive, PRECISION)
            )
        )
    for field, value in (
        ("lineextensionamount", gross_total),
        ("allowancetotalamount", allowance_total),
        ("taxexclusiveamount", pi.net_total),
        ("taxinclusiveamount", tax_inclusive),
        ("payableroundingamount", pi.rounding_adjustment),
        ("payableamount", payable),
    ):
        invoice.set(field, abs(flt(value, PRECISION)))
        invoice.set(f"{field}currencyid", currency)
    invoice.insert(ignore_permissions=True)
    return invoice.name


# Checks ------------------------------------------------------------------------------------


def _check(
    pi: Document, invoice_id: str, profile_id: str, exemptions: dict[str, dict], withholdings: dict[str, dict]
) -> str:
    """Refuse what cannot be sent; return IADE or TEVKIFATIADE."""
    if pi.docstatus != 1:
        frappe.throw(_("{0} onaylanmamış; e-belgesi oluşturulamaz.").format(pi.name))
    if not pi.is_return or not pi.return_against:
        frappe.throw(_("{0} bir alış iadesi değil; yalnız iade (borç dekontu) tedarikçiye fatura edilir.").format(pi.name))
    if profile_id not in RETURN_PROFILES:
        frappe.throw(
            _("İade faturası {0} senaryosuyla gönderilemez; {1} kullanılmalı.").format(
                profile_id, ", ".join(RETURN_PROFILES)
            )
        )
    validate_for_production("ProfileID", profile_id)
    if not INVOICE_ID.match(invoice_id or "") or invoice_id[3:7] != str(pi.posting_date)[:4]:
        frappe.throw(
            _("Fatura numarası {0} geçersiz: 3 karakter, fatura yılı ve 9 haneli sıra olmalı.").format(invoice_id)
        )
    if not pi.taxes:
        frappe.throw(_("{0} iadesinde KDV satırı yok.").format(pi.name))
    for tax in pi.taxes:
        if tax.charge_type not in ("On Net Total", "Actual") or tax.get("add_deduct_tax") == "Deduct":
            frappe.throw(
                _(
                    "Satır {0} ({1}): yalnız net toplam üzerinden ya da tutar olarak eklenen KDV "
                    "destekleniyor; tevkifat kalem vergi şablonunda eksi oranla girilmeli."
                ).format(tax.idx, tax.description or tax.account_head)
            )
        if tax.charge_type == "Actual" and flt(tax.tax_amount) * flt(pi.net_total) < 0:
            frappe.throw(
                _(
                    "Satır {0} ({1}): tutar olarak girilen tevkifat iade e-faturasına yazılamaz; "
                    "tevkifat kalem vergi şablonunda eksi oranla girilmeli."
                ).format(tax.idx, tax.description or tax.account_head)
            )
    if withholdings and exemptions:
        frappe.throw(_("Bir iade faturasında hem tevkifat hem muafiyet kodu olamaz."))
    negative = {row.item_row for row in pi.get("item_wise_tax_details") or [] if flt(row.rate) < 0}
    unexplained = [str(item.idx) for item in pi.items if item.name in negative and item.name not in withholdings]
    if unexplained:
        frappe.throw(
            _("Kalem {0}: eksi oranlı vergi satırı var ama kalem vergi şablonunda GİB tevkifat kodu yok.").format(
                ", ".join(unexplained)
            )
        )
    if withholdings:
        _check_withholding_rates(pi, withholdings)
        return WITHHOLDING_RETURN
    return RETURN


# Lines and parties -------------------------------------------------------------------------


def _collected_only(pi: Document, line_taxes: dict[str, list[dict]], withholdings: dict[str, dict]) -> None:
    """Each line's KDV becomes the part the supplier collected (KDV - withheld)."""
    rows = []
    for name, taxes in line_taxes.items():
        withholding = withholdings.get(name)
        for tax in taxes:
            tax["taxable"], tax["tax"] = abs(tax["taxable"]), abs(tax["tax"])
            tax["withheld"] = flt(tax["tax"] * withholding["percent"] / 100, PRECISION) if withholding else 0.0
            if tax["withheld"]:
                rows.append(tax)
    deferrals = {row.tax_row for row in pi.get("item_wise_tax_details") or [] if flt(row.rate) < 0}
    header = abs(
        sum(flt(tax.tax_amount_after_discount_amount, PRECISION) for tax in pi.taxes if tax.name in deferrals)
    )
    difference = flt(header - sum(tax["withheld"] for tax in rows), PRECISION)
    if abs(difference) > LINE_ROUNDING_TOLERANCE * max(len(rows), 1):
        frappe.throw(_("Tevkifat satırlarının toplamı kalemlerden {0} farklı.").format(difference))
    if difference and rows:
        largest = max(rows, key=lambda tax: tax["withheld"])
        largest["withheld"] = flt(largest["withheld"] + difference, PRECISION)
    for taxes in line_taxes.values():
        for tax in taxes:
            tax["tax"] = flt(tax["tax"] - tax.pop("withheld"), PRECISION)


def _supplier_as_customer(pi: Document) -> str:
    """The supplier, as the buyer of the return invoice."""
    supplier = frappe.get_cached_doc("Supplier", pi.supplier)
    if not pi.supplier_address:
        frappe.throw(_("{0} iadesinde tedarikçi adresi seçilmemiş.").format(pi.name))
    return _party(
        tax_id=supplier.tax_id,
        name=pi.supplier_name or supplier.supplier_name,
        address=pi.supplier_address,
        tax_office=supplier.get("vergi_dairesi"),
        telephone=pi.get("contact_mobile"),
        email=pi.get("contact_email"),
        label=_("Tedarikçi {0}").format(pi.supplier),
    )
