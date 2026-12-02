# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""GİB's zarf (envelope) for Doğrudan Entegrasyon.

Every document travels between the company, GİB's Merkez and the receiver's posta kutusu inside
a zarf: a StandardBusinessDocument whose header names the sender and receiver (alias + VKN/TCKN)
and whose package carries one or more documents of one type. Sources (ebelge.gib.gov.tr):

- Ek-1 Zarf Şema Yapısı v1.5: header fields; UBL 2.1 → ``TypeVersion`` "1.2" and
  ``PackageProxy_1_2.xsd``.
- Ek-3 Yazılım Standartları v1.4: the zarf is zipped (standard ZIP) as ``<InstanceIdentifier>.zip``
  holding ``<InstanceIdentifier>.xml``, sent with the 32-character MD5 of the ZIP.
- Ek-2 Sistem Yanıtı Şema Yapısı v1.5: a SYSTEMENVELOPE carries ApplicationResponses whose line
  responses give the status code of the zarf they answer.

Zarf types: SENDERENVELOPE (invoices), POSTBOXENVELOPE (application responses),
SYSTEMENVELOPE (system responses).
"""

from __future__ import annotations

import hashlib
import io
import uuid
import zipfile
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

from frappe.utils import now_datetime
from lxml import etree

SH = "http://www.unece.org/cefact/namespaces/StandardBusinessDocumentHeader"
EF = "http://www.efatura.gov.tr/package-namespace"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"

SENDER = "SENDERENVELOPE"
POSTBOX = "POSTBOXENVELOPE"
SYSTEM = "SYSTEMENVELOPE"

# Root element (local name) -> the package's ElementType.
ELEMENT_TYPES = {
    "Invoice": "INVOICE",
    "ApplicationResponse": "APPLICATIONRESPONSE",
    "DespatchAdvice": "DESPATCHADVICE",
    "ReceiptAdvice": "RECEIPTADVICE",
}

ENVELOPE_XSD = Path(__file__).parent / "gib" / "xsd" / "envelope" / "PackageProxy_1_2.xsd"

# Ek-2 §4: status codes of a zarf.
STATUS = {
    1000: "ZARF KUYRUGA EKLENDI",
    1100: "ZARF ISLENIYOR",
    1110: "ZIP DOSYASI DEGIL",
    1111: "ZARF ID UZUNLUGU GECERSIZ",
    1120: "ZARF ARSIVDEN KOPYALANAMADI",
    1130: "ZIP ACILAMADI",
    1131: "ZIP BIR DOSYA ICERMELI",
    1132: "XML DOSYASI DEGIL",
    1133: "ZARF ID VE XML DOSYASININ ADI AYNI OLMALI",
    1140: "DOKUMAN AYRISTIRILAMADI",
    1141: "ZARF ID YOK",
    1142: "ZARF ID VE ZIP DOSYASI ADI AYNI OLMALI",
    1143: "GECERSIZ VERSIYON",
    1150: "SCHEMATRON KONTROL SONUCU HATALI",
    1160: "XML SEMA KONTROLUNDEN GECEMEDI",
    1161: "IMZA SAHIBI TCKN VKN ALINAMADI",
    1162: "IMZA KAYDEDILEMEDI",
    1163: "GONDERILEN ZARF SISTEMDE DAHA ONCE KAYITLI OLAN BIR FATURAYI ICERMEKTEDIR",
    1164: "GONDERILEN ZARF SISTEMDE DAHA ONCE KAYITLI OLAN BIR BELGEYI ICERMEKTEDIR",
    1170: "YETKI KONTROL EDILEMEDI",
    1171: "GONDERICI BIRIM YETKISI YOK",
    1172: "POSTA KUTUSU YETKISI YOK",
    1175: "IMZA YETKISI KONTROL EDILEMEDI",
    1176: "IMZA SAHIBI YETKISIZ",
    1177: "GECERSIZ IMZA",
    1180: "ADRES KONTROL EDILEMEDI",
    1181: "ADRES BULUNAMADI",
    1182: "KULLANICI EKLENEMEDI",
    1183: "KULLANICI SILINEMEDI",
    1190: "SISTEM YANITI HAZIRLANAMADI",
    1195: "SISTEM HATASI",
    1200: "ZARF BASARIYLA ISLENDI",
    1210: "DOKUMAN BULUNAN ADRESE GONDERILEMEDI",
    1215: "DOKUMAN GONDERIMI BASARISIZ. TEKRAR GONDERME SONLANDI",
    1220: "HEDEFTEN SISTEM YANITI GELMEDI",
    1230: "HEDEFTEN SISTEM YANITI BASARISIZ GELDI",
    1235: "FATURA IPTAL'E KONU EDILDI",
    1300: "BASARIYLA TAMAMLANDI",
}


class ZarfError(Exception):
    """A zarf that cannot be accepted; ``code`` is GİB's status code for it (Ek-2 §4)."""

    def __init__(self, code: int, detail: str = ""):
        self.code = code
        super().__init__(f"{code} {STATUS[code]}" + (f": {detail}" if detail else ""))


