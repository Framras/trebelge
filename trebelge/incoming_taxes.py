# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Taxes of a received e-Fatura -> the tax rows of its draft Purchase Invoice.

One row per tax the e-Fatura states (KDV by rate, withholding by code, other taxes), with what it
states kept read-only on the row ("e-Belge Vergisi"). No setup is needed. A row's account is, in
this order:
1. the one of the company's purchase templates (listed on Items only under tax categories whose
   e-Belge Yönü is Alış, trebelge.tax_direction) with that rate or code;
2. the one the same tax was last booked to on a submitted Purchase Invoice;
3. for KDV, the account with that rate most used on submitted Purchase Invoices;
4. none: the user chooses it on the draft.
KDV paid is an asset to deduct. An account ERPNext keeps under liabilities (Root Type) is for the KDV of
sales: 2 and 3 never give it, nor does 1 when a purchase template has another. A template that books KDV
to one is not offered either, unless it is a purchase template. The user can still choose both.

KDV is calculated by its rate (by each line's own, when there are several), as on any invoice, so a
partial return works. Where that does not give the stated amount, the row gets the amount itself.
A line's Item Tax Template is the one the user chose for it, else the one whose rows satisfy all of
the line's (GİB tax code, rate) pairs (``offered_templates``); of several, the one ERPNext gives the
line's item for the draft's tax category, else the only purchase template. The chosen template's account books
that rate. When the e-Fatura's line amounts include KDV (against
UBL-TR, but its totals show it), the KDV rows are marked "included in the rate".
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, fmt_money

from trebelge.bindings import codes_for
from trebelge.company_format import number_format
from trebelge.precision import amount_precision

KDV = "0015"
LIABILITY = "Liability"
TOLERANCE = 0.05
SUBTOTAL_FIELDS = ["percent", "taxtypecode", "taxschemename", "taxableamount", "taxamount"]


def taxes_from_ubl(
    inv: Document,
    lines: list[Document],
    company: str,
    chosen: dict[str, str | None] | None = None,
    items: dict[str, str | None] | None = None,
    tax_category: str | None = None,
) -> tuple[list[dict], dict[str, str]]:
    """(tax rows, invoice line -> Item Tax Template)

    ``chosen``: invoice line -> the Item Tax Template the user picked for it. It is the line's
    template, and its account for the line's KDV rate is the account of that KDV row.
    ``items`` (invoice line -> Item) and ``tax_category`` (the draft's): for the other lines, the
    template ERPNext gives the item for that category is offered first (``suggested_templates``).
    """
    taxes = stated_taxes(inv)
    templates = _templates(company)
    chosen = {line: template for line, template in (chosen or {}).items() if template}
    line_rates = _line_rates(lines)
    picked = _chosen_accounts(chosen, line_rates, templates)
    included = kdv_included(inv, lines, taxes)
    rows = []
    for tax in taxes:
        tax.account = (picked.get(tax.percent) if _is_kdv(tax) else None) or _account(tax, templates, company)
        stated = [fmt_money(amount, amount_precision(inv.documentcurrencycode), inv.documentcurrencycode, format=number_format(company)) for amount in (tax.taxable, tax.amount)]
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
    kdv = [(tax, row) for tax, row in zip(taxes, rows) if _is_kdv(tax) and tax.account]
    for tax, row in kdv:
        row.update(
            {
                "charge_type": "On Net Total",
                "rate": tax.percent if len(kdv) == 1 else 0,
                "tax_amount": 0,
                "included_in_print_rate": 1 if included else 0,
            }
        )
    suggested = suggested_templates(
        company, [line.name for line in lines if line.name not in chosen], items=items, tax_category=tax_category
    )
    return rows, {**suggested, **chosen}


