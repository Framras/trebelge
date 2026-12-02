# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""GİB's e-signature on a UBL-TR document: an enveloped XAdES-BES ``ds:Signature``.

The shape follows the signed samples in GİB's e-Fatura package (``1_TEMEL_FATURA.xml``):

- inside the first ``ext:UBLExtension/ext:ExtensionContent``, which the writer leaves empty;
- ``Id`` taken from the document's ``cac:Signature/.../cbc:URI`` ("#Signature_…");
- SignedInfo: inclusive C14N with comments, RSA-SHA256; one reference to the whole document
  (enveloped-signature transform) and one to the XAdES SignedProperties, both SHA-256;
- KeyInfo: the RSA public key and the X.509 certificate;
- SignedProperties: signing time, the signing certificate (SHA-256 digest, issuer, serial) and
  the claimed role ("Tedarikçi" for the supplier).

The private key never comes here: a ``Signer`` (trebelge.signing) signs the bytes, so a mali
mühür card, an HSM or the user's own PC can do it.
"""

from __future__ import annotations

import base64
import copy
import hashlib
from datetime import datetime

from lxml import etree

DS = "http://www.w3.org/2000/09/xmldsig#"
XADES = "http://uri.etsi.org/01903/v1.3.2#"
XADES141 = "http://uri.etsi.org/01903/v1.4.1#"
EXT = "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2"
CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
C14N_WITH_COMMENTS = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315#WithComments"
RSA_SHA256 = "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256"
# ECDSA keys (KamuSM's mali mühür "Sürüm 3" certificates are P-384) sign with the hash that
# matches the curve; the XMLDSig signature value is the raw r||s.
ECDSA = {
    "secp256r1": ("http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha256", "sha256"),
    "secp384r1": ("http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha384", "sha384"),
    "secp521r1": ("http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha512", "sha512"),
}
SHA256 = "http://www.w3.org/2001/04/xmlenc#sha256"
ENVELOPED = "http://www.w3.org/2000/09/xmldsig#enveloped-signature"
SIGNED_PROPERTIES_TYPE = "http://uri.etsi.org/01903#SignedProperties"
SUPPLIER_ROLE = "Tedarikçi"


class SignatureError(Exception):
    pass


def sign(xml: bytes, signer, role: str = SUPPLIER_ROLE, signing_time: datetime | None = None) -> bytes:
    """``xml`` with GİB's XAdES-BES signature made by ``signer`` (certificate() + sign(data))."""
    root = etree.fromstring(xml)
    content = root.find(f"{{{EXT}}}UBLExtensions/{{{EXT}}}UBLExtension/{{{EXT}}}ExtensionContent")
    if content is None:
        raise SignatureError("ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent yok.")
    if len(content):
        raise SignatureError("Belge zaten imzalı (ext:ExtensionContent dolu).")
    _sign_into(root, content, _signature_id(root), signer, role, signing_time)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


def sign_timestamped(xml: bytes, container: str, signature_id: str, signer, stamp, signing_time: datetime | None = None) -> bytes:
    """``xml`` with an enveloped XAdES-T signature (XAdES-BES plus a SignatureTimeStamp) at the
    end of the element at the XPath ``container``. ``stamp(data)`` returns the DER RFC 3161 token
    over SHA-256 of ``data``: here the canonical ds:SignatureValue (ETSI TS 101 903 §7.3)."""
    root = etree.fromstring(xml)
    [content] = root.xpath(container, namespaces=root.nsmap | {"ds": DS})
    signature = _sign_into(root, content, signature_id, signer, None, signing_time)
    value = signature.find(_ds("SignatureValue"))
    value.set("Id", f"SignatureValue_{signature_id}")
    qualifying = signature.find(f"{_ds('Object')}/{_xades('QualifyingProperties')}")
    unsigned = etree.SubElement(etree.SubElement(qualifying, _xades("UnsignedProperties")), _xades("UnsignedSignatureProperties"))
    timestamp = etree.SubElement(unsigned, _xades("SignatureTimeStamp"), Id=f"SignatureTimeStamp_{signature_id}")
    etree.SubElement(timestamp, _ds("CanonicalizationMethod"), Algorithm=C14N_WITH_COMMENTS)
    etree.SubElement(timestamp, _xades("EncapsulatedTimeStamp")).text = _b64(stamp(_c14n(value)))
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


