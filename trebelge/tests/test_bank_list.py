# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge.outgoing import bank_list, sales_invoice

HOME, OTHER, THIRD = "HOME", "OTHER", "THIRD"  # currencies: no real code is assumed


def _si(currency=HOME, price_list_currency=HOME, **values):
    return frappe._dict(company="Co", currency=currency, price_list_currency=price_list_currency, **values)


def _company(field):
    return {"default_currency": HOME, "country": "Home Land"}[field]


class TestCurrencies(UnitTestCase):
    def test_company_currency_first_then_invoice_then_price_list(self):
        cases = (
            ((HOME, HOME), [HOME]),
            ((HOME, OTHER), [HOME, OTHER]),
            ((OTHER, OTHER), [HOME, OTHER]),
            ((OTHER, THIRD), [HOME, OTHER, THIRD]),
            ((OTHER, None), [HOME, OTHER]),
        )
        for (currency, price_list), expected in cases:
            with self.subTest(currency=currency, price_list=price_list), patch.object(
                bank_list.frappe, "get_cached_value", side_effect=lambda dt, name, field: _company(field)
            ):
                self.assertEqual(bank_list.list_currencies(_si(currency, price_list)), expected)


ROWS = [
    frappe._dict(name="B-default", bank="Bank B", branch_code=None, iban="tr11 0000", account="L-home-2", is_default=1),
    frappe._dict(name="A-home", bank="Bank A", branch_code="12 - Center", iban="TR22 0000", account="L-home", is_default=0),
    frappe._dict(name="C-other", bank="Bank A", branch_code=None, iban="TR33", account="L-other", is_default=0),
    frappe._dict(name="D-third", bank="Bank C", branch_code=None, iban="TR44", account="L-third", is_default=0),
    frappe._dict(name="E-no-iban", bank="Bank A", branch_code=None, iban=None, account="L-home", is_default=0),
]
LEDGERS = [("L-home", HOME), ("L-home-2", HOME), ("L-other", OTHER), ("L-third", THIRD)]


class TestAccounts(UnitTestCase):
    def _accounts(self, si, rows=ROWS, swift=False, customers=None, unlisted=()):
        def get_all(doctype, **kwargs):
            if doctype == "Bank Account" and "name" in kwargs["filters"]:
                return [row for row in unlisted if row.name == kwargs["filters"]["name"]]
            return {"Bank Account": rows, "Account": LEDGERS, "Bank": [("Bank A", " AAAATRIS "), ("Bank B", None)]}[doctype]

        with (
            patch.object(bank_list.frappe, "get_all", side_effect=get_all) as all_,
            patch.object(bank_list.frappe.db, "get_value", return_value=customers),
            patch.object(bank_list.frappe, "get_cached_value", side_effect=lambda dt, name, field: _company(field)),
            patch.object(bank_list, "with_swift", return_value=swift),
        ):
            return bank_list.accounts(si), all_

    def test_nothing_selected_keeps_the_single_account(self):
        self.assertEqual(self._accounts(_si(), rows=[])[0], [])

    def test_order_and_filter(self):
        listed, get_all = self._accounts(_si(HOME, OTHER))
        self.assertEqual([r.name for r in listed], ["B-default", "A-home", "C-other"])
        self.assertEqual(listed[0].iban, "TR110000")
        self.assertEqual((listed[1].bank, listed[1].branch, listed[1].currency), ("Bank A", "12 - Center", HOME))
        self.assertEqual(get_all.call_args_list[0].kwargs["filters"][bank_list.FIELD], 1)
        self.assertEqual([c.args[0] for c in get_all.call_args_list], ["Bank Account", "Account"])

    def test_customers_account_comes_first_in_its_currency(self):
        listed, _ = self._accounts(_si(HOME, OTHER, customer="Cust"), customers="A-home")
        self.assertEqual([r.name for r in listed], ["A-home", "B-default", "C-other"])
        # Not selected for the list: still written, first in its currency.
        extra = frappe._dict(name="F-own", bank="Bank B", branch_code=None, iban="TR55", account="L-other", is_default=0)
        listed, _ = self._accounts(_si(HOME, OTHER, customer="Cust"), customers="F-own", unlisted=[extra])
        self.assertEqual([r.name for r in listed], ["B-default", "A-home", "F-own", "C-other"])

    def test_swift_only_when_asked(self):
        listed, _ = self._accounts(_si(OTHER, THIRD), swift=True)
        self.assertEqual([(r.name, r.swift) for r in listed], [("B-default", None), ("A-home", "AAAATRIS"), ("C-other", "AAAATRIS"), ("D-third", None)])
        listed, _ = self._accounts(_si(OTHER, THIRD))
        self.assertTrue(all(r.swift is None for r in listed))

    def test_selected_but_none_in_the_currencies(self):
        listed, _ = self._accounts(_si(), rows=[ROWS[2]])
        self.assertEqual(listed, [])

    def test_with_swift_compares_billing_and_company_country(self):
        for billing, expected in (("Home Land", False), ("Far Land", True), (None, False)):
            with self.subTest(billing=billing), patch.object(bank_list.frappe.db, "get_value", return_value=billing), patch.object(
                bank_list.frappe, "get_cached_value", side_effect=lambda dt, name, field: _company(field)
            ):
                self.assertEqual(bank_list.with_swift(_si(customer_address="Addr")), expected)
        self.assertFalse(bank_list.with_swift(_si()))


