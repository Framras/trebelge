# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""A zaman damgası (RFC 3161 time-stamp token) from the company's time-stamp service.

GİB wants the e-Arşiv report signed with a timestamp (e-Arşiv Teknik Kılavuzu §4). The service
is set on TR GIB eBelge Company Settings: its URL and, if it asks for one, a user name and
password sent as HTTP basic authentication.

``stamp`` asks for a token over SHA-256 of the data and accepts it only if the service granted
it, it covers that digest and carries our nonce, and its signature verifies with the certificate
inside it.
"""

from __future__ import annotations

import hashlib
import secrets

import frappe
import requests
from frappe import _

from trebelge.integrators import SETTINGS_DOCTYPE

CONTENT_TYPE = "application/timestamp-query"
TIMEOUT = 60


class TimestampError(frappe.ValidationError):
    pass


def stamp(company: str, data: bytes) -> bytes:
    """The DER time-stamp token (a CMS ContentInfo) over SHA-256 of ``data``."""
    url, auth = _service(company)
    digest = hashlib.sha256(data).digest()
    nonce = secrets.randbits(63)
    try:
        response = requests.post(url, data=request(digest, nonce), headers={"Content-Type": CONTENT_TYPE}, auth=auth, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise TimestampError(_("Zaman damgası servisine bağlanılamadı: {0}").format(e)) from e
    if response.status_code != 200:
        raise TimestampError(_("Zaman damgası servisi HTTP {0} döndü.").format(response.status_code))
    return token(response.content, digest, nonce)


def request(digest: bytes, nonce: int) -> bytes:
    """A DER TimeStampReq for a SHA-256 digest, asking for the service's certificate."""
    from asn1crypto import tsp

    return tsp.TimeStampReq(
        {
            "version": "v1",
            "message_imprint": {"hash_algorithm": {"algorithm": "sha256"}, "hashed_message": digest},
            "nonce": nonce,
            "cert_req": True,
        }
    ).dump()


def token(response: bytes, digest: bytes, nonce: int) -> bytes:
    """The token in a DER TimeStampResp, once it is checked against our request."""
    from asn1crypto import core, tsp

    try:
        # A refusal has no token, which asn1crypto's TimeStampResp requires: read the status alone.
        info = tsp.PKIStatusInfo.load(core.Sequence.load(response).contents, strict=False)
        status = info["status"].native
    except Exception as e:
        raise TimestampError(_("Zaman damgası yanıtı okunamadı.")) from e
    if status not in ("granted", "granted_with_mods"):
        text = info["status_string"].native
        raise TimestampError(_("Zaman damgası verilmedi: {0} {1}").format(status, " ".join(text or [])))
    content = tsp.TimeStampResp.load(response)["time_stamp_token"]
    signed = content["content"]
    info = signed["encap_content_info"]["content"].parsed
    imprint = info["message_imprint"]
    if imprint["hash_algorithm"]["algorithm"].native != "sha256" or imprint["hashed_message"].native != digest:
        raise TimestampError(_("Zaman damgası başka bir veriye ait."))
    if info["nonce"].native != nonce:
        raise TimestampError(_("Zaman damgası bu isteğe ait değil (nonce)."))
    _verify(signed)
    return content.dump()


def _verify(signed) -> None:
    """The token's SignerInfo: the TSTInfo digest in its signed attributes and the signature."""
    from cryptography import x509
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

    [signer] = signed["signer_infos"]
    hash_name = signer["digest_algorithm"]["algorithm"].native
    algorithm = getattr(hashes, hash_name.upper())()
    attributes = {a["type"].native: a["values"][0].native for a in signer["signed_attrs"]}
    content = signed["encap_content_info"]["content"].contents
    if attributes.get("message_digest") != hashlib.new(hash_name, content).digest():
        raise TimestampError(_("Zaman damgasının özeti uyuşmuyor."))
    sid = signer["sid"].chosen
    certificate = next(
        (
            c.chosen
            for c in signed["certificates"] or []
            if c.name == "certificate"
            and c.chosen.serial_number == sid["serial_number"].native
            and c.chosen.issuer == sid["issuer"]
        ),
        None,
    )
    if certificate is None:
        raise TimestampError(_("Zaman damgasında servis sertifikası yok."))
    key = x509.load_der_x509_certificate(certificate.dump()).public_key()
    data = b"\x31" + signer["signed_attrs"].dump()[1:]  # signed as a SET, not as [0] IMPLICIT
    value = signer["signature"].native
    try:
        if isinstance(key, rsa.RSAPublicKey):
            key.verify(value, data, padding.PKCS1v15(), algorithm)
        elif isinstance(key, ec.EllipticCurvePublicKey):
            key.verify(value, data, ec.ECDSA(algorithm))
        else:
            raise TimestampError(_("Desteklenmeyen zaman damgası anahtarı."))
    except InvalidSignature as e:
        raise TimestampError(_("Zaman damgasının imzası doğrulanamadı.")) from e


def _service(company: str) -> tuple[str, tuple[str, str] | None]:
    name = frappe.db.get_value(SETTINGS_DOCTYPE, {"company": company})
    settings = frappe.get_doc(SETTINGS_DOCTYPE, name) if name else None
    url = ((settings and settings.tsa_url) or "").strip()
    if not url:
        frappe.throw(_("{0} için Zaman Damgası Servisi tanımlı değil.").format(company), TimestampError, title=_("Zaman Damgası"))
    user = (settings.tsa_username or "").strip()
    return url, (user, settings.get_password("tsa_password", raise_exception=False) or "") if user else None