@dataclass
class Party:
    """One side of a zarf: its alias (``urn:mail:...``), VKN/TCKN and optionally its title."""

    alias: str
    tax_id: str
    title: str = ""


@dataclass
class Zarf:
    instance_id: str
    type: str
    sender: Party
    receiver: Party
    element_type: str
    created: str
    documents: list[bytes] = field(default_factory=list)


@dataclass
class Response:
    """One line of a system response: the status ``code`` of the zarf ``envelope_id``."""

    envelope_id: str
    envelope_type: str
    code: int
    description: str


# Building ---------------------------------------------------------------------------------------


def build(documents: list[bytes], envelope_type: str, sender: Party, receiver: Party, instance_id: str | None = None) -> Zarf:
    """A zarf of ``envelope_type`` holding ``documents`` (signed UBL-TR XML, all of one type)."""
    if not documents:
        raise ValueError("A zarf needs at least one document.")
    roots = sorted({etree.QName(etree.fromstring(document)).localname for document in documents})
    if len(roots) != 1 or roots[0] not in ELEMENT_TYPES:
        raise ValueError(f"A zarf carries documents of one supported type, not {roots}.")
    root = roots[0]
    return Zarf(
        instance_id=instance_id or str(uuid.uuid4()),
        type=envelope_type,
        sender=sender,
        receiver=receiver,
        element_type=ELEMENT_TYPES[root],
        created=now_datetime().strftime("%Y-%m-%dT%H:%M:%S"),
        documents=list(documents),
    )


def to_xml(zarf: Zarf) -> bytes:
    sh = lambda tag: f"{{{SH}}}{tag}"  # noqa: E731
    root = etree.Element(sh("StandardBusinessDocument"), nsmap={"sh": SH, "ef": EF, "xsi": XSI})
    root.set(f"{{{XSI}}}schemaLocation", f"{SH} PackageProxy_1_2.xsd")
    header = etree.SubElement(root, sh("StandardBusinessDocumentHeader"))
    etree.SubElement(header, sh("HeaderVersion")).text = "1.0"
    for tag, party in (("Sender", zarf.sender), ("Receiver", zarf.receiver)):
        node = etree.SubElement(header, sh(tag))
        etree.SubElement(node, sh("Identifier")).text = party.alias
        contacts = [(party.tax_id, "VKN_TCKN")] + ([(party.title, "UNVAN")] if party.title else [])
        for value, kind in contacts:
            contact = etree.SubElement(node, sh("ContactInformation"))
            etree.SubElement(contact, sh("Contact")).text = value
            etree.SubElement(contact, sh("ContactTypeIdentifier")).text = kind
    identification = etree.SubElement(header, sh("DocumentIdentification"))
    for tag, value in (
        ("Standard", "UBL-TR"),
        ("TypeVersion", "1.2"),
        ("InstanceIdentifier", zarf.instance_id),
        ("Type", zarf.type),
        ("CreationDateAndTime", zarf.created),
    ):
        etree.SubElement(identification, sh(tag)).text = value
    elements = etree.SubElement(etree.SubElement(root, f"{{{EF}}}Package"), "Elements")
    etree.SubElement(elements, "ElementType").text = zarf.element_type
    etree.SubElement(elements, "ElementCount").text = str(len(zarf.documents))
    element_list = etree.SubElement(elements, "ElementList")
    for document in zarf.documents:
        element_list.append(etree.fromstring(document))
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


