"""S4 rest: a Sales Invoice return of a withholding invoice is TEVKIFATIADE (on e-Arşiv under an
investment incentive YTBTEVKIFATIADE), written as the purchase return writes it."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import scenarios
from trebelge.outgoing import purchase_return, sales_invoice, ytb

WITHHOLDING = {"r0": {"code": "603", "percent": 70.0}}


class TestType(UnitTestCase):
    def _type(self, **values):
        si = frappe._dict(items=[frappe._dict(name="r0")], customer="C", **values)
        with patch.object(scenarios, "customer_tax_id", return_value=values.pop("tax_id", "1234567890")):
            return sales_invoice._invoice_type(si, {}, WITHHOLDING)

    def test_return_of_a_withholding_invoice(self):
        self.assertEqual(self._type(), "TEVKIFAT")
        self.assertEqual(self._type(is_return=1), "TEVKIFATIADE")
        self.assertIn("TEVKIFATIADE", scenarios.SUPPORTED_INVOICE_TYPES)
        self.assertIn("YTBTEVKIFATIADE", scenarios.SUPPORTED_INVOICE_TYPES)

    def test_not_to_sgk(self):
        with self.assertRaisesRegex(frappe.ValidationError, "iade faturası gönderilemez"):
            self._type(is_return=1, tax_id="7750409379")

    def test_ytb_on_earchive(self):
        si = frappe._dict(doctype="Sales Invoice", ytb_no="123456")
        self.assertEqual(scenarios.final_type(si, "EARSIVFATURA", "TEVKIFATIADE"), "YTBTEVKIFATIADE")
        self.assertEqual(ytb.base_type("YTBTEVKIFATIADE"), "TEVKIFATIADE")
        self.assertEqual(scenarios.final_type(si, "YATIRIMTESVIK", "TEVKIFATIADE"), "TEVKIFATIADE")


class TestCollectedOnly(UnitTestCase):
    def test_only_kdv_is_reduced(self):
        doc = frappe._dict(currency="TRY", taxes=[frappe._dict(name="w", tax_amount_after_discount_amount=140.0)],
                           item_wise_tax_details=[frappe._dict(tax_row="w", rate=-14)])
        line_taxes = {"r0": [
            {"type": "0071", "rate": 10.0, "taxable": -1000.0, "tax": -100.0},
            {"type": "0015", "rate": 20.0, "taxable": -1100.0, "tax": -200.0},
        ]}
        with patch.object(purchase_return, "smallest_fraction", return_value=0.01):
            purchase_return._collected_only(doc, line_taxes, WITHHOLDING)
        self.assertEqual([(t["type"], t["taxable"], t["tax"]) for t in line_taxes["r0"]],
                         [("0071", 1000.0, 100.0), ("0015", 1100.0, 60.0)])  # KDV 200 - 70 % withheld
