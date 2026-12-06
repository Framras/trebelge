from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import precision as precision_module
from trebelge.outgoing.sales_invoice import _price, turkish_amount_in_words
from trebelge.precision import amount_precision, smallest_fraction, unit_precision

CURRENCIES = {
    "TRY": {"smallest_currency_fraction_value": 0.01, "number_format": "#.###,##"},
    "CHF": {"smallest_currency_fraction_value": 0.05, "number_format": "#'###.##"},
    "KWD": {"smallest_currency_fraction_value": 0.001, "number_format": "#,###.###"},
    "JPY": {"smallest_currency_fraction_value": 1, "number_format": "#,###"},
    "XXX": {"smallest_currency_fraction_value": 0, "number_format": "#,###.###"},
}


def _currency(doctype, name, fields, as_dict=False, cache=False):
    values = CURRENCIES.get(name)
    return frappe._dict(values) if values else None


class PrecisionCase(UnitTestCase):
    def setUp(self) -> None:
        for target, kwargs in (
            ("trebelge.precision.frappe.db.get_value", {"side_effect": _currency}),
            ("trebelge.precision.frappe.db.get_default", {"return_value": None}),
            ("trebelge.precision.get_currency_precision", {"return_value": 4}),
        ):
            patcher = patch(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)


class TestAmountPrecision(PrecisionCase):
    def test_from_the_smallest_currency_fraction_value(self) -> None:
        self.assertEqual(
            [amount_precision(code) for code in ("TRY", "CHF", "KWD", "JPY")], [2, 2, 3, 0]
        )
        self.assertEqual(smallest_fraction("CHF"), 0.05)

    def test_without_a_fraction_value_from_the_number_format(self) -> None:
        self.assertEqual(amount_precision("XXX"), 3)
        self.assertEqual(amount_precision("unknown"), 2)  # the default number format

    def test_unit_precision_from_system_settings(self) -> None:
        self.assertEqual(unit_precision(), 4)
        with patch.object(precision_module, "get_currency_precision", return_value=None), patch(
            "trebelge.precision.frappe.db.get_default", return_value="6"
        ):
            self.assertEqual(unit_precision(), 6)


class TestEbelgeAmounts(PrecisionCase):
    def test_unit_price_without_a_list_price_has_the_system_precision(self) -> None:
        item = SimpleNamespace(qty=3, net_amount=10, price_list_rate=0)
        self.assertEqual(_price(item, 2), (3.3333, 10.0, 0.0))

    def test_amounts_of_a_three_decimal_currency(self) -> None:
        item = SimpleNamespace(qty=3, net_amount=10.0004, price_list_rate=3.5)
        self.assertEqual(_price(item, amount_precision("KWD")), (3.5, 10.5, 0.5))
        item = SimpleNamespace(qty=1, net_amount=1.2344, price_list_rate=1.5)
        self.assertEqual(_price(item, amount_precision("KWD"))[2], 0.266)

    def test_fraction_in_words_counts_the_currency_smallest_unit(self) -> None:
        with patch("trebelge.outgoing.sales_invoice.frappe.get_cached_value", return_value="Fils"):
            self.assertEqual(turkish_amount_in_words(1.25, "KWD"), "Yalnız Bir KWD İkiyüzelli Fils")
        self.assertEqual(turkish_amount_in_words(43425.80, "TRY"), "Yalnız Kırküçbindörtyüzyirmibeş TL Seksen Kuruş")


class TestXmlNumbers(PrecisionCase):
    def test_amounts_and_prices_take_their_decimals_from_settings(self) -> None:
        from lxml import etree

        from trebelge.outgoing.invoice_xml import _amount

        root = etree.Element("root")
        _amount(root, "A", 10.5, "KWD")
        _amount(root, "B", 1234, "JPY")
        _amount(root, "C", 12.3456789, "TRY", places=unit_precision())
        _amount(root, "D", 12.3, "TRY", places=unit_precision())
        self.assertEqual([element.text for element in root], ["10.500", "1234", "12.3457", "12.30"])
