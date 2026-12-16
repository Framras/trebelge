# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Tax-free invoices (YOLCUBERABERFATURA, trebelge.outgoing.taxfree): GİB Gümrük İşlemleri Kılavuzu
1.8 and its sample YOLCUBERABER.xml. Reads the code lists the migrate sync filled; writes nothing."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import scenarios
from trebelge.codelists import scenario_rules, tax_exemption_reasons
from trebelge.outgoing import taxfree
from trebelge.tests.test_scenarios import _customer, _invoice

TOURIST = {
    "taxfree_first_name": "John",
    "taxfree_family_name": "Doe",
    "taxfree_nationality": "United Kingdom",
    "taxfree_passport_no": "123456789",
    "taxfree_passport_date": "2020-01-15",
    "customer_address": "A",
}


def _intermediary(**values):
    """The company's tax free intermediary; its supplier has a valid number."""
    chosen = {taxfree.INTERMEDIARY: "S", taxfree.INTERMEDIARY_ALIAS: "urn:mail:a", **values}
    return patch.object(taxfree, "intermediary", return_value=frappe._dict(chosen))


class TestRules(UnitTestCase):
    def test_501_is_named_and_charges_the_tax(self):
        self.assertIn("Yolcu Beraberi", tax_exemption_reasons()["501"]["name"])
        self.assertIn("501", scenario_rules()["exemption_tax_charged"]["codes"])
        rule = scenarios.exemption_rules(["501", "301"])
        self.assertEqual((rule["501"].tax_charged, rule["301"].tax_charged), (1, 0))
        self.assertEqual(rule["501"].invoicetypecode, "ISTISNA")

    def test_the_profile_goes_to_the_ministry(self):
        rule = scenarios.profile_rule(taxfree.PROFILE)
        self.assertEqual((rule.receiver_tax_id, rule.receiver_alias), ("1460415308", "urn:mail:yolcuberaberpk@gtb.gov.tr"))
        self.assertTrue(rule.trebelge_supported)


class TestScenario(UnitTestCase):
    def test_501_proposes_the_tax_free_scenario(self):
        si = _invoice(items=[frappe._dict(item_tax_template="T501")])
        with _customer(efatura_user=0), patch.object(scenarios, "_templates_of", return_value=["T501"]), patch.object(
            scenarios, "_export_templates", return_value=[]
        ):
            self.assertEqual(scenarios.invoice_profile(si), "YOLCUBERABERFATURA")  # a tourist is not on e-Fatura
            si.efatura_scenario = "EARSIVFATURA"
            self.assertEqual(scenarios.invoice_profile(si), "EARSIVFATURA")  # the user may choose otherwise

    def test_hint_on_another_scenario(self):
        si = _invoice(items=[frappe._dict(name="a")], efatura_scenario="TICARIFATURA")
        with _customer():
            self.assertIn("YOLCUBERABERFATURA", scenarios.taxfree_hint(si, {"a": {"code": "501"}}))
            self.assertIsNone(scenarios.taxfree_hint(si, {"a": {"code": "301"}}))

    def test_proposed_scenario_says_to_choose_it(self):
        si = _invoice(items=[frappe._dict(name="a", item_tax_template="T501")])
        with _customer(efatura_user=0), patch.object(scenarios, "_templates_of", return_value=["T501"]), patch.object(
            scenarios, "_export_templates", return_value=[]
        ), _intermediary():
            self.assertIn("seçince", scenarios.taxfree_hint(si, {"a": {"code": "501"}}))


class TestProblems(UnitTestCase):
    def test_complete_invoice(self):
        si = _invoice(items=[frappe._dict(name="a")], **TOURIST)
        with _intermediary(), patch.object(taxfree.frappe, "db", new_callable=MagicMock) as db:
            db.get_value.side_effect = lambda doctype, *_args, **_kwargs: "1234567890" if doctype == "Supplier" else "gb"
            self.assertEqual(taxfree.problems(si, {"a": {"code": "501"}}), [])

    def test_missing_tourist_details_line_code_and_return(self):
        si = _invoice(items=[frappe._dict(name="a"), frappe._dict(name="b")], **dict(TOURIST, taxfree_passport_no=None), is_return=1)
        with _intermediary(**{taxfree.INTERMEDIARY: None}):
            found = " ".join(taxfree.problems(si, {"a": {"code": "501"}, "b": {"code": "351"}}))
        for part in ("Pasaport No", "501", "iadesi", "aracı kurumu seçilmemiş"):
            self.assertIn(part, found)

    def test_what_gib_refuses_itself_is_only_said(self):
        si = _invoice(items=[frappe._dict(name="a")], **dict(TOURIST, taxfree_passport_no=None, taxfree_nationality=None))
        codes = {"a": {"code": "501"}}
        with _intermediary(**{taxfree.INTERMEDIARY: None}):
            self.assertEqual(len(taxfree.problems(si, codes)), 2)
            taxfree.check(si, codes)  # refuses nothing
            with self.assertRaisesRegex(frappe.ValidationError, "Yolcunun Adı"):
                taxfree.check(frappe._dict(si, taxfree_first_name=None), codes)

    def test_nationality_is_the_iso_code(self):
        self.assertEqual(taxfree.nationality_code("United Kingdom"), "GB")
        self.assertIsNone(taxfree.nationality_code("No Such Country"))


class TestTaxCharged(UnitTestCase):
    """Code 501 is ISTISNA but the KDV is calculated: a 0% line is refused, a taxed one accepted."""

    def test_rate_rule(self):
        from trebelge.outgoing.sales_invoice import tax_charged_problem

        self.assertIsNone(tax_charged_problem(1, "501", {20.0}))
        self.assertIn("%0", tax_charged_problem(1, "501", {0.0}))
        self.assertIn("%0", tax_charged_problem(1, "501", set()))
