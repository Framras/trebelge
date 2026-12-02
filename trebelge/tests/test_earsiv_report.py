# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import base64
import hashlib
import io
import zipfile
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import frappe
import requests
from asn1crypto import algos, cms, core, tsp
from asn1crypto import x509 as asn1_x509
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from frappe.utils import add_days, getdate
from lxml import etree

from trebelge import certificates, direct, earsiv_report, timestamp, wsse, xades
from trebelge.tests import test_direct
from trebelge.tests.test_signing import SoftwareSigner

E = f"{{{earsiv_report.EARSIV}}}"


class TimestampService:
    """A stand-in RFC 3161 service: answers a TimeStampReq with a token signed by its own key.
    ``nonce`` / ``imprint`` replace those values in the token, to make a wrong answer."""

    def __init__(self, status: str = "granted", nonce: int | None = None, imprint: bytes | None = None):
        self.status, self.nonce, self.imprint = status, nonce, imprint
        self.requests: list[bytes] = []
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Deneme Zaman Damgası")])
        now = datetime.now(UTC)
        self.certificate = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(self.key.public_key())
            .serial_number(77)
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=30))
            .sign(self.key, hashes.SHA256())
        )

    def __call__(self, url, data, headers, auth, timeout):
        self.requests.append(data)
        request = tsp.TimeStampReq.load(data)
        if self.status != "granted":
            # A refusal carries no token; asn1crypto will not build one without it, so by hand.
            status = tsp.PKIStatusInfo({"status": self.status}).dump()
            return MagicMock(status_code=200, content=bytes([0x30, len(status)]) + status)
        imprint = request["message_imprint"]
        info = tsp.TSTInfo(
            {
                "version": "v1",
                "policy": "1.2.3.4",
                "message_imprint": {
                    "hash_algorithm": {"algorithm": "sha256"},
                    "hashed_message": self.imprint or imprint["hashed_message"].native,
                },
                "serial_number": 1,
                "gen_time": datetime.now(UTC),
                "nonce": self.nonce if self.nonce is not None else request["nonce"].native,
            }
        )
        attributes = cms.CMSAttributes(
            [
                {"type": "content_type", "values": ["tst_info"]},
                {"type": "message_digest", "values": [hashlib.sha256(info.dump()).digest()]},
            ]
        )
        certificate = asn1_x509.Certificate.load(self.certificate.public_bytes(serialization.Encoding.DER))
        signer = cms.SignerInfo(
            {
                "version": "v1",
                "sid": cms.SignerIdentifier(
                    {"issuer_and_serial_number": {"issuer": certificate.issuer, "serial_number": certificate.serial_number}}
                ),
                "digest_algorithm": {"algorithm": "sha256"},
                "signed_attrs": attributes,
                "signature_algorithm": algos.SignedDigestAlgorithm({"algorithm": "rsassa_pkcs1v15"}),
                "signature": self.key.sign(attributes.dump(), padding.PKCS1v15(), hashes.SHA256()),
            }
        )
        token = cms.ContentInfo(
            {
                "content_type": "signed_data",
                "content": {
                    "version": "v3",
                    "digest_algorithms": [{"algorithm": "sha256"}],
                    "encap_content_info": {"content_type": "tst_info", "content": core.ParsableOctetString(info.dump())},
                    "certificates": [certificate],
                    "signer_infos": [signer],
                },
            }
        )
        response = tsp.TimeStampResp({"status": {"status": "granted"}, "time_stamp_token": token})
        return MagicMock(status_code=200, content=response.dump())


