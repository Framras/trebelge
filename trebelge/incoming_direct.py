# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Incoming e-Fatura of Doğrudan Entegrasyon ("TR GIB Gelen Fatura").

The posta kutusu (trebelge.postbox) stores each invoice of a checked zarf here. A TICARIFATURA is
answered with KABUL or RED within 8 days of its arrival: the application response is built from
the invoice, signed with the company's Sunucu İmzası and sent from our posta kutusu (PK) to the
supplier's gönderici birimi (GB) in a POSTBOXENVELOPE. Merkez's system response to that zarf
comes back to the posta kutusu; a failure makes the invoice answerable again.
"""

from __future__ import annotations

import copy
import uuid

import frappe
from frappe import _
from frappe.utils import add_days, flt, get_datetime, now_datetime
from lxml import etree

from trebelge import zarf

DOCTYPE = "TR GIB Gelen Fatura"
ANSWER_PROFILE = "TICARIFATURA"
ANSWER_DAYS = 8
ANSWER_STATUS = {"KABUL": "Kabul Edildi", "RED": "Reddedildi"}
INV = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
APR = "urn:oasis:names:specification:ubl:schema:xsd:ApplicationResponse-2"
EXT = "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2"
CAC, CBC = zarf.CAC, zarf.CBC


def store(received: zarf.Zarf, envelope: str, company: str, ubl_invoices: list[str]) -> None:
    """One TR GIB Gelen Fatura for each invoice of a received zarf (already read by trebelge)."""
    for document, ubl_invoice in zip(received.documents, ubl_invoices, strict=True):
        root = etree.fromstring(document)
        supplier = root.find(f"{{{CAC}}}AccountingSupplierParty/{{{CAC}}}Party")
        tax_id = _party_id(supplier)
        currency = root.findtext(f"{{{CBC}}}DocumentCurrencyCode")
        frappe.get_doc(
            {
                "doctype": DOCTYPE,
                "uuid": ubl_invoice,
                "company": company,
                "invoice_number": root.findtext(f"{{{CBC}}}ID"),
                "issue_date": root.findtext(f"{{{CBC}}}IssueDate"),
                "profile_id": root.findtext(f"{{{CBC}}}ProfileID"),
                "invoice_type_code": root.findtext(f"{{{CBC}}}InvoiceTypeCode"),
                "supplier_name": _party_name(supplier),
                "sender_vkn": tax_id,
                "supplier": frappe.db.get_value("Supplier", {"tax_id": tax_id, "disabled": 0}) if tax_id else None,
                "payable_amount": flt(root.findtext(f"{{{CAC}}}LegalMonetaryTotal/{{{CBC}}}PayableAmount")),
                "currency": currency if currency and frappe.db.exists("Currency", currency) else None,
                "sender_alias": received.sender.alias,
                "envelope_id": envelope,
                "ubl_invoice": ubl_invoice,
                "received_on": now_datetime(),
                "status": "Alındı",
            }
        ).insert(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def answer_invoice(name: str, answer: str, description: str | None = None) -> str:
    """Queue KABUL or RED for an incoming TICARIFATURA; it is signed and sent on a worker."""
    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("write")
    description = (description or "").strip() or None
    if answer not in ANSWER_STATUS:
        frappe.throw(_("Yanıt KABUL veya RED olmalı."))
    if doc.profile_id != ANSWER_PROFILE:
        frappe.throw(_("Yalnız ticari faturaya (TICARIFATURA) yanıt verilir; bu fatura {0}.").format(doc.profile_id))
    if doc.status != "Alındı":
        frappe.throw(_("{0} durumundaki faturaya yanıt verilemez.").format(doc.status))
    if answer == "RED" and not description:
        frappe.throw(_("Red için gerekçe yazın."))
    deadline = add_days(get_datetime(doc.received_on), ANSWER_DAYS)
    if now_datetime() > deadline:
        frappe.throw(
            _("Yanıt süresi {0} tarihinde doldu (8 gün); fatura sistem üzerinden yanıtlanamaz.").format(
                frappe.format(deadline, {"fieldtype": "Datetime"})
            )
        )
    doc.update({"status": "Yanıt Kuyrukta", "answer": answer, "answer_description": description, "answer_error": None})
    doc.save(ignore_permissions=True)
    frappe.enqueue("trebelge.incoming_direct.send_answer", queue="long", name=doc.name, enqueue_after_commit=True)
    return doc.status


def send_answer(name: str) -> None:
    """Sign and send a queued KABUL / RED to Merkez (background job)."""
    from trebelge import direct, signing, xades
    from trebelge.integrators import SETTINGS_DOCTYPE

    doc = frappe.get_doc(DOCTYPE, name)
    if doc.status != "Yanıt Kuyrukta":
        return
    try:
        settings = frappe.db.get_value(
            SETTINGS_DOCTYPE, {"company": doc.company}, ["efatura_postbox_alias", "direct_environment"], as_dict=True
        )
        company_tax_id = (frappe.get_cached_value("Company", doc.company, "tax_id") or "").strip()
        unsigned = application_response(_invoice_xml(doc), doc.answer, doc.answer_description)
        with signing.server_signer(doc.company) as signer:
            signed = xades.sign(unsigned, signer)
        envelope = zarf.build(
            [signed],
            zarf.POSTBOX,
            zarf.Party(settings.efatura_postbox_alias, company_tax_id, frappe.get_cached_value("Company", doc.company, "company_name")),
            zarf.Party(doc.sender_alias, doc.sender_vkn, doc.supplier_name or ""),
        )
        file_name, data, md5 = zarf.package(envelope)
        direct.send_document(direct.MERKEZ[settings.direct_environment or "Test"], file_name, data, md5)
    except Exception as e:
        frappe.log_error(title=_("Doğrudan Entegrasyon yanıtı: {0}").format(doc.name))
        doc.update({"status": "Alındı", "answer": None, "answer_error": str(e) or type(e).__name__})
        doc.save(ignore_permissions=True)
        return
    doc.update(
        {
            "status": ANSWER_STATUS[doc.answer],
            "answered_on": now_datetime(),
            "answer_envelope_id": envelope.instance_id,
            "answer_error": None,
        }
    )
    doc.save(ignore_permissions=True)
    frappe.get_doc(
        {
            "doctype": "File",
            "file_name": f"{doc.invoice_number}-{doc.answer}.xml",
            "attached_to_doctype": DOCTYPE,
            "attached_to_name": doc.name,
            "is_private": 1,
            "content": signed,
        }
    ).insert(ignore_permissions=True)


def answer_failed(envelope_id: str, code: int, description: str) -> bool:
    """Merkez refused the zarf of one of our answers: the invoice may be answered again."""
    name = frappe.db.get_value(DOCTYPE, {"answer_envelope_id": envelope_id})
    if not name:
        return False
    doc = frappe.get_doc(DOCTYPE, name)
    doc.update({"status": "Alındı", "answer": None, "answer_error": f"{code} {description}"})
    doc.save(ignore_permissions=True)
    return True


def application_response(invoice: bytes, code: str, description: str | None = None) -> bytes:
    """The unsigned KABUL / RED to ``invoice`` (UBL 2.1, TICARIFATURA), from its customer to its
    supplier; both parties are copied from the invoice."""
    source = etree.fromstring(invoice)
    customer = source.find(f"{{{CAC}}}AccountingCustomerParty/{{{CAC}}}Party")
    supplier = source.find(f"{{{CAC}}}AccountingSupplierParty/{{{CAC}}}Party")
    today = now_datetime()
    signature_id = f"Signature_{uuid.uuid4()}"

    root = etree.Element(f"{{{APR}}}ApplicationResponse", nsmap={None: APR, "cac": CAC, "cbc": CBC, "ext": EXT})
    etree.SubElement(etree.SubElement(etree.SubElement(root, f"{{{EXT}}}UBLExtensions"), f"{{{EXT}}}UBLExtension"), f"{{{EXT}}}ExtensionContent")
    for tag, value in (
        ("UBLVersionID", "2.1"),
        ("CustomizationID", "TR1.2"),
        ("ProfileID", ANSWER_PROFILE),
        ("ID", str(uuid.uuid4())),
        ("UUID", str(uuid.uuid4())),
        ("IssueDate", today.strftime("%Y-%m-%d")),
        ("IssueTime", today.strftime("%H:%M:%S")),
    ):
        _cbc(root, tag, value)
    signature = _cac(root, "Signature")
    _cbc(signature, "ID", _party_id(customer)).set("schemeID", "VKN_TCKN")
    signature.append(_as(customer, "SignatoryParty"))
    _cbc(_cac(_cac(signature, "DigitalSignatureAttachment"), "ExternalReference"), "URI", f"#{signature_id}")
    root.append(_as(customer, "SenderParty"))
    root.append(_as(supplier, "ReceiverParty"))

    response = _cac(root, "DocumentResponse")
    header = _cac(response, "Response")
    _cbc(header, "ReferenceID", str(uuid.uuid4()))
    _cbc(header, "ResponseCode", code)
    _cbc(header, "Description", description or code)
    reference = _cac(response, "DocumentReference")
    _cbc(reference, "ID", source.findtext(f"{{{CBC}}}UUID"))
    _cbc(reference, "IssueDate", source.findtext(f"{{{CBC}}}IssueDate"))
    _cbc(reference, "DocumentTypeCode", source.findtext(f"{{{CBC}}}InvoiceTypeCode"))
    _cbc(reference, "DocumentType", source.findtext(f"{{{CBC}}}InvoiceTypeCode"))
    line = _cac(response, "LineResponse")
    _cbc(_cac(line, "LineReference"), "LineID", "1")
    line_response = _cac(line, "Response")
    _cbc(line_response, "ReferenceID", str(uuid.uuid4()))
    _cbc(line_response, "ResponseCode", code)
    _cbc(line_response, "Description", description or code)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


@frappe.whitelist(methods=["POST"])
def make_purchase_invoice(name: str) -> str:
    """A draft Purchase Invoice from the incoming e-Fatura, linked to it; returns its name."""
    from trebelge.incoming_purchase import purchase_invoice_from_ubl

    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("write")
    frappe.has_permission("Purchase Invoice", "create", throw=True)
    if doc.purchase_invoice and frappe.db.exists("Purchase Invoice", {"name": doc.purchase_invoice, "docstatus": ["<", 2]}):
        frappe.throw(_("Bu e-faturadan zaten alış faturası oluşturuldu: {0}.").format(doc.purchase_invoice))
    supplier = doc.supplier or frappe.db.get_value("Supplier", {"tax_id": doc.sender_vkn, "disabled": 0})
    if not supplier:
        frappe.throw(_("Gönderen ({0}) bir tedarikçiyle eşleşmedi; VKN/TCKN'si bu olan tedarikçiyi oluşturun.").format(doc.sender_vkn))
    pi = purchase_invoice_from_ubl(doc.ubl_invoice, doc.company, supplier)
    doc.update({"supplier": supplier, "purchase_invoice": pi.name})
    doc.save(ignore_permissions=True)
    return pi.name


def _invoice_xml(doc) -> bytes:
    """The invoice as received: from the zarf kept on its TR GIB Gelen Zarf."""
    from trebelge import postbox

    envelope = frappe.get_doc(postbox.RECORD, doc.envelope_id)
    received = zarf.open_package(f"{envelope.envelope_id}.zip", postbox._zip(envelope))
    for document in received.documents:
        if etree.fromstring(document).findtext(f"{{{CBC}}}UUID") == doc.uuid:
            return document
    frappe.throw(_("Fatura {0} zarfında bulunamadı.").format(doc.envelope_id))


def _as(party, tag: str):
    node = copy.deepcopy(party)
    node.tag = f"{{{CAC}}}{tag}"
    return node


def _party_id(party) -> str:
    for scheme in ("VKN", "TCKN"):
        value = party.findtext(f"{{{CAC}}}PartyIdentification/{{{CBC}}}ID[@schemeID='{scheme}']")
        if value:
            return value.strip()
    return ""


def _party_name(party) -> str:
    name = party.findtext(f"{{{CAC}}}PartyName/{{{CBC}}}Name")
    if name:
        return name.strip()
    person = party.find(f"{{{CAC}}}Person")
    if person is None:
        return ""
    return " ".join(filter(None, (person.findtext(f"{{{CBC}}}FirstName"), person.findtext(f"{{{CBC}}}FamilyName"))))


def _cac(parent, tag: str):
    return etree.SubElement(parent, f"{{{CAC}}}{tag}")


def _cbc(parent, tag: str, text: str | None):
    node = etree.SubElement(parent, f"{{{CBC}}}{tag}")
    node.text = text
    return node
