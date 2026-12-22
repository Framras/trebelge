# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Sending again after an error: e-İrsaliye (Delivery Note, Stock Entry), e-Arşiv and purchase returns.

The e-Fatura of a Sales Invoice has its tests in test_sending. Three errors are told apart: one found
before anything was sent, an integrator whose answer was lost, and a refusal after sending (an invoice
goes again with its number and ETTN, an e-İrsaliye as a new document)."""

from unittest.mock import patch

import frappe
import requests
from frappe.utils import nowdate

from trebelge import integrators, sending, series
from trebelge.aliases import DOCUMENTS
from trebelge.integrators import Integrator, Status
from trebelge.tests.test_direct import MAILBOX
from trebelge.tests.test_outgoing_purchase_return import PurchaseReturnCase
from trebelge.tests.test_outgoing_sales_invoice import SalesInvoiceCase
from trebelge.tests.test_outgoing_stock_entry import StockEntryCase

DONE = Status("Tamamlandı", "1300", "Başarıyla tamamlandı")
REFUSED = Status("Hata", "1163", "Şematron hatası")


class FakeService(Integrator):
    """Gives each new document the next number of its series and keeps what it got."""

    label = "Deneme Entegratör"
    sent: list = []
    asked: list = []
    held: dict = {}
    lose_answer = False
    status = DONE

    def send_invoice(self, outgoing):
        FakeService.sent.append(outgoing)
        number = outgoing.number
        if outgoing.prefix:
            number = f"{outgoing.prefix}{outgoing.number[3:7]}{900000000 + len(FakeService.sent)}"
        FakeService.held[outgoing.ettn] = number
        if FakeService.lose_answer:
            raise requests.ConnectionError("yanıt alınamadı")
        return number

    def find_invoice(self, outgoing):
        FakeService.asked.append(outgoing.ettn)
        return FakeService.held.get(outgoing.ettn)

    def invoice_status(self, document_type, profile, ettn):
        return FakeService.status

    def despatch_status(self, ettn):
        return FakeService.status

    send_despatch = send_invoice
    find_despatch = find_invoice


class ResendCase:
    """A company that sends through FakeService, and the steps of a sending; mixed into a document's case."""

    def setUp(self):
        registered = patch.object(integrators, "integrators", return_value={"deneme": f"{__name__}.FakeService"})
        registered.start()
        self.addCleanup(registered.stop)
        super().setUp()
        FakeService.sent, FakeService.asked, FakeService.held = [], [], {}
        FakeService.lose_answer, FakeService.status = False, DONE
        name = frappe.db.get_value(series.SETTINGS, {"company": self.company})
        settings = frappe.get_doc(series.SETTINGS, name) if name else frappe.new_doc(series.SETTINGS)
        settings.update({"company": self.company, "integrator": "deneme"})
        settings.set(
            "series",
            [
                {"document_type": document_type, "prefix": prefix, "is_default": 1, "start_counter": 1}
                for document_type, prefix in (("e-Fatura", "TKF"), ("e-Arşiv", "TKA"), ("e-İrsaliye", "TKI"))
            ],
        )
        settings.save()

    def _send(self, doc):
        """Queue ``doc`` and run its job; returns the sending record."""
        entry = {
            "Sales Invoice": sending.send_sales_invoice,
            "Purchase Invoice": sending.send_purchase_return,
            "Delivery Note": sending.send_delivery_note,
            "Stock Entry": sending.send_stock_entry,
        }[doc.doctype]
        with patch("frappe.enqueue"):
            name = entry(doc.name)
        with patch.object(frappe, "log_error"):
            sending.process(name)
        return frappe.get_doc(sending.RECORD, name)

    def _records(self, doc) -> int:
        return frappe.db.count(sending.RECORD, {sending.LINK_FIELDS[doc.doctype]: doc.name})

    def _refuse(self, record) -> None:
        FakeService.status = REFUSED
        self.assertEqual(sending.refresh(record.name), "Hata")

    def _assert_corrected_goes_with_its_ettn(self, doc, message: str, correct) -> None:
        """An error found before sending: nothing went out; corrected, the same record is sent."""
        failed = self._send(doc)
        self.assertEqual((failed.status, FakeService.sent), ("Hata", []))
        self.assertIn(message, failed.error)
        self.assertFalse(failed.attempted_at)
        correct()
        again = self._send(doc)
        self.assertEqual((again.status, again.error), ("Gönderildi", None))
        self.assertEqual((again.name, again.ettn, self._records(doc)), (failed.name, failed.ettn, 1))
        # It never reached the integrator, so the integrator is not asked about it.
        self.assertEqual(([o.ettn for o in FakeService.sent], FakeService.asked), ([failed.ettn], []))

    def _assert_lost_answer_is_not_sent_twice(self, doc) -> None:
        FakeService.lose_answer = True
        failed = self._send(doc)
        self.assertEqual(failed.status, "Hata")
        self.assertTrue(failed.attempted_at)
        FakeService.lose_answer = False
        again = self._send(doc)
        self.assertEqual((again.status, again.error), ("Gönderildi", None))
        self.assertEqual((len(FakeService.sent), FakeService.asked), (1, [failed.ettn]))
        self.assertEqual((again.name, again.invoice_number), (failed.name, FakeService.held[failed.ettn]))

    def _assert_lost_answer_keeps_what_was_sent(self, doc, ubl: str, change) -> None:
        """The document's data changed between the attempts: the integrator holds the first one, so the
        record's XML, scenario and mailbox and the UBL record stay as they were sent."""
        FakeService.lose_answer = True
        failed = self._send(doc)
        sent = FakeService.sent[0]
        issued = frappe.db.get_value(ubl, failed.ettn, "creation")
        FakeService.lose_answer = False
        change()
        again = self._send(doc)
        self.assertEqual((again.status, again.error, len(FakeService.sent)), ("Gönderildi", None, 1))
        file = frappe.get_doc(
            "File",
            {"attached_to_doctype": sending.RECORD, "attached_to_name": again.name, "file_name": f"{again.invoice_number}.xml"},
        )
        self.assertEqual(file.get_content(encodings=[]), sent.xml)
        self.assertEqual((again.profile_id, again.receiver_alias), (sent.profile, sent.receiver_alias))
        self.assertEqual(frappe.db.get_value(ubl, failed.ettn, ["creation", "id"]), (issued, again.invoice_number))

    def _assert_refused_goes_as_a_new_document(self, doc) -> None:
        first = self._send(doc)
        self.assertEqual((first.status, first.error), ("Gönderildi", None))
        self._refuse(first)
        again = self._send(doc)
        self.assertEqual((again.status, again.error), ("Gönderildi", None))
        self.assertNotEqual(again.ettn, first.ettn)
        self.assertNotEqual(again.invoice_number, first.invoice_number)
        self.assertEqual([(o.ettn, o.prefix) for o in FakeService.sent], [(first.ettn, "TKI"), (again.ettn, "TKI")])
        self.assertIn(again.ettn.encode(), FakeService.sent[1].xml)
        self.assertEqual(FakeService.asked, [])
        # The refused record stays as it was; the new one counts for the document.
        first.reload()
        self.assertEqual((first.status, first.status_code, self._records(doc)), ("Hata", "1163", 2))
        with self.assertRaisesRegex(frappe.ValidationError, "zaten gönderimde"):
            self._send(doc)

    def _assert_refused_goes_with_its_number(self, doc, document_type: str) -> None:
        first = self._send(doc)
        self.assertEqual((first.status, first.error, first.document_type), ("Gönderildi", None, document_type))
        self._refuse(first)
        again = self._send(doc)
        self.assertEqual((again.status, again.error), ("Gönderildi", None))
        self.assertEqual((again.name, again.invoice_number, self._records(doc)), (first.name, first.invoice_number, 1))
        sent = FakeService.sent[1]
        self.assertEqual((sent.ettn, sent.number, sent.prefix), (first.ettn, first.invoice_number, None))
        self.assertEqual(FakeService.asked, [])


