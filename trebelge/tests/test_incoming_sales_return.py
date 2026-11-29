# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import uuid as uuidlib

import frappe
from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return
from frappe.utils import flt

from trebelge.incoming import read_invoice
from trebelge.incoming_purchase import purchase_invoice_from_ubl
from trebelge.incoming_sales_return import returned_invoice_numbers, sales_return_from_ubl
from trebelge.outgoing.invoice_xml import invoice_xml
from trebelge.outgoing.sales_invoice import make_ubl_invoice
from trebelge.tests.test_outgoing_sales_invoice import INVOICE_ID, YEAR, ItemTaxTemplateCase

RETURN_ID = f"MUS{YEAR}000000042"


class TestSalesReturnFromEFatura(ItemTaxTemplateCase):
    """The customer's return invoice: built here from a credit note with our writer, read back."""

    def setUp(self):
        super().setUp()
        template = self._template("_Test eBelge SATIS %20", (self.vat, 20))
        self.si = self._fia_invoice(template, self._kdv())

    def _received_return(self, quantities: dict[int, float], replace: tuple[bytes, bytes] | None = None) -> str:
        credit_note = make_sales_return(self.si.name)
        credit_note.items = [row for row in credit_note.items if row.idx in quantities]
        for row in credit_note.items:
            row.qty = -quantities[row.idx]
        credit_note.insert()
        credit_note.submit()
        name = make_ubl_invoice(credit_note.name, RETURN_ID, "TEMELFATURA", INVOICE_ID)
        xml = invoice_xml(name).replace(name.encode(), str(uuidlib.uuid4()).upper().encode())
        if replace:
            xml = xml.replace(*replace)
        return read_invoice(xml)

    def test_partial_return_becomes_a_draft_sales_return(self):
        ubl = self._received_return({1: 1})
        self.assertEqual(returned_invoice_numbers(ubl), [INVOICE_ID])

        ret = sales_return_from_ubl(ubl, self.si.name)
        self.assertEqual((ret.docstatus, ret.is_return, ret.return_against), (0, 1, self.si.name))
        self.assertEqual([(row.item_code, flt(row.qty), flt(row.rate)) for row in ret.items], [("_Test eBelge Kalem 1", -1, 90)])
        self.assertEqual(flt(ret.grand_total), -108)  # 90 + 20 % KDV, from the original item tax template
        self.assertIn(RETURN_ID, ret.remarks)

    def test_line_matched_by_name(self):
        # The customer used its own code: matched by the item name of the original line.
        ubl = self._received_return({2: 1}, replace=(b">_Test eBelge Kalem 2</cbc:ID>", b">MUS-KOD-77</cbc:ID>"))
        ret = sales_return_from_ubl(ubl, self.si.name)
        self.assertEqual([(row.item_code, flt(row.qty)) for row in ret.items], [("_Test eBelge Kalem 2", -1)])

    def test_customer_item_code(self):
        item = frappe.get_doc("Item", "_Test eBelge Kalem 2")
        item.append("customer_items", {"customer_name": self.customer.name, "ref_code": "MUS-KOD-77"})
        item.save()
        ubl = self._received_return(
            {2: 1},
            replace=(b">_Test eBelge Kalem 2</cbc:ID>", b">MUS-KOD-77</cbc:ID>"),
        )
        frappe.db.set_value("UBL TR Item", {"itemname": "_Test eBelge Kalem 2"}, "itemname", "Müşterinin adı")
        ret = sales_return_from_ubl(ubl, self.si.name)
        self.assertEqual([(row.item_code, flt(row.qty)) for row in ret.items], [("_Test eBelge Kalem 2", -1)])

    def test_unmatched_line_is_refused(self):
        ubl = self._received_return(
            {1: 1},
            replace=(b"_Test eBelge Kalem 1", b"Bilinmeyen Mal"),
        )
        with self.assertRaisesRegex(frappe.ValidationError, "eşleşmedi"):
            sales_return_from_ubl(ubl, self.si.name)

    def test_sale_is_not_converted_as_return(self):
        name = make_ubl_invoice(self.si.name, INVOICE_ID, "TICARIFATURA")
        ubl = read_invoice(invoice_xml(name).replace(name.encode(), str(uuidlib.uuid4()).upper().encode()))
        with self.assertRaisesRegex(frappe.ValidationError, "iade faturası değil"):
            sales_return_from_ubl(ubl, self.si.name)

    def test_return_is_not_a_purchase(self):
        ubl = self._received_return({1: 1})
        with self.assertRaisesRegex(frappe.ValidationError, "satış iadesi"):
            purchase_invoice_from_ubl(ubl, self.company, None)
