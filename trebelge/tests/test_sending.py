# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
import requests

from trebelge import integrators, portal, sending
from trebelge.integrators import Integrator, Status
from trebelge.tests import test_direct

PATH = "trebelge.tests.test_sending.FakeIntegrator"


class FakeIntegrator(Integrator):
    """An integrator's web service: numbers from the series prefix, keeps what it got."""

    label = "Deneme Entegratör"
    sent: list = []
    asked: list = []
    asked_status: list = []
    held: dict = {}
    lose_answer = False
    status = Status("Tamamlandı", "1300", "Başarıyla tamamlandı")

    def send_invoice(self, outgoing):
        FakeIntegrator.sent.append(outgoing)
        number = outgoing.number if outgoing.prefix is None else f"{outgoing.prefix}{outgoing.number[3:7]}000000042"
        FakeIntegrator.held[outgoing.ettn] = number
        if FakeIntegrator.lose_answer:
            raise requests.ConnectionError("yanıt alınamadı")
        return number

    def find_invoice(self, outgoing):
        FakeIntegrator.asked.append(outgoing.ettn)
        return FakeIntegrator.held.get(outgoing.ettn)

    def invoice_status(self, document_type, profile, ettn):
        FakeIntegrator.asked_status.append((document_type, profile, ettn))
        return FakeIntegrator.status


class PortalLike(Integrator):
    label = "Web servissiz"


class TestOrtakGönderim(test_direct.DirectCase):
    def setUp(self):
        registered = patch.object(integrators, "integrators", return_value={"deneme": PATH, "portalgibi": f"{__name__}.PortalLike"})
        registered.start()
        self.addCleanup(registered.stop)
        super().setUp()
        FakeIntegrator.sent, FakeIntegrator.asked, FakeIntegrator.held, FakeIntegrator.asked_status = [], [], {}, []
        FakeIntegrator.lose_answer = False
        FakeIntegrator.status = Status("Tamamlandı", "1300", "Başarıyla tamamlandı")
        self.settings = self._settings(direct_efatura=0, integrator="deneme")

    def _queue(self, si) -> str:
        with patch("frappe.enqueue") as enqueue:
            record = sending.send_sales_invoice(si.name)
        enqueue.assert_called_once()
        return record

    def _process(self, record):
        sending.process(record)
        return frappe.get_doc(sending.RECORD, record)

    def test_invoice_is_sent_through_its_integrator_and_followed(self):
        si = self._efatura()
        record = self._process(self._queue(si))
        self.assertEqual(record.status, "Gönderildi", record.error)
        [outgoing] = FakeIntegrator.sent
        self.assertEqual(record.invoice_number, FakeIntegrator.held[record.ettn])
        self.assertTrue(record.invoice_number.startswith("DGR"))
        self.assertEqual(
            (outgoing.document_type, outgoing.prefix, outgoing.ettn, outgoing.receiver_alias, outgoing.sender_alias),
            ("e-Fatura", "DGR", record.ettn, test_direct.MAILBOX, "urn:mail:defaultgb@gib.gov.tr"),
        )
        self.assertIn(record.ettn.encode(), outgoing.xml)
        self.assertEqual(outgoing.receiver_tax_id, (frappe.db.get_value("Customer", self.customer.name, "tax_id") or "").strip())
        if si.meta.has_field(portal.NUMBER_FIELD):
            self.assertEqual(frappe.db.get_value("Sales Invoice", si.name, portal.NUMBER_FIELD), record.invoice_number)
        self.assertTrue(frappe.db.exists("File", {"attached_to_doctype": sending.RECORD, "attached_to_name": record.name}))

        sending.check_open()
        record.reload()
        self.assertEqual((record.status, record.status_code), ("Tamamlandı", "1300"))
        self.assertEqual(FakeIntegrator.asked_status, [("e-Fatura", record.profile_id, record.ettn)])
        with self.assertRaisesRegex(frappe.ValidationError, "zaten gönderimde"):
            self._queue(si)

    def test_invoice_whose_answer_was_lost_is_not_sent_twice(self):
        si = self._efatura()
        FakeIntegrator.lose_answer = True
        record = self._process(self._queue(si))
        self.assertEqual(record.status, "Hata")
        self.assertTrue(record.attempted_at)
        FakeIntegrator.lose_answer = False
        record = self._process(self._queue(si))
        self.assertEqual(record.status, "Gönderildi", record.error)
        self.assertEqual((len(FakeIntegrator.sent), FakeIntegrator.asked), (1, [record.ettn]))
        self.assertEqual(record.invoice_number, FakeIntegrator.held[record.ettn])

    def test_invoice_refused_after_sending_goes_again_with_its_number(self):
        si = self._efatura()
        record = self._process(self._queue(si))
        FakeIntegrator.status = Status("Hata", "1163", "Şematron hatası")
        self.assertEqual(sending.refresh(record.name), "Hata")
        again = self._process(self._queue(si))
        self.assertEqual(again.status, "Gönderildi", again.error)
        self.assertEqual(FakeIntegrator.asked, [])
        self.assertEqual(
            [(o.number, o.prefix, o.ettn) for o in FakeIntegrator.sent[1:]], [(record.invoice_number, None, record.ettn)]
        )

    def test_integrator_that_does_not_number_gets_the_number_when_queued(self):
        si = self._efatura()
        with patch.object(FakeIntegrator, "assigns_numbers", False):
            name = self._queue(si)
            number = frappe.db.get_value(sending.RECORD, name, "invoice_number")
            self.assertTrue(number and number.startswith("DGR"))
            record = self._process(name)
        self.assertEqual((record.invoice_number, FakeIntegrator.sent[0].prefix), (number, None))

    def test_button_shows_for_an_integrator_with_a_web_service(self):
        self.assertTrue(sending.sends(self.company))
        self._settings(direct_efatura=0, integrator="portalgibi")
        self.assertFalse(sending.sends(self.company))
        self._settings(direct_efatura=0, integrator=None)
        self.assertFalse(sending.sends(self.company))

    def test_only_the_chosen_integrator_with_a_web_service_sends(self):
        si = self._efatura()
        self._settings(direct_efatura=1, integrator="deneme")
        with self.assertRaisesRegex(frappe.ValidationError, "Doğrudan Entegrasyon"):
            self._queue(si)
        self._settings(direct_efatura=0, integrator="portalgibi")
        with self.assertRaisesRegex(frappe.ValidationError, "web servisle"):
            self._queue(si)
        self.assertFalse(frappe.db.exists(sending.RECORD, {"sales_invoice": si.name}))
