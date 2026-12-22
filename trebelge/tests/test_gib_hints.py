# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""What GİB refuses later, or cannot see, said when the document is saved; and a return without a number."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import scenarios, submit_check
from trebelge.outgoing.despatch_xml import despatch_xml
from trebelge.outgoing.delivery_note import make_ubl_despatch
from trebelge.outgoing.invoice_xml import validate_unsigned
from trebelge.tests.test_outgoing_delivery_note import DESPATCH_ID, DeliveryNoteCase


class TestTransportHint(UnitTestCase):
    def _hint(self, postal_code="35100", sent=True, doctype="Delivery Note", **values):
        doc = frappe._dict(doctype=doctype, shipping_address_name="A", target_warehouse_address="A", **values)
        with (
            patch.object(submit_check, "is_sent_here", return_value=sent),
            patch("trebelge.outgoing.sales_invoice._address_values", return_value={"postalzone": postal_code}),
        ):
            return scenarios.transport_hint(doc)

    def test_postal_code_with_gibs_message(self):
        self.assertIsNone(self._hint())
        for doctype in ("Delivery Note", "Stock Entry"):
            for code in (None, "3510", "82000", "SW1A 1AA"):
                self.assertIn("Hatalı Posta Kodu", self._hint(code, doctype=doctype))

    def test_plates(self):
        self.assertIsNone(self._hint(vehicle_no="35 abc 123", gib_trailer_plate="35-DR-456"))
        self.assertIn("Araç Plakası 35ABC ", self._hint(vehicle_no="35 ABC"))
        self.assertIn("Dorse Plakası CB1234AB ", self._hint(gib_trailer_plate="CB1234AB"))

    def test_nothing_when_no_e_despatch_is_sent(self):
        self.assertIsNone(self._hint(None, sent=False, vehicle_no="x"))

    def test_the_messages_are_gibs(self):
        from trebelge.gib_validation import SCHEMATRON_SOURCE

        text = (SCHEMATRON_SOURCE.parent / "UBL-TR_Common_Schematron.xml").read_text(encoding="utf-8")
        for message in (scenarios.GIB_POSTAL_CODE_MESSAGE, scenarios.GIB_WITHHOLDING_MESSAGE):
            for part in message.split("{0}"):
                self.assertIn(part, text)


class TestWithholdingHint(UnitTestCase):
    def test_a_code_gibs_list_lacks(self):
        for code, refused in (("650", True), ("603", False)):
            with patch("trebelge.outgoing.sales_invoice._withholdings", return_value={"a": {"code": code, "percent": 50}}):
                self.assertEqual("650" in (scenarios.withholding_hint(frappe._dict()) or ""), refused)


class TestReturnWithoutNumber(UnitTestCase):
    def test_refused_at_submit(self):
        doc = frappe._dict(doctype="Sales Invoice", name="R", is_return=1, posting_date="2026-12-22")
        with self.assertRaisesRegex(frappe.ValidationError, "bir faturaya bağlı değil"):
            submit_check._unsigned_xml(doc)
        with patch.object(frappe.db, "get_value", return_value=None):
            with self.assertRaisesRegex(frappe.ValidationError, "e-belge numarası yok"):
                submit_check._unsigned_xml(frappe._dict(doc, return_against="S"))


class TestForeignTrailer(DeliveryNoteCase):
    def test_gib_accepts_it(self):
        dn = self._delivery_note(driver=self.driver.name, vehicle_no="35ABC123")
        for plate, scheme in (("35 DR 456", "DORSEPLAKA"), ("CB 1234 AB", "YABANCIDORSEPLAKA")):
            dn.db_set("gib_trailer_plate", plate)
            xml = despatch_xml(make_ubl_despatch(dn.name, DESPATCH_ID, "TEMELIRSALIYE"))
            self.assertEqual(validate_unsigned(xml, "TEMELIRSALIYE")[0], [])
            self.assertIn(f'schemeID="{scheme}"', xml.decode())
