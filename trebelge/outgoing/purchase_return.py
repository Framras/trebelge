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
  The withholding is either an Item Tax Template's negative row, or (a Purchase Invoice made from a
  received e-Fatura) a tax row typed as an amount: its code and percentage are then the ones the
  original's e-Fatura stated on that row ("e-Belge Vergisi"), and it applies to every line.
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
from trebelge.notes import ebelge_notes
from trebelge.outgoing.sales_invoice import (
    CUSTOMIZATION_ID,
    INVOICE_ID,
    RETURN_PROFILES,
    UBL_VERSION,
    _check_withholding_rates,
    _exemptions,
    _insert,
    _invoice_line,
    add_document_discount,
    _line_taxes,
    _notes,
    _party,
    _price,
    _supplier_party,
    _tax_total,
    _currency_code,
    company_currency,
    _unit_code,
    _withholdings,
    add_sending_type,
)
from trebelge.party import supplier_address
from trebelge.precision import amount_precision, smallest_fraction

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
    amount_rows, stated = _amount_withholdings(pi)
    if amount_rows:
        if withholdings:
            frappe.throw(_("{0}: tevkifat hem kalem vergi şablonunda hem tutar olarak girilmiş.").format(pi.name))
        withholdings = {item.name: stated for item in pi.items}
    invoice_type = _check(pi, invoice_id, profile_id, exemptions, withholdings, amount_rows)
    original_id, original_date = original_invoice(pi)
    line_taxes = _line_taxes(pi, exemptions, skip=amount_rows)
    if invoice_type == WITHHOLDING_RETURN:
        _collected_only(pi, line_taxes, withholdings, amount_rows)

    currency = _currency_code(pi.currency)
    pi.flags.ebelge_currency_code = currency  # read by every line (_invoice_line)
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
            "note": [{"note": n} for n in ebelge_notes(pi, _notes(pi, line_taxes))],
        }
    )
    add_sending_type(invoice, pi, profile_id)
    target = _currency_code(company_currency(pi))
    if currency != target:
        invoice.update(
            {
                "pricingsourcecurrencycode": currency,
                "pricingtargetcurrencycode": target,
                "pricingcalculationrate": pi.conversion_rate,
                "pricingcurrencydate": pi.posting_date,
            }
        )
    reference = _insert(
        "UBL TR DocumentReference",
        {"id": original_id, "issuedate": str(original_date), "documenttypecode": "IADE"},
    )
    invoice.append("billingreference", {"billingreference": _insert("UBL TR BillingReference", {"invoice": reference})})

    precision = amount_precision(pi.currency)
    line_total = 0.0
    for item in pi.items:
        line, amount = _invoice_line(pi, item, line_taxes[item.name])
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
    invoice.append("taxtotal", {"taxtotal": _tax_total(pi, line_taxes)})
    tax_inclusive = abs(flt(pi.net_total, precision)) + sum(
        abs(t["tax"]) for taxes in line_taxes.values() for t in taxes
    )
    payable = abs(flt(pi.rounded_total or pi.grand_total, precision))
    if abs(flt(tax_inclusive - abs(flt(pi.grand_total, precision)), precision)) > smallest_fraction(pi.currency):
        frappe.throw(
            _("{0}: genel toplam {1}, e-belgedeki vergiler dahil tutardan ({2}) farklı.").format(
                pi.name, abs(flt(pi.grand_total, precision)), flt(tax_inclusive, precision)
            )
        )
    document_discount = add_document_discount(invoice, pi, line_total, currency)
    for field, value in (
        ("lineextensionamount", line_total),
        ("allowancetotalamount", document_discount),
        ("taxexclusiveamount", pi.net_total),
        ("taxinclusiveamount", tax_inclusive),
        ("payableroundingamount", pi.rounding_adjustment),
        ("payableamount", payable),
    ):
        invoice.set(field, abs(flt(value, precision)))
        invoice.set(f"{field}currencyid", currency)
    invoice.insert(ignore_permissions=True)
    return invoice.name


# Checks ------------------------------------------------------------------------------------


def _check(
    pi: Document,
    invoice_id: str,
    profile_id: str,
    exemptions: dict[str, dict],
    withholdings: dict[str, dict],
    amount_rows: set[str] = frozenset(),
) -> str:
    """Refuse what cannot be sent; return IADE or TEVKIFATIADE. ``amount_rows``: withholding rows typed
    as an amount whose code and percentage the original's e-Fatura states (``_amount_withholdings``)."""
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
        if tax.charge_type == "Actual" and tax.name not in amount_rows and flt(tax.tax_amount) * flt(pi.net_total) < 0:
            frappe.throw(
                _(
                    "Satır {0} ({1}): tutar olarak girilen tevkifatın oranı bilinmiyor; asıl faturada "
                    "e-Faturadan gelen tevkifat satırı yok. Tevkifat kalem vergi şablonunda eksi oranla girilmeli."
                ).format(tax.idx, tax.description or tax.account_head)
            )
    if withholdings and exemptions:
        frappe.throw(_("Bir iade faturasında hem tevkifat hem muafiyet kodu olamaz."))
    negative = {row.item_row for row in pi.get("item_wise_tax_details") or [] if flt(row.rate) < 0}
    unexplained = [str(item.idx) for item in pi.items if item.name in negative and item.name not in withholdings]
    if unexplained:
        frappe.throw(
            _("Kalem {0}: eksi oranlı vergi satırı var ama kalem vergi şablonu bir GİB tevkifat koduna bağlı değil (GİB Kod Listeleri → Tevkifat).").format(
                ", ".join(unexplained)
            )
        )
    if withholdings:
        if not amount_rows:
            _check_withholding_rates(pi, withholdings)
        return WITHHOLDING_RETURN
    return RETURN