class CertificateAuthority:
    """A stand-in certificate service provider: a root, a mali mühür it issues (with the usual
    caIssuers and CRL addresses) and the root's CRL, served by ``get`` as requests.get would."""

    ROOT_URL, CRL_URL = "http://depo.deneme.test/kok.crt", "http://depo.deneme.test/kok.crl"

    def __init__(self, revoked: bool = False):
        now = datetime.now(UTC)
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Deneme Kök Sertifika")])
        self.root = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(self.key.public_key())
            .serial_number(1)
            .not_valid_before(now - timedelta(days=10))
            .not_valid_after(now + timedelta(days=365))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(self.key, hashes.SHA256())
        )
        self.signer = SoftwareSigner()
        self.signer.der = (
            x509.CertificateBuilder()
            .subject_name(x509.load_der_x509_certificate(self.signer.der).subject)
            .issuer_name(name)
            .public_key(self.signer.key.public_key())
            .serial_number(4242)
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=30))
            .add_extension(
                x509.AuthorityInformationAccess(
                    [x509.AccessDescription(x509.oid.AuthorityInformationAccessOID.CA_ISSUERS, x509.UniformResourceIdentifier(self.ROOT_URL))]
                ),
                critical=False,
            )
            .add_extension(
                x509.CRLDistributionPoints(
                    [x509.DistributionPoint([x509.UniformResourceIdentifier(self.CRL_URL)], None, None, None)]
                ),
                critical=False,
            )
            .sign(self.key, hashes.SHA256())
            .public_bytes(serialization.Encoding.DER)
        )
        crl = (
            x509.CertificateRevocationListBuilder()
            .issuer_name(name)
            .last_update(now - timedelta(hours=1))
            .next_update(now + timedelta(days=1))
            .add_extension(x509.CRLNumber(7), critical=False)
        )
        if revoked:
            crl = crl.add_revoked_certificate(
                x509.RevokedCertificateBuilder().serial_number(4242).revocation_date(now - timedelta(hours=2)).build()
            )
        self.crl = crl.sign(self.key, hashes.SHA256()).public_bytes(serialization.Encoding.DER)
        self.fetched: list[str] = []

    def get(self, url, timeout):
        self.fetched.append(url)
        body = {self.ROOT_URL: self.root.public_bytes(serialization.Encoding.DER), self.CRL_URL: self.crl}[url]
        return MagicMock(content=body)


class ReportCase(test_direct.EArşivCase):
    """Shared by the report test classes, with no tests of its own (see EIrsaliyeCase)."""

    def setUp(self):
        super().setUp()
        self.service = TimestampService()
        self.authority = CertificateAuthority()
        for target, value in (
            ("trebelge.timestamp.requests.post", self.service),
            ("trebelge.signing.server_signer", MagicMock(return_value=self.authority.signer)),
            ("trebelge.certificates.requests.get", self.authority.get),
        ):
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _issued(self):
        si = self._invoice()
        si.submit()
        record, _mail = self._issue(si)
        self.assertEqual(record.status, direct.ISSUED, record.error)
        return si, record

    def _reported(self, si):
        with patch("trebelge.earsiv_report.nowdate", return_value=str(add_days(si.posting_date, 1))):
            earsiv_report.prepare_reports()


