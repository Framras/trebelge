# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""KAMU invoices (trebelge.outgoing.kamu) and invoices to SGK (trebelge.outgoing.sgk): GİB schematron
rules 176, 525, 536, the Kamu e-Fatura Teknik Kılavuzu and SGK's e-Fatura Teknik Doküman. Reads the
code lists the migrate sync filled; writes nothing."""

import json
import os
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import scenarios
from trebelge.outgoing import kamu, sales_invoice, sgk
from trebelge.tests.test_scenarios import _customer, _invoice

SGK_VKN = "7750409379"
BANK = frappe._dict(iban="TR330006100519786457841326", account=None)


class TestRules(UnitTestCase):
    def test_code_lists_carry_the_rules(self):
        self.assertTrue(scenarios.profile_rule("KAMU").requires_iban)
        self.assertTrue(scenarios.profile_rule("KAMU").allows_return)  # rule 176
        self.assertTrue(scenarios.profile_rule("KAMU").trebelge_supported)
        self.assertFalse(scenarios.profile_rule("TICARIFATURA").requires_iban)
        rule = scenarios.receiver_type(SGK_VKN)
        self.assertEqual((rule.name, rule.receiver_profile), ("SGK", "TEMELFATURA"))
        self.assertIsNone(scenarios.receiver_type("1234567890"))

    def test_the_invoice_offers_sgk_s_groups(self):
        path = os.path.join(os.path.dirname(sgk.__file__), "..", "trebelge", "custom", "sales_invoice.json")
        with open(path, encoding="utf-8") as handle:
            field = next(f for f in json.load(handle)["custom_fields"] if f["fieldname"] == sgk.GROUP)
        self.assertEqual([o for o in field["options"].split("\n") if o], list(sgk.groups()))


class TestSgkType(UnitTestCase):
    def _type(self, codes=(), is_return=0, withholdings=None):
        si = _invoice(items=[frappe._dict(name=f"r{i}") for i in range(len(codes) or 1)], tax_id=SGK_VKN, is_return=is_return)
        return sales_invoice._invoice_type(si, {f"r{i}": {"code": c} for i, c in enumerate(codes)}, withholdings or {})

    def test_sgk_takes_the_place_of_sales_and_exemptions(self):
        self.assertEqual(self._type(), "SGK")
        self.assertEqual(self._type(["201"]), "SGK")
        self.assertEqual(self._type(withholdings={"r0": {"code": "601"}}), "TEVKIFAT")  # rule 525

    def test_refused(self):
        for kwargs, message in (({"is_return": 1}, "iade"), ({"codes": ["701"]}, "IHRACKAYITLI")):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(frappe.ValidationError, message):
                self._type(**kwargs)

    def test_others_keep_their_type(self):
        si = _invoice(items=[frappe._dict(name="r0")], tax_id="1234567890")
        self.assertEqual(sales_invoice._invoice_type(si, {}, {}), "SATIS")


class TestScenario(UnitTestCase):
    def test_sgk_proposes_its_guide_s_scenario_after_the_user_s_choices(self):
        si = _invoice(tax_id=SGK_VKN)
        with _customer(), patch("trebelge.outgoing.preview._series_scenario", return_value=None):
            self.assertEqual(scenarios.invoice_profile(si), "TEMELFATURA")
        with _customer(scenario="TICARIFATURA"):
            self.assertEqual(scenarios.invoice_profile(si), "TICARIFATURA")  # the customer's choice wins


class TestKamu(UnitTestCase):
    def _problems(self, banks=(BANK,), **values):
        si = _invoice(tax_id="1288331521", **values)
        with patch.object(sales_invoice, "payee_banks", return_value=list(banks)):
            return " ".join(kamu.problems(si))

    def test_complete(self):
        self.assertEqual(self._problems(), "")
        self.assertEqual(self._problems(kamu_beneficiary_tax_id="1234567890"), "")

    def test_iban_and_paying_unit(self):
        self.assertIn("IBAN'ı gerekir", self._problems(banks=()))
        self.assertIn("geçerli", self._problems(banks=[frappe._dict(iban="DE89370400440532013000")]))
        self.assertIn("10 haneli VKN", self._problems(kamu_beneficiary_tax_id="12345678901"))

    def test_every_written_iban_is_checked(self):
        """Rule 536 holds for each account of the bank list, not only the first."""
        found = self._problems(banks=[BANK, frappe._dict(iban="DE89370400440532013000")])
        self.assertIn("DE89370400440532013000", found)
        self.assertNotIn(BANK.iban, found)

    def test_an_iban_is_added_when_no_payment_means_carries_one(self):
        si = _invoice()
        with patch.object(sales_invoice, "_payee_accounts", return_value=["ACC", "ACC2"]), patch.object(
            sales_invoice, "_record", side_effect=lambda _doctype, values: tuple(values.values())
        ), patch.object(kamu.frappe, "get_all", return_value=[]):
            self.assertEqual(kamu.with_iban(si, ["M10"]), ["M10", ("42", "ACC"), ("42", "ACC2")])
        with patch.object(kamu.frappe, "get_all", return_value=["M42"]):
            self.assertEqual(kamu.with_iban(si, ["M42"]), ["M42"])


class TestSgkFields(UnitTestCase):
    def _problems(self, **values):
        return " ".join(sgk.problems(_invoice(tax_id=SGK_VKN, **values)))

    def test_by_group(self):
        self.assertIn("İlave Fatura Tipi", self._problems())
        self.assertEqual(self._problems(sgk_invoice_group="DIGER"), "")
        self.assertEqual(self._problems(sgk_invoice_group="MAL_HIZMET", sgk_file_no="123"), "")
        found = self._problems(sgk_invoice_group="SAGLIK_ECZ", sgk_party_code="1")
        for part in ("Eczane Adı", "Evrak No", "dönemin"):
            self.assertIn(part, found)
        self.assertIn("sonundan sonra", self._problems(sgk_invoice_group="ABONELIK", sgk_file_no="9",
                                                        sgk_period_start="2026-12-01", sgk_period_end="2026-11-01"))

    def test_nothing_for_other_receivers(self):
        self.assertEqual(sgk.problems(_invoice(tax_id="1234567890")), [])
