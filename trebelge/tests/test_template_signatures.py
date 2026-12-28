# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Which Item Tax Template a received line is offered: its (GİB tax code, rate) pairs (trebelge.incoming_taxes)."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import incoming_taxes

KDV20 = ("0015", 20.0)


class TestOffered(UnitTestCase):
    TEMPLATES = {
        "KDV 20": (1, frozenset({KDV20})),
        "KDV 20 B": (0, frozenset({KDV20})),
        "KDV 10": (0, frozenset({("0015", 10.0)})),
        "KDV 20 + ÖTV": (0, frozenset({KDV20, ("0071", 10.58)})),
        "KDV 20 624": (0, frozenset({KDV20, ("624", -20.0)})),
        "KDV 20 624 B": (0, frozenset({KDV20, ("624", -20.0)})),
    }

    def _offered(self, items=None, own=None, sales=(), **lines):
        signatures = {line: frozenset(pairs) for line, pairs in lines.items()}
        with (
            patch.object(incoming_taxes, "line_signatures", return_value=signatures),
            patch.object(incoming_taxes, "template_signatures", return_value=self.TEMPLATES),
            patch.object(incoming_taxes, "_sales_kdv_templates", side_effect=lambda names: names & set(sales)),
            patch("trebelge.tax_direction.item_template", side_effect=lambda item, company, category: (own or {}).get(item)),
        ):
            return incoming_taxes.suggested_templates("C", list(lines), items=items, tax_category="Alış")

    def test_all_pairs_of_the_line_and_no_others(self):
        self.assertEqual(
            self._offered(a=[("0015", 10.0)], b=[KDV20, ("0071", 10.58)], c=[KDV20, ("4080", 7.5)]),
            {"a": "KDV 10", "b": "KDV 20 + ÖTV"},  # c: no template has both
        )

    def test_of_several_the_purchase_one_else_the_user_selects(self):
        self.assertEqual(self._offered(a=[KDV20], b=[KDV20, ("624", -20.0)]), {"a": "KDV 20"})

    def test_of_several_the_items_own_for_the_category_first(self):
        # ERPNext gives item X the other fitting template for the purchase category: it is offered.
        self.assertEqual(self._offered(items={"a": "X"}, own={"X": "KDV 20 B"}, a=[KDV20]), {"a": "KDV 20 B"})
        # The item's template does not fit the line: the purchase one, as before.
        self.assertEqual(self._offered(items={"a": "X"}, own={"X": "KDV 10"}, a=[KDV20]), {"a": "KDV 20"})


    def test_a_template_with_a_sales_kdv_account_is_not_offered(self):
        self.assertEqual(self._offered(sales=["KDV 10"], a=[("0015", 10.0)]), {})
        # Not even as the item's own; the only other one that fits is.
        line = {"b": [KDV20, ("624", -20.0)]}
        self.assertEqual(self._offered(items={"b": "X"}, own={"X": "KDV 20 624"}, sales=["KDV 20 624"], **line), {"b": "KDV 20 624 B"})
        # The user listed it under a purchase category (e-Belge Yönü Alış): it is.
        self.assertEqual(self._offered(sales=["KDV 20", "KDV 20 B"], a=[KDV20]), {"a": "KDV 20"})


class TestTemplateSignatures(UnitTestCase):
    def _signatures(self, rows):
        tables = {
            "Item Tax Template": ["T"],
            "Item Tax Template Detail": [frappe._dict(parent="T", **row) for row in rows],
        }

        real = frappe.get_all

        def get_all(doctype, *args, **kwargs):
            if doctype == "UBL TR Withholdingtaxcode":
                return ["603", "624"]
            return tables[doctype] if doctype in tables else real(doctype, *args, **kwargs)

        with (
            patch.object(frappe, "get_all", side_effect=get_all),
            patch("trebelge.tax_direction.purchase_templates", return_value=set()),
        ):
            return incoming_taxes.template_signatures("C")

    def test_rows_are_their_code_and_rate_withholding_negative(self):
        rows = [{"tax_rate": 20, "gib_tax_code": "0015"}, {"tax_rate": -20, "gib_tax_code": "624"}]
        self.assertEqual(self._signatures(rows), {"T": (0, frozenset({KDV20, ("624", -20.0)}))})

    def test_template_with_a_row_without_code_is_not_offered(self):
        self.assertEqual(self._signatures([{"tax_rate": 20, "gib_tax_code": "0015"}, {"tax_rate": 10.58, "gib_tax_code": None}]), {})


class TestLineSignatures(UnitTestCase):
    def test_taxes_and_withholding_of_the_line(self):
        tables = {
            ("UBL TR TaxSubtotals", "UBL TR InvoiceLine"): [frappe._dict(parent="L", taxsubtotal="S1"), frappe._dict(parent="L", taxsubtotal="S2")],
            ("UBL TR TaxTotals", "UBL TR InvoiceLine"): [frappe._dict(parent="L", taxtotal="W")],
            ("UBL TR TaxSubtotals", "UBL TR TaxTotal"): [frappe._dict(parent="W", taxsubtotal="S3")],
            ("UBL TR TaxSubtotal", None): [
                frappe._dict(name="S1", percent=20, taxtypecode="0015"),
                frappe._dict(name="S2", percent=10.58, taxtypecode="0071"),
                frappe._dict(name="S3", percent=20, taxtypecode="624"),
            ],
        }

        real = frappe.get_all

        def get_all(doctype, *args, filters=None, **kwargs):
            key = (doctype, (filters or {}).get("parenttype"))
            return tables[key] if key in tables else real(doctype, *args, filters=filters, **kwargs)

        with patch.object(frappe, "get_all", side_effect=get_all):
            self.assertEqual(
                incoming_taxes.line_signatures(["L"]), {"L": frozenset({KDV20, ("0071", 10.58), ("624", -20.0)})}  # withheld: negative
            )
