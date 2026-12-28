# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import setup_checks

REAL_GET_ALL = frappe.get_all
RULES = {
    "701": frappe._dict(name="701", invoicetypecode="IHRACKAYITLI", tax_type="KDV", tax_charged=1, tax_forgone=0),
    "301": frappe._dict(name="301", invoicetypecode="ISTISNA", tax_type="KDV", tax_charged=0, tax_forgone=0),
    "308": frappe._dict(name="308", invoicetypecode="ISTISNA", tax_type="KDV", tax_charged=0, tax_forgone=1),
}


def _detail(parent, rate, code="0015"):
    return frappe._dict(parent=parent, tax_rate=rate, gib_tax_code=code)


DETAILS = [
    _detail("T701 ok", 20), _detail("T701 ok", -20),
    _detail("T701 bad", 20),
    _detail("T301 ok", 0),
    _detail("T301 bad", 20),
    _detail("T308", 0),
    _detail("Tno code", 0, None),
]


def _get_all(doctype, filters=None, fields=None, **kwargs):
    if doctype == setup_checks.EXEMPTION:
        return [RULES[name] for name in filters["name"][1] if name in RULES]
    if doctype == "Item Tax Template Detail":
        return [row for row in DETAILS if row.parent in filters["parent"][1]]
    if doctype == "Item Tax Template":
        return [("T308", 0)]
    return REAL_GET_ALL(doctype, filters=filters, fields=fields, **kwargs)  # metadata


class TestTemplateShapes(UnitTestCase):
    def _problems(self, codes):
        with patch.object(setup_checks.frappe, "get_all", side_effect=_get_all):
            return setup_checks.template_shapes(codes)

    def test_good_templates(self):
        self.assertEqual(self._problems({"T701 ok": "701", "T301 ok": "301"}), [])

    def test_export_registered_needs_plus_and_minus(self):
        self.assertEqual([t for t, _p in self._problems({"T701 bad": "701"})], ["T701 bad"])

    def test_exemption_needs_zero_kdv(self):
        self.assertEqual([t for t, _p in self._problems({"T301 bad": "301"})], ["T301 bad"])

    def test_forgone_needs_its_rate(self):
        (template, problem), = self._problems({"T308": "308"})
        self.assertEqual(template, "T308")
        self.assertIn("Vazgeçilen", problem)

    def test_template_without_gib_tax_code(self):
        (template, problem), = self._problems({"Tno code": "301"})
        self.assertIn("GİB Vergi Kodu", problem)


def _sales_doc(category="Satış Kategorisi", template="T301 ok"):
    row = frappe._dict(name="r1", idx=1, item_code="I1", item_tax_template=template, base_net_rate=100)
    return frappe._dict(doctype="Sales Invoice", company="Co", posting_date="2026-12-12", tax_category=category, items=[row])


class TestSalesProblems(UnitTestCase):
    def _problems(self, doc, direction="Satış", erpnext="T301 ok"):
        with (
            patch.object(setup_checks.frappe, "get_all", side_effect=_get_all),
            patch.object(setup_checks.frappe, "get_cached_value", return_value=direction),
            patch("erpnext.stock.get_item_details.get_item_tax_template", return_value=erpnext),
        ):
            return setup_checks.sales_problems(doc, {"r1": {"code": "301"}})

    def test_all_in_place(self):
        self.assertEqual(self._problems(_sales_doc()), [])

    def test_category_without_direction(self):
        self.assertIn("e-Belge Yönü", self._problems(_sales_doc(), direction=None)[0])

    def test_template_not_erpnexts_choice(self):
        problems = self._problems(_sales_doc(), erpnext=None)
        self.assertEqual(len(problems), 1)
        self.assertIn("şablon vermiyor", problems[0])

    def test_rows_without_codes_are_not_checked(self):
        with patch.object(setup_checks.frappe, "get_all") as get_all:
            self.assertEqual(setup_checks.sales_problems(_sales_doc(), {}), [])
        get_all.assert_not_called()


