"""Read incoming UBL-TR documents into the UBL TR DocTypes."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import frappe
from frappe import _

from trebelge.TRUBLBuilder.TRUBLDespatchAdviceBuilder import TRUBLDespatchAdviceBuilder
from trebelge.TRUBLBuilder.TRUBLDirector import TRUBLDirector
from trebelge.TRUBLBuilder.TRUBLInvoiceBuilder import TRUBLInvoiceBuilder

INVOICE_TAG = "{urn:oasis:names:specification:ubl:schema:xsd:Invoice-2}Invoice"
DESPATCH_TAG = "{urn:oasis:names:specification:ubl:schema:xsd:DespatchAdvice-2}DespatchAdvice"
CAC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2}"
CBC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2}"


def read_invoice(xml: bytes) -> str:
    """Store a UBL-TR Invoice as a UBL TR Invoice and return its name (the UUID).

    An invoice whose UUID is already stored is not read again. Does not commit.
    """
    root = ET.fromstring(xml)
    if root.tag != INVOICE_TAG:
        frappe.throw(_("Belge bir UBL-TR faturası değil: {0}").format(root.tag))
    uuid = (root.findtext(CBC + "UUID") or "").strip()
    if not uuid:
        frappe.throw(_("Faturada UUID (ETTN) yok."))
    if not frappe.db.exists("UBL TR Invoice", uuid):
        builder = TRUBLInvoiceBuilder(root, CAC, CBC, uuid)
        TRUBLDirector(builder).make_tr_ubl_invoice()
        builder.get_document()
    return uuid


def read_despatch(xml: bytes) -> str:
    """Store a UBL-TR DespatchAdvice as a UBL TR Despatch Advice and return its name (the UUID).

    A despatch whose UUID is already stored is not read again. Does not commit.
    """
    root = ET.fromstring(xml)
    if root.tag != DESPATCH_TAG:
        frappe.throw(_("Belge bir UBL-TR e-İrsaliyesi değil: {0}").format(root.tag))
    uuid = (root.findtext(CBC + "UUID") or "").strip()
    if not uuid:
        frappe.throw(_("İrsaliyede UUID (ETTN) yok."))
    if not frappe.db.exists("UBL TR Despatch Advice", uuid):
        builder = TRUBLDespatchAdviceBuilder(root, CAC, CBC, uuid)
        TRUBLDirector(builder).make_tr_ubl_despatchadvice()
        builder.get_document()
    return uuid
