# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Incoming e-Fatura ("TR GIB Gelen Fatura") and e-İrsaliye ("TR GIB Gelen Irsaliye") of Doğrudan
Entegrasyon.

The posta kutusu (trebelge.postbox) stores each invoice of a checked zarf here. A TICARIFATURA is
answered with KABUL or RED within 8 days of its arrival: the application response is built from
the invoice, signed with the company's Sunucu İmzası and sent from our posta kutusu (PK) to the
supplier's gönderici birimi (GB) in a POSTBOXENVELOPE. Merkez's system response to that zarf
comes back to the posta kutusu; a failure makes the invoice answerable again.

An e-İrsaliye is answered with an İrsaliye Yanıtı (ReceiptAdvice: received, short, rejected and
oversupplied quantities per line) within 7 days of its actual despatch date; it is numbered in
the company's İrsaliye Yanıtı series, signed and sent the same way, from our e-İrsaliye PK.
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
DESPATCH_DOCTYPE = "TR GIB Gelen Irsaliye"
RECEIPT_DAYS = 7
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
    doc = frappe.get_doc(DOCTYPE, name)
    if doc.status != "Yanıt Kuyrukta":
        return
    try:
        unsigned = application_response(_invoice_xml(doc), doc.answer, doc.answer_description)
        signed, envelope_id = _send_postbox(doc, unsigned, "efatura_postbox_alias")
    except Exception as e:
        frappe.log_error(title=_("Doğrudan Entegrasyon yanıtı: {0}").format(doc.name))
        doc.update({"status": "Alındı", "answer": None, "answer_error": str(e) or type(e).__name__})
        doc.save(ignore_permissions=True)
        return
    doc.update(
        {
            "status": ANSWER_STATUS[doc.answer],
            "answered_on": now_datetime(),
            "answer_envelope_id": envelope_id,
            "answer_error": None,
        }
    )
    doc.save(ignore_permissions=True)
    _attach(doc, f"{doc.invoice_number}-{doc.answer}.xml", signed)


def _send_postbox(doc, unsigned: bytes, postbox_alias: str) -> tuple[bytes, str]:
    """Sign ``unsigned`` with the company's Sunucu İmzası and send it in a POSTBOXENVELOPE from our
    posta kutusu (``postbox_alias``) to the sender of ``doc``; returns the signed XML and zarf ID."""
    from trebelge import direct, signing, xades
    from trebelge.integrators import SETTINGS_DOCTYPE

    settings = frappe.db.get_value(SETTINGS_DOCTYPE, {"company": doc.company}, [postbox_alias, "direct_environment"], as_dict=True)
    company = frappe.get_cached_value("Company", doc.company, ["tax_id", "company_name"], as_dict=True)
    with signing.server_signer(doc.company) as signer:
        signed = xades.sign(unsigned, signer)
    envelope = zarf.build(
        [signed],
        zarf.POSTBOX,
        zarf.Party((settings.get(postbox_alias) or "").strip(), (company.tax_id or "").strip(), company.company_name),
        zarf.Party(doc.sender_alias, doc.sender_vkn, doc.supplier_name or ""),
    )
    file_name, data, md5 = zarf.package(envelope)
    direct.send_document(direct.MERKEZ[settings.direct_environment or "Test"], file_name, data, md5)
    return signed, envelope.instance_id


def _attach(doc, file_name: str, content: bytes) -> None:
    frappe.get_doc(
        {
            "doctype": "File",
            "file_name": file_name,
            "attached_to_doctype": doc.doctype,
            "attached_to_name": doc.name,
            "is_private": 1,
            "content": content,
        }
    ).insert(ignore_permissions=True)


def answer_failed(envelope_id: str, code: int, description: str) -> bool:
    """Merkez refused the zarf of one of our answers (KABUL / RED or İrsaliye Yanıtı): the
    document may be answered again."""
    if name := frappe.db.get_value(DOCTYPE, {"answer_envelope_id": envelope_id}):
        doc = frappe.get_doc(DOCTYPE, name)
        doc.update({"status": "Alındı", "answer": None, "answer_error": f"{code} {description}"})
    elif name := frappe.db.get_value(DESPATCH_DOCTYPE, {"answer_envelope_id": envelope_id}):
        doc = frappe.get_doc(DESPATCH_DOCTYPE, name)
        doc.update({"status": "Alındı", "answer_envelope_id": None, "answer_error": f"{code} {description}"})
    else:
        return False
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


