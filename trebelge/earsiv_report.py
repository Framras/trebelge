# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The daily e-Arşiv report (e-Arşiv Teknik Kılavuzu v1.20 §3–5) of the e-Arşiv invoices a
company issues itself by Doğrudan Entegrasyon (trebelge.direct).

Every night ``prepare_reports`` makes, for each company and each past day with issued
("Düzenlendi") e-Arşiv invoices not yet reported, a "TR GIB e-Arsiv Raporu": GİB's
``eArsivRaporu`` with one ``fatura`` per invoice, read from the signed invoice as it was issued
(numbers, totals, taxes, buyer, gönderim şekli, the SHA-256 of the signed file and the URL where
GİB can fetch it) and one ``faturaIptal`` per invoice cancelled that day (cancelling the Sales
Invoice notes the day, ``note_cancellation``; the invoice stays reported as issued), checked
against GİB's eArsiv.xsd and schematron, and signed in ``baslik`` with the mali mühür and a
zaman damgası, made XAdES-A with the certificate chain, its CRLs (trebelge.certificates) and
an archive zaman damgası. The report must reach GİB by the end of the following day.

Every 10 minutes ``send_reports`` sends the prepared reports to GİB's e-Arşiv web service
(``sendDocumentFile``: a ZIP named after the report ID with the report XML of the same name, in
a SOAP request signed by WS-Security with the same mali mühür, trebelge.wsse) and asks
(``getBatchStatus``) for those sent: 30 completes the report and its invoices; an error code
(150–167), or a refusal of the sending, marks it "Hata" and frees its invoices for the next
night's report. A sending that does not reach GİB is tried again.

GİB fetches each invoice's XML from ``faturaUrl``: ``invoice`` below, a guest endpoint that
serves the signed XML for its ETTN and a key derived from the site's encryption key.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import uuid
import zipfile
from functools import lru_cache
from pathlib import Path

import frappe
import requests
from frappe import _
from frappe.utils import cint, flt, get_url, getdate, now_datetime, nowdate
from lxml import etree
from werkzeug.wrappers import Response

from trebelge.integrators import SETTINGS_DOCTYPE

REPORT = "TR GIB e-Arsiv Raporu"
EARSIV = "http://earsiv.efatura.gov.tr"
DS = "http://www.w3.org/2000/09/xmldsig#"
XADES = "http://uri.etsi.org/01903/v1.3.2#"
CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
VERSION = "1.0"
DIRECTORY = Path(__file__).parent / "gib" / "earsiv"
WS = "http://earsiv.vedop3.ggm.gov.org/"
# GİB gives the live address with its permission to go live (Kılavuz §12–13).
SERVICE = {"Test": "https://test.efatura.gov.tr/earsiv/services/EArsivWsPort"}
TIMEOUT = 120
ALREADY_SENT = 4  # sendDocumentFile 004: Paket daha önceden gönderilmiş
COMPLETED = 30
WAITING = (10, 15)  # kuyrukta, işleniyor


class EArsivFault(Exception):
    """An EArsivFault from GİB's e-Arşiv web service (Kılavuz §11)."""

    def __init__(self, code: int, message: str):
        self.code = code
        super().__init__(f"{code:03d} {message}")


# Preparing --------------------------------------------------------------------------------------


