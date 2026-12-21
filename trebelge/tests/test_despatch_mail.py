# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from io import BytesIO
from unittest.mock import patch

import frappe
from frappe.utils import now_datetime
from pypdf import PdfWriter

from trebelge import scenarios, sending
from trebelge.integrators import Integrator, Status
from trebelge.tests.test_outgoing_delivery_note import DeliveryNoteCase

EMAIL = "sevk@example.com"
NUMBER = "IRS2026000000042"
MAKE = "frappe.core.doctype.communication.email._make"


def _pdf() -> bytes:
    writer, content = PdfWriter(), BytesIO()
    writer.add_blank_page(100, 100)
    writer.write(content)
    return content.getvalue()


class FakeDespatches(Integrator):
    label = "Deneme"
    pdf = _pdf()

    def despatch_status(self, ettn):
        return Status("Tamamlandı", "1300", "Tamamlandı")

    def document_pdf(self, document_type, ettn, direction):
        return FakeDespatches.pdf

    def signed_xml(self, document_type, ettn):
        return None


class TestDespatchMail(DeliveryNoteCase):
    """An e-İrsaliye of a buyer who is no e-İrsaliye user: said on save, e-mailed once GİB completed it."""

    def setUp(self):
        super().setUp()
        FakeDespatches.pdf = _pdf()
        loaded = patch.object(sending, "_load", side_effect=lambda key, company: FakeDespatches(company))
        loaded.start()
        self.addCleanup(loaded.stop)
        self.dn = self._delivery_note()
        self._user(0)
        frappe.db.set_value("Customer", self.dn.customer, "email_id", EMAIL)

    def _user(self, value):
        frappe.db.set_value("Customer", self.dn.customer, "is_eirsaliye_user", value)

    def _record(self, **values):
        return frappe.get_doc({
            "doctype": sending.RECORD, "ettn": frappe.generate_hash(length=32).upper(), "delivery_note": self.dn.name,
            "company": self.dn.company, "customer": self.dn.customer, "integrator": "deneme", "document_type": "e-İrsaliye",
            "status": "Gönderildi", "invoice_number": NUMBER, "email_to": EMAIL, "sent_at": now_datetime(), **values,
        }).insert(ignore_permissions=True)

    def test_only_a_buyer_who_is_no_user_is_mailed(self):
        self.assertEqual(sending._email_to(self.dn, "e-İrsaliye", FakeDespatches(self.dn.company)), EMAIL)
        self._user(1)
        self.assertIsNone(sending._email_to(self.dn, "e-İrsaliye", FakeDespatches(self.dn.company)))
        self.assertIsNone(sending.despatch_email(frappe._dict(doctype="Stock Entry")))

    def test_the_user_is_told(self):
        with patch.object(sending, "sends", return_value=True):
            [message] = [m for m in scenarios.send_warnings("Delivery Note", self.dn.name) if "sanal alıcı" in m]
            self.assertIn(EMAIL, message)
            with patch.object(sending, "despatch_email", return_value=None):
                self.assertIn("çıktısını malla birlikte verin", scenarios.receiver_hint(self.dn))
            self._user(1)
            self.assertIsNone(scenarios.receiver_hint(self.dn))
        self._user(0)
        with patch.object(sending, "sends", return_value=False):  # no integrator sends its e-İrsaliye
            self.assertIsNone(scenarios.receiver_hint(self.dn))

    def test_completed_despatch_queues_the_mail(self):
        record = self._record()
        with patch("frappe.enqueue") as enqueue:
            sending.refresh(record.name)
        self.assertIn("trebelge.sending.send_despatch_mail", [c.args[0] for c in enqueue.call_args_list])
        frappe.db.set_value(sending.RECORD, record.name, "email_to", None)
        with patch("frappe.enqueue") as enqueue:
            sending.refresh(record.name)
        self.assertNotIn("trebelge.sending.send_despatch_mail", [c.args[0] for c in enqueue.call_args_list if c.args])

    def test_mailed_once_with_the_pdf_on_the_delivery_note(self):
        record = self._record(status="Tamamlandı")
        with patch("frappe.core.doctype.communication.communication.Communication.send_email") as send, patch(
            "frappe.core.doctype.communication.communication.Communication.get_outgoing_email_account", return_value=frappe._dict(name="x")
        ):
            sending.send_despatch_mail(record.name)
            sending.send_despatch_mail(record.name)
            sending.send_despatch_mails()
        send.assert_called_once()
        record.reload()
        self.assertTrue(record.email_sent_on, record.email_error)
        [mail] = frappe.get_all(
            "Communication", {"reference_doctype": "Delivery Note", "reference_name": self.dn.name}, ["name", "recipients", "subject"]
        )
        self.assertEqual(mail.recipients, EMAIL)
        self.assertIn(NUMBER, mail.subject)
        [file] = frappe.get_all("File", {"attached_to_doctype": "Communication", "attached_to_name": mail.name}, ["file_name", "is_private"])
        self.assertTrue(file.file_name.startswith(NUMBER) and file.file_name.endswith(".pdf"), file.file_name)
        self.assertEqual(file.is_private, 1)

    def test_not_before_gib_completed_it(self):
        with patch(MAKE) as make:
            sending.send_despatch_mail(self._record().name)
        make.assert_not_called()

    def test_a_failure_is_noted_and_tried_again(self):
        FakeDespatches.pdf = None
        record = self._record(status="Tamamlandı")
        with patch(MAKE) as make, patch.object(frappe, "log_error") as log_error:
            sending.send_despatch_mail(record.name)
            sending.send_despatch_mails()
            make.assert_not_called()
            self.assertEqual(len([c for c in log_error.call_args_list if record.name in c.kwargs.get("title", "")]), 1)
            record.reload()
            self.assertIn("PDF", record.email_error)
            FakeDespatches.pdf = _pdf()
            sending.send_despatch_mails()
        make.assert_called_once()
        record.reload()
        self.assertTrue(record.email_sent_on)
        self.assertFalse(record.email_error)