class TestReceivedProblems(UnitTestCase):
    def _problems(self, signatures, matches, withholding=(), bound=None, category="Alış Kategorisi", offered=None):
        lines = list(signatures)
        with (
            patch.object(setup_checks.frappe, "get_cached_value", return_value=None),
            patch.object(setup_checks.frappe.db, "get_value", return_value=category),
            patch.object(
                setup_checks.frappe, "get_all",
                side_effect=lambda doctype, **kw: lines if doctype == "UBL TR InvoiceLine Summary" else REAL_GET_ALL(doctype, **kw),
            ),
            patch("trebelge.incoming_taxes.line_signatures", return_value=signatures),
            patch("trebelge.incoming_taxes.matching_templates", return_value=matches),
            patch("trebelge.incoming_taxes.offered_templates", return_value=matches if offered is None else offered),
            patch.object(setup_checks, "received_codes", return_value={"exemption": set(), "withholding": set(withholding)}),
            patch.object(setup_checks, "_bound_templates", return_value=bound or {}),
        ):
            return setup_checks.received_problems("INV", "Co", "Sup")

    def test_every_line_has_its_template(self):
        kdv20 = frozenset({("0015", 20.0)})
        self.assertEqual(self._problems({"L1": kdv20, "L2": kdv20}, {"L1": [("T20", 1)], "L2": [("T20", 1)]}), [])

    def test_no_template_for_the_taxes_said_once(self):
        kdv0 = frozenset({("0015", 0.0)})
        problems = self._problems({"L1": kdv0, "L2": kdv0}, {})
        self.assertEqual(len(problems), 1)
        self.assertIn("0015 %0", problems[0])

    def test_several_templates_none_for_purchases(self):
        kdv20 = frozenset({("0015", 20.0)})
        problems = self._problems({"L1": kdv20}, {"L1": [("A", 0), ("B", 0)]})
        self.assertIn("A, B", problems[0])

    def test_only_a_sales_template_fits(self):
        kdv20 = frozenset({("0015", 20.0)})
        problems = self._problems({"L1": kdv20}, {"L1": [("Satış 20", 0)]}, offered={})
        self.assertEqual(len(problems), 1)
        self.assertIn("Satış 20", problems[0])
        # One purchase template left beside it: nothing to choose, no warning.
        both = {"L1": [("Satış 20", 0), ("Alış 20", 0)]}
        self.assertEqual(self._problems({"L1": kdv20}, both, offered={"L1": [("Alış 20", 0)]}), [])

    def test_unbound_withholding_code(self):
        problems = self._problems({}, {}, withholding={"624"})
        self.assertEqual(len(problems), 1)
        self.assertIn("624", problems[0])
        self.assertEqual(self._problems({}, {}, withholding={"624"}, bound={"624": ["T624"]}), [])

    def test_no_purchase_category(self):
        problems = self._problems({}, {}, category=None)
        self.assertIn("Alış Vergi Kategorisi", problems[0])


class TestSendWarnings(UnitTestCase):
    def test_purchase_invoice_that_is_not_a_return(self):
        from trebelge import scenarios

        doc = frappe._dict(is_return=0, check_permission=lambda perm: None)
        with patch.object(scenarios.frappe, "get_doc", return_value=doc), patch.object(scenarios, "warnings") as warnings:
            self.assertEqual(scenarios.send_warnings("Purchase Invoice", "PI-1"), [])
        warnings.assert_not_called()
        self.assertEqual(scenarios.send_warnings("Stock Entry", "SE-1"), [])


class TestSetupReport(UnitTestCase):
    def test_findings(self):
        from trebelge.trebelge.report.e_belge_kurulum_kontrolu import e_belge_kurulum_kontrolu as report

        def get_all(doctype, filters=None, fields=None, pluck=None, **kwargs):
            if doctype == "Item Tax":
                if pluck == "tax_category":
                    return ["Kategori"]
                return [] if "tax_category" in filters else ["T301 ok"]
            if doctype == "Tax Category":
                return ["Boş Kategori"]
            if doctype == "Item Tax Template":
                return ["T301 ok", "T624"]
            if doctype == "Item Tax Template Detail":
                return [_detail("T624", -20, None)]
            return REAL_GET_ALL(doctype, filters=filters, fields=fields, pluck=pluck, **kwargs)

        def codes_for(code_list, doctype, names):
            return {"Boş Kategori": "301"} if code_list == setup_checks.EXEMPTION else {"T624": "624-20"}

        with (
            patch.object(report.frappe, "get_all", side_effect=get_all),
            patch.object(setup_checks.frappe, "get_all", side_effect=get_all),
            patch.object(report.frappe.db, "get_value", return_value=None),
            patch.object(report.frappe, "get_cached_value", return_value=None),
            patch.object(report, "codes_for", side_effect=codes_for),
            patch.object(report, "exemption_templates", return_value={"Eski şablon": "302"}),
            patch.object(setup_checks, "template_shapes", return_value=[]),
        ):
            rows = report.findings("Co")
        self.assertEqual(
            [(row["doctype"], row["record"]) for row in rows],
            [
                ("TR GIB eBelge Company Settings", "Co"),
                ("Tax Category", "Kategori"),
                ("UBL TR TaxExemptionReasonCode", "302"),
                ("Tax Category", "Boş Kategori"),
                ("Item Tax Template", "T624"),
                ("Item Tax Template", "T624"),
            ],
        )