class TestDespatchAgain(ResendCase, StockEntryCase):
    """The e-İrsaliye of a Delivery Note and of a hot-sale Stock Entry."""

    def _driver_without_identity(self):
        self.driver.db_set("nationality_id", None)
        return lambda: self.driver.db_set("nationality_id", "10000000146")

    def _note(self):
        return self._delivery_note(driver=self.driver.name, vehicle_no="35 TST 35")

    def test_delivery_note_corrected_after_an_error(self):
        dn, correct = self._note(), self._driver_without_identity()
        self._assert_corrected_goes_with_its_ettn(dn, "TCKN", correct)

    def test_delivery_note_whose_answer_was_lost(self):
        self._assert_lost_answer_is_not_sent_twice(self._note())

    def test_delivery_note_changed_after_a_lost_answer(self):
        dn = self._note()
        self._assert_lost_answer_keeps_what_was_sent(
            dn, "UBL TR Despatch Advice", lambda: dn.db_set({"vehicle_no": "35 YENI 99", "eirsaliye_alias": "urn:mail:yeni@example.com"})
        )

    def test_delivery_note_that_can_no_longer_be_built(self):
        """What the integrator holds is recorded also when the document would not pass now."""
        dn = self._note()
        self._assert_lost_answer_keeps_what_was_sent(
            dn, "UBL TR Despatch Advice", lambda: self.driver.db_set("nationality_id", None)
        )

    def test_delivery_note_the_integrator_never_got(self):
        """Asked, not found: built again from the document as it is now, and sent."""
        dn = self._note()
        FakeService.lose_answer = True
        failed = self._send(dn)
        FakeService.lose_answer, FakeService.held = False, {}
        dn.db_set("vehicle_no", "35 YENI 99")
        again = self._send(dn)
        self.assertEqual((again.status, again.ettn, FakeService.asked), ("Gönderildi", failed.ettn, [failed.ettn]))
        self.assertEqual(len(FakeService.sent), 2)
        self.assertNotIn(b"35YENI99", FakeService.sent[0].xml)
        self.assertIn(b"35YENI99", FakeService.sent[1].xml)

    def test_delivery_note_refused_after_sending(self):
        self._assert_refused_goes_as_a_new_document(self._note())

    def test_stock_entry_corrected_after_an_error(self):
        se, correct = self._stock_entry(), self._driver_without_identity()
        self._assert_corrected_goes_with_its_ettn(se, "TCKN", correct)

    def test_stock_entry_whose_answer_was_lost(self):
        self._assert_lost_answer_is_not_sent_twice(self._stock_entry())

    def test_stock_entry_refused_after_sending(self):
        self._assert_refused_goes_as_a_new_document(self._stock_entry())


