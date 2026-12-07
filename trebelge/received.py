# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Received e-Fatura: the record "TR GIB Gelen e-Belge" and what is done with it.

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

from datetime import datetime
from typing import Any

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, flt, get_datetime, now_datetime

DOCTYPE = "TR GIB Gelen e-Belge"
EFATURA = "e-Fatura"
ANSWER_PROFILE = "TICARIFATURA"
ANSWER_DAYS = 8
ANSWERABLE_STATUSES = ("Alındı", "Okunamadı")
RETURN_TYPES = ("IADE", "TEVKIFATIADE")
ANSWER_STATUS = {"KABUL": "Kabul Edildi", "RED": "Reddedildi"}
NOT_PROCESSED, DRAFT, PROCESSED = "İşlenmedi", "Taslak", "İşlendi"
# ERPNext DocType made from a received e-Fatura -> the record's link field
LINKS = {"Purchase Invoice": "purchase_invoice", "Sales Invoice": "sales_invoice"}


# Storing -------------------------------------------------------------------------------------------


def store_invoice(company: str, integrator: str, xml: bytes | str, listed: dict[str, Any]) -> Document:
    """Keep a received e-Fatura: the record with its XML, read with its lines matched to Items.

    ``integrator``: the id of the integrator it came through. ``listed``: what the integrator lists
    about it, kept even when the XML cannot be read: ``uuid`` (required), ``number``, ``issue_date``,
    ``sender`` (VKN/TCKN), ``sender_name``, ``profile_id``, ``invoice_type_code``,
    ``payable_amount``, ``currency``, ``received_on``.
    """
    from trebelge.files import attach
    from trebelge.incoming import read_invoice
    from trebelge.incoming_purchase import received_invoice_lines

    is_return = listed.get("invoice_type_code") in RETURN_TYPES
    doc = frappe.get_doc(
        {
            "doctype": DOCTYPE,
            "document_type": EFATURA,
            "company": company,
            "integrator": integrator,
            "uuid": listed["uuid"],
            "invoice_number": listed.get("number"),
            "issue_date": (listed.get("issue_date") or "")[:10] or None,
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

    savepoint = "trebelge_received_read"
    frappe.db.savepoint(savepoint)
    try:
        doc.ubl_invoice = read_invoice(xml, draw_pdf=False)
        if not is_return:
            doc.set("lines", received_invoice_lines(doc.ubl_invoice))
            match_items(doc)
            suggest_templates(doc)
    except Exception as e:
        # The XML is kept on the record; reading can be repeated once the cause is fixed.
        frappe.db.rollback(save_point=savepoint)
        frappe.log_error(title=_("Gelen e-Fatura okunamadı: {0}").format(doc.name))
        doc.update({"status": "Okunamadı", "error": str(e) or type(e).__name__})
    doc.save(ignore_permissions=True)
    keep_pdf(doc, xml if isinstance(xml, bytes) else xml.encode())
    return doc


def is_stored(uuid: str) -> bool:
    return bool(frappe.db.exists(DOCTYPE, {"uuid": uuid}))


def match_items(doc: Document) -> None:
    """Fill the lines' ERPNext item where the supplier's part number, our item code or the
    supplier's item name matches; what the user chose stays."""
    from trebelge.incoming_purchase import items_by_part_no_for_invoice

    if not doc.supplier or not doc.lines:
        return
    items = items_by_part_no_for_invoice(doc.supplier, [line.ubl_line for line in doc.lines])
    for line in doc.lines:
        line.item_code = line.item_code or items.get(line.ubl_line)


def suggest_templates(doc: Document) -> None:
    """Fill the lines' Ürün Vergisi left empty with the Item Tax Template of the KDV rate the line
    states; what the user chose stays."""
    from trebelge.incoming_purchase import templates_for_invoice

    empty = [line for line in doc.lines if not line.item_tax_template]
    if not empty:
        return
    templates = templates_for_invoice(doc.company, [line.ubl_line for line in empty])
    for line in empty:
        line.item_tax_template = templates.get(line.ubl_line)


def _party(doctype: str, tax_id: str | None) -> str | None:
    if not tax_id:
        return None
    return frappe.db.get_value(doctype, {"tax_id": tax_id, "disabled": 0}, "name")


# Fetching and answering ----------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def fetch_now(company: str) -> None:
    """Ask the company's integrator for its new received e-Fatura now; runs on a worker."""
    from trebelge.integrators import get_integrator

    frappe.has_permission(DOCTYPE, "read", throw=True)
    frappe.has_permission("Company", "read", doc=company, throw=True)
    integrator = get_integrator(company)
    if not integrator or EFATURA not in integrator.incoming_types:
        frappe.throw(_("{0} için gelen e-Faturaları alan bir Entegratör seçilmemiş.").format(company))
    integrator.fetch_incoming(EFATURA)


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
    deadline = answer_deadline(doc.received_on)
    if deadline and now_datetime() > deadline:
        frappe.throw(
            _("Yanıt süresi {0} tarihinde doldu (8 gün); fatura sistem üzerinden yanıtlanamaz.").format(
                frappe.format(deadline, {"fieldtype": "Datetime"})
            )
        )
    doc.update({"status": "Yanıt Kuyrukta", "answer": answer, "answer_description": description, "answer_error": None})
    doc.save(ignore_permissions=True)
    frappe.enqueue("trebelge.received.send_answer", queue="long", name=doc.name, enqueue_after_commit=True)
    return doc.status


def answer_deadline(received_on: str | datetime | None) -> datetime | None:
    return add_days(get_datetime(received_on), ANSWER_DAYS) if received_on else None


def send_answer(name: str) -> None:
    """Send a queued KABUL / RED through the integrator the invoice came by (background job)."""
    from trebelge.integrators import integrator_by_id

    doc = frappe.get_doc(DOCTYPE, name)
    if doc.status != "Yanıt Kuyrukta":
        return
    try:
        integrator_by_id(doc.company, doc.integrator).answer_invoice(doc.uuid, doc.answer, doc.answer_description)
    except Exception as e:
        frappe.log_error(title=_("Gelen e-Fatura yanıtı: {0}").format(doc.name))
        # Back to answerable, so the user can try again.
        doc.update(
            {"status": "Alındı" if doc.ubl_invoice else "Okunamadı", "answer": None, "answer_error": str(e) or type(e).__name__}
        )
    else:
        doc.update({"status": ANSWER_STATUS[doc.answer], "answered_on": now_datetime(), "answer_error": None})
    doc.save(ignore_permissions=True)


# ERPNext documents ---------------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def make_purchase_invoice(name: str) -> str:
    """Create a draft Purchase Invoice from a received e-Fatura and link it; returns its name."""
    from trebelge.incoming_purchase import purchase_invoice_from_ubl

    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("read")
    frappe.has_permission("Purchase Invoice", "create", throw=True)
    if doc.invoice_type_code in RETURN_TYPES:
        frappe.throw(_('Bu bir iade faturası; "Satış İadesi Oluştur" ile işlenir.'))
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
    pi = purchase_invoice_from_ubl(doc.ubl_invoice, doc.company, doc.supplier, items=items, templates=templates)
    _link(doc, "Purchase Invoice", pi.name)
    return pi.name


@frappe.whitelist(methods=["POST"])
def make_sales_return(name: str) -> str:
    """Create a draft Sales Invoice return for a customer's return invoice and link it; returns its name.

    The return is made against the submitted Sales Invoice whose Fatura No is the one the return
    invoice names; a return naming several invoices, or an invoice not in ERPNext, is left to the user.
    """
    from trebelge.incoming_sales_return import returned_invoice_numbers, sales_return_from_ubl

    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("read")
    frappe.has_permission("Sales Invoice", "create", throw=True)
    if doc.invoice_type_code not in RETURN_TYPES:
        frappe.throw(_("{0} bir iade faturası değil.").format(doc.invoice_number))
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
    """Link the record to the draft made from it and give the draft its PDF."""
    frappe.db.set_value(DOCTYPE, doc.name, {LINKS[doctype]: name, "erp_status": DRAFT})
    try:
        pdf = record_pdf(doc)
        if pdf:
            _attach_once(doctype, name, _pdf_name(doc), pdf)
    except Exception:
        # The draft is made; a missing copy must not undo it.
        frappe.log_error(title=_("e-Belge PDF eklenemedi: {0}").format(name))


def on_submit(doc, method=None) -> None:
    _set_erp_status(doc, PROCESSED)


def on_cancel(doc, method=None) -> None:
    _set_erp_status(doc, NOT_PROCESSED)


def on_trash(doc, method=None) -> None:
    field = LINKS[doc.doctype]
    for name in frappe.get_all(DOCTYPE, filters={field: doc.name}, pluck="name"):
        frappe.db.set_value(DOCTYPE, name, {field: None, "erp_status": NOT_PROCESSED})


def _set_erp_status(doc, status: str) -> None:
    for name in frappe.get_all(DOCTYPE, filters={LINKS[doc.doctype]: doc.name}, pluck="name"):
        frappe.db.set_value(DOCTYPE, name, "erp_status", status)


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


def record_pdf(doc: Document, xml: bytes | None = None) -> bytes | None:
    """The PDF on the record; when it has none, the integrator's (else one drawn from the XML with
    the sender's template, else GİB's) is attached to it first."""
    file_name = _pdf_name(doc)
    url = frappe.db.get_value(
        "File", {"attached_to_doctype": DOCTYPE, "attached_to_name": doc.name, "file_name": file_name}, "file_url"
    )
    if url:
        content = frappe.get_doc("File", {"file_url": url}).get_content()
        return content.encode() if isinstance(content, str) else content
    pdf = _integrator_pdf(doc)
    if not pdf:
        from trebelge.visual import pdf as render_pdf
        from trebelge.visual import render_received

        pdf = render_pdf(render_received(xml or received_xml(doc.name)))
    if pdf:
        _attach_once(DOCTYPE, doc.name, file_name, pdf)
    return pdf


def keep_pdf(doc: Document, xml: bytes) -> None:
    """On storing: the PDF beside the XML, and the same PDF on the e-Belge (the UBL record, read
    without a drawing of its own). A failure is only logged (tried again when a draft is made)."""
    try:
        pdf = record_pdf(doc, xml)
    except Exception:
        pdf = None
        frappe.log_error(title=_("e-Belge PDF eklenemedi: {0}").format(doc.name))
    try:
        from trebelge.ubl_files import keep

        keep(xml, pdf, doc.invoice_number or doc.uuid)
    except Exception:
        frappe.log_error(title=_("e-Belge PDF eklenemedi: {0}").format(doc.uuid))


@frappe.whitelist()
def view(name: str) -> None:
    """The received e-Fatura as a PDF, as its sender designed it."""
    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("read")
    frappe.local.response.filename = f"{name}.pdf"
    frappe.local.response.filecontent = record_pdf(doc)
    frappe.local.response.type = "pdf"


def _integrator_pdf(doc: Document) -> bytes | None:
    from trebelge.integrators import integrator_by_id

    if not doc.integrator:
        return None
    try:
        return integrator_by_id(doc.company, doc.integrator).document_pdf(doc.document_type, doc.uuid, "IN")
    except Exception:
        frappe.log_error(title=_("Entegratör PDF'i alınamadı: {0}").format(doc.uuid))
        return None


def _pdf_name(doc: Document) -> str:
    return f"{doc.invoice_number or doc.uuid}.pdf"


def _attach_once(doctype: str, name: str, file_name: str, content: bytes) -> None:
    from trebelge.files import attach

    if not frappe.db.exists("File", {"attached_to_doctype": doctype, "attached_to_name": name, "file_name": file_name}):
        attach(doctype, name, file_name, content)


# Suppliers -----------------------------------------------------------------------------------------


@frappe.whitelist()
def new_supplier_values(name: str) -> dict:
    """Values for a new Supplier from a received e-Fatura's sender. Saves nothing."""
    from trebelge.incoming_supplier import supplier_values

    doc = frappe.get_doc(DOCTYPE, name)
    doc.check_permission("read")
    frappe.has_permission("Supplier", "create", throw=True)
    if not doc.sender_vkn:
        frappe.throw(_("Belgede gönderenin VKN/TCKN'si yok."))
    party = frappe.db.get_value("UBL TR Invoice", doc.ubl_invoice, "accountingsupplierparty") if doc.ubl_invoice else None
    return supplier_values(party, doc.sender_vkn, doc.supplier_name)


def connect_supplier(doc, method=None) -> None:
    """on_update on Supplier: connect the e-Fatura received from its tax number.

    A new supplier always connects. On insert, ERPNext's own Supplier.on_update runs first and
    db_sets the primary contact, which loads the just-inserted row as the "before" copy, so
    has_value_changed("tax_id") is False by the time this hook runs.
    """
    if doc.disabled or not doc.tax_id:
        return
    if not (doc.flags.in_insert or doc.has_value_changed("tax_id") or doc.has_value_changed("disabled")):
        return
    for name in frappe.get_all(DOCTYPE, filters={"sender_vkn": doc.tax_id, "supplier": ["is", "not set"]}, pluck="name"):
        received = frappe.get_doc(DOCTYPE, name)
        received.supplier = doc.name
        match_items(received)
        received.save(ignore_permissions=True)
