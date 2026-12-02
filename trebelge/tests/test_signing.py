import base64
import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import frappe
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from frappe.tests import IntegrationTestCase
from lxml import etree

from trebelge import signing, xades

GIB_SIGNED = Path(__file__).resolve().parent.parent / "gib" / "samples" / "signed" / "1_TEMEL_FATURA.xml"
TAX_ID = "1234567890"


class SoftwareSigner(signing.Signer):
    """A throw-away key and self-issued certificate standing in for a mali mühür card."""

    def __init__(self, tax_id: str = TAX_ID):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name(
            [x509.NameAttribute(NameOID.COMMON_NAME, "Deneme A.Ş."), x509.NameAttribute(NameOID.SERIAL_NUMBER, tax_id)]
        )
        now = datetime.now(UTC)
        self.der = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Deneme Sertifika Hizmet Sağlayıcısı")]))
            .public_key(self.key.public_key())
            .serial_number(4242)
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=30))
            .sign(self.key, hashes.SHA256())
            .public_bytes(serialization.Encoding.DER)
        )

    def certificate(self) -> bytes:
        return self.der

    def sign(self, data: bytes) -> bytes:
        return self.key.sign(data, padding.PKCS1v15(), hashes.SHA256())


def _document() -> bytes:
    return signing.TEST_DOCUMENT.format(tax_id=TAX_ID).encode()


class TestXades(IntegrationTestCase):
    def test_signed_document_verifies_and_names_the_signer(self):
        signed = xades.sign(_document(), SoftwareSigner())
        details = xades.verify(signed)
        self.assertEqual((details["tax_id"], details["serial_number"]), (TAX_ID, "4242"))

    def test_signature_has_gibs_shape(self):
        root = etree.fromstring(xades.sign(_document(), SoftwareSigner()))
        signature = root.find(f".//{{{xades.DS}}}Signature")
        self.assertEqual(signature.getparent().tag, f"{{{xades.EXT}}}ExtensionContent")
        self.assertEqual(signature.get("Id"), "Signature_IMZATESTI")  # what cac:Signature points at
        self.assertEqual(
            [m.get("Algorithm") for m in signature.iter(f"{{{xades.DS}}}CanonicalizationMethod", f"{{{xades.DS}}}SignatureMethod")],
            [xades.C14N_WITH_COMMENTS, xades.RSA_SHA256],
        )
        self.assertEqual(root.findtext(f".//{{{xades.XADES}}}ClaimedRole"), "Tedarikçi")
        self.assertIsNotNone(root.find(f".//{{{xades.XADES}}}SigningTime"))

    def test_any_change_after_signing_is_detected(self):
        signed = xades.sign(_document(), SoftwareSigner())
        with self.assertRaises(xades.SignatureError):
            xades.verify(signed.replace(b"IMZATESTI</cbc:ID>", b"IMZATESTJ</cbc:ID>"))
        with self.assertRaises(xades.SignatureError):
            xades.verify(signed.replace("Tedarikçi".encode(), "Alıcı".encode()))

    def test_a_signed_document_is_not_signed_again(self):
        signed = xades.sign(_document(), SoftwareSigner())
        with self.assertRaises(xades.SignatureError):
            xades.sign(signed, SoftwareSigner())

    def test_canonicalization_matches_gibs_signed_sample(self):
        """GİB's own signed invoice: our C14N gives its SignedProperties digest, and its
        signature value verifies over our C14N of its SignedInfo."""
        root = etree.parse(str(GIB_SIGNED)).getroot()
        info = root.find(f".//{{{xades.DS}}}SignedInfo")
        reference = info.find(f"{{{xades.DS}}}Reference[@URI='#SignedProperties']")
        properties = root.xpath("//*[@Id='SignedProperties']")[0]
        self.assertEqual(
            base64.b64encode(hashlib.sha256(xades._c14n(properties)).digest()).decode(),
            reference.findtext(f"{{{xades.DS}}}DigestValue"),
        )
        der = base64.b64decode("".join(root.findtext(f".//{{{xades.DS}}}X509Certificate").split()))
        x509.load_der_x509_certificate(der).public_key().verify(
            base64.b64decode("".join(root.findtext(f".//{{{xades.DS}}}SignatureValue").split())),
            xades._c14n(info),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )


class TestPkcs11Signer(IntegrationTestCase):
    def test_signs_with_the_key_that_has_a_certificate(self):
        import PyKCS11

        session = MagicMock()
        session.findObjects.side_effect = lambda template: ["key"] if (PyKCS11.CKA_CLASS, PyKCS11.CKO_PRIVATE_KEY) in template else ["cert"]
        session.getAttributeValue.side_effect = lambda obj, attrs: [[1, 2]] if obj == "key" else [[0x30, 0x01]]
        session.sign.return_value = [7, 8, 9]
        lib = MagicMock()
        lib.getSlotList.return_value = [3]
        with patch.object(PyKCS11, "PyKCS11Lib", return_value=lib):
            lib.openSession.return_value = session
            with signing.Pkcs11Signer("/usr/lib/libdeneme.so", "1234") as signer:
                self.assertEqual(signer.certificate(), bytes([0x30, 0x01]))
                self.assertEqual(signer.sign(b"veri"), bytes([7, 8, 9]))
        session.login.assert_called_once_with("1234")
        self.assertEqual(session.sign.call_args.args[2].to_native().mechanism, PyKCS11.CKM_SHA256_RSA_PKCS)
        session.logout.assert_called_once()
        session.closeSession.assert_called_once()

    def test_no_card_is_refused(self):
        import PyKCS11

        lib = MagicMock()
        lib.getSlotList.return_value = []
        with patch.object(PyKCS11, "PyKCS11Lib", return_value=lib):
            with self.assertRaises(frappe.ValidationError):
                with signing.Pkcs11Signer("/usr/lib/libdeneme.so", "1234"):
                    pass


class TestServerSignatureSettings(IntegrationTestCase):
    def setUp(self):
        self.company = frappe.db.get_value("Company", {}, "name")
        frappe.db.set_value("Company", self.company, "tax_id", TAX_ID)
        self.settings = frappe.db.get_value(signing.SETTINGS_DOCTYPE, {"company": self.company}) or frappe.get_doc(
            {"doctype": signing.SETTINGS_DOCTYPE, "company": self.company}
        ).insert().name

    def test_library_path_is_required(self):
        doc = frappe.get_doc(signing.SETTINGS_DOCTYPE, self.settings)
        doc.update({"server_signing": 1, "pkcs11_library": ""})
        with self.assertRaises(frappe.ValidationError):
            signing.validate_signing(doc)

    def test_try_button_signs_verifies_and_compares_the_tax_number(self):
        frappe.db.set_value(signing.SETTINGS_DOCTYPE, self.settings, {"server_signing": 1, "pkcs11_library": "/x.so"})
        with patch.object(signing, "server_signer", return_value=SoftwareSigner()):
            self.assertTrue(signing.test_server_signature(self.settings)["matches_company"])
        with patch.object(signing, "server_signer", return_value=SoftwareSigner(tax_id="9999999999")):
            self.assertFalse(signing.test_server_signature(self.settings)["matches_company"])
