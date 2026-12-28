# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from trebelge import incoming_taxes


def _subtotal(code: str, percent: float, taxable: float, amount: float):
    return frappe._dict(taxtypecode=code, percent=percent, taxableamount=taxable, taxamount=amount)


class TestTaxesFromEFatura(UnitTestCase):
    """Tax rows of an e-Fatura, with its subtotals and the accounts in place of the database."""

    TEMPLATES = [
        frappe._dict(name="Alış 20", purchase=False, rates={"A20": 20.0}),
        frappe._dict(name="Alış 10", purchase=False, rates={"A10": 10.0}),
    ]

    def _taxes(
        self, taxes: list, lines: dict | None = None, withheld: list = (), accounts: dict | None = None, suggested: dict | None = None
    ):
        inv = frappe._dict(
            documentcurrencycode="TRY",
            taxtotal=[frappe._dict(taxtotal="T")],
            withholdingtaxtotal=[frappe._dict(taxtotal="W")] if withheld else [],
        )
        accounts = {"0015-20": "A20", "0015-10": "A10", "603-70": "W70"} if accounts is None else accounts
        with (
            patch.object(incoming_taxes, "_subtotals", side_effect=lambda name: taxes if name == "T" else withheld),
            patch.object(incoming_taxes, "_templates", return_value=self.TEMPLATES),
            patch.object(incoming_taxes, "_last_account", side_effect=lambda tax, _company: accounts.get(tax.key)),
            patch.object(incoming_taxes, "_usual_account", return_value=None),
            patch.object(incoming_taxes, "_line_rates", return_value=lines or {}),
            patch.object(incoming_taxes, "suggested_templates", return_value=suggested or {}),
        ):
            rows, templates = incoming_taxes.taxes_from_ubl(inv, [], "C")
        return [(row["account_head"], row["charge_type"], row.get("rate"), row["tax_amount"]) for row in rows], templates

    def test_one_rate_is_calculated_on_the_net_total(self):
        self.assertEqual(self._taxes([_subtotal("0015", 20, 100, 20)]), ([("A20", "On Net Total", 20, 0)], {}))

    def test_each_line_keeps_its_rate(self):
        # The lines' templates are the ones whose GİB tax codes and rates they satisfy (test_template_signatures).
        rows, templates = self._taxes(
            [_subtotal("0015", 20, 100, 20), _subtotal("0015", 10, 50, 5)], {"1": 20, "2": 10, "3": 0}, suggested={"1": "Alış 20", "2": "Alış 10"}
        )
        self.assertEqual(rows, [("A20", "On Net Total", 0, 0), ("A10", "On Net Total", 0, 0)])
        self.assertEqual(templates, {"1": "Alış 20", "2": "Alış 10"})

    def test_several_withholdings_are_taken_off(self):
        rows, _templates = self._taxes(
            [_subtotal("0015", 20, 200, 40)], withheld=[_subtotal("603", 70, 20, 14), _subtotal("612", 90, 20, 18)]
        )
        self.assertEqual(rows[1:], [("W70", "Actual", None, -14), (None, "Actual", None, -18)])

    def test_unknown_account_is_left_to_the_user(self):
        self.assertEqual(self._taxes([_subtotal("0015", 20, 100, 20)], accounts={}), ([(None, "Actual", None, 20)], {}))

    def test_draft_keeps_only_the_stated_taxes(self):
        pi = MagicMock(
            taxes=[
                frappe._dict(charge_type="On Net Total", tax_amount=20, ebelge_tax_amount=20),
                frappe._dict(charge_type="On Net Total", tax_amount=30, ebelge_tax_amount=18),
                frappe._dict(charge_type="On Net Total", tax_amount=5),  # added by an item's own template
                # included in the rate: cannot be Actual, ERPNext's rounding stays
                frappe._dict(charge_type="On Net Total", tax_amount=6.68, ebelge_tax_amount=6.75, included_in_print_rate=1),
            ]
        )
        incoming_taxes.keep_stated_taxes(pi)
        self.assertEqual(
            [(row.charge_type, row.tax_amount) for row in pi.taxes],
            [("On Net Total", 20), ("Actual", 18), ("Actual", 0), ("On Net Total", 6.68)],
        )
        pi.save.assert_called_once()

    def test_amounts_with_kdv_included_are_recognised_by_the_totals(self):
        kdv = [frappe._dict(code="0015", amount=20)]
        included = frappe._dict(taxinclusiveamount=120, taxexclusiveamount=120)
        standard = frappe._dict(taxinclusiveamount=120, taxexclusiveamount=100)
        self.assertTrue(incoming_taxes.kdv_included(included, [frappe._dict(lineextensionamount=120)], kdv))
        self.assertFalse(incoming_taxes.kdv_included(standard, [frappe._dict(lineextensionamount=100)], kdv))
        self.assertFalse(incoming_taxes.kdv_included(included, [frappe._dict(lineextensionamount=120)], []))  # no KDV
        self.assertFalse(incoming_taxes.kdv_included(frappe._dict(), [], kdv))  # no totals

    def test_item_templates_add_no_tax(self):
        stated = frappe._dict(set_by_item_tax_template=1, ebelge_tax="KDV %20", charge_type="Actual", tax_amount=20)
        added = frappe._dict(set_by_item_tax_template=1, charge_type="On Net Total", tax_amount=30)
        typed = frappe._dict(charge_type="Actual", tax_amount=5)
        for from_edocument, expected in ((0, [20, 30, 5]), (1, [20, 0, 5])):
            pi = MagicMock(taxes=[stated, added, typed])
            pi.get.return_value = from_edocument
            incoming_taxes.ignore_item_template_taxes(pi)
            self.assertEqual([row.tax_amount for row in pi.taxes], expected)


