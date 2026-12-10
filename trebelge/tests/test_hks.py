"""S5: Hal Kayıt Sistemi (HKS, HKSIRSALIYE); every line carries its 19-character künye number."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import scenarios
from trebelge.outgoing import hks

KUNYE = "1231231231231231123"


def _doc(doctype="Sales Invoice", *kunyes, **values):
    return frappe._dict(
        doctype=doctype, items=[frappe._dict(idx=i + 1, hks_kunye_no=k) for i, k in enumerate(kunyes)], **values
    )


class TestRules(UnitTestCase):
    def test_hks_scenarios_and_types(self):
        self.assertTrue(hks.applies("HKS"))
        self.assertTrue(hks.applies("HKSIRSALIYE"))
        self.assertTrue(hks.applies("EARSIVFATURA", "HKSSATIS"))
        self.assertFalse(hks.applies("EARSIVFATURA", "SATIS"))
        self.assertFalse(hks.applies("TICARIFATURA", "SATIS"))

    def test_earchive_type(self):
        self.assertEqual(hks.earchive_type("SATIS"), "HKSSATIS")
        self.assertEqual(hks.earchive_type("ISTISNA"), "ISTISNA")

    def test_supported_but_not_the_commission_merchant(self):
        self.assertIn("HKS", scenarios.SUPPORTED_PROFILES)
        self.assertIn("HKSIRSALIYE", scenarios.SUPPORTED_PROFILES)
        self.assertIn("HKSSATIS", scenarios.SUPPORTED_INVOICE_TYPES)
        # No GİB guide for the deduction lines: not produced.
        self.assertNotIn("KOMISYONCU", scenarios.SUPPORTED_INVOICE_TYPES)
        self.assertNotIn("HKSKOMISYONCU", scenarios.SUPPORTED_INVOICE_TYPES)


class TestKunye(UnitTestCase):
    def test_every_line_needs_19_characters(self):
        doc = _doc("Sales Invoice", KUNYE, " " + KUNYE + " ", "123", None)
        found = hks.problems(doc, "HKS")
        self.assertEqual(len(found), 2)
        self.assertIn("Kalem 3", found[0])
        self.assertIn("Kalem 4", found[1])
        self.assertEqual(hks.problems(doc, "TICARIFATURA"), [])
        self.assertEqual(len(hks.problems(_doc("Delivery Note", None), "HKSIRSALIYE")), 1)

    def test_check_refuses(self):
        with self.assertRaisesRegex(frappe.ValidationError, "HKS Künye No"):
            hks.check(_doc("Sales Invoice", "x"), "EARSIVFATURA", "HKSSATIS")
        hks.check(_doc("Sales Invoice", KUNYE), "HKS")

    def test_item_ids(self):
        item = frappe._dict(hks_kunye_no=KUNYE)
        self.assertEqual(hks.item_ids(item, "HKS"), [(KUNYE, "KUNYENO")])
        self.assertEqual(hks.item_ids(item, "HKSIRSALIYE"), [(KUNYE, "KUNYENO")])
        self.assertEqual(hks.item_ids(item, "TICARIFATURA"), [])


class TestFinalType(UnitTestCase):
    def test_hks_on_earchive_takes_the_hks_type(self):
        doc = _doc("Sales Invoice", KUNYE)
        with patch.object(scenarios, "chosen", return_value="HKS"):
            self.assertEqual(scenarios.final_type(doc, "EARSIVFATURA", "SATIS"), "HKSSATIS")
            self.assertEqual(scenarios.final_type(doc, "HKS", "SATIS"), "SATIS")  # e-Fatura: the HKS scenario
        with patch.object(scenarios, "chosen", return_value="TICARIFATURA"):
            self.assertEqual(scenarios.final_type(doc, "EARSIVFATURA", "SATIS"), "SATIS")


class TestReceived(UnitTestCase):
    def test_scheme_is_kept_and_shown(self):
        from xml.etree.ElementTree import fromstring

        from trebelge.TRUBLCommonElementsStrategy.TRUBLItemIdentification import TRUBLItemIdentification

        cac = "{urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2}"
        cbc = "{urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2}"
        element = fromstring(
            f'<cac:AdditionalItemIdentification xmlns:cac="{cac[1:-1]}" xmlns:cbc="{cbc[1:-1]}">'
            f'<cbc:ID schemeID="KUNYENO">{KUNYE}</cbc:ID></cac:AdditionalItemIdentification>'
        )
        with patch.object(TRUBLItemIdentification, "_get_frappedoc", side_effect=lambda doctype, values: values):
            self.assertEqual(
                TRUBLItemIdentification().process_element(element, cbc, cac), {"id": KUNYE, "idschemeid": "KUNYENO"}
            )

    def test_purchase_row_shows_the_ids(self):
        from trebelge import incoming_purchase

        item = frappe._dict(additionalitemid=[frappe._dict(itemidentification="A"), frappe._dict(itemidentification="B")])
        rows = [frappe._dict(name="A", id=KUNYE, idschemeid="KUNYENO"), frappe._dict(name="B", id="X1", idschemeid=None)]
        with patch.object(incoming_purchase.frappe, "get_all", return_value=rows):
            self.assertEqual(incoming_purchase.ebelge_item_ids(item), f"KUNYENO {KUNYE}, X1")
        self.assertIsNone(incoming_purchase.ebelge_item_ids(frappe._dict()))
