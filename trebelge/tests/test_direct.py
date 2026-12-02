# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import base64
import hashlib
import io
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import frappe
from frappe.utils import cint
from lxml import etree

from trebelge import direct, integrators, portal, series, xades, zarf
from trebelge.tests.test_outgoing_delivery_note import DeliveryNoteCase
from trebelge.tests.test_outgoing_sales_invoice import SalesInvoiceCase
from trebelge.tests.test_signing import SoftwareSigner

MAILBOX = "urn:mail:defaultpk@gib.gov.tr"
SYSTEM_RESPONSE = Path(zarf.__file__).parent / "gib" / "samples" / "zarf" / "1_SISTEM_YANITI_MERKEZ.xml"
SAMPLE_ENVELOPE_ID = "e002da78-223f-438c-addb-16badeb047b5"


def _soap(body: str) -> MagicMock:
    return MagicMock(
        status_code=200,
        content=(
            '<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"><soap:Body>'
            f"{body}</soap:Body></soap:Envelope>"
        ).encode(),
    )


def _fault(code: int, message: str) -> MagicMock:
    return MagicMock(
        status_code=500,
        content=(
            '<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"><soap:Body><soap:Fault>'
            "<soap:Code><soap:Value>soap:Receiver</soap:Value></soap:Code><soap:Detail>"
            f'<ns2:EFaturaFault xmlns:ns2="http://gib.gov.tr/vedop3/eFatura"><code>{code}</code><msg>{message}</msg>'
            "</ns2:EFaturaFault></soap:Detail></soap:Fault></soap:Body></soap:Envelope>"
        ).encode(),
    )


def _status(envelope_id: str, code: int):
    """Merkez's answer to getApplicationResponse: GİB's sample system response for our zarf."""
    xml = SYSTEM_RESPONSE.read_text().replace(SAMPLE_ENVELOPE_ID, envelope_id).replace(">1200<", f">{code}<")
    return lambda *a, **k: _soap(
        '<ns2:getAppRespResponse xmlns:ns2="http://gib.gov.tr/vedop3/eFatura"><applicationResponse>'
        f"{frappe.utils.escape_html(xml)}</applicationResponse></ns2:getAppRespResponse>"
    )


class MerkezStub:
    """GİB's Merkez: keeps what was sent and answers with the MD5 of it."""

    def __init__(self):
        self.sent = []

    def __call__(self, url, data, headers, timeout):
        request = etree.fromstring(data).find(".//{http://gib.gov.tr/vedop3/eFatura}documentRequest")
        content = base64.b64decode(request.findtext("binaryData"))
        self.sent.append((url, request.findtext("fileName"), content, headers))
        return _soap(f'<ns2:documentResponse xmlns:ns2="http://gib.gov.tr/vedop3/eFatura"><msg>ZARF BASARIYLA ALINDI</msg><hash>{hashlib.md5(content).hexdigest()}</hash></ns2:documentResponse>')


POSTBOX = "urn:mail:defaultpk@deneme.com.tr"


class DirectCase(SalesInvoiceCase):
    """A company sending e-Fatura by Doğrudan Entegrasyon; no tests of its own."""

    def setUp(self):
        super().setUp()
        frappe.db.set_value("Customer", self.customer.name, "is_efatura_user", 1)
        self.settings = self._settings()

    def _settings(self, direct_efatura=1, integrator=None, series_rows=None, **extra):
        name = frappe.db.get_value(series.SETTINGS, {"company": self.company})
        settings = frappe.get_doc(series.SETTINGS, name) if name else frappe.new_doc(series.SETTINGS)
        settings.update(
            {
                "company": self.company,
                "integrator": integrator,
                "efatura_sender_alias": "urn:mail:defaultgb@gib.gov.tr",
                "efatura_postbox_alias": POSTBOX,
                "server_signing": 1,
                "pkcs11_library": "/usr/lib/libdeneme.so",
                "direct_efatura": direct_efatura,
                "direct_environment": "Test",
                **extra,
            }
        )
        settings.set("series", series_rows or [{"document_type": "e-Fatura", "prefix": "DGR", "is_default": 1, "start_counter": 1}])
        settings.save()
        return settings

    def _efatura(self):
        si = self._invoice(efatura_alias=MAILBOX)
        si.submit()
        return si

    def _queue(self, si) -> str:
        with patch("frappe.enqueue") as enqueue:
            record = direct.send_sales_invoice(si.name)
        enqueue.assert_called_once()
        return record

    def _process(self, record, post):
        with (
            patch("trebelge.signing.server_signer", return_value=SoftwareSigner()),
            patch("trebelge.direct.requests.post", side_effect=post),
        ):
            direct.process(record)
        return frappe.get_doc(direct.RECORD, record)


