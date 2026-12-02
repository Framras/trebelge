# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The signer facade: who holds the company's mali mühür and signs with it.

Signing is separate from the integration method: an özel entegratör signs on its own side, while
GİB Portal and Doğrudan Entegrasyon need the company's own signature (trebelge.xades). A company
may have several signers at once; each one is a ``Signer``:

- **Sunucu imzası (PKCS#11)** — the mali mühür card in a reader on the server, or an HSM; both
  are reached through the device's PKCS#11 library. It signs unattended, so it is the one
  Doğrudan Entegrasyon can use.
- Tarayıcı imzası (the card on the user's PC) follows separately.
"""

from __future__ import annotations

import frappe
from frappe import _

from trebelge.integrators import SETTINGS_DOCTYPE

# A minimal UBL-TR invoice for "Sunucu İmzasını Dene": only what the signature needs.
TEST_DOCUMENT = (
    '<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"'
    ' xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"'
    ' xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"'
    ' xmlns:ext="urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2">'
    "<ext:UBLExtensions><ext:UBLExtension><ext:ExtensionContent/></ext:UBLExtension></ext:UBLExtensions>"
    "<cbc:ID>IMZATESTI</cbc:ID>"
    "<cac:Signature><cbc:ID schemeID=\"VKN_TCKN\">{tax_id}</cbc:ID><cac:DigitalSignatureAttachment>"
    "<cac:ExternalReference><cbc:URI>#Signature_IMZATESTI</cbc:URI></cac:ExternalReference>"
    "</cac:DigitalSignatureAttachment></cac:Signature></Invoice>"
)


class Signer:
    """A certificate and its private key: ``certificate()`` gives the DER certificate,
    ``sign(data, hash_name)`` the XMLDSig signature value over ``data``: RSA PKCS#1 v1.5, or for
    an EC key the raw r||s of ECDSA (trebelge.xades picks the hash for the key). Use it as a
    context manager so a device session is opened and closed around the signing."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def certificate(self) -> bytes:
        raise NotImplementedError

    def sign(self, data: bytes, hash_name: str = "sha256") -> bytes:
        raise NotImplementedError


class Pkcs11Signer(Signer):
    """A mali mühür card or HSM through its PKCS#11 library (e.g. AKİS: /usr/lib/libakisp11.so).

    Uses python-pkcs11: it starts the library with C_Initialize(NULL), which AKİS accepts (it
    refuses the locking arguments other bindings pass)."""

    def __init__(self, library: str, pin: str, token_label: str | None = None):
        self.library, self.pin, self.token_label = library, pin, (token_label or "").strip() or None
        self.session = None
        self._found = None

    def __enter__(self):
        import pkcs11
        from pkcs11 import exceptions

        try:
            lib = pkcs11.lib(self.library)
        except (exceptions.PKCS11Error, OSError, RuntimeError):
            frappe.throw(_("PKCS#11 kütüphanesi yüklenemedi: {0}").format(self.library), title=_("İmza"))
        tokens = [slot.get_token() for slot in lib.get_slots(token_present=True)]
        if self.token_label:
            tokens = [token for token in tokens if token.label.strip() == self.token_label]
        if not tokens:
            frappe.throw(_("Takılı mali mühür kartı ya da token bulunamadı."), title=_("İmza"))
        try:
            self.session = tokens[0].open(user_pin=self.pin)
        except exceptions.PinLocked:
            frappe.throw(_("Kartın PIN'i kilitlenmiş."), title=_("İmza"))
        except (exceptions.PinIncorrect, exceptions.PinLenRange, exceptions.PinInvalid):
            frappe.throw(_("Kart PIN'i kabul edilmedi."), title=_("İmza"))
        return self

    def __exit__(self, *exc):
        if self.session is not None:
            try:
                self.session.close()
            finally:
                self.session, self._found = None, None
        return False

    def _key_and_certificate(self):
        """The signing key and its certificate (same CKA_ID), found once per session. Each search
        is read to the end before the next starts: a card runs one search at a time."""
        from pkcs11 import Attribute, ObjectClass

        if self._found:
            return self._found
        keys = list(self.session.get_objects({Attribute.CLASS: ObjectClass.PRIVATE_KEY, Attribute.SIGN: True}))
        certificates = list(self.session.get_objects({Attribute.CLASS: ObjectClass.CERTIFICATE}))
        by_id = {bytes(c[Attribute.ID]): bytes(c[Attribute.VALUE]) for c in certificates}
        for key in keys:
            certificate = by_id.get(bytes(key[Attribute.ID]))
            # A card may also hold an encryption certificate; only a signing one will do.
            if certificate and _may_sign(certificate):
                self._found = key, certificate
                return self._found
        frappe.throw(_("Kartta imza anahtarı ile sertifikası bulunamadı."), title=_("İmza"))

    def certificate(self) -> bytes:
        return self._key_and_certificate()[1]

    def sign(self, data: bytes, hash_name: str = "sha256") -> bytes:
        """The hash is computed here and only the raw operation runs on the card (cards such as
        AKİS offer ECDSA and RSA_PKCS without a built-in hash)."""
        import hashlib

        from cryptography import x509
        from cryptography.hazmat.primitives.asymmetric import ec
        from pkcs11 import Mechanism

        key, certificate = self._key_and_certificate()
        digest = hashlib.new(hash_name, data).digest()
        if isinstance(x509.load_der_x509_certificate(certificate).public_key(), ec.EllipticCurvePublicKey):
            return bytes(key.sign(digest, mechanism=Mechanism.ECDSA))  # raw r||s, as XMLDSig wants
        return bytes(key.sign(DIGEST_INFO[hash_name] + digest, mechanism=Mechanism.RSA_PKCS))


# DER prefixes of PKCS#1 DigestInfo, for RSA_PKCS on an already computed hash.
DIGEST_INFO = {
    "sha256": bytes.fromhex("3031300d060960864801650304020105000420"),
    "sha384": bytes.fromhex("3041300d060960864801650304020205000430"),
    "sha512": bytes.fromhex("3051300d060960864801650304020305000440"),
}


def _may_sign(der: bytes) -> bool:
    """Does the certificate's key usage allow signing (digitalSignature or nonRepudiation)?"""
    from cryptography import x509

    try:
        usage = x509.load_der_x509_certificate(der).extensions.get_extension_for_class(x509.KeyUsage).value
    except x509.ExtensionNotFound:
        return True
    return usage.digital_signature or usage.content_commitment


def server_signer(company: str) -> Pkcs11Signer:
    """The company's Sunucu imzası, as set on TR GIB eBelge Company Settings."""
    name = frappe.db.get_value(SETTINGS_DOCTYPE, {"company": company})
    settings = frappe.get_doc(SETTINGS_DOCTYPE, name) if name else None
    if not settings or not settings.server_signing:
        frappe.throw(_("{0} için Sunucu İmzası tanımlı değil.").format(company), title=_("İmza"))
    return Pkcs11Signer(
        settings.pkcs11_library,
        settings.get_password("pkcs11_pin", raise_exception=False) or "",
        settings.pkcs11_token,
    )


def validate_signing(settings) -> None:
    if settings.get("server_signing") and not (settings.get("pkcs11_library") or "").strip():
        frappe.throw(_("Sunucu İmzası için PKCS#11 kütüphanesinin yolunu girin."), title=_("İmza"))


@frappe.whitelist(methods=["POST"])
def test_server_signature(settings: str) -> dict:
    """"Sunucu İmzasını Dene": sign a small test document with the card, verify it, and say
    whose certificate it is and whether it carries the company's tax number."""
    from trebelge import xades

    frappe.has_permission(SETTINGS_DOCTYPE, "write", doc=settings, throw=True)
    company = frappe.db.get_value(SETTINGS_DOCTYPE, settings, "company")
    tax_id = (frappe.db.get_value("Company", company, "tax_id") or "").strip()
    with server_signer(company) as signer:
        signed = xades.sign(TEST_DOCUMENT.format(tax_id=tax_id or "0").encode(), signer)
    try:
        details = xades.verify(signed)
    except xades.SignatureError as e:
        frappe.throw(_("İmza doğrulanamadı: {0}").format(e), title=_("İmza"))
    details["matches_company"] = bool(tax_id) and details.get("tax_id") == tax_id
    return details
