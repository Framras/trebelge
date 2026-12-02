# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The posta kutusu of Doğrudan Entegrasyon: the web service GİB's Merkez calls.

The company gives GİB this address in its Test/Canlı Tanım Formu::

    https://<site>/api/method/trebelge.postbox.efatura

It serves the same two operations as Merkez (EFatura.wsdl, Ek-3):

- ``sendDocument``: Merkez delivers a zipped zarf. The MD5, the file name and the zarf ID are
  checked (faults 2000, 2006, 2001), the ZIP is kept on a "TR GIB Gelen Zarf" record and a job
  processes it:
  - SENDERENVELOPE (invoices to one of our companies): the zarf is checked as Merkez checks it,
    every invoice's XAdES signature is verified (Merkez does not) and GİB's schematron run; the
    invoices are stored as UBL TR Invoice and listed as TR GIB Gelen Fatura, and a system
    response (1200, or the failure code) is sent back to Merkez.
  - SYSTEMENVELOPE: the answers to the zarfs we sent (trebelge.direct) update their records.
  - SENDERENVELOPE of e-İrsaliye: stored as UBL TR Despatch Advice and listed as TR GIB Gelen
    Irsaliye, to be answered with an İrsaliye Yanıtı.
  - POSTBOXENVELOPE of İrsaliye Yanıtı: the customer's answer to an e-İrsaliye we sent, kept on
    its TR GIB Dogrudan Gonderim (KABUL, RED or KISMİ KABUL, with the totals).
  - POSTBOXENVELOPE: KABUL / RED to the invoices we sent. Signatures and schematron are checked
    as for invoices; the first answer to an invoice is kept on its TR GIB Dogrudan Gonderim.
- ``getApplicationResponse``: Merkez asks for the system response of a zarf it delivered.

