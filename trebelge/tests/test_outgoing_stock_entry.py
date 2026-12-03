# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import frappe
from frappe.utils import nowdate
from lxml import etree

from trebelge.outgoing.despatch_xml import despatch_xml
from trebelge.outgoing.invoice_xml import validate_unsigned
from trebelge.outgoing.stock_entry import MISC_CUSTOMERS_TAX_ID, make_ubl_despatch_from_stock_entry
from trebelge.tests.test_outgoing_delivery_note import DESPATCH_ID, NS, DeliveryNoteCase

ITEM = "_Test eBelge Stok Kalem"


def _warehouse_address(warehouse: str, county: str) -> str:
    return (
        frappe.get_doc(
            {
                "doctype": "Address",
                "address_title": warehouse,
                "address_type": "Shipping",
                "address_line1": "Sanayi Caddesi No: 5",
                "city": "İzmir",
                "county": county,
                "country": frappe.db.get_value("Country", {"code": "tr"}),
                "pincode": "35210",
                "links": [{"link_doctype": "Warehouse", "link_name": warehouse}],
            }
        )
        .insert()
        .name
    )


class StockEntryCase(DeliveryNoteCase):
    """Adds a stocked item, a depot and a van warehouse with addresses; no tests of its own."""

    def setUp(self):
        super().setUp()
        if not frappe.db.exists("Item", ITEM):
            frappe.get_doc(
                {
                    "doctype": "Item",
                    "item_code": ITEM,
                    "item_group": frappe.db.get_value("Item Group", {"is_group": 0}),
                    "stock_uom": "_Test eBelge Adet",
                    "is_stock_item": 1,
                }
            ).insert()
        parent = frappe.db.get_value("Warehouse", {"company": self.company, "is_group": 1})
        self.depot, self.van = (
            frappe.db.get_value("Warehouse", {"warehouse_name": name, "company": self.company})
            or frappe.get_doc(
                {"doctype": "Warehouse", "warehouse_name": name, "company": self.company, "parent_warehouse": parent}
            )
            .insert()
            .name
            for name in ("_Test eBelge Depo", "_Test eBelge Araç")
        )
        self.depot_address = _warehouse_address(self.depot, "Bornova")
        self.van_address = _warehouse_address(self.van, "Karşıyaka")
        receipt = frappe.get_doc(
            {
                "doctype": "Stock Entry",
                "company": self.company,
                "purpose": "Material Receipt",
                "stock_entry_type": "Material Receipt",
                "posting_date": nowdate(),
                "items": [{"item_code": ITEM, "qty": 100, "t_warehouse": self.depot, "basic_rate": 10}],
            }
        ).insert()
        receipt.submit()

    def _stock_entry(self, submit: bool = True, **extra) -> frappe.model.document.Document:
        values = {
            "doctype": "Stock Entry",
            "company": self.company,
            "purpose": "Material Transfer",
            "stock_entry_type": "Material Transfer",
            "posting_date": nowdate(),
            "source_warehouse_address": self.depot_address,
            "target_warehouse_address": self.van_address,
            "driver": self.driver.name,
            "vehicle_no": "35 TST 35",
            "items": [
                {
                    "item_code": ITEM,
                    "qty": 12,
                    "uom": "_Test eBelge Adet",
                    "s_warehouse": self.depot,
                    "t_warehouse": self.van,
                }
            ],
        }
        values.update(extra)
        se = frappe.get_doc(values).insert()
        if submit:
            se.submit()
        return se


class TestHotSaleDespatch(StockEntryCase):
    def test_transfer_to_van_is_a_misc_customers_despatch(self):
        se = self._stock_entry()
        xml = despatch_xml(make_ubl_despatch_from_stock_entry(se.name, DESPATCH_ID))
        errors, _expected = validate_unsigned(xml, "TEMELIRSALIYE")
        self.assertEqual(errors, [], xml.decode())
        root = etree.fromstring(xml)

        party = root.find("cac:DeliveryCustomerParty/cac:Party", NS)
        self.assertEqual(party.findtext("cac:PartyIdentification/cbc:ID", namespaces=NS), MISC_CUSTOMERS_TAX_ID)
        self.assertEqual(
            party.find("cac:PartyIdentification/cbc:ID", NS).get("schemeID"), "VKN"
        )
        self.assertEqual(party.findtext("cac:PartyName/cbc:Name", namespaces=NS), "Muhtelif Müşteriler")
        delivery = root.find("cac:Shipment/cac:Delivery", NS)
        self.assertEqual(
            delivery.findtext("cac:DeliveryAddress/cbc:CitySubdivisionName", namespaces=NS), "Karşıyaka"
        )
        self.assertEqual(
            delivery.findtext("cac:Despatch/cac:DespatchAddress/cbc:CitySubdivisionName", namespaces=NS), "Bornova"
        )
        self.assertEqual(root.findtext(".//cbc:LicensePlateID", namespaces=NS), "35TST35")
        self.assertEqual(root.findtext(".//cac:DriverPerson/cbc:NationalityID", namespaces=NS), "10000000146")
        line = root.find("cac:DespatchLine", NS)
        self.assertEqual(line.findtext("cbc:DeliveredQuantity", namespaces=NS), "12")
        self.assertEqual(line.findtext("cac:Item/cbc:Name", namespaces=NS), ITEM)

    def test_a_transfer_sent_again_keeps_its_ettn(self):
        ettn = "0F2B6C1E-5D0A-4B7E-9C55-3B1D8A6E7F10"
        self.assertEqual(make_ubl_despatch_from_stock_entry(self._stock_entry().name, DESPATCH_ID, ettn=ettn), ettn)

    def test_refused_entries(self):
        draft = self._stock_entry(submit=False)
        with self.assertRaisesRegex(frappe.ValidationError, "onaylanmamış"):
            make_ubl_despatch_from_stock_entry(draft.name, DESPATCH_ID)
        for extra, message in (
            ({"driver": None, "vehicle_no": None}, "Transporter"),
            ({"vehicle_no": None}, "plaka"),
            ({"target_warehouse_address": None}, "hedef depo adresi"),
        ):
            with self.subTest(message):
                se = self._stock_entry(**extra)
                with self.assertRaisesRegex(frappe.ValidationError, message):
                    make_ubl_despatch_from_stock_entry(se.name, DESPATCH_ID)

    def test_receipt_is_not_a_transfer(self):
        se = self._stock_entry(
            purpose="Material Receipt",
            stock_entry_type="Material Receipt",
            items=[{"item_code": ITEM, "qty": 1, "t_warehouse": self.van, "basic_rate": 10}],
        )
        with self.assertRaisesRegex(frappe.ValidationError, "Material Transfer"):
            make_ubl_despatch_from_stock_entry(se.name, DESPATCH_ID)
