# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
import requests

from trebelge import archive, integrators, portal, sending, sent, series
from trebelge.integrators import Integrator, Status
from trebelge.outgoing.preview import fill_scenario, invoice_profile
from trebelge.outgoing.invoice_xml import gib_default_xslt
from trebelge.tests import test_direct
from trebelge.visual import pdf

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
        self.settings = self._settings(integrator="deneme")
        # The tests share their invoices; the integrator gives every one the same number.
        frappe.db.set_value("Sales Invoice", {"company": self.company}, portal.NUMBER_FIELD, None)

    def _queue(self, si) -> str:
        with patch("frappe.enqueue") as enqueue:
            record = sending.send_sales_invoice(si.name)
        enqueue.assert_called_once()
        return record

    def _process(self, record):
        sending.process(record)
        return frappe.get_doc(sending.RECORD, record)

    def _archive(self, record) -> list:
        names = frappe.get_all(archive.ARCHIVE, {"record_name": record.name}, pluck="name", order_by="creation asc")
        return [frappe.get_doc(archive.ARCHIVE, name) for name in names]

    def _content(self, file_url: str) -> bytes:
        content = frappe.get_doc("File", {"file_url": file_url, "attached_to_doctype": archive.ARCHIVE}).get_content()
        return content.encode() if isinstance(content, str) else content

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
        [kept] = self._archive(record)
        self.assertEqual((kept.docstatus, kept.document_number, kept.source_name), (1, record.invoice_number, si.name))
        self.assertEqual(self._content(kept.xml_file), outgoing.xml)
        self.assertTrue(self._content(kept.pdf_file).startswith(b"%PDF"))

        sending.check_open()
        record.reload()
        self.assertEqual((record.status, record.status_code), ("Tamamlandı", "1300"))
        self.assertIn(("e-Fatura", record.profile_id, record.ettn), FakeIntegrator.asked_status)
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
        # The kept copy is the one sent, although the answer was lost.
        [kept] = self._archive(record)
        self.assertEqual(self._content(kept.xml_file), FakeIntegrator.sent[0].xml)
        self.assertEqual(kept.document_number, record.invoice_number)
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
        self.assertEqual([self._content(kept.xml_file) for kept in self._archive(record)], [o.xml for o in FakeIntegrator.sent])

    def test_only_a_signed_document_is_kept_as_signed(self):
        record = self._process(self._queue(self._efatura()))
        [sent] = self._archive(record)
        values = (record, record.sales_invoice, "e-Fatura", record.ettn, record.invoice_number)
        with self.assertRaisesRegex(frappe.ValidationError, "imzalı değil"):
            archive.keep_signed(*values, FakeIntegrator.sent[0].xml, b"")
        xml = b'<Invoice><s:Signature xmlns:s="http://www.w3.org/2000/09/xmldsig#"><s:SignatureValue>x</s:SignatureValue></s:Signature></Invoice>'
        kept = frappe.get_doc(archive.ARCHIVE, archive.keep_signed(*values, xml, pdf("<p>e-Fatura</p>")))
        self.assertEqual((kept.docstatus, kept.copy_type, kept.document_number), (1, "İmzalı", record.invoice_number))
        self.assertEqual(self._content(kept.xml_file), xml)
        self.assertEqual(sent.copy_type, "Gönderilen")

    def test_template_of_a_kept_copy_cannot_be_cancelled(self):
        url = frappe.get_doc(
            {"doctype": "File", "file_name": "sablon.xslt", "content": gib_default_xslt("invoice"), "is_private": 1}
        ).save().file_url
        template = series.template_from_file("e-Fatura", url, "_Test Arşiv Şablonu")
        rows = [{"document_type": "e-Fatura", "prefix": "DGR", "is_default": 1, "start_counter": 1}]
        self._settings(integrator="deneme", series_rows=[{**rows[0], "template": template}])
        record = self._process(self._queue(self._efatura()))
        self._settings(integrator="deneme", series_rows=rows)
        self.assertEqual([kept.template for kept in self._archive(record)], [template])
        with self.assertRaises(frappe.LinkExistsError):
            frappe.get_doc(series.TEMPLATE, template).cancel()

    def test_kept_copy_and_record_stay_and_only_a_confirmed_cancel_passes(self):
        si = self._efatura()
        record = self._process(self._queue(si))
        [kept] = self._archive(record)
        file = frappe.get_doc("File", {"attached_to_doctype": archive.ARCHIVE, "attached_to_name": kept.name})
        for refused in (kept.cancel, kept.delete, file.delete, record.delete):
            with self.subTest(refused=refused), self.assertRaises(frappe.ValidationError):
                refused()
        user = frappe.get_doc(
            {"doctype": "User", "email": "arsiv@example.com", "first_name": "Arşiv", "roles": [{"role": "System Manager"}, {"role": "Accounts User"}]}
        ).insert()
        self.assertTrue(file.has_permission("read", user=user.name))
        # The rights trebelge ships: a site may give its own (Role Permissions Manager), the refusals above stay.
        for doctype in (archive.ARCHIVE, sending.RECORD):
            rights = frappe.get_all("DocPerm", {"parent": doctype}, ["write", "cancel", "delete"])
            self.assertTrue(rights)
            self.assertFalse([row for row in rights if row.delete or row.cancel or (doctype == archive.ARCHIVE and row.write)])
        # At GİB: the invoice is not cancelled here, unless a System Manager confirmed it (the
        # record and the kept copies stay as they are).
        with self.assertRaisesRegex(frappe.ValidationError, "iptal edilemez"):
            frappe.get_doc("Sales Invoice", si.name).cancel()
        invoice = frappe.get_doc("Sales Invoice", si.name)
        invoice.flags[sending.CONFIRMED_CANCEL] = True
        invoice.cancel()
        self.assertEqual(frappe.db.get_value(sending.RECORD, record.name, "status"), "Gönderildi")
        self.assertEqual(len(self._archive(record)), 1)

    def test_integrator_that_does_not_number_gets_the_number_when_queued(self):
        si = self._efatura()
        with patch.object(FakeIntegrator, "assigns_numbers", False):
            name = self._queue(si)
            number = frappe.db.get_value(sending.RECORD, name, "invoice_number")
            self.assertTrue(number and number.startswith("DGR"))
            record = self._process(name)
        self.assertEqual((record.invoice_number, FakeIntegrator.sent[0].prefix), (number, None))

    def test_scenario_comes_from_the_customer_and_can_be_chosen(self):
        self.assertEqual(self._efatura().efatura_scenario, "TICARIFATURA")
        frappe.db.set_value("Customer", self.customer.name, "efatura_scenario", "TEMELFATURA")
        si = self._efatura()
        self.assertEqual((si.efatura_scenario, invoice_profile(si)), ("TEMELFATURA", "TEMELFATURA"))
        si.efatura_scenario = "TICARIFATURA"
        si.save()
        self._process(self._queue(si))
        self.assertEqual(FakeIntegrator.sent[-1].profile, "TICARIFATURA")
        self.assertIn(b"<cbc:ProfileID>TICARIFATURA</cbc:ProfileID>", FakeIntegrator.sent[-1].xml)
        # Submitted before the field existed: the customer's.
        si.efatura_scenario = None
        self.assertEqual(invoice_profile(si), "TEMELFATURA")
        # A return keeps only a scenario GİB allows returns in (not TICARIFATURA): else TEMELFATURA.
        credit = frappe.copy_doc(si)
        credit.update({"is_return": 1, "efatura_scenario": "TICARIFATURA"})
        fill_scenario(credit)
        self.assertEqual((credit.efatura_scenario, invoice_profile(credit)), (None, "TEMELFATURA"))
        frappe.db.set_value("Customer", self.customer.name, "is_efatura_user", 0)
        self.assertEqual(invoice_profile(si), "EARSIVFATURA")

    def test_default_scenario_customer_then_group_then_series(self):
        frappe.db.set_value("Customer", self.customer.name, "efatura_scenario", None)
        row = {"document_type": "e-Fatura", "prefix": "DGR", "is_default": 1, "start_counter": 1}
        self._settings(integrator="deneme", series_rows=[{**row, "efatura_scenario": "TEMELFATURA"}])
        self.assertEqual(self._efatura().efatura_scenario, "TEMELFATURA")
        group = frappe.db.get_value("Customer", self.customer.name, "customer_group")
        frappe.db.delete("Party Account", {"parenttype": "Customer Group", "parent": group, "company": self.company})
        frappe.get_doc(
            {
                "doctype": "Party Account",
                "parenttype": "Customer Group",
                "parentfield": "accounts",
                "parent": group,
                "company": self.company,
                "efatura_scenario": "TICARIFATURA",
            }
        ).db_insert()
        self.assertEqual(self._efatura().efatura_scenario, "TICARIFATURA")
        frappe.db.set_value("Customer", self.customer.name, "efatura_scenario", "TEMELFATURA")
        self.assertEqual(self._efatura().efatura_scenario, "TEMELFATURA")

    def test_ebelge_fields_are_locked_while_the_invoice_is_sent(self):
        si = self._efatura()
        self.assertFalse(sent.is_sent(si))
        record = self._process(self._queue(si))
        si.reload()
        self.assertTrue(sent.is_sent(si))
        si.run_method("onload")
        self.assertTrue(si.get_onload("ebelge_sent"))
        si.group_same_items = 1
        si.save()  # other fields are not locked
        si.efatura_scenario = "TEMELFATURA"
        with self.assertRaisesRegex(frappe.ValidationError, "e-Fatura Senaryosu değiştirilemez"):
            si.save()
        FakeIntegrator.status = Status("Hata", "1163", "Şematron hatası")
        sending.refresh(record.name)
        si.reload()
        si.efatura_scenario = "TEMELFATURA"
        si.save()  # refused at GİB: may be corrected and sent again
        self.assertEqual(si.efatura_scenario, "TEMELFATURA")

    def test_button_shows_for_an_integrator_with_a_web_service(self):
        self.assertTrue(sending.sends(self.company))
        self._settings(integrator="portalgibi")
        self.assertFalse(sending.sends(self.company))
        self._settings(integrator=None)
        self.assertFalse(sending.sends(self.company))

    def test_only_the_chosen_integrator_with_a_web_service_sends(self):
        si = self._efatura()
        with (
            patch("trebelge.direct.sends_directly", return_value=True),
            self.assertRaisesRegex(frappe.ValidationError, "Doğrudan Entegrasyon"),
        ):
            self._queue(si)
        with patch("trebelge.direct.sends_directly", return_value=True):
            self.assertFalse(sending.sends(self.company))  # no button either
        self._settings(integrator="portalgibi")
        with self.assertRaisesRegex(frappe.ValidationError, "web servisle"):
            self._queue(si)
        self.assertFalse(frappe.db.exists(sending.RECORD, {"sales_invoice": si.name}))