def signature_timestamp(xml: bytes) -> bytes:
    """The DER token of a signature's SignatureTimeStamp, once it is checked to cover the
    signature value."""
    from asn1crypto import cms

    root = etree.fromstring(xml)
    signature = root.find(f".//{_ds('Signature')}")
    encapsulated = signature.findtext(f".//{_xades('SignatureTimeStamp')}/{_xades('EncapsulatedTimeStamp')}")
    if not encapsulated:
        raise SignatureError("Zaman damgası yok.")
    token = base64.b64decode("".join(encapsulated.split()))
    info = cms.ContentInfo.load(token)["content"]["encap_content_info"]["content"].parsed
    imprint = info["message_imprint"]["hashed_message"].native
    if imprint != hashlib.sha256(_c14n(signature.find(_ds("SignatureValue")))).digest():
        raise SignatureError("Zaman damgası imza değerine ait değil.")
    return token


def archive(xml: bytes, chain: list[bytes], crls: list[bytes], stamp) -> bytes:
    """Turn the XAdES-T signature in ``xml`` into XAdES-A (ETSI TS 101 903 v1.4.1): references to
    and values of the signing certificate's ``chain`` (its issuers up to the root) and ``crls``,
    then an ArchiveTimeStamp over the whole signature (``stamp(data)`` as in sign_timestamped)."""
    from cryptography import x509

    root = etree.fromstring(xml)
    signature = root.find(f".//{_ds('Signature')}")
    signature_id = signature.get("Id")
    unsigned = signature.find(f".//{_xades('UnsignedSignatureProperties')}")
    if unsigned is None or unsigned.find(_xades("SignatureTimeStamp")) is None:
        raise SignatureError("İmzada zaman damgası yok (XAdES-T değil).")
    if unsigned.find(f"{{{XADES141}}}ArchiveTimeStamp") is not None:
        raise SignatureError("İmza zaten arşiv imzası (XAdES-A).")

    refs = etree.SubElement(
        etree.SubElement(unsigned, _xades("CompleteCertificateRefs"), Id=f"CompleteCertificateRefs_{signature_id}"),
        _xades("CertRefs"),
    )
    for der in chain:
        certificate = x509.load_der_x509_certificate(der)
        cert = etree.SubElement(refs, _xades("Cert"))
        _digest(etree.SubElement(cert, _xades("CertDigest")), der)
        issuer_serial = etree.SubElement(cert, _xades("IssuerSerial"))
        etree.SubElement(issuer_serial, _ds("X509IssuerName")).text = certificate.issuer.rfc4514_string()
        etree.SubElement(issuer_serial, _ds("X509SerialNumber")).text = str(certificate.serial_number)

    crl_refs = etree.SubElement(
        etree.SubElement(unsigned, _xades("CompleteRevocationRefs"), Id=f"CompleteRevocationRefs_{signature_id}"),
        _xades("CRLRefs"),
    )
    for der in crls:
        crl = x509.load_der_x509_crl(der)
        ref = etree.SubElement(crl_refs, _xades("CRLRef"))
        _digest(etree.SubElement(ref, _xades("DigestAlgAndValue")), der)
        identifier = etree.SubElement(ref, _xades("CRLIdentifier"))
        etree.SubElement(identifier, _xades("Issuer")).text = crl.issuer.rfc4514_string()
        etree.SubElement(identifier, _xades("IssueTime")).text = crl.last_update_utc.isoformat()
        try:
            number = crl.extensions.get_extension_for_class(x509.CRLNumber).value.crl_number
            etree.SubElement(identifier, _xades("Number")).text = str(number)
        except x509.ExtensionNotFound:
            pass

    values = etree.SubElement(unsigned, _xades("CertificateValues"), Id=f"CertificateValues_{signature_id}")
    signing = base64.b64decode("".join(signature.findtext(f"{_ds('KeyInfo')}/{_ds('X509Data')}/{_ds('X509Certificate')}").split()))
    for der in [signing, *chain]:
        etree.SubElement(values, _xades("EncapsulatedX509Certificate")).text = _b64(der)
    revocations = etree.SubElement(
        etree.SubElement(unsigned, _xades("RevocationValues"), Id=f"RevocationValues_{signature_id}"), _xades("CRLValues")
    )
    for der in crls:
        etree.SubElement(revocations, _xades("EncapsulatedCRLValue")).text = _b64(der)

    data = _archive_input(root, signature)
    timestamp = etree.SubElement(
        unsigned, f"{{{XADES141}}}ArchiveTimeStamp", Id=f"ArchiveTimeStamp_{signature_id}", nsmap={"xades141": XADES141}
    )
    etree.SubElement(timestamp, _ds("CanonicalizationMethod"), Algorithm=C14N_WITH_COMMENTS)
    etree.SubElement(timestamp, _xades("EncapsulatedTimeStamp")).text = _b64(stamp(data))
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