class TestAccountOfATax(IntegrationTestCase):
    """KDV of a purchase never goes to a sales account (liability) by itself."""

    COMPANY = "_Test Incoming Tax Co"

    def setUp(self):
        frappe.db.savepoint("tax_account")
        self.addCleanup(frappe.db.rollback, save_point="tax_account")
        for name, root_type in (("_T 191", "Asset"), ("_T 391", "Liability"), ("_T 360", "Liability")):
            frappe.get_doc(
                {"doctype": "Account", "name": name, "account_name": name, "company": self.COMPANY, "root_type": root_type, "tax_rate": 20}
            ).db_insert()

    def _booked(self, account: str, key: str, created: str, amount: float = 20) -> None:
        name = f"_T PI {frappe.generate_hash(length=8)}"
        invoice = frappe.get_doc({"doctype": "Purchase Invoice", "name": name, "company": self.COMPANY, "docstatus": 1})
        invoice.db_insert()
        frappe.db.set_value("Purchase Invoice", name, "creation", created, update_modified=False)
        frappe.get_doc(
            {
                "doctype": "Purchase Taxes and Charges", "parent": name, "parenttype": "Purchase Invoice", "parentfield": "taxes",
                "account_head": account, "ebelge_tax_key": key, "tax_amount": amount, "docstatus": 1,
            }
        ).db_insert()

    def _account(self, templates=(), code="0015", percent=20.0, amount=20.0):
        tax = frappe._dict(code=code, percent=percent, amount=amount, key=f"{code}-{percent:g}")
        return incoming_taxes._account(tax, list(templates), self.COMPANY)

    def test_the_last_account_that_is_no_sales_account(self):
        self._booked("_T 191", "0015-20", "2026-01-01")
        self._booked("_T 391", "0015-20", "2026-01-02")
        self.assertEqual(self._account(), "_T 191")

    def test_only_a_sales_account_was_used_so_the_user_chooses(self):
        self._booked("_T 391", "0015-20", "2026-01-01")
        self._booked("_T 391", "", "2026-01-02")  # made by hand: the most used account of the rate
        self.assertIsNone(self._account())

    def test_the_most_used_account_that_is_no_sales_account(self):
        for day, account in enumerate(("_T 191", "_T 391", "_T 391"), 1):
            self._booked(account, "", f"2026-01-0{day}")
        self.assertEqual(self._account(), "_T 191")

    def test_withheld_kdv_stays_on_its_liability_account(self):
        self._booked("_T 360", "624-20", "2026-01-01", amount=-4)
        self.assertEqual(self._account(code="624", amount=-4.0), "_T 360")

    def test_purchase_templates_decide_and_the_asset_account_comes_first(self):
        def template(account):
            return frappe._dict(name=account, purchase=True, rates={account: 20.0}, withholding_code=None)

        self.assertEqual(self._account([template("_T 191"), template("_T 391")]), "_T 191")
        self.assertEqual(self._account([template("_T 391")]), "_T 391")  # the user's own setup

    def test_templates_with_a_sales_kdv_account(self):
        for name, account, code, rate in (
            ("_T Satış", "_T 391", "0015", 20), ("_T Alış", "_T 191", "0015", 20),
            ("_T Tevkifat", "_T 191", "0015", 20), ("_T Tevkifat", "_T 360", "624", -20),
        ):
            frappe.get_doc(
                {
                    "doctype": "Item Tax Template Detail", "parent": name, "parenttype": "Item Tax Template", "parentfield": "taxes",
                    "tax_type": account, "tax_rate": rate, "gib_tax_code": code,
                }
            ).db_insert()
        self.assertEqual(incoming_taxes._sales_kdv_templates({"_T Satış", "_T Alış", "_T Tevkifat"}), {"_T Satış"})
