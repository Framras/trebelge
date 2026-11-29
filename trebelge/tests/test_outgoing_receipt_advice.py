# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import uuid as uuidlib

import frappe
from lxml import etree

from trebelge.incoming import read_despatch, read_receipt
from trebelge.outgoing.delivery_note import make_ubl_despatch
from trebelge.outgoing.despatch_xml import despatch_xml
from trebelge.outgoing.invoice_xml import validate_unsigned
from trebelge.outgoing.receipt_advice import make_ubl_receipt
from trebelge.outgoing.receipt_xml import receipt_xml
from trebelge.tests.test_outgoing_delivery_note import DESPATCH_ID, NS, DeliveryNoteCase
from trebelge.tests.test_outgoing_sales_invoice import YEAR

RECEIPT_ID = f"IRY{YEAR}000000001"


class TestReceiptAdvice(DeliveryNoteCase):
    def _incoming_despatch(self) -> str:
        """A despatch as received from a supplier: our writer's XML read back with a new UUID."""
        dn = self._delivery_note(transporter=self.transporter.name)
        name = make_ubl_despatch(dn.name, DESPATCH_ID)
        uuid = str(uuidlib.uuid4()).upper()
        return read_despatch(despatch_xml(name).replace(name.encode(), uuid.encode()))

    def _xml(self, despatch: str, lines: list[dict]) -> etree._Element:
        xml = receipt_xml(make_ubl_receipt(despatch, RECEIPT_ID, self.company, lines, received_date="2026-11-28"))
        errors, _expected = validate_unsigned(xml, "TEMELIRSALIYE")
        self.assertEqual(errors, [], xml.decode())
        return etree.fromstring(xml)

    def test_everything_received(self):
        despatch = self._incoming_despatch()
        root = self._xml(despatch, [{"line_id": "1", "received": 3}, {"line_id": "2", "received": 2.5}])

        self.assertEqual(root.findtext("cbc:ReceiptAdviceTypeCode", namespaces=NS), "SEVK")
        self.assertEqual(root.findtext("cac:DespatchDocumentReference/cbc:ID", namespaces=NS), DESPATCH_ID)
        self.assertEqual(
            root.findtext("cac:DeliveryCustomerParty/cac:Party/cac:PartyIdentification/cbc:ID", namespaces=NS),
            "1234567890",
        )
        lines = root.findall("cac:ReceiptLine", NS)
        self.assertEqual([line.findtext("cbc:ReceivedQuantity", namespaces=NS) for line in lines], ["3", "2.5"])
        self.assertEqual(lines[1].findtext("cac:DespatchLineReference/cbc:LineID", namespaces=NS), "2")
        self.assertEqual(lines[0].find("cbc:ReceivedQuantity", NS).get("unitCode"), "C62")
        self.assertIsNone(lines[0].find("cbc:RejectedQuantity", NS))

    def test_short_rejected_and_oversupplied(self):
        despatch = self._incoming_despatch()
        root = self._xml(
            despatch,
            [
                {"line_id": "1", "received": 2, "rejected": 1, "reject_reason": "Ambalaj hasarlı"},
                {"line_id": "2", "received": 2, "short": 0.5, "oversupply": 0},
            ],
        )
        first, second = root.findall("cac:ReceiptLine", NS)
        self.assertEqual(
            (first.findtext("cbc:RejectedQuantity", namespaces=NS), first.findtext("cbc:RejectReason", namespaces=NS)),
            ("1", "Ambalaj hasarlı"),
        )
        self.assertEqual(second.findtext("cbc:ShortQuantity", namespaces=NS), "0.5")
        self.assertIsNone(second.find("cbc:OversupplyQuantity", NS))

    def test_answers_are_checked(self):
        despatch = self._incoming_despatch()
        for lines, reason in (
            ([{"line_id": "1", "received": 3}], "a line is not answered"),
            ([{"line_id": "1", "received": 2, "rejected": 1}, {"line_id": "2", "received": 2.5}], "rejected without reason"),
            ([{"line_id": "1", "received": -1}, {"line_id": "2", "received": 2.5}], "negative quantity"),
        ):
            with self.subTest(reason), self.assertRaises(frappe.ValidationError):
                make_ubl_receipt(despatch, RECEIPT_ID, self.company, lines)
        with self.assertRaises(frappe.ValidationError):
            make_ubl_receipt(despatch, "IRY1", self.company, [{"line_id": "1"}, {"line_id": "2"}])


class TestReadReceiptAdvice(DeliveryNoteCase):
    """A receipt advice as a customer sends it back: our writer's XML read with a new UUID."""

    def test_lines_quantities_and_reasons_are_read(self):
        dn = self._delivery_note(transporter=self.transporter.name)
        despatch = make_ubl_despatch(dn.name, DESPATCH_ID)
        name = make_ubl_receipt(
            despatch,
            RECEIPT_ID,
            self.company,
            [
                {"line_id": "1", "received": 2, "rejected": 1, "reject_reason": "Ambalaj hasarlı"},
                {"line_id": "2", "received": 2, "short": 0.5},
            ],
            received_date="2026-11-28",
        )
        uuid = str(uuidlib.uuid4()).upper()
        read = read_receipt(receipt_xml(name).replace(name.encode(), uuid.encode()))

        self.assertEqual(read, uuid)
        receipt = frappe.get_doc("UBL TR Receipt Advice", uuid)
        self.assertEqual(
            frappe.db.get_value("UBL TR DocumentReference", receipt.despatchdocumentreference, "id"), DESPATCH_ID
        )
        lines = [frappe.get_doc("UBL TR ReceiptLine", row.receiptline) for row in receipt.receiptline]
        self.assertEqual(
            [(line.id, line.receivedquantity, line.rejectedquantity, line.shortquantity) for line in lines],
            [("1", 2, 1, 0), ("2", 2, 0, 0.5)],
        )
        self.assertEqual([r.note for r in lines[0].rejectreason], ["Ambalaj hasarlı"])
        self.assertEqual(
            frappe.db.get_value("UBL TR LineReference", lines[1].despatchlinereference, "lineid"), "2"
        )
        self.assertEqual(read_receipt(receipt_xml(name).replace(name.encode(), uuid.encode())), uuid)

    def test_other_documents_are_refused(self):
        dn = self._delivery_note(transporter=self.transporter.name)
        with self.assertRaises(frappe.ValidationError):
            read_receipt(despatch_xml(make_ubl_despatch(dn.name, DESPATCH_ID)))
