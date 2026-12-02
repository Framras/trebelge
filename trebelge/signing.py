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
    ``sign(data)`` an RSA PKCS#1 v1.5 SHA-256 signature over ``data``. Use it as a context
    manager so a device session is opened and closed around the signing."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def certificate(self) -> bytes:
        raise NotImplementedError

    def sign(self, data: bytes) -> bytes:
        raise NotImplementedError


class Pkcs11Signer(Signer):
    """A mali mühür card or HSM through its PKCS#11 library (e.g. the card maker's driver)."""

    def __init__(self, library: str, pin: str, token_label: str | None = None):
        self.library, self.pin, self.token_label = library, pin, (token_label or "").strip() or None
        self.session = None

    def __enter__(self):
        import PyKCS11

        lib = PyKCS11.PyKCS11Lib()
        try:
            lib.load(self.library)
        except PyKCS11.PyKCS11Error as e:
            frappe.throw(_("PKCS#11 kütüphanesi yüklenemedi: {0}").format(self.library), title=_("İmza"), exc=e.__class__)
        slots = lib.getSlotList(tokenPresent=True)
        if self.token_label:
            slots = [s for s in slots if lib.getTokenInfo(s).label.strip() == self.token_label]
        if not slots:
            frappe.throw(_("Takılı mali mühür kartı ya da token bulunamadı."), title=_("İmza"))
        self._lib = lib  # the session needs the library loaded while it lives
        self.session = lib.openSession(slots[0], PyKCS11.CKF_SERIAL_SESSION)
        try:
            self.session.login(self.pin)
        except PyKCS11.PyKCS11Error:
            self.session.closeSession()
            self.session = None
            frappe.throw(_("Kart PIN'i kabul edilmedi."), title=_("İmza"))
        return self

    def __exit__(self, *exc):
        if self.session is not None:
            try:
                self.session.logout()
            finally:
                self.session.closeSession()
                self.session = None
        return False

    def _key_and_certificate(self):
        import PyKCS11

        keys = self.session.findObjects([(PyKCS11.CKA_CLASS, PyKCS11.CKO_PRIVATE_KEY), (PyKCS11.CKA_SIGN, True)])
        for key in keys:
            key_id = self.session.getAttributeValue(key, [PyKCS11.CKA_ID])[0]
            certificates = self.session.findObjects(
                [(PyKCS11.CKA_CLASS, PyKCS11.CKO_CERTIFICATE), (PyKCS11.CKA_ID, key_id)]
            )
            if certificates:
                return key, bytes(self.session.getAttributeValue(certificates[0], [PyKCS11.CKA_VALUE])[0])
        frappe.throw(_("Kartta imza anahtarı ile sertifikası bulunamadı."), title=_("İmza"))

    def certificate(self) -> bytes:
        return self._key_and_certificate()[1]

    def sign(self, data: bytes) -> bytes:
        import PyKCS11

        key = self._key_and_certificate()[0]
        return bytes(self.session.sign(key, data, PyKCS11.Mechanism(PyKCS11.CKM_SHA256_RSA_PKCS, None)))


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
