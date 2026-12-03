# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The e-documents as they were sent: "TR GIB e-Belge Arsivi", one submitted record per document
handed to the integrator, with its XML, the PDF made from it and its visual template.

The record cannot be changed, cancelled or deleted, nor can its files. It links to the sending
record, not to the invoice: a submitted record linking to the invoice would keep ERPNext from
cancelling it.
"""

from __future__ import annotations

import hashlib

import frappe

from trebelge.integrators import Outgoing

ARCHIVE = "TR GIB e-Belge Arsivi"


def keep_sent(record, source_name: str, outgoing: Outgoing) -> str:
    """Keep ``outgoing`` as it is about to be sent for the sending record ``record``."""
    from trebelge.visual import pdf, render_received

    files = {"xml": outgoing.xml, "pdf": pdf(render_received(outgoing.xml))}
    doc = frappe.get_doc(
        {
            "doctype": ARCHIVE,
            "document_type": outgoing.document_type,
            "ettn": outgoing.ettn,
            "company": record.company,
            "source_name": source_name,
            "record_doctype": record.doctype,
            "record_name": record.name,
            "template": outgoing.template,
        }
    ).insert(ignore_permissions=True)
    for kind, content in files.items():
        doc.set(f"{kind}_file", _attach(doc, f"{kind}_file", f"{outgoing.ettn}.{kind}", content))
        doc.set(f"{kind}_sha256", hashlib.sha256(content).hexdigest())
    doc.flags.ignore_permissions = True
    doc.submit()
    return doc.name


def write_number(record, number: str) -> None:
    """The document number, on the copy the integrator accepted (the last one sent)."""
    name = frappe.db.get_value(
        ARCHIVE, {"record_doctype": record.doctype, "record_name": record.name}, order_by="creation desc"
    )
    if name:
        frappe.db.set_value(ARCHIVE, name, "document_number", number)


def _attach(doc, field: str, file_name: str, content: bytes) -> str:
    file = frappe.get_doc(
        {
            "doctype": "File",
            "file_name": file_name,
            "attached_to_doctype": doc.doctype,
            "attached_to_name": doc.name,
            "attached_to_field": field,
            "is_private": 1,
            "content": content,
        }
    ).insert(ignore_permissions=True)
    # Frappe lets a file's owner change it, whatever the record allows.
    file.db_set("owner", "Administrator", update_modified=False)
    return file.file_url
