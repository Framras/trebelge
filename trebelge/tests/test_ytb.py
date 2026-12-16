# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Investment incentive invoices (trebelge.outgoing.ytb): GİB's Yatırım Teşvik guide v1.1, schematron
rules 318, 370, 378, 468-500 and samples YTB_*.xml. Reads the code lists the migrate sync filled;
writes nothing."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import scenarios
from trebelge.outgoing import ytb
from trebelge.tests.test_scenarios import _customer, _invoice


def _line(name="a", kind="01", **values):
    return frappe._dict({"name": name, "idx": 1, "item_name": "Pres", "item_tax_template": "T", "ytb_expense_type": kind,
                         "ytb_machine_id": "412578", "ytb_machine_trace_no": "74563", **values})


class TestRules(UnitTestCase):
    def test_code_lists_carry_the_rules(self):
        self.assertTrue(scenarios.profile_rule("YATIRIMTESVIK").trebelge_supported)
        self.assertEqual(ytb.forgone_codes(), {"308", "339"})
        rules = scenarios.exemption_rules(["308", "339"])
        self.assertEqual({c: r.trebelge_supported for c, r in rules.items()}, {"308": 1, "339": 1})
        for kind in ("YTBSATIS", "YTBISTISNA", "YTBIADE", "YTBTEVKIFAT"):
            self.assertTrue(scenarios.type_rule(kind).trebelge_supported)

    def test_types(self):
        si = _invoice(ytb_no="123456")
        self.assertEqual(scenarios.final_type(si, "EARSIVFATURA", "ISTISNA"), "YTBISTISNA")
        self.assertEqual(scenarios.final_type(si, "YATIRIMTESVIK", "ISTISNA"), "ISTISNA")
        self.assertEqual(scenarios.final_type(_invoice(), "EARSIVFATURA", "SATIS"), "SATIS")
        self.assertEqual(ytb.base_type("YTBSATIS"), "SATIS")
        scenarios.check_exemptions({"a": {"code": "308"}}, "YTBISTISNA", "EARSIVFATURA")  # rule 318
        with self.assertRaisesRegex(frappe.ValidationError, "YATIRIMTESVIK"):
            scenarios.check_exemptions({"a": {"code": "308"}}, "ISTISNA", "TICARIFATURA")

    def test_a_certificate_proposes_the_scenario(self):
        with _customer():
            self.assertEqual(scenarios.invoice_profile(_invoice(ytb_no="123456")), "YATIRIMTESVIK")
        with _customer(efatura_user=0):
            self.assertEqual(scenarios.invoice_profile(_invoice(ytb_no="123456")), "EARSIVFATURA")


class TestProblems(UnitTestCase):
    def _problems(self, items, invoice_type="ISTISNA", codes=None, rate=20, **values):
        si = _invoice(items=items, **{"ytb_no": "123456", "ytb_date": "2025-01-01", **values})
        exemptions = {i.name: {"code": c} for i, c in zip(items, codes or ["308"] * len(items))}
        with patch.object(ytb, "forgone_rate", return_value=rate):
            return " ".join(ytb.problems(si, "YATIRIMTESVIK", invoice_type, exemptions))

    def test_complete(self):
        self.assertEqual(self._problems([_line()]), "")
        self.assertEqual(self._problems([_line(kind="02")], codes=["339"]), "")
        self.assertEqual(self._problems([_line(kind="04")], invoice_type="SATIS", codes=[None]), "")

    def test_found(self):
        self.assertIn("6 haneli", self._problems([_line()], ytb_no="12345"))
        own = ytb.own_problems(_invoice(items=[_line(kind=None)], ytb_no="12345", ytb_date="2025-01-01"), "YATIRIMTESVIK", "SATIS", {})
        self.assertEqual(own, [])  # these two GİB refuses itself
        self.assertIn("tarihi", self._problems([_line()], ytb_date=None))
        self.assertIn("Harcama Tipi seçilmeli", self._problems([_line(kind=None)]))
        self.assertIn("339 kodunu ister", self._problems([_line(kind="02")]))
        self.assertIn("istisna faturasında harcama tipi 01", self._problems([_line(kind="04")]))
        self.assertIn("Vazgeçilen KDV Oranı", self._problems([_line()], rate=0))
        self.assertIn("Makine ID", self._problems([_line(ytb_machine_id="")]))

    def test_every_sale_line_has_kdv(self):
        si = _invoice(items=[_line("a", kind="04"), _line("b", kind="01")])
        found = ytb.taxed_line_problems(si, "SATIS", {"a": {20.0}, "b": {0.0}}, {"b": {"code": "351"}})
        self.assertEqual(len(found), 1)
        self.assertEqual(ytb.taxed_line_problems(si, "ISTISNA", {"a": {0.0}, "b": {0.0}}, {"a": {"code": "308"}, "b": {"code": "339"}}), [])
        self.assertEqual(ytb.taxed_line_problems(_invoice(items=si["items"], is_return=1), "IADE", {}, {}), [])


class TestForgone(UnitTestCase):
    def test_the_forgone_kdv_is_shown_not_added(self):
        si = _invoice(items=[_line("a"), _line("b", kind="04")])
        line_taxes = {"a": [{"rate": 0.0, "taxable": 1500.0, "tax": 0.0, "code": "308"}],
                      "b": [{"rate": 20.0, "taxable": 100.0, "tax": 20.0, "code": None}]}
        with patch.object(ytb, "forgone_rate", return_value=20):
            ytb.forgo(si, line_taxes, {"a": {"code": "308"}}, 2)
        self.assertEqual(line_taxes["a"][0], {"rate": 20, "taxable": 1500.0, "tax": 300.0, "code": "308", "forgone": True})
        self.assertNotIn("forgone", line_taxes["b"][0])
