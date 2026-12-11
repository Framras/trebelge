# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Invoices to public bodies (ProfileID KAMU).

GİB's schematron (UBL-TR_Common_Schematron.xml) and the Kamu e-Fatura Teknik Kılavuzu (v1.5):
- rule 536: PaymentMeans/PayeeFinancialAccount/ID is a valid Turkish IBAN. Every account the
  invoice is paid into is checked (sales_invoice.payee_banks: the bank list or the single account).
  When the payment schedule names no bank mode, they are written under the code of
  scenarios.json → iban_payment_means (42);
- the guide's "second VKN": BuyerCustomerParty carries the VKN of the unit that benefits from the
  purchase and pays (Sales Invoice → Hizmetten Faydalanan Birim), the customer itself when empty;
- rule 176: a return (IADE) may be sent under KAMU.
"""

from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.model.document import Document

PROFILE = "KAMU"
IBAN = re.compile(r"^TR\d{7}[A-Z0-9]{17}$")  # GİB rule 536
VKN = re.compile(r"^\d{10}$")  # the guide's BuyerCustomerParty rule


def problems(si: Document) -> list[str]:
    """What GİB needs for a KAMU invoice and is missing (empty: it can be sent)."""
    from trebelge.outgoing.sales_invoice import payee_banks

    found = []
    ibans = [bank.iban for bank in payee_banks(si)]
    if not ibans:
        found.append(
            _(
                "KAMU faturasında şirketin IBAN'ı gerekir: faturada Ödeme Banka Hesabı, müşteride Company Bank "
                "Account, e-Belge banka listesinde bir hesap ya da şirketin varsayılan banka hesabı (Bank Account, "
                "IBAN dolu) seçilmeli."
            )
        )
    for iban in ibans:
        if not IBAN.match(iban):
            found.append(_("KAMU faturasındaki IBAN ({0}) geçerli bir Türkiye IBAN'ı değil.").format(iban))
    tax_id = buyer_tax_id(si)
    if not VKN.match(tax_id):
        found.append(_("KAMU faturasında ödemeyi yapacak birimin 10 haneli VKN'si gerekir (bulunan: {0}).").format(tax_id or "-"))
    return found


def check(si: Document) -> None:
    found = problems(si)
    if found:
        frappe.throw("<br>".join(found), title=_("KAMU Faturası"))


def buyer_tax_id(si: Document) -> str:
    """The VKN of the unit that benefits and pays: the invoice's, else the customer's."""
    from trebelge.scenarios import customer_tax_id

    return (si.get("kamu_beneficiary_tax_id") or customer_tax_id(si) or "").strip()


def buyer_party(si: Document) -> str:
    """The beneficiary unit as BuyerCustomerParty (PartyIdentification VKN)."""
    from trebelge.outgoing.sales_invoice import _address, _insert

    if not si.get("customer_address"):
        frappe.throw(_("{0} faturasında alıcının adresi seçilmemiş.").format(si.name), title=_("KAMU Faturası"))
    name = (si.get("kamu_beneficiary_name") or si.customer_name or si.customer).strip()
    return _insert(
        "UBL TR Party",
        {
            "partyname": name,
            "postaladdress": _address(si.customer_address, _("Müşteri {0}").format(si.customer)),
            "partyidentification": [{"id": buyer_tax_id(si), "schemeid": "VKN"}],
        },
    )


def with_iban(si: Document, means: list[str]) -> list[str]:
    """``means`` (UBL TR PaymentMeans) with one per account the invoice is paid into, added when
    none carries an IBAN."""
    from trebelge.codelists import scenario_rules
    from trebelge.outgoing.sales_invoice import _payee_accounts, _record

    if means and frappe.get_all("UBL TR PaymentMeans", filters={"name": ["in", means], "payeefinancialaccount": ["is", "set"]}, limit=1):
        return means
    code = scenario_rules()["iban_payment_means"]["code"]
    return [
        *means,
        *(
            _record("UBL TR PaymentMeans", {"paymentmeanscode": code, "payeefinancialaccount": account})
            for account in _payee_accounts(si, None)
        ),
    ]