def suggested_templates(
    company: str, lines: list[str], items: dict[str, str | None] | None = None, tax_category: str | None = None
) -> dict[str, str]:
    """Invoice line -> the Item Tax Template offered for it: the only one of the company's templates
    whose rows satisfy all of the line's (GİB tax code, rate) pairs; of several, the one ERPNext gives
    the line's item (``items``) for ``tax_category``, else the only purchase template (e-Belge Yönü
    Alış). Otherwise none: the user selects. For the user to check or change before the Purchase
    Invoice is made."""
    from trebelge.tax_direction import item_template

    found = {}
    for line, names in offered_templates(company, lines).items():
        purchase = [name for name, is_purchase in names if is_purchase]
        if len(names) == 1:
            found[line] = names[0][0]
            continue
        own = item_template((items or {}).get(line), company, tax_category)
        if own in {name for name, _purchase in names}:
            found[line] = own
        elif len(purchase) == 1:
            found[line] = purchase[0]
    return found


def offered_templates(company: str, lines: list[str]) -> dict[str, list[tuple[str, int]]]:
    """``matching_templates`` without those that book KDV to a sales account and are no purchase template."""
    matches = matching_templates(company, lines)
    sales = _sales_kdv_templates({name for names in matches.values() for name, purchase in names if not purchase})
    found = {line: [(name, purchase) for name, purchase in names if name not in sales] for line, names in matches.items()}
    return {line: names for line, names in found.items() if names}


def _sales_kdv_templates(names: set[str]) -> set[str]:
    """Those of the templates with a KDV row on a liability account."""
    if not names:
        return set()
    rows = frappe.get_all(
        "Item Tax Template Detail",
        filters={"parent": ["in", sorted(names)], "parenttype": "Item Tax Template", "gib_tax_code": KDV, "tax_rate": [">=", 0]},
        fields=["parent", "tax_type"],
    )
    sales = _sales_kdv_accounts({row.tax_type for row in rows})
    return {row.parent for row in rows if row.tax_type in sales}


def _sales_kdv_accounts(accounts: set[str]) -> set[str]:
    if not accounts:
        return set()
    return set(frappe.get_all("Account", filters={"name": ["in", sorted(accounts)], "root_type": LIABILITY}, pluck="name"))


def matching_templates(company: str, lines: list[str]) -> dict[str, list[tuple[str, int]]]:
    """Invoice line -> [(template, is a purchase template)] of the company's templates whose
    (GİB tax code, rate) pairs are exactly the line's."""
    signatures = line_signatures(lines)
    if not signatures:
        return {}
    templates = template_signatures(company)
    found = {}
    for line, pairs in signatures.items():
        names = [(name, purchase) for name, (purchase, template_pairs) in templates.items() if template_pairs == pairs]
        if names:
            found[line] = names
    return found


def line_signatures(lines: list[str]) -> dict[str, frozenset]:
    """Invoice line -> the (GİB tax code, rate) pairs it states: each of its taxes (TaxTotal) with its
    percent, and each withholding (WithholdingTaxTotal) with its withholding code and the percent of
    the KDV withheld as a negative rate, as ERPNext writes a withholding (624 %20 -> ("624", -20))."""
    if not lines:
        return {}
    links = frappe.get_all(
        "UBL TR TaxSubtotals", filters={"parent": ["in", lines], "parenttype": "UBL TR InvoiceLine"}, fields=["parent", "taxsubtotal"]
    )
    totals = frappe.get_all(
        "UBL TR TaxTotals",
        filters={"parent": ["in", lines], "parenttype": "UBL TR InvoiceLine", "parentfield": "withholdingtaxtotal"},
        fields=["parent", "taxtotal"],
    )
    line_of_total = {total.taxtotal: total.parent for total in totals}
    if line_of_total:
        links += [
            frappe._dict(parent=line_of_total[row.parent], taxsubtotal=row.taxsubtotal, withheld=True)
            for row in frappe.get_all(
                "UBL TR TaxSubtotals",
                filters={"parent": ["in", list(line_of_total)], "parenttype": "UBL TR TaxTotal"},
                fields=["parent", "taxsubtotal"],
            )
        ]
    subtotals = {
        row.name: row
        for row in frappe.get_all(
            "UBL TR TaxSubtotal",
            filters={"name": ["in", [link.taxsubtotal for link in links] or [""]]},
            fields=["name", "percent", "taxtypecode"],
        )
    }
    pairs = defaultdict(set)
    for link in links:
        subtotal = subtotals.get(link.taxsubtotal)
        if subtotal:
            percent = -flt(subtotal.percent) if link.get("withheld") else subtotal.percent
            pairs[link.parent].add((subtotal.taxtypecode or KDV, _rate(percent)))
    return {line: frozenset(found) for line, found in pairs.items()}


