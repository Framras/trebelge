# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import base64
import hashlib
import io
import zipfile
from unittest.mock import patch

import frappe
from lxml import etree

from trebelge import direct, postbox, zarf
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
