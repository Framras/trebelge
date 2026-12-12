"""The sender's lots on received e-Fatura and e-İrsaliye (T7)."""

import xml.etree.ElementTree as ET
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import incoming_purchase
from trebelge.TRUBLCommonElementsStrategy.TRUBLItemInstance import TRUBLItemInstance

CAC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2}"
CBC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2}"


def instance(inner: str) -> ET.Element:
    return ET.fromstring(
        '<cac:ItemInstance xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"'
        ' xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">' + inner + "</cac:ItemInstance>"
    )


class TestReader(UnitTestCase):
    def read(self, inner):
        with patch.object(TRUBLItemInstance, "_get_frappedoc", side_effect=lambda doctype, values: values):
            return TRUBLItemInstance().process_element(instance(inner), CBC, CAC)

    def test_a_lot_with_its_expiry_date(self):
        read = self.read("<cac:LotIdentification><cbc:LotNumberID> LOT-A </cbc:LotNumberID><cbc:ExpiryDate>2027-01-31</cbc:ExpiryDate></cac:LotIdentification>")
        self.assertEqual(read, {"lotidentification": "LOT-A", "lotexpirydate": "2027-01-31"})

    def test_a_lot_without_expiry_and_beside_a_serial(self):
        read = self.read("<cbc:SerialID>S1</cbc:SerialID><cac:LotIdentification><cbc:LotNumberID>LOT-B</cbc:LotNumberID></cac:LotIdentification>")
        self.assertEqual(read, {"serialid": "S1", "lotidentification": "LOT-B"})

    def test_no_lot_reads_as_before(self):
        self.assertIsNone(self.read(""))
        self.assertEqual(self.read("<cbc:SerialID>S1</cbc:SerialID>"), {"serialid": "S1"})


class TestLotsOnRows(UnitTestCase):
    def lots(self, instances):
        item = frappe._dict(iteminstance=[frappe._dict(iteminstance=i["name"]) for i in instances])
        get_all = frappe.get_all

        def only_instances(doctype, *args, **kwargs):  # Frappe's own reads (e.g. the date format) stay real
            return [frappe._dict(i) for i in instances] if doctype == "UBL TR ItemInstance" else get_all(doctype, *args, **kwargs)

        with patch.object(incoming_purchase.frappe, "get_all", side_effect=only_instances):
            return incoming_purchase.ebelge_lots(item)

    def test_two_lots_one_with_expiry_in_line_order(self):
        text = self.lots([
            {"name": "I1", "lotidentification": "LOT-A", "lotexpirydate": "2027-01-31"},
            {"name": "I2", "lotidentification": "LOT-B", "lotexpirydate": None},
        ])
        self.assertTrue(text.startswith("LOT-A (SKT "), text)
        self.assertIn("2027", text)
        self.assertTrue(text.endswith(", LOT-B"), text)

    def test_no_lots(self):
        self.assertIsNone(self.lots([]))
        self.assertIsNone(self.lots([{"name": "I1", "lotidentification": None, "lotexpirydate": None}]))

    def test_invoice_rows_carry_the_lots(self):
        line = frappe._dict(invoicedquantity=2, lineextensionamount=20, item="IT1", invoicedquantityunitcode=None)
        item = frappe._dict(description=None, itemname="Vida", sellersitemid=None, buyersitemid=None)
        with (
            patch.object(incoming_purchase.frappe, "get_doc", return_value=item),
            patch.object(incoming_purchase, "ebelge_lots", return_value="LOT-A") as lots,
            patch.object(incoming_purchase, "_uom", return_value=None),
        ):
            row = incoming_purchase._invoice_item(line, "ITEM-1", None, "ABC Ltd.")
        self.assertEqual(row["ebelge_lots"], "LOT-A")
        lots.assert_called_once_with(item, "ABC Ltd.")  # the company: its country writes the dates

    def test_receipt_rows_get_the_lots_of_their_despatch_line(self):
        despatch = frappe._dict(despatchline=[frappe._dict(despatchline=f"DL{i}") for i in range(3)])
        pr = MagicMock(items=[frappe._dict(), frappe._dict()])
        with (
            patch.object(incoming_purchase.frappe.db, "get_value", side_effect=lambda dt, name, f: f"ITEM-{name}"),
            patch.object(incoming_purchase.frappe, "get_doc", side_effect=lambda dt, name: name),
            patch.object(incoming_purchase, "ebelge_lots", side_effect=lambda item, company=None: f"lots of {item}"),
            patch.object(incoming_purchase, "ebelge_item_ids", side_effect=lambda item: f"ids of {item}"),
        ):
            # Line 2 was not received: the second receipt row is the third despatch line.
            incoming_purchase._add_despatch_lots(pr, despatch, [{}, {}, {}], [0, 2])
        self.assertEqual([row.ebelge_lots for row in pr.items], ["lots of ITEM-DL0", "lots of ITEM-DL2"])
        self.assertEqual([row.ebelge_item_ids for row in pr.items], ["ids of ITEM-DL0", "ids of ITEM-DL2"])

    def test_lines_that_do_not_match_the_despatch_get_none(self):
        despatch = frappe._dict(despatchline=[frappe._dict(despatchline="DL0")])
        pr = MagicMock(items=[frappe._dict()])
        incoming_purchase._add_despatch_lots(pr, despatch, [{}, {}], [0])
        self.assertIsNone(pr.items[0].get("ebelge_lots"))
