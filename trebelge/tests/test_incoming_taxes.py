# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import incoming_taxes


def _subtotal(code: str, percent: float, taxable: float, amount: float):
    return frappe._dict(taxtypecode=code, percent=percent, taxableamount=taxable, taxamount=amount)


class TestTaxesFromEFatura(UnitTestCase):
    """Tax rows of an e-Fatura, with its subtotals and the accounts in place of the database."""

    TEMPLATES = [
        frappe._dict(name="Alış 20", gib_purchase_template=0, rates={"A20": 20.0}),
        frappe._dict(name="Alış 10", gib_purchase_template=0, rates={"A10": 10.0}),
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
            patch.object(incoming_taxes, "_last_account", side_effect=lambda key, _company: accounts.get(key)),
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
