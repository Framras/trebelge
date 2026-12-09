# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Purchase documents entered by hand are linked to the received e-Belge by the number they carry."""

import uuid as uuidlib

import frappe

from trebelge import received
from trebelge.tests.test_received import ReceivedCase


class TestLinkByNumber(ReceivedCase):
    def setUp(self):
        super().setUp()
        self.supplier, self.other = frappe.get_all("Supplier", pluck="name", limit=2)
        self.record = self._store().name
        # The class rolls back only at its end: each test its own number.
        self.number = f"TST{uuidlib.uuid4().int % 10**13:013d}"
        frappe.db.set_value(received.DOCTYPE, self.record, {"supplier": self.supplier, "invoice_number": self.number})

    def _purchase(self, doctype="Purchase Invoice", docstatus=0, save=False, **values):
        field = received.BY_NUMBER[doctype][0]
        doc = frappe._dict(
            doctype=doctype,
            name=f"_T-{uuidlib.uuid4().hex[:10]}",
            company=self.company,
            supplier=self.supplier,
            docstatus=docstatus,
            is_return=0,
            **{field: f" {self.number} "},
        )
        doc.update(values)
        if save:  # a row the backfill reads
            frappe.get_doc(dict(doc)).db_insert()
        return doc

    def _link(self, record=None):
        record = record or self.record
        return frappe.db.get_value(received.DOCTYPE, record, ["purchase_invoice", "purchase_receipt", "erp_status"])

    def test_a_draft_then_its_submit_link_and_set_the_status(self):
        pi = self._purchase()
        received.link_by_number(pi)
        self.assertEqual(self._link(), (pi.name, None, "Taslak"))
        pi.docstatus = 1
        received.link_by_number(pi)
        received.on_submit(pi)
        self.assertEqual(self._link(), (pi.name, None, "İşlendi"))

    def test_another_supplier_a_return_or_a_linked_record_is_not_linked(self):
        received.link_by_number(self._purchase(supplier=self.other))
        received.link_by_number(self._purchase(is_return=1))
        self.assertEqual(self._link(), (None, None, "İşlenmedi"))
        first = self._purchase(save=True)
        received.link_by_number(first)
        received.link_by_number(self._purchase(docstatus=1))
        self.assertEqual(self._link()[0], first.name)

    def test_backfill_links_the_submitted_document_and_changes_nothing_else(self):
        self._purchase(save=True)
        submitted = self._purchase(docstatus=1, save=True)
        modified = frappe.db.get_value(received.DOCTYPE, self.record, "modified")
        received.link_all_by_number()
        self.assertEqual(self._link(), (submitted.name, None, "İşlendi"))
        self.assertEqual(frappe.db.get_value(received.DOCTYPE, self.record, "modified"), modified)
        received.link_all_by_number()  # again: nothing changes
        self.assertEqual(self._link(), (submitted.name, None, "İşlendi"))

    def test_backfill_leaves_two_submitted_documents_with_one_number_to_the_user(self):
        self._purchase(docstatus=1, save=True)
        self._purchase(docstatus=1, save=True)
        received.link_all_by_number()
        self.assertEqual(self._link(), (None, None, "İşlenmedi"))

    def test_received_despatch_is_linked_to_the_purchase_receipt_with_its_number(self):
        despatch = str(uuidlib.uuid4()).upper()
        frappe.get_doc(
            {
                "doctype": received.DOCTYPE,
                "name": despatch,
                "uuid": despatch,
                "document_type": "e-İrsaliye",
                "company": self.company,
                "supplier": self.supplier,
                "invoice_number": self.number,
                "erp_status": "İşlenmedi",
            }
        ).db_insert()
        receipt = self._purchase("Purchase Receipt", docstatus=1, save=True)
        received.link_all_by_number()
        self.assertEqual(self._link(despatch), (None, receipt.name, "İşlendi"))
        self.assertEqual(self._link(), (None, None, "İşlenmedi"))  # the e-Fatura is not a receipt's

    def test_an_amended_document_takes_over_the_record_of_the_cancelled_one(self):
        cancelled = self._purchase(docstatus=2, save=True)
        frappe.db.set_value(received.DOCTYPE, self.record, {"purchase_invoice": cancelled.name, "erp_status": "İşlenmedi"})
        amended = self._purchase(docstatus=1, amended_from=cancelled.name)
        received.link_by_number(amended)
        self.assertEqual(self._link(), (amended.name, None, "İşlendi"))

    def test_backfill_replaces_a_cancelled_link_but_keeps_a_live_one(self):
        cancelled = self._purchase(docstatus=2, save=True)
        frappe.db.set_value(received.DOCTYPE, self.record, {"purchase_invoice": cancelled.name, "erp_status": "İşlenmedi"})
        amended = self._purchase(docstatus=1, save=True)
        received.link_all_by_number()
        self.assertEqual(self._link(), (amended.name, None, "İşlendi"))
        self._purchase(docstatus=1, save=True)  # a second one with the number: the live link stays
        received.link_all_by_number()
        self.assertEqual(self._link()[0], amended.name)

    def test_a_return_invoice_booked_as_a_purchase_invoice_is_linked(self):
        frappe.db.set_value(received.DOCTYPE, self.record, "invoice_type_code", "IADE")
        pi = self._purchase(docstatus=1)
        received.link_by_number(pi)
        self.assertEqual(self._link(), (pi.name, None, "İşlendi"))

    def test_a_record_without_supplier_is_linked_by_the_supplier_tax_number(self):
        tax_id = f"9{uuidlib.uuid4().int % 10**9:09d}"
        frappe.db.set_value("Supplier", self.supplier, "tax_id", tax_id)
        frappe.db.set_value(received.DOCTYPE, self.record, {"supplier": None, "sender_vkn": tax_id})
        received.link_by_number(self._purchase(supplier=self.other))
        self.assertEqual(self._link(), (None, None, "İşlenmedi"))
        submitted = self._purchase(docstatus=1, save=True)
        received.link_all_by_number()
        self.assertEqual(self._link(), (submitted.name, None, "İşlendi"))