def prepare_reports() -> None:
    """Scheduler: one report per company and past day with unreported e-Arşiv invoices or
    cancellations."""
    from trebelge import direct

    for company in frappe.get_all(SETTINGS_DOCTYPE, filters={"direct_earsiv": 1}, pluck="company"):
        records = frappe.get_all(
            direct.RECORD,
            filters={"company": company, "document_type": direct.EARSIV, "status": direct.ISSUED, "earsiv_report": ["is", "not set"]},
            fields=["name", "sales_invoice"],
        )
        dates = dict(
            frappe.get_all(
                "Sales Invoice", filters={"name": ["in", [r.sales_invoice for r in records]]}, fields=["name", "posting_date"], as_list=True
            )
        )
        cancelled = frappe.get_all(
            direct.RECORD,
            filters={
                "company": company,
                "document_type": direct.EARSIV,
                "cancelled_on": ["is", "set"],
                "cancellation_report": ["is", "not set"],
            },
            fields=["name", "cancelled_on", "earsiv_report"],
        )
        days: dict = {}
        for record in records:
            days.setdefault(getdate(dates[record.sales_invoice]), ([], []))[0].append(record.name)
        reporting = {record.name for record in records}
        for record in cancelled:
            # A cancellation is reported with or after the invoice itself (same day: same report).
            if record.earsiv_report or record.name in reporting:
                days.setdefault(getdate(record.cancelled_on), ([], []))[1].append(record.name)
        for day, (issued, cancellations) in sorted(days.items()):
            if day >= getdate(nowdate()):  # a day is reported once it is over
                continue
            try:
                prepare(company, day, issued, cancellations)
            except Exception:
                frappe.log_error(title=_("e-Arşiv raporu: {0} {1}").format(company, day))


def prepare(company: str, day, records: list[str], cancellations: list[str] | tuple = ()) -> str:
    """Build, check and keep the e-Arşiv report of ``records`` (issued on ``day``) and
    ``cancellations`` (invoices cancelled on ``day``); returns it."""
    from trebelge import direct

    report_id = str(uuid.uuid4())
    entries = [invoice_entry(direct._kept(frappe.get_doc(direct.RECORD, name), _file(name))) for name in records]
    entries += [
        cancellation_entry(direct._kept(frappe.get_doc(direct.RECORD, name), _file(name)), day) for name in cancellations
    ]
    xml = build(company, report_id, getdate(day), entries)
    _check(validate(xml))
    xml = sign(company, xml, report_id)
    _check(validate(xml, signed=True))
    report = frappe.get_doc(
        {
            "doctype": REPORT,
            "report_id": report_id,
            "company": company,
            "report_date": day,
            "invoice_count": len(records),
            "cancelled_count": len(cancellations),
            "status": "Hazırlandı",
        }
    ).insert(ignore_permissions=True)
    frappe.get_doc(
        {
            "doctype": "File",
            "file_name": f"{report_id}.xml",
            "attached_to_doctype": REPORT,
            "attached_to_name": report.name,
            "is_private": 1,
            "content": xml,
        }
    ).insert(ignore_permissions=True)
    for name in records:
        frappe.db.set_value(direct.RECORD, name, "earsiv_report", report.name)
    for name in cancellations:
        frappe.db.set_value(direct.RECORD, name, "cancellation_report", report.name)
    return report.name


def note_cancellation(doc, method=None) -> None:
    """Sales Invoice on_cancel: an issued e-Arşiv invoice is cancelled today, to be reported in
    ``faturaIptal`` (§3.3.2.27). ERPNext's cancellation is not blocked."""
    from trebelge import direct

    frappe.db.set_value(
        direct.RECORD,
        {
            "sales_invoice": doc.name,
            "document_type": direct.EARSIV,
            "status": ["in", (direct.ISSUED, "Tamamlandı")],
            "cancelled_on": ["is", "not set"],
        },
        "cancelled_on",
        nowdate(),
    )


def sign(company: str, xml: bytes, report_id: str) -> bytes:
    """The report signed XAdES-A in ``baslik``: the company's mali mühür, a zaman damgası, the
    certificate chain with its CRLs and an archive zaman damgası. GİB refuses a report whose
    signer is not the preparer (code 167), so that is checked first."""
    from cryptography import x509

    from trebelge import certificates, signing, timestamp, xades

    tax_id = (frappe.get_cached_value("Company", company, "tax_id") or "").strip()
    with signing.server_signer(company) as signer:
        holder = xades.certificate_details(x509.load_der_x509_certificate(signer.certificate()))["tax_id"]
        if (holder or "").strip() != tax_id:
            frappe.throw(
                _("Mali mühür {0} adına; e-Arşiv raporunu hazırlayan {1} ({2}).").format(holder, company, tax_id), title=_("İmza")
            )
        chain, crls = certificates.validation_data(signer.certificate())  # a revoked mühür stops here
        signed = xades.sign_timestamped(
            xml, "/earsiv:eArsivRaporu/earsiv:baslik", f"Signature_{report_id}", signer, lambda data: timestamp.stamp(company, data)
        )
    return xades.archive(signed, chain, crls, lambda data: timestamp.stamp(company, data))


