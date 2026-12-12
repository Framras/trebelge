# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge.outgoing import sales_invoice


class TestCompanyCurrency(UnitTestCase):
    """The company currency is the Company's Default Currency, never a fixed one."""

    def test_from_the_company(self):
        with patch.object(sales_invoice.frappe, "get_cached_value", return_value="EUR") as get:
            self.assertEqual(sales_invoice.company_currency(frappe._dict(company="Co")), "EUR")
        get.assert_called_once_with("Company", "Co", "default_currency")

    def test_no_fixed_currency_left(self):
        from trebelge.outgoing import purchase_return

        for module in (sales_invoice, purchase_return):
            self.assertFalse(hasattr(module, "COMPANY_CURRENCY"), module.__name__)
