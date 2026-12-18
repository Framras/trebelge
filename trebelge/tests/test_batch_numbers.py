"""T5: batch numbers on outgoing e-Fatura and e-İrsaliye (cac:ItemInstance/cac:LotIdentification)."""

import datetime
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from lxml import etree

from trebelge.outgoing import invoice_xml, sales_invoice

CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"


class FakeRow(frappe._dict):
    pass


def batches_of(rows, entries=None, sources=None):
    """Run _batches on ``rows`` with Serial and Batch Entry ``entries`` (bundle -> batch names),
    Batch ``rows`` and source rows (doctype, name) -> (bundle, batch_no)."""
    entries, sources = entries or {}, sources or {}

    def get_all(doctype, filters=None, **kwargs):
        if doctype == "Serial and Batch Entry":
            return entries.get(filters["parent"], [])
        if doctype == "Batch":
            return [
                frappe._dict(name=r[0], batch_id=r[1], expiry_date=r[2], manufacturing_date=r[3] if len(r) > 3 else None)
                for r in rows
                if r[0] in filters["name"][1]
            ]
        raise AssertionError(doctype)

    return get_all, (lambda doctype, name, fields: sources.get((doctype, name)))


class TestBatches(UnitTestCase):
    def run_batches(self, item, entries=None, batches=(), sources=None):
        get_all, get_value = batches_of(batches, entries, sources)
        with patch.object(sales_invoice.frappe, "get_all", side_effect=get_all), patch.object(sales_invoice.frappe.db, "get_value", side_effect=get_value):
            return [found[:2] for found in sales_invoice._batches(item)]

    def test_the_bundles_batches_in_picking_order_once_each(self):
        item = FakeRow(serial_and_batch_bundle="SABB-1")
        result = self.run_batches(
            item,
            {"SABB-1": ["B2", "B1", "B2"]},
            [("B1", "L-001", datetime.date(2027, 6, 30)), ("B2", "L-002", None)],
        )
        self.assertEqual(result, [("L-002", None), ("L-001", datetime.date(2027, 6, 30))])

    def test_the_legacy_batch_no(self):
        self.assertEqual(self.run_batches(FakeRow(batch_no="B1"), batches=[("B1", "L-001", None)]), [("L-001", None)])

    def test_an_invoice_row_takes_its_delivery_note_rows_batches(self):
        item = FakeRow(dn_detail="DNI-1")
        result = self.run_batches(item, {"SABB-9": ["B1"]}, [("B1", "L-001", None)], {("Delivery Note Item", "DNI-1"): ("SABB-9", None)})
        self.assertEqual(result, [("L-001", None)])

    def test_a_purchase_return_row_takes_its_receipt_rows_batch(self):
        item = FakeRow(pr_detail="PRI-1")
        result = self.run_batches(item, batches=[("B7", "L-007", None)], sources={("Purchase Receipt Item", "PRI-1"): (None, "B7")})
        self.assertEqual(result, [("L-007", None)])

    def test_no_batch_no_lot(self):
        self.assertEqual(self.run_batches(FakeRow()), [])

    def test_a_batch_without_its_record_keeps_its_name(self):
        self.assertEqual(self.run_batches(FakeRow(batch_no="GONE")), [("GONE", None)])


NO_IDS = {"buyers": None, "manufacturers": None, "brand": None, "origin": None, "barcodes": [], "gtip": None}


class TestItem(UnitTestCase):
    ITEM = FakeRow(item_code="K1", item_name="Kalem", description="Kalem", customer_item_code=None)

    def build(self, batches):
        with (
            patch.object(sales_invoice, "_batches", return_value=batches),
            patch.object(sales_invoice, "_serials", return_value=[]),
            patch("trebelge.outgoing.item_ids.identification", return_value=NO_IDS),
            patch.object(sales_invoice, "_named_record", side_effect=lambda dt, name, values: name),
            patch.object(sales_invoice, "_record", side_effect=lambda dt, values: ("record", dt, tuple(sorted(values.items(), key=str)))) as record,
            patch.object(sales_invoice, "_insert", side_effect=lambda dt, values: ("insert", dt, values)) as insert,
        ):
            return sales_invoice._item(self.ITEM), record, insert

    def test_without_batches_the_item_is_shared_as_before(self):
        result, _record, insert = self.build([])
        self.assertEqual(result[:2], ("record", "UBL TR Item"))
        insert.assert_not_called()

    def test_with_batches_the_item_is_its_own_record_with_its_lots(self):
        result, record, _insert = self.build([("L-001", datetime.date(2027, 6, 30), None), ("L-002", None, None)])
        self.assertEqual(result[:2], ("insert", "UBL TR Item"))
        lots = [row["iteminstance"] for row in result[2]["iteminstance"]]
        self.assertEqual([lot[1] for lot in lots], ["UBL TR ItemInstance", "UBL TR ItemInstance"])
        self.assertEqual(
            dict(lots[0][2]),
            {"lotidentification": "L-001", "lotexpirydate": datetime.date(2027, 6, 30), "manufactureddate": None},
        )


