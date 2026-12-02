# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import hashlib
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import frappe
from asn1crypto import algos, cms, core, tsp
from asn1crypto import x509 as asn1_x509
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from frappe.utils import add_days, getdate
from lxml import etree

from trebelge import certificates, direct, earsiv_report, timestamp, xades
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


class TestEArşivRaporu(test_direct.EArşivCase):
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

    def test_past_days_are_reported_once_against_gibs_schema(self):
        si, record = self._issued()
        earsiv_report.prepare_reports()  # the invoice's day is not over yet
        self.assertFalse(frappe.db.get_value(direct.RECORD, record.name, "earsiv_report"))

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
        self.assertEqual(frappe.db.count(earsiv_report.REPORT, {"company": self.company}), 1)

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
