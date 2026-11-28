# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from trebelge.codelists import validate_for_production, warn_on_read


class TestCodeLists(IntegrationTestCase):
    def test_read_warns_and_production_throws(self):
        with patch.object(frappe.logger("trebelge"), "warning") as warned:
            warn_on_read("ProfileID", "BU_KOD_YOK")
            self.assertTrue(warned.called)
            warned.reset_mock()
            warn_on_read("ProfileID", "TEMELFATURA")
            self.assertFalse(warned.called)

        validate_for_production("ProfileID", "TEMELFATURA")
        validate_for_production("UnitCode", "C62")
        with self.assertRaises(frappe.ValidationError):
            validate_for_production("ProfileID", "BU_KOD_YOK")
        with self.assertRaises(frappe.ValidationError):
            validate_for_production("InvoiceTypeCode", "")


class TestGibCodeLists(IntegrationTestCase):
    def test_sync_inserts_current_gib_codes(self):
        from trebelge.codelists import gib_code_lists, is_known, sync_gib_code_lists

        lists = gib_code_lists()
        self.assertIn("TEVKIFATIADE", lists["InvoiceTypeCodeList"])
        self.assertNotIn("SGK", lists["ProfileIDType"])

        sync_gib_code_lists()

        for kind, code in (
            ("ProfileID", "KAMU"),
            ("ProfileID", "EARSIVFATURA"),
            ("InvoiceTypeCode", "TEVKIFATIADE"),
            ("CurrencyCode", "EUR"),
            ("CountryCode", "TR"),
            ("TaxTypeCode", "0015"),
            ("PartyIdentificationScheme", "VKN"),
            ("UnitCode", "NIU"),
            ("UnitCode", "BX"),
        ):
            with self.subTest(kind=kind, code=code):
                self.assertTrue(is_known(kind, code))
        self.assertEqual(frappe.db.get_value("UBL TR TaxTypeCode", "0015", "taxtypeshortname"), "KDV")
        self.assertTrue(frappe.db.get_value("UBL TR Country", "TR", "country"))
        # GİB writes this list as value ="..."; it was skipped before.
        self.assertGreater(len(lists["UnitCodeList"]), 2000)

    def test_sync_is_idempotent(self):
        from trebelge.codelists import sync_gib_code_lists

        sync_gib_code_lists()
        count = frappe.db.count("UBL TR CurrencyCode")
        sync_gib_code_lists()
        self.assertEqual(frappe.db.count("UBL TR CurrencyCode"), count)


class TestTaxExemptionReasons(IntegrationTestCase):
    def test_official_names_and_families(self):
        from trebelge.codelists import sync_tax_exemption_reasons

        frappe.db.set_value("UBL TR TaxExemptionReasonCode", "701", "taxexemptionreasoncodename", None)
        sync_tax_exemption_reasons()

        row = frappe.db.get_value(
            "UBL TR TaxExemptionReasonCode", "701", ["taxexemptionreasoncodename", "invoicetypecode"], as_dict=True
        )
        self.assertEqual(row.taxexemptionreasoncodename, "3065 s. KDV Kanununun 11/1-c md. Kapsamındaki İhraç Kayıtlı Satış")
        self.assertEqual(row.invoicetypecode, "IHRACKAYITLI")
        self.assertEqual(frappe.db.get_value("UBL TR TaxExemptionReasonCode", "301", "invoicetypecode"), "ISTISNA")
        self.assertTrue(frappe.db.exists("UBL TR TaxExemptionReasonCode", "501"))  # schematron only, no name
        count = frappe.db.count("UBL TR TaxExemptionReasonCode")
        sync_tax_exemption_reasons()
        self.assertEqual(frappe.db.count("UBL TR TaxExemptionReasonCode"), count)
