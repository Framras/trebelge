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
        # Each invoice has its own party record (records are not shared), with the same content.
        self.assertNotEqual(parties[0], parties[1])
        self.assertEqual(*[frappe.db.get_value("UBL TR Party", party, "partyname") for party in parties])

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


class TestReadWhatLiveSendersWrite(IntegrationTestCase):
    """What failed reading on live: a picture embedded in a note, a street name longer than 140
    characters, the party's EndpointID, empty names and URIs, a despatch time with a fraction and
    time zone. Everything is kept as written."""

    def test_invoice_fields_are_kept_whole(self):
        sync_gib_code_lists()
        picture = "Variable_Picture:" + "A" * 70000
        street = "Ş" * 150
        xml = (
            SAMPLE.read_text()
            .replace("F47AC10B-58CC-4372-A567-0E02B2C3D479", str(uuidlib.uuid4()).upper())
            .replace("<cbc:IssueDate>", f"<cbc:Note>{picture}</cbc:Note><cbc:IssueDate>", 1)
            .replace("Papatya Caddesi Yasemin Sokak", street)
            .replace(
                "<cbc:WebsiteURI>http://www.aaa.com.tr/</cbc:WebsiteURI>",
                "<cbc:WebsiteURI>http://www.aaa.com.tr/</cbc:WebsiteURI><cbc:EndpointID>FT40143525</cbc:EndpointID>",
            )
            .replace("<cbc:URI>#Signature</cbc:URI>", "<cbc:URI/>")
            .replace(
                "</cbc:PaymentNote>",
                "</cbc:PaymentNote><cac:FinancialInstitutionBranch><cbc:Name>Beşiktaş</cbc:Name>"
                "<cac:FinancialInstitution><cbc:Name/></cac:FinancialInstitution></cac:FinancialInstitutionBranch>",
            )
        )

        invoice = frappe.get_doc("UBL TR Invoice", read_invoice(xml.encode(), draw_pdf=False))

        self.assertIn(picture, [row.note for row in invoice.note])
        party = frappe.get_doc("UBL TR Party", invoice.accountingsupplierparty)
        self.assertEqual(party.endpointid, "FT40143525")
        self.assertEqual(frappe.db.get_value("UBL TR Address", party.postaladdress, "streetname"), street)


class TestReadDespatchTime(DeliveryNoteCase):
    def test_actual_despatch_time_with_fraction_and_time_zone(self):
        path = GIB_DIR / "samples" / "ubltr" / "Irsaliye-Ornek2.xml"
        xml = path.read_bytes()
        uuid = frappe.utils.cstr(xml).split("<cbc:UUID>")[1].split("<")[0]
        xml = xml.replace(uuid.encode(), str(uuidlib.uuid4()).upper().encode()).replace(
            b"<cbc:ActualDespatchTime>09:00:00</cbc:ActualDespatchTime>",
            b"<cbc:ActualDespatchTime>11:15:40.8400000+03:00</cbc:ActualDespatchTime>",
        )
        sync_gib_code_lists()

        despatch = frappe.get_doc("UBL TR Despatch Advice", read_despatch(xml, draw_pdf=False))

        shipment = frappe.get_doc("UBL TR Shipment", despatch.shipment)
        delivery = frappe.get_doc("UBL TR Delivery", shipment.delivery)
        time = frappe.db.get_value("UBL TR Despatch", delivery.despatch, "actualdespatchtime")
        self.assertEqual(str(time), "11:15:40")


class TestReadLock(IntegrationTestCase):
    def test_reading_holds_the_lock_until_the_transaction_ends(self):
        from trebelge.incoming import READ_LOCK

        sync_gib_code_lists()
        read_invoice(SAMPLE.read_bytes().replace(b"F47AC10B-58CC-4372-A567-0E02B2C3D479", str(uuidlib.uuid4()).upper().encode()))
        holder = frappe.db.sql("SELECT IS_USED_LOCK(%s), CONNECTION_ID()", (READ_LOCK,))[0]
        self.assertEqual(holder[0], holder[1])
        frappe.db.rollback()
        self.assertIsNone(frappe.db.sql("SELECT IS_USED_LOCK(%s)", (READ_LOCK,))[0][0])