def archive_timestamp(xml: bytes) -> bytes:
    """The DER token of a signature's ArchiveTimeStamp, once it is checked to cover the signature
    as it stands."""
    from asn1crypto import cms

    root = etree.fromstring(xml)
    signature = root.find(f".//{_ds('Signature')}")
    timestamp = signature.find(f".//{{{XADES141}}}ArchiveTimeStamp")
    if timestamp is None:
        raise SignatureError("Arşiv zaman damgası yok.")
    token = base64.b64decode("".join(timestamp.findtext(_xades("EncapsulatedTimeStamp")).split()))
    info = cms.ContentInfo.load(token)["content"]["encap_content_info"]["content"].parsed
    if info["message_imprint"]["hashed_message"].native != hashlib.sha256(_archive_input(root, signature, timestamp)).digest():
        raise SignatureError("Arşiv zaman damgası imzaya ait değil.")
    return token


def _archive_input(root, signature, until=None) -> bytes:
    """What an ArchiveTimeStamp covers (TS 101 903 v1.4.1 §8.2.1): each signed reference's data,
    SignedInfo, SignatureValue and KeyInfo, the unsigned signature properties before it, and any
    other ds:Object, canonicalized and concatenated."""
    parts = []
    for reference in signature.findall(f"{_ds('SignedInfo')}/{_ds('Reference')}"):
        uri = reference.get("URI")
        parts.append(_without_signature(root) if uri == "" else _c14n(root.xpath("//*[@Id=$id]", id=uri.lstrip("#"))[0]))
    for tag in ("SignedInfo", "SignatureValue", "KeyInfo"):
        node = signature.find(_ds(tag))
        if node is not None:
            parts.append(_c14n(node))
    for prop in signature.find(f".//{_xades('UnsignedSignatureProperties')}"):
        if prop is until:
            break
        parts.append(_c14n(prop))
    for obj in signature.findall(_ds("Object")):
        if obj.find(_xades("QualifyingProperties")) is None:
            parts.append(_c14n(obj))
    return b"".join(parts)


def _digest(parent, der: bytes) -> None:
    etree.SubElement(parent, _ds("DigestMethod"), Algorithm=SHA256)
    etree.SubElement(parent, _ds("DigestValue")).text = _b64(hashlib.sha256(der).digest())