class TestSendLotsChoice(UnitTestCase):
    """Sales Invoice "Lot Numarasını Gönder"."""

    def lots_and_serials(self, **values):
        """What the line's item carries, from a document with ``values``."""
        doc = frappe._dict({"doctype": "Sales Invoice", "currency": "TRY", "flags": frappe._dict(ebelge_currency_code="TRY"), **values})
        row = FakeRow(idx=1, qty=1, amount=10, item_code="K1", item_name="Kalem", description="Kalem")
        found = {"buyers": None, "manufacturers": None, "brand": None, "origin": None, "barcodes": [], "gtip": None}
        with (
            patch("trebelge.outgoing.item_ids.identification", return_value=found),
            patch.object(sales_invoice, "_batches", return_value=[("L-001", None, None)]),
            patch.object(sales_invoice, "_serials", return_value=["SN-1"]),
            patch.object(sales_invoice, "_named_record", side_effect=lambda dt, name, values: name),
            patch.object(sales_invoice, "_record", side_effect=lambda dt, values: values),
            patch.object(sales_invoice, "_insert", side_effect=lambda dt, values: values),
            patch.object(sales_invoice, "_price", return_value=(10, 10, None)),
            patch.object(sales_invoice, "_unit_code", return_value="C62"),
            patch.object(sales_invoice, "_supplier_part_no", return_value=None),
            patch.object(sales_invoice.frappe, "get_doc", side_effect=lambda values: self.line.append(values) or frappe._dict(insert=lambda **k: frappe._dict(name="L"))),
        ):
            self.line = []
            sales_invoice._invoice_line(doc, row, [])
        instances = [i["iteminstance"] for i in self.line[0]["item"]["iteminstance"]]
        return [i["lotidentification"] for i in instances if "lotidentification" in i], [i["serialid"] for i in instances if "serialid" in i]

    def test_lots_are_sent_when_chosen(self):
        self.assertEqual(self.lots_and_serials(ebelge_send_lots=1), (["L-001"], ["SN-1"]))

    def test_lots_are_left_out_when_not_chosen_serials_stay(self):
        self.assertEqual(self.lots_and_serials(ebelge_send_lots=0), ([], ["SN-1"]))

    def test_a_purchase_return_has_no_choice_and_sends_them(self):
        self.assertEqual(self.lots_and_serials(doctype="Purchase Invoice"), (["L-001"], ["SN-1"]))

    def test_the_choice_is_on_by_default_and_fixed_once_sent(self):
        from trebelge.sent import FIELDS

        self.assertEqual(frappe.new_doc("Sales Invoice").ebelge_send_lots, 1)
        self.assertIn("ebelge_send_lots", FIELDS)


class TestSharedRecords(IntegrationTestCase):
    def test_a_record_with_rows_is_not_shared(self):
        """A line without lots must not take the record, and so the lots, of an older line of the same item."""
        values = {"itemname": "_Test eBelge Paylaşılan Kalem"}
        lot = sales_invoice._record("UBL TR ItemInstance", {"lotidentification": "_Test Lot 1"})
        with_lot = sales_invoice._insert("UBL TR Item", {**values, "iteminstance": [{"iteminstance": lot}]})
        plain = sales_invoice._record("UBL TR Item", values)
        self.assertNotEqual(plain, with_lot)
        self.assertEqual(sales_invoice._record("UBL TR Item", values), plain)  # still shared


class TestXml(UnitTestCase):
    def write(self, instances):
        item = frappe._dict(iteminstance=[frappe._dict(iteminstance=str(i)) for i in range(len(instances))])
        empty = dict.fromkeys(("producttraceid", "manufactureddate", "manufacturedtime", "bestbeforedate", "registrationid", "serialid", "lotidentification", "lotexpirydate"))
        docs = {str(i): frappe._dict({**empty, **values}) for i, values in enumerate(instances)}
        root = etree.Element(f"{{{CAC}}}Item")
        with patch.object(invoice_xml.frappe, "get_doc", side_effect=lambda dt, name: docs[name]):
            invoice_xml._item_instances(root, item)
        return root

    def test_a_lot_with_its_expiry_date(self):
        root = self.write([{"lotidentification": "L-001", "lotexpirydate": datetime.date(2027, 6, 30)}, {"lotidentification": "L-002"}])
        instances = root.findall(f"{{{CAC}}}ItemInstance")
        self.assertEqual(len(instances), 2)
        lot = instances[0].find(f"{{{CAC}}}LotIdentification")
        self.assertEqual([(etree.QName(e).localname, e.text) for e in lot], [("LotNumberID", "L-001"), ("ExpiryDate", "2027-06-30")])
        self.assertIsNone(instances[1].find(f"{{{CAC}}}LotIdentification/{{{CBC}}}ExpiryDate"))

    def test_ubl_order_serial_before_lot(self):
        root = self.write([{"serialid": "45225", "producttraceid": "74563", "lotidentification": "L-001"}])
        self.assertEqual([etree.QName(e).localname for e in root[0]], ["ProductTraceID", "SerialID", "LotIdentification"])

    def test_no_instances_no_element(self):
        self.assertEqual(len(self.write([])), 0)


class TestManufactureDateAndSerials(UnitTestCase):
    def test_batch_manufacturing_date(self):
        get_all, get_value = batches_of([("B1", "L-001", None, datetime.date(2026, 1, 5))])
        with patch.object(sales_invoice.frappe, "get_all", side_effect=get_all), patch.object(sales_invoice.frappe.db, "get_value", side_effect=get_value):
            self.assertEqual(sales_invoice._batches(FakeRow(batch_no="B1")), [("L-001", None, datetime.date(2026, 1, 5))])

    def test_serials_from_the_bundle_in_order_once_each(self):
        def get_all(doctype, filters=None, **kwargs):
            self.assertEqual((doctype, filters["serial_no"]), ("Serial and Batch Entry", ["is", "set"]))
            return ["SN-2", "SN-1", "SN-2"]

        with patch.object(sales_invoice.frappe, "get_all", side_effect=get_all):
            self.assertEqual(sales_invoice._serials(FakeRow(serial_and_batch_bundle="SABB-1")), ["SN-2", "SN-1"])

    def test_serials_typed_on_the_row(self):
        self.assertEqual(sales_invoice._serials(FakeRow(serial_no="SN-1\n\n SN-2 ")), ["SN-1", "SN-2"])
        self.assertEqual(sales_invoice._serials(FakeRow()), [])