def _check(problems: list[str]) -> None:
    if problems:
        frappe.throw("<br>".join(frappe.utils.escape_html(p) for p in problems), title=_("e-Arşiv raporu doğrulama hataları"))


def _file(record: str) -> str:
    from trebelge import direct

    return f"{frappe.db.get_value(direct.RECORD, record, 'invoice_number')}.xml"


# The report -------------------------------------------------------------------------------------


def build(company: str, report_id: str, day, entries: list[etree._Element]) -> bytes:
    """The unsigned ``eArsivRaporu`` of one day (one period, one part); ``sign`` puts the signature
    at the end of ``baslik``."""
    tax_id = (frappe.get_cached_value("Company", company, "tax_id") or "").strip()
    root = etree.Element(_e("eArsivRaporu"), nsmap={"earsiv": EARSIV, "ds": DS})
    header = etree.SubElement(root, _e("baslik"))
    _text(header, "versiyon", VERSION)
    for tag in ("mukellef", "hazirlayan"):  # the company prepares its own report
        _text(etree.SubElement(header, _e(tag)), "tckn" if len(tax_id) == 11 else "vkn", tax_id)
    _text(header, "raporNo", report_id)
    for tag in ("donemBaslangicTarihi", "donemBitisTarihi", "bolumBaslangicTarihi", "bolumBitisTarihi"):
        _text(header, tag, day.isoformat())
    _text(header, "bolumNo", "1")
    root.extend(entries)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