def _sign_into(root, content, signature_id: str, signer, role: str | None, signing_time: datetime | None):
    """Append the enveloped XAdES-BES ``ds:Signature`` over the document to ``content``."""
    from cryptography import x509

    der = signer.certificate()
    certificate = x509.load_der_x509_certificate(der)
    method, hash_name = signature_method(certificate)
    properties_id = f"SignedProperties_{signature_id}"

    signature = etree.SubElement(content, _ds("Signature"), Id=signature_id, nsmap={"ds": DS, "xades": XADES})
    info = etree.SubElement(signature, _ds("SignedInfo"))
    etree.SubElement(info, _ds("CanonicalizationMethod"), Algorithm=C14N_WITH_COMMENTS)
    etree.SubElement(info, _ds("SignatureMethod"), Algorithm=method)
    document_reference = etree.SubElement(info, _ds("Reference"), URI="")
    etree.SubElement(etree.SubElement(document_reference, _ds("Transforms")), _ds("Transform"), Algorithm=ENVELOPED)
    etree.SubElement(document_reference, _ds("DigestMethod"), Algorithm=SHA256)
    document_digest = etree.SubElement(document_reference, _ds("DigestValue"))
    properties_reference = etree.SubElement(
        info, _ds("Reference"), Id=f"SignedPropertiesReference_{signature_id}", Type=SIGNED_PROPERTIES_TYPE, URI=f"#{properties_id}"
    )
    etree.SubElement(properties_reference, _ds("DigestMethod"), Algorithm=SHA256)
    properties_digest = etree.SubElement(properties_reference, _ds("DigestValue"))
    value = etree.SubElement(signature, _ds("SignatureValue"))

    key_info = etree.SubElement(signature, _ds("KeyInfo"))
    if method == RSA_SHA256:
        # As in GİB's samples; an EC key is given by its certificate alone.
        public = certificate.public_key().public_numbers()
        rsa = etree.SubElement(etree.SubElement(key_info, _ds("KeyValue")), _ds("RSAKeyValue"))
        etree.SubElement(rsa, _ds("Modulus")).text = _b64(_int_bytes(public.n))
        etree.SubElement(rsa, _ds("Exponent")).text = _b64(_int_bytes(public.e))
    x509_data = etree.SubElement(key_info, _ds("X509Data"))
    etree.SubElement(x509_data, _ds("X509SubjectName")).text = certificate.subject.rfc4514_string()
    etree.SubElement(x509_data, _ds("X509Certificate")).text = _b64(der)

    qualifying = etree.SubElement(
        etree.SubElement(signature, _ds("Object")), _xades("QualifyingProperties"), Target=f"#{signature_id}"
    )
    properties = etree.SubElement(qualifying, _xades("SignedProperties"), Id=properties_id)
    signature_properties = etree.SubElement(properties, _xades("SignedSignatureProperties"))
    etree.SubElement(signature_properties, _xades("SigningTime")).text = (signing_time or _now()).isoformat(
        timespec="milliseconds"
    )
    cert = etree.SubElement(etree.SubElement(signature_properties, _xades("SigningCertificate")), _xades("Cert"))
    cert_digest = etree.SubElement(cert, _xades("CertDigest"))
    etree.SubElement(cert_digest, _ds("DigestMethod"), Algorithm=SHA256)
    etree.SubElement(cert_digest, _ds("DigestValue")).text = _b64(hashlib.sha256(der).digest())
    issuer_serial = etree.SubElement(cert, _xades("IssuerSerial"))
    etree.SubElement(issuer_serial, _ds("X509IssuerName")).text = certificate.issuer.rfc4514_string()
    etree.SubElement(issuer_serial, _ds("X509SerialNumber")).text = str(certificate.serial_number)
    if role:
        claimed = etree.SubElement(etree.SubElement(signature_properties, _xades("SignerRole")), _xades("ClaimedRoles"))
        etree.SubElement(claimed, _xades("ClaimedRole")).text = role

    document_digest.text = _b64(hashlib.sha256(_without_signature(root)).digest())
    properties_digest.text = _b64(hashlib.sha256(_c14n(properties)).digest())
    value.text = _b64(signer.sign(_c14n(info), hash_name))
    return signature