class TestEArşivRaporu(ReportCase):
    def test_past_days_are_reported_once_against_gibs_schema(self):
        si, record = self._issued()
        earsiv_report.prepare_reports()  # the invoice's day is not over yet
        self.assertFalse(frappe.db.get_value(direct.RECORD, record.name, "earsiv_report"))

        before = frappe.db.count(earsiv_report.REPORT, {"company": self.company})
        with patch("trebelge.earsiv_report.nowdate", return_value=str(add_days(si.posting_date, 1))):
            earsiv_report.prepare_reports()
            earsiv_report.prepare_reports()  # reported once
        name = frappe.db.get_value(direct.RECORD, record.name, "earsiv_report")
        report = frappe.get_doc(earsiv_report.REPORT, name)
        reported = frappe.get_all(direct.RECORD, filters={"earsiv_report": name}, pluck="invoice_number")
        self.assertEqual(
            (report.company, getdate(report.report_date), report.invoice_count, report.status),
            (self.company, getdate(si.posting_date), len(reported), "Hazırlandı"),
        )
        self.assertEqual(frappe.db.count(earsiv_report.REPORT, {"company": self.company}), before + 1)

        file = frappe.get_doc("File", {"attached_to_doctype": earsiv_report.REPORT, "attached_to_name": name})
        xml = file.get_content()
        xml = xml.encode() if isinstance(xml, str) else xml
        self.assertEqual(earsiv_report.validate(xml, signed=True), [])
        # Signed XAdES-A in baslik: the mali mühür, a timestamp over the signature value, the
        # chain and its CRL, and an archive timestamp over all of it.
        self.assertEqual(xades.verify(xml)["tax_id"], "1234567890")
        self.assertTrue(xades.signature_timestamp(xml))
        self.assertTrue(xades.archive_timestamp(xml))
        self.assertEqual(len(self.service.requests), 2)
        root_der = self.authority.root.public_bytes(serialization.Encoding.DER)
        values = [v.text for v in etree.fromstring(xml).iter(f"{{{xades.XADES}}}EncapsulatedX509Certificate")]
        self.assertEqual(values, [xades._b64(self.authority.signer.der), xades._b64(root_der)])
        self.assertEqual(
            [v.text for v in etree.fromstring(xml).iter(f"{{{xades.XADES}}}EncapsulatedCRLValue")], [xades._b64(self.authority.crl)]
        )
        # Any change to the archived signature breaks the archive timestamp.
        tampered = xml.replace(b"<xades:Number>7</xades:Number>", b"<xades:Number>8</xades:Number>")
        self.assertNotEqual(tampered, xml)
        with self.assertRaisesRegex(xades.SignatureError, "Arşiv zaman damgası"):
            xades.archive_timestamp(tampered)
        root = etree.fromstring(xml)
        self.assertEqual(root.find(f"{E}baslik/{{{xades.DS}}}Signature").get("Id"), f"Signature_{report.report_id}")
        self.assertEqual(root.findtext(f"{E}baslik/{E}raporNo"), report.report_id)
        self.assertEqual(root.findtext(f"{E}baslik/{E}mukellef/{E}vkn"), frappe.db.get_value("Company", self.company, "tax_id"))
        self.assertEqual(sorted(e.findtext(f"{E}faturaNo") for e in root.findall(f"{E}fatura")), sorted(reported))
        [entry] = [e for e in root.findall(f"{E}fatura") if e.findtext(f"{E}faturaNo") == record.invoice_number]
        signed = direct._kept(record, f"{record.invoice_number}.xml")
        self.assertEqual(entry.findtext(f"{E}faturaNo"), record.invoice_number)
        self.assertEqual(entry.findtext(f"{E}faturaUUID"), record.ettn)
        self.assertEqual(entry.findtext(f"{E}ozetDeger"), __import__("hashlib").sha256(signed).hexdigest())
        self.assertEqual(entry.findtext(f"{E}odenecekTutar"), f"{si.rounded_total or si.grand_total:.2f}")

    def _entries(self, report: str, tag: str, number: str) -> list:
        file = frappe.get_doc("File", {"attached_to_doctype": earsiv_report.REPORT, "attached_to_name": report})
        xml = file.get_content()
        xml = xml.encode() if isinstance(xml, str) else xml
        self.assertEqual(earsiv_report.validate(xml, signed=True), [])
        return [e for e in etree.fromstring(xml).findall(f"{E}{tag}") if e.findtext(f"{E}faturaNo") == number]

    def test_invoice_cancelled_the_day_it_is_issued_is_reported_issued_and_cancelled(self):
        si, record = self._issued()
        si.reload()
        si.cancel()
        self.assertEqual(getdate(frappe.db.get_value(direct.RECORD, record.name, "cancelled_on")), getdate())
        with patch("trebelge.earsiv_report.nowdate", return_value=str(add_days(getdate(), 1))):
            earsiv_report.prepare_reports()
        report, cancelled_in = frappe.db.get_value(direct.RECORD, record.name, ["earsiv_report", "cancellation_report"])
        self.assertEqual(report, cancelled_in)
        [issued] = self._entries(report, "fatura", record.invoice_number)
        [cancelled] = self._entries(report, "faturaIptal", record.invoice_number)
        self.assertEqual(
            [(c.tag, c.text) for c in cancelled],
            [(f"{E}faturaNo", record.invoice_number), (f"{E}iptalTarihi", getdate().isoformat()), (f"{E}toplamTutar", issued.findtext(f"{E}toplamTutar"))],
        )
        self.assertGreaterEqual(frappe.db.get_value(earsiv_report.REPORT, report, "cancelled_count"), 1)

    def test_later_cancellation_goes_into_the_report_of_its_day(self):
        si, record = self._issued()
        later = add_days(getdate(), 2)
        self._reported(si)
        report = frappe.db.get_value(direct.RECORD, record.name, "earsiv_report")
        self.assertEqual(self._entries(report, "faturaIptal", record.invoice_number), [])
        with patch("trebelge.earsiv_report.nowdate", return_value=str(later)):
            si.reload()
            si.cancel()
            earsiv_report.prepare_reports()  # the cancellation's day is not over yet
        self.assertFalse(frappe.db.get_value(direct.RECORD, record.name, "cancellation_report"))
        with patch("trebelge.earsiv_report.nowdate", return_value=str(add_days(later, 1))):
            earsiv_report.prepare_reports()
            earsiv_report.prepare_reports()  # reported once
        cancelled_in = frappe.db.get_value(direct.RECORD, record.name, "cancellation_report")
        self.assertEqual(frappe.db.get_value(earsiv_report.REPORT, cancelled_in, "report_date"), later)
        self.assertEqual(self._entries(cancelled_in, "fatura", record.invoice_number), [])
        [cancelled] = self._entries(cancelled_in, "faturaIptal", record.invoice_number)
        self.assertEqual(cancelled.findtext(f"{E}iptalTarihi"), later.isoformat())
        self.assertEqual(frappe.db.get_value(direct.RECORD, record.name, "earsiv_report"), report)

        # GİB refuses that report: the cancellation goes into the next one.
        earsiv_report._failed(frappe.get_doc(earsiv_report.REPORT, cancelled_in), 157, "XML validasyon hatası")
        self.assertFalse(frappe.db.get_value(direct.RECORD, record.name, "cancellation_report"))
        self.assertEqual(frappe.db.get_value(direct.RECORD, record.name, "earsiv_report"), report)

    def test_unissued_invoice_has_no_cancellation_to_report(self):
        si = self._invoice()
        si.submit()
        with patch("frappe.enqueue"):
            record = direct.send_sales_invoice(si.name)  # queued, not yet issued
        si.reload()
        si.cancel()
        self.assertFalse(frappe.db.get_value(direct.RECORD, record, "cancelled_on"))

    def test_invoice_url_serves_the_signed_xml_to_its_key_only(self):
        _si, record = self._issued()
        url = earsiv_report.invoice_url(record.ettn)
        self.assertLessEqual(len(url), 255)
        key = url.rsplit("key=", 1)[1]
        response = earsiv_report.invoice(record.ettn, key)
        self.assertEqual((response.status_code, response.data), (200, direct._kept(record, f"{record.invoice_number}.xml")))
        self.assertEqual(earsiv_report.invoice(record.ettn, "0" * 32).status_code, 404)
        self.assertEqual(earsiv_report.invoice("x", key).status_code, 404)

    def test_gibs_schematron_runs(self):
        empty = earsiv_report.build(self.company, "229ABF7D-16EF-498A-8FCE-0CAC221459CC", getdate(), [])
        self.assertTrue(any("faturaIptal" in problem for problem in earsiv_report.validate(empty)))

    def test_revoked_or_unchained_mali_muhur_signs_no_report(self):
        _si, record = self._issued()
        revoked = CertificateAuthority(revoked=True)
        with (
            patch("trebelge.signing.server_signer", return_value=revoked.signer),
            patch("trebelge.certificates.requests.get", revoked.get),
            self.assertRaisesRegex(certificates.ValidationDataError, "iptal edilmiş"),
        ):
            earsiv_report.prepare(self.company, getdate(), [record.name])
        stranger = CertificateAuthority()  # serves a root that did not issue our mühür
        with (
            patch("trebelge.certificates.requests.get", stranger.get),
            self.assertRaisesRegex(certificates.ValidationDataError, "veren kuruluşun"),
        ):
            earsiv_report.prepare(self.company, getdate(), [record.name])
        self.assertEqual(self.service.requests, [])

    def test_report_signed_by_another_taxpayer_is_refused(self):
        _si, record = self._issued()
        with (
            patch("trebelge.signing.server_signer", return_value=SoftwareSigner(tax_id="9876543210")),
            self.assertRaisesRegex(frappe.ValidationError, "9876543210"),
        ):
            earsiv_report.prepare(self.company, getdate(), [record.name])
        self.assertEqual(self.service.requests, [])


