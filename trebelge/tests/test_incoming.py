import uuid as uuidlib

import frappe
from frappe.tests import IntegrationTestCase

from trebelge.codelists import sync_gib_code_lists
from trebelge.gib_validation import GIB_DIR
from trebelge.incoming import read_despatch, read_invoice
from trebelge.outgoing.delivery_note import make_ubl_despatch
from trebelge.outgoing.despatch_xml import despatch_xml
from trebelge.tests.test_outgoing_delivery_note import DESPATCH_ID, DeliveryNoteCase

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
        # KDV breakdowns are stored (the reader used to drop them): rate per header and line.
        header = frappe.get_doc("UBL TR TaxTotal", invoice.taxtotal[0].taxtotal)
        self.assertEqual(
            [frappe.db.get_value("UBL TR TaxSubtotal", row.taxsubtotal, "percent") for row in header.taxsubtotal], [18]
        )
        line = frappe.get_doc("UBL TR InvoiceLine", invoice.invoicelinesummary[0].invoiceline)
        self.assertEqual([frappe.db.get_value("UBL TR TaxSubtotal", r.taxsubtotal, "percent") for r in line.taxsubtotals], [18])
        count = frappe.db.count("UBL TR Invoice")
        self.assertEqual(read_invoice(xml), name)
        self.assertEqual(frappe.db.count("UBL TR Invoice"), count)

    def test_second_invoice_from_same_supplier_keeps_its_vkn(self):
        # The reader used to reuse a party matching on name/address only, without its identifications.
        sync_gib_code_lists()
        parties = []
        for _attempt in range(2):
            uuid = str(uuidlib.uuid4()).upper()
            name = read_invoice(SAMPLE.read_bytes().replace(b"F47AC10B-58CC-4372-A567-0E02B2C3D479", uuid.encode()))
            parties.append(frappe.db.get_value("UBL TR Invoice", name, "accountingsupplierparty"))
        for party in parties:
            ids = frappe.get_all("UBL TR PartyIdentification", filters={"parent": party}, pluck="id")
            self.assertIn("1288331521", ids)
        self.assertEqual(parties[0], parties[1])  # the same supplier is one party

    def test_other_documents_are_refused(self):
        despatch = b'<DespatchAdvice xmlns="urn:oasis:names:specification:ubl:schema:xsd:DespatchAdvice-2"/>'
        with self.assertRaises(frappe.ValidationError):
            read_invoice(despatch)


class TestReadDespatch(DeliveryNoteCase):
    def _incoming_xml(self) -> tuple[bytes, str]:
        """A despatch as another company's system would send it: our own writer, a new UUID."""
        dn = self._delivery_note(transporter=self.transporter.name, driver=self.driver.name, vehicle_no="35ABC123")
        name = make_ubl_despatch(dn.name, DESPATCH_ID)
        uuid = str(uuidlib.uuid4()).upper()
        return despatch_xml(name).replace(name.encode(), uuid.encode()), uuid

    def test_despatch_is_read_once(self):
        xml, uuid = self._incoming_xml()

        name = read_despatch(xml)

        despatch = frappe.get_doc("UBL TR Despatch Advice", name)
        self.assertEqual(name, uuid)
        self.assertEqual((despatch.id, despatch.profileid), (DESPATCH_ID, "TEMELIRSALIYE"))
        self.assertEqual([row.delivered.split()[0] for row in despatch.despatchline], ["3.0", "2.5"])
        self.assertTrue(despatch.despatchsupplierparty and despatch.shipment)
        count = frappe.db.count("UBL TR Despatch Advice")
        self.assertEqual(read_despatch(xml), name)
        self.assertEqual(frappe.db.count("UBL TR Despatch Advice"), count)

    def test_invoice_is_refused(self):
        with self.assertRaises(frappe.ValidationError):
            read_despatch(SAMPLE.read_bytes())


class TestGibSamples(IntegrationTestCase):
    """Every invoice and despatch in GİB's UBL-TR 1.2.1 package is read (incoming documents)."""

    def test_all_gib_samples_are_read(self):
        from lxml import etree

        sync_gib_code_lists()
        readers = {"Invoice": read_invoice, "DespatchAdvice": read_despatch}
        samples = sorted((GIB_DIR / "samples" / "ubltr").glob("*.xml"))
        self.assertGreaterEqual(len(samples), 33)
        for path in samples:
            xml = path.read_bytes()
            root = etree.fromstring(xml)
            uuid = root.findtext("{urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2}UUID")
            # Some samples share a UUID; give each its own so every one is really read.
            xml = xml.replace(uuid.encode(), str(uuidlib.uuid4()).upper().encode())
            with self.subTest(path.name):
                readers[etree.QName(root).localname](xml)
