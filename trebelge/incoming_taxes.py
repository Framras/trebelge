# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Taxes of a received e-Fatura -> the tax rows of its draft Purchase Invoice.

One row per tax the e-Fatura states (KDV by rate, withholding by code, other taxes), with what it
states kept read-only on the row ("e-Belge Vergisi"). No setup is needed. A row's account is, in
this order:
1. the one of the company's Item Tax Templates marked "GİB Alış Şablonu" with that rate or code;
2. the one the same tax was last booked to on a submitted Purchase Invoice;
3. for KDV, the account with that rate most used on submitted Purchase Invoices;
4. none: the user chooses it on the draft.

KDV is calculated by its rate (by each line's own, when there are several), as on any invoice, so a
partial return works. Where that does not give the stated amount, the row gets the amount itself.
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, fmt_money

from trebelge.bindings import codes_for
from trebelge.precision import amount_precision

KDV = "0015"
TOLERANCE = 0.05
SUBTOTAL_FIELDS = ["percent", "taxtypecode", "taxschemename", "taxableamount", "taxamount"]


def taxes_from_ubl(inv: Document, lines: list[Document], company: str) -> tuple[list[dict], dict[str, str]]:
    """(tax rows, invoice line -> Item Tax Template)"""
    taxes = stated_taxes(inv)
    templates = _templates(company)
    rows = []
    for tax in taxes:
        tax.account = _account(tax, templates, company)
        stated = [fmt_money(amount, amount_precision(inv.documentcurrencycode), inv.documentcurrencycode) for amount in (tax.taxable, tax.amount)]
        rows.append(
            {
                "category": "Total",
                "add_deduct_tax": "Add",
                "charge_type": "Actual",
                "account_head": tax.account,
                # ERPNext leaves such rows out of the items' tax rates, where an empty account is an error.
                "set_by_item_tax_template": 0 if tax.account else 1,
                "description": tax.label,
                "tax_amount": tax.amount,
                "ebelge_tax": _("{0}: matrah {1}, vergi {2}").format(tax.label, *stated)[:140],
                "ebelge_tax_key": tax.key,
                "ebelge_tax_amount": tax.amount,
            }
        )
    kdv = [(tax, row) for tax, row in zip(taxes, rows) if tax.code == KDV and tax.account]
    for tax, row in kdv:
        row.update({"charge_type": "On Net Total", "rate": tax.percent if len(kdv) == 1 else 0, "tax_amount": 0})
    if len(kdv) < 2:
        return rows, {}
    by_rate = {
        tax.percent: next((t.name for t in templates if t.rates == {tax.account: tax.percent}), None) for tax, _row in kdv
    }
    return rows, {line: by_rate[rate] for line, rate in _line_rates(lines).items() if by_rate.get(rate)}


def keep_stated_taxes(pi: Document) -> None:
    """The saved draft has the taxes the e-Fatura states and no others: the items' own tax templates
    may have changed a rate or added an account."""
    wrong = [row for row in pi.taxes if differs(row)]
    for row in wrong:
        row.update({"charge_type": "Actual", "rate": 0, "tax_amount": flt(row.ebelge_tax_amount)})
    if wrong:
        pi.save()


def ignore_item_template_taxes(doc: Document, method=None) -> None:
    """before_validate on Purchase Invoice: picking an item on a draft made from an e-Fatura adds the
    accounts of the item's own tax template; they count 0, the e-Fatura's taxes are already there."""
    if not doc.get("ebelge_taxes"):
        return
    doc.append_taxes_from_item_tax_template()
    for row in doc.taxes:
        if row.set_by_item_tax_template and not row.ebelge_tax:
            row.update({"charge_type": "Actual", "rate": 0, "tax_amount": 0})


def differs(row: Document) -> bool:
    """Is the tax row's amount another than the e-Fatura's (0 for a tax it does not have)?"""
    return abs(flt(row.tax_amount) - flt(row.ebelge_tax_amount)) > TOLERANCE


# What the e-Fatura states -----------------------------------------------------------------------


def stated_taxes(inv: Document) -> list:
    """The invoice's taxes other than 0: {key, code, percent, label, taxable, amount}; withheld ones negative."""
    found: dict[str, frappe._dict] = {}
    precision = amount_precision(inv.documentcurrencycode)
    for table, sign in (("taxtotal", 1), ("withholdingtaxtotal", -1)):
        for row in inv.get(table):
            for subtotal in _subtotals(row.taxtotal):
                if not flt(subtotal.taxamount):
                    continue
                code = subtotal.taxtypecode or KDV
                key = f"{code}-{flt(subtotal.percent):g}"
                name = "KDV" if code == KDV else subtotal.taxschemename or code
                if sign < 0:
                    name = _("Tevkifat {0}").format(code)
                tax = found.setdefault(
                    key,
                    frappe._dict(
                        key=key, code=code, percent=flt(subtotal.percent), taxable=0.0, amount=0.0,
                        label=f"{name} %{flt(subtotal.percent):g}",
                    ),
                )
                tax.taxable = flt(tax.taxable + flt(subtotal.taxableamount), precision)
                tax.amount = flt(tax.amount + sign * flt(subtotal.taxamount), precision)
    return list(found.values())


def _subtotals(total_name: str) -> list:
    total = frappe.get_doc("UBL TR TaxTotal", total_name)
    return [
        frappe.db.get_value("UBL TR TaxSubtotal", row.taxsubtotal, SUBTOTAL_FIELDS, as_dict=True)
        for row in total.taxsubtotal
    ]


def _line_rates(lines: list[Document]) -> dict[str, float]:
    """Invoice line -> its KDV rate, for lines that state one."""
    rates = {}
    for line in lines:
        for row in line.taxsubtotals:
            subtotal = frappe.db.get_value("UBL TR TaxSubtotal", row.taxsubtotal, ["percent", "taxtypecode"], as_dict=True)
            if (subtotal.taxtypecode or KDV) == KDV:
                rates[line.name] = flt(subtotal.percent)
    return rates


# Accounts and templates -------------------------------------------------------------------------


def _templates(company: str) -> list:
    """The company's Item Tax Templates with their rates: account -> rate."""
    templates = frappe.get_all(
        "Item Tax Template",
        filters={"company": company, "disabled": 0},
        fields=["name", "gib_purchase_template"],
        order_by="gib_purchase_template desc, name",
    )
    withholding = codes_for("UBL TR Withholdingtaxcode", "Item Tax Template", [t.name for t in templates])
    rates = defaultdict(dict)
    for row in frappe.get_all(
        "Item Tax Template Detail",
        filters={"parent": ["in", [t.name for t in templates]], "parenttype": "Item Tax Template"},
        fields=["parent", "tax_type", "tax_rate"],
    ):
        rates[row.parent][row.tax_type] = flt(row.tax_rate)
    for template in templates:
        template.rates = rates[template.name]
        template.withholding_code = withholding.get(template.name)
    return templates


def _account(tax, templates: list, company: str) -> str | None:
    withheld = tax.amount < 0
    marked = {
        account
        for template in templates
        if template.gib_purchase_template and (tax.code == KDV or withheld)
        for account, rate in template.rates.items()
        if (rate < 0 and template.withholding_code == tax.key if withheld else rate == tax.percent)
    }
    if len(marked) == 1:
        return marked.pop()
    return _last_account(tax.key, company) or (_usual_account(tax.percent, company) if tax.code == KDV else None)


def _last_account(key: str, company: str) -> str | None:
    found = frappe.db.sql(
        """select tax.account_head from `tabPurchase Taxes and Charges` tax
        join `tabPurchase Invoice` pi on pi.name = tax.parent and tax.parenttype = 'Purchase Invoice'
        join `tabAccount` account on account.name = tax.account_head and account.disabled = 0
        where tax.ebelge_tax_key = %s and pi.company = %s and pi.docstatus = 1 and pi.is_return = 0
        order by pi.creation desc limit 1""",
        (key, company),
    )
    return found[0][0] if found else None


def _usual_account(rate: float, company: str) -> str | None:
    found = frappe.db.sql(
        """select tax.account_head from `tabPurchase Taxes and Charges` tax
        join `tabPurchase Invoice` pi on pi.name = tax.parent and tax.parenttype = 'Purchase Invoice'
        join `tabAccount` account on account.name = tax.account_head and account.disabled = 0
        where account.tax_rate = %s and pi.company = %s and pi.docstatus = 1 and pi.is_return = 0
            and tax.tax_amount > 0
        group by tax.account_head order by count(*) desc limit 1""",
        (rate, company),
    )
    return found[0][0] if found else None
