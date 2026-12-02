# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""A SOAP 1.2 envelope signed by WS-Security, as GİB's e-Arşiv web service wants it (e-Arşiv
Teknik Kılavuzu §5): the wsu:Timestamp and the Body signed with the mali mühür, the certificate
in a BinarySecurityToken that the signature references directly (DirectReference), exclusive
canonicalization and rsa-sha256 (ecdsa for an EC key, as in trebelge.xades)."""

from __future__ import annotations

import base64
import hashlib
import uuid
from datetime import UTC, datetime, timedelta

from lxml import etree

SOAP = "http://www.w3.org/2003/05/soap-envelope"
WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
WSU = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
DS = "http://www.w3.org/2000/09/xmldsig#"
X509V3 = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-x509-token-profile-1.0#X509v3"
BASE64 = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary"
EXC_C14N = "http://www.w3.org/2001/10/xml-exc-c14n#"
SHA256 = "http://www.w3.org/2001/04/xmlenc#sha256"
LIFETIME = timedelta(minutes=5)


def envelope(content: etree._Element, signer, now: datetime | None = None) -> bytes:
    """The envelope with ``content`` in its Body, signed with ``signer`` (a trebelge.signing
    Signer, already entered)."""
    from cryptography import x509

    from trebelge import xades

    method, hash_name = xades.signature_method(x509.load_der_x509_certificate(signer.certificate()))
    now = (now or datetime.now(UTC)).astimezone(UTC)
    ids = {name: f"{name}-{uuid.uuid4().hex}" for name in ("TS", "X509", "SIG", "id")}

    root = etree.Element(f"{{{SOAP}}}Envelope", nsmap={"soap": SOAP, "wsse": WSSE, "wsu": WSU, "ds": DS})
    security = etree.SubElement(etree.SubElement(root, f"{{{SOAP}}}Header"), f"{{{WSSE}}}Security")
    security.set(f"{{{SOAP}}}mustUnderstand", "true")
    stamp = etree.SubElement(security, f"{{{WSU}}}Timestamp", {f"{{{WSU}}}Id": ids["TS"]})
    etree.SubElement(stamp, f"{{{WSU}}}Created").text = _time(now)
    etree.SubElement(stamp, f"{{{WSU}}}Expires").text = _time(now + LIFETIME)
    token = etree.SubElement(
        security, f"{{{WSSE}}}BinarySecurityToken", {"EncodingType": BASE64, "ValueType": X509V3, f"{{{WSU}}}Id": ids["X509"]}
    )
    token.text = base64.b64encode(signer.certificate()).decode()
    body = etree.SubElement(root, f"{{{SOAP}}}Body", {f"{{{WSU}}}Id": ids["id"]})
    body.append(content)

    signature = etree.SubElement(security, f"{{{DS}}}Signature", Id=ids["SIG"])
    info = etree.SubElement(signature, f"{{{DS}}}SignedInfo")
    etree.SubElement(info, f"{{{DS}}}CanonicalizationMethod", Algorithm=EXC_C14N)
    etree.SubElement(info, f"{{{DS}}}SignatureMethod", Algorithm=method)
    for target in (stamp, body):
        reference = etree.SubElement(info, f"{{{DS}}}Reference", URI=f"#{target.get(f'{{{WSU}}}Id')}")
        etree.SubElement(etree.SubElement(reference, f"{{{DS}}}Transforms"), f"{{{DS}}}Transform", Algorithm=EXC_C14N)
        etree.SubElement(reference, f"{{{DS}}}DigestMethod", Algorithm=SHA256)
        etree.SubElement(reference, f"{{{DS}}}DigestValue").text = base64.b64encode(hashlib.sha256(c14n(target)).digest()).decode()
    value = etree.SubElement(signature, f"{{{DS}}}SignatureValue")
    reference = etree.SubElement(
        etree.SubElement(etree.SubElement(signature, f"{{{DS}}}KeyInfo"), f"{{{WSSE}}}SecurityTokenReference"), f"{{{WSSE}}}Reference"
    )
    reference.set("URI", f"#{ids['X509']}")
    reference.set("ValueType", X509V3)
    value.text = base64.b64encode(signer.sign(c14n(info), hash_name)).decode()
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


def c14n(node) -> bytes:
    """Exclusive canonical XML of ``node`` as it stands in its document."""
    return etree.tostring(node, method="c14n", exclusive=True, with_comments=False)


def _time(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"