def invoice_entry(signed: bytes) -> etree._Element:
    """One report ``fatura`` read from a signed e-Arşiv invoice (§3.3.2)."""
    inv = etree.fromstring(signed)
    find = lambda path: inv.findtext(_ubl(path))  # noqa: E731
    entry = etree.Element(_e("fatura"))
    _text(entry, "faturaNo", find("cbc:ID"))
    _text(entry, "faturaUUID", find("cbc:UUID"))
    _text(entry, "faturaTip", find("cbc:InvoiceTypeCode"))
    sending = next(
        (
            ref.findtext(_ubl("cbc:DocumentType"))
            for ref in inv.findall(_ubl("cac:AdditionalDocumentReference"))
            if ref.findtext(_ubl("cbc:DocumentTypeCode")) == "SendingType"
        ),
        "KAGIT",
    )
    _text(entry, "gonderimSekli", sending)
    _text(entry, "dosyaAdi", f"{find('cbc:ID')}.xml")
    _text(entry, "ozetDeger", hashlib.sha256(signed).hexdigest())
    _text(entry, "duzenlenmeTarihi", find("cbc:IssueDate"))
    _text(entry, "duzenlenmeZamani", (find("cbc:IssueTime") or "00:00:00")[:8])
    totals = "cac:LegalMonetaryTotal/cbc:"
    _text(entry, "toplamTutar", _amount(find(totals + "LineExtensionAmount")))
    _text(entry, "toplamIskonto", _amount(find(totals + "AllowanceTotalAmount")))
    _text(entry, "odenecekTutar", _amount(find(totals + "PayableAmount")))
    _text(entry, "paraBirimi", find("cbc:DocumentCurrencyCode"))
    _text(entry, "dovizKuru", f"{flt(find('cac:PricingExchangeRate/cbc:CalculationRate') or 1, 6):.6f}")
    _text(entry, "faturaUrl", invoice_url(find("cbc:UUID")))

    taxes = etree.SubElement(entry, _e("vergiBilgisi"))
    _text(taxes, "vergilerToplami", _amount(sum(flt(t.text) for t in inv.findall(_ubl("cac:TaxTotal/cbc:TaxAmount")))))
    for subtotal in inv.findall(_ubl("cac:TaxTotal/cac:TaxSubtotal")):
        tax = etree.SubElement(taxes, _e("vergi"))
        _text(tax, "matrah", _amount(subtotal.findtext(_ubl("cbc:TaxableAmount"))))
        _text(tax, "vergiKodu", subtotal.findtext(_ubl("cac:TaxCategory/cac:TaxScheme/cbc:TaxTypeCode")))
        _text(tax, "vergiTutari", _amount(subtotal.findtext(_ubl("cbc:TaxAmount"))))
        _text(tax, "vergiOrani", f"{flt(subtotal.findtext(_ubl('cbc:Percent')), 3):g}")
    for subtotal in inv.findall(_ubl("cac:WithholdingTaxTotal/cac:TaxSubtotal")):
        withholding = etree.SubElement(taxes, _e("tevkifat"))
        _text(withholding, "tevkifatKodu", subtotal.findtext(_ubl("cac:TaxCategory/cac:TaxScheme/cbc:TaxTypeCode")))
        _text(withholding, "tevkifatTutari", _amount(subtotal.findtext(_ubl("cbc:TaxAmount"))))
        _text(withholding, "tevkifatOrani", f"{flt(subtotal.findtext(_ubl('cbc:Percent')), 3):g}")

    buyer = inv.find(_ubl("cac:AccountingCustomerParty/cac:Party"))
    recipient = etree.SubElement(entry, _e("aliciBilgileri"))
    vkn = buyer.findtext(_ubl("cac:PartyIdentification/cbc:ID[@schemeID='VKN']"))
    if vkn:
        legal = etree.SubElement(recipient, _e("tuzelKisi"))
        _text(legal, "vkn", vkn.strip())
        _text(legal, "unvan", (buyer.findtext(_ubl("cac:PartyName/cbc:Name")) or "").strip())
    else:
        person = etree.SubElement(recipient, _e("gercekKisi"))
        _text(person, "tckn", (buyer.findtext(_ubl("cac:PartyIdentification/cbc:ID[@schemeID='TCKN']")) or "").strip())
        name = " ".join(
            filter(None, (buyer.findtext(_ubl("cac:Person/cbc:FirstName")), buyer.findtext(_ubl("cac:Person/cbc:FamilyName"))))
        ) or (buyer.findtext(_ubl("cac:PartyName/cbc:Name")) or "")
        _text(person, "adiSoyadi", name.strip())
    _text(entry, "imzaZamani", next(inv.iter(f"{{{XADES}}}SigningTime")).text.strip())
    return entry


def cancellation_entry(signed: bytes, day) -> etree._Element:
    """One report ``faturaIptal`` (§3.3.2.27): the invoice's number, the day it was cancelled and
    its total before taxes, as in its ``fatura`` entry."""
    inv = etree.fromstring(signed)
    entry = etree.Element(_e("faturaIptal"))
    _text(entry, "faturaNo", inv.findtext(_ubl("cbc:ID")))
    _text(entry, "iptalTarihi", getdate(day).isoformat())
    _text(entry, "toplamTutar", _amount(inv.findtext(_ubl("cac:LegalMonetaryTotal/cbc:LineExtensionAmount"))))
    return entry


def validate(xml: bytes, signed: bool = False) -> list[str]:
    """GİB's eArsiv.xsd and schematron findings; an unsigned report may lack only its signature."""
    root = etree.fromstring(xml)
    schema = _schema()
    problems = []
    if not schema.validate(root):
        for error in schema.error_log:
            if not signed and f"{{{DS}}}Signature" in error.message and "Missing child element" in error.message:
                continue
            problems.append(f"{error.line}: {error.message}")
    problems += [line.strip() for line in _schematron(xml).splitlines() if line.strip() and not line.startswith("<?xml")]
    return problems


@lru_cache(maxsize=1)
def _schema() -> etree.XMLSchema:
    return etree.XMLSchema(etree.parse(str(DIRECTORY / "eArsiv.xsd")))