def verify(xml: bytes) -> dict:
    """Check a signed UBL-TR document: both digests and the signature value.

    Returns the signer's certificate details; raises ``SignatureError`` on any mismatch.
    """
    from cryptography import x509
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    root = etree.fromstring(xml)
    signature = root.find(f".//{{{DS}}}Signature")
    if signature is None:
        raise SignatureError("İmza yok.")
    info = signature.find(_ds("SignedInfo"))
    for reference in info.findall(_ds("Reference")):
        uri = reference.get("URI")
        if uri == "":
            data = _without_signature(root)
        else:
            targets = root.xpath("//*[@Id=$id]", id=uri.lstrip("#"))
            if len(targets) != 1:
                raise SignatureError(f"İmza referansı bulunamadı: {uri}")
            data = _c14n(targets[0])
        if _b64(hashlib.sha256(data).digest()) != "".join((reference.findtext(_ds("DigestValue")) or "").split()):
            raise SignatureError(f"Özet uyuşmuyor: {uri or 'belge'}")
    der = base64.b64decode("".join(signature.findtext(f".//{_ds('X509Certificate')}").split()))
    certificate = x509.load_der_x509_certificate(der)
    method = info.find(_ds("SignatureMethod")).get("Algorithm")
    value = base64.b64decode("".join(signature.findtext(_ds("SignatureValue")).split()))
    try:
        if method == RSA_SHA256:
            certificate.public_key().verify(value, _c14n(info), padding.PKCS1v15(), hashes.SHA256())
        else:
            from cryptography.hazmat.primitives.asymmetric import ec
            from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

            hash_name = next((h for m, h in ECDSA.values() if m == method), None)
            if not hash_name:
                raise SignatureError(f"Desteklenmeyen imza yöntemi: {method}")
            half = len(value) // 2
            value_der = encode_dss_signature(int.from_bytes(value[:half], "big"), int.from_bytes(value[half:], "big"))
            certificate.public_key().verify(value_der, _c14n(info), ec.ECDSA(getattr(hashes, hash_name.upper())()))
    except InvalidSignature as e:
        raise SignatureError("İmza değeri doğrulanamadı.") from e
    return certificate_details(certificate)


def signature_method(certificate) -> tuple[str, str]:
    """(XMLDSig SignatureMethod, hash name) for the certificate's key: RSA or ECDSA."""
    from cryptography.hazmat.primitives.asymmetric import ec, rsa

    key = certificate.public_key()
    if isinstance(key, rsa.RSAPublicKey):
        return RSA_SHA256, "sha256"
    if isinstance(key, ec.EllipticCurvePublicKey) and key.curve.name in ECDSA:
        return ECDSA[key.curve.name]
    raise SignatureError(f"Desteklenmeyen anahtar türü: {type(key).__name__}")


def certificate_details(certificate) -> dict:
    """Subject, the VKN/TCKN in its serialNumber attribute (2.5.4.5), issuer, validity."""
    from cryptography.x509.oid import NameOID

    serial = certificate.subject.get_attributes_for_oid(NameOID.SERIAL_NUMBER)
    return {
        "subject": certificate.subject.rfc4514_string(),
        "tax_id": serial[0].value if serial else None,
        "issuer": certificate.issuer.rfc4514_string(),
        "serial_number": str(certificate.serial_number),
        "valid_from": certificate.not_valid_before_utc.isoformat(),
        "valid_until": certificate.not_valid_after_utc.isoformat(),
    }


def _signature_id(root) -> str:
    """The Id the document's cac:Signature points at ("#Signature_…"), else "Signature"."""
    uri = root.findtext(f"{{{CAC}}}Signature/{{{CAC}}}DigitalSignatureAttachment/{{{CAC}}}ExternalReference/{{{CBC}}}URI")
    return (uri or "#Signature").strip().lstrip("#")


def _without_signature(root) -> bytes:
    """The enveloped-signature transform: the whole document without ds:Signature, C14N."""
    document = copy.deepcopy(root)
    signature = document.find(f".//{{{DS}}}Signature")
    parent, tail = signature.getparent(), signature.tail or ""
    previous = signature.getprevious()
    if previous is not None:
        previous.tail = (previous.tail or "") + tail
    else:
        parent.text = (parent.text or "") + tail
    parent.remove(signature)
    return _c14n(etree.ElementTree(document))


def _c14n(node) -> bytes:
    return etree.tostring(node, method="c14n", exclusive=False, with_comments=True)


def _now() -> datetime:
    from zoneinfo import ZoneInfo

    from frappe.utils import get_system_timezone

    return datetime.now(ZoneInfo(get_system_timezone()))


def _ds(tag: str) -> str:
    return f"{{{DS}}}{tag}"


def _xades(tag: str) -> str:
    return f"{{{XADES}}}{tag}"


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _int_bytes(value: int) -> bytes:
    return value.to_bytes((value.bit_length() + 7) // 8, "big")
