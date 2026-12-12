# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import frappe
from frappe.utils import nowdate
from lxml import etree

from trebelge.gib_validation import GIB_DIR
from trebelge.outgoing.delivery_note import make_ubl_despatch
from trebelge.outgoing.despatch_xml import despatch_xml
from trebelge.outgoing.invoice_xml import validate_unsigned
from trebelge.tests.test_outgoing_sales_invoice import YEAR, SalesInvoiceCase, _address

DESPATCH_ID = f"IRS{YEAR}000000001"
NS = {
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}


class DeliveryNoteCase(SalesInvoiceCase):
    """Adds a carrier (Supplier with VKN and address) and a driver; no tests of its own."""

    def setUp(self):
        super().setUp()
        # Rolled back only per class: reuse the carrier the previous test created.
        name = "_Test eBelge Nakliyat A.Ş."
        if not frappe.db.exists("Supplier", name):
            frappe.get_doc(
                {
                    "doctype": "Supplier",
                    "supplier_name": name,
                    "supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}),
                    "is_transporter": 1,
                    "tax_id": "1111111111",
                }
            ).insert()
            _address("_Test eBelge Nakliyat", "Supplier", name)
        self.transporter = frappe.get_doc("Supplier", name)
        self.driver = frappe.get_doc(
            {"doctype": "Driver", "full_name": "Ahmet Can Yılmaz", "nationality_id": "10000000146"}
        ).insert()

    def _delivery_note(self, submit: bool = True, **extra) -> frappe.model.document.Document:
        dn = frappe.get_doc(
            {
                "doctype": "Delivery Note",
                "company": self.company,
                "customer": self.customer.name,
                "customer_address": self.customer_address,
                "company_address": self.company_address,
                "posting_date": nowdate(),
                "items": [
                    {"item_code": "_Test eBelge Kalem 1", "qty": 3, "uom": "_Test eBelge Adet", "rate": 90},
                    {"item_code": "_Test eBelge Kalem 2", "qty": 2.5, "uom": "_Test eBelge Adet", "rate": 50},
                ],
                **extra,
            }
        ).insert()
        if submit:
            dn.submit()
        return dn

    def _xml(self, dn, xslt: bytes | None = None) -> tuple[bytes, etree._Element]:
        xml = despatch_xml(make_ubl_despatch(dn.name, DESPATCH_ID), xslt=xslt)
        errors, _expected = validate_unsigned(xml, "TEMELIRSALIYE")
        self.assertEqual(errors, [], xml.decode())
        return xml, etree.fromstring(xml)