Only the IPs in the site config key ``trebelge_gib_ips`` (GİB's Merkez; addresses or networks)
may call it; with the key unset every call is refused.
"""

from __future__ import annotations

import base64
import email
import email.policy
import hashlib
import ipaddress
import re

import frappe
from frappe import _
from frappe.utils import flt, now_datetime
from lxml import etree
from werkzeug.wrappers import Response

from trebelge import direct, zarf
from trebelge.integrators import SETTINGS_DOCTYPE

RECORD = "TR GIB Gelen Zarf"
SOAP = direct.SOAP
EF = direct.EF
XOP = "http://www.w3.org/2004/08/xop/include"
ANSWERS = ("KABUL", "RED")
MERKEZ_ALIAS = "GIB"  # sender of the system responses Merkez itself makes
GUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
FAULTS = {
    2000: "OZET DEGERLER ESIT DEGIL",
    2001: "ZARF ID SISTEMDE MEVCUT",
    2004: "ZARF ID BULUNAMADI",
    2005: "SISTEM HATASI",
    2006: "GECERSIZ ZARF ADI",
}


# The web service -------------------------------------------------------------------------------


@frappe.whitelist(allow_guest=True, methods=["POST"])
def efatura() -> Response:
    """The posta kutusu endpoint GİB's Merkez calls (SOAP 1.2, plain or MTOM)."""
    request = frappe.local.request
    status, body = handle(request.headers.get("Content-Type", ""), request.get_data(), frappe.local.request_ip)
    return Response(body, status=status, content_type="application/soap+xml; charset=utf-8")


def handle(content_type: str, body: bytes, ip: str | None) -> tuple[int, bytes]:
    """One SOAP call: (HTTP status, SOAP response)."""
    if not _allowed(ip):
        return 403, _fault(2005, f"{FAULTS[2005]} (IP {ip})")
    try:
        operation, attachments = _read(content_type, body)
        name = etree.QName(operation).localname
        if name == "documentRequest":
            return 200, _receive(operation, attachments)
        if name == "getAppRespRequest":
            return 200, _application_response(operation)
        return 500, _fault(2005, f"{FAULTS[2005]} ({name})")
    except direct.GibFault as fault:
        return 500, _fault(fault.code, str(fault).split(" ", 1)[-1])
    except Exception:
        frappe.log_error(title=_("Doğrudan Entegrasyon posta kutusu"))
        return 500, _fault(2005, FAULTS[2005])


def _allowed(ip: str | None) -> bool:
    if not ip:
        return False
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for allowed in frappe.conf.get("trebelge_gib_ips") or []:
        try:
            if address in ipaddress.ip_network(allowed, strict=False):
                return True
        except ValueError:
            continue
    return False


def _read(content_type: str, body: bytes):
    """The operation element of the SOAP body, and MTOM attachments by Content-ID."""
    attachments: dict[str, bytes] = {}
    envelope = body
    if content_type.lower().startswith("multipart/"):
        message = email.message_from_bytes(
            f"Content-Type: {content_type}\r\n\r\n".encode() + body, policy=email.policy.HTTP
        )
        parts = list(message.iter_parts())
        envelope = parts[0].get_payload(decode=True)
        for part in parts[1:]:
            cid = (part.get("Content-ID") or "").strip().strip("<>")
            attachments[cid] = part.get_payload(decode=True)
    root = etree.fromstring(envelope)
    body_node = root.find(f"{{{SOAP}}}Body")
    if body_node is None or not len(body_node):
        raise direct.GibFault(2005, f"{FAULTS[2005]} (SOAP)")
    return body_node[0], attachments


def _binary(node, attachments: dict[str, bytes]) -> bytes:
    include = node.find(f"{{{XOP}}}Include")
    if include is not None:
        cid = include.get("href", "").removeprefix("cid:")
        from urllib.parse import unquote

        return attachments[unquote(cid)]
    return base64.b64decode("".join((node.text or "").split()))


def _receive(request, attachments) -> bytes:
    file_name = (request.findtext("fileName") or "").strip()
    data = _binary(request.find("binaryData"), attachments)
    md5 = hashlib.md5(data).hexdigest()
    if (request.findtext("hash") or "").strip().lower() != md5:
        raise direct.GibFault(2000, FAULTS[2000])
    envelope_id = file_name[:-4] if file_name.lower().endswith(".zip") else ""
    if not GUID.match(envelope_id):
        raise direct.GibFault(2006, FAULTS[2006])
    if frappe.db.exists(RECORD, envelope_id):
        raise direct.GibFault(2001, FAULTS[2001])
    record = frappe.get_doc({"doctype": RECORD, "envelope_id": envelope_id, "status": "Alındı", "status_code": 1000})
    record.insert(ignore_permissions=True)
    frappe.get_doc(
        {
            "doctype": "File",
            "file_name": file_name,
            "attached_to_doctype": RECORD,
            "attached_to_name": record.name,
            "is_private": 1,
            "content": data,
        }
    ).insert(ignore_permissions=True)
    frappe.enqueue("trebelge.postbox.process", queue="long", record=record.name, enqueue_after_commit=True)
    answer = etree.Element(f"{{{EF}}}documentResponse", nsmap={"ef": EF})
    etree.SubElement(answer, "msg").text = "ZARF BASARIYLA ALINDI"
    etree.SubElement(answer, "hash").text = md5
    return _envelope(answer)


def _application_response(request) -> bytes:
    envelope_id = (request.findtext("instanceIdentifier") or "").strip()
    name = frappe.db.exists(RECORD, envelope_id)
    if not name:
        raise direct.GibFault(2004, FAULTS[2004])
    record = frappe.get_doc(RECORD, name)
    xml = record.system_response
    if not xml:  # not processed yet: still in our queue
        answered = zarf.Zarf(record.envelope_id, record.envelope_type or zarf.SENDER, _party(record, "sender"), _party(record, "receiver"), "", "")
        xml = zarf.to_xml(zarf.system_response(answered, 1100)).decode()
    answer = etree.Element(f"{{{EF}}}getAppRespResponse", nsmap={"ef": EF})
    etree.SubElement(answer, "applicationResponse").text = xml
    return _envelope(answer)


def _envelope(content) -> bytes:
    envelope = etree.Element(f"{{{SOAP}}}Envelope", nsmap={"soap": SOAP})
    etree.SubElement(envelope, f"{{{SOAP}}}Body").append(content)
    return etree.tostring(envelope, xml_declaration=True, encoding="UTF-8")


def _fault(code: int, message: str) -> bytes:
    fault = etree.Element(f"{{{SOAP}}}Fault", nsmap={"soap": SOAP})
    etree.SubElement(etree.SubElement(fault, f"{{{SOAP}}}Code"), f"{{{SOAP}}}Value").text = "soap:Receiver"
    etree.SubElement(etree.SubElement(fault, f"{{{SOAP}}}Reason"), f"{{{SOAP}}}Text").text = message
    detail = etree.SubElement(etree.SubElement(fault, f"{{{SOAP}}}Detail"), f"{{{EF}}}EFaturaFault", nsmap={"ef": EF})
    etree.SubElement(detail, "code").text = str(code)
    etree.SubElement(detail, "msg").text = message
    return _envelope(fault)


# Processing (background job) -------------------------------------------------------------------


def process(record: str) -> None:
    """Check a received zarf, act on it and (unless it is a system response) answer it."""
    doc = frappe.get_doc(RECORD, record)
    if doc.status != "Alındı":
        return
    data = _zip(doc)
    try:
        received = zarf.open_package(f"{doc.envelope_id}.zip", data)
    except zarf.ZarfError as e:
        received = _header_only(data, doc.envelope_id)
        _finish(doc, received, e.code, str(e))
        return
    doc.update(
        {
            "envelope_type": received.type,
            "element_type": received.element_type,
            "document_count": len(received.documents),
            "sender_alias": received.sender.alias,
            "sender_tax_id": received.sender.tax_id,
            "sender_title": received.sender.title,
            "receiver_alias": received.receiver.alias,
            "receiver_tax_id": received.receiver.tax_id,
            "company": _company(received),
        }
    )
    if received.type == zarf.SYSTEM:
        _system_responses(received)
        doc.update({"status": "İşlendi", "status_code": 1200, "status_description": zarf.STATUS[1200]})
        doc.save(ignore_permissions=True)  # a system response is not answered (Ek-2 §4.3)
        return
    if not doc.company:
        _finish(doc, received, 1181, zarf.STATUS[1181])
        return
    code, detail = _verify(received)
    if code != 1200:
        _finish(doc, received, code, detail)
        return
    if received.type == zarf.SENDER and received.element_type == "DESPATCHADVICE":
        from trebelge import incoming_direct
        from trebelge.incoming import read_despatch

        ubl_despatches = [read_despatch(document) for document in received.documents]
        incoming_direct.store_despatches(received, doc.name, doc.company, ubl_despatches)
        doc.documents = "\n".join(ubl_despatches)
    elif received.type == zarf.SENDER:
        from trebelge import incoming_direct

        ubl_invoices = _store_invoices(received)
        incoming_direct.store(received, doc.name, doc.company, ubl_invoices)
        doc.documents = "\n".join(ubl_invoices)
    elif received.type == zarf.POSTBOX and received.element_type == "APPLICATIONRESPONSE":
        doc.documents = "\n".join(_answers(received))
    elif received.type == zarf.POSTBOX and received.element_type == "RECEIPTADVICE":
        doc.documents = "\n".join(_receipts(received))
    _finish(doc, received, 1200, zarf.STATUS[1200])


def _verify(received: zarf.Zarf) -> tuple[int, str]:
    """Merkez does not verify signatures: every document's is, then GİB's schematron runs. One
    failing document makes the whole zarf fail (Ek-2 §1)."""
    from trebelge import xades
    from trebelge.gib_validation import validate_schematron

    for document in received.documents:
        try:
            xades.verify(document)
        except xades.SignatureError as e:
            return 1177, f"{zarf.STATUS[1177]}: {e}"
        problems = validate_schematron(document)
        if problems:
            return 1150, f"{zarf.STATUS[1150]}: {problems[0].message}"
    return 1200, ""


def _store_invoices(received: zarf.Zarf) -> list[str]:
    from trebelge.incoming import read_invoice

    return [read_invoice(document) for document in received.documents]


def _answers(received: zarf.Zarf) -> list[str]:
    """KABUL / RED from our customers: the first answer to an invoice counts (Ek-2), and only
    from the customer it was sent to. Returns the ETTNs answered."""
    answered = []
    for document in received.documents:
        root = etree.fromstring(document)
        response = root.find(f"{{{zarf.CAC}}}DocumentResponse")
        code = (response.findtext(f"{{{zarf.CAC}}}Response/{{{zarf.CBC}}}ResponseCode") or "").strip()
        ettn = (response.findtext(f"{{{zarf.CAC}}}DocumentReference/{{{zarf.CBC}}}ID") or "").strip()
        sender = (root.findtext(f"{{{zarf.CAC}}}SenderParty/{{{zarf.CAC}}}PartyIdentification/{{{zarf.CBC}}}ID") or "").strip()
        name = frappe.db.get_value(direct.RECORD, {"ettn": ettn}) if ettn else None
        if code not in ANSWERS or not name:
            continue
        sent = frappe.get_doc(direct.RECORD, name)
        if sent.answer or sender != (frappe.db.get_value("Customer", sent.customer, "tax_id") or "").strip():
            continue
        note = response.findtext(f"{{{zarf.CAC}}}Response/{{{zarf.CBC}}}Description") or ""
        sent.update({"answer": code, "answer_note": note.strip(), "answered_at": now_datetime()})
        sent.save(ignore_permissions=True)
        frappe.get_doc(
            {
                "doctype": "File",
                "file_name": f"{sent.invoice_number}-{code}.xml",
                "attached_to_doctype": direct.RECORD,
                "attached_to_name": sent.name,
                "is_private": 1,
                "content": document,
            }
        ).insert(ignore_permissions=True)
        answered.append(ettn)
    return answered


def _receipts(received: zarf.Zarf) -> list[str]:
    """İrsaliye Yanıtı from our customers to the e-İrsaliye we sent: the first one counts, and only
    from the customer it was sent to. Returns the ETTNs answered."""
    answered = []
    for document in received.documents:
        root = etree.fromstring(document)
        # The answered e-İrsaliye by its number (as UBL-TR gives it), else by its ETTN.
        reference = (root.findtext(f"{{{zarf.CAC}}}DespatchDocumentReference/{{{zarf.CBC}}}ID") or "").strip()
        sender = (
            root.findtext(f"{{{zarf.CAC}}}DeliveryCustomerParty/{{{zarf.CAC}}}Party/{{{zarf.CAC}}}PartyIdentification/{{{zarf.CBC}}}ID")
            or ""
        ).strip()
        name = reference and (
            frappe.db.get_value(direct.RECORD, {"invoice_number": reference, "delivery_note": ["is", "set"]})
            or frappe.db.get_value(direct.RECORD, {"ettn": reference, "delivery_note": ["is", "set"]})
        )
        if not name:
            continue
        sent = frappe.get_doc(direct.RECORD, name)
        if sent.answer or sender != (frappe.db.get_value("Customer", sent.customer, "tax_id") or "").strip():
            continue
        totals = dict.fromkeys(("Received", "Short", "Rejected", "Oversupply"), 0.0)
        for line in root.findall(f"{{{zarf.CAC}}}ReceiptLine"):
            for kind in totals:
                totals[kind] += flt(line.findtext(f"{{{zarf.CBC}}}{kind}Quantity"))
        if not (totals["Short"] or totals["Rejected"]):
            answer = "KABUL"
        elif not totals["Received"]:
            answer = "RED"
        else:
            answer = "KISMİ KABUL"
        note = _("Kabul: {0}, Eksik: {1}, Red: {2}, Fazla: {3}").format(
            *(frappe.format(totals[kind], {"fieldtype": "Float"}) for kind in totals)
        )
        sent.update({"answer": answer, "answer_note": note, "answered_at": now_datetime()})
        sent.save(ignore_permissions=True)
        frappe.get_doc(
            {
                "doctype": "File",
                "file_name": f"{sent.invoice_number}-YANIT.xml",
                "attached_to_doctype": direct.RECORD,
                "attached_to_name": sent.name,
                "is_private": 1,
                "content": document,
            }
        ).insert(ignore_permissions=True)
        answered.append(sent.ettn)
    return answered


def _system_responses(received: zarf.Zarf) -> None:
    """The answers to our zarfs: from the receiver's posta kutusu 1200 means delivered; from
    Merkez the code is its own status of the zarf."""
    from_receiver = received.sender.alias != MERKEZ_ALIAS
    for line in zarf.responses(received):
        name = frappe.db.get_value(direct.RECORD, {"envelope_id": line.envelope_id})
        if not name:
            if direct.outcome(line.code) == "Hata":  # perhaps the zarf of one of our KABUL / RED
                from trebelge import incoming_direct

                incoming_direct.answer_failed(line.envelope_id, line.code, line.description)
            continue
        sent = frappe.get_doc(direct.RECORD, name)
        if from_receiver and line.code == 1200:
            status = "Tamamlandı"
        elif from_receiver:
            status = "Hata"  # Merkez marks it 1230: it may be sent again
        else:
            status = direct.outcome(line.code)
        if sent.status == "Tamamlandı" and status != "Tamamlandı":
            continue  # a late answer does not undo a completed send
        sent.update({"status": status, "status_code": line.code, "status_description": line.description})
        sent.save(ignore_permissions=True)


def _finish(doc, received: zarf.Zarf, code: int, detail: str) -> None:
    """Record the result and send the system response to Merkez."""
    response = zarf.system_response(received, code, detail[:500] if detail else None)
    doc.update(
        {
            "status": "İşlendi" if code == 1200 else "Hata",
            "status_code": code,
            "status_description": (detail or zarf.STATUS[code])[:140],
            "system_response": zarf.to_xml(response).decode(),
        }
    )
    doc.save(ignore_permissions=True)
    send_response(doc.name, response)


def send_response(record: str, response: zarf.Zarf | None = None) -> None:
    """Send a record's system response to Merkez; kept for a later try when it fails."""
    doc = frappe.get_doc(RECORD, record)
    if response is None:
        response = zarf.read(doc.system_response.encode())
    try:
        file_name, data, md5 = zarf.package(response)
        direct.send_document(direct.MERKEZ[_environment(doc.company)], file_name, data, md5)
    except Exception as e:
        doc.db_set("error", str(e) or type(e).__name__)
        return
    doc.db_set({"response_sent": 1, "error": None})


def resend_responses() -> None:
    """Scheduler: system responses Merkez did not get yet."""
    for name in frappe.get_all(RECORD, filters={"response_sent": 0, "system_response": ["is", "set"]}, pluck="name", limit=200):
        send_response(name)


# The alias each kind of zarf is addressed to: documents to the posta kutusu (PK), answers to the
# gönderici birimi (GB).
ADDRESSED_TO = {
    (zarf.SENDER, "INVOICE"): "efatura_postbox_alias",
    (zarf.SENDER, "DESPATCHADVICE"): "eirsaliye_postbox_alias",
    (zarf.POSTBOX, "APPLICATIONRESPONSE"): "efatura_sender_alias",
    (zarf.POSTBOX, "RECEIPTADVICE"): "eirsaliye_sender_alias",
}


def _company(received: zarf.Zarf) -> str | None:
    """Our company the zarf is for, by tax number and the alias that kind of zarf goes to."""
    alias = ADDRESSED_TO.get((received.type, received.element_type))
    if not alias:
        return None
    switch = "direct_eirsaliye" if alias.startswith("eirsaliye") else "direct_efatura"
    for row in frappe.get_all(SETTINGS_DOCTYPE, filters={switch: 1}, fields=["company", alias]):
        if (row.get(alias) or "").strip() != received.receiver.alias:
            continue
        if (frappe.get_cached_value("Company", row.company, "tax_id") or "").strip() == received.receiver.tax_id:
            return row.company
    return None


def _environment(company: str | None) -> str:
    filters = {"company": company} if company else {"direct_efatura": 1}
    return frappe.db.get_value(SETTINGS_DOCTYPE, filters, "direct_environment") or "Test"


def _zip(doc) -> bytes:
    file = frappe.get_doc("File", {"attached_to_doctype": RECORD, "attached_to_name": doc.name, "file_name": f"{doc.envelope_id}.zip"})
    return file.get_content()


def _header_only(data: bytes, envelope_id: str) -> zarf.Zarf:
    """For answering a zarf that failed its checks: its header if it can be read at all."""
    import io
    import zipfile

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return zarf.read(archive.read(archive.namelist()[0]))
    except Exception:
        unknown = zarf.Party("", "")
        return zarf.Zarf(envelope_id, zarf.SENDER, unknown, unknown, "", "")


def _party(record, side: str) -> zarf.Party:
    return zarf.Party(record.get(f"{side}_alias") or "", record.get(f"{side}_tax_id") or "", record.get(f"{side}_title") or "")

