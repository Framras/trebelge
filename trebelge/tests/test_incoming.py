import frappe
from frappe.tests import IntegrationTestCase

from trebelge.codelists import sync_gib_code_lists
from trebelge.gib_validation import GIB_DIR
from trebelge.incoming import read_invoice

SAMPLE = GIB_DIR / "samples" / "TicariFaturaOrnegi.xml"


class TestReadInvoice(IntegrationTestCase):
    def test_gib_sample_is_read_once(self):
        # The sample's lines use unit codes (NIU, BX) that only GİB's full list has.
        sync_gib_code_lists()
        xml = SAMPLE.read_bytes()

        name = read_invoice(xml)

        invoice = frappe.get_doc("UBL TR Invoice", name)
        self.assertEqual(name, "F47AC10B-58CC-4372-A567-0E02B2C3D479")
        self.assertEqual((invoice.id, invoice.profileid), ("GIB2009000000011", "TICARIFATURA"))
        self.assertEqual(len(invoice.invoicelinesummary), 8)
        self.assertTrue(invoice.accountingsupplierparty)
        count = frappe.db.count("UBL TR Invoice")
        self.assertEqual(read_invoice(xml), name)
        self.assertEqual(frappe.db.count("UBL TR Invoice"), count)

    def test_other_documents_are_refused(self):
        despatch = b'<DespatchAdvice xmlns="urn:oasis:names:specification:ubl:schema:xsd:DespatchAdvice-2"/>'
        with self.assertRaises(frappe.ValidationError):
            read_invoice(despatch)
