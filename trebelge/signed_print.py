# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

""""Yazdır" in a document's e-Belge menu: the signed e-Belge's PDF, printed on the user's machine.

Only a signed document is printed, whatever its delivery (e-Arşiv on paper or electronically,
e-Fatura, e-İrsaliye) and whichever integrator signed it: the PDF of the archive's signed copy
("İmzalı", trebelge.archive) whose sending record links the document and has not failed or been
cancelled. The PDF is served inline, so the browser's print dialog opens on it (public/js/signed_print.js).
"""

from __future__ import annotations

import frappe
from frappe import _

from trebelge.archive import ARCHIVE, SIGNED
from trebelge.sent import LINKS, NOT_SENT


def signed_copy(doctype: str, name: str) -> str | None:
    """The newest signed archive copy of ``doctype`` ``name``, or None."""
    link = LINKS.get(doctype)
    if not link:
        return None
    copies = frappe.get_all(
        ARCHIVE,
        filters={"source_name": name, "copy_type": SIGNED, "docstatus": 1},
        fields=["name", "record_doctype", "record_name"],
        order_by="creation desc",
    )
    for copy in copies:
        # Names of different doctypes may be the same: the sending record must link this document.
        if not frappe.db.exists("DocType", copy.record_doctype) or not frappe.get_meta(copy.record_doctype).has_field(link):
            continue
        if frappe.db.exists(copy.record_doctype, {"name": copy.record_name, link: name, "status": ["not in", NOT_SENT]}):
            return copy.name
    return None


@frappe.whitelist()
def has_signed(doctype: str, name: str) -> bool:
    """For the form: is there a signed e-Belge to print?"""
    frappe.get_doc(doctype, name).check_permission("read")
    return bool(signed_copy(doctype, name))


@frappe.whitelist(methods=["GET"])
def signed_pdf(doctype: str, name: str) -> None:
    """The signed e-Belge's PDF, inline (for printing)."""
    frappe.get_doc(doctype, name).check_permission("print")
    copy = signed_copy(doctype, name)
    if not copy:
        frappe.throw(_("{0} için imzalı e-Belge yok; imzalanmadan yazdırılamaz.").format(name), title=_("e-Belge"))
    url, number = frappe.db.get_value(ARCHIVE, copy, ["pdf_file", "document_number"])
    file = frappe.get_doc("File", {"file_url": url, "attached_to_doctype": ARCHIVE, "attached_to_name": copy})
    frappe.local.response.filename = f"{number or name}.pdf"
    frappe.local.response.filecontent = file.get_content()
    frappe.local.response.type = "pdf"