class GibEArsivService:
    """A stand-in for GİB's e-Arşiv web service, called as requests.post would be: it keeps the
    requests and answers ``sendDocumentFile`` with ``sent`` (a return text or a fault code) and
    each ``getBatchStatus`` with the next of ``statuses``."""

    def __init__(self, sent: str | int = "000", statuses=(30,)):
        self.sent, self.statuses, self.requests = sent, list(statuses), []

    def __call__(self, url, data, headers, timeout):
        self.requests.append((url, headers, data))
        action = headers["Content-Type"].split('action="', 1)[1].rstrip('"')
        if action == "urn:SendDocumentFile":
            answer = self.sent
            body = f"<ea:sendDocumentFileResponse><return>{answer}</return></ea:sendDocumentFileResponse>"
        else:
            answer = self.statuses.pop(0)
            body = (
                f"<ea:getBatchStatusResponse><return><durumAciklama>Durum {answer}</durumAciklama>"
                f"<durumKodu>{answer}</durumKodu></return></ea:getBatchStatusResponse>"
            )
        if isinstance(answer, int) and action == "urn:SendDocumentFile":
            body = (
                "<soap:Fault><soap:Code><soap:Value>soap:Receiver</soap:Value></soap:Code>"
                f"<soap:Reason><soap:Text>Hata</soap:Text></soap:Reason><soap:Detail><ea:EArsivFault>"
                f"<code>{answer}</code><message>Hata {answer}</message></ea:EArsivFault></soap:Detail></soap:Fault>"
            )
        content = f'<soap:Envelope xmlns:soap="{wsse.SOAP}" xmlns:ea="{earsiv_report.WS}"><soap:Body>{body}</soap:Body></soap:Envelope>'
        return MagicMock(content=content.encode(), status_code=500 if "Fault" in body else 200)