class TestDoğrudanEntegrasyon(DirectCase):
    def test_on_for_efatura_only_and_needs_signature_and_mailbox(self):
        self.assertTrue(direct.sends_directly(self.company, "e-Fatura"))
        self.assertFalse(direct.sends_directly(self.company, "e-Arşiv"))
        with self.assertRaisesRegex(frappe.ValidationError, "Sunucu İmzası"):
            self._settings(server_signing=0)
        with self.assertRaisesRegex(frappe.ValidationError, "Gönderici Etiketi"):
            self._settings(efatura_sender_alias="")
        with self.assertRaisesRegex(frappe.ValidationError, "Posta Kutusu Etiketi"):
            self._settings(efatura_postbox_alias="")

    def test_invoice_is_numbered_signed_enveloped_and_sent_to_merkez(self):
        si = self._efatura()
        year = cint(str(si.posting_date)[:4])
        expected = portal.next_number(self.company, series.get_series(self.company, series.EFATURA), year)
        record = frappe.get_doc(direct.RECORD, self._queue(si))
        self.assertEqual((record.status, record.invoice_number), ("Kuyrukta", expected))
        self.assertEqual(frappe.db.get_value("Sales Invoice", si.name, portal.NUMBER_FIELD), expected)

        merkez = MerkezStub()
        record = self._process(record.name, merkez)
        self.assertEqual((record.status, record.environment, record.receiver_alias), ("Gönderildi", "Test", MAILBOX))
        [(url, file_name, content, headers)] = merkez.sent
        self.assertEqual((url, file_name), (direct.MERKEZ["Test"], f"{record.envelope_id}.zip"))
        self.assertIn('action="sendDocument"', headers["Content-Type"])
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            sent = zarf.read(archive.read(f"{record.envelope_id}.xml"))
        self.assertEqual((sent.type, sent.sender.tax_id, sent.receiver.alias), (zarf.SENDER, "1234567890", MAILBOX))
        invoice = sent.documents[0]
        self.assertEqual(xades.verify(invoice)["serial_number"], "4242")
        self.assertIn(f"<cbc:ID>{expected}</cbc:ID>".encode(), invoice)
        self.assertIn(f"<cbc:UUID>{record.ettn}</cbc:UUID>".encode(), invoice)
        self.assertTrue(frappe.db.exists("File", {"attached_to_doctype": direct.RECORD, "attached_to_name": record.name}))

    def test_a_refused_send_keeps_number_and_ettn_and_a_lost_answer_is_not_sent_twice(self):
        si = self._efatura()
        record = self._process(self._queue(si), lambda *a, **k: _fault(2005, "SISTEM HATASI"))
        self.assertEqual(record.status, "Hata")
        self.assertIn("2005", record.error)
        number, ettn, envelope = record.invoice_number, record.ettn, record.envelope_id

        again = frappe.get_doc(direct.RECORD, self._queue(si))
        self.assertEqual((again.invoice_number, again.ettn, again.envelope_id), (number, ettn, envelope))
        # GİB already holds the zarf: it is followed, not sent anew.
        record = self._process(again.name, lambda *a, **k: _fault(direct.FAULT_ALREADY_RECEIVED, "ZARF ID SISTEMDE MEVCUT"))
        self.assertEqual((record.status, record.environment), ("Gönderildi", "Test"))
        with self.assertRaisesRegex(frappe.ValidationError, "zaten gönderimde"):
            self._queue(si)

    def test_status_from_merkez_completes_or_lets_it_be_sent_again_in_a_new_zarf(self):
        si = self._efatura()
        record = self._process(self._queue(si), MerkezStub())

        with patch("trebelge.direct.requests.post", side_effect=_status(record.envelope_id, 1220)):
            direct.check_open()
        self.assertEqual(frappe.db.get_value(direct.RECORD, record.name, ["status", "status_code"]), ("Gönderildi", 1220))
        with patch("trebelge.direct.requests.post", side_effect=_status(record.envelope_id, 1160)):
            self.assertEqual(direct.refresh(record.name), "Hata")

        again = self._process(self._queue(si), MerkezStub())
        self.assertNotEqual(again.envelope_id, record.envelope_id)
        self.assertEqual((again.invoice_number, again.ettn), (record.invoice_number, record.ettn))
        with patch("trebelge.direct.requests.post", side_effect=_status(again.envelope_id, 1300)):
            self.assertEqual(direct.refresh(again.name), "Tamamlandı")

    def test_earchive_and_portal_are_refused_while_efatura_goes_direct(self):
        si = self._efatura()
        self._settings(integrator=portal.NAME)
        with self.assertRaisesRegex(frappe.ValidationError, "Doğrudan Entegrasyonla"):
            portal.portal_package(si.name)
        frappe.db.set_value("Customer", self.customer.name, "is_efatura_user", 0)
        earchive = self._invoice()
        earchive.submit()
        with self.assertRaisesRegex(frappe.ValidationError, "e-Arşiv"):
            direct.send_sales_invoice(earchive.name)
        self._settings(direct_efatura=0)
        with self.assertRaisesRegex(frappe.ValidationError, "göndermiyor"):
            direct.send_sales_invoice(si.name)

    def test_may_send_is_the_one_answer_for_every_integrator(self):
        self._settings(integrator=portal.NAME)
        # e-Fatura from a Sales Invoice goes direct: no integrator may send it.
        self.assertFalse(integrators.may_send(self.company, "e-Fatura", portal.NAME, "Sales Invoice"))
        with self.assertRaisesRegex(frappe.ValidationError, "Doğrudan Entegrasyonla"):
            integrators.may_send(self.company, "e-Fatura", portal.NAME, "Sales Invoice", throw=True)
        # Other types and purchase returns stay with the chosen integrator, and only with it.
        self.assertTrue(integrators.may_send(self.company, "e-Arşiv", portal.NAME, "Sales Invoice"))
        self.assertTrue(integrators.may_send(self.company, "e-Fatura", portal.NAME, "Purchase Invoice"))
        with self.assertRaisesRegex(frappe.ValidationError, "Entegratör baska değil"):
            integrators.may_send(self.company, "e-Arşiv", "baska", "Sales Invoice", throw=True)


