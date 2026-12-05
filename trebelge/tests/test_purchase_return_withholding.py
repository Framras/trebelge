# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge.outgoing import purchase_return


def tax(name, idx, account, charge_type, amount):
    return frappe._dict(name=name, idx=idx, account_head=account, charge_type=charge_type, tax_amount=amount)


def debit_note(*taxes):
    return frappe._dict(name="RET-1", return_against="PI-1", net_total=-200, taxes=list(taxes))


def original(*rows):
    return [frappe._dict(idx=idx, account_head=account, ebelge_tax_key=key, ebelge_tax_amount=amount) for idx, account, key, amount in rows]


class TestTutarOlarakTevkifat(UnitTestCase):
    def amounts(self, pi, rows):
        with patch.object(purchase_return.frappe, "get_all", return_value=rows):
            return purchase_return._amount_withholdings(pi)

    def test_one_withholding_row_takes_code_and_percent_from_the_original(self):
        pi = debit_note(tax("T1", 1, "KDV", "On Net Total", -40), tax("T2", 2, "Sorumlu", "Actual", 28))
        rows = original((1, "KDV", "0015-20", 40), (2, "Sorumlu", "603-70", -28))
        self.assertEqual(self.amounts(pi, rows), ({"T2"}, {"code": "603", "percent": 70.0}))

    def test_without_the_e_fatura_row_nothing_is_known(self):
        pi = debit_note(tax("T2", 2, "Sorumlu", "Actual", 28))
        self.assertEqual(self.amounts(pi, original((2, "Sorumlu", None, 0))), (set(), None))
        self.assertEqual(self.amounts(pi, original((2, "Başka", "603-70", -28))), (set(), None))
        self.assertEqual(self.amounts(pi, []), (set(), None))

    def test_kdv_typed_as_amount_is_not_a_withholding(self):
        pi = debit_note(tax("T1", 1, "KDV", "Actual", -40))
        self.assertEqual(self.amounts(pi, original((1, "KDV", "0015-20", 40))), (set(), None))

    def test_two_withholding_codes_cannot_be_spread_over_the_lines(self):
        pi = debit_note(tax("T2", 2, "Sorumlu", "Actual", 28), tax("T3", 3, "Sorumlu 2", "Actual", 10))
        rows = original((2, "Sorumlu", "603-70", -28), (3, "Sorumlu 2", "601-40", -10))
        with self.assertRaisesRegex(frappe.ValidationError, "birden çok tevkifat kodu"):
            self.amounts(pi, rows)
