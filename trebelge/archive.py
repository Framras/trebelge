# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The e-documents as they were sent: "TR GIB e-Belge Arsivi", submitted records with a document's
XML, its PDF and its visual template. Each document has two kinds of copy:

- "Gönderilen": what is handed to the integrator, kept just before (not signed yet);
- "İmzalı": the signed document, the legal original, kept once GİB has completed it.

The record cannot be changed, cancelled or deleted, nor can its files. It links to the sending
record, not to the invoice: a submitted record linking to the invoice would keep ERPNext from
cancelling it.
"""

from __future__ import annotations

import hashlib

import frappe
from frappe import _
from lxml import etree

from trebelge.integrators import Outgoing

ARCHIVE = "TR GIB e-Belge Arsivi"
SENT, SIGNED = "Gönderilen", "İmzalı"
SIGNATURE = "{http://www.w3.org/2000/09/xmldsig#}SignatureValue"


def keep_sent(record, source_name: str, outgoing: Outgoing) -> str:
    """Keep ``outgoing`` as it is about to be sent for the sending record ``record``."""
    from trebelge.visual import received_pdf

    values = {
        "copy_type": SENT,
        "document_type": outgoing.document_type,
        "ettn": outgoing.ettn,
        "source_name": source_name,
        "template": outgoing.template,
    }
    return _keep(record, values, outgoing.ettn, outgoing.xml, received_pdf(outgoing.xml))


def last_sent(record) -> Outgoing | None:
    """The document as it was last handed to the integrator for the sending record ``record``, from its
    copy here: to ask the integrator about it (``find_invoice``, ``find_despatch``) and to record it when
    found, not to send it. The receiver's tax number is not kept and is empty."""
    from trebelge.visual import PARSER

    copy = frappe.db.get_value(
        ARCHIVE,
        {"record_doctype": record.doctype, "record_name": record.name, "copy_type": SENT},
        ["name", "document_type", "ettn", "template", "xml_file"],
        order_by="creation desc",
        as_dict=True,
    )
    if not copy:
        return None
    file = frappe.get_doc("File", {"attached_to_doctype": ARCHIVE, "attached_to_name": copy.name, "file_url": copy.xml_file})
    xml = file.get_content(encodings=[])  # the bytes, not decoded
    root = etree.fromstring(xml, PARSER)
    return Outgoing(
        document_type=copy.document_type,
        profile=(root.findtext("{*}ProfileID") or "").strip(),
        xml=xml,
        ettn=copy.ettn,
        number=(root.findtext("{*}ID") or "").strip(),
        prefix=None,
        sender_tax_id=(frappe.get_cached_value("Company", record.company, "tax_id") or "").strip(),
        sender_alias=None,
        receiver_tax_id="",
        receiver_alias=record.receiver_alias,
        template=copy.template,
    )


def keep_signed(
    record, source_name: str, document_type: str, ettn: str, number: str, xml: bytes, pdf: bytes, template: str | None = None
) -> str:
    """Keep the signed document (``xml``, ``pdf``) of the sending record ``record``. ``template``:
    its XSLT; without one, that of the copy sent."""
    from trebelge.visual import PARSER

    if etree.fromstring(xml, PARSER).find(f".//{SIGNATURE}") is None:
        frappe.throw(_("{0}: XML imzalı değil.").format(number), title=_("e-Belge Arşivi"))
    values = {
        "copy_type": SIGNED,
        "document_type": document_type,
        "document_number": number,
        "ettn": ettn,
        "source_name": source_name,
        "template": template
        or frappe.db.get_value(
            ARCHIVE, {"ettn": ettn, "copy_type": SENT}, "template", order_by="creation desc"
        ),
    }
    return _keep(record, values, number, xml, pdf)


def keep_copy(record, source_name: str, document_type: str, ettn: str, number: str, xml: bytes, pdf: bytes) -> str:
    """Keep a document issued without an integrator here (GİB Portal, or another system's, matched by
    "Eşleştir") for its sending record: as the signed copy when it is signed, else as sent."""
    from trebelge.visual import PARSER

    if etree.fromstring(xml, PARSER).find(f".//{SIGNATURE}") is not None:
        return keep_signed(record, source_name, document_type, ettn, number, xml, pdf)
    values = {"copy_type": SENT, "document_type": document_type, "document_number": number, "ettn": ettn, "source_name": source_name}
    return _keep(record, values, number, xml, pdf)


def _keep(record, values: dict, file_name: str, xml: bytes, pdf: bytes) -> str:
    doc = frappe.get_doc(
        {
            "doctype": ARCHIVE,
            "company": record.company,
            "record_doctype": record.doctype,
            "record_name": record.name,
            **values,
        }
    ).insert(ignore_permissions=True)
    for kind, content in (("xml", xml), ("pdf", pdf)):
        doc.set(f"{kind}_file", _attach(doc, f"{kind}_file", f"{file_name}.{kind}", content))
        doc.set(f"{kind}_sha256", hashlib.sha256(content).hexdigest())
    doc.flags.ignore_permissions = True
    doc.submit()
    # The e-Belge is the UBL record: it gets each copy too (trebelge.ubl_files).
    from trebelge.ubl_files import keep

    keep(xml, pdf, file_name)
    return doc.name


def write_number(record, number: str) -> None:
    """The document number, on the copy the integrator accepted (the last one sent)."""
    name = frappe.db.get_value(
        ARCHIVE,
        {"record_doctype": record.doctype, "record_name": record.name, "copy_type": SENT},
        order_by="creation desc",
    )
    if name:
        frappe.db.set_value(ARCHIVE, name, "document_number", number)


def _attach(doc, field: str, file_name: str, content: bytes) -> str:
    from trebelge.files import attach

    return attach(doc.doctype, doc.name, file_name, content, field=field, owner="Administrator").file_url
