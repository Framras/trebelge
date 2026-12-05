# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""A line's unit price and discount on the e-Fatura (trebelge.outgoing.sales_invoice._price)."""

import frappe
from frappe.tests import UnitTestCase

from trebelge.outgoing.sales_invoice import _price


def row(qty, price_list_rate, rate, net_amount=None):
    return frappe._dict(qty=qty, price_list_rate=price_list_rate, rate=rate, net_amount=net_amount if net_amount is not None else qty * rate)


class TestLinePrice(UnitTestCase):
    def test_the_list_price_rounded_to_4_decimals_is_not_a_discount(self):
        # ACC-SINV-2026-00852, row 1: EUR list price 0.691841 TRY, invoiced at 0.6918.
        self.assertEqual(_price(row(152000, 0.691841, 0.6918, 105153.60)), (0.6918, 105153.60, 0.0))
        # ACC-SINV-2026-00865, row 2.
        self.assertEqual(_price(row(1000, 4.958244, 4.9582, 4958.20)), (4.9582, 4958.20, 0.0))

    def test_a_real_discount_stays_a_discount(self):
        self.assertEqual(_price(row(10, 100, 90)), (100, 1000, 100))
        # 1 TL off 100,000 TL differs at the 4th decimal: still a discount.
        self.assertEqual(_price(row(1, 100000, 99999)), (100000, 100000, 1))
        # 0.0001 below a 4-decimal price is a discount too.
        self.assertEqual(_price(row(10000, 0.6919, 0.6918)), (0.6919, 6919.0, 1.0))

    def test_no_list_price_or_above_it_has_no_discount(self):
        self.assertEqual(_price(row(4, 0, 2.5)), (2.5, 10.0, 0.0))
        self.assertEqual(_price(row(25000, 1.44249, 1.4425, 36062.50)), (1.4425, 36062.50, 0.0))