class TestPayeeAccounts(UnitTestCase):
    def test_list_becomes_financial_accounts_with_swift_note(self):
        listed = [
            frappe._dict(iban="TR1", currency=HOME, bank="Bank A", branch="12", swift=None),
            frappe._dict(iban="TR2", currency=OTHER, bank="Bank A", branch=None, swift="AAAATRIS"),
        ]
        with (
            patch.object(bank_list, "accounts", return_value=listed),
            patch.object(sales_invoice, "_financial_account", side_effect=lambda *a: a) as made,
        ):
            self.assertEqual(
                sales_invoice._payee_accounts(_si(), "Havale"),
                [("TR1", HOME, "Bank A", "12", None), ("TR2", OTHER, "Bank A", None, "SWIFT: AAAATRIS")],
            )
        self.assertEqual(made.call_count, 2)

    def test_single_account_when_the_list_is_empty_or_one_is_chosen_on_the_invoice(self):
        """An empty list, whether nothing was selected or nothing selected qualifies for this
        invoice, keeps the single account: the invoice never loses its IBAN to the list."""
        single = frappe._dict(iban="TR9", account=None, bank="Bank A", branch_code="7")
        for si, listed in ((_si(), []), (_si(ebelge_bank_account="Chosen"), [frappe._dict()])):
            with (
                self.subTest(chosen=bool(si.get("ebelge_bank_account"))),
                patch.object(bank_list, "accounts", return_value=listed) as accounts,
                patch.object(sales_invoice, "bank_account", return_value=single) as one,
                patch.object(bank_list, "with_swift", return_value=False),
            ):
                self.assertEqual(
                    sales_invoice.payee_banks(si, "Havale"),
                    [frappe._dict(iban="TR9", currency=None, bank="Bank A", branch="7", swift=None)],
                )
            one.assert_called_once_with(si, "Havale")
            self.assertEqual(accounts.called, not si.get("ebelge_bank_account"))

    def test_single_account_carries_its_banks_swift_for_a_customer_abroad(self):
        """The chosen "Ödeme Banka Hesabı" (or the single fallback account) follows the list's rule."""
        single = frappe._dict(iban="TR9", account=None, bank="Bank A", branch_code="7")
        si = _si(ebelge_bank_account="Chosen")
        for abroad, swift in ((True, "AAAATRIS"), (False, None)):
            with (
                self.subTest(abroad=abroad),
                patch.object(sales_invoice, "bank_account", return_value=single),
                patch.object(bank_list, "with_swift", return_value=abroad),
                patch.object(bank_list, "swift_codes", return_value={"Bank A": "AAAATRIS"}),
                patch.object(sales_invoice, "_financial_account", side_effect=lambda *a: a),
            ):
                [row] = sales_invoice.payee_banks(si, "Havale")
                self.assertEqual(row.swift, swift)
                note = "SWIFT: AAAATRIS" if abroad else None
                self.assertEqual(sales_invoice._payee_accounts(si, "Havale"), [("TR9", None, "Bank A", "7", note)])
        no_bank = frappe._dict(iban="TR9", account=None, bank=None, branch_code=None)
        with (
            patch.object(sales_invoice, "bank_account", return_value=no_bank),
            patch.object(bank_list, "with_swift", return_value=True),
            patch.object(bank_list, "swift_codes") as codes,
        ):
            self.assertIsNone(sales_invoice.payee_banks(si, "Havale")[0].swift)
        codes.assert_not_called()

    def test_no_account_at_all(self):
        with patch.object(bank_list, "accounts", return_value=[]), patch.object(sales_invoice, "bank_account", return_value=None):
            self.assertEqual(sales_invoice._payee_accounts(_si(), "Havale"), [])

    def test_financial_account_records(self):
        made = []

        def record(doctype, values):
            made.append((doctype, values))
            return f"{doctype}#{len(made)}"

        with patch.object(sales_invoice, "_record", side_effect=record), patch.object(sales_invoice, "_currency_code", return_value="CODE"):
            sales_invoice._financial_account("TR1", HOME, "Bank A", " 12 ", "SWIFT: X")
        self.assertEqual(
            made,
            [
                ("UBL TR FinancialInstitution", {"financialinstitution": "Bank A"}),
                ("UBL TR Branch", {"branchname": "12", "financialinstitution": "UBL TR FinancialInstitution#1"}),
                (
                    "UBL TR FinancialAccount",
                    {"id": "TR1", "currencycode": "CODE", "paymentnote": "SWIFT: X", "financialinstitutionbranch": "UBL TR Branch#2"},
                ),
            ],
        )