class TestDespatchAdvice(DeliveryNoteCase):
    def test_carrier_only(self):
        _xml, root = self._xml(self._delivery_note(transporter=self.transporter.name))

        self.assertEqual(root.findtext("cbc:ProfileID", namespaces=NS), "TEMELIRSALIYE")
        self.assertEqual(root.findtext("cbc:DespatchAdviceTypeCode", namespaces=NS), "SEVK")
        carrier = root.find("cac:Shipment/cac:Delivery/cac:CarrierParty", NS)
        self.assertEqual(carrier.findtext("cac:PartyIdentification/cbc:ID", namespaces=NS), "1111111111")
        self.assertIsNone(root.find(".//cac:DriverPerson", NS))
        lines = root.findall("cac:DespatchLine", NS)
        self.assertEqual([line.findtext("cbc:DeliveredQuantity", namespaces=NS) for line in lines], ["3", "2.5"])
        self.assertEqual(lines[0].find("cbc:DeliveredQuantity", NS).get("unitCode"), "C62")

    def test_printed_delivery_note_matbudan(self):
        dn = self._delivery_note(
            transporter=self.transporter.name,
            eirsaliye_type="MATBUDAN",
            printed_despatch_no="A-963403",
            printed_despatch_date="2026-12-01",
        )
        _xml, root = self._xml(dn)  # GİB XSD + schematron: MATBUDAN needs the printed note's reference
        self.assertEqual(root.findtext("cbc:DespatchAdviceTypeCode", namespaces=NS), "MATBUDAN")
        printed = root.find("cac:AdditionalDocumentReference", NS)
        self.assertEqual(
            [printed.findtext(f"cbc:{tag}", namespaces=NS) for tag in ("ID", "IssueDate", "DocumentType")],
            ["A-963403", "2026-12-01", "MATBU"],
        )

    def test_scenario_not_produced_yet_is_refused(self):
        dn = self._delivery_note(transporter=self.transporter.name, eirsaliye_scenario="HKSIRSALIYE")
        with self.assertRaisesRegex(frappe.ValidationError, "henüz"):
            make_ubl_despatch(dn.name, DESPATCH_ID)

    def test_order_line_is_the_sales_orders_row_and_its_customers_order(self):
        from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

        so = frappe.get_doc(
            {
                "doctype": "Sales Order",
                "company": self.company,
                "customer": self.customer.name,
                "customer_address": self.customer_address,
                "company_address": self.company_address,
                "transaction_date": nowdate(),
                "delivery_date": nowdate(),
                "po_no": "PO-1",
                "po_date": nowdate(),
                "items": [
                    {"item_code": "_Test eBelge Kalem 1", "qty": 3, "uom": "_Test eBelge Adet", "rate": 90},
                    {"item_code": "_Test eBelge Kalem 2", "qty": 2, "uom": "_Test eBelge Adet", "rate": 50},
                ],
            }
        ).insert()
        so.submit()
        dn = make_delivery_note(so.name)
        dn.items = dn.items[1:]
        dn.update({"transporter": self.transporter.name, "company_address": self.company_address})
        dn.insert()
        dn.submit()
        _xml, root = self._xml(dn)
        line = root.find("cac:DespatchLine/cac:OrderLineReference", NS)
        self.assertEqual([line.findtext(f"cbc:{tag}", namespaces=NS) for tag in ("LineID", "SalesOrderLineID")], ["2", "2"])
        self.assertEqual(line.findtext("cac:OrderReference/cbc:ID", namespaces=NS), "PO-1")

    def test_company_numbers_and_website_are_written_when_filled(self):
        from trebelge.outgoing.invoice_xml import invoice_xml
        from trebelge.outgoing.sales_invoice import make_ubl_invoice
        from trebelge.party import check_company_numbers

        company = frappe.get_doc("Company", self.company)
        company.mersis_no = "123"
        with self.assertRaisesRegex(frappe.ValidationError, "16 haneli"):
            check_company_numbers(company)
        company.mersis_no = "0123 4567 8901 2345"
        check_company_numbers(company)
        filled = {"mersis_no": company.mersis_no, "ticaret_sicil_no": "987654", "website": "www.deneme.com.tr"}
        dn = self._delivery_note(transporter=self.transporter.name)
        si = self._invoice()
        si.submit()
        numbers = [("MERSISNO", "0123456789012345"), ("TICARETSICILNO", "987654")]
        empty = {"mersis_no": None, "ticaret_sicil_no": None, "website": "a"}  # not an address
        for values, others, website in ((filled, numbers, "www.deneme.com.tr"), (empty, [], None)):
            frappe.db.set_value("Company", self.company, values)
            invoice = invoice_xml(make_ubl_invoice(si.name, f"DGR{YEAR}000000001", "TICARIFATURA"))
            self.assertEqual(validate_unsigned(invoice, "TICARIFATURA")[0], [], invoice.decode())
            for root, party in (
                (self._xml(dn)[1], "DespatchSupplierParty"),
                (etree.fromstring(invoice), "AccountingSupplierParty"),
            ):
                seller = root.find(f"cac:{party}/cac:Party", NS)
                ids = [(e.get("schemeID"), e.text) for e in seller.findall("cac:PartyIdentification/cbc:ID", NS)]
                self.assertEqual((ids[0][0], ids[1:]), ("VKN", others))  # VKN first: the signature takes it
                self.assertEqual(seller.findtext("cbc:WebsiteURI", namespaces=NS), website)

    def test_driver_with_turkish_plate(self):
        dn = self._delivery_note(driver=self.driver.name, vehicle_no="35 abc 123")
        _xml, root = self._xml(dn)

        stage = root.find("cac:Shipment/cac:ShipmentStage", NS)
        plate = stage.find("cac:TransportMeans/cac:RoadTransport/cbc:LicensePlateID", NS)
        self.assertEqual((plate.text, plate.get("schemeID")), ("35ABC123", "PLAKA"))
        self.assertEqual(
            [stage.findtext(f"cac:DriverPerson/cbc:{tag}", namespaces=NS) for tag in ("FirstName", "FamilyName", "NationalityID")],
            ["Ahmet Can", "Yılmaz", "10000000146"],
        )
        self.assertIsNone(root.find(".//cac:CarrierParty", NS))

    def test_foreign_driver_and_plate_with_carrier(self):
        frappe.db.set_value("Driver", self.driver.name, "nationality_id", "u 1234567")
        dn = self._delivery_note(transporter=self.transporter.name, driver=self.driver.name, vehicle_no="WI-AB 1234")
        _xml, root = self._xml(dn)

        plate = root.find(".//cbc:LicensePlateID", NS)
        self.assertEqual((plate.text, plate.get("schemeID")), ("WIAB1234", "YABANCIPLAKA"))
        self.assertEqual(root.findtext(".//cac:DriverPerson/cbc:NationalityID", namespaces=NS), "U1234567")
        self.assertIsNotNone(root.find(".//cac:CarrierParty", NS))

    def test_morning_time_keeps_two_digit_hour(self):
        dn = self._delivery_note(transporter=self.transporter.name, set_posting_time=1, posting_time="09:05:07")
        xml, _root = self._xml(dn)
        self.assertIn(b"<cbc:IssueTime>09:05:07</cbc:IssueTime>", xml)
        self.assertIn(b"<cbc:ActualDespatchTime>09:05:07</cbc:ActualDespatchTime>", xml)

    def test_visual_template_is_embedded(self):
        xslt = (GIB_DIR / "xslt" / "irsaliye.xslt").read_bytes()
        _xml, root = self._xml(self._delivery_note(transporter=self.transporter.name), xslt=xslt)
        self.assertEqual(root.findtext("cac:AdditionalDocumentReference/cbc:DocumentType", namespaces=NS), "XSLT")

    def test_transport_rules(self):
        for extra, reason in (
            ({}, "neither carrier nor driver"),
            ({"driver": "DRIVER"}, "driver without plate"),
            ({"driver": "DRIVER", "vehicle_no": "35ABC123", "_id": ""}, "driver without TCKN/passport"),
            ({"driver": "DRIVER", "vehicle_no": "35ABC123", "_id": "123"}, "malformed TCKN"),
            ({"driver": "DRIVER", "vehicle_no": "35 ABC/123"}, "invalid plate"),
        ):
            with self.subTest(reason):
                identity = extra.pop("_id", "10000000146")
                frappe.db.set_value("Driver", self.driver.name, "nationality_id", identity)
                frappe.clear_document_cache("Driver", self.driver.name)
                if extra.get("driver"):
                    extra["driver"] = self.driver.name
                dn = self._delivery_note(**extra)
                with self.assertRaises(frappe.ValidationError):
                    make_ubl_despatch(dn.name, DESPATCH_ID)

    def test_draft_and_return_are_refused(self):
        draft = self._delivery_note(submit=False, transporter=self.transporter.name)
        with self.assertRaises(frappe.ValidationError):
            make_ubl_despatch(draft.name, DESPATCH_ID)
        dn = self._delivery_note(transporter=self.transporter.name)
        with self.assertRaises(frappe.ValidationError):
            make_ubl_despatch(dn.name, "IRS1999000000001")  # number from another year

    def test_unnamed_buyer_needs_a_contact(self):
        customer = frappe.db.get_value("Customer", {"tax_id": "11111111111"}) or (
            frappe.get_doc(
                {
                    "doctype": "Customer",
                    "customer_name": "Muhtelif Müşteriler",
                    "customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}),
                    "territory": frappe.db.get_value("Territory", {"is_group": 0}),
                    "tax_id": "11111111111",
                }
            )
            .insert()
            .name
        )
        address = _address("_Test eBelge Muhtelif", "Customer", customer)
        dn = self._delivery_note(transporter=self.transporter.name, customer=customer, customer_address=address)
        with self.assertRaisesRegex(frappe.ValidationError, "5555555555"):
            make_ubl_despatch(dn.name, DESPATCH_ID)

    def test_unnamed_buyer_takes_the_contact_name(self):
        customer = frappe.db.get_value("Customer", {"tax_id": "11111111111"}) or (
            frappe.get_doc(
                {
                    "doctype": "Customer",
                    "customer_name": "Muhtelif Müşteriler",
                    "customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}),
                    "territory": frappe.db.get_value("Territory", {"is_group": 0}),
                    "tax_id": "11111111111",
                }
            )
            .insert()
            .name
        )
        contact = frappe.get_doc(
            {
                "doctype": "Contact",
                "first_name": "Mehmet",
                "last_name": "Kaya",
                "links": [{"link_doctype": "Customer", "link_name": customer}],
            }
        ).insert()
        address = _address("_Test eBelge Muhtelif", "Customer", customer)
        dn = self._delivery_note(
            transporter=self.transporter.name, customer=customer, customer_address=address, contact_person=contact.name
        )
        _xml, root = self._xml(dn)
        party = root.find("cac:DeliveryCustomerParty/cac:Party", NS)
        self.assertEqual(party.findtext("cac:PartyIdentification/cbc:ID", namespaces=NS), "11111111111")
        self.assertEqual(
            (party.findtext("cac:Person/cbc:FirstName", namespaces=NS), party.findtext("cac:Person/cbc:FamilyName", namespaces=NS)),
            ("Mehmet", "Kaya"),
        )