def package(zarf: Zarf) -> tuple[str, bytes, str]:
    """What ``sendDocument`` takes: the file name, the ZIP and the MD5 of the ZIP."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{zarf.instance_id}.xml", to_xml(zarf))
    data = buffer.getvalue()
    return f"{zarf.instance_id}.zip", data, hashlib.md5(data).hexdigest()


APR = "urn:oasis:names:specification:ubl:schema:xsd:ApplicationResponse-2"


def system_response(answered: Zarf, code: int, description: str | None = None) -> Zarf:
    """The SYSTEMENVELOPE answering ``answered`` with status ``code`` (Ek-2): from its receiver
    back to its sender, one ApplicationResponse (S_APR) whose line gives the code. System
    responses need not be signed."""
    now = now_datetime()
    cac = lambda parent, tag: etree.SubElement(parent, f"{{{CAC}}}{tag}")  # noqa: E731
    cbc = lambda parent, tag, text: _text(etree.SubElement(parent, f"{{{CBC}}}{tag}"), text)  # noqa: E731
    root = etree.Element(f"{{{APR}}}ApplicationResponse", nsmap={None: APR, "cac": CAC, "cbc": CBC, "xsi": XSI})
    root.set(f"{{{XSI}}}schemaLocation", f"{APR} UBL-ApplicationResponse-2.1.xsd")
    for tag, value in (
        ("UBLVersionID", "2.1"),
        ("CustomizationID", "TR1.2"),
        ("ProfileID", "UBL-TR-PROFILE-1"),
        ("ID", str(uuid.uuid4())),
        ("UUID", str(uuid.uuid4())),
        ("IssueDate", now.strftime("%Y-%m-%d")),
        ("IssueTime", now.strftime("%H:%M:%S")),
    ):
        cbc(root, tag, value)
    for tag, party in (("SenderParty", answered.receiver), ("ReceiverParty", answered.sender)):
        node = cac(root, tag)
        cbc(cac(node, "PartyIdentification"), "ID", party.tax_id).set("schemeID", "TCKN" if len(party.tax_id) == 11 else "VKN")
        address = cac(node, "PostalAddress")  # required by the schema; as in GİB's sample, only the country
        for field in ("CitySubdivisionName", "CityName"):
            cbc(address, field, "")
        country = cac(address, "Country")
        cbc(country, "IdentificationCode", "TR")
        cbc(country, "Name", "Türkiye")
    response = cac(root, "DocumentResponse")
    header = cac(response, "Response")
    cbc(header, "ReferenceID", str(uuid.uuid4()))
    cbc(header, "ResponseCode", "S_APR")
    cbc(header, "Description", "SystemApplicationResponse")
    reference = cac(response, "DocumentReference")
    cbc(reference, "ID", answered.instance_id)
    cbc(reference, "IssueDate", now.strftime("%Y-%m-%d"))
    cbc(reference, "DocumentTypeCode", answered.type)
    cbc(reference, "DocumentType", answered.type)
    line = cac(response, "LineResponse")
    line_reference = cac(line, "LineReference")
    cbc(line_reference, "LineID", "0")
    cbc(cac(line_reference, "DocumentReference"), "ID", answered.instance_id).getparent().append(
        _text(etree.Element(f"{{{CBC}}}IssueDate"), now.strftime("%Y-%m-%d"))
    )
    line_response = cac(line, "Response")
    cbc(line_response, "ReferenceID", str(uuid.uuid4()))
    cbc(line_response, "ResponseCode", str(code))
    cbc(line_response, "Description", description or STATUS[code])
    return build([etree.tostring(root)], SYSTEM, answered.receiver, answered.sender)


def _text(node, text: str):
    node.text = text
    return node


# Reading ----------------------------------------------------------------------------------------


def open_package(file_name: str, data: bytes) -> Zarf:
    """The zarf inside a received ZIP, checked as GİB's Merkez checks it; a failed check raises
    ``ZarfError`` with the status code to answer with. The MD5 is checked by the web service."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ZarfError(1110) from None
    with archive:
        names = archive.namelist()
        if len(names) != 1:
            raise ZarfError(1131)
        try:
            xml = archive.read(names[0])
        except (zipfile.BadZipFile, RuntimeError, OSError):
            raise ZarfError(1130) from None
    if not names[0].lower().endswith(".xml"):
        raise ZarfError(1132)
    errors = validate(xml)
    if errors:
        raise ZarfError(1160, errors[0])
    zarf = read(xml)
    if Path(names[0]).stem != zarf.instance_id:
        raise ZarfError(1133)
    if Path(file_name).stem != zarf.instance_id:
        raise ZarfError(1142)
    return zarf