class TestEArchiveAgain(ResendCase, SalesInvoiceCase):
    def setUp(self):
        super().setUp()
        frappe.db.set_value("Customer", self.customer.name, "is_efatura_user", 0)

    def test_corrected_after_an_error(self):
        si = self._invoice()
        city = frappe.db.get_value("Address", self.customer_address, "city")
        frappe.db.set_value("Address", self.customer_address, "city", "")
        self._assert_corrected_goes_with_its_ettn(
            si, "eksik alan", lambda: frappe.db.set_value("Address", self.customer_address, "city", city)
        )

    def test_whose_answer_was_lost(self):
        self._assert_lost_answer_is_not_sent_twice(self._invoice())

    def test_changed_after_a_lost_answer(self):
        si = self._invoice()
        self._assert_lost_answer_keeps_what_was_sent(
            si,
            "UBL TR Invoice",
            lambda: frappe.db.set_value("Address", self.customer_address, "address_line1", "Yeni Adres 99"),
        )

    def test_refused_after_sending(self):
        self._assert_refused_goes_with_its_number(self._invoice(), "e-Arşiv")


class TestPurchaseReturnAgain(ResendCase, PurchaseReturnCase):
    def _return(self):
        debit_note = self._purchase(self._template("_Test eBelge Alış KDV 20", (self.input_vat, 20)), self.input_vat)
        debit_note.db_set(DOCUMENTS["Purchase Invoice"][3], MAILBOX)
        return debit_note

    def test_corrected_after_an_error(self):
        debit_note = self._return()
        frappe.db.set_value("Purchase Invoice", debit_note.return_against, "bill_date", None)
        self._assert_corrected_goes_with_its_ettn(
            debit_note,
            "fatura tarihi",
            lambda: frappe.db.set_value("Purchase Invoice", debit_note.return_against, "bill_date", nowdate()),
        )

    def test_whose_answer_was_lost(self):
        self._assert_lost_answer_is_not_sent_twice(self._return())

    def test_refused_after_sending(self):
        self._assert_refused_goes_with_its_number(self._return(), "e-Fatura")
