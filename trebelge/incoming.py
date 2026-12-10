"""Read incoming UBL-TR documents into the UBL TR DocTypes."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import frappe
from frappe import _

from trebelge.TRUBLBuilder.TRUBLCreditNoteBuilder import TRUBLCreditNoteBuilder
from trebelge.TRUBLBuilder.TRUBLDespatchAdviceBuilder import TRUBLDespatchAdviceBuilder
from trebelge.TRUBLBuilder.TRUBLDirector import TRUBLDirector
from trebelge.TRUBLBuilder.TRUBLInvoiceBuilder import TRUBLInvoiceBuilder
from trebelge.TRUBLBuilder.TRUBLReceiptAdviceBuilder import TRUBLReceiptAdviceBuilder

INVOICE_TAG = "{urn:oasis:names:specification:ubl:schema:xsd:Invoice-2}Invoice"
DESPATCH_TAG = "{urn:oasis:names:specification:ubl:schema:xsd:DespatchAdvice-2}DespatchAdvice"
CREDITNOTE_TAG = "{urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2}CreditNote"
RECEIPT_TAG = "{urn:oasis:names:specification:ubl:schema:xsd:ReceiptAdvice-2}ReceiptAdvice"
APPLICATION_RESPONSE_TAG = "{urn:oasis:names:specification:ubl:schema:xsd:ApplicationResponse-2}ApplicationResponse"
CAC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2}"
CBC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2}"
# Documents share parties, items and codes: two workers reading at once inserted the same shared
# record twice or saved it over each other. Reading is serialized until the reader's transaction ends.
READ_LOCK = "trebelge_ubl_read"
READ_LOCK_WAIT = 600  # seconds


def _hold_read_lock() -> None:
    """Hold the database's named lock for reading UBL documents until this transaction commits or
    rolls back, so a shared record another worker inserted is committed before this one looks."""
    if frappe.db.db_type != "mariadb" or frappe.local.flags.get("trebelge_read_lock"):
        return
    if not frappe.db.sql("SELECT GET_LOCK(%s, %s)", (READ_LOCK, READ_LOCK_WAIT))[0][0]:
        frappe.throw(_("Başka bir işlem gelen belgeleri okuyor; biraz sonra yeniden deneyin."))
    frappe.local.flags.trebelge_read_lock = True
    frappe.db.after_commit.add(_release_read_lock)
    frappe.db.after_rollback.add(_release_read_lock)


def _release_read_lock() -> None:
    if frappe.local.flags.pop("trebelge_read_lock", None):
        frappe.db.sql("SELECT RELEASE_LOCK(%s)", (READ_LOCK,))


def read_invoice(xml: bytes, draw_pdf: bool = True) -> str:
    """Store a UBL-TR Invoice as a UBL TR Invoice and return its name (the UUID).

    An invoice whose UUID is already stored is not read again. Does not commit.
    """
    root = ET.fromstring(xml)
    if root.tag != INVOICE_TAG:
        frappe.throw(_("Belge bir UBL-TR faturası değil: {0}").format(root.tag))
    uuid = (root.findtext(CBC + "UUID") or "").strip()
    if not uuid:
        frappe.throw(_("Faturada UUID (ETTN) yok."))
    _hold_read_lock()
    if not frappe.db.exists("UBL TR Invoice", uuid):
        builder = TRUBLInvoiceBuilder(root, CAC, CBC, uuid)
        TRUBLDirector(builder).make_tr_ubl_invoice()
        builder.get_document()
    _keep_files(xml, draw_pdf)
    return uuid


def read_despatch(xml: bytes, draw_pdf: bool = True) -> str:
    """Store a UBL-TR DespatchAdvice as a UBL TR Despatch Advice and return its name (the UUID).

    A despatch whose UUID is already stored is not read again. Does not commit.
    """
    root = ET.fromstring(xml)
    if root.tag != DESPATCH_TAG:
        frappe.throw(_("Belge bir UBL-TR e-İrsaliyesi değil: {0}").format(root.tag))
    uuid = (root.findtext(CBC + "UUID") or "").strip()
    if not uuid:
        frappe.throw(_("İrsaliyede UUID (ETTN) yok."))
    _hold_read_lock()
    if not frappe.db.exists("UBL TR Despatch Advice", uuid):
        builder = TRUBLDespatchAdviceBuilder(root, CAC, CBC, uuid)
        TRUBLDirector(builder).make_tr_ubl_despatchadvice()
        builder.get_document()
    _keep_files(xml, draw_pdf)
    return uuid


def read_creditnote(xml: bytes, draw_pdf: bool = False) -> str:
    """Store a UBL-TR CreditNote (e.g. e-Müstahsil Makbuzu) as a UBL TR Credit Note; return its UUID.

    Only the UBL record is kept: no ERPNext document is made or required, so reading never waits on
    a mapping. A credit note whose UUID is already stored is not read again. Does not commit.
    """
    root = ET.fromstring(xml)
    if root.tag != CREDITNOTE_TAG:
        frappe.throw(_("Belge bir UBL-TR CreditNote değil: {0}").format(root.tag))
    uuid = (root.findtext(CBC + "UUID") or "").strip()
    if not uuid:
        frappe.throw(_("Belgede UUID (ETTN) yok."))
    _hold_read_lock()
    if not frappe.db.exists("UBL TR Credit Note", {"uuid": uuid}):
        builder = TRUBLCreditNoteBuilder(root, CAC, CBC, uuid)
        TRUBLDirector(builder).make_tr_ubl_creditnote()
        builder.get_document()
    _keep_files(xml, draw_pdf)
    return uuid


def read_receipt(xml: bytes, draw_pdf: bool = True) -> str:
    """Store a UBL-TR ReceiptAdvice (e-İrsaliye yanıtı) as a UBL TR Receipt Advice; return its UUID.

    A receipt advice whose UUID is already stored is not read again. Does not commit.
    """
    root = ET.fromstring(xml)
    if root.tag != RECEIPT_TAG:
        frappe.throw(_("Belge bir UBL-TR irsaliye yanıtı değil: {0}").format(root.tag))
    uuid = (root.findtext(CBC + "UUID") or "").strip()
    if not uuid:
        frappe.throw(_("İrsaliye yanıtında UUID (ETTN) yok."))
    _hold_read_lock()
    if not frappe.db.exists("UBL TR Receipt Advice", uuid):
        builder = TRUBLReceiptAdviceBuilder(root, CAC, CBC, uuid)
        TRUBLDirector(builder).make_tr_ubl_receiptadvice()
        builder.get_document()
    _keep_files(xml, draw_pdf)
    return uuid


def _keep_files(xml: bytes, draw_pdf: bool = True) -> None:
    """The document's XML and PDF on the UBL record just read (trebelge.ubl_files).

    ``draw_pdf`` False: the XML only; an integrator that supplies the document's PDF gives it with
    ``trebelge.ubl_files.keep(xml, pdf)`` (drawn only when it has none).
    """
    from trebelge.ubl_files import keep

    keep(xml, draw=draw_pdf)
