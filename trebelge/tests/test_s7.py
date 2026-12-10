# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Package S7: tax types from the Item Tax Template rows (ÖTV, Konaklama Vergisi), OZELMATRAH, ENERJI
(SARJ, SARJANLIK) and TEKNOLOJIDESTEK. Reads the code lists the migrate sync filled; writes nothing."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import scenarios
from trebelge.outgoing import energy, sales_invoice, special_base, tax_types, technology
from trebelge.tests.test_scenarios import _invoice

KDV_ACC, OTV_ACC = "KDV hesabı", "ÖTV hesabı"


class _Invoice(frappe._dict):
    """A Sales Invoice stand-in whose ``items`` is the table, as on a Document."""

    @property
    def items(self):
        return self["items"]


def _tax(name, idx, account, charge_type="On Net Total", amount=0.0, row_id=None):
    return frappe._dict(name=name, idx=idx, account_head=account, charge_type=charge_type, row_id=row_id,
                        tax_amount=amount, tax_amount_after_discount_amount=amount, description=account)


class TestTaxTypes(UnitTestCase):
    def test_from_the_template_rows(self):
        si = _invoice(items=[frappe._dict(name="a", item_tax_template="T1"), frappe._dict(name="b", item_tax_template=None)],
                      taxes=[_tax("otv", 1, OTV_ACC), _tax("kdv", 2, KDV_ACC)])
        with patch.object(tax_types, "template_codes", return_value={"T1": {OTV_ACC: "0074", KDV_ACC: "0015"}}):
            self.assertEqual(tax_types.row_types(si), {"otv": "0074", "kdv": "0015"})
        with patch.object(tax_types, "template_codes", return_value={}):  # no codes: KDV, as before
            self.assertEqual(tax_types.row_types(si), {"otv": "0015", "kdv": "0015"})
        with patch.object(tax_types, "template_codes", return_value={"T1": {OTV_ACC: "0074"}, "T2": {OTV_ACC: "0071"}}):
            with self.assertRaisesRegex(frappe.ValidationError, "farklı GİB vergi kodları"):
                tax_types.row_types(si)

    def test_withholding_codes_are_not_tax_types(self):
        names = frappe.get_all("Item Tax Template", pluck="name", limit=1)
        if not names:
            self.skipTest("no Item Tax Template")
        rows = [frappe._dict(parent=names[0], tax_type=KDV_ACC, gib_tax_code="624"),
                frappe._dict(parent=names[0], tax_type=OTV_ACC, gib_tax_code="0074")]
        with patch.object(frappe, "get_all", return_value=rows):
            self.assertEqual(tax_types.template_codes(names), {names[0]: {OTV_ACC: "0074"}})

    def test_the_tax_of_an_exemption_code(self):
        self.assertEqual(tax_types.codes_of("KDV"), {"0015"})
        self.assertEqual(tax_types.codes_of("Konaklama Vergisi"), {"0059"})
        self.assertTrue({"0015", "0074"} <= tax_types.codes_of("KDV, ÖTV"))
        self.assertEqual(tax_types.scheme_name("0015"), "KDV")

    def test_kdv_over_otv(self):
        items = [frappe._dict(name="a", idx=1, net_amount=1000.0, item_tax_template=None)]
        taxes = [_tax("otv", 1, OTV_ACC, amount=100.0), _tax("kdv", 2, KDV_ACC, "On Previous Row Total", 220.0, row_id=1)]
        details = [frappe._dict(item_row="a", tax_row="otv", rate=10.0, amount=100.0),
                   frappe._dict(item_row="a", tax_row="kdv", rate=20.0, amount=220.0)]
        si = _Invoice(_invoice(items=items, taxes=taxes, item_wise_tax_details=details, currency="TRY", conversion_rate=1))
        with patch.object(tax_types, "row_types", return_value={"otv": "0074", "kdv": "0015"}):
            rows = sales_invoice._line_taxes(si, {})["a"]
        self.assertEqual([(r["type"], r["rate"], r["taxable"], r["tax"]) for r in rows],
                         [("0074", 10.0, 1000.0, 100.0), ("0015", 20.0, 1100.0, 220.0)])

    def test_previous_row_must_point_back(self):
        si = _invoice(taxes=[_tax("kdv", 1, KDV_ACC, "On Previous Row Total", row_id=1)])
        with self.assertRaisesRegex(frappe.ValidationError, "önceki bir satırı"):
            tax_types.earlier_rows(si, si["taxes"][0])

    def test_direction_warning(self):
        doc = _invoice(items=[frappe._dict(item_tax_template="Alış %20")])
        with patch.object(tax_types, "purchase_templates", return_value=["Alış %20"]):
            self.assertIn("GİB Alış Şablonu", tax_types.direction_hint(doc))
        with patch.object(tax_types, "purchase_templates", return_value=[]):
            self.assertIsNone(tax_types.direction_hint(doc))