IRSALIYE_PK = "urn:mail:irsaliyepk@musteri.com.tr"


class EIrsaliyeCase(DeliveryNoteCase, DirectCase):
    """Shared by the e-İrsaliye test classes. Test classes derive from this, not from another test
    class: IntegrationTestCase marks a class as set up on the class itself, so a subclass of one
    that already ran skips its setup and its rollback, and its records stay in the database."""

    def setUp(self):
        super().setUp()
        self.settings = self._settings(
            direct_eirsaliye=1,
            eirsaliye_sender_alias="urn:mail:irsaliyegb@deneme.com.tr",
            eirsaliye_postbox_alias="urn:mail:irsaliyepk@deneme.com.tr",
            series_rows=[
                {"document_type": "e-Fatura", "prefix": "DGR", "is_default": 1, "start_counter": 1},
                {"document_type": "e-İrsaliye", "prefix": "DIR", "is_default": 1, "start_counter": 5},
            ],
        )

    def _send(self, dn, post):
        with patch("frappe.enqueue"):
            record = direct.send_delivery_note(dn.name)
        return self._process(record, post)


class TestDoğrudanEİrsaliye(EIrsaliyeCase):
    def test_settings_need_the_irsaliye_mailboxes(self):
        self.assertTrue(direct.sends_directly(self.company, "e-İrsaliye", "Delivery Note"))
        self.assertFalse(direct.sends_directly(self.company, "e-İrsaliye", "Stock Entry"))
        with self.assertRaisesRegex(frappe.ValidationError, "e-İrsaliye Posta Kutusu Etiketi"):
            self._settings(direct_eirsaliye=1, eirsaliye_sender_alias="urn:mail:irsaliyegb@deneme.com.tr", eirsaliye_postbox_alias="")
        # The integrator may not send it any more.
        self.assertFalse(integrators.may_send(self.company, "e-İrsaliye", portal.NAME, "Delivery Note"))

    def test_despatch_is_numbered_signed_and_sent_to_the_customers_mailbox_or_gibs_virtual_receiver(self):
        frappe.db.set_value("Customer", self.customer.name, "is_eirsaliye_user", 1)
        dn = self._delivery_note(transporter=self.transporter.name, eirsaliye_alias=IRSALIYE_PK)
        merkez = MerkezStub()
        record = self._send(dn, merkez)
        number = f"DIR{str(dn.posting_date)[:4]}000000005"  # the series' starting counter
        self.assertEqual((record.status, record.document_type, record.invoice_number), ("Gönderildi", "e-İrsaliye", number))
        self.assertEqual(frappe.db.get_value("Delivery Note", dn.name, "custom_irsaliye_no"), number)
        [(_url, file_name, content, _headers)] = merkez.sent
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            sent = zarf.read(archive.read(file_name.replace(".zip", ".xml")))
        self.assertEqual((sent.element_type, sent.sender.alias, sent.receiver.alias), ("DESPATCHADVICE", "urn:mail:irsaliyegb@deneme.com.tr", IRSALIYE_PK))
        despatch = sent.documents[0]
        self.assertEqual(xades.verify(despatch)["serial_number"], "4242")
        self.assertIn(f"<cbc:UUID>{record.ettn}</cbc:UUID>".encode(), despatch)
        self.assertEqual(zarf.validate(zarf.to_xml(sent)), [])

        # The next one continues the series; a customer outside e-İrsaliye gets GİB's virtual receiver.
        frappe.db.set_value("Customer", self.customer.name, "is_eirsaliye_user", 0)
        merkez = MerkezStub()
        other = self._send(self._delivery_note(transporter=self.transporter.name), merkez)
        self.assertEqual(other.invoice_number, f"DIR{str(dn.posting_date)[:4]}000000006")
        self.assertEqual(other.receiver_alias, direct.VIRTUAL_RECEIVER[0])
        with self.assertRaisesRegex(frappe.ValidationError, "zaten gönderimde"):
            direct.send_delivery_note(dn.name)


