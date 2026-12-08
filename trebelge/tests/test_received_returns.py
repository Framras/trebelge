# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import uuid as uuidlib
from unittest.mock import MagicMock, patch

import frappe
from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

from trebelge import received
from trebelge.outgoing.invoice_xml import invoice_xml
from trebelge.outgoing.sales_invoice import make_ubl_invoice
from trebelge.portal import NUMBER_FIELD
from trebelge.tests.test_outgoing_sales_invoice import INVOICE_ID, YEAR, ItemTaxTemplateCase

RETURN_ID = f"MUS{YEAR}000000042"


class TestReceivedReturnInvoice(ItemTaxTemplateCase):
    """A customer's return invoice against an invoice of ours in ERPNext (found by its Fatura No)."""

    def setUp(self):
        super().setUp()
        if not frappe.get_meta("Sales Invoice").has_field(NUMBER_FIELD):
            self.skipTest("Fatura No comes from trtaxoffices")
        template = self._template("_Test eBelge SATIS %20", (self.vat, 20))
        self.si = self._fia_invoice(template, self._kdv())
        # The class rolls back only at its end: free the number an earlier test gave its invoice.
        frappe.db.set_value("Sales Invoice", {NUMBER_FIELD: INVOICE_ID}, NUMBER_FIELD, None)
        frappe.db.set_value("Sales Invoice", self.si.name, NUMBER_FIELD, INVOICE_ID)
        patcher = patch("trebelge.integrators.integrator_by_id", return_value=MagicMock(document_pdf=MagicMock(return_value=None)))
        patcher.start()
        self.addCleanup(patcher.stop)

    def _received(self, type_code: str = "IADE", original_id: str = INVOICE_ID):
        credit_note = make_sales_return(self.si.name)
        credit_note.items = credit_note.items[:1]
        credit_note.items[0].qty = -1
        credit_note.insert()
        credit_note.submit()
        name = make_ubl_invoice(credit_note.name, RETURN_ID, "TEMELFATURA", original_id)
        uuid = str(uuidlib.uuid4()).upper()
        return received.store_invoice(
            self.company,
            "fake",
            invoice_xml(name).replace(name.encode(), uuid.encode()),
            {
                "uuid": uuid,
                "number": RETURN_ID,
                "issue_date": frappe.utils.nowdate(),
                "sender": self.customer.tax_id,
                "sender_name": "_Test eBelge Müşteri A.Ş.",
                "profile_id": "TEMELFATURA",
                "invoice_type_code": type_code,
                "payable_amount": 108,
                "currency": "TRY",
            },
        )

    def test_return_becomes_sales_return_and_status_follows_it(self):
        doc = self._received()
        self.assertEqual((doc.customer, doc.erp_status), (self.customer.name, "İşlenmedi"))

        ret = frappe.get_doc("Sales Invoice", received.make_sales_return(doc.name))
        doc.reload()
        self.assertEqual((doc.sales_invoice, doc.erp_status), (ret.name, "Taslak"))
        self.assertEqual((ret.return_against, ret.items[0].qty), (self.si.name, -1))

        ret.submit()
        self.assertEqual(frappe.db.get_value(received.DOCTYPE, doc.name, "erp_status"), "İşlendi")
        ret.cancel()
        self.assertEqual(frappe.db.get_value(received.DOCTYPE, doc.name, "erp_status"), "İşlenmedi")

    def test_deleting_the_draft_unlinks_it(self):
        doc = self._received()
        frappe.delete_doc("Sales Invoice", received.make_sales_return(doc.name))
        doc.reload()
        self.assertEqual((doc.sales_invoice, doc.erp_status), (None, "İşlenmedi"))

    def test_received_record_is_kept_when_the_draft_is_deleted_with_its_linked_documents(self):
        from frappe.desk.form.linked_with import collect_deletion_blockers, delete_all_linked_docs

        doc = self._received()
        draft = received.make_sales_return(doc.name)
        blockers, _ = collect_deletion_blockers("Sales Invoice", draft)
        self.assertNotIn({"doctype": received.DOCTYPE, "name": doc.name}, blockers)
        delete_all_linked_docs(docs=blockers, root_doctype="Sales Invoice", root_name=draft)
        self.assertFalse(frappe.db.exists("Sales Invoice", draft))
        doc.reload()
        self.assertEqual((doc.sales_invoice, doc.erp_status), (None, "İşlenmedi"))

    def test_received_record_cannot_be_deleted(self):
        doc = self._received()
        with self.assertRaisesRegex(frappe.ValidationError, "silinemez"):
            frappe.delete_doc(received.DOCTYPE, doc.name)
        self.assertTrue(frappe.db.exists(received.DOCTYPE, doc.name))

    def test_unknown_original_is_left_unprocessed(self):
        doc = self._received(original_id=f"XYZ{YEAR}000000001")
        with self.assertRaisesRegex(frappe.ValidationError, "elle"):
            received.make_sales_return(doc.name)
        self.assertEqual(frappe.db.get_value(received.DOCTYPE, doc.name, "erp_status"), "İşlenmedi")

    def test_sale_has_no_sales_return(self):
        doc = self._received(type_code="SATIS")
        with self.assertRaisesRegex(frappe.ValidationError, "iade faturası değil"):
            received.make_sales_return(doc.name)