def validate(xml: bytes) -> list[str]:
    """XSD errors of a zarf (header and the documents in it); empty when valid."""
    try:
        tree = etree.parse(io.BytesIO(xml))
    except etree.XMLSyntaxError as e:
        raise ZarfError(1140, str(e)) from None
    schema = _schema()
    if schema.validate(tree):
        return []
    return [f"{error.line}: {error.message}" for error in schema.error_log]


def read(xml: bytes) -> Zarf:
    """The header and documents of a zarf; each document is returned as standalone XML, as its
    signature was made over it."""
    try:
        root, declared = _parse_with_declarations(xml)
    except etree.XMLSyntaxError as e:
        raise ZarfError(1140, str(e)) from None
    header = root.find(f"{{{SH}}}StandardBusinessDocumentHeader")
    identification = header.find(f"{{{SH}}}DocumentIdentification") if header is not None else None
    instance_id = identification.findtext(f"{{{SH}}}InstanceIdentifier") if identification is not None else None
    if not instance_id:
        raise ZarfError(1141)
    elements = root.find(f"{{{EF}}}Package/Elements")
    if elements is None or elements.find("ElementList") is None:
        raise ZarfError(1140, "Package/Elements")
    return Zarf(
        instance_id=instance_id.strip(),
        type=identification.findtext(f"{{{SH}}}Type"),
        sender=_party(header.find(f"{{{SH}}}Sender")),
        receiver=_party(header.find(f"{{{SH}}}Receiver")),
        element_type=elements.findtext("ElementType"),
        created=identification.findtext(f"{{{SH}}}CreationDateAndTime"),
        documents=[_standalone(document, declared) for document in elements.find("ElementList")],
    )


def responses(zarf: Zarf) -> list[Response]:
    """The status lines of a system response zarf (SYSTEMENVELOPE)."""
    found = []
    for document in zarf.documents:
        root = etree.fromstring(document)
        for answer in root.iterfind(f"{{{CAC}}}DocumentResponse"):
            reference = answer.find(f"{{{CAC}}}DocumentReference")
            for line in answer.iterfind(f"{{{CAC}}}LineResponse/{{{CAC}}}Response"):
                code = int(line.findtext(f"{{{CBC}}}ResponseCode"))
                found.append(
                    Response(
                        envelope_id=reference.findtext(f"{{{CBC}}}ID").strip(),
                        envelope_type=reference.findtext(f"{{{CBC}}}DocumentTypeCode"),
                        code=code,
                        description=(line.findtext(f"{{{CBC}}}Description") or STATUS.get(code, "")).strip(),
                    )
                )
    return found


def _parse_with_declarations(xml: bytes):
    """The parsed zarf, and for each element the namespace prefixes declared on it in the text."""
    declared, pending = {}, []
    events = etree.iterparse(io.BytesIO(xml), events=("start-ns", "start"), remove_comments=False)
    for event, item in events:
        if event == "start-ns":
            pending.append(item[0])
        else:
            declared[item] = pending
            pending = []
    return events.root, declared


def _standalone(document, declared: dict) -> bytes:
    """A document of the zarf as it was signed: without the zarf's namespace declarations it
    inherits (inclusive C14N would count them), keeping every declaration it made itself."""
    own = {prefix for node in document.iter() for prefix in declared.get(node, [])}
    copy = deepcopy(document)
    etree.cleanup_namespaces(copy, keep_ns_prefixes=[prefix for prefix in own if prefix])
    return etree.tostring(copy)


def _party(node) -> Party:
    contacts = {
        contact.findtext(f"{{{SH}}}ContactTypeIdentifier"): contact.findtext(f"{{{SH}}}Contact")
        for contact in node.iterfind(f"{{{SH}}}ContactInformation")
    }
    return Party(alias=node.findtext(f"{{{SH}}}Identifier"), tax_id=contacts.get("VKN_TCKN", ""), title=contacts.get("UNVAN", ""))


_SCHEMA = None


def _schema() -> etree.XMLSchema:
    global _SCHEMA
    if _SCHEMA is None:
        _SCHEMA = etree.XMLSchema(etree.parse(str(ENVELOPE_XSD)))
    return _SCHEMA
