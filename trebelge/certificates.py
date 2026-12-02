# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The validation data an archive signature (XAdES-A) carries: the signing certificate's chain
up to its root and the current CRL of every certificate in it below the root.

Issuer certificates come from each certificate's Authority Information Access (caIssuers), CRLs
from its CRL Distribution Points, both over HTTP as the certificate service providers publish
them. Every link is checked: each certificate is issued by the next, each CRL is signed by the
issuer and still current, and no certificate in the chain is revoked.
"""

from __future__ import annotations

from datetime import UTC, datetime

import frappe
import requests
from frappe import _

TIMEOUT = 60
MAX_DEPTH = 6


class ValidationDataError(frappe.ValidationError):
    pass


def validation_data(certificate: bytes, get=None) -> tuple[list[bytes], list[bytes]]:
    """(the issuers of the DER ``certificate`` up to and with the root, one CRL per certificate
    below the root), all DER. ``get(url) -> bytes`` fetches; ``requests`` by default."""
    get = get or _get
    chain = [_load(certificate)]
    while not _self_issued(chain[-1]):
        if len(chain) > MAX_DEPTH:
            raise ValidationDataError(_("Sertifika zinciri çok uzun."))
        chain.append(_issuer(chain[-1], get))
    crls = [_crl(cert, issuer, get) for cert, issuer in zip(chain, chain[1:], strict=False)]
    return [_der(c) for c in chain[1:]], crls


def _issuer(cert, get):
    from cryptography import x509
    from cryptography.x509.oid import AuthorityInformationAccessOID, ExtensionOID

    try:
        access = cert.extensions.get_extension_for_oid(ExtensionOID.AUTHORITY_INFORMATION_ACCESS).value
    except x509.ExtensionNotFound:
        access = []
    urls = [a.access_location.value for a in access if a.access_method == AuthorityInformationAccessOID.CA_ISSUERS]
    for url in _http(urls):
        issuer = _load(get(url))
        try:
            cert.verify_directly_issued_by(issuer)
        except Exception:
            continue
        return issuer
    raise ValidationDataError(_("{0} sertifikasını veren kuruluşun sertifikası alınamadı.").format(cert.subject.rfc4514_string()))


def _crl(cert, issuer, get) -> bytes:
    from cryptography import x509
    from cryptography.x509.oid import ExtensionOID

    try:
        points = cert.extensions.get_extension_for_oid(ExtensionOID.CRL_DISTRIBUTION_POINTS).value
    except x509.ExtensionNotFound:
        points = []
    urls = [name.value for point in points for name in (point.full_name or []) if isinstance(name, x509.UniformResourceIdentifier)]
    subject = cert.subject.rfc4514_string()
    for url in _http(urls):
        data = get(url)
        crl = x509.load_der_x509_crl(data) if data[:1] == b"\x30" else x509.load_pem_x509_crl(data)
        if crl.issuer != issuer.subject or not crl.is_signature_valid(issuer.public_key()):
            continue
        if crl.next_update_utc and crl.next_update_utc < datetime.now(UTC):
            continue
        if crl.get_revoked_certificate_by_serial_number(cert.serial_number) is not None:
            raise ValidationDataError(_("{0} sertifikası iptal edilmiş.").format(subject))
        return crl.public_bytes(_encoding())
    raise ValidationDataError(_("{0} sertifikasının güncel iptal listesi (CRL) alınamadı.").format(subject))


def _self_issued(cert) -> bool:
    if cert.issuer != cert.subject:
        return False
    try:
        cert.verify_directly_issued_by(cert)
    except Exception:
        return False
    return True


def _http(urls: list[str]) -> list[str]:
    return [u for u in urls if u.lower().startswith(("http://", "https://"))]


def _get(url: str) -> bytes:
    try:
        response = requests.get(url, timeout=TIMEOUT)
        response.raise_for_status()
    except requests.RequestException as e:
        raise ValidationDataError(_("{0} adresinden alınamadı: {1}").format(url, e)) from e
    return response.content


def _load(data: bytes):
    from cryptography import x509

    return x509.load_der_x509_certificate(data) if data[:1] == b"\x30" else x509.load_pem_x509_certificate(data)


def _der(cert) -> bytes:
    return cert.public_bytes(_encoding())


def _encoding():
    from cryptography.hazmat.primitives.serialization import Encoding

    return Encoding.DER