def _schematron(xml: bytes) -> str:
    """GİB's compiled schematron writes one line per failed rule. It calls the XSLT 2 function
    ``document-uri``, so it runs on Saxon, like the e-Fatura schematron."""
    from trebelge import gib_validation

    with gib_validation._saxon_lock:
        processor, _xslt = gib_validation._saxon()
        node = processor.parse_xml(xml_text=xml.decode("utf-8"))
        return _schematron_executable().transform_to_string(xdm_node=node) or ""


@lru_cache(maxsize=1)
def _schematron_executable():
    from trebelge import gib_validation

    _processor, xslt = gib_validation._saxon()
    return xslt.compile_stylesheet(stylesheet_file=str(DIRECTORY / "earsiv_schematron.xsl"))


# Sending ----------------------------------------------------------------------------------------


def send_reports() -> None:
    """Scheduler: send the prepared reports and ask GİB about the sent ones."""
    due = [
        (step, frappe.get_all(REPORT, filters={"status": status}, pluck="name", order_by="report_date", limit=100))
        for status, step in (("Hazırlandı", send), ("Gönderildi", refresh))
    ]  # a report just sent is asked about next time
    for step, names in due:
        for name in names:
            try:
                step(name)
            except Exception as e:
                frappe.db.set_value(REPORT, name, "error", str(e)[:1000])
                frappe.log_error(title=_("e-Arşiv raporu gönderimi: {0}").format(name))


def send(name: str) -> str:
    """``sendDocumentFile``: the report, zipped, to GİB. A refusal ends it in "Hata"; a sending
    GİB already has (004) counts as sent."""
    report = frappe.get_doc(REPORT, name)
    environment = frappe.db.get_value(SETTINGS_DOCTYPE, {"company": report.company}, "direct_environment") or "Test"
    request = etree.Element(f"{{{WS}}}sendDocumentFile", nsmap={"ea": WS})
    attachment = etree.SubElement(request, "Attachment")
    etree.SubElement(attachment, "fileName").text = f"{report.report_id}.zip"
    etree.SubElement(attachment, "binaryData").text = base64.b64encode(_zip(report)).decode()
    try:
        answer = _call(report.company, environment, "urn:SendDocumentFile", request)
        report.status_description = answer.findtext("return")
    except EArsivFault as e:
        if e.code != ALREADY_SENT:
            _failed(report, e.code, str(e))
            return report.status
    report.update({"status": "Gönderildi", "environment": environment, "sent_at": now_datetime(), "error": None})
    report.save(ignore_permissions=True)
    return report.status


def refresh(name: str) -> str:
    """``getBatchStatus``: 30 completes the report and its invoices, 10 and 15 keep it waiting,
    any other code is an error."""
    from trebelge import direct

    report = frappe.get_doc(REPORT, name)
    request = etree.Element(f"{{{WS}}}getBatchStatus", nsmap={"ea": WS})
    etree.SubElement(request, "paketId").text = report.report_id
    status = _call(report.company, report.environment, "urn:GetBatchStatus", request).find("return")
    if status is None:
        raise frappe.ValidationError(_("GİB e-Arşiv servisi paket durumu vermedi."))
    code, description = cint(status.findtext("durumKodu")), status.findtext("durumAciklama") or ""
    if code not in WAITING and code != COMPLETED:
        _failed(report, code, description)
        return report.status
    report.update({"status_code": code, "status_description": description[:140], "checked_at": now_datetime()})
    if code == COMPLETED:
        report.update({"status": "Tamamlandı", "error": None})
        frappe.db.set_value(direct.RECORD, {"earsiv_report": report.name}, "status", "Tamamlandı")
    report.save(ignore_permissions=True)
    return report.status