class TestBankAccountCheck(UnitTestCase):
    def _check(self, **values):
        doc = frappe._dict(name="Acc", account_name="Acc", company="Co", is_company_account=1, ebelge_bank_list=1, **values)
        with (
            patch.object(bank_list.frappe, "msgprint") as msgprint,
            patch.object(bank_list.frappe, "get_cached_value", side_effect=lambda dt, name, field: {"default_currency": HOME, "account_currency": OTHER}[field]),
            patch.object(bank_list, "swift_codes", return_value={}),
        ):
            bank_list.check_bank_account(doc)
        return msgprint

    def test_warnings(self):
        self.assertIn("IBAN", self._check(account="L", bank="B").call_args.args[0])
        self.assertIn("SWIFT", self._check(iban="TR1", account="L", bank="B").call_args.args[0])
        self.assertIn("Account", self._check(iban="TR1").call_args.args[0])

    def test_not_selected_is_silent(self):
        with patch.object(bank_list.frappe, "msgprint") as msgprint:
            bank_list.check_bank_account(frappe._dict(ebelge_bank_list=0, is_company_account=1))
        msgprint.assert_not_called()


class TestDefaultIban(UnitTestCase):
    """The default company account is the e-Belge's default IBAN only in the company currency."""

    def _default(self, currency, account="L"):
        si = _si(customer="Cust")
        bank = frappe._dict(iban="tr12 34", account=account, bank="B", branch_code=None)
        with (
            patch.object(sales_invoice.frappe.db, "get_value", side_effect=lambda dt, filters, *a, **k: bank if dt == "Bank Account" and filters.get("is_default") else None),
            patch.object(sales_invoice.frappe, "get_cached_value", side_effect=lambda dt, name, field: {"account_currency": currency, "default_currency": HOME}[field]),
        ):
            return sales_invoice.bank_account(si)

    def test_company_currency_default_is_used(self):
        self.assertEqual(self._default(HOME).iban, "TR1234")

    def test_foreign_currency_default_is_not_used(self):
        self.assertIsNone(self._default(OTHER))

    def test_unknown_currency_default_is_used(self):
        self.assertEqual(self._default(None).iban, "TR1234")
        self.assertEqual(self._default(OTHER, account=None).iban, "TR1234")

    def test_only_active_accounts_are_looked_up(self):
        si = _si(customer="Cust")
        with patch.object(sales_invoice.frappe.db, "get_value", return_value=None) as get_value:
            sales_invoice.bank_account(si)
        lookups = [c.args[1] for c in get_value.call_args_list if c.args[0] == "Bank Account"]
        self.assertTrue(lookups and all(f.get("disabled") == 0 for f in lookups))
