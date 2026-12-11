# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The company's bank list on an e-Fatura / e-Arşiv (one PaymentMeans per account).

The company selects its accounts on Bank Account → "e-Belge Banka Listesinde" (``ebelge_bank_list``).
An invoice lists the selected accounts in the company currency, then those in the invoice's
currency and in its price list's currency where these differ from the company currency; within a
currency the customer's own "Company Bank Account" first (listed even when not selected for the
list), then the default account, then by name. No currency is named here: the company currency
is the company's own default currency.

An account's currency is that of its ledger Account (Bank Account has no currency field); an
account without a ledger Account or an IBAN cannot be listed. When the customer's billing address
is in another country than the company, each account carries its bank's SWIFT code (Bank → SWIFT
Number), written as the account's PaymentNote: UBL-TR's FinancialInstitution has a name only.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document

from trebelge.iban import clean_iban

FIELD = "ebelge_bank_list"
SWIFT_NOTE = "SWIFT: {0}"


def accounts(si: Document) -> list[frappe._dict]:
    """The invoice's bank list, in order. Empty when the company selected no account or none
    qualifies for this invoice (no IBAN, no ledger Account, another currency): the invoice then
    keeps its single account (``sales_invoice.payee_banks``)."""
    of_company = {"company": si.company, "is_company_account": 1, "disabled": 0}
    fields = ["name", "bank", "branch_code", "iban", "account", "is_default"]
    rows = frappe.get_all(
        "Bank Account", filters={**of_company, FIELD: 1}, fields=fields, order_by="is_default desc, name asc"
    )
    if not rows:
        return []
    # The customer's own account comes first in its currency, ahead of the default one.
    customers = si.get("customer") and frappe.db.get_value("Customer", si.customer, "default_bank_account")
    if customers:
        own = [row for row in rows if row.name == customers] or frappe.get_all(
            "Bank Account", filters={**of_company, "name": customers}, fields=fields
        )
        rows = own + [row for row in rows if row.name != customers]
    currencies = list_currencies(si)
    ledgers = [row.account for row in rows if row.account]
    currency_of = (
        dict(frappe.get_all("Account", filters={"name": ["in", ledgers]}, fields=["name", "account_currency"], as_list=True))
        if ledgers
        else {}
    )
    swift_of = swift_codes({row.bank for row in rows if row.bank}) if with_swift(si) else {}
    listed = []
    for currency in currencies:
        for row in rows:
            if not row.iban or currency_of.get(row.account) != currency:
                continue
            listed.append(
                frappe._dict(
                    name=row.name,
                    iban=clean_iban(row.iban),
                    currency=currency,
                    bank=row.bank,
                    branch=row.branch_code,
                    swift=swift_of.get(row.bank),
                )
            )
    return listed


def list_currencies(si: Document) -> list[str]:
    """Company currency first, then the invoice's and the price list's where they differ."""
    company_currency = frappe.get_cached_value("Company", si.company, "default_currency")
    return list(dict.fromkeys(c for c in (company_currency, si.get("currency"), si.get("price_list_currency")) if c))


def with_swift(si: Document) -> bool:
    """Is the customer's billing address in another country than the company?"""
    address = si.get("customer_address")
    billing = frappe.db.get_value("Address", address, "country") if address else None
    company = frappe.get_cached_value("Company", si.company, "country")
    return bool(billing and company and billing != company)


def swift_codes(banks: set[str]) -> dict[str, str]:
    if not banks:
        return {}
    return {
        bank: (swift or "").strip()
        for bank, swift in frappe.get_all("Bank", filters={"name": ["in", list(banks)]}, fields=["name", "swift_number"], as_list=True)
        if (swift or "").strip()
    }


def check_bank_account(doc: Document, method: str | None = None) -> None:
    """Bank Account validate: say why a selected account would not be listed. Warns, never blocks."""
    if not (doc.get(FIELD) and doc.get("is_company_account")):
        return
    problems = []
    if not (doc.get("iban") or "").strip():
        problems.append(_("IBAN boş"))
    if not doc.get("account"):
        problems.append(_("hesabın para birimini veren muhasebe hesabı (Account) seçilmemiş"))
    if problems:
        frappe.msgprint(
            _("{0} e-Belge banka listesine yazılmaz: {1}.").format(doc.name or doc.account_name, "; ".join(problems)),
            title=_("e-Belge banka listesi"),
            indicator="orange",
        )
        return
    company_currency = frappe.get_cached_value("Company", doc.company, "default_currency") if doc.get("company") else None
    currency = frappe.get_cached_value("Account", doc.account, "account_currency")
    if currency and company_currency and currency != company_currency and doc.get("bank") and not swift_codes({doc.bank}):
        frappe.msgprint(
            _("{0} döviz hesabı; bankası {1} için SWIFT kodu yok (Banka → SWIFT Number). Yurt dışındaki müşterilerin faturasında SWIFT yazılmaz.").format(
                doc.name or doc.account_name, doc.bank
            ),
            title=_("e-Belge banka listesi"),
            indicator="orange",
        )
