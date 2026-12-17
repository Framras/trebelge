"""Documents of older UBL-TR versions (TR1.0 / TR1.1, before 2015) and documents missing an element
the readers need."""

import uuid as uuidlib

import frappe
from frappe.tests import IntegrationTestCase

from trebelge.codelists import sync_gib_code_lists, sync_standard_disabled
from trebelge.gib_validation import GIB_DIR
from trebelge.incoming import read_invoice

SAMPLE = GIB_DIR / "samples" / "TicariFaturaOrnegi.xml"
SAMPLE_UUID = b"F47AC10B-58CC-4372-A567-0E02B2C3D479"


def _invoice(*replacements: tuple[bytes, bytes]) -> bytes:
    xml = SAMPLE.read_bytes().replace(SAMPLE_UUID, str(uuidlib.uuid4()).upper().encode())
    for old, new in replacements:
        assert old in xml, old
        xml = xml.replace(old, new)
    return xml


class TestOlderDocuments(IntegrationTestCase):
    def setUp(self):
        # The sample's lines use unit codes (NIU, BX) that only GİB's full list has.
        sync_gib_code_lists()

    def test_a_tr10_invoice_in_trl_is_read(self):
        frappe.db.delete("UBL TR CurrencyCode", {"name": "TRL"})
        sync_standard_disabled()
        self.assertEqual(frappe.db.get_value("UBL TR CurrencyCode", "TRL", "standard_disabled"), 1)

        name = read_invoice(
            _invoice(
                (b"<cbc:UBLVersionID>2.1</cbc:UBLVersionID>", b"<cbc:UBLVersionID>2.0</cbc:UBLVersionID>"),
                (b"<cbc:CustomizationID>TR1.2</cbc:CustomizationID>", b"<cbc:CustomizationID>TR1.0</cbc:CustomizationID>"),
                (b"TRY", b"TRL"),
            )
        )

        invoice = frappe.get_doc("UBL TR Invoice", name)
        self.assertEqual((invoice.ublversionid, invoice.customizationid), ("2.0", "TR1.0"))
        self.assertEqual(invoice.documentcurrencycode, "TRL")

    def test_a_missing_mandatory_element_is_named(self):
        for element, start, end in (
            ("cbc:CopyIndicator", b"<cbc:CopyIndicator>", b"</cbc:CopyIndicator>"),
            ("cac:LegalMonetaryTotal", b"<cac:LegalMonetaryTotal>", b"</cac:LegalMonetaryTotal>"),
        ):
            xml = _invoice()
            xml = xml[: xml.index(start)] + xml[xml.index(end) + len(end) :]
            with self.assertRaisesRegex(frappe.ValidationError, element):
                read_invoice(xml)
