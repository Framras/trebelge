# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Deleting an ERPNext document that has an e-Belge, and linking the e-Belge again (user, 17 December
2026). e-Belge here is every UBL-TR form: e-Fatura, e-Arşiv, e-İrsaliye and the answers.

A System Manager may delete a Sales Invoice, Purchase Invoice, Delivery Note or Stock Entry whose
e-Belge was sent (a submitted one is cancelled first, as always). The e-Belge is never deleted: its
sending record ("TR GIB Giden e-Belge"), its state at GİB, its archive copies and its UBL record stay.
``on_trash`` runs before Frappe's own link check and unlinks the sending records, each with a comment
that names the deleted document. Everyone else is told that only a System Manager may delete it, and
the document stays. A document being sent (Kuyrukta) is not deleted. Received records ("TR GIB Gelen
e-Belge") are unlinked on delete by trebelge.received.on_trash, as before.

The form's Delete first collects the documents linked to the one being deleted and deletes them with it.
Sending records are in ``ignore_links_on_delete`` (hooks), so it leaves them, and their archive copies,
out. Frappe's link check then no longer protects the customer, supplier and company of a sending record
either: ``keep_party`` refuses their delete.

The e-Belge can be linked to an ERPNext document again (``relink``):
- "Belgeye Bağla" on the sending record (public/js on the record's form): the user picks the
  document, of the kinds the e-Belge may be, of the record's company;
- "Eşleştir" with its XML (UBL TR Process Files, or "Gönderilmiş e-Belgeleri Al ve Eşleştir"): the
  record whose document was deleted is matched again like a new file (trebelge.assign_sent).
The document then holds it as a matched one does (trebelge.assign_sent.mark): its ETTN, closed for
sending, its scenario and number; its status follows the record again.
"""

from __future__ import annotations

import frappe
from frappe import _

from trebelge.sending import LINK_FIELDS, QUEUED, RECORD, linked_source
from trebelge.sent_answers import ANSWER_TYPES

ROLE = "System Manager"
# The record's e-Belge kind -> the documents it may belong to (a Purchase Invoice only as a return).
DOCUMENTS = {
    "e-Fatura": ("Sales Invoice", "Purchase Invoice"),
    "e-Arşiv": ("Sales Invoice", "Purchase Invoice"),
    "e-İrsaliye": ("Delivery Note", "Stock Entry"),
}
# Document -> its party field (None: a Stock Entry, the company itself is the receiver).
PARTY = {"Sales Invoice": "customer", "Purchase Invoice": "supplier", "Delivery Note": "customer", "Stock Entry": None}


# Deleting -----------------------------------------------------------------------------------------


def on_trash(doc, method=None) -> None:
    """Unlink and keep the sending records of a document a System Manager deletes (see the module)."""
    link = LINK_FIELDS.get(doc.doctype)
    if not link:
        return
    records = frappe.get_all(RECORD, filters={link: doc.name}, fields=["name", "status"], order_by="creation asc")
    if not records:
        return
    if ROLE not in frappe.get_roles():
        frappe.throw(
            _("{0} {1} e-Belge kaydına bağlı ({2}); yalnız Sistem Yöneticisi silebilir.").format(
                _(doc.doctype), doc.name, ", ".join(r.name for r in records)
            ),
            title=_("e-Belge"),
        )
    if any(r.status == QUEUED for r in records):
        frappe.throw(_("{0} e-belge olarak gönderilmek üzere kuyrukta; silinemez.").format(doc.name), title=_("e-Belge"))
    message = _(
        "{0} {1}, {2} tarafından silindi. e-Belge kaydı korunuyor; \"Belgeye Bağla\" ile ya da XML'i "
        "Eşleştir ile başka bir belgeye bağlanabilir."
    ).format(_(doc.doctype), doc.name, frappe.session.user)
    for record in records:
        frappe.db.set_value(RECORD, record.name, link, None, update_modified=False)
        frappe.get_doc(RECORD, record.name).add_comment("Info", message)


def keep_party(doc, method=None) -> None:
    """on_trash of a Customer, Supplier or Company: not deleted while a sending record names it."""
    count = frappe.db.count(RECORD, {frappe.scrub(doc.doctype): doc.name})
    if count:
        frappe.throw(
            _("{0} {1}, {2} gönderilmiş e-Belge kaydında geçiyor; silinemez.").format(_(doc.doctype), doc.name, count),
            frappe.LinkExistsError,
            title=_("e-Belge"),
        )


# Linking again ------------------------------------------------------------------------------------


def unlinked_record(ettn: str | None) -> str | None:
    """The sending record of ``ettn`` whose document was deleted, if there is one."""
    if not ettn:
        return None
    for name in frappe.get_all(RECORD, filters={"ettn": ettn}, pluck="name"):
        record = frappe.get_doc(RECORD, name)
        if record.document_type not in ANSWER_TYPES and not linked_source(record):
            return name
    return None


@frappe.whitelist(methods=["POST"])
def relink(record: str, doctype: str, name: str) -> str:
    """"Belgeye Bağla": link the e-Belge of a sending record whose document was deleted to
    ``doctype``/``name``; returns what was done, for the user."""
    from trebelge.assign_sent import mark
    from trebelge.ebelge_status import follow

    doc_record = frappe.get_doc(RECORD, record)
    doc_record.check_permission("write")
    _check(doc_record, doctype, name)
    doc = frappe.get_doc(doctype, name)
    mark(doc, doc_record.invoice_number, doc_record.ettn, doc_record.profile_id)
    frappe.db.set_value(RECORD, record, LINK_FIELDS[doctype], name, update_modified=False)
    doc_record.reload()
    follow(doc_record)
    _attach_pdf(doc_record, doctype, name)
    message = _("e-Belge {0} (ETTN {1}) {2} {3} belgesine bağlandı ({4}).").format(
        doc_record.invoice_number or record, doc_record.ettn, _(doctype), name, frappe.session.user
    )
    doc_record.add_comment("Info", message)
    doc.add_comment("Info", message)
    return message


def _check(record, doctype: str, name: str) -> None:
    """The document may hold the record's e-Belge: the record has none, the kind fits, same company,
    submitted, the same party (by tax id)."""
    if record.document_type in ANSWER_TYPES:
        frappe.throw(_("Yanıt kayıtları bir ERPNext belgesine bağlanmaz."), title=_("e-Belge"))
    if linked_source(record):
        frappe.throw(_("{0} zaten {1} belgesine bağlı.").format(record.name, linked_source(record)[1]), title=_("e-Belge"))
    if doctype not in DOCUMENTS.get(record.document_type, ()):
        frappe.throw(_("{0} kaydı {1} belgesine bağlanamaz.").format(record.document_type, _(doctype)), title=_("e-Belge"))
    values = frappe.db.get_value(doctype, name, ["docstatus", "company", *filter(None, [PARTY[doctype]])], as_dict=True)
    if not values:
        frappe.throw(_("{0} {1} yok.").format(_(doctype), name), title=_("e-Belge"))
    if doctype == "Purchase Invoice" and not frappe.db.get_value(doctype, name, "is_return"):
        frappe.throw(_("Alış faturasına yalnız iade e-Belgesi bağlanır."), title=_("e-Belge"))
    if values.docstatus != 1:
        frappe.throw(_("{0} onaylanmış değil.").format(name), title=_("e-Belge"))
    if values.company != record.company:
        frappe.throw(_("{0} {1} şirketinin değil.").format(name, record.company), title=_("e-Belge"))
    party_field = PARTY[doctype]
    if party_field and record.get(party_field):
        party_doctype = "Customer" if party_field == "customer" else "Supplier"
        expected = (frappe.db.get_value(party_doctype, record.get(party_field), "tax_id") or "").strip()
        found = (frappe.db.get_value(party_doctype, values.get(party_field), "tax_id") or "").strip()
        if record.get(party_field) != values.get(party_field) and (not expected or expected != found):
            frappe.throw(
                _("{0} karşı tarafı ({1}) e-Belgedekiyle ({2}) aynı değil.").format(name, values.get(party_field), record.get(party_field)),
                title=_("e-Belge"),
            )


def _attach_pdf(record, doctype: str, name: str) -> None:
    """The e-Belge's newest PDF on the document too (the document gets only the PDF): the record's,
    else its newest archive copy's (a matched e-Belge keeps it there only)."""
    from trebelge.archive import ARCHIVE
    from trebelge.files import attach_existing

    pdf = frappe.get_all(
        "File",
        filters={"attached_to_doctype": RECORD, "attached_to_name": record.name, "file_name": ["like", "%.pdf"]},
        pluck="file_url",
        order_by="creation desc",
        limit=1,
    ) or frappe.get_all(
        ARCHIVE,
        filters={"record_doctype": RECORD, "record_name": record.name, "pdf_file": ["is", "set"]},
        pluck="pdf_file",
        order_by="creation desc",
        limit=1,
    )
    if pdf:
        attach_existing(pdf[0], doctype, name, f"{record.invoice_number or record.ettn}.pdf")
