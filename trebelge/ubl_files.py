# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The e-Belge is the UBL record: its XML and its PDF are attached to it.

A UBL-TR document is stored as "UBL TR Invoice", "UBL TR Despatch Advice", "UBL TR Receipt Advice" or
"UBL TR Application Response",
named by its UUID, whichever integrator carried it. That record keeps the document's XML and PDF:

- a received document, when it is read (trebelge.incoming);
- a sent document, with every copy the archive keeps (trebelge.archive): the copy handed to the
  integrator and the signed one.

The PDF is the integrator's when it gives one, else rendered from the XML with the template it
carries (trebelge.visual). An integrator that supplies PDFs reads the received document without a
PDF (``read_invoice(xml, draw_pdf=False)``) and then gives its own with ``keep(xml, pdf)``; the same
file on the integrator's record and here is one file on disk. Each file is attached once (by name).
ERPNext documents get only the PDF (the integrator apps); deleting them never touches the UBL
record.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import frappe
from frappe import _

from trebelge.incoming import APPLICATION_RESPONSE_TAG, CBC, CREDITNOTE_TAG, DESPATCH_TAG, INVOICE_TAG, RECEIPT_TAG

DOCTYPES = {
    INVOICE_TAG: "UBL TR Invoice",
    DESPATCH_TAG: "UBL TR Despatch Advice",
    RECEIPT_TAG: "UBL TR Receipt Advice",
    CREDITNOTE_TAG: "UBL TR Credit Note",
    APPLICATION_RESPONSE_TAG: "UBL TR Application Response",
}


def keep(
    xml: bytes, pdf: bytes | None = None, file_name: str | None = None, draw: bool = True, pdf_url: str | None = None
) -> str | None:
    """Attach ``xml`` and its PDF to the UBL record of its UUID; returns the record's name, or None
    when there is no such record. ``file_name``: without extension; the document number by
    default (its UUID when it has none). ``pdf_url``: a PDF already kept (a received record's),
    attached as the same file. Without either, one is drawn from the XML, unless ``draw`` is False
    (the integrator will give its own)."""
    root = ET.fromstring(xml)
    doctype = DOCTYPES.get(root.tag)
    uuid = (root.findtext(CBC + "UUID") or "").strip()
    if not doctype or not uuid or not frappe.db.exists(doctype, uuid):
        return None
    base = file_name or (root.findtext(CBC + "ID") or "").strip() or uuid
    _attach(doctype, uuid, f"{base}.xml", xml)
    if pdf_url:
        if not _has(doctype, uuid, f"{base}.pdf"):
            from trebelge.files import attach_existing

            attach_existing(pdf_url, doctype, uuid, f"{base}.pdf")
        return uuid
    if (pdf is not None or draw) and not _has(doctype, uuid, f"{base}.pdf"):
        try:
            if pdf is None:
                from trebelge.visual import pdf as render_pdf
                from trebelge.visual import render_received

                pdf = render_pdf(render_received(xml))
            _attach(doctype, uuid, f"{base}.pdf", pdf)
        except Exception:
            # The XML is kept; a PDF that cannot be made must not stop reading or sending.
            frappe.log_error(title=_("e-Belge PDF'i oluşturulamadı: {0}").format(base))
    return uuid


def _has(doctype: str, name: str, file_name: str) -> bool:
    return bool(frappe.db.exists("File", {"attached_to_doctype": doctype, "attached_to_name": name, "file_name": file_name}))


def _attach(doctype: str, name: str, file_name: str, content: bytes) -> None:
    if _has(doctype, name, file_name):
        return
    from trebelge.files import attach

    attach(doctype, name, file_name, content, owner="Administrator")
