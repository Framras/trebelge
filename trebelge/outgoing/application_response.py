# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Our answer to a received commercial invoice -> UBL TR Application Response -> UBL-TR XML.

The Uygulama Yanıtı (KABUL / RED) is built by trebelge, like the İrsaliye Yanıtı
(``receipt_advice``): its own ETTN and a number from the company's "Uygulama Yanıtı" series; the
integrator signs and transports it. The company (``SenderParty``) answers the invoice's seller
(``ReceiverParty``); the DocumentResponse names the invoice and carries the answer, a RED with
its reason.

GİB's schematron requires: ProfileID TICARIFATURA, one DocumentResponse whose Response has a
ResponseCode from its list, a DocumentReference with DocumentTypeCode and DocumentType, a
cac:Signature, and the parties' VKN with a name (TCKN with a person). Element order follows
UBL-ApplicationResponse-2.1.xsd. The DocumentReference identifies the invoice answered by its
ETTN, with DocumentTypeCode and DocumentType "FATURA", as in answers sent through an integrator's
portal (checked against signed ones). Those also carry optional parts this answer leaves out:
a LineResponse repeating the answer, a Note, and the answer's own XSLT as an attachment.
"""

from __future__ import annotations

import copy
import uuid

import frappe
from frappe import _
from frappe.utils import get_time, now_datetime
from lxml import etree

from trebelge.outgoing.invoice_xml import NS_CAC, NS_CBC, NS_EXT, NS_XSI, _cac, _cbc, _date, _party, _signature, _sub, _time
from trebelge.outgoing.sales_invoice import CUSTOMIZATION_ID, INVOICE_ID, UBL_VERSION, _insert, _supplier_party

PROFILE = "TICARIFATURA"
ANSWERS = ("KABUL", "RED")
# What the DocumentReference says the answered document is (as in answers sent through integrators).
DOCUMENT_TYPE_CODE = DOCUMENT_TYPE = "FATURA"

NS_RESPONSE = "urn:oasis:names:specification:ubl:schema:xsd:ApplicationResponse-2"
NSMAP = {None: NS_RESPONSE, "cac": NS_CAC, "cbc": NS_CBC, "ext": NS_EXT, "xsi": NS_XSI}
SCHEMA_LOCATION = f"{NS_RESPONSE} UBL-ApplicationResponse-2.1.xsd"


def make_ubl_application_response(
    invoice: str, company: str, answer: str, description: str | None, response_id: str, ettn: str | None = None
) -> str:
    """Create the UBL TR Application Response answering the received UBL TR Invoice ``invoice``
    and return its UUID (the answer's ETTN). ``ettn``: the answer's ETTN when it is sent again."""
    if answer not in ANSWERS:
        frappe.throw(_("Yanıt KABUL veya RED olmalı."))
    if answer == "RED" and not (description or "").strip():
        frappe.throw(_("Red için gerekçe yazın."))
    if not INVOICE_ID.match(response_id or ""):
        frappe.throw(_("Uygulama yanıtı numarası {0} geçersiz: 3 karakter, yıl ve 9 haneli sıra.").format(response_id))
    received = frappe.db.get_value("UBL TR Invoice", invoice, ["uuid", "issuedate", "accountingsupplierparty"], as_dict=True)
    if not (received and received.accountingsupplierparty):
        frappe.throw(_("{0} faturasının satıcısı okunamamış.").format(invoice))
    now = now_datetime()
    ettn = ettn or str(uuid.uuid4()).upper()
    notes = [{"note": description.strip()}] if description and description.strip() else []
    if not frappe.db.exists("UBL TR ResponseCode", answer):
        _insert("UBL TR ResponseCode", {"responsecode": answer})
    response = _insert("UBL TR Response", {"referenceid": ettn, "responsecode": answer, "description": notes})
    reference = _insert(
        "UBL TR DocumentReference",
        {"id": received.uuid, "issuedate": received.issuedate, "documenttypecode": DOCUMENT_TYPE_CODE, "documenttype": DOCUMENT_TYPE},
    )
    doc = frappe.get_doc(
        {
            "doctype": "UBL TR Application Response",
            "uuid": ettn,
            "ublversionid": UBL_VERSION,
            "customizationid": CUSTOMIZATION_ID,
            "profileid": PROFILE,
            "id": response_id,
            "issuedate": now.date(),
            "issuetime": get_time(now).strftime("%H:%M:%S"),
            "senderparty": _supplier_party(frappe._dict(company=company, company_address=None)),
            "receiverparty": received.accountingsupplierparty,
            "documentresponse": _insert("UBL TR DocumentResponse", {"response": response, "documentreference": reference}),
        }
    )
    doc.insert(ignore_permissions=True)
    return doc.name


def application_response_xml(name: str, invoice_xml: bytes, get=None) -> bytes:
    """Unsigned UBL-TR ApplicationResponse XML of a UBL TR Application Response. ``invoice_xml``:
    the received invoice, whose seller party is copied as the receiver (as the seller wrote it;
    GİB requires its address, which the UBL TR records may not hold whole). ``get``: reads a
    record (doctype, name); frappe.get_doc unless given."""
    get = get or frappe.get_doc
    doc = get("UBL TR Application Response", name)
    root = etree.Element(f"{{{NS_RESPONSE}}}ApplicationResponse", nsmap=NSMAP)
    root.set(f"{{{NS_XSI}}}schemaLocation", SCHEMA_LOCATION)
    _sub(_sub(_sub(root, "ext", "UBLExtensions"), "ext", "UBLExtension"), "ext", "ExtensionContent")
    for tag, value in (
        ("UBLVersionID", doc.ublversionid),
        ("CustomizationID", doc.customizationid),
        ("ProfileID", doc.profileid),
        ("ID", doc.id),
        ("UUID", doc.uuid),
        ("IssueDate", _date(doc.issuedate)),
        ("IssueTime", _time(doc.issuetime)),
    ):
        _cbc(root, tag, value)
    for note in doc.get("note") or []:
        _cbc(root, "Note", note.note)
    sender = get("UBL TR Party", doc.senderparty)
    _signature(root, sender)
    _party(root, sender, tag="SenderParty")
    root.append(_seller_party(invoice_xml))

    document_response = get("UBL TR DocumentResponse", doc.documentresponse)
    element = _cac(root, "DocumentResponse")
    response = get("UBL TR Response", document_response.response)
    answer = _cac(element, "Response")
    _cbc(answer, "ReferenceID", response.referenceid)
    _cbc(answer, "ResponseCode", response.responsecode)
    for line in response.get("description") or []:
        _cbc(answer, "Description", line.note)
    reference = get("UBL TR DocumentReference", document_response.documentreference)
    referenced = _cac(element, "DocumentReference")
    _cbc(referenced, "ID", reference.id)
    _cbc(referenced, "IssueDate", _date(reference.issuedate))
    _cbc(referenced, "DocumentTypeCode", reference.documenttypecode)
    _cbc(referenced, "DocumentType", reference.documenttype)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def _seller_party(invoice_xml: bytes) -> etree._Element:
    """cac:ReceiverParty: a copy of the invoice's AccountingSupplierParty/Party."""
    from trebelge.visual import PARSER

    party = etree.fromstring(invoice_xml, PARSER).find(f"{{{NS_CAC}}}AccountingSupplierParty/{{{NS_CAC}}}Party")
    if party is None:
        frappe.throw(_("Faturada satıcı (AccountingSupplierParty) yok."))
    receiver = copy.deepcopy(party)
    receiver.tag = f"{{{NS_CAC}}}ReceiverParty"
    return receiver
