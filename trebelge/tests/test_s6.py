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
        for profile in ("ILAC_TIBBICIHAZ", "IDIS", "IDISIRSALIYE"):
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
        with self.assertRaisesRegex(frappe.ValidationError, "IDIS"):
            idis.check(doc, "IDISIRSALIYE")


class TestMedicine(UnitTestCase):
    def test_typed_ids_and_other_goods(self):
        doc = _doc(items=[
            {"gib_tracking_kind": "ILAC", "gib_tracking_ids": "(GTIN)8680222690047(BN)0714450(SN)9546433(XD)210909\n"},
            {"gib_tracking_kind": None},
        ])
        self.assertEqual(medicine.item_ids(doc["items"][0], "ILAC_TIBBICIHAZ"),
                         [("(GTIN)8680222690047(BN)0714450(SN)9546433(XD)210909", "ILAC")])
        self.assertEqual(medicine.item_ids(doc["items"][1], "ILAC_TIBBICIHAZ"), [("1111111111", "DIGER")])
        self.assertEqual(medicine.item_ids(doc["items"][1], "TICARIFATURA"), [])
        self.assertEqual(medicine.problems(doc, "ILAC_TIBBICIHAZ"), [])

    def _built(self, kind, entries, batch):
        item = frappe._dict(idx=1, item_code="I", gib_tracking_kind=kind, gib_tracking_ids="")
        with (
            patch.object(medicine, "gtin", return_value="8680222690047"),
            patch.object(medicine, "_entries", return_value=[frappe._dict(e) for e in entries]),
            patch.object(medicine.frappe, "get_all", return_value=[frappe._dict(batch)] if batch else []),
        ):
            return medicine.built_ids(item)

    def test_built_from_gtin_batch_serial(self):
        batch = {"name": "B1", "batch_id": "0714450", "expiry_date": "2027-09-09", "manufacturing_date": "2025-02-18"}
        self.assertEqual(
            self._built("ILAC", [{"serial_no": "9546433", "batch_no": "B1"}, {"serial_no": "9546434", "batch_no": "B1"}], batch),
            ["(GTIN)8680222690047(BN)0714450(SN)9546433(XD)270909", "(GTIN)8680222690047(BN)0714450(SN)9546434(XD)270909"],
        )
        # A medical device with a lot only: SNO left out, the production date.
        self.assertEqual(
            self._built("TIBBICIHAZ", [{"serial_no": None, "batch_no": "B1"}, {"serial_no": None, "batch_no": "B1"}], batch),
            ["(UNO)8680222690047(LNO)0714450(URT)250218"],
        )
        # A medicine without a serial number: GİB requires SN, so nothing is built.
        self.assertEqual(self._built("ILAC", [{"serial_no": None, "batch_no": "B1"}], batch), [])
        self.assertEqual(self._built("ILAC", [{"serial_no": "1", "batch_no": "X"}], None), [])

    def test_missing_ids_warned(self):
        doc = _doc(items=[{"item_code": "I", "gib_tracking_kind": "TIBBICIHAZ", "gib_tracking_ids": ""}])
        with patch.object(medicine, "built_ids", return_value=[]):
            self.assertIn("Kalem 1", medicine.problems(doc, "ILAC_TIBBICIHAZ")[0])
            self.assertEqual(medicine.problems(doc, "TICARIFATURA"), [])