class TestEArşivRaporuGönderimi(ReportCase):
    def setUp(self):
        super().setUp()
        self.si, self.record = self._issued()
        self._reported(self.si)
        self.report = frappe.db.get_value(direct.RECORD, self.record.name, "earsiv_report")
        # Reports of earlier tests in the class (rolled back per class) are not this test's.
        frappe.db.set_value(earsiv_report.REPORT, {"name": ["!=", self.report]}, "status", "Tamamlandı")

    def _run(self, service):
        with patch("trebelge.earsiv_report.requests.post", service):
            earsiv_report.send_reports()
        return frappe.get_doc(earsiv_report.REPORT, self.report)

    def _verified(self, data: bytes):
        """The Body content of a request whose WS-Security signature (Timestamp and Body, by the
        mali mühür in the BinarySecurityToken it references) verifies."""
        root = etree.fromstring(data)
        signature = root.find(f".//{{{wsse.DS}}}Signature")
        token = root.find(f".//{{{wsse.WSSE}}}BinarySecurityToken")
        self.assertEqual(signature.find(f".//{{{wsse.WSSE}}}Reference").get("URI"), f"#{token.get(f'{{{wsse.WSU}}}Id')}")
        ids = {e.get(f"{{{wsse.WSU}}}Id"): e for e in root.iter() if e.get(f"{{{wsse.WSU}}}Id")}
        signed = []
        for reference in signature.iter(f"{{{wsse.DS}}}Reference"):
            target = ids[reference.get("URI")[1:]]
            digest = base64.b64encode(hashlib.sha256(wsse.c14n(target)).digest()).decode()
            self.assertEqual(reference.findtext(f"{{{wsse.DS}}}DigestValue"), digest)
            signed.append(etree.QName(target).localname)
        self.assertEqual(signed, ["Timestamp", "Body"])
        certificate = x509.load_der_x509_certificate(base64.b64decode(token.text))
        self.assertEqual(token.text, base64.b64encode(self.authority.signer.der).decode())
        certificate.public_key().verify(
            base64.b64decode(signature.findtext(f"{{{wsse.DS}}}SignatureValue")),
            wsse.c14n(signature.find(f"{{{wsse.DS}}}SignedInfo")),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
        return root.find(f"{{{wsse.SOAP}}}Body")[0]

    def test_report_is_sent_signed_and_completed(self):
        service = GibEArsivService(statuses=(15, 30))
        report = self._run(service)
        self.assertEqual((report.status, report.environment), ("Gönderildi", "Test"), report.error)
        self.assertTrue(report.sent_at)
        [(url, headers, data)] = service.requests
        self.assertEqual(url, earsiv_report.SERVICE["Test"])
        self.assertIn('action="urn:SendDocumentFile"', headers["Content-Type"])
        request = self._verified(data)
        self.assertEqual(request.findtext("Attachment/fileName"), f"{report.report_id}.zip")
        archive = zipfile.ZipFile(io.BytesIO(base64.b64decode(request.findtext("Attachment/binaryData"))))
        self.assertEqual(archive.namelist(), [f"{report.report_id}.xml"])
        kept = frappe.get_doc("File", {"attached_to_doctype": earsiv_report.REPORT, "attached_to_name": report.name}).get_content()
        self.assertEqual(archive.read(f"{report.report_id}.xml"), kept.encode() if isinstance(kept, str) else kept)

        report = self._run(service)  # 15: işleniyor
        self.assertEqual((report.status, report.status_code), ("Gönderildi", 15))
        self.assertEqual(self._verified(service.requests[-1][2]).findtext("paketId"), report.report_id)
        self.assertEqual(frappe.db.get_value(direct.RECORD, self.record.name, "status"), direct.ISSUED)

        report = self._run(service)  # 30: işlendi
        self.assertEqual((report.status, report.status_code), ("Tamamlandı", 30))
        self.assertEqual(frappe.db.get_value(direct.RECORD, self.record.name, "status"), "Tamamlandı")
        self._run(service)
        self.assertEqual(len(service.requests), 3)

    def test_refused_report_frees_its_invoices_for_the_next_report(self):
        service = GibEArsivService(statuses=(157,))  # XML validasyon hatası
        self._run(service)
        report = self._run(service)
        self.assertEqual((report.status, report.status_code, report.error), ("Hata", 157, "Durum 157"))
        self.assertFalse(frappe.db.get_value(direct.RECORD, self.record.name, "earsiv_report"))
        self._reported(self.si)
        again = frappe.db.get_value(direct.RECORD, self.record.name, "earsiv_report")
        self.assertNotIn(again, (None, report.name))

        self.report = again
        report = self._run(GibEArsivService(sent=1))  # 001: gönderici imza yetkisi yok
        self.assertEqual((report.status, report.status_code), ("Hata", 1))
        self.assertFalse(frappe.db.get_value(direct.RECORD, self.record.name, "earsiv_report"))

    def test_package_gib_already_has_counts_as_sent(self):
        report = self._run(GibEArsivService(sent=4))
        self.assertEqual(report.status, "Gönderildi", report.error)

    def test_sending_that_does_not_reach_gib_is_tried_again(self):
        report = self._run(MagicMock(side_effect=requests.ConnectionError("bağlantı yok")))
        self.assertEqual(report.status, "Hazırlandı")
        self.assertIn("bağlantı yok", report.error)
        self.settings.db_set("direct_environment", "Canlı")
        service = GibEArsivService()
        report = self._run(service)
        self.assertEqual((report.status, service.requests), ("Hazırlandı", []))
        self.assertIn("Canlı", report.error)
        self.settings.db_set("direct_environment", "Test")
        self.assertEqual(self._run(service).status, "Gönderildi")


class TestZamanDamgası(test_direct.EArşivCase):
    def _stamp(self, service, data=b"rapor"):
        with patch("trebelge.timestamp.requests.post", service):
            return timestamp.stamp(self.company, data)

    def test_token_is_checked_against_the_request(self):
        token = cms.ContentInfo.load(self._stamp(TimestampService()))
        info = token["content"]["encap_content_info"]["content"].parsed
        self.assertEqual(info["message_imprint"]["hashed_message"].native, hashlib.sha256(b"rapor").digest())
        for service, message in (
            (TimestampService(status="rejection"), "verilmedi"),
            (TimestampService(nonce=1), "nonce"),
            (TimestampService(imprint=b"x" * 32), "başka bir veriye"),
        ):
            with self.subTest(message), self.assertRaisesRegex(timestamp.TimestampError, message):
                self._stamp(service)

    def test_forged_token_is_refused(self):
        service = TimestampService()
        other = TimestampService()
        service.certificate = other.certificate  # signed with a key the enclosed certificate does not match
        with self.assertRaisesRegex(timestamp.TimestampError, "imzası"):
            self._stamp(service)

    def test_service_must_be_set(self):
        self.settings.db_set("tsa_url", "")
        with self.assertRaisesRegex(timestamp.TimestampError, "Zaman Damgası Servisi"):
            self._stamp(TimestampService())