def _failed(report, code: int, message: str) -> None:
    """GİB refused the report: its invoices and cancellations go into the next night's report."""
    from trebelge import direct

    report.update({"status": "Hata", "status_code": code, "status_description": message[:140], "error": message, "checked_at": now_datetime()})
    report.save(ignore_permissions=True)
    frappe.db.set_value(direct.RECORD, {"earsiv_report": report.name}, "earsiv_report", None)
    frappe.db.set_value(direct.RECORD, {"cancellation_report": report.name}, "cancellation_report", None)


def _zip(report) -> bytes:
    """The report XML as ``<report ID>.xml`` in a ZIP, as GİB wants it."""
    xml = frappe.get_doc("File", {"attached_to_doctype": REPORT, "attached_to_name": report.name, "file_name": f"{report.report_id}.xml"}).get_content()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{report.report_id}.xml", xml.encode() if isinstance(xml, str) else xml)
    return buffer.getvalue()


def _call(company: str, environment: str, action: str, request) -> etree._Element:
    """One call to GİB's e-Arşiv web service, signed with the company's mali mühür."""
    from trebelge import signing, wsse

    url = SERVICE.get(environment)
    if not url:
        frappe.throw(_("GİB'in {0} e-Arşiv servis adresi tanımlı değil.").format(environment), title=_("e-Arşiv raporu"))
    with signing.server_signer(company) as signer:
        data = wsse.envelope(request, signer)
    response = requests.post(
        url, data=data, headers={"Content-Type": f'application/soap+xml; charset=utf-8; action="{action}"'}, timeout=TIMEOUT
    )
    try:
        root = etree.fromstring(response.content)
    except etree.XMLSyntaxError:
        response.raise_for_status()
        raise frappe.ValidationError(_("GİB e-Arşiv servisi okunamayan yanıt verdi (HTTP {0}).").format(response.status_code)) from None
    fault = root.find(f".//{{{wsse.SOAP}}}Fault")
    if fault is not None:
        detail = fault.find(f".//{{{WS}}}EArsivFault")
        if detail is not None:
            raise EArsivFault(cint(detail.findtext("code")), detail.findtext("message") or "")
        raise frappe.ValidationError(_("GİB e-Arşiv servisi: {0}").format(" ".join("".join(fault.itertext()).split())))
    body = root.find(f"{{{wsse.SOAP}}}Body")
    if body is None or not len(body):
        raise frappe.ValidationError(_("GİB e-Arşiv servisi boş yanıt verdi."))
    return body[0]


# faturaUrl ---------------------------------------------------------------------------------------


def invoice_url(ettn: str) -> str:
    """Where GİB can fetch the signed XML of an e-Arşiv invoice (§3.3.2.14, at most 255 chars)."""
    return get_url(f"/api/method/trebelge.earsiv_report.invoice?ettn={ettn}&key={_key(ettn)}")


@frappe.whitelist(allow_guest=True, methods=["GET"])
def invoice(ettn: str, key: str) -> Response:
    """The signed XML of an e-Arşiv invoice, for the holder of its URL."""
    from trebelge import direct

    name = frappe.db.get_value(direct.RECORD, {"ettn": ettn, "document_type": direct.EARSIV}) if ettn else None
    if not name or not hmac.compare_digest(key or "", _key(ettn)):
        return Response(status=404)
    record = frappe.get_doc(direct.RECORD, name)
    return Response(direct._kept(record, f"{record.invoice_number}.xml"), content_type="application/xml; charset=utf-8")


def _key(ettn: str) -> str:
    from frappe.utils.password import get_encryption_key

    return hmac.new(get_encryption_key().encode(), f"earsiv:{ettn.upper()}".encode(), hashlib.sha256).hexdigest()[:32]


# Helpers ----------------------------------------------------------------------------------------


def _e(tag: str) -> str:
    return f"{{{EARSIV}}}{tag}"


def _text(parent, tag: str, value) -> etree._Element:
    node = etree.SubElement(parent, _e(tag))
    node.text = "" if value is None else str(value)
    return node


def _ubl(path: str) -> str:
    return path.replace("cac:", f"{{{CAC}}}").replace("cbc:", f"{{{CBC}}}")


def _amount(value) -> str:
    return f"{flt(value, 2):.2f}"

