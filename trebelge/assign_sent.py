# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Assign e-documents sent from another system to their ERPNext documents.

The user uploads the sent e-Fatura, e-Arşiv and e-İrsaliye XML files (one XML, or a ZIP of many)
on "UBL TR Process Files" and presses "Eşleştir". Each XML is assigned to the submitted document
that holds its number (Sales Invoice → Fatura No, Delivery Note → İrsaliye No) when the customer's
tax id is the one in the XML and the sender is the document's company. The document then:

- keeps the XML's ETTN in "e-Belge ETTN" (``ebelge_ettn``): it counts as sent (trebelge.sent),
  so its e-Belge fields are locked;
- is closed for e-Belge sending (trebelge.closed), so it is never sent again;
- gets, on an e-Fatura, the scenario the XML was issued with;
- gets its e-Belge: the XML is read into its UBL record, a sending record ("TR GIB Giden e-Belge",
  Entegratör ``eslestir``) is made, and the archive keeps the XML and PDF under it, and so does the
  UBL record (trebelge.ubl_files). The document itself gets only the PDF.

Nothing is guessed: a file that matches no document, or whose tax ids disagree, is listed with the
reason and left alone.
"""

from __future__ import annotations

import io
import zipfile

import frappe
from frappe import _
from lxml import etree

from trebelge.closed import FIELD as CLOSED
from trebelge.incoming import CAC, CBC, DESPATCH_TAG, INVOICE_TAG

SETTINGS = "UBL TR Process Files"
ETTN = "ebelge_ettn"
SCENARIO = "efatura_scenario"
SAVEPOINT = "trebelge_assign_sent"
MAX_XML_BYTES = 20 * 1024 * 1024
MAX_FILES = 20000
TAX_SCHEMES = ("VKN", "TCKN")
SCENARIOS = {"TICARIFATURA": "Ticari", "TEMELFATURA": "Temel"}
# root tag → (doctype, number field, sender party path, customer party path)
KINDS = {
    INVOICE_TAG: ("Sales Invoice", "fatura_no", "AccountingSupplierParty", "AccountingCustomerParty"),
    DESPATCH_TAG: ("Delivery Note", "custom_irsaliye_no", "DespatchSupplierParty", "DeliveryCustomerParty"),
}


@frappe.whitelist(methods=["POST"])
def assign() -> str:
    """The "Eşleştir" button: read the uploaded file on a worker; the result is written on the screen."""
    frappe.has_permission(SETTINGS, "write", throw=True)
    file_url = frappe.db.get_single_value(SETTINGS, "sent_files")
    if not file_url:
        frappe.throw(_("Önce XML ya da ZIP dosyasını yükleyin."), title=_("e-Belge"))
    frappe.enqueue(
        "trebelge.assign_sent.run", queue="long", timeout=3600, file_url=file_url, user=frappe.session.user, enqueue_after_commit=True
    )
    return _("Dosya arka planda okunuyor; bitince bildirilir ve sonuç bu ekrana yazılır.")


def run(file_url: str, user: str) -> None:
    """Background job: assign every XML of the uploaded file, write the result, tell the user."""
    frappe.set_user(user)
    try:
        lines = assign_files(_xml_files(file_url))
    except Exception as e:
        frappe.db.rollback()
        frappe.log_error(title=_("Gönderilmiş e-belge eşleştirme"))
        lines = [_("Dosya okunamadı: {0}").format(str(e) or type(e).__name__)]
    result = "\n".join(lines)
    frappe.db.set_single_value(SETTINGS, {"assign_result": result, "last_run": frappe.utils.now_datetime()})
    frappe.db.commit()  # background job
    frappe.publish_realtime(
        "msgprint", {"title": _("e-Belge"), "message": frappe.utils.escape_html(lines[0])}, user=user
    )


def assign_files(files: list[tuple[str, bytes]]) -> list[str]:
    """Assign each (file name, XML) and return the result: a summary line, then one line a file."""
    read = [(name, _read(xml)) for name, xml in files]
    found = _documents([doc for _name, doc in read if isinstance(doc, dict)])
    counts, lines = {}, []
    for (name, xml), (_name, xml_doc) in zip(files, read):
        if isinstance(xml_doc, str):
            outcome, text = "skipped", xml_doc
        else:
            outcome, text = _assign_one(xml_doc, found, xml)
        counts[outcome] = counts.get(outcome, 0) + 1
        lines.append(f"{name}: {text}")
    summary = _("{0} dosya: {1} eşleştirildi, {2} zaten eşleşmişti, {3} eşleştirilmedi.").format(
        len(files), counts.get("assigned", 0), counts.get("already", 0), counts.get("skipped", 0) + counts.get("failed", 0)
    )
    return [summary, *lines]


def _read(xml: bytes) -> dict | str:
    """The fields of a sent e-document needed to assign it, or why it cannot be."""
    from trebelge.visual import PARSER

    try:
        root = etree.fromstring(xml, PARSER)
    except etree.XMLSyntaxError:
        return _("XML okunamadı.")
    if root.tag not in KINDS:
        return _("e-Fatura ya da e-İrsaliye değil.")
    doctype, field, sender_path, customer_path = KINDS[root.tag]
    number = (root.findtext(CBC + "ID") or "").strip()
    ettn = (root.findtext(CBC + "UUID") or "").strip().upper()
    if not number or not ettn:
        return _("Belge numarası ya da ETTN yok.")
    return {
        "doctype": doctype,
        "field": field,
        "number": number,
        "ettn": ettn,
        "profile": (root.findtext(CBC + "ProfileID") or "").strip(),
        "sender": _tax_ids(root.find(f"{CAC}{sender_path}/{CAC}Party")),
        "customer": _tax_ids(root.find(f"{CAC}{customer_path}/{CAC}Party")),
    }


def _tax_ids(party) -> set[str]:
    if party is None:
        return set()
    ids = party.findall(f"{CAC}PartyIdentification/{CBC}ID")
    return {(i.text or "").strip() for i in ids if i.get("schemeID") in TAX_SCHEMES and (i.text or "").strip()}


def _documents(read: list[dict]) -> dict[tuple[str, str], frappe._dict]:
    """The documents holding the numbers read, with their customer's and company's tax ids."""
    found = {}
    for doctype, field in {(d["doctype"], d["field"]) for d in read}:
        numbers = sorted({d["number"] for d in read if d["doctype"] == doctype})
        if not frappe.get_meta(doctype).has_field(field):
            continue
        rows = frappe.get_all(
            doctype,
            filters={field: ["in", numbers]},
            fields=["name", field, "docstatus", "customer", "company", "is_return", ETTN],
        )
        customers = dict(
            frappe.get_all("Customer", filters={"name": ["in", sorted({r.customer for r in rows})]}, fields=["name", "tax_id"], as_list=True)
        )
        companies = dict(
            frappe.get_all("Company", filters={"name": ["in", sorted({r.company for r in rows})]}, fields=["name", "tax_id"], as_list=True)
        )
        for row in rows:
            row.customer_tax_id = (customers.get(row.customer) or "").strip()
            row.company_tax_id = (companies.get(row.company) or "").strip()
            found[doctype, row[field]] = row
    return found


def _assign_one(read: dict, found: dict, xml: bytes) -> tuple[str, str]:
    row = found.get((read["doctype"], read["number"]))
    doctype, number = _(read["doctype"]), read["number"]
    if not row:
        return "skipped", _("{0} numaralı {1} yok.").format(number, doctype)
    if row.docstatus != 1:
        return "skipped", _("{0} onaylanmış değil.").format(row.name)
    if row.get(ETTN):
        if row.get(ETTN).upper() == read["ettn"]:
            return "already", _("{0} zaten eşleşmiş.").format(row.name)
        return "skipped", _("{0} başka bir ETTN ile eşleşmiş: {1}.").format(row.name, row.get(ETTN))
    if row.company_tax_id not in read["sender"]:
        return "skipped", _("Gönderen {0} şirketi değil (vergi no {1}); gelen belge olabilir.").format(
            row.company, ", ".join(sorted(read["sender"])) or "-"
        )
    if row.customer_tax_id not in read["customer"]:
        return "skipped", _("{0} müşterisinin vergi numarası ({1}) XML'dekiyle ({2}) aynı değil.").format(
            row.name, row.customer_tax_id or "-", ", ".join(sorted(read["customer"])) or "-"
        )
    frappe.db.savepoint(SAVEPOINT)
    try:
        _write(row.name, read, xml)
    except Exception as e:
        frappe.db.rollback(save_point=SAVEPOINT)
        frappe.clear_last_message()
        return "failed", _("{0} yazılamadı: {1}").format(row.name, frappe.utils.strip_html(str(e)) or type(e).__name__)
    row[ETTN] = read["ettn"]  # a second copy of the same XML in the upload finds it assigned
    return "assigned", _("{0} ile eşleştirildi.").format(row.name)


def _write(name: str, read: dict, xml: bytes) -> None:
    from trebelge.sent import is_sent

    doc = frappe.get_doc(read["doctype"], name)
    doc.check_permission("write")
    if is_sent(doc):
        frappe.throw(_("{0} bu sistemden gönderilmiş.").format(name))
    doc.set(ETTN, read["ettn"])
    doc.set(CLOSED, 1)
    scenario = SCENARIOS.get(read["profile"])
    if doc.doctype == "Sales Invoice" and scenario and not doc.is_return:
        doc.set(SCENARIO, scenario)
    doc.save()
    _keep_ebelge(doc, read, xml)
    doc.add_comment("Info", _("Başka sistemden gönderilmiş e-belge eşleştirildi: {0}, ETTN {1}.").format(read["number"], read["ettn"]))


def _keep_ebelge(doc, read: dict, xml: bytes) -> None:
    """The e-Belge of a matched document: UBL record, sending record and archive copy with XML and
    PDF; only the PDF on the document."""
    from trebelge import archive, sending
    from trebelge.incoming import read_despatch, read_invoice
    from trebelge.visual import pdf as render_pdf
    from trebelge.visual import render_received

    if doc.doctype == "Delivery Note":
        document_type = "e-İrsaliye"
        read_despatch(xml)
    else:
        document_type = "e-Arşiv" if read["profile"] == "EARSIVFATURA" else "e-Fatura"
        read_invoice(xml)
    pdf = render_pdf(render_received(xml))
    record = sending.record_without_integrator(
        doc, sending.MATCHED, document_type, "Tamamlandı", read["number"], read["ettn"], read["profile"]
    )
    archive.keep_copy(record, doc.name, document_type, read["ettn"], read["number"], xml, pdf)
    frappe.get_doc(
        {
            "doctype": "File",
            "file_name": f"{read['number']}.pdf",
            "attached_to_doctype": doc.doctype,
            "attached_to_name": doc.name,
            "is_private": 1,
            "content": pdf,
        }
    ).insert(ignore_permissions=True)


def _xml_files(file_url: str) -> list[tuple[str, bytes]]:
    """(name, XML) of the uploaded file: itself, or the XML files in the ZIP."""
    file = frappe.get_doc("File", {"file_url": file_url})
    content = file.get_content()
    content = content.encode() if isinstance(content, str) else content
    if not zipfile.is_zipfile(io.BytesIO(content)):
        return [(file.file_name, content)]
    files = []
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        members = [m for m in archive.infolist() if not m.is_dir() and m.filename.lower().endswith(".xml")]
        if len(members) > MAX_FILES:
            frappe.throw(_("ZIP içinde {0} XML var; en çok {1}.").format(len(members), MAX_FILES))
        for member in members:
            if member.file_size > MAX_XML_BYTES:
                frappe.throw(_("{0} çok büyük.").format(member.filename))
            files.append((member.filename, archive.read(member)))
    if not files:
        frappe.throw(_("{0} içinde XML dosyası yok.").format(file.file_name))
    return files