def template_signatures(company: str) -> dict[str, tuple[int, frozenset]]:
    """Item Tax Template -> (is a purchase template, its (GİB tax code, rate) pairs), for the
    company's templates whose every row has a GİB tax code. A withholding row carries its
    withholding code and the negative percent of the KDV withheld (624 %20: -20)."""
    from trebelge.tax_direction import purchase_templates

    names = frappe.get_all("Item Tax Template", filters={"company": company, "disabled": 0}, pluck="name")
    if not names:
        return {}
    purchase = purchase_templates(names)
    templates = {name: int(name in purchase) for name in names}
    rows = defaultdict(list)
    for row in frappe.get_all(
        "Item Tax Template Detail",
        filters={"parent": ["in", list(templates)], "parenttype": "Item Tax Template", "not_applicable": 0},
        fields=["parent", "tax_rate", "gib_tax_code"],
    ):
        rows[row.parent].append(row)
    return {
        name: (templates[name], frozenset((row.gib_tax_code, _rate(row.tax_rate)) for row in template_rows))
        for name, template_rows in rows.items()
        if all(row.gib_tax_code for row in template_rows)
    }


def _rate(value) -> float:
    return flt(value, 4)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def template_query(doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict) -> list:
    """Item Tax Template search on a received line: the templates that satisfy the line's (GİB tax
    code, rate) pairs; when none does, all the company's templates, for the user to select."""
    company, line = filters.get("company"), filters.get("ubl_line")
    frappe.has_permission("Item Tax Template", "read", throw=True)
    from trebelge.tax_direction import purchase_templates

    names = [name for name, _purchase in matching_templates(company, [line]).get(line, [])] if line else []
    conditions = {"company": company, "disabled": 0}
    if names:
        conditions["name"] = ["in", names]
    found = frappe.get_list(
        "Item Tax Template",
        filters=conditions,
        or_filters={"name": ["like", f"%{txt}%"], "title": ["like", f"%{txt}%"]},
        fields=["name", "title"],
        order_by="name",
        limit_start=start,
        limit_page_length=page_len,
        as_list=True,
    )
    purchase = purchase_templates(row[0] for row in found)
    return sorted(found, key=lambda row: row[0] not in purchase)  # purchase templates first


def kdv_included(inv: Document, lines: list[Document], taxes: list) -> bool:
    """Does the e-Fatura state its line amounts with KDV included?

    UBL-TR states line amounts without KDV; some senders include it. Their own totals show it: the
    tax-inclusive amount is the sum of the lines and no more than the tax-exclusive amount,
    though KDV is stated.
    """
    # Equal up to the rounding of one amount: the currency's Smallest Currency Fraction Value.
    fraction = _smallest_fraction(inv.documentcurrencycode)
    if sum(tax.amount for tax in taxes if _is_kdv(tax)) <= fraction:
        return False
    lines_total = sum(flt(line.lineextensionamount) for line in lines)
    inclusive = flt(inv.get("taxinclusiveamount"))
    return (
        inclusive > fraction
        and abs(flt(inclusive - lines_total, amount_precision(inv.documentcurrencycode))) <= fraction
        and abs(flt(inclusive - flt(inv.get("taxexclusiveamount")), amount_precision(inv.documentcurrencycode))) <= fraction
    )


def _smallest_fraction(code: str | None) -> float:
    """The Smallest Currency Fraction Value of the ERPNext currency the code is bound to; one unit of
    the amount precision when it has none."""
    from trebelge.bindings import record_for

    currency = record_for("UBL TR CurrencyCode", code) or code
    value = flt(frappe.get_cached_value("Currency", currency, "smallest_currency_fraction_value")) if currency else 0
    return value or 10.0 ** -amount_precision(currency)


def keep_stated_taxes(pi: Document) -> None:
    """The saved draft has the taxes the e-Fatura states and no others: the items' own tax templates
    may have changed a rate or added an account."""
    # A row included in the rate cannot carry a fixed amount; its rounding stays as ERPNext calculates it.
    wrong = [row for row in pi.taxes if differs(row) and not row.get("included_in_print_rate")]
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
    return _line_rates_by_name([line.name for line in lines])