class EArşivCase(DirectCase):
    """Shared by the e-Arşiv test classes; see EIrsaliyeCase."""

    def setUp(self):
        super().setUp()
        frappe.db.set_value("Customer", self.customer.name, "is_efatura_user", 0)
        self.settings = self._settings(
            direct_earsiv=1,
            tsa_url="https://zd.deneme.test/",
            series_rows=[
                {"document_type": "e-Fatura", "prefix": "DGR", "is_default": 1, "start_counter": 1},
                {"document_type": "e-Arşiv", "prefix": "DAR", "is_default": 1, "start_counter": 1},
            ],
        )

    def _issue(self, si):
        with patch("frappe.enqueue") as enqueue:
            record = direct.send_sales_invoice(si.name)
        post = MagicMock(side_effect=AssertionError("e-Arşiv is not sent to Merkez"))
        with patch("frappe.enqueue") as mail:
            record = self._process(record, post)
        enqueue.assert_called_once()
        return record, mail


class TestDoğrudanEArşiv(EArşivCase):
    def test_earchive_invoice_is_numbered_signed_kept_and_emailed(self):
        frappe.db.set_value("Customer", self.customer.name, "email_id", "alici@deneme.com.tr")
        for address in frappe.get_all("Dynamic Link", filters={"link_name": self.customer.name, "parenttype": "Address"}, pluck="parent"):
            frappe.db.set_value("Address", address, "email_id", None)
        si = self._invoice()
        si.submit()
        record, mail = self._issue(si)
        number = f"DAR{str(si.posting_date)[:4]}000000001"
        self.assertEqual((record.status, record.document_type, record.invoice_number), ("Düzenlendi", "e-Arşiv", number))
        self.assertEqual((record.email_to, record.emailed_at), ("alici@deneme.com.tr", None))
        self.assertEqual(frappe.db.get_value("Sales Invoice", si.name, portal.NUMBER_FIELD), number)
        xml = direct._kept(record, f"{number}.xml")
        self.assertEqual(xades.verify(xml)["serial_number"], "4242")
        self.assertIn(b"<cbc:ProfileID>EARSIVFATURA</cbc:ProfileID>", xml)
        self.assertEqual(mail.call_args.args[0], "trebelge.direct.email_earchive")

        with patch("trebelge.visual.pdf", return_value=b"%PDF-1.4"):
            direct.email_earchive(record.name)
            direct.email_earchive(record.name)  # once only
        [queued] = frappe.get_all(
            "Email Queue", filters={"reference_doctype": "Sales Invoice", "reference_name": si.name}, fields=["name", "message"]
        )
        self.assertIn(number, queued.message)
        self.assertIn(f"{number}.pdf", queued.message)
        self.assertIn(f"{number}.xml", queued.message)
        self.assertTrue(frappe.db.get_value(direct.RECORD, record.name, "emailed_at"))

    def test_paper_earchive_is_not_emailed_and_integrators_may_not_send_it(self):
        frappe.db.set_value("Customer", self.customer.name, {"email_id": None, "mobile_no": None})
        for address in frappe.get_all("Dynamic Link", filters={"link_name": self.customer.name, "parenttype": "Address"}, pluck="parent"):
            frappe.db.set_value("Address", address, {"email_id": None, "phone": None})
        si = self._invoice()
        si.submit()
        record, mail = self._issue(si)
        self.assertEqual((record.status, record.email_to), ("Düzenlendi", None), record.error)
        mail.assert_not_called()
        self.assertFalse(integrators.may_send(self.company, "e-Arşiv", portal.NAME, "Sales Invoice"))
