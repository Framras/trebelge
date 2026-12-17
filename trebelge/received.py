# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Received e-Belge: the record "TR GIB Gelen e-Belge" and what is done with it.

Received e-Fatura, e-İrsaliye and İrsaliye Yanıtı (the receivers' answers to our e-İrsaliye) are
trebelge's records, kept whatever the integrator; the UBL TR documents they were read into too.

The integrator app only connects (trebelge.integrators): it lists the documents that reached the
company, hands each one's XML to ``store_invoice`` and marks it received at its side. Here the
record is kept with its XML (and PDF), read into the UBL TR DocTypes, its lines are matched to
Items, and from it the user makes the draft Purchase Invoice or Sales Invoice return, answers a
commercial invoice (sent through the integrator it came by) and views it as its sender designed it.

"ERPNext İşlemi" says whether the received document has been processed: "İşlenmedi" until its
ERPNext document exists, "Taslak" while that is a draft, "İşlendi" once submitted; cancelling or
deleting the ERPNext document sets it back to "İşlenmedi".

The record keeps the XML and the PDF and survives the ERPNext document; the draft made from it gets
only the PDF.
"""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, now_datetime

from trebelge.answers import comment_on_new_purchase_invoice, refuse_late
from trebelge.iban import clean_iban

DOCTYPE = "TR GIB Gelen e-Belge"
SENT = "TR GIB Giden e-Belge"
EFATURA, EIRSALIYE, RECEIPT = "e-Fatura", "e-İrsaliye", "İrsaliye Yanıtı"
ANSWER_PROFILE = "TICARIFATURA"
ANSWERABLE_STATUSES = ("Alındı", "Okunamadı")
RETURN_TYPES = ("IADE", "TEVKIFATIADE")
ANSWER_STATUS = {"KABUL": "Kabul Edildi", "RED": "Reddedildi"}
NOT_PROCESSED, DRAFT, PROCESSED = "İşlenmedi", "Taslak", "İşlendi"
# ERPNext DocType made from a received document -> the record's link field
LINKS = {"Purchase Invoice": "purchase_invoice", "Sales Invoice": "sales_invoice", "Purchase Receipt": "purchase_receipt"}
RESULT_UNREAD = "Okunamadı"


# Storing -------------------------------------------------------------------------------------------


def store_invoice(company: str, integrator: str, xml: bytes | str, listed: dict[str, Any]) -> Document:
    """Keep a received e-Fatura: the record with its XML, read with its lines matched to Items.

    ``integrator``: the id of the integrator it came through. ``listed``: what the integrator lists
    about it, kept even when the XML cannot be read: ``uuid`` (required), ``number``, ``issue_date``,
    ``sender`` (VKN/TCKN), ``sender_name``, ``profile_id``, ``invoice_type_code``,
    ``payable_amount``, ``currency``, ``received_on``.
    """
    from trebelge.files import attach

    is_return = listed.get("invoice_type_code") in RETURN_TYPES
    doc = frappe.get_doc(
        {
            "doctype": DOCTYPE,
            "document_type": EFATURA,
            "company": company,
            "integrator": integrator,
            "uuid": listed["uuid"],
            "invoice_number": listed.get("number"),
            "issue_date": _date(listed.get("issue_date")),
            "supplier_name": listed.get("sender_name"),
            "sender_vkn": listed.get("sender"),
            "supplier": _party("Supplier", listed.get("sender")),
            "customer": _party("Customer", listed.get("sender")) if is_return else None,
            "profile_id": listed.get("profile_id"),
            "invoice_type_code": listed.get("invoice_type_code"),
            "payable_amount": flt(listed.get("payable_amount")),
            "currency": listed.get("currency") if frappe.db.exists("Currency", listed.get("currency")) else None,
            "received_on": listed.get("received_on") or now_datetime(),
            "status": "Alındı",
            "erp_status": NOT_PROCESSED,
        }
    ).insert(ignore_permissions=True)
    attach(DOCTYPE, doc.name, f"{doc.invoice_number or doc.uuid}.xml", xml)

    _read_invoice(doc, xml)
    doc.save(ignore_permissions=True)
    keep_pdf(doc, xml if isinstance(xml, bytes) else xml.encode())
    return doc


def store_despatch(company: str, integrator: str, xml: bytes | str, listed: dict[str, Any]) -> Document:
    """Keep a received e-İrsaliye: the record with its XML, read, its lines preset as received and
    matched to Items. ``listed``: ``uuid`` (required), ``number``, ``issue_date``, ``despatch_date``,
    ``sender``, ``profile_id``, ``received_on``."""
    from trebelge.files import attach

    doc = frappe.get_doc(
        {
            "doctype": DOCTYPE,
            "document_type": EIRSALIYE,
            "company": company,
            "integrator": integrator,
            "uuid": listed["uuid"],
            "invoice_number": listed.get("number"),
            "issue_date": _date(listed.get("issue_date")),
            "despatch_date": _date(listed.get("despatch_date")),
            "sender_vkn": listed.get("sender"),
            "supplier": _party("Supplier", listed.get("sender")),
            "profile_id": listed.get("profile_id"),
            "received_on": listed.get("received_on") or now_datetime(),
            "status": "Alındı",
            "erp_status": NOT_PROCESSED,
        }
    ).insert(ignore_permissions=True)
    attach(DOCTYPE, doc.name, f"{doc.invoice_number or doc.uuid}.xml", xml)
    _read_despatch(doc, xml)
    doc.save(ignore_permissions=True)
    keep_pdf(doc, xml if isinstance(xml, bytes) else xml.encode())
    return doc


def store_receipt(company: str, integrator: str, xml: bytes | str, listed: dict[str, Any]) -> Document:
    """Keep a receiver's answer (İrsaliye Yanıtı) to our e-İrsaliye and show its result on our
    sending record. ``listed``: ``uuid`` (required), ``number``, ``issue_date``, ``sender``,
    ``despatch_uuid``, ``despatch_number``, ``received_on``."""
    from trebelge.files import attach

    doc = frappe.get_doc(
        {
            "doctype": DOCTYPE,
            "document_type": RECEIPT,
            "company": company,
            "integrator": integrator,
            "uuid": listed["uuid"],
            "invoice_number": listed.get("number"),
            "issue_date": _date(listed.get("issue_date")),
            "sender_vkn": listed.get("sender"),
            "referenced_ettn": listed.get("despatch_uuid"),
            "referenced_number": listed.get("despatch_number"),
            "received_on": listed.get("received_on") or now_datetime(),
            "status": "Alındı",
            "erp_status": NOT_PROCESSED,
        }
    ).insert(ignore_permissions=True)
    attach(DOCTYPE, doc.name, f"{doc.invoice_number or doc.uuid}.xml", xml)
    _read_receipt(doc, xml)
    doc.save(ignore_permissions=True)
    keep_pdf(doc, xml if isinstance(xml, bytes) else xml.encode())
    return doc


APPLICATION_RESPONSE = "Uygulama Yanıtı"
RESPONSE_RESULTS = {"KABUL": "Kabul", "RED": "Red"}


def store_application_response(company: str, integrator: str, xml: bytes, sent: str) -> Document | None:
    """Keep the buyer's Uygulama Yanıtı (KABUL / RED) to our sent document ``sent`` as a received
    e-Belge of its own, with its XML, linked both ways with the sending record (user, 18 December 2026:
    a rejected e-Belge and the rejection both stay; only the ERPNext document is cancelled). Once."""
    from lxml import etree

    from trebelge.files import attach
    from trebelge.incoming import APPLICATION_RESPONSE_TAG, CAC, CBC

    root = etree.fromstring(xml, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    if root.tag != APPLICATION_RESPONSE_TAG:
        return None
    ns = {"cbc": CBC[1:-1], "cac": CAC[1:-1]}
    uuid = (root.findtext("cbc:UUID", namespaces=ns) or "").strip().upper()
    if not uuid:
        return None
    if frappe.db.exists(DOCTYPE, uuid):
        doc = frappe.get_doc(DOCTYPE, uuid)
    else:
        record = frappe.db.get_value(
            SENT, sent, ["ettn", "invoice_number", *(f for f in ("sales_invoice", "purchase_invoice", "delivery_note", "stock_entry", "customer") if frappe.get_meta(SENT).has_field(f))], as_dict=True
        )
        code = (root.findtext("cac:DocumentResponse/cac:Response/cbc:ResponseCode", namespaces=ns) or "").strip().upper()
        meta = frappe.get_meta(DOCTYPE)
        doc = frappe.get_doc(
            {
                "doctype": DOCTYPE,
                "document_type": APPLICATION_RESPONSE,
                "company": company,
                "integrator": integrator,
                "uuid": uuid,
                "invoice_number": (root.findtext("cbc:ID", namespaces=ns) or "").strip() or None,
                "issue_date": _date(root.findtext("cbc:IssueDate", namespaces=ns)),
                "sender_vkn": (root.findtext("cac:SenderParty/cac:PartyIdentification/cbc:ID", namespaces=ns) or "").strip() or None,
                "referenced_ettn": record.ettn,
                "referenced_number": record.invoice_number,
                "sent_record": sent,
                "result": RESPONSE_RESULTS.get(code),
                "received_on": now_datetime(),
                "status": "Alındı",
                **{f: v for f, v in record.items() if f not in ("ettn", "invoice_number") and v and meta.has_field(f)},
            }
        ).insert(ignore_permissions=True)
        attach(DOCTYPE, doc.name, f"{doc.invoice_number or doc.uuid}.xml", xml)
    frappe.db.set_value(SENT, sent, "buyer_response", doc.name, update_modified=False)
    return doc


# Reading ------------------------------------------------------------------------------------------
# The XML is kept on the record; a document that could not be read is read again once the cause is
# fixed (read_again), with the same steps as when it was received.

READ_SAVEPOINT = "trebelge_received_read"


def _read_invoice(doc: Document, xml: bytes | str) -> None:
    from trebelge.incoming import read_invoice
    from trebelge.incoming_purchase import received_invoice_lines

    frappe.db.savepoint(READ_SAVEPOINT)
    try:
        doc.ubl_invoice = read_invoice(xml, draw_pdf=False)
        if doc.invoice_type_code not in RETURN_TYPES:
            doc.set("lines", received_invoice_lines(doc.ubl_invoice))
            match_items(doc)
            match_documents(doc)
            suggest_templates(doc)
    except Exception as e:
        frappe.db.rollback(save_point=READ_SAVEPOINT)
        frappe.log_error(title=_("Gelen e-Fatura okunamadı: {0}").format(doc.name))
        _unread(doc, e)
        return
    note_setup(doc)


def note_setup(doc: Document) -> None:
    """Kurulum Uyarıları: what the setup lacks for the draft Purchase Invoice to get its templates and
    accounts (taxes and rates, withholding codes, tax category). Never stops the reading."""
    if doc.document_type != EFATURA or not doc.ubl_invoice or doc.invoice_type_code in RETURN_TYPES:
        doc.setup_warnings = None
        return
    from trebelge.setup_checks import received_problems

    try:
        found = received_problems(doc.ubl_invoice, doc.company, doc.supplier)
    except Exception:
        frappe.log_error(title=_("Gelen e-Fatura kurulum kontrolü: {0}").format(doc.name))
        return
    doc.setup_warnings = "\n".join(found) or None


@frappe.whitelist()
def check_setup(name: str) -> str | None:
    """Kurulumu Kontrol Et: the record's setup warnings again, after the user fixed the setup."""
    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("write")
    note_setup(doc)
    doc.db_set("setup_warnings", doc.setup_warnings)
    return doc.setup_warnings


def _read_despatch(doc: Document, xml: bytes | str) -> None:
    from trebelge.incoming import read_despatch

    frappe.db.savepoint(READ_SAVEPOINT)
    try:
        doc.ubl_despatch = read_despatch(xml, draw_pdf=False)
        doc.supplier_name = _despatch_sender_name(doc.ubl_despatch)
        doc.set("despatch_lines", _despatch_lines(doc.ubl_despatch))
        match_items(doc)
        match_documents(doc)
    except Exception as e:
        frappe.db.rollback(save_point=READ_SAVEPOINT)
        frappe.log_error(title=_("Gelen e-İrsaliye okunamadı: {0}").format(doc.name))
        _unread(doc, e)


def _read_receipt(doc: Document, xml: bytes | str) -> None:
    from trebelge.incoming import read_receipt

    frappe.db.savepoint(READ_SAVEPOINT)
    try:
        doc.ubl_receipt = read_receipt(xml, draw_pdf=False)
        receipt = frappe.get_doc("UBL TR Receipt Advice", doc.ubl_receipt)
        doc.referenced_number = doc.referenced_number or frappe.db.get_value(
            "UBL TR DocumentReference", receipt.despatchdocumentreference, "id"
        )
        doc.supplier_name = frappe.db.get_value("UBL TR Party", receipt.deliverycustomerparty, "partyname")
        doc.set("receipt_lines", _receipt_lines(receipt))
        doc.result = receipt_result(doc.receipt_lines)
        _link_sent_despatch(doc)
    except Exception as e:
        frappe.db.rollback(save_point=READ_SAVEPOINT)
        frappe.log_error(title=_("Gelen irsaliye yanıtı okunamadı: {0}").format(doc.name))
        _unread(doc, e)
        doc.result = RESULT_UNREAD


READERS = {EFATURA: _read_invoice, EIRSALIYE: _read_despatch, RECEIPT: _read_receipt}


def read_again(name: str) -> bool:
    """Read a record that could not be read again from its own XML, as when it was received.
    Returns whether it is read now. Changes nothing of a record that was read."""
    doc = frappe.get_doc(DOCTYPE, name)
    if doc.status != "Okunamadı":
        return False
    if not doc.supplier and doc.document_type != RECEIPT:
        doc.supplier = _party("Supplier", doc.sender_vkn)
    doc.update({"status": "Alındı", "error": None})
    READERS[doc.document_type](doc, received_xml(name))
    doc.save(ignore_permissions=True)
    return doc.status != "Okunamadı"


def read_all_again(commit: bool = False) -> int:
    """read_again for every record that could not be read; returns how many are read now.
    ``commit``: one commit per record (as a background job: the read lock is held one record at a time)."""
    read = 0
    for name in frappe.get_all(DOCTYPE, filters={"status": "Okunamadı"}, pluck="name"):
        read += read_again(name)
        if commit:
            frappe.db.commit()
    return read


def _unread(doc: Document, error: Exception) -> None:
    """The record of a document that could not be read: its XML stays attached (reading can be
    repeated once the cause is fixed); what the rolled-back reading set is cleared."""
    doc.update({"ubl_invoice": None, "ubl_despatch": None, "ubl_receipt": None})
    for table in ("lines", "despatch_lines", "receipt_lines"):
        doc.set(table, [])
    doc.update({"status": "Okunamadı", "error": str(error) or type(error).__name__})


def receipt_result(lines) -> str:
    """Tam Kabul, Kısmi Kabul (something short or rejected) or Red (nothing received)."""
    if not any(flt(line.get("received_qty")) for line in lines):
        return "Red"
    if any(flt(line.get("short_qty")) or flt(line.get("rejected_qty")) for line in lines):
        return "Kısmi Kabul"
    return "Tam Kabul"


def _despatch_lines(despatch: str) -> list[dict]:
    """The despatch's lines, with everything preset as received."""
    rows = frappe.get_all(
        "UBL TR DespatchLine Summary",
        filters={"parent": despatch, "parenttype": "UBL TR Despatch Advice"},
        fields=["despatchline", "itemname"],
        order_by="idx",
    )
    lines = {
        line.name: line
        for line in frappe.get_all(
            "UBL TR DespatchLine",
            filters={"name": ["in", [row.despatchline for row in rows] or [""]]},
            fields=["name", "id", "deliveredquantity", "deliveredquantityunitcode"],
        )
    }
    return [
        {
            "line_id": lines[row.despatchline].id,
            "item_name": row.itemname,
            "delivered_qty": lines[row.despatchline].deliveredquantity,
            "unit": lines[row.despatchline].deliveredquantityunitcode,
            "received_qty": lines[row.despatchline].deliveredquantity,
        }
        for row in rows
        if row.despatchline in lines
    ]


def _receipt_lines(receipt: Document) -> list[dict]:
    names = [row.receiptline for row in receipt.receiptline]
    lines = {
        line.name: line
        for line in frappe.get_all(
            "UBL TR ReceiptLine",
            filters={"name": ["in", names or [""]]},
            fields=["name", "id", "item", "receivedquantity", "receivedquantityunitcode", "shortquantity",
                    "rejectedquantity", "oversupplyquantity"],
        )
    }
    item_names = dict(
        frappe.get_all(
            "UBL TR Item",
            filters={"name": ["in", [line.item for line in lines.values()] or [""]]},
            fields=["name", "itemname"],
            as_list=True,
        )
    )
    reasons: dict[str, list[str]] = {}
    for row in frappe.get_all(
        "UBL TR Notes",
        filters={"parent": ["in", names or [""]], "parenttype": "UBL TR ReceiptLine", "parentfield": "rejectreason"},
        fields=["parent", "note"],
        order_by="idx",
    ):
        reasons.setdefault(row.parent, []).append(row.note)
    return [
        {
            "line_id": lines[name].id,
            "item_name": item_names.get(lines[name].item),
            "unit": lines[name].receivedquantityunitcode,
            "received_qty": flt(lines[name].receivedquantity),
            "short_qty": flt(lines[name].shortquantity),
            "rejected_qty": flt(lines[name].rejectedquantity),
            "oversupply_qty": flt(lines[name].oversupplyquantity),
            "reject_reason": "\n".join(reasons.get(name, [])) or None,
        }
        for name in names
        if name in lines
    ]


def _link_sent_despatch(doc: Document) -> None:
    """Link the answer and our e-İrsaliye's sending record; show the result there."""
    meta = frappe.get_meta(SENT)
    fields = ["name", *(f for f in ("delivery_note", "stock_entry", "customer") if meta.has_field(f))]
    sent = None
    if doc.referenced_ettn:
        sent = frappe.db.get_value(SENT, {"ettn": doc.referenced_ettn, "document_type": EIRSALIYE}, fields, as_dict=True)
    if not sent and doc.referenced_number:
        sent = frappe.db.get_value(
            SENT, {"invoice_number": doc.referenced_number, "company": doc.company, "document_type": EIRSALIYE}, fields, as_dict=True
        )
    if not sent:
        return
    doc.update({"sent_record": sent.name, **{f: sent.get(f) for f in fields[1:]}})
    earlier = frappe.db.get_value(SENT, sent.name, "receipt_result")
    frappe.db.set_value(SENT, sent.name, {"receipt": doc.name, "receipt_result": doc.result})
    # Nothing accepted: the Delivery Note / Stock Entry it was sent for is cancelled (trebelge.rejections).
    from trebelge.rejections import sent_despatch_answered

    sent_despatch_answered(sent.name, doc.result, earlier)


def _despatch_sender_name(despatch: str) -> str | None:
    party = frappe.db.get_value("UBL TR Despatch Advice", despatch, "despatchsupplierparty")
    if not party:
        return None
    name, person = frappe.db.get_value("UBL TR Party", party, ["partyname", "person"])
    if name:
        return name
    if person:
        return " ".join(filter(None, frappe.db.get_value("UBL TR Person", person, ["firstname", "familyname"])))
    return None


def _date(value):
    from frappe.utils import getdate

    return getdate(str(value)[:10]) if value else None


def is_stored(uuid: str) -> bool:
    """Is the document with this ETTN kept? The record is named by it."""
    return bool(frappe.db.exists(DOCTYPE, uuid))


def match_items(doc: Document) -> None:
    """Fill the lines' ERPNext item where the supplier's part number, our item code or the
    supplier's item name matches; what the user chose stays."""
    from trebelge.incoming_purchase import items_by_part_no_for_despatch, items_by_part_no_for_invoice

    if doc.document_type == EIRSALIYE:
        if doc.supplier and doc.ubl_despatch:
            found = items_by_part_no_for_despatch(doc.supplier, doc.ubl_despatch)
            for line in doc.despatch_lines:
                line.item_code = line.item_code or found.get(line.line_id)
        return
    if not doc.supplier or not doc.lines:
        return
    items = items_by_part_no_for_invoice(doc.supplier, [line.ubl_line for line in doc.lines])
    for line in doc.lines:
        line.item_code = line.item_code or items.get(line.ubl_line)


def match_documents(doc: Document) -> int:
    """Link the lines to the rows of the supplier's open Purchase Receipts and Purchase Orders
    (trebelge.earlier_documents); returns how many were linked."""
    from trebelge.earlier_documents import match_documents as match

    return match(doc)


@frappe.whitelist(methods=["POST"])
def match_earlier_documents(name: str) -> int:
    """"Önceki Belgelerle Eşleştir": link the lines still without one to the open Purchase Receipt
    and Purchase Order rows of the supplier; returns how many were linked."""
    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("write")
    if not doc.supplier:
        frappe.throw(_("Gönderen ({0}) bir tedarikçiyle eşleşmedi; VKN/TCKN'si bu olan tedarikçiyi oluşturun.").format(doc.sender_vkn))
    linked = match_documents(doc)
    doc.save()
    return linked


def suggest_templates(doc: Document) -> None:
    """Fill the lines' Ürün Vergisi left empty with the Item Tax Template that fits the taxes the line
    states (of several, the matched item's for the purchase tax category); what the user chose stays."""
    from trebelge.incoming_purchase import templates_for_invoice

    empty = [line for line in doc.lines if not line.item_tax_template]
    if not empty:
        return
    templates = templates_for_invoice(
        doc.company, [line.ubl_line for line in empty], items={line.ubl_line: line.item_code for line in empty}, supplier=doc.supplier
    )
    for line in empty:
        line.item_tax_template = templates.get(line.ubl_line)


def _party(doctype: str, tax_id: str | None) -> str | None:
    if not tax_id:
        return None
    return frappe.db.get_value(doctype, {"tax_id": tax_id, "disabled": 0}, "name")


# Fetching and answering ----------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def fetch_now(company: str) -> None:
    """Ask the company's integrator for its new received e-Belge of every type now; runs on a worker."""
    from trebelge.integrators import get_integrator

    frappe.has_permission(DOCTYPE, "read", throw=True)
    frappe.has_permission("Company", "read", doc=company, throw=True)
    integrator = get_integrator(company)
    fetched = False
    for document_type in (EFATURA, EIRSALIYE, RECEIPT):
        try:
            integrator and integrator.fetch_incoming(document_type)
            fetched = fetched or bool(integrator)
        except NotImplementedError:
            continue
    if not fetched:
        frappe.throw(_("{0} için gelen e-Belgeleri alan bir Entegratör seçilmemiş.").format(company))


@frappe.whitelist(methods=["POST"])
def answer_invoice(name: str, answer: str, description: str | None = None) -> str:
    """Queue KABUL or RED for a received TICARIFATURA; the answer is sent on a worker."""
    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("write")
    description = (description or "").strip() or None
    if answer not in ANSWER_STATUS:
        frappe.throw(_("Yanıt KABUL veya RED olmalı."))
    if doc.profile_id != ANSWER_PROFILE:
        frappe.throw(_("Yalnız ticari faturaya (TICARIFATURA) yanıt verilir; bu fatura {0}.").format(doc.profile_id))
    if doc.status not in ANSWERABLE_STATUSES:
        frappe.throw(_("{0} durumundaki faturaya yanıt verilemez.").format(doc.status))
    if answer == "RED" and not description:
        frappe.throw(_("Red için gerekçe yazın."))
    refuse_late(doc)
    _refuse_without_response_series(doc)
    doc.update({"status": "Yanıt Kuyrukta", "answer": answer, "answer_description": description, "answer_error": None})
    doc.save(ignore_permissions=True)
    frappe.enqueue("trebelge.received.send_answer", queue="long", name=doc.name, enqueue_after_commit=True)
    return doc.status


def _refuse_without_response_series(doc: Document) -> None:
    """An integrator that sends the Uygulama Yanıtı trebelge builds needs its series (the number)."""
    from trebelge.integrators import integrator_by_id
    from trebelge.sent_answers import offers
    from trebelge.series import RESPONSE as RESPONSE_SERIES
    from trebelge.series import get_series

    if offers(integrator_by_id(doc.company, doc.integrator), "send_application_response"):
        get_series(doc.company, RESPONSE_SERIES)  # refuses when no Uygulama Yanıtı series is defined


def send_answer(name: str) -> None:
    """Send a queued KABUL / RED through the integrator the invoice came by (background job): the
    Uygulama Yanıtı trebelge builds, kept as an outgoing e-Belge (trebelge.sent_answers); with an
    integrator that cannot send one, the answer it builds itself."""
    from trebelge.integrators import integrator_by_id
    from trebelge.sent_answers import offers

    doc = frappe.get_doc(DOCTYPE, name)
    if doc.status != "Yanıt Kuyrukta":
        return
    savepoint = "trebelge_application_response"
    frappe.db.savepoint(savepoint)
    try:
        integrator = integrator_by_id(doc.company, doc.integrator)
        if offers(integrator, "send_application_response"):
            _send_application_response(doc, integrator)
        else:
            integrator.answer_invoice(doc.uuid, doc.answer, doc.answer_description)
    except Exception as e:
        frappe.db.rollback(save_point=savepoint)
        doc.reload()
        frappe.log_error(title=_("Gelen e-Fatura yanıtı: {0}").format(doc.name))
        # Back to answerable, so the user can try again.
        doc.update(
            {"status": "Alındı" if doc.ubl_invoice else "Okunamadı", "answer": None, "answer_error": str(e) or type(e).__name__}
        )
    else:
        doc.update({"status": ANSWER_STATUS[doc.answer], "answered_on": now_datetime(), "answer_error": None})
    doc.save(ignore_permissions=True)


def _send_application_response(doc: Document, integrator) -> None:
    """Build, check and send our Uygulama Yanıtı; once the integrator has it, keep it."""
    from trebelge.integrators import Outgoing
    from trebelge.outgoing.application_response import PROFILE, application_response_xml, make_ubl_application_response
    from trebelge.outgoing.invoice_xml import validate_unsigned
    from trebelge.sender_aliases import FIELDS
    from trebelge.sent_answers import keep as keep_answer
    from trebelge.series import RESPONSE as RESPONSE_SERIES
    from trebelge.series import get_series, record_number
    from trebelge.series import placeholder as series_placeholder

    if not doc.ubl_invoice:
        frappe.throw(_("Fatura okunamadığı için yanıtı oluşturulamıyor; önce yeniden okuyun."))
    series = get_series(doc.company, RESPONSE_SERIES)
    # The integrator replaces this number with the next one in the series.
    placeholder = series_placeholder(series, now_datetime().date())
    ubl_name = make_ubl_application_response(doc.ubl_invoice, doc.company, doc.answer, doc.answer_description, placeholder)
    xml = application_response_xml(ubl_name, received_xml(doc.name))
    errors, _expected = validate_unsigned(xml, PROFILE)
    if errors:
        frappe.throw(
            _("GİB doğrulaması başarısız:") + "\n" + "\n".join(f"- {f.message}" for f in errors[:20]),
            title=_("Uygulama yanıtı"),
        )
    sender_alias = frappe.db.get_value("TR GIB eBelge Company Settings", {"company": doc.company}, FIELDS[EFATURA])
    outgoing = Outgoing(
        document_type=RESPONSE_SERIES,
        profile=PROFILE,
        xml=xml,
        ettn=ubl_name,
        number=placeholder,
        prefix=series.prefix,
        sender_tax_id=frappe.db.get_value("Company", doc.company, "tax_id"),
        sender_alias=sender_alias or None,
        receiver_tax_id=doc.sender_vkn,
        receiver_alias=None,
    )
    number = integrator.send_application_response(outgoing)
    # Sent: from here on a failure must not undo the answer (it would be sent twice).
    try:
        record_number(doc.company, RESPONSE_SERIES, number)  # the series' counter (master data)
        keep_answer(doc, outgoing, number, doc.integrator)
    except Exception:
        frappe.log_error(title=_("Uygulama yanıtı kaydı: {0}").format(doc.name))


def requeue_answers(names: list[str]) -> None:
    """Queue again the answers of these records waiting to be sent (moved or renamed: a job queued
    before names the record as it was, and finds nothing)."""
    if not names:
        return
    for row in frappe.get_all(DOCTYPE, filters={"name": ["in", names], "status": "Yanıt Kuyrukta"}, fields=["name", "document_type"]):
        method = "process_receipt_advice" if row.document_type == EIRSALIYE else "send_answer"
        frappe.enqueue(f"trebelge.received.{method}", queue="long", name=row.name, enqueue_after_commit=True)


@frappe.whitelist(methods=["POST"])
def send_receipt_advice(name: str) -> str:
    """Queue our answer (İrsaliye Yanıtı) to a received e-İrsaliye; it is sent on a worker."""
    from trebelge.series import RECEIPT as RECEIPT_SERIES
    from trebelge.series import get_series

    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("write")
    if doc.document_type != EIRSALIYE:
        frappe.throw(_("Yalnız gelen e-İrsaliyeye yanıt gönderilir."))
    if doc.status != "Alındı":
        frappe.throw(_("{0} durumundaki irsaliyeye yanıt gönderilemez.").format(doc.status))
    if not doc.despatch_lines:
        frappe.throw(_("İrsaliyenin satırları yok."))
    refuse_late(doc)
    get_series(doc.company, RECEIPT_SERIES)  # refuses when no İrsaliye Yanıtı series is defined
    doc.update({"status": "Yanıt Kuyrukta", "answer_error": None})
    doc.save(ignore_permissions=True)
    frappe.enqueue("trebelge.received.process_receipt_advice", queue="long", name=doc.name, enqueue_after_commit=True)
    return doc.status


@frappe.whitelist()
def supplier_iban(name: str) -> dict:
    """The IBANs the received e-Fatura asks to be paid into (PaymentMeans/PayeeFinancialAccount),
    each with the supplier's Bank Account that holds it, if any: shown on the form, which offers a
    new Bank Account for one the supplier does not have (the user completes and saves it)."""
    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("read")
    if doc.document_type != EFATURA or not doc.ubl_invoice:
        return {"ibans": []}
    means = frappe.get_all(
        "UBL TR Payment Means", filters={"parent": doc.ubl_invoice, "parenttype": "UBL TR Invoice"}, pluck="paymentmeans"
    )
    accounts = frappe.get_all("UBL TR PaymentMeans", filters={"name": ["in", means]}, pluck="payeefinancialaccount") if means else []
    ibans = []
    for iban in frappe.get_all("UBL TR FinancialAccount", filters={"name": ["in", [a for a in accounts if a]]}, pluck="id"):
        iban = clean_iban(iban)
        if iban and iban not in ibans:
            ibans.append(iban)
    known = {}
    if doc.supplier and ibans:
        for account in frappe.get_all(
            "Bank Account", filters={"party_type": "Supplier", "party": doc.supplier}, fields=["name", "iban", "bank_account_no"]
        ):
            for value in (account.iban, account.bank_account_no):
                known.setdefault(clean_iban(value), account.name)
    return {"ibans": [{"iban": iban, "bank_account": known.get(iban)} for iban in ibans]}


def _ordered_rows(rows: list[str]) -> dict[str, tuple[str, str, int]]:
    """Purchase Order Item -> (order, its date, the row's No): the order lines an İrsaliye Yanıtı names."""
    if not rows:
        return {}
    items = frappe.get_all("Purchase Order Item", filters={"name": ["in", rows]}, fields=["name", "parent", "idx"])
    dates = dict(frappe.get_all("Purchase Order", filters={"name": ["in", list({i.parent for i in items})]}, fields=["name", "transaction_date"], as_list=True))
    return {item.name: (item.parent, str(dates[item.parent]), item.idx) for item in items if item.parent in dates}


def process_receipt_advice(name: str) -> None:
    """Build, validate and send one queued İrsaliye Yanıtı (background job)."""
    doc = frappe.get_doc(DOCTYPE, name)
    if doc.status != "Yanıt Kuyrukta":
        return
    savepoint = "trebelge_receipt_advice"
    frappe.db.savepoint(savepoint)
    try:
        number, uuid = _send_receipt_advice(doc)
    except Exception as e:
        frappe.db.rollback(save_point=savepoint)
        frappe.log_error(title=_("e-İrsaliye yanıtı: {0}").format(doc.name))
        doc.reload()
        doc.update({"status": "Alındı", "answer_error": str(e) or type(e).__name__})
    else:
        doc.update({"status": "Yanıtlandı", "receipt_number": number, "receipt_uuid": uuid, "answered_on": now_datetime(), "answer_error": None})
    doc.save(ignore_permissions=True)


def _send_receipt_advice(doc: Document) -> tuple[str, str]:
    from trebelge.files import attach
    from trebelge.integrators import SETTINGS_DOCTYPE, Outgoing, get_integrator, may_send
    from trebelge.outgoing.invoice_xml import validate_unsigned
    from trebelge.outgoing.receipt_advice import make_ubl_receipt
    from trebelge.outgoing.receipt_xml import receipt_xml
    from trebelge.sender_aliases import FIELDS
    from trebelge.sent_answers import keep as keep_answer
    from trebelge.series import RECEIPT as RECEIPT_SERIES
    from trebelge.series import get_series, record_number
    from trebelge.series import placeholder as series_placeholder

    settings = frappe.db.get_value(SETTINGS_DOCTYPE, {"company": doc.company}, ["integrator", FIELDS[EIRSALIYE]], as_dict=True)
    if not (settings and settings.integrator):
        frappe.throw(_("{0} için Entegratör seçilmemiş.").format(doc.company))
    may_send(doc.company, RECEIPT, settings.integrator, DOCTYPE, throw=True)
    integrator = get_integrator(doc.company)
    series = get_series(doc.company, RECEIPT_SERIES)
    # The integrator replaces this number with the next one in the series.
    placeholder = series_placeholder(series, now_datetime().date())
    orders = _ordered_rows([line.against_row for line in doc.despatch_lines if line.against_doctype == "Purchase Order" and line.against_row])
    lines = [
        {
            "line_id": line.line_id,
            "received": flt(line.received_qty),
            "short": flt(line.short_qty),
            "rejected": flt(line.rejected_qty),
            "oversupply": flt(line.oversupply_qty),
            "reject_reason": line.reject_reason,
            "order": orders.get(line.against_row) if line.against_doctype == "Purchase Order" else None,
        }
        for line in doc.despatch_lines
    ]
    ubl_name = make_ubl_receipt(doc.ubl_despatch, placeholder, doc.company, lines)
    xml = receipt_xml(ubl_name)
    errors, _expected = validate_unsigned(xml, doc.profile_id or "TEMELIRSALIYE")
    if errors:
        frappe.throw(
            _("GİB doğrulaması başarısız:") + "\n" + "\n".join(f"- {f.message}" for f in errors[:20]),
            title=_("İrsaliye yanıtı"),
        )
    outgoing = Outgoing(
        document_type=RECEIPT,
        profile=doc.profile_id or "TEMELIRSALIYE",
        xml=xml,
        ettn=ubl_name,
        number=placeholder,
        prefix=series.prefix,
        sender_tax_id=frappe.db.get_value("Company", doc.company, "tax_id"),
        sender_alias=settings.get(FIELDS[EIRSALIYE]) or None,
        receiver_tax_id=doc.sender_vkn,
        receiver_alias=None,
    )
    number = integrator.send_receipt_advice(outgoing)
    # Sent: from here on a failure must not undo the answer (it would be sent twice).
    try:
        record_number(doc.company, RECEIPT_SERIES, number)  # the series' counter (master data)
        attach(DOCTYPE, doc.name, f"{number}.xml", xml)
        keep_answer(doc, outgoing, number, settings.integrator)
    except Exception:
        frappe.log_error(title=_("İrsaliye yanıtı kaydı: {0}").format(doc.name))
    return number, ubl_name


@frappe.whitelist(methods=["POST"])
def make_purchase_receipt(name: str, rejected_warehouse: str | None = None) -> str:
    """Create a draft Purchase Receipt from a received e-İrsaliye and link it; returns its name."""
    from trebelge.earlier_documents import linked_rows
    from trebelge.incoming_purchase import purchase_receipt_from_ubl

    from trebelge.rejections import refuse_while_waiting

    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("read")
    frappe.has_permission("Purchase Receipt", "create", throw=True)
    if doc.document_type != EIRSALIYE:
        frappe.throw(_("Alış irsaliyesi yalnız gelen e-İrsaliyeden oluşturulur."))
    refuse_while_waiting(doc)  # nothing is made before our answer (trebelge.rejections)
    if doc.purchase_receipt and frappe.db.exists("Purchase Receipt", {"name": doc.purchase_receipt, "docstatus": ["<", 2]}):
        frappe.throw(_("Bu e-irsaliyeden zaten alış irsaliyesi oluşturuldu: {0}.").format(doc.purchase_receipt))
    if not doc.ubl_despatch or not doc.despatch_lines:
        frappe.throw(_("İrsaliye okunamadığı için alış irsaliyesi oluşturulamaz."))
    if not doc.supplier:
        frappe.throw(_("Gönderen ({0}) bir tedarikçiyle eşleşmedi; VKN/TCKN'si bu olan tedarikçiyi oluşturun.").format(doc.sender_vkn))
    if any(flt(line.rejected_qty) for line in doc.despatch_lines) and not rejected_warehouse:
        frappe.throw(_("Reddedilen miktar var; red deposunu seçin."))
    rows = linked_rows(doc)
    pr = purchase_receipt_from_ubl(
        doc.ubl_despatch,
        doc.company,
        doc.supplier,
        [
            {
                "item_code": line.item_code,
                "received_qty": line.received_qty,
                "rejected_qty": line.rejected_qty,
                "unit": line.unit,
                # The sender's item and quantity, shown read-only on the receipt row.
                "ebelge_item": line.item_name,
                "delivered_qty": line.delivered_qty,
                # The Purchase Order row the line delivers.
                "earlier": rows.get(line.against_row),
            }
            for line in doc.despatch_lines
        ],
        rejected_warehouse=rejected_warehouse,
    )
    _link(doc, "Purchase Receipt", pr.name)
    return pr.name


# ERPNext documents ---------------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def make_purchase_invoice(name: str) -> str:
    """Create a draft Purchase Invoice from a received e-Fatura and link it; returns its name."""
    from trebelge.earlier_documents import linked_rows
    from trebelge.incoming_purchase import purchase_invoice_from_ubl

    from trebelge.rejections import refuse_while_waiting

    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("read")
    frappe.has_permission("Purchase Invoice", "create", throw=True)
    if doc.invoice_type_code in RETURN_TYPES:
        frappe.throw(_('Bu bir iade faturası; "Satış İadesi Oluştur" ile işlenir.'))
    refuse_while_waiting(doc)  # nothing is made before our answer (trebelge.rejections)
    if doc.purchase_invoice and frappe.db.exists("Purchase Invoice", {"name": doc.purchase_invoice, "docstatus": ["<", 2]}):
        frappe.throw(_("Bu e-faturadan zaten alış faturası oluşturuldu: {0}.").format(doc.purchase_invoice))
    if not doc.ubl_invoice:
        frappe.throw(_("Fatura okunamadığı için alış faturası oluşturulamaz."))
    if not doc.supplier:
        frappe.throw(_("Gönderen ({0}) bir tedarikçiyle eşleşmedi; VKN/TCKN'si bu olan tedarikçiyi oluşturun.").format(doc.sender_vkn))
    match_items(doc)  # items matched on other invoices since this one was received
    suggest_templates(doc)
    items = {line.ubl_line: line.item_code for line in doc.lines} or None
    templates = {line.ubl_line: line.item_tax_template for line in doc.lines} or None
    rows = linked_rows(doc)
    earlier = {line.ubl_line: rows[line.against_row] for line in doc.lines if line.against_row in rows}
    pi = purchase_invoice_from_ubl(doc.ubl_invoice, doc.company, doc.supplier, items=items, templates=templates, earlier=earlier)
    _link(doc, "Purchase Invoice", pi.name)
    comment_on_new_purchase_invoice(doc, pi.name)
    return pi.name


@frappe.whitelist(methods=["POST"])
def make_sales_return(name: str) -> str:
    """Create a draft Sales Invoice return for a customer's return invoice and link it; returns its name.

    The return is made against the submitted Sales Invoice whose Fatura No is the one the return
    invoice names; a return naming several invoices, or an invoice not in ERPNext, is left to the user.
    """
    from trebelge.incoming_sales_return import returned_invoice_numbers, sales_return_from_ubl

    from trebelge.rejections import refuse_while_waiting

    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("read")
    frappe.has_permission("Sales Invoice", "create", throw=True)
    if doc.invoice_type_code not in RETURN_TYPES:
        frappe.throw(_("{0} bir iade faturası değil.").format(doc.invoice_number))
    refuse_while_waiting(doc)  # nothing is made before our answer (trebelge.rejections)
    if doc.sales_invoice and frappe.db.exists("Sales Invoice", {"name": doc.sales_invoice, "docstatus": ["<", 2]}):
        frappe.throw(_("Bu iade faturasından zaten satış iadesi oluşturuldu: {0}.").format(doc.sales_invoice))
    if not doc.ubl_invoice:
        frappe.throw(_("Fatura okunamadığı için satış iadesi oluşturulamaz."))
    numbers = returned_invoice_numbers(doc.ubl_invoice)
    if len(numbers) != 1:
        frappe.throw(
            _("İade faturası {0} faturaya atıf yapıyor ({1}); iadeyi elle oluşturun.").format(
                len(numbers), ", ".join(numbers) or "-"
            )
        )
    original = _sales_invoice(doc.company, numbers[0])
    if not original:
        frappe.throw(_("İade edilen {0} faturası ERPNext'te bir satış faturası değil; iadeyi elle oluşturun.").format(numbers[0]))
    if doc.customer and frappe.db.get_value("Sales Invoice", original, "customer") != doc.customer:
        frappe.throw(_("İade edilen {0} faturası başka bir müşteriye kesilmiş.").format(numbers[0]))
    ret = sales_return_from_ubl(doc.ubl_invoice, original)
    _link(doc, "Sales Invoice", ret.name)
    return ret.name


def _sales_invoice(company: str, number: str) -> str | None:
    """The submitted Sales Invoice of the company with this e-Belge number (trtaxoffices' Fatura No)."""
    from trebelge.portal import NUMBER_FIELD

    if not frappe.get_meta("Sales Invoice").has_field(NUMBER_FIELD):
        return None
    return frappe.db.get_value(
        "Sales Invoice", {"company": company, NUMBER_FIELD: number, "docstatus": 1, "is_return": 0}, "name"
    )


def _link(doc: Document, doctype: str, name: str) -> None:
    """Link the record to the draft made from it and give the draft its PDF: the record's own file,
    attached again, not a copy."""
    frappe.db.set_value(DOCTYPE, doc.name, {LINKS[doctype]: name, "erp_status": DRAFT})
    try:
        url = record_pdf_url(doc)
        if url:
            from trebelge.files import attach_existing

            attach_existing(url, doctype, name, _pdf_name(doc))
    except Exception:
        # The draft is made; a missing copy must not undo it.
        frappe.log_error(title=_("e-Belge PDF eklenemedi: {0}").format(name))


def on_submit(doc, method=None) -> None:
    _set_erp_status(doc, PROCESSED)


def on_cancel(doc, method=None) -> None:
    _set_erp_status(doc, NOT_PROCESSED)


def on_trash(doc, method=None) -> None:
    """The received records linking the deleted document are unlinked and kept; the one made into it
    is "İşlenmedi" again. Each can be linked to a document again (by number, or made from it)."""
    fields = [df.fieldname for df in frappe.get_meta(DOCTYPE).get_link_fields() if df.options == doc.doctype]
    for field in fields:
        values = {field: None}
        if LINKS.get(doc.doctype) == field:
            values["erp_status"] = NOT_PROCESSED
        for name in frappe.get_all(DOCTYPE, filters={field: doc.name}, pluck="name"):
            frappe.db.set_value(DOCTYPE, name, values)


def _set_erp_status(doc, status: str) -> None:
    for name in frappe.get_all(DOCTYPE, filters={LINKS[doc.doctype]: doc.name}, pluck="name"):
        frappe.db.set_value(DOCTYPE, name, "erp_status", status)


# Purchase documents entered by hand ----------------------------------------------------------------

# Where a purchase document carries the number of the received e-Belge it books, and which kind that
# is: the supplier's invoice number is the e-Fatura's ID, the supplier's delivery note number the
# e-İrsaliye's (trebelge.incoming_purchase fills them so too).
BY_NUMBER = {
    "Purchase Invoice": ("bill_no", "e-Fatura"),
    "Purchase Receipt": ("supplier_delivery_note", "e-İrsaliye"),
}


def link_by_number(doc, method=None) -> None:
    """on_update (save and submit): a purchase document entered by hand, not made from the record,
    is linked to the received e-Belge of its company with the number it carries and its supplier's
    tax number, when that record is linked to nothing or only to cancelled documents (an amended
    document takes the record over); "ERPNext İşlemi" then follows it as usual. A return invoice
    (IADE) counts too: during the transition it may be booked as a Purchase Invoice."""
    field, document_type = BY_NUMBER[doc.doctype]
    link = LINKS[doc.doctype]
    number = (doc.get(field) or "").strip()
    if doc.docstatus == 2 or doc.get("is_return") or not number or not doc.get("supplier"):
        return
    if frappe.db.exists(DOCTYPE, {link: doc.name}):
        return
    tax_id = frappe.db.get_value("Supplier", doc.supplier, "tax_id")
    records = [
        record.name
        for record in _free_records(document_type, {"company": doc.company, "invoice_number": number})
        if record.supplier == doc.supplier or (tax_id and record.sender_vkn == tax_id)
    ]
    if len(records) == 1:
        frappe.db.set_value(DOCTYPE, records[0], {link: doc.name, "erp_status": _status_of(doc.docstatus)})


def link_all_by_number() -> int:
    """Link every received e-Fatura and e-İrsaliye linked to nothing, or only to cancelled
    documents, to the purchase document of its company that carries its number and whose supplier
    is the record's or has its sender's tax number (see link_by_number): the submitted one, else the
    draft, when exactly one such document is not linked yet. Changes no ERPNext document. Returns the
    number of records linked."""
    by_tax_id: dict[str, set] = {}
    for supplier in frappe.get_all("Supplier", filters={"tax_id": ["is", "set"]}, fields=["name", "tax_id"]):
        by_tax_id.setdefault(supplier.tax_id, set()).add(supplier.name)
    linked = 0
    for doctype, (field, document_type) in BY_NUMBER.items():
        link = LINKS[doctype]
        taken = set(frappe.get_all(DOCTYPE, filters={link: ["is", "set"]}, pluck=link))
        documents: dict[tuple, list] = {}
        for row in frappe.get_all(
            doctype,
            filters={"docstatus": ["<", 2], "is_return": 0, field: ["is", "set"]},
            fields=["name", "company", "supplier", field, "docstatus"],
        ):
            if row.name not in taken:
                documents.setdefault((row.company, row[field].strip()), []).append(row)
        claimed = {}
        for record in _free_records(document_type):
            suppliers = by_tax_id.get(record.sender_vkn, set()) | {record.supplier}
            candidates = [
                row
                for row in documents.get((record.company, (record.invoice_number or "").strip()), [])
                if row.supplier in suppliers
            ]
            best = [row for row in candidates if row.docstatus == max((c.docstatus for c in candidates), default=0)]
            if len(best) == 1:
                claimed.setdefault(best[0].name, []).append((record.name, best[0].docstatus))
        for name, claims in claimed.items():
            if len(claims) == 1:  # two records with one number: left to the user
                record, docstatus = claims[0]
                frappe.db.set_value(DOCTYPE, record, {link: name, "erp_status": _status_of(docstatus)}, update_modified=False)
                linked += 1
    return linked


def _free_records(document_type: str, filters: dict | None = None) -> list:
    """Received records of this type with a number whose every ERPNext link is empty or points to a
    cancelled (or deleted) document."""
    records = frappe.get_all(
        DOCTYPE,
        filters={"document_type": document_type, "invoice_number": ["is", "set"], **(filters or {})},
        fields=["name", "company", "supplier", "sender_vkn", "invoice_number", *LINKS.values()],
    )
    live = set()
    for doctype, field in LINKS.items():
        names = {record[field] for record in records if record[field]}
        if names:
            live.update(
                (doctype, name)
                for name in frappe.get_all(doctype, filters={"name": ["in", list(names)], "docstatus": ["<", 2]}, pluck="name")
            )
    return [record for record in records if not any((doctype, record[field]) in live for doctype, field in LINKS.items())]


def _status_of(docstatus: int) -> str:
    return PROCESSED if docstatus == 1 else DRAFT


# Files ---------------------------------------------------------------------------------------------


def received_xml(name: str) -> bytes:
    """The XML attached to a received record (the latest when there are several)."""
    file_url = frappe.db.get_value(
        "File",
        {"attached_to_doctype": DOCTYPE, "attached_to_name": name, "file_name": ["like", "%.xml"]},
        "file_url",
        order_by="creation desc",
    )
    if not file_url:
        frappe.throw(_("{0} kaydında gelen belgenin XML dosyası yok.").format(name), title=_("Görüntüle"))
    content = frappe.get_doc("File", {"file_url": file_url}).get_content()
    return content.encode("utf-8") if isinstance(content, str) else content


def record_pdf_url(doc: Document, xml: bytes | None = None) -> str | None:
    """The file URL of the record's PDF. When it has none yet: the integrator's PDF, and only when the
    integrator gives none, one drawn from the XML with the sender's template (else GİB's); it is
    attached to the record, and every other document gets this same file."""
    file_name = _pdf_name(doc)
    url = frappe.db.get_value(
        "File", {"attached_to_doctype": DOCTYPE, "attached_to_name": doc.name, "file_name": file_name}, "file_url"
    )
    if url:
        return url
    pdf = _integrator_pdf(doc)
    if not pdf and doc.document_type != RECEIPT:  # no drawing of an İrsaliye Yanıtı: the integrator's only
        from trebelge.visual import received_pdf

        pdf = received_pdf(xml or received_xml(doc.name))
    if not pdf:
        return None
    from trebelge.files import attach

    return attach(DOCTYPE, doc.name, file_name, pdf).file_url


def record_pdf(doc: Document, xml: bytes | None = None) -> bytes | None:
    """The record's PDF (see record_pdf_url)."""
    url = record_pdf_url(doc, xml)
    if not url:
        return None
    content = frappe.get_doc("File", {"file_url": url}).get_content()
    return content.encode() if isinstance(content, str) else content


def keep_pdf(doc: Document, xml: bytes) -> None:
    """On storing: the record's PDF (the integrator's, else drawn), and the same file beside the XML
    on the UBL record. A failure is only logged (tried again when a draft is made)."""
    try:
        url = record_pdf_url(doc, xml)
    except Exception:
        url = None
        frappe.log_error(title=_("e-Belge PDF eklenemedi: {0}").format(doc.name))
    try:
        from trebelge.ubl_files import keep

        keep(xml, file_name=doc.invoice_number or doc.uuid, pdf_url=url, draw=False)
    except Exception:
        frappe.log_error(title=_("e-Belge PDF eklenemedi: {0}").format(doc.uuid))


@frappe.whitelist()
def view(name: str) -> None:
    """The received e-Belge as a PDF, as its sender designed it."""
    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("read")
    frappe.local.response.filename = f"{name}.pdf"
    frappe.local.response.filecontent = record_pdf(doc)
    frappe.local.response.type = "pdf"


def _integrator_pdf(doc: Document, raise_error: bool = False) -> bytes | None:
    """The integrator's PDF of a received document; None when it gives none. A failed fetch is
    logged and taken as none, or raised with ``raise_error``."""
    from trebelge.integrators import FILE, integrator_by_id

    if not doc.integrator or doc.integrator == FILE:
        return None
    try:
        return integrator_by_id(doc.company, doc.integrator).document_pdf(doc.document_type, doc.uuid, "IN")
    except Exception:
        if raise_error:
            raise
        frappe.log_error(title=_("Entegratör PDF'i alınamadı: {0}").format(doc.uuid))
        return None


PDF_BATCH = 300  # records a run asks the integrator about: an hourly run takes minutes, not hours
PDF_RETRY_AFTER = 24 * 3600  # a record whose PDF could not be fetched is asked again after a day


def fetch_missing_pdfs(names: list[str] | None = None, limit: int = PDF_BATCH) -> int:
    """Scheduler (hourly, long queue): the PDF of received records that have their XML but no PDF
    (those moved from the integrator apps before trebelge kept received documents), as on receipt:
    the integrator's, drawn locally only when the integrator gives none, kept on the record and, as
    the same file, on its UBL record. At most ``limit`` records a run, so a run never holds up a
    restart for long. A failed fetch draws nothing; that record is asked again a day later. Returns
    the number of records given a PDF. ``names`` limits it to those records."""
    has_pdf = set(
        frappe.get_all(
            "File",
            filters={"attached_to_doctype": DOCTYPE, "file_name": ["like", "%.pdf"]},
            pluck="attached_to_name",
        )
    )
    has_xml = set(
        frappe.get_all(
            "File",
            filters={"attached_to_doctype": DOCTYPE, "file_name": ["like", "%.xml"]},
            pluck="attached_to_name",
        )
    )
    records = frappe.get_all(
        DOCTYPE,
        filters={"name": ["in", names]} if names is not None else None,
        fields=["name", "uuid", "company", "integrator", "document_type", "invoice_number"],
        order_by="creation desc",
    )
    waiting = [
        row
        for row in records
        if row.name not in has_pdf and row.name in has_xml and not frappe.cache.get_value(_pdf_failed_key(row.name))
    ]
    done = failed = 0
    for row in waiting[:limit]:
        try:
            pdf = _integrator_pdf(row, raise_error=True)
            xml = received_xml(row.name)
            if not pdf and row.document_type != RECEIPT:
                from trebelge.visual import received_pdf

                pdf = received_pdf(xml)
            if not pdf:
                continue
            from trebelge.files import attach
            from trebelge.ubl_files import keep

            url = attach(DOCTYPE, row.name, _pdf_name(row), pdf).file_url
            keep(xml, file_name=row.invoice_number or row.uuid, pdf_url=url, draw=False)
            frappe.db.commit()
            done += 1
        except Exception:
            frappe.db.rollback()
            frappe.cache.set_value(_pdf_failed_key(row.name), 1, expires_in_sec=PDF_RETRY_AFTER)
            failed += 1
    if failed:
        frappe.log_error(
            title=_("e-Belge PDF'leri alınamadı"),
            message=_("{0} kaydın PDF'i alınamadı; bir gün sonra yeniden denenir.").format(failed),
        )
    return done


def _pdf_failed_key(name: str) -> str:
    return f"trebelge:received-pdf-failed:{name}"


def _pdf_name(doc: Document) -> str:
    return f"{doc.invoice_number or doc.uuid}.pdf"


# Suppliers -----------------------------------------------------------------------------------------


@frappe.whitelist()
def new_supplier_values(name: str) -> dict:
    """Values for a new Supplier from a received e-Fatura's or e-İrsaliye's sender. Saves nothing."""
    from trebelge.incoming_supplier import sender_party, supplier_values

    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("read")
    frappe.has_permission("Supplier", "create", throw=True)
    if not doc.sender_vkn:
        frappe.throw(_("Belgede gönderenin VKN/TCKN'si yok."))
    if doc.document_type == RECEIPT:
        frappe.throw(_("İrsaliye yanıtını gönderen müşteridir."))
    return supplier_values(sender_party(doc), doc.sender_vkn, doc.supplier_name)


def connect_supplier(doc, method=None) -> None:
    """on_update on Supplier: connect the e-Fatura and e-İrsaliye received from its tax number.

    A new supplier always connects. On insert, ERPNext's own Supplier.on_update runs first and
    db_sets the primary contact, which loads the just-inserted row as the "before" copy, so
    has_value_changed("tax_id") is False by the time this hook runs.
    """
    if doc.disabled or not doc.tax_id:
        return
    if not (doc.flags.in_insert or doc.has_value_changed("tax_id") or doc.has_value_changed("disabled")):
        return
    filters = {"sender_vkn": doc.tax_id, "supplier": ["is", "not set"], "document_type": ["in", [EFATURA, EIRSALIYE]]}
    for name in frappe.get_all(DOCTYPE, filters=filters, pluck="name"):
        received = frappe.get_doc(DOCTYPE, name)
        received.supplier = doc.name
        match_items(received)
        match_documents(received)
        received.save(ignore_permissions=True)


@frappe.whitelist()
def receipt_answer(doctype: str, name: str) -> dict | None:
    """The customer's İrsaliye Yanıtı to the newest e-İrsaliye of a Delivery Note or Stock Entry:
    its result and, per line, the received, short, rejected and oversupplied quantities with the
    reason. None when no answer has come."""
    from trebelge.sending import LINK_FIELDS

    if doctype not in ("Delivery Note", "Stock Entry"):
        frappe.throw(_("{0} bir irsaliye belgesi değil.").format(doctype))
    frappe.get_doc(doctype, name).check_permission("read")
    sent = frappe.get_all(
        SENT,
        filters={LINK_FIELDS[doctype]: name, "document_type": EIRSALIYE, "receipt": ["is", "set"]},
        fields=["name", "receipt", "receipt_result"],
        order_by="creation desc",
        limit=1,
    )
    if not sent:
        return None
    lines = frappe.get_all(
        "TR GIB Gelen e-Belge Yanit Satiri",
        filters={"parent": sent[0].receipt, "parenttype": DOCTYPE, "parentfield": "receipt_lines"},
        fields=["line_id", "item_name", "unit", "received_qty", "short_qty", "rejected_qty", "oversupply_qty", "reject_reason"],
        order_by="idx",
    )
    return {"receipt": sent[0].receipt, "result": sent[0].receipt_result, "lines": lines}
