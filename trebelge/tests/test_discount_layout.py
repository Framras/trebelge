"""Discounts on the e-document as UBL defines them: a line's own discount on the line, the
invoice's discount in the totals (document-level AllowanceCharge, AllowanceTotalAmount)."""

from types import SimpleNamespace
from unittest.mock import patch

from frappe.tests import UnitTestCase

from trebelge.outgoing.sales_invoice import _price, add_document_discount


def _row(**values):
    values.setdefault("discount_percentage", 0)
    return SimpleNamespace(**values)


class DiscountCase(UnitTestCase):
    def setUp(self) -> None:
        for target, value in (
            ("trebelge.outgoing.sales_invoice.amount_precision", 2),
            ("trebelge.outgoing.sales_invoice.unit_precision", 6),
            ("trebelge.precision.unit_precision", 6),
        ):
            patcher = patch(target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)


class TestLineDiscount(DiscountCase):
    def test_line_amount_is_before_the_invoice_discount(self) -> None:
        """3 × 100 at 10 % off, then 5 % off the invoice: the line shows 300 − 30 = 270, not 256.50."""
        item = _row(qty=3, rate=90, amount=270, net_amount=256.5, price_list_rate=100, discount_percentage=10)
        self.assertEqual(_price(item, 2), (100, 300, 30))

    def test_no_line_discount_without_one(self) -> None:
        """The rate is the list price; the invoice discount does not make a line discount."""
        item = _row(qty=2, rate=50.25, amount=100.5, net_amount=95.47, price_list_rate=50.25)
        self.assertEqual(_price(item, 2), (50.25, 100.5, 0.0))

    def test_unit_price_without_a_price_list_is_the_rate(self) -> None:
        item = _row(qty=152000, rate=0.685648, amount=104218.5, net_amount=104218.5, price_list_rate=0)
        self.assertEqual(_price(item, 2), (0.685648, 104218.5, 0.0))


class TestDocumentDiscount(DiscountCase):
    def _invoice(self):
        invoice = SimpleNamespace(rows=[])
        invoice.append = lambda table, row: invoice.rows.append((table, row))
        return invoice

    def test_invoice_discount_goes_to_the_totals(self) -> None:
        invoice = self._invoice()
        doc = SimpleNamespace(
            currency="TRY", net_total=351.98, additional_discount_percentage=5, apply_discount_on="Net Total"
        )
        with patch("trebelge.outgoing.sales_invoice._record", side_effect=lambda doctype, values: values):
            discount = add_document_discount(invoice, doc, 370.5, "TRY")

        self.assertEqual(discount, 18.52)
        self.assertEqual(
            invoice.rows,
            [
                (
                    "allowancecharge",
                    {
                        "allowancecharge": {
                            "chargeindicator": "false",
                            "multiplierfactornumeric": "0.05",
                            "amount": 18.52,
                            "amountcurrencyid": "TRY",
                            "baseamount": 370.5,
                            "baseamountcurrencyid": "TRY",
                        }
                    },
                )
            ],
        )

    def test_amount_discount_ratio_is_amount_over_lines(self) -> None:
        invoice = self._invoice()
        doc = SimpleNamespace(currency="TRY", net_total=384766.77, additional_discount_percentage=0, apply_discount_on="Net Total")
        with patch("trebelge.outgoing.sales_invoice._record", side_effect=lambda doctype, values: values):
            self.assertEqual(add_document_discount(invoice, doc, 384866.84, "TRY"), 100.07)
        self.assertEqual(invoice.rows[0][1]["allowancecharge"]["multiplierfactornumeric"], "0.00026")

    def test_no_allowance_without_an_invoice_discount(self) -> None:
        invoice = self._invoice()
        doc = SimpleNamespace(currency="TRY", net_total=-370.5, additional_discount_percentage=0, apply_discount_on="")
        self.assertEqual(add_document_discount(invoice, doc, 370.5, "TRY"), 0.0)
        self.assertEqual(invoice.rows, [])