def _line_rates_by_name(lines: list[str]) -> dict[str, float]:
    if not lines:
        return {}
    links = frappe.get_all(
        "UBL TR TaxSubtotals",
        filters={"parent": ["in", lines], "parenttype": "UBL TR InvoiceLine"},
        fields=["parent", "taxsubtotal"],
    )
    subtotals = {
        row.name: row
        for row in frappe.get_all(
            "UBL TR TaxSubtotal",
            filters={"name": ["in", [link.taxsubtotal for link in links]]},
            fields=["name", "percent", "taxtypecode"],
        )
    }
    rates = {}
    for link in links:
        subtotal = subtotals.get(link.taxsubtotal)
        if subtotal and (subtotal.taxtypecode or KDV) == KDV:
            rates[link.parent] = flt(subtotal.percent)
    return rates


def _is_kdv(tax) -> bool:
    return tax.code == KDV and tax.amount > 0


# Accounts and templates -------------------------------------------------------------------------


def _templates(company: str) -> list:
    """The company's Item Tax Templates with their rates (account -> rate) and whether each is a
    purchase template; purchase templates first."""
    from trebelge.tax_direction import purchase_templates

    templates = frappe.get_all("Item Tax Template", filters={"company": company, "disabled": 0}, fields=["name"], order_by="name")
    purchase = purchase_templates(t.name for t in templates)
    for template in templates:
        template.purchase = template.name in purchase
    templates.sort(key=lambda t: not t.purchase)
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


def _chosen_accounts(chosen: dict[str, str], line_rates: dict[str, float], templates: list) -> dict[float, str]:
    """KDV rate -> the account of that rate in the templates chosen for the lines of that rate, when they agree."""
    by_name = {template.name: template for template in templates}
    found = defaultdict(set)
    for line, name in chosen.items():
        rate, template = line_rates.get(line), by_name.get(name)
        if rate and template:
            found[rate] |= {account for account, value in template.rates.items() if value == rate}
    return {rate: accounts.pop() for rate, accounts in found.items() if len(accounts) == 1}


def _account(tax, templates: list, company: str) -> str | None:
    withheld = tax.amount < 0
    marked = {
        account
        for template in templates
        if template.purchase and (tax.code == KDV or withheld)
        for account, rate in template.rates.items()
        if (rate < 0 and template.withholding_code == tax.key if withheld else rate == tax.percent)
    }
    if len(marked) > 1 and _is_kdv(tax):
        marked -= _sales_kdv_accounts(marked)
    if len(marked) == 1:
        return marked.pop()
    return _last_account(tax, company) or (_usual_account(tax.percent, company) if tax.code == KDV else None)


def _last_account(tax, company: str) -> str | None:
    found = frappe.db.sql(
        """select tax.account_head from `tabPurchase Taxes and Charges` tax
        join `tabPurchase Invoice` pi on pi.name = tax.parent and tax.parenttype = 'Purchase Invoice'
        join `tabAccount` account on account.name = tax.account_head and account.disabled = 0
        where tax.ebelge_tax_key = %s and pi.company = %s and pi.docstatus = 1 and pi.is_return = 0
            and (%s = 0 or account.root_type != %s)
        order by pi.creation desc limit 1""",
        (tax.key, company, int(_is_kdv(tax)), LIABILITY),
    )
    return found[0][0] if found else None


def _usual_account(rate: float, company: str) -> str | None:
    found = frappe.db.sql(
        """select tax.account_head from `tabPurchase Taxes and Charges` tax
        join `tabPurchase Invoice` pi on pi.name = tax.parent and tax.parenttype = 'Purchase Invoice'
        join `tabAccount` account on account.name = tax.account_head and account.disabled = 0
        where account.tax_rate = %s and pi.company = %s and pi.docstatus = 1 and pi.is_return = 0
            and tax.tax_amount > 0 and account.root_type != %s
        group by tax.account_head order by count(*) desc limit 1""",
        (rate, company, LIABILITY),
    )
    return found[0][0] if found else None
