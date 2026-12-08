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


class TestTaxTypeNames(IntegrationTestCase):
    def test_official_names_fill_the_empty_ones_and_keep_what_users_wrote(self):
        from trebelge.codelists import sync_gib_code_lists, sync_tax_type_names

        sync_gib_code_lists()
        frappe.db.set_value("UBL TR TaxTypeCode", "0071", {"taxtypename": None, "taxtypeshortname": None})
        frappe.db.set_value("UBL TR TaxTypeCode", "4080", {"taxtypename": "Bizim adımız", "taxtypeshortname": None})
        frappe.db.set_value("UBL TR TaxTypeCode", "624", "taxtypename", None)

        sync_tax_type_names()

        self.assertEqual(
            frappe.db.get_value("UBL TR TaxTypeCode", "0071", ["taxtypename", "taxtypeshortname"]),
            ("Petrol Ve Doğalgaz Ürünlerine İlişkin Özel Tüketim Vergisi", "ÖTV 1.LİSTE"),
        )
        self.assertEqual(
            frappe.db.get_value("UBL TR TaxTypeCode", "4080", ["taxtypename", "taxtypeshortname"]),
            ("Bizim adımız", "Ö.İLETİŞİM V"),  # the user's name stays; the empty short name is filled
        )
        self.assertTrue(frappe.db.get_value("UBL TR TaxTypeCode", "624", "taxtypename"))  # from the withholding list
        self.assertEqual(frappe.get_meta("UBL TR TaxTypeCode").search_fields, "taxtypeshortname,taxtypename")
        name_field = frappe.get_meta("Item Tax Template Detail").get_field("gib_tax_name")
        self.assertEqual((name_field.fetch_from, name_field.read_only), ("gib_tax_code.taxtypename", 1))


class TestPaymentMeans(IntegrationTestCase):
    def test_initial_set_is_complete_and_keeps_what_users_wrote(self):
        from trebelge.codelists import gib_code_lists, sync_payment_means

        doctype = "UBL TR Paymentmeanscode"
        frappe.db.set_value(doctype, "42", {"description": "Havale", "explanation": None})
        frappe.db.delete(doctype, {"name": "20"})
        sync_payment_means()
        self.assertEqual(frappe.db.get_value(doctype, "42", ["description", "explanation"]), ("Havale", "Payment to bank account"))
        self.assertEqual(frappe.db.get_value(doctype, "20", "description"), "Çek")
        codes = gib_code_lists()["PaymentMeansCodeTypeList"]
        self.assertEqual(frappe.db.count(doctype, {"name": ["in", codes], "description": ["is", "set"]}), len(codes))


class TestUsersEdits(IntegrationTestCase):
    def test_migrate_keeps_what_users_wrote(self):
        from frappe.utils.fixtures import sync_fixtures

        from trebelge import hooks

        edits = {
            ("UBL TR ProfileID", "TEMELFATURA"): "description",
            ("UBL TR InvoiceTypeCode", "SATIS"): "description",
            ("UBL TR TaxExemptionReasonCode", "701"): "taxexemptionreasoncodename",
            ("UBL TR Withholdingtaxcode", "603-70"): "description",
            ("UBL TR Unitcodes", "C62"): "unitcodename",
            ("UBL TR TransportModeCode", "3"): "transportmodename",
            ("UBL TR Paymentmeanscode", "42"): "description",
        }
        for (doctype, name), field in edits.items():
            frappe.db.set_value(doctype, name, field, "_Test elle yazıldı")
        # What migrate runs; the import commits, which a test must not.
        with patch.object(frappe.db, "commit"):
            sync_fixtures("trebelge")
        for method in hooks.after_migrate:
            frappe.get_attr(method)()
        for (doctype, name), field in edits.items():
            with self.subTest(doctype=doctype):
                self.assertEqual(frappe.db.get_value(doctype, name, field), "_Test elle yazıldı")
