# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Scenarios and invoice types from the GİB code lists (trebelge.scenarios). Reads the code lists the
migrate sync filled; writes nothing."""

import os
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import scenarios
from trebelge.codelists import scenario_rules
from trebelge.outgoing import sales_invoice


def _customer(efatura_user=1, scenario=None, group=None):
    real = frappe.db.get_value

    def get_value(*args, **kwargs):
        if (args[0] if args else kwargs.get("doctype")) == "Customer":
            fields = args[2] if len(args) > 2 else kwargs.get("fieldname")
            values = frappe._dict(is_efatura_user=efatura_user, efatura_scenario=scenario, customer_group=group)
            if isinstance(fields, list | tuple):
                return values if kwargs.get("as_dict") else [values[f] for f in fields]
            return values.get(fields)
        return real(*args, **kwargs)  # as called: Frappe itself calls with keywords only

    return patch.object(frappe.db, "get_value", side_effect=get_value)


def _invoice(**values):
    return frappe._dict({"doctype": "Sales Invoice", "customer": "C", "company": "Co", "is_return": 0, "items": [], **values})


class TestRules(UnitTestCase):
    def test_every_gib_scenario_has_its_rule(self):
        from trebelge.codelists import gib_code_lists

        lists = gib_code_lists()
        gib = set(lists["ProfileIDType"]) | set(lists["ProfileIDTypeEarchive"]) | set(lists["ProfileIDTypeDespatchAdvice"])
        self.assertEqual(gib, set(scenario_rules()["profiles"]))
        self.assertEqual(set(lists["InvoiceTypeCodeList"]), set(scenario_rules()["invoice_types"]))

    def test_code_lists_carry_the_rules(self):
        self.assertEqual(scenarios.profile_rule("KAMU").document_kind, "e-Fatura")
        self.assertTrue(scenarios.profile_rule("KAMU").allows_return)
        self.assertFalse(scenarios.profile_rule("TICARIFATURA").allows_return)
        self.assertEqual(scenarios.profile_rule("TEMELIRSALIYE").document_kind, "e-İrsaliye")
        self.assertEqual(scenarios.type_rule("SARJ").profiles, "ENERJI,EARSIVFATURA")  # e-Arşiv: eArsiv.xsd
        rules = scenarios.exemption_rules(["301", "308", "701", "801", "101", "555"])
        self.assertEqual(rules["308"].required_profile, "YATIRIMTESVIK")
        self.assertEqual(rules["101"].tax_type, "ÖTV")
        self.assertIn("IHRACKAYITLI", rules["701"].allowed_invoice_types)
        self.assertEqual(
            {code: rule.trebelge_supported for code, rule in rules.items()},
            {"301": 1, "308": 1, "701": 1, "801": 1, "101": 1, "555": 0},
        )


class TestChoosingTheScenario(UnitTestCase):
    def test_chosen_then_customer_then_default(self):
        with _customer(scenario="TEMELFATURA"), patch("trebelge.outgoing.preview._series_scenario", return_value=None):
            self.assertEqual(scenarios.invoice_profile(_invoice(efatura_scenario="IHRACAT")), "IHRACAT")
            self.assertEqual(scenarios.invoice_profile(_invoice()), "TEMELFATURA")
        with _customer(), patch("trebelge.outgoing.preview._series_scenario", return_value=None), patch(
            "trebelge.outgoing.preview._group_scenario", return_value=None
        ):
            self.assertEqual(scenarios.invoice_profile(_invoice()), "TICARIFATURA")

    def test_former_values_read_as_their_codes(self):
        with _customer(scenario="Temel"):
            self.assertEqual(scenarios.invoice_profile(_invoice()), "TEMELFATURA")
            self.assertEqual(scenarios.invoice_profile(_invoice(efatura_scenario="Ticari")), "TICARIFATURA")

    def test_e_archive_for_a_customer_not_on_e_fatura(self):
        with _customer(efatura_user=0):
            self.assertEqual(scenarios.invoice_profile(_invoice(efatura_scenario="TICARIFATURA")), "EARSIVFATURA")

    def test_a_return_keeps_a_scenario_that_allows_returns(self):
        with _customer():
            self.assertEqual(scenarios.invoice_profile(_invoice(is_return=1, efatura_scenario="TICARIFATURA")), "TEMELFATURA")
            self.assertEqual(scenarios.invoice_profile(_invoice(is_return=1, efatura_scenario="KAMU")), "KAMU")

    def test_301_proposes_export_and_the_user_may_choose_otherwise(self):
        si = _invoice(items=[frappe._dict(item_tax_template="T301")])
        with _customer(efatura_user=0, scenario="TICARIFATURA"), patch.object(scenarios, "_export_templates", return_value=["T301"]):
            self.assertEqual(scenarios.invoice_profile(si), "IHRACAT")  # a foreign buyer need not be on e-Fatura
        with _customer(scenario="TICARIFATURA"), patch.object(scenarios, "_export_templates", return_value=["T301"]):
            si.efatura_scenario = "TICARIFATURA"
            self.assertEqual(scenarios.invoice_profile(si), "TICARIFATURA")


class TestChecks(UnitTestCase):
    def test_profile(self):
        scenarios.check_profile("TICARIFATURA", scenarios.EFATURA, invoice_type="ISTISNA")
        scenarios.check_profile("TEMELIRSALIYE", scenarios.EIRSALIYE)
        for args, message in (
            (("TEMELIRSALIYE", scenarios.EFATURA), "e-İrsaliye senaryosu"),
            (("OZELFATURA", scenarios.EFATURA), "henüz"),
            (("TICARIFATURA", scenarios.EFATURA, True), "iade"),
            (("TICARIFATURA", scenarios.EFATURA, False, "SARJ"), "yalnız ENERJI"),
            (("TICARIFATURA", scenarios.EFATURA, False, "KOMISYONCU"), "henüz"),
        ):
            with self.subTest(args=args), self.assertRaisesRegex(frappe.ValidationError, message):
                scenarios.check_profile(*args)

    def test_exemptions(self):
        line = lambda code: {"row": {"code": code}}  # noqa: E731
        scenarios.check_exemptions(line("301"), "ISTISNA", "TICARIFATURA")  # GİB's own ISTISNA-1 sample
        for exemptions, invoice_type, message in (
            (line("555"), "ISTISNA", "henüz"),
            (line("701"), "ISTISNA", "IHRACKAYITLI"),
            (line("801"), "SATIS", "OZELMATRAH"),
        ):
            with self.subTest(exemptions=exemptions), self.assertRaisesRegex(frappe.ValidationError, message):
                scenarios.check_exemptions(exemptions, invoice_type, "TICARIFATURA")


class TestInvoiceType(UnitTestCase):
    def _type(self, codes, items=None):
        si = _invoice(items=[frappe._dict(name=f"r{i}") for i in range(items or len(codes))])
        exemptions = {f"r{i}": {"code": code} for i, code in enumerate(codes)}
        return sales_invoice._invoice_type(si, exemptions, {})

    def test_from_the_codes(self):
        self.assertEqual(self._type([]), "SATIS")
        self.assertEqual(self._type(["351"]), "SATIS")
        self.assertEqual(self._type(["301", "201"]), "ISTISNA")
        self.assertEqual(self._type(["701"]), "IHRACKAYITLI")
        self.assertEqual(self._type(["806"]), "OZELMATRAH")
        self.assertEqual(self._type(["101"]), "ISTISNA")  # an ÖTV exemption

    def test_taxed_lines_may_stand_next_to_exempt_ones(self):
        self.assertEqual(self._type(["201"], items=3), "ISTISNA")

    def test_refused(self):
        for codes, message in ((["201", "701"], "tek fatura tipi"), (["555"], "henüz"), (["806", "301"], "tek fatura tipi")):
            with self.subTest(codes=codes), self.assertRaisesRegex(frappe.ValidationError, message):
                self._type(codes)


class TestWarnings(UnitTestCase):
    def test_warned_not_blocked(self):
        dn = frappe._dict(doctype="Delivery Note", docstatus=0, customer="C", company="Co", is_return=0,
                          eirsaliye_scenario="IDISIRSALIYE", eirsaliye_type="MATBUDAN")
        frappe.local.message_log = []
        with patch.object(frappe, "msgprint") as msgprint:
            scenarios.warn(dn)  # does not raise
        message = msgprint.call_args.args[0]
        self.assertIn("IDIS Sevkiyat No", message)
        self.assertIn("matbu irsaliyenin numarası", message)
        self.assertEqual(frappe.local.message_log, [])  # each problem shown once, in the warning

    def test_diib_lines_next_to_other_lines_are_warned(self):
        rows = [frappe._dict(name="a", idx=1), frappe._dict(name="b", idx=2), frappe._dict(name="c", idx=3)]
        si = _invoice(items=rows)
        hint = scenarios.diib_mixed_hint(si, {"a": {"code": "702"}, "b": {"code": "701"}})
        self.assertIn("Kalem 1 702", hint)
        self.assertIn("kalem 2, 3 değil", hint)
        self.assertIn("II/A-9.5", hint)
        self.assertIsNone(scenarios.diib_mixed_hint(si, {n: {"code": "702"} for n in "abc"}))  # all DİİB
        self.assertIsNone(scenarios.diib_mixed_hint(si, {"a": {"code": "701"}}))  # no DİİB

    def test_mixed_and_export_hints(self):
        si = _invoice(items=[frappe._dict(name="a"), frappe._dict(name="b")])
        self.assertIn("istisnalı ve vergili", scenarios.mixed_hint(si, {"a": {"code": "201"}}))
        self.assertIsNone(scenarios.mixed_hint(si, {"a": {"code": "201"}, "b": {"code": "201"}}))
        with _customer(scenario="TICARIFATURA"):
            self.assertIn("IHRACAT", scenarios.export_hint(si, {"a": {"code": "301"}}))
        with _customer(scenario="IHRACAT"):
            self.assertIsNone(scenarios.export_hint(si, {"a": {"code": "301"}}))


class TestPrintedDespatch(UnitTestCase):
    def test_reference_is_written_as_gib_s_sample(self):
        from lxml import etree

        from trebelge.outgoing import despatch_xml

        sample = etree.parse(os.path.join(os.path.dirname(scenarios.__file__), "gib", "samples", "ubltr", "Irsaliye-Matbudan.xml"))
        ns = {"cac": despatch_xml.NSMAP["cac"], "cbc": despatch_xml.NSMAP["cbc"]}
        expected = sample.find("cac:AdditionalDocumentReference", ns)
        reference = frappe._dict(id="A-963403", issuedate="2016-08-10", documenttype=scenarios.PRINTED_DOCUMENT_TYPE)
        root = etree.Element("root")
        with patch.object(despatch_xml.frappe, "get_doc", return_value=reference):
            despatch_xml._printed_reference(root, "x")
        written = root.find("cac:AdditionalDocumentReference", ns)
        for tag in ("ID", "IssueDate", "DocumentType"):
            self.assertEqual(written.findtext(f"cbc:{tag}", namespaces=ns), expected.findtext(f"cbc:{tag}", namespaces=ns))

    def test_number_and_date_are_needed(self):
        dn = frappe._dict(eirsaliye_type="MATBUDAN", printed_despatch_no="A-1", printed_despatch_date=None)
        self.assertIn("tarihi", scenarios.printed_despatch_problem(dn))
        self.assertIsNone(scenarios.printed_despatch_problem(frappe._dict(eirsaliye_type="SEVK")))
