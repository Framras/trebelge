# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Deleting an ERPNext document keeps its e-Belge files.

Frappe deletes every file attached to a document together with it. For the documents that carry
e-documents, the attachments are often the e-Belge itself: the PDF or XML of an e-Fatura the user
attached, the GİB Portal package, the XML matched by "Eşleştir". ``keep`` runs on ``on_trash``,
which Frappe calls before it removes the attachments, and moves them out of the document into a
folder named after it (File list, "Silinen Belge Ekleri"). The files stay where they are on disk.

When the delete fails (a linked record refuses it), the transaction is rolled back and the files
stay attached. e-Belge records linked to the document are not touched here: they are unlinked and
kept by trebelge.deleting (sending records, a System Manager's delete only) and trebelge.received
(received records); an integrator app unlinks its own.
"""

from __future__ import annotations

import frappe

DOCTYPES = ("Sales Invoice", "Purchase Invoice", "Delivery Note", "Purchase Receipt", "Stock Entry")
FOLDER = "Silinen Belge Ekleri"


def keep(doc, method=None) -> None:
    """on_trash: detach the document's files into its own folder, so Frappe does not delete them."""
    files = frappe.get_all(
        "File", filters={"attached_to_doctype": doc.doctype, "attached_to_name": doc.name, "is_folder": 0}, pluck="name"
    )
    if not files:
        return
    folder = _folder(f"{doc.doctype} {doc.name}".replace("/", "-"))
    for name in files:
        frappe.db.set_value(
            "File",
            name,
            {"attached_to_doctype": None, "attached_to_name": None, "attached_to_field": None, "folder": folder},
            update_modified=False,
        )


def _folder(name: str) -> str:
    """Home/Silinen Belge Ekleri/<name>, made when missing."""
    parent = _make("Home", FOLDER)
    return _make(parent, name)


def _make(parent: str, name: str) -> str:
    path = f"{parent}/{name}"
    if not frappe.db.exists("File", path):
        frappe.get_doc({"doctype": "File", "file_name": name, "is_folder": 1, "folder": parent}).insert(ignore_permissions=True)
    return path