# e-İrsaliye --------------------------------------------------------------------------------------


def store_despatches(received: zarf.Zarf, envelope: str, company: str, ubl_despatches: list[str]) -> None:
    """One TR GIB Gelen Irsaliye for each despatch of a received zarf (already read by trebelge),
    its lines preset as fully received."""
    from trebelge.incoming_purchase import items_by_part_no_for_despatch

    for document, ubl_despatch in zip(received.documents, ubl_despatches, strict=True):
        root = etree.fromstring(document)
        sender = root.find(f"{{{CAC}}}DespatchSupplierParty/{{{CAC}}}Party")
        tax_id = _party_id(sender)
        supplier = frappe.db.get_value("Supplier", {"tax_id": tax_id, "disabled": 0}) if tax_id else None
        items = items_by_part_no_for_despatch(supplier, ubl_despatch) if supplier else {}
        lines = []
        for line in root.findall(f"{{{CAC}}}DespatchLine"):
            quantity = line.find(f"{{{CBC}}}DeliveredQuantity")
            line_id = (line.findtext(f"{{{CBC}}}ID") or "").strip()
            lines.append(
                {
                    "line_id": line_id,
                    "item_name": line.findtext(f"{{{CAC}}}Item/{{{CBC}}}Name"),
                    "item_code": items.get(line_id),
                    "delivered_qty": flt(quantity.text) if quantity is not None else 0,
                    "received_qty": flt(quantity.text) if quantity is not None else 0,
                    "unit": quantity.get("unitCode") if quantity is not None else None,
                }
            )
        frappe.get_doc(
            {
                "doctype": DESPATCH_DOCTYPE,
                "uuid": ubl_despatch,
                "company": company,
                "despatch_number": root.findtext(f"{{{CBC}}}ID"),
                "issue_date": root.findtext(f"{{{CBC}}}IssueDate"),
                "despatch_date": root.findtext(
                    f"{{{CAC}}}Shipment/{{{CAC}}}Delivery/{{{CAC}}}Despatch/{{{CBC}}}ActualDespatchDate"
                ),
                "profile_id": root.findtext(f"{{{CBC}}}ProfileID"),
                "supplier_name": _party_name(sender),
                "sender_vkn": tax_id,
                "supplier": supplier,
                "sender_alias": received.sender.alias,
                "envelope_id": envelope,
                "ubl_despatch": ubl_despatch,
                "received_on": now_datetime(),
                "status": "Alındı",
                "lines": lines,
            }
        ).insert(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def send_receipt(name: str) -> str:
    """Queue the İrsaliye Yanıtı to an incoming e-İrsaliye: numbered now (kept for every later
    attempt), signed and sent on a worker."""
    from trebelge import portal, series

    doc = frappe.get_doc(DESPATCH_DOCTYPE, name)
    doc.check_permission("write")
    if doc.status != "Alındı":
        frappe.throw(_("{0} durumundaki irsaliyeye yanıt gönderilemez.").format(doc.status))
    if not doc.lines:
        frappe.throw(_("İrsaliyenin satırları yok."))
    deadline = add_days(get_datetime(doc.despatch_date or doc.issue_date), RECEIPT_DAYS + 1)  # through the 7th day
    if now_datetime() >= deadline:
        frappe.throw(
            _("İrsaliye yanıtı süresi doldu (fiili sevk tarihinden itibaren 7 gün: {0}).").format(
                frappe.format(doc.despatch_date or doc.issue_date, {"fieldtype": "Date"})
            )
        )
    if not doc.receipt_number:
        from trebelge.integrators import SETTINGS_DOCTYPE

        frappe.db.get_value(SETTINGS_DOCTYPE, {"company": doc.company}, "name", for_update=True)
        today = now_datetime()
        doc.receipt_number = portal.next_number(doc.company, series.get_series(doc.company, series.RECEIPT), today.year, DESPATCH_DOCTYPE)
        doc.receipt_uuid = str(uuid.uuid4()).upper()
    doc.update({"status": "Yanıt Kuyrukta", "answer_error": None})
    doc.save(ignore_permissions=True)
    frappe.enqueue("trebelge.incoming_direct.process_receipt", queue="long", name=doc.name, enqueue_after_commit=True)
    return doc.status


def process_receipt(name: str) -> None:
    """Build, check, sign and send a queued İrsaliye Yanıtı (background job)."""
    from trebelge.outgoing.invoice_xml import validate_unsigned
    from trebelge.outgoing.receipt_advice import make_ubl_receipt
    from trebelge.outgoing.receipt_xml import receipt_xml

    doc = frappe.get_doc(DESPATCH_DOCTYPE, name)
    if doc.status != "Yanıt Kuyrukta":
        return
    savepoint = "trebelge_direct_receipt"
    frappe.db.savepoint(savepoint)
    try:
        if frappe.db.exists("UBL TR Receipt Advice", doc.receipt_uuid):  # left from an earlier attempt
            frappe.delete_doc("UBL TR Receipt Advice", doc.receipt_uuid, force=True, ignore_permissions=True)
        lines = [
            {
                "line_id": line.line_id,
                "received": flt(line.received_qty),
                "short": flt(line.short_qty),
                "rejected": flt(line.rejected_qty),
                "oversupply": flt(line.oversupply_qty),
                "reject_reason": line.reject_reason,
            }
            for line in doc.lines
        ]
        ubl = make_ubl_receipt(doc.ubl_despatch, doc.receipt_number, doc.company, lines, ettn=doc.receipt_uuid)
        xml = receipt_xml(ubl)
        problems, _expected = validate_unsigned(xml, doc.profile_id or "TEMELIRSALIYE")
        if problems:
            frappe.throw("<br>".join(frappe.utils.escape_html(f.message) for f in problems), title=_("GİB doğrulama hataları"))
        signed, envelope_id = _send_postbox(doc, xml, "eirsaliye_postbox_alias")
    except Exception as e:
        frappe.db.rollback(save_point=savepoint)
        frappe.log_error(title=_("Doğrudan Entegrasyon irsaliye yanıtı: {0}").format(doc.name))
        doc.reload()
        doc.update({"status": "Alındı", "answer_error": str(e) or type(e).__name__})
        doc.save(ignore_permissions=True)
        return
    doc.update({"status": "Yanıtlandı", "answered_on": now_datetime(), "answer_envelope_id": envelope_id, "answer_error": None})
    doc.save(ignore_permissions=True)
    _attach(doc, f"{doc.receipt_number}.xml", signed)


@frappe.whitelist(methods=["POST"])
def make_purchase_receipt(name: str, rejected_warehouse: str | None = None) -> str:
    """A draft Purchase Receipt from the incoming e-İrsaliye, linked to it; returns its name."""
    from trebelge.incoming_purchase import purchase_receipt_from_ubl

    doc = frappe.get_doc(DESPATCH_DOCTYPE, name)
    doc.check_permission("write")
    frappe.has_permission("Purchase Receipt", "create", throw=True)
    if doc.purchase_receipt and frappe.db.exists("Purchase Receipt", {"name": doc.purchase_receipt, "docstatus": ["<", 2]}):
        frappe.throw(_("Bu e-irsaliyeden zaten alış irsaliyesi oluşturuldu: {0}.").format(doc.purchase_receipt))
    supplier = doc.supplier or frappe.db.get_value("Supplier", {"tax_id": doc.sender_vkn, "disabled": 0})
    if not supplier:
        frappe.throw(_("Gönderen ({0}) bir tedarikçiyle eşleşmedi; VKN/TCKN'si bu olan tedarikçiyi oluşturun.").format(doc.sender_vkn))
    if any(flt(line.rejected_qty) for line in doc.lines) and not rejected_warehouse:
        frappe.throw(_("Reddedilen miktar var; red deposunu seçin."))
    pr = purchase_receipt_from_ubl(
        doc.ubl_despatch,
        doc.company,
        supplier,
        [
            {
                "item_code": line.item_code,
                "received_qty": line.received_qty,
                "rejected_qty": line.rejected_qty,
                "unit": line.unit,
                "ebelge_item": line.item_name,
                "delivered_qty": line.delivered_qty,
            }
            for line in doc.lines
        ],
        rejected_warehouse=rejected_warehouse,
    )
    doc.update({"supplier": supplier, "purchase_receipt": pr.name})
    doc.save(ignore_permissions=True)
    return pr.name
