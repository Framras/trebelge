"""S6: ILAC_TIBBICIHAZ, IDIS and IDISIRSALIYE (GİB's guides and schematron; scenarios.json)."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import scenarios
from trebelge.outgoing import idis, medicine


def _doc(doctype="Sales Invoice", items=(), **values):
    return frappe._dict(doctype=doctype, items=[frappe._dict(idx=i + 1, **row) for i, row in enumerate(items)], **values)


class TestSupported(UnitTestCase):
    def test_profiles(self):
        for profile in ("IDIS", "IDISIRSALIYE"):
            self.assertIn(profile, scenarios.SUPPORTED_PROFILES)


class TestIdis(UnitTestCase):
    def test_shipment_and_labels(self):
        doc = _doc(idis_shipment_no="se-1345840", items=[{"idis_label_nos": "AB1234567\nab7654321"}])
        self.assertEqual(idis.problems(doc, "IDIS"), [])
        self.assertEqual(idis.supplier_identifications(doc, "IDIS"), [{"id": "SE-1345840", "schemeid": "SEVKIYATNO"}])
        self.assertEqual(idis.item_ids(doc["items"][0], "IDISIRSALIYE"), [("AB1234567", "ETIKETNO"), ("AB7654321", "ETIKETNO")])
        self.assertEqual(idis.item_ids(doc["items"][0], "TICARIFATURA"), [])
        self.assertEqual(idis.supplier_identifications(doc, "EARSIVFATURA"), [])

    def test_problems(self):
        doc = _doc(idis_shipment_no="SE-123", items=[{"idis_label_nos": ""}, {"idis_label_nos": "A12345678"}])
        found = idis.problems(doc, "IDIS")
        self.assertEqual(len(found), 3)
        self.assertIn("Sevkiyat No", found[0])
        self.assertIn("Kalem 1", found[1])
        self.assertIn("A12345678", found[2])
        self.assertEqual(idis.problems(doc, "TEMELIRSALIYE"), [])


DEVICE = ("(UNO)8680222690047(LNO)0714450(URT)250218", "TIBBICIHAZ")


def _supplier(item):
    """Stands in for the app that tracks the goods (trsbuts): None, no goods of its."""
    return item.get("answer")


class TestMedicine(UnitTestCase):
    def _hooked(self, *paths):
        original = frappe.get_hooks
        return patch.object(
            frappe,
            "get_hooks",
            side_effect=lambda hook=None, *args, **kwargs: list(paths) if hook == medicine.HOOK else original(hook, *args, **kwargs),
        )

    def test_scenario_only_with_an_app_that_supplies_the_ids(self):
        with self._hooked():
            self.assertNotIn("ILAC_TIBBICIHAZ", scenarios.supported_profiles())
            self.assertLessEqual(scenarios.SUPPORTED_PROFILES, scenarios.supported_profiles())
        with self._hooked(f"{__name__}._supplier"):
            self.assertIn("ILAC_TIBBICIHAZ", scenarios.supported_profiles())

    def test_ids_come_from_the_app_and_other_goods_are_diger(self):
        doc = _doc(items=[{"answer": [DEVICE]}, {"answer": None}])
        with self._hooked(f"{__name__}._supplier"):
            self.assertEqual(medicine.item_ids(doc["items"][0], "ILAC_TIBBICIHAZ"), [DEVICE])
            self.assertEqual(medicine.item_ids(doc["items"][1], "ILAC_TIBBICIHAZ"), [("1111111111", "DIGER")])
            self.assertEqual(medicine.item_ids(doc["items"][0], "TICARIFATURA"), [])
            self.assertEqual(medicine.problems(doc, "ILAC_TIBBICIHAZ"), [])

    def test_goods_without_ids_stop_the_invoice(self):
        doc = _doc(items=[{"answer": None}, {"answer": []}])
        with self._hooked(f"{__name__}._supplier"):
            found = medicine.problems(doc, "ILAC_TIBBICIHAZ")
            self.assertEqual(len(found), 1)
            self.assertIn("Kalem 2", found[0])
            self.assertEqual(medicine.problems(doc, "TICARIFATURA"), [])
            self.assertRaises(frappe.ValidationError, medicine.check, doc, "ILAC_TIBBICIHAZ")
