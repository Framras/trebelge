# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import company_format, incoming_purchase

VALUES = {
    ("Company", "C-TR", "country"): "Türkiye",
    ("Company", "C-US", "country"): "United States",
    ("Company", "C-NONE", "country"): None,
    ("Country", "Türkiye", "date_format"): "dd-mm-yyyy",
    ("Country", "Türkiye", "time_format"): "HH:mm",
    ("Country", "United States", "date_format"): "mm/dd/yyyy",
    ("Country", "United States", "time_format"): None,
    ("Currency", "TRY", "number_format"): "#.###,##",
    ("Currency", "USD", "number_format"): None,  # empty: Frappe's country data gives it
}


def _cached(doctype, name, field, *args, **kwargs):
    return VALUES.get((doctype, name, field))


class TestCompanyFormat(UnitTestCase):
    def setUp(self):
        patcher = patch.object(company_format.frappe, "get_cached_value", side_effect=_cached)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_dates_as_the_country_writes_them(self):
        self.assertEqual(company_format.format_date("2027-01-31", "C-TR"), "31-01-2027")
        self.assertEqual(company_format.format_date("2027-01-31", "C-US"), "01/31/2027")
        self.assertEqual(company_format.format_date(None, "C-TR"), "")

    def test_times_from_the_country_else_the_site(self):
        self.assertEqual(company_format.format_time("14:05:09", "C-TR"), "14:05")
        self.assertIsNone(company_format.time_format("C-US"))

    def test_numbers_from_the_country_currency_else_frappe_country_data(self):
        self.assertEqual(company_format.format_number(16700, "C-TR"), "16.700,00")
        self.assertEqual(company_format.format_number(1234.5, "C-US"), "1,234.50")
        self.assertEqual(company_format.format_number(50.1234, "C-TR", 4), "50,1234")

    def test_no_country_uses_the_site_settings(self):
        self.assertIsNone(company_format.date_format("C-NONE"))
        self.assertIsNone(company_format.number_format("C-NONE"))
        self.assertIsNone(company_format.date_format(None))
        with patch.object(company_format, "frappe_format_date", return_value="site") as site:
            self.assertEqual(company_format.format_date("2027-01-31", "C-NONE"), "site")
        self.assertIsNone(site.call_args.args[1])

    def test_received_lots_carry_the_country_date(self):
        item = frappe._dict(iteminstance=[frappe._dict(iteminstance="I1")])
        rows = [frappe._dict(name="I1", lotidentification="LOT-A", lotexpirydate="2027-01-31")]
        with patch.object(incoming_purchase.frappe, "get_all", return_value=rows):
            self.assertEqual(incoming_purchase.ebelge_lots(item, "C-US"), "LOT-A (SKT 01/31/2027)")