# Lines and parties -------------------------------------------------------------------------


def _amount_withholdings(pi: Document) -> tuple[set[str], dict | None]:
    """Withholding typed as an amount (a row against the KDV's sign): the return's rows and the
    {"code", "percent"} the original invoice's e-Fatura stated on the same row. None known (a row
    not from an e-Fatura): no rows, and ``_check`` refuses as before."""
    rows = [tax for tax in pi.taxes if tax.charge_type == "Actual" and flt(tax.tax_amount) * flt(pi.net_total) < 0]
    if not rows or not pi.return_against:
        return set(), None
    original = {
        (row.idx, row.account_head): row
        for row in frappe.get_all(
            "Purchase Taxes and Charges",
            filters={"parent": pi.return_against, "parenttype": "Purchase Invoice"},
            fields=["idx", "account_head", "ebelge_tax_key", "ebelge_tax_amount"],
        )
    }
    stated = set()
    for tax in rows:
        source = original.get((tax.idx, tax.account_head))
        if not source or not source.ebelge_tax_key or flt(source.ebelge_tax_amount) >= 0:
            return set(), None
        code, _sep, percent = source.ebelge_tax_key.rpartition("-")
        stated.add((code, flt(percent)))
    if len(stated) > 1:
        frappe.throw(
            _("{0}: asıl faturada birden çok tevkifat kodu var ({1}); kalemlere dağıtılamaz.").format(
                pi.return_against, ", ".join(sorted(code for code, _percent in stated))
            )
        )
    code, percent = stated.pop()
    return {tax.name for tax in rows}, {"code": code, "percent": percent}


def _collected_only(
    pi: Document, line_taxes: dict[str, list[dict]], withholdings: dict[str, dict], amount_rows: set[str] = frozenset()
) -> None:
    """Each line's KDV becomes the part the seller collected (KDV - withheld); other taxes (ÖTV) are
    not withheld. Also used for a Sales Invoice return of a withholding invoice (sales_invoice)."""
    precision = amount_precision(pi.currency)
    rows = []
    for name, taxes in line_taxes.items():
        withholding = withholdings.get(name)
        for tax in taxes:
            tax["taxable"], tax["tax"] = abs(tax["taxable"]), abs(tax["tax"])
            kdv = tax.get("type", "0015") == "0015"
            tax["withheld"] = flt(tax["tax"] * withholding["percent"] / 100, precision) if withholding and kdv else 0.0
            if tax["withheld"]:
                rows.append(tax)
    deferrals = {row.tax_row for row in pi.get("item_wise_tax_details") or [] if flt(row.rate) < 0} | set(amount_rows)
    header = abs(
        sum(flt(tax.tax_amount_after_discount_amount, precision) for tax in pi.taxes if tax.name in deferrals)
    )
    difference = flt(header - sum(tax["withheld"] for tax in rows), precision)
    if abs(difference) > smallest_fraction(pi.currency) * max(len(rows), 1):
        frappe.throw(_("Tevkifat satırlarının toplamı kalemlerden {0} farklı.").format(difference))
    if difference and rows:
        largest = max(rows, key=lambda tax: tax["withheld"])
        largest["withheld"] = flt(largest["withheld"] + difference, precision)
    for taxes in line_taxes.values():
        for tax in taxes:
            tax["tax"] = flt(tax["tax"] - tax.pop("withheld"), precision)


def _supplier_as_customer(pi: Document) -> str:
    """The supplier, as the buyer of the return invoice."""
    supplier = frappe.get_cached_doc("Supplier", pi.supplier)
    address = supplier_address(pi.supplier, pi.supplier_address)
    if not address:
        frappe.throw(_("{0} tedarikçisinin adresi yok; tedarikçi kartında adres seçin.").format(pi.supplier))
    return _party(
        tax_id=supplier.tax_id,
        name=pi.supplier_name or supplier.supplier_name,
        address=address,
        tax_office=supplier.get("vergi_dairesi"),
        telephone=pi.get("contact_mobile"),
        email=pi.get("contact_email"),
        label=_("Tedarikçi {0}").format(pi.supplier),
    )