class TestReadSchemaGaps(IntegrationTestCase):
    """Elements UBL-TR 1.2.1 defines that the reader missed: party contacts, misspelt element names,
    AdditionalItemProperty, a despatch line's OutstandingReason, the shipment's carriage value."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        sync_gib_code_lists()

    def test_invoice(self):
        mark = uuidlib.uuid4().hex[:10]
        instance = (
            f"<cac:ItemInstance><cbc:ProductTraceID>{mark}</cbc:ProductTraceID>"
            "<cbc:ManufactureDate>2026-01-02</cbc:ManufactureDate><cbc:ManufactureTime>10:11:12</cbc:ManufactureTime>"
            "<cac:AdditionalItemProperty><cbc:Name>Renk</cbc:Name><cbc:Value>Kırmızı</cbc:Value>"
            "<cbc:ListValue>A</cbc:ListValue><cbc:ListValue>B</cbc:ListValue>"
            "<cac:ItemPropertyGroup><cbc:ID>G1</cbc:ID><cbc:Name>Görünüm</cbc:Name></cac:ItemPropertyGroup>"
            "<cac:ItemPropertyRange><cbc:MinimumValue>1</cbc:MinimumValue><cbc:MaximumValue>9</cbc:MaximumValue></cac:ItemPropertyRange>"
            "</cac:AdditionalItemProperty>"
            "<cac:LotIdentification><cbc:LotNumberID>L1</cbc:LotNumberID>"
            "<cac:AdditionalItemProperty><cbc:Name>Nem</cbc:Name><cbc:Value>%5</cbc:Value></cac:AdditionalItemProperty>"
            "</cac:LotIdentification></cac:ItemInstance>"
        )
        xml = (
            SAMPLE.read_text()
            .replace("F47AC10B-58CC-4372-A567-0E02B2C3D479", str(uuidlib.uuid4()).upper())
            .replace(
                "</cac:AccountingSupplierParty>",
                f"<cac:DespatchContact><cbc:Name>{mark}</cbc:Name></cac:DespatchContact></cac:AccountingSupplierParty>",
            )
            .replace(
                "<cbc:WebsiteURI>http://www.aaa.com.tr/</cbc:WebsiteURI>",
                "<cbc:WebsiteURI>http://www.aaa.com.tr/</cbc:WebsiteURI><cac:PartyLegalEntity>"
                f"<cbc:RegistrationName>{mark}</cbc:RegistrationName>"
                "<cbc:SoleProprietorshipIndicator>true</cbc:SoleProprietorshipIndicator></cac:PartyLegalEntity>",
            )
            .replace("<cbc:Name>Masa Üstü Bilgisayar</cbc:Name>", "<cbc:Name>Masa Üstü Bilgisayar</cbc:Name>" + instance, 1)
        )

        invoice = frappe.get_doc("UBL TR Invoice", read_invoice(xml.encode(), draw_pdf=False))

        self.assertEqual(frappe.db.get_value("UBL TR Contact", invoice.accountingsuppliercontact, "contactname"), mark)
        legal = frappe.db.get_value("UBL TR PartyLegalEntity", {"registrationname": mark}, "soleprioprietorshipindicator")
        self.assertIn(str(legal).lower(), ("true", "1"))
        found = frappe.get_doc("UBL TR ItemInstance", {"producttraceid": mark})
        self.assertEqual((str(found.manufactureddate), str(found.manufacturedtime)), ("2026-01-02", "10:11:12"))
        own = frappe.get_doc("UBL TR ItemProperty", found.additionalitemproperties[0].itemproperty)
        self.assertEqual((own.propertyname, own.value, own.minimumvalue, own.maximumvalue), ("Renk", "Kırmızı", "1", "9"))
        self.assertEqual([row.note for row in own.listvalue], ["A", "B"])
        self.assertEqual([(row.id, row.groupname) for row in own.itempropertygroup], [("G1", "Görünüm")])
        lot = frappe.get_doc("UBL TR ItemProperty", found.lotadditionalitemproperties[0].itemproperty)
        self.assertEqual((lot.propertyname, lot.value), ("Nem", "%5"))

    def test_despatch(self):
        mark = uuidlib.uuid4().hex[:10]
        path = GIB_DIR / "samples" / "ubltr" / "Irsaliye-Ornek2.xml"
        text = path.read_text()
        uuid = text.split("<cbc:UUID>")[1].split("<")[0]
        xml = (
            text.replace(uuid, str(uuidlib.uuid4()).upper())
            .replace("Ürünlerin 10 tanesi daha sonra", f"{mark} daha sonra")
            .replace(
                "</cac:DeliveryCustomerParty>",
                f"<cac:DeliveryContact><cbc:Name>{mark}</cbc:Name></cac:DeliveryContact></cac:DeliveryCustomerParty>",
            )
            .replace(
                "<cac:Shipment>",
                '<cac:Shipment><cbc:DeclaredForCarriageValueAmount currencyID="TRY">123.45</cbc:DeclaredForCarriageValueAmount>',
                1,
            )
            .replace(
                "<cac:TransportHandlingUnit>",
                f"<cac:TransportHandlingUnit><cac:ActualPackage><cbc:ID>{mark}</cbc:ID>"
                "<cbc:PackingMaterial>Karton</cbc:PackingMaterial></cac:ActualPackage>"
                f"<cac:HazardousGoodsTransit><cbc:PackingCriteriaCode>{mark}</cbc:PackingCriteriaCode></cac:HazardousGoodsTransit>",
                1,
            )
        )

        despatch = frappe.get_doc("UBL TR Despatch Advice", read_despatch(xml.encode(), draw_pdf=False))

        self.assertEqual(frappe.db.get_value("UBL TR Contact", despatch.deliverycustomercontact, "contactname"), mark)
        self.assertTrue(frappe.db.exists("UBL TR Notes", {"parenttype": "UBL TR DespatchLine", "note": ["like", f"{mark} daha sonra%"]}))
        shipment = frappe.db.get_value(
            "UBL TR Shipment", despatch.shipment, ["declaredforcarriagevalueamount", "declaredcustomsvalueamount"]
        )
        self.assertEqual((float(shipment[0]), shipment[1] or None), (123.45, None))
        package = frappe.get_doc("UBL TR Package", {"id": mark})
        self.assertEqual([row.packagingmaterial for row in package.packagingmaterial], ["Karton"])
        self.assertTrue(frappe.db.exists("UBL TR HazardousGoodsTransit", {"packagingcriteriacode": mark}))
        # The handling unit holding the trailer plates is kept, with both plates.
        units = [row.transporthandlingunit for row in frappe.get_doc("UBL TR Shipment", despatch.shipment).transporthandlingunit]
        equipment = [
            row.transportequipment for unit in units for row in frappe.get_doc("UBL TR TransportHandlingUnit", unit).transportequipment
        ]
        plates = sorted(frappe.db.get_value("UBL TR TransportEquipment", name, "id") for name in equipment)
        self.assertEqual(plates, ["06DR4088", "06DR4099"])


class TestReadCreditNote(IntegrationTestCase):
    """A UBL-TR CreditNote is kept whole: lines with every part of CreditNoteLineType, repeated
    periods, discrepancy responses, delivery and payment terms. No ERPNext document is made."""

    def test_credit_note_is_read_whole(self):
        from pathlib import Path

        from trebelge.incoming import read_creditnote

        sync_gib_code_lists()
        uuid = str(uuidlib.uuid4()).upper()
        xml = (Path(__file__).parent / "samples" / "creditnote_full.xml").read_bytes().replace(b"UUID-PLACEHOLDER", uuid.encode())

        note = frappe.get_doc("UBL TR Credit Note", read_creditnote(xml))

        self.assertEqual((note.id, note.profileexecutioniid), ("MM12026000000001", "PX-1"))
        self.assertEqual([str(row.startdate) for row in note.invoiceperiods], ["2026-11-01", "2026-11-16"])
        self.assertEqual(len(note.discrepancyresponses), 1)
        self.assertEqual(len(note.deliverytermlines), 1)
        self.assertEqual(len(note.paymenttermlines), 2)
        self.assertEqual(len(note.creditnotelines), 1)
        line = frappe.get_doc("UBL TR CreditNoteLine", note.creditnotelines[0].creditnoteline)
        self.assertEqual((line.id, line.uuid, float(line.creditedquantity), line.creditedquantityunitcode), ("1", "LINE-UUID-1", 500.0, "KGM"))
        self.assertEqual([row.note for row in line.note], ["Satır notu 1", "Satır notu 2"])
        self.assertEqual((float(line.priceamount), float(line.itempriceextensionamount), line.accountingcost), (2.0, 980.0, "Ham madde"))
        self.assertEqual(frappe.db.get_value("UBL TR Item", line.item, "itemname"), "Kuru üzüm")
        self.assertEqual([len(line.discrepancyresponse), len(line.documentreference), len(line.deliveryterms)], [1, 1, 1])
        self.assertEqual([str(row.enddate) for row in line.invoiceperiod], ["2026-11-30"])
        sub = frappe.get_doc("UBL TR CreditNoteLine", line.subcreditnoteline[0].creditnoteline)
        self.assertEqual((sub.id, float(sub.creditedquantity)), ("1.1", 200.0))
        pricing = frappe.get_doc("UBL TR PricingReference", line.pricingreference)
        self.assertEqual([float(row.priceamount) for row in pricing.alternativeconditionprice], [2.25])
        quantity = frappe.get_doc("UBL TR ItemLocationQuantity", pricing.originalitemlocationquantity)
        self.assertEqual((float(quantity.minimumquantity), float(quantity.maximumquantity), float(quantity.priceamount)), (100.0, 900.0, 2.5))
        self.assertEqual([row.note for row in quantity.tradingrestrictions], ["İhracat yok"])
        self.assertEqual([(float(row.batchquantity), float(row.consumerunitquantity)) for row in quantity.deliveryunit], [(50.0, 5.0)])
        self.assertEqual([row.taxcategoryname for row in quantity.applicabletaxcategory], ["Stopaj"])
        self.assertEqual(float(quantity.dependentpercent), 10.0)