class TestDespatchPreview(DeliveryNoteCase):
    def test_preview_returns_valid_xml_and_saves_nothing(self):
        from trebelge.outgoing.preview import preview_delivery_note_xml

        dn = self._delivery_note(driver=self.driver.name, vehicle_no="35ABC123")
        before = frappe.db.count("UBL TR Despatch Advice")
        result = preview_delivery_note_xml(dn.name)
        self.assertEqual(frappe.db.count("UBL TR Despatch Advice"), before)
        self.assertEqual((result["errors"], result["profile"]), ([], "TEMELIRSALIYE"))
        self.assertIn("<cbc:DespatchAdviceTypeCode>SEVK</cbc:DespatchAdviceTypeCode>", result["xml"])

    def test_preview_needs_read_permission(self):
        from trebelge.outgoing.preview import preview_delivery_note_xml

        dn = self._delivery_note(transporter=self.transporter.name)
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")
        with self.assertRaises(frappe.PermissionError):
            preview_delivery_note_xml(dn.name)


class TestShipmentDetails(DeliveryNoteCase):
    """U-F: carrier waybill, weights, packages, trailer plate, transport mode, contact, line notes."""

    def test_shipment_details_are_written_and_valid(self):
        from trebelge.bindings import bind

        if not frappe.db.exists("UOM", "_Test eBelge Kg"):
            frappe.get_doc({"doctype": "UOM", "uom_name": "_Test eBelge Kg"}).insert()
        bind("UBL TR Unitcodes", "KGM", "UOM", ["_Test eBelge Kg"])
        contact = frappe.get_doc(
            {
                "doctype": "Contact",
                "first_name": "Ayşe",
                "last_name": "Teslim",
                "links": [{"link_doctype": "Customer", "link_name": self.customer.name}],
            }
        ).insert()
        dn = self._delivery_note(
            submit=False,
            transporter=self.transporter.name,
            lr_no=" KN-778 ",
            lr_date=nowdate(),
            gib_transport_mode="3",
            gib_trailer_plate="35 dr 456",
            contact_person=contact.name,
            contact_display="Ayşe Teslim",
            contact_mobile="05000000000",
        )
        dn.items[0].description = "<p>Kırmızı, 2 m</p>"
        for row in dn.items:
            row.weight_per_unit, row.weight_uom = 1.5, "_Test eBelge Kg"
        dn.save()
        slip = frappe.get_doc(
            {
                "doctype": "Packing Slip",
                "delivery_note": dn.name,
                "from_case_no": 1,
                "to_case_no": 3,
                "gross_weight_pkg": 9,
                "gross_weight_uom": "_Test eBelge Kg",
                "items": [
                    {"item_code": row.item_code, "qty": row.qty, "dn_detail": row.name, "net_weight": 1.5, "weight_uom": "_Test eBelge Kg"}
                    for row in dn.items
                ],
            }
        ).insert()
        slip.submit()
        dn.reload()
        dn.submit()
        _xml, root = self._xml(dn)

        shipment = root.find("cac:Shipment", NS)
        net, gross = shipment.find("cbc:NetWeightMeasure", NS), shipment.find("cbc:GrossWeightMeasure", NS)
        self.assertEqual((net.text, net.get("unitCode")), ("8.25", "KGM"))
        self.assertEqual((gross.text, gross.get("unitCode")), ("9", "KGM"))
        self.assertEqual(shipment.findtext("cac:ShipmentStage/cbc:TransportModeCode", namespaces=NS), "3")
        self.assertEqual(shipment.findtext("cac:Delivery/cbc:TrackingID", namespaces=NS), "KN-778")
        self.assertEqual(shipment.findtext("cac:Delivery/cbc:ActualDeliveryDate", namespaces=NS), str(dn.lr_date))
        unit = shipment.find("cac:TransportHandlingUnit", NS)
        self.assertEqual(
            [(p.findtext("cbc:ID", namespaces=NS), p.findtext("cbc:Quantity", namespaces=NS)) for p in unit.findall("cac:ActualPackage", NS)],
            [("1-3", "3")],
        )
        trailer = unit.find("cac:TransportEquipment/cbc:ID", NS)
        self.assertEqual((trailer.text, trailer.get("schemeID")), ("35DR456", "DORSEPLAKA"))
        self.assertEqual(
            root.findtext("cac:DeliveryCustomerParty/cac:DeliveryContact/cbc:Name", namespaces=NS), "Ayşe Teslim"
        )
        lines = root.findall("cac:DespatchLine", NS)
        self.assertEqual([line.findtext("cbc:Note", namespaces=NS) for line in lines], ["Kırmızı, 2 m", None])

    def test_without_them_nothing_is_added(self):
        _xml, root = self._xml(self._delivery_note(transporter=self.transporter.name))
        for path in (
            "cac:Shipment/cbc:GrossWeightMeasure",
            "cac:Shipment/cac:TransportHandlingUnit",
            "cac:Shipment/cac:Delivery/cbc:TrackingID",
            "cac:DeliveryCustomerParty/cac:DeliveryContact",
            "cac:DespatchLine/cbc:Note",
        ):
            self.assertIsNone(root.find(path, NS), path)

    def test_invalid_trailer_plate_is_refused(self):
        dn = self._delivery_note(transporter=self.transporter.name, gib_trailer_plate="35 DR 45*")
        with self.assertRaisesRegex(frappe.ValidationError, "dorse plakası"):
            make_ubl_despatch(dn.name, DESPATCH_ID)
