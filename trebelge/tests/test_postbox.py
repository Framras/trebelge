# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import base64
import hashlib
import io
import uuid
import zipfile
from unittest.mock import patch

import frappe
from lxml import etree

from trebelge import direct, incoming_direct, postbox, xades, zarf
from trebelge.gib_validation import validate_schematron, validate_xsd
from trebelge.tests import test_direct
from trebelge.tests.test_direct import POSTBOX, DirectCase, MerkezStub
from trebelge.tests.test_signing import SoftwareSigner

GIB_IP = "193.140.0.10"
SUPPLIER = zarf.Party("urn:mail:defaultgb@tedarikci.com.tr", "9876543210", "Tedarikçi A.Ş.")


def _send_request(file_name: str, data: bytes, md5: str | None = None) -> bytes:
    return (
        '<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"><soap:Body>'
        '<ef:documentRequest xmlns:ef="http://gib.gov.tr/vedop3/eFatura">'
        f"<fileName>{file_name}</fileName><binaryData>{base64.b64encode(data).decode()}</binaryData>"
        f"<hash>{md5 or hashlib.md5(data).hexdigest()}</hash></ef:documentRequest></soap:Body></soap:Envelope>"
    ).encode()


def _mtom_request(file_name: str, data: bytes) -> tuple[str, bytes]:
    """The same call as GİB's Merkez (Apache CXF) makes it: MTOM, the ZIP as an attachment."""
    boundary = "uuid:7f3c"
    envelope = (
        '<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"><soap:Body>'
        '<ef:documentRequest xmlns:ef="http://gib.gov.tr/vedop3/eFatura">'
        f'<fileName>{file_name}</fileName><binaryData><xop:Include xmlns:xop="http://www.w3.org/2004/08/xop/include" href="cid:zarf%40gib.gov.tr"/></binaryData>'
        f"<hash>{hashlib.md5(data).hexdigest()}</hash></ef:documentRequest></soap:Body></soap:Envelope>"
    ).encode()
    body = (
        f"--{boundary}\r\nContent-Type: application/xop+xml; charset=UTF-8; type=\"application/soap+xml\"\r\n"
        "Content-Transfer-Encoding: binary\r\nContent-ID: <root.message@cxf.apache.org>\r\n\r\n"
    ).encode() + envelope + (
        f"\r\n--{boundary}\r\nContent-Type: application/octet-stream\r\nContent-Transfer-Encoding: binary\r\n"
        "Content-ID: <zarf@gib.gov.tr>\r\n\r\n"
    ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
    content_type = f'multipart/related; type="application/xop+xml"; boundary="{boundary}"; start="<root.message@cxf.apache.org>"; start-info="application/soap+xml"'
    return content_type, body


def _app_resp_request(envelope_id: str) -> bytes:
    return (
        '<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"><soap:Body>'
        '<ef:getAppRespRequest xmlns:ef="http://gib.gov.tr/vedop3/eFatura">'
        f"<instanceIdentifier>{envelope_id}</instanceIdentifier></ef:getAppRespRequest></soap:Body></soap:Envelope>"
    ).encode()


def _answer(ettn: str, code: str, sender: str, receiver: str) -> bytes:
    """A customer's KABUL / RED to our invoice, signed as GİB requires (UBL 2.1, TICARIFATURA)."""
    party = lambda tax_id: (  # noqa: E731
        f'<cac:PartyIdentification><cbc:ID schemeID="VKN">{tax_id}</cbc:ID></cac:PartyIdentification>'
        "<cac:PartyName><cbc:Name>Deneme A.Ş.</cbc:Name></cac:PartyName>"
        "<cac:PostalAddress><cbc:CitySubdivisionName>Konak</cbc:CitySubdivisionName><cbc:CityName>İzmir</cbc:CityName>"
        "<cac:Country><cbc:Name>Türkiye</cbc:Name></cac:Country></cac:PostalAddress>"
    )
    xml = (
        '<ApplicationResponse xmlns="urn:oasis:names:specification:ubl:schema:xsd:ApplicationResponse-2" '
        'xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" '
        'xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2" '
        'xmlns:ext="urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2">'
        "<ext:UBLExtensions><ext:UBLExtension><ext:ExtensionContent/></ext:UBLExtension></ext:UBLExtensions>"
        "<cbc:UBLVersionID>2.1</cbc:UBLVersionID><cbc:CustomizationID>TR1.2</cbc:CustomizationID>"
        "<cbc:ProfileID>TICARIFATURA</cbc:ProfileID>"
        f"<cbc:ID>{uuid.uuid4()}</cbc:ID><cbc:UUID>{uuid.uuid4()}</cbc:UUID>"
        "<cbc:IssueDate>2026-12-02</cbc:IssueDate>"
        f'<cac:Signature><cbc:ID schemeID="VKN_TCKN">{sender}</cbc:ID><cac:SignatoryParty>{party(sender)}</cac:SignatoryParty>'
        "<cac:DigitalSignatureAttachment><cac:ExternalReference><cbc:URI>#Signature_1</cbc:URI></cac:ExternalReference>"
        "</cac:DigitalSignatureAttachment></cac:Signature>"
        f"<cac:SenderParty>{party(sender)}</cac:SenderParty><cac:ReceiverParty>{party(receiver)}</cac:ReceiverParty>"
        f"<cac:DocumentResponse><cac:Response><cbc:ReferenceID>{uuid.uuid4()}</cbc:ReferenceID><cbc:ResponseCode>{code}</cbc:ResponseCode>"
        "<cbc:Description>Fiyat farkı</cbc:Description></cac:Response>"
        f"<cac:DocumentReference><cbc:ID>{ettn}</cbc:ID><cbc:IssueDate>2026-12-02</cbc:IssueDate>"
        "<cbc:DocumentTypeCode>SATIS</cbc:DocumentTypeCode><cbc:DocumentType>SATIS</cbc:DocumentType></cac:DocumentReference>"
        f"<cac:LineResponse><cac:LineReference><cbc:LineID>1</cbc:LineID></cac:LineReference>"
        f"<cac:Response><cbc:ReferenceID>{uuid.uuid4()}</cbc:ReferenceID><cbc:ResponseCode>{code}</cbc:ResponseCode>"
        "<cbc:Description>Fiyat farkı</cbc:Description></cac:Response>"
        "</cac:LineResponse></cac:DocumentResponse></ApplicationResponse>"
    ).encode()
    return xades.sign(xml, SoftwareSigner(sender))


def _fault_code(body: bytes) -> int:
    return int(etree.fromstring(body).findtext(".//{http://gib.gov.tr/vedop3/eFatura}EFaturaFault/code"))


class TestPostaKutusu(DirectCase):
    def setUp(self):
        super().setUp()
        patcher = patch.dict(frappe.conf, {"trebelge_gib_ips": ["193.140.0.0/24"]})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _incoming(self, tamper: bool = False, receiver_alias: str = POSTBOX) -> tuple[zarf.Zarf, str]:
        """A signed e-Fatura to our company, in a zarf as Merkez delivers it."""
        si = self._efatura()
        ettn = frappe.generate_hash(length=8).upper() + "-0000-4000-8000-000000000001"
        with patch("trebelge.signing.server_signer", return_value=SoftwareSigner()):
            signed = direct._signed_invoice(si, "TDR2026000000001", ettn)
        frappe.delete_doc("UBL TR Invoice", ettn, force=True)  # only the zarf holds it now
        if tamper:
            signed = signed.replace(b"TDR2026000000001", b"TDR2026000000002")
        return zarf.build([signed], zarf.SENDER, SUPPLIER, zarf.Party(receiver_alias, "1234567890")), ettn

    def _deliver(self, received: zarf.Zarf, mtom: bool = False) -> str:
        file_name, data, md5 = zarf.package(received)
        content_type, body = _mtom_request(file_name, data) if mtom else ("application/soap+xml", _send_request(file_name, data))
        with patch("frappe.enqueue") as enqueue:
            status, answer = postbox.handle(content_type, body, GIB_IP)
        self.assertEqual(status, 200, answer)
        self.assertEqual(etree.fromstring(answer).findtext(".//hash"), md5)
        enqueue.assert_called_once()
        return received.instance_id

    def _process(self, record: str) -> tuple[frappe.model.document.Document, MerkezStub]:
        merkez = MerkezStub()
        with patch("trebelge.direct.requests.post", side_effect=merkez):
            postbox.process(record)
        return frappe.get_doc(postbox.RECORD, record), merkez

    def _answer_sent(self, merkez: MerkezStub) -> zarf.Zarf:
        [(_url, file_name, content, _headers)] = merkez.sent
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            return zarf.read(archive.read(file_name.replace(".zip", ".xml")))

    def test_incoming_invoice_is_verified_stored_and_answered(self):
        received, ettn = self._incoming()
        record, merkez = self._process(self._deliver(received, mtom=True))
        self.assertEqual((record.status, record.status_code, record.company), ("İşlendi", 1200, self.company))
        self.assertEqual((record.sender_tax_id, record.documents), (SUPPLIER.tax_id, ettn))
        self.assertTrue(frappe.db.exists("UBL TR Invoice", ettn))
        answer = self._answer_sent(merkez)
        self.assertEqual((answer.type, answer.receiver.alias, answer.sender.alias), (zarf.SYSTEM, SUPPLIER.alias, POSTBOX))
        self.assertEqual([(r.envelope_id, r.code) for r in zarf.responses(answer)], [(received.instance_id, 1200)])
        self.assertTrue(record.response_sent)
        # Merkez may ask for it again.
        status, body = postbox.handle("application/soap+xml", _app_resp_request(received.instance_id), GIB_IP)
        xml = etree.fromstring(body).findtext(".//applicationResponse").encode()
        self.assertEqual([r.code for r in zarf.responses(zarf.read(xml))], [1200])

    def test_a_forged_signature_or_another_mailbox_fails_the_zarf(self):
        for tamper, alias, code in ((True, POSTBOX, 1177), (False, "urn:mail:baska@deneme.com.tr", 1181)):
            with self.subTest(code=code):
                received, ettn = self._incoming(tamper=tamper, receiver_alias=alias)
                record, merkez = self._process(self._deliver(received))
                self.assertEqual((record.status, record.status_code), ("Hata", code))
                self.assertFalse(frappe.db.exists("UBL TR Invoice", ettn))
                self.assertEqual([r.code for r in zarf.responses(self._answer_sent(merkez))], [code])

    def test_bad_calls_get_gibs_faults(self):
        received, _ettn = self._incoming()
        file_name, data, _md5 = zarf.package(received)
        cases = {
            2000: _send_request(file_name, data, md5="0" * 32),
            2006: _send_request("zarf.zip", data),
            2004: _app_resp_request("00000000-0000-4000-8000-000000000000"),
        }
        for code, body in cases.items():
            with self.subTest(code=code):
                status, answer = postbox.handle("application/soap+xml", body, GIB_IP)
                self.assertEqual((status, _fault_code(answer)), (500, code))
        self._deliver(received)
        status, answer = postbox.handle("application/soap+xml", _send_request(file_name, data), GIB_IP)
        self.assertEqual(_fault_code(answer), 2001)
        status, _answer = postbox.handle("application/soap+xml", _send_request(file_name, data), "10.0.0.1")
        self.assertEqual(status, 403)

    def test_system_response_from_the_receiver_completes_our_send(self):
        si = self._efatura()
        sent = self._process_send(si)
        ours = zarf.Zarf(sent.envelope_id, zarf.SENDER, zarf.Party("urn:mail:defaultgb@gib.gov.tr", "1234567890"), SUPPLIER, "INVOICE", "")
        answer = zarf.system_response(ours, 1200)  # made by the receiver's posta kutusu
        record, merkez = self._process(self._deliver(answer))
        self.assertEqual((record.envelope_type, record.status), (zarf.SYSTEM, "İşlendi"))
        self.assertEqual(merkez.sent, [])  # a system response is not answered
        self.assertEqual(frappe.db.get_value(direct.RECORD, sent.name, ["status", "status_code"]), ("Tamamlandı", 1200))

    def _process_send(self, si):
        with (
            patch("trebelge.signing.server_signer", return_value=SoftwareSigner()),
            patch("trebelge.direct.requests.post", side_effect=MerkezStub()),
        ):
            record = self._queue(si)
            direct.process(record)
        return frappe.get_doc(direct.RECORD, record)

    def test_kabul_or_red_from_our_customer_is_kept_and_only_the_first_counts(self):
        sent = self._process_send(self._efatura())
        customer = zarf.Party("urn:mail:defaultpk@musteri.com.tr", "9876543210")
        our_gb = zarf.Party(self.settings.efatura_sender_alias, "1234567890")
        red = _answer(sent.ettn, "RED", customer.tax_id, our_gb.tax_id)
        self.assertEqual(([f.message for f in validate_xsd(red)], validate_schematron(red)), ([], []))

        record, merkez = self._process(self._deliver(zarf.build([red], zarf.POSTBOX, customer, our_gb)))
        self.assertEqual((record.status, record.company, record.documents), ("İşlendi", self.company, sent.ettn))
        self.assertEqual([r.code for r in zarf.responses(self._answer_sent(merkez))], [1200])
        answered = frappe.get_doc(direct.RECORD, sent.name)
        self.assertEqual((answered.answer, answered.answer_note, answered.status), ("RED", "Fiyat farkı", "Gönderildi"))
        self.assertTrue(frappe.db.exists("File", {"attached_to_name": sent.name, "file_name": f"{sent.invoice_number}-RED.xml"}))

        # A later KABUL, and one from someone else, change nothing.
        for tax_id in (customer.tax_id, "1111111111"):
            kabul = _answer(sent.ettn, "KABUL", tax_id, our_gb.tax_id)
            record, _merkez = self._process(self._deliver(zarf.build([kabul], zarf.POSTBOX, zarf.Party(customer.alias, tax_id), our_gb)))
            self.assertEqual((record.status, record.documents), ("İşlendi", ""))
        self.assertEqual(frappe.db.get_value(direct.RECORD, sent.name, "answer"), "RED")

        # A forged answer fails the zarf.
        forged = red.replace(b"Fiyat fark", b"Fiyat FARK")
        record, merkez = self._process(self._deliver(zarf.build([forged], zarf.POSTBOX, customer, our_gb)))
        self.assertEqual((record.status, record.status_code), ("Hata", 1177))

    def _received_invoice(self):
        received, ettn = self._incoming()
        self._process(self._deliver(received))
        return frappe.get_doc(incoming_direct.DOCTYPE, ettn)

    def _send_answer(self, name, post):
        with (
            patch("trebelge.signing.server_signer", return_value=SoftwareSigner("9876543210")),
            patch("trebelge.direct.requests.post", side_effect=post),
        ):
            incoming_direct.send_answer(name)
        return frappe.get_doc(incoming_direct.DOCTYPE, name)

    def test_incoming_invoice_is_listed_and_answered_with_a_signed_red(self):
        invoice = self._received_invoice()
        self.assertEqual((invoice.status, invoice.profile_id, invoice.sender_alias), ("Alındı", "TICARIFATURA", SUPPLIER.alias))
        self.assertEqual((invoice.company, invoice.sender_vkn, invoice.supplier_name), (self.company, "1234567890", invoice.supplier_name))
        with self.assertRaisesRegex(frappe.ValidationError, "gerekçe"):
            incoming_direct.answer_invoice(invoice.name, "RED")
        with patch("frappe.enqueue") as enqueue:
            self.assertEqual(incoming_direct.answer_invoice(invoice.name, "RED", "Fiyat farkı"), "Yanıt Kuyrukta")
        enqueue.assert_called_once()

        merkez = MerkezStub()
        invoice = self._send_answer(invoice.name, merkez)
        self.assertEqual((invoice.status, invoice.answer), ("Reddedildi", "RED"))
        sent = self._answer_sent(merkez)
        self.assertEqual((sent.type, sent.sender.alias, sent.receiver.alias), (zarf.POSTBOX, POSTBOX, SUPPLIER.alias))
        self.assertEqual(sent.instance_id, invoice.answer_envelope_id)
        [answer] = sent.documents
        self.assertEqual(xades.verify(answer)["serial_number"], "4242")
        self.assertEqual(([f.message for f in validate_xsd(answer)], validate_schematron(answer)), ([], []))
        self.assertIn(f"<cbc:ID>{invoice.uuid}</cbc:ID>".encode(), answer)
        self.assertIn(b"<cbc:ResponseCode>RED</cbc:ResponseCode>", answer)
        with self.assertRaisesRegex(frappe.ValidationError, "Reddedildi"):
            incoming_direct.answer_invoice(invoice.name, "KABUL")

        # Merkez refuses the zarf of our answer: the invoice may be answered again.
        ours = zarf.Zarf(sent.instance_id, zarf.POSTBOX, sent.sender, sent.receiver, "APPLICATIONRESPONSE", "")
        refusal = zarf.Zarf(**{**zarf.system_response(ours, 1150).__dict__, "sender": zarf.Party(postbox.MERKEZ_ALIAS, "3900383669")})
        self._process(self._deliver(refusal))
        invoice.reload()
        self.assertEqual((invoice.status, invoice.answer), ("Alındı", None))
        self.assertIn("1150", invoice.answer_error)

    def test_answers_close_after_8_days_and_a_failed_send_can_be_retried(self):
        invoice = self._received_invoice()
        with patch("frappe.enqueue"):
            incoming_direct.answer_invoice(invoice.name, "KABUL")
        invoice = self._send_answer(invoice.name, lambda *a, **k: (_ for _ in ()).throw(ConnectionError("bağlantı yok")))
        self.assertEqual((invoice.status, invoice.answer, invoice.answer_error), ("Alındı", None, "bağlantı yok"))
        frappe.db.set_value(incoming_direct.DOCTYPE, invoice.name, "received_on", frappe.utils.add_days(frappe.utils.now_datetime(), -9))
        with self.assertRaisesRegex(frappe.ValidationError, "8 gün"):
            incoming_direct.answer_invoice(invoice.name, "KABUL")

    def test_purchase_invoice_draft_from_the_incoming_invoice(self):
        invoice = self._received_invoice()
        with self.assertRaisesRegex(frappe.ValidationError, "tedarikçi"):
            incoming_direct.make_purchase_invoice(invoice.name)
        supplier = frappe.get_doc(
            {
                "doctype": "Supplier",
                "supplier_name": "_Test Doğrudan Tedarikçi",
                "supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}),
                "tax_id": invoice.sender_vkn,
            }
        ).insert()
        from trebelge.tests.test_incoming_purchase import _leaf_account, _stock_accounts

        vat = _leaf_account(self.company, "Asset", "Tax", "_Test eBelge İndirilecek KDV")
        frappe.db.set_value("Company", self.company, "default_expense_account", _leaf_account(self.company, "Expense", "", "_Test eBelge Gider"))
        frappe.clear_document_cache("Company", self.company)
        _stock_accounts(self.company)
        if not frappe.db.exists("Item Tax Template", {"title": "_Test Doğrudan Alış KDV 20", "company": self.company}):
            frappe.get_doc(
                {
                    "doctype": "Item Tax Template",
                    "title": "_Test Doğrudan Alış KDV 20",
                    "company": self.company,
                    "gib_purchase_template": 1,
                    "taxes": [{"tax_type": vat, "tax_rate": 20}],
                }
            ).insert()
        name = incoming_direct.make_purchase_invoice(invoice.name)
        self.assertEqual(frappe.db.get_value("Purchase Invoice", name, ["supplier", "docstatus"]), (supplier.name, 0))
        self.assertEqual(frappe.db.get_value(incoming_direct.DOCTYPE, invoice.name, "purchase_invoice"), name)
        with self.assertRaisesRegex(frappe.ValidationError, "zaten"):
            incoming_direct.make_purchase_invoice(invoice.name)


class TestPostaKutusuEİrsaliye(test_direct.TestDoğrudanEİrsaliye):
    """e-İrsaliye through the posta kutusu: an incoming one is listed and answered with an
    İrsaliye Yanıtı; the customer's İrsaliye Yanıtı to ours is kept on its sending record."""

    test_settings_need_the_irsaliye_mailboxes = None
    test_despatch_is_numbered_signed_and_sent_to_the_customers_mailbox_or_gibs_virtual_receiver = None

    def setUp(self):
        super().setUp()
        self.settings = self._settings(
            direct_eirsaliye=1,
            eirsaliye_sender_alias="urn:mail:irsaliyegb@deneme.com.tr",
            eirsaliye_postbox_alias="urn:mail:irsaliyepk@deneme.com.tr",
            series_rows=[
                {"document_type": "e-Fatura", "prefix": "DGR", "is_default": 1, "start_counter": 1},
                {"document_type": "e-İrsaliye", "prefix": "DIR", "is_default": 1, "start_counter": 1},
                {"document_type": "İrsaliye Yanıtı", "prefix": "IYN", "is_default": 1, "start_counter": 1},
            ],
        )
        patcher = patch.dict(frappe.conf, {"trebelge_gib_ips": [GIB_IP]})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _deliver_and_process(self, received: zarf.Zarf) -> MerkezStub:
        file_name, data, _md5 = zarf.package(received)
        with patch("frappe.enqueue"):
            status, answer = postbox.handle("application/soap+xml", _send_request(file_name, data), GIB_IP)
        self.assertEqual(status, 200, answer)
        merkez = MerkezStub()
        with patch("trebelge.direct.requests.post", side_effect=merkez):
            postbox.process(received.instance_id)
        return merkez

    def _incoming_despatch(self):
        dn = self._delivery_note(transporter=self.transporter.name)
        ettn = str(uuid.uuid4()).upper()
        with patch("trebelge.signing.server_signer", return_value=SoftwareSigner()):
            signed = direct._signed_despatch(dn, "DIR2026000000001", ettn)
        frappe.delete_doc("UBL TR Despatch Advice", ettn, force=True)
        ours = zarf.Party(self.settings.eirsaliye_postbox_alias, "1234567890")
        received = zarf.build([signed], zarf.SENDER, SUPPLIER, ours)
        merkez = self._deliver_and_process(received)
        record = frappe.get_doc(postbox.RECORD, received.instance_id)
        self.assertEqual((record.status, record.company, record.element_type), ("İşlendi", self.company, "DESPATCHADVICE"))
        self.assertEqual(len(merkez.sent), 1)  # the system response
        return frappe.get_doc(incoming_direct.DESPATCH_DOCTYPE, ettn)

    def _process_receipt(self, name, post):
        with (
            patch("trebelge.signing.server_signer", return_value=SoftwareSigner()),
            patch("trebelge.direct.requests.post", side_effect=post),
        ):
            incoming_direct.process_receipt(name)
        return frappe.get_doc(incoming_direct.DESPATCH_DOCTYPE, name)

    def test_incoming_despatch_is_listed_and_answered_with_a_signed_receipt_advice(self):
        despatch = self._incoming_despatch()
        self.assertEqual((despatch.status, despatch.despatch_number, despatch.sender_alias), ("Alındı", "DIR2026000000001", SUPPLIER.alias))
        self.assertEqual([(line.delivered_qty, line.received_qty) for line in despatch.lines], [(3, 3), (2.5, 2.5)])

        despatch.lines[1].update({"received_qty": 1.5, "rejected_qty": 1, "reject_reason": "Hasarlı"})
        despatch.save()
        with patch("frappe.enqueue") as enqueue:
            self.assertEqual(incoming_direct.send_receipt(despatch.name), "Yanıt Kuyrukta")
        enqueue.assert_called_once()
        despatch.reload()
        number = f"IYN{frappe.utils.now_datetime().year}000000001"
        self.assertEqual(despatch.receipt_number, number)

        # Merkez is not reached: the answer can be sent again with the same number and ETTN.
        despatch = self._process_receipt(despatch.name, lambda *a, **k: (_ for _ in ()).throw(ConnectionError("bağlantı yok")))
        self.assertEqual((despatch.status, despatch.receipt_number, despatch.answer_error), ("Alındı", number, "bağlantı yok"))
        ettn = despatch.receipt_uuid
        with patch("frappe.enqueue"):
            incoming_direct.send_receipt(despatch.name)
        merkez = MerkezStub()
        despatch = self._process_receipt(despatch.name, merkez)
        self.assertEqual((despatch.status, despatch.receipt_uuid), ("Yanıtlandı", ettn))
        [(_url, file_name, content, _headers)] = merkez.sent
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            sent = zarf.read(archive.read(file_name.replace(".zip", ".xml")))
        self.assertEqual((sent.type, sent.element_type), (zarf.POSTBOX, "RECEIPTADVICE"))
        self.assertEqual((sent.sender.alias, sent.receiver.alias), (self.settings.eirsaliye_postbox_alias, SUPPLIER.alias))
        self.assertEqual(zarf.validate(zarf.to_xml(sent)), [])
        [receipt] = sent.documents
        self.assertEqual(xades.verify(receipt)["serial_number"], "4242")
        self.assertIn(f"<cbc:ID>{number}</cbc:ID>".encode(), receipt)
        self.assertIn(b"Hasarl", receipt)
        with self.assertRaisesRegex(frappe.ValidationError, "Yanıtlandı"):
            incoming_direct.send_receipt(despatch.name)

    def test_receipt_closes_7_days_after_the_actual_despatch(self):
        despatch = self._incoming_despatch()
        despatch.db_set("despatch_date", frappe.utils.add_days(frappe.utils.nowdate(), -8))
        with self.assertRaisesRegex(frappe.ValidationError, "7 gün"):
            incoming_direct.send_receipt(despatch.name)

    def test_customers_receipt_advice_to_our_despatch_is_kept(self):
        from trebelge.outgoing.receipt_advice import make_ubl_receipt
        from trebelge.outgoing.receipt_xml import receipt_xml

        frappe.db.set_value("Customer", self.customer.name, "is_eirsaliye_user", 1)
        dn = self._delivery_note(transporter=self.transporter.name, eirsaliye_alias="urn:mail:irsaliyepk@musteri.com.tr")
        sent = self._send(dn, MerkezStub())
        # The customer's answer: 3 received, 2.5 of the second line rejected.
        ubl = make_ubl_receipt(
            sent.ettn,  # our UBL TR Despatch Advice
            "IYN2026000000009",
            self.company,
            [
                {"line_id": "1", "received": 3},
                {"line_id": "2", "rejected": 2.5, "reject_reason": "Hasarlı"},
            ],
        )
        receipt = receipt_xml(ubl)
        frappe.delete_doc("UBL TR Receipt Advice", ubl, force=True)
        customer = zarf.Party("urn:mail:irsaliyepk@musteri.com.tr", "9876543210")
        our_gb = zarf.Party(self.settings.eirsaliye_sender_alias, "1234567890")
        # make_ubl_receipt answers for our company; here the customer is the one answering.
        root = etree.fromstring(receipt)
        root.find(
            f"{{{zarf.CAC}}}DeliveryCustomerParty/{{{zarf.CAC}}}Party/{{{zarf.CAC}}}PartyIdentification/{{{zarf.CBC}}}ID"
        ).text = customer.tax_id
        signed = xades.sign(etree.tostring(root), SoftwareSigner("9876543210"))
        envelope = zarf.build([signed], zarf.POSTBOX, customer, our_gb)
        self._deliver_and_process(envelope)
        self.assertEqual(frappe.db.get_value(postbox.RECORD, envelope.instance_id, "documents"), sent.ettn)
        answered = frappe.get_doc(direct.RECORD, sent.name)
        self.assertEqual(answered.answer, "KISMİ KABUL")
        self.assertIn("Red: 2", answered.answer_note)
        self.assertTrue(frappe.db.exists("File", {"attached_to_name": sent.name, "file_name": f"{sent.invoice_number}-YANIT.xml"}))

    def test_purchase_receipt_draft_from_the_incoming_despatch(self):
        despatch = self._incoming_despatch()
        with self.assertRaisesRegex(frappe.ValidationError, "tedarikçi"):
            incoming_direct.make_purchase_receipt(despatch.name)
        supplier = frappe.db.get_value("Supplier", {"tax_id": despatch.sender_vkn}) or frappe.get_doc(
            {
                "doctype": "Supplier",
                "supplier_name": "_Test Doğrudan Tedarikçi",
                "supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}),
                "tax_id": despatch.sender_vkn,
            }
        ).insert().name
        for line, item in zip(despatch.lines, ("_Test eBelge Kalem 1", "_Test eBelge Kalem 2"), strict=True):
            line.item_code = item
        despatch.lines[1].update({"received_qty": 1.5, "rejected_qty": 1, "reject_reason": "Hasarlı"})
        despatch.save()
        with self.assertRaisesRegex(frappe.ValidationError, "red deposunu"):
            incoming_direct.make_purchase_receipt(despatch.name)
        warehouse = frappe.db.get_value("Warehouse", {"company": self.company, "is_group": 0})
        name = incoming_direct.make_purchase_receipt(despatch.name, rejected_warehouse=warehouse)
        pr = frappe.get_doc("Purchase Receipt", name)
        self.assertEqual((pr.supplier, pr.docstatus), (supplier, 0))
        self.assertEqual([(row.qty, row.rejected_qty) for row in pr.items], [(3, 0), (1.5, 1)])
        self.assertEqual(frappe.db.get_value(incoming_direct.DESPATCH_DOCTYPE, despatch.name, "purchase_receipt"), name)