class TestInvoiceTypes(UnitTestCase):
    def _type(self, codes=(), accommodation=False, **values):
        si = _invoice(items=[frappe._dict(name=f"r{i}") for i in range(max(len(codes), 1))], **values)
        exemptions = {f"r{i}": {"code": code} for i, code in enumerate(codes)}
        with patch.object(tax_types, "has_accommodation_tax", return_value=accommodation):
            return sales_invoice._invoice_type(si, exemptions, {})

    def test_chosen_on_the_invoice(self):
        self.assertEqual(self._type(ebelge_invoice_type="SARJ"), "SARJ")
        self.assertEqual(self._type(ebelge_invoice_type="TEKNOLOJIDESTEK"), "TEKNOLOJIDESTEK")
        with self.assertRaisesRegex(frappe.ValidationError, "tek fatura tipi"):
            self._type(["301"], ebelge_invoice_type="SARJ")
        with self.assertRaisesRegex(frappe.ValidationError, "Faturada Seçilir"):
            self._type(ebelge_invoice_type="SATIS")
        with self.assertRaisesRegex(frappe.ValidationError, "iade"):
            self._type(ebelge_invoice_type="SARJ", is_return=1)

    def test_accommodation_tax(self):
        self.assertEqual(self._type(accommodation=True), "KONAKLAMAVERGISI")
        # Diplomatic exemption (001): no Konaklama Vergisi is charged, the invoice is ISTISNA; next to
        # lines that are charged it, it would need two types.
        self.assertEqual(self._type(["001"]), "ISTISNA")
        with self.assertRaisesRegex(frappe.ValidationError, "tek fatura tipi"):
            self._type(["001"], accommodation=True)

    def test_scenario_of_a_chosen_type(self):
        self.assertEqual(scenarios._type_profile("SARJ"), "ENERJI")
        self.assertEqual(scenarios._type_profile("TEKNOLOJIDESTEK"), "EARSIVFATURA")
        scenarios.check_profile("EARSIVFATURA", scenarios.EARSIV, invoice_type="SARJANLIK")  # eArsiv.xsd
        with self.assertRaisesRegex(frappe.ValidationError, "olamaz"):
            scenarios.check_profile("ENERJI", scenarios.EFATURA, invoice_type="SATIS")  # rule 177


class TestSpecialBase(UnitTestCase):
    def test_kdv_on_the_special_base(self):
        si = _invoice(items=[frappe._dict(name="a", idx=1, gib_special_base=600.0, item_tax_template="OM")])
        exemptions = {"a": {"code": "806", "family": "OZELMATRAH"}}
        line_taxes = {"a": [{"type": "0015", "rate": 0.0, "taxable": 1000.0, "tax": 0.0, "code": "806"}]}
        with patch.object(special_base, "rate", return_value=20):
            self.assertEqual(special_base.problems(si, exemptions), [])
            special_base.apply(si, line_taxes, exemptions, 2)
        self.assertEqual(line_taxes["a"][0], {"type": "0015", "rate": 20, "taxable": 600.0, "tax": 120.0, "code": "806", "included": True})

    def test_missing(self):
        si = _invoice(items=[frappe._dict(name="a", idx=1, gib_special_base=0, item_tax_template="OM")])
        with patch.object(special_base, "rate", return_value=0):
            found = " ".join(special_base.problems(si, {"a": {"code": "806", "family": "OZELMATRAH"}}))
        self.assertIn("Özel Matrah tutarı", found)
        self.assertIn("Özel Matrah KDV Oranı", found)


class TestEnergy(UnitTestCase):
    COMPLETE = dict(vehicle_plate="35 abc 123", charge_start="2026-12-01 08:00:00", charge_end="2026-12-01 09:00:00",
                    esu_report_id="B0E502A8-122C-4061-BE02-8133A5788177", esu_report_date="2026-12-01", esu_serial_no="45225")

    def test_complete(self):
        for kind in ("SARJ", "SARJANLIK"):
            self.assertEqual(energy.problems(_invoice(**self.COMPLETE), kind), [])
        self.assertEqual(energy.identifications(_invoice(**self.COMPLETE), "SARJ"), [{"id": "35ABC123", "schemeid": "PLAKA"}])
        self.assertEqual(energy.problems(_invoice(), "SATIS"), [])

    def test_found(self):
        found = " ".join(energy.problems(_invoice(**{**self.COMPLETE, "vehicle_plate": "", "esu_report_id": "x",
                                                     "charge_end": "2026-12-01 07:00:00"}), "SARJ"))
        for text in ("Araç Plakası", "ESU Rapor ID", "başlangıçtan önce"):
            self.assertIn(text, found)
        self.assertIn("Seri No", " ".join(energy.problems(_invoice(**{**self.COMPLETE, "esu_serial_no": ""}), "SARJANLIK")))


class TestTechnologySupport(UnitTestCase):
    def test_devices(self):
        phone = frappe._dict(idx=1, gib_device_kind="TELEFON", gib_device_id="356938035643809")
        tablet = frappe._dict(idx=2, gib_device_kind="TABLET_PC", gib_device_id="", serial_no="R52N80ABCDE")
        si = _invoice(items=[phone, tablet], tax_id="10000000146")
        self.assertEqual(technology.problems(si, "TEKNOLOJIDESTEK"), [])
        self.assertEqual(technology.item_ids(tablet, "TEKNOLOJIDESTEK"), [("R52N80ABCDE", "TABLET_PC")])
        self.assertEqual(technology.item_ids(phone, "SATIS"), [])

    def test_found(self):
        si = _invoice(items=[frappe._dict(idx=1, gib_device_kind=None, serial_no="A\nB")], tax_id="1234567890")
        found = " ".join(technology.problems(si, "TEKNOLOJIDESTEK"))
        for text in ("TCKN", "Teknoloji Destek Cihazı", "IMEI"):
            self.assertIn(text, found)
