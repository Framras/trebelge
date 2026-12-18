# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""A System Manager deletes an ERPNext document whose e-Belge was sent; the e-Belge stays and is linked
to a document again (trebelge.deleting, user 17 December 2026)."""

import io
from unittest.mock import patch

import frappe
from frappe.desk.form import linked_with

from trebelge import archive, assign_sent, deleting, integrators, portal, sending
from trebelge.integrators import Status
from trebelge.tests import test_direct
from trebelge.tests.test_sending import PATH, FakeIntegrator


def one_page_pdf() -> bytes:
    from pypdf import PdfWriter

    writer, out = PdfWriter(), io.BytesIO()
    writer.add_blank_page(10, 10)
    writer.write(out)
    return out.getvalue()


class TestDeleting(test_direct.DirectCase):
    def setUp(self):
        registered = patch.object(integrators, "integrators", return_value={"deneme": PATH})
        registered.start()
        self.addCleanup(registered.stop)
        super().setUp()
        FakeIntegrator.sent, FakeIntegrator.asked, FakeIntegrator.held, FakeIntegrator.asked_status = [], [], {}, []
        FakeIntegrator.lose_answer = False
        FakeIntegrator.status = Status("Tamamlandı", "1300", "Başarıyla tamamlandı")
        self.settings = self._settings(integrator="deneme")
        # The tests share their invoices; the integrator gives every one the same number.
        frappe.db.set_value("Sales Invoice", {"company": self.company}, portal.NUMBER_FIELD, None)
        self.addCleanup(frappe.set_user, "Administrator")

    def _sent(self):
        """A sent Sales Invoice, cancelled by a System Manager (as fiaerp lets one), and its record."""
        si = self._efatura()
        with patch("frappe.enqueue"):
            name = sending.send_sales_invoice(si.name)
        sending.process(name)
        invoice = frappe.get_doc("Sales Invoice", si.name)
        invoice.flags[sending.CONFIRMED_CANCEL] = True
        invoice.cancel()
        return si.name, frappe.get_doc(sending.RECORD, name)

    def _copies(self, record) -> int:
        return frappe.db.count(archive.ARCHIVE, {"record_doctype": sending.RECORD, "record_name": record.name})

    def test_only_a_system_manager_deletes_and_the_ebelge_stays(self):
        invoice, record = self._sent()
        copies = self._copies(record)
        user = frappe.get_doc(
            {"doctype": "User", "email": "silme@example.com", "first_name": "Silme", "roles": [{"role": "Accounts Manager"}]}
        ).insert()
        frappe.set_user(user.name)
        self.assertTrue(frappe.has_permission("Sales Invoice", "delete", doc=invoice))
        with self.assertRaisesRegex(frappe.ValidationError, "Sistem Yöneticisi"):
            frappe.delete_doc("Sales Invoice", invoice)
        frappe.set_user("Administrator")
        self.assertEqual(frappe.db.get_value(sending.RECORD, record.name, "sales_invoice"), invoice)

        frappe.delete_doc("Sales Invoice", invoice)

        self.assertFalse(frappe.db.exists("Sales Invoice", invoice))
        kept = frappe.get_doc(sending.RECORD, record.name)
        self.assertEqual((kept.sales_invoice, kept.status, kept.ettn), (None, record.status, record.ettn))
        self.assertEqual(self._copies(record), copies)
        self.assertTrue(
            frappe.db.exists("Comment", {"reference_doctype": sending.RECORD, "reference_name": record.name, "content": ["like", f"%{invoice}%silindi%"]})
        )

    def test_the_forms_delete_keeps_the_ebelge(self):
        """The form deletes the linked documents with the document (Frappe's linked_with): the sending
        record and its archive copies are not among them."""
        invoice, record = self._sent()
        copies = self._copies(record)
        self.assertTrue(copies)

        linked = linked_with.get_linked_docs_to_delete("Sales Invoice", invoice)["docs"]
        self.assertFalse({d["doctype"] for d in linked} & {sending.RECORD, archive.ARCHIVE})
        linked_with.delete_all_linked_docs(frappe.as_json(linked), "Sales Invoice", invoice)

        self.assertFalse(frappe.db.exists("Sales Invoice", invoice))
        self.assertIsNone(frappe.db.get_value(sending.RECORD, record.name, "sales_invoice"))
        self.assertEqual(self._copies(record), copies)

    def test_the_party_and_company_of_a_sent_ebelge_are_not_deleted(self):
        invoice, record = self._sent()
        frappe.delete_doc("Sales Invoice", invoice)
        supplier = frappe.db.get_value("Supplier", {}, "name")
        frappe.db.set_value(sending.RECORD, record.name, "supplier", supplier)
        for doctype, name in (("Customer", record.customer), ("Company", record.company), ("Supplier", supplier)):
            with self.subTest(doctype):
                self.assertIn("trebelge.deleting.keep_party", frappe.get_doc_hooks()[doctype]["on_trash"])
                # Called by itself: another app's on_trash may refuse first (hrms, a company with employees).
                with self.assertRaisesRegex(frappe.LinkExistsError, "gönderilmiş e-Belge"):
                    deleting.keep_party(frappe.get_doc(doctype, name))

    def test_a_queued_document_is_not_deleted(self):
        invoice, record = self._sent()
        frappe.db.set_value(sending.RECORD, record.name, "status", sending.QUEUED)
        with self.assertRaisesRegex(frappe.ValidationError, "kuyrukta"):
            frappe.delete_doc("Sales Invoice", invoice)

    def test_a_kept_record_is_still_followed(self):
        invoice, record = self._sent()
        frappe.delete_doc("Sales Invoice", invoice)
        # A PDF the record does not have yet: it is kept on the record only, the document being gone.
        frappe.db.set_value(sending.RECORD, record.name, "invoice_number", "SLN2026000000001")
        FakeIntegrator.status = Status("Reddedildi", "1300", "RED")
        with patch.object(FakeIntegrator, "document_pdf", return_value=one_page_pdf()):
            self.assertEqual(sending.refresh(record.name), "Reddedildi")
        self.assertTrue(frappe.db.exists("File", {"attached_to_doctype": sending.RECORD, "attached_to_name": record.name, "file_name": "SLN2026000000001.pdf"}))

    def test_the_kept_ebelge_is_linked_to_a_new_document(self):
        invoice, record = self._sent()
        frappe.delete_doc("Sales Invoice", invoice)
        other = self._efatura()

        deleting.relink(record.name, "Sales Invoice", other.name)

        other.reload()
        self.assertEqual((other.ebelge_ettn, other.ebelge_closed, other.ebelge_status), (record.ettn, 1, record.status))
        self.assertEqual(frappe.db.get_value(sending.RECORD, record.name, "sales_invoice"), other.name)
        self.assertIsNone(deleting.unlinked_record(record.ettn))
        with self.assertRaisesRegex(frappe.ValidationError, "zaten"):
            deleting.relink(record.name, "Sales Invoice", self._efatura().name)

    def test_relink_refuses_a_document_that_cannot_hold_it(self):
        invoice, record = self._sent()
        frappe.delete_doc("Sales Invoice", invoice)
        draft = self._efatura()
        frappe.db.set_value("Sales Invoice", draft.name, "docstatus", 0)
        with self.assertRaisesRegex(frappe.ValidationError, "onaylanmış değil"):
            deleting.relink(record.name, "Sales Invoice", draft.name)
        with self.assertRaisesRegex(frappe.ValidationError, "bağlanamaz"):
            deleting.relink(record.name, "Delivery Note", draft.name)
        stranger = frappe.copy_doc(self.customer)
        stranger.update({"customer_name": "Başka Alıcı", "tax_id": "1111111114"})
        stranger.insert()
        other = self._efatura()
        frappe.db.set_value("Sales Invoice", other.name, "customer", stranger.name)
        with self.assertRaisesRegex(frappe.ValidationError, "karşı tarafı"):
            deleting.relink(record.name, "Sales Invoice", other.name)

    def test_eslestir_links_the_kept_ebelge_instead_of_keeping_it_twice(self):
        invoice, record = self._sent()
        frappe.delete_doc("Sales Invoice", invoice)
        other = self._efatura()
        read = {"ettn": record.ettn, "number": record.invoice_number, "profile": record.profile_id}

        with patch.object(assign_sent, "_write") as write:
            assign_sent.assign(read, b"<xml/>", "Sales Invoice", other.name)

        write.assert_not_called()
        self.assertEqual(frappe.db.count(sending.RECORD, {"ettn": record.ettn}), 1)
        self.assertEqual(frappe.db.get_value(sending.RECORD, record.name, "sales_invoice"), other.name)
