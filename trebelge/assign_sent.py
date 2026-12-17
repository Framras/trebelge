# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Sent e-documents from another system -> their ERPNext documents (trebelge.ebelge_files).

An uploaded sent e-Fatura / e-Arşiv / e-İrsaliye XML (UBL TR Process Files → Eşleştir) is matched to
the submitted document that holds its number and whose party has a tax id the XML names:

- e-Fatura, e-Arşiv: Sales Invoice by Fatura No (customer), Purchase Invoice return by e-Belge No
  (supplier);
- e-İrsaliye: Delivery Note by İrsaliye No (customer), Stock Entry by e-Belge No (the company itself
  is the receiver of a transfer between its warehouses).

The sender must be the document's company. Only exactly one such document matches; with none or
several the file is left to the user, who picks one of the ``candidates`` (same party, not yet
matched). The matched document then:

- keeps the XML's ETTN in "e-Belge ETTN" (``ebelge_ettn``): it counts as sent (trebelge.sent),
  so its e-Belge fields are locked;
- is closed for e-Belge sending (trebelge.closed), so it is never sent again;
- gets the scenario the XML was issued with (Sales Invoice e-Fatura, Delivery Note e-İrsaliye) and,
  when its number field is empty, the XML's number;
- gets its e-Belge: the XML is read into its UBL record, a sending record ("TR GIB Giden e-Belge",
  Entegratör ``eslestir``) is made, and the archive keeps the XML and PDF under it, and so does the
  UBL record (trebelge.ubl_files). The document itself gets only the PDF.
"""

from __future__ import annotations

from typing import NamedTuple

import frappe
from frappe import _
from frappe.utils import date_diff, flt, getdate
from lxml import etree

from trebelge.closed import FIELD as CLOSED
from trebelge.incoming import APPLICATION_RESPONSE_TAG, CAC, CBC, DESPATCH_TAG, INVOICE_TAG, RECEIPT_TAG

ETTN = "ebelge_ettn"
NUMBER = "ebelge_number"  # e-Belge No of a Purchase Invoice return and a Stock Entry
SCENARIO = "efatura_scenario"
DESPATCH_SCENARIO = "eirsaliye_scenario"
TAX_SCHEMES = ("VKN", "TCKN")
MAX_CANDIDATES = 20


class Kind(NamedTuple):
    doctype: str
    number_field: str
    party_doctype: str | None  # None: the company itself is the receiver
    party_field: str | None
    amount_field: str
    filters: dict


# Sent document root tag -> the documents it may be.
SENT_KINDS = {
    INVOICE_TAG: (
        Kind("Sales Invoice", "fatura_no", "Customer", "customer", "grand_total", {}),
        Kind("Purchase Invoice", NUMBER, "Supplier", "supplier", "grand_total", {"is_return": 1}),
    ),
    DESPATCH_TAG: (
        Kind("Delivery Note", "custom_irsaliye_no", "Customer", "customer", "grand_total", {}),
        Kind("Stock Entry", NUMBER, None, None, "total_outgoing_value", {}),
    ),
}
# Root tag -> (sender party, receiver party); a party is the cac:Party under it, or itself.
PARTIES = {
    INVOICE_TAG: ("AccountingSupplierParty", "AccountingCustomerParty"),
    DESPATCH_TAG: ("DespatchSupplierParty", "DeliveryCustomerParty"),
    RECEIPT_TAG: ("DeliveryCustomerParty", "DespatchSupplierParty"),
    APPLICATION_RESPONSE_TAG: ("SenderParty", "ReceiverParty"),
}


def _read(xml: bytes) -> dict | str:
    """What an e-document says about itself, or why it cannot be read: ``tag``, ``number``,
    ``ettn``, ``profile``, ``invoice_type_code``, ``issue_date``, the tax ids of the ``sender`` and
    of the receiver (``customer``), their names, ``amount`` and ``currency``."""
    from trebelge.visual import PARSER

    try:
        root = etree.fromstring(xml, PARSER)
    except etree.XMLSyntaxError:
        return _("XML okunamadı.")
    if root.tag not in PARTIES:
        return _("e-Fatura, e-İrsaliye, İrsaliye Yanıtı ya da Uygulama Yanıtı değil.")
    number = (root.findtext(CBC + "ID") or "").strip()
    ettn = (root.findtext(CBC + "UUID") or "").strip().upper()
    if not number or not ettn:
        return _("Belge numarası ya da ETTN yok.")
    sender, receiver = (_party(root, path) for path in PARTIES[root.tag])
    return {
        "tag": root.tag,
        "number": number,
        "ettn": ettn,
        "profile": (root.findtext(CBC + "ProfileID") or "").strip(),
        "invoice_type_code": (root.findtext(CBC + "InvoiceTypeCode") or "").strip(),
        "issue_date": (root.findtext(CBC + "IssueDate") or "").strip() or None,
        "sender": _tax_ids(sender),
        "sender_name": _name(sender),
        "customer": _tax_ids(receiver),
        "customer_name": _name(receiver),
        "amount": flt(root.findtext(f"{CAC}LegalMonetaryTotal/{CBC}PayableAmount")),
        "currency": (root.findtext(CBC + "DocumentCurrencyCode") or "").strip() or None,
        "despatch_number": (root.findtext(f"{CAC}DespatchDocumentReference/{CBC}ID") or "").strip() or None,
    }


def _party(root, path: str):
    found = root.find(CAC + path)
    if found is None:
        return None
    inner = found.find(CAC + "Party")
    return found if inner is None else inner


def _tax_ids(party) -> set[str]:
    if party is None:
        return set()
    ids = party.findall(f"{CAC}PartyIdentification/{CBC}ID")
    return {(i.text or "").strip() for i in ids if i.get("schemeID") in TAX_SCHEMES and (i.text or "").strip()}


def _name(party) -> str | None:
    if party is None:
        return None
    name = (party.findtext(f"{CAC}PartyName/{CBC}Name") or "").strip()
    if not name:
        person = party.find(CAC + "Person")
        if person is not None:
            name = " ".join(filter(None, ((person.findtext(CBC + "FirstName") or "").strip(), (person.findtext(CBC + "FamilyName") or "").strip())))
    return name or None


def _kinds(read: dict) -> tuple[Kind, ...]:
    """The documents a sent e-document may be, whose number field exists on this site."""
    return tuple(k for k in SENT_KINDS.get(read["tag"], ()) if frappe.get_meta(k.doctype).has_field(k.number_field))


def _with_tax_ids(kind: Kind, rows: list) -> list:
    """Each row with ``party_tax_id`` (the company's for a Stock Entry) and ``company_tax_id``."""
    companies = dict(frappe.get_all("Company", filters={"name": ["in", sorted({r.company for r in rows})]}, fields=["name", "tax_id"], as_list=True))
    parties = {}
    if kind.party_doctype and rows:
        names = sorted({r.get(kind.party_field) for r in rows if r.get(kind.party_field)})
        parties = dict(frappe.get_all(kind.party_doctype, filters={"name": ["in", names]}, fields=["name", "tax_id"], as_list=True))
    for row in rows:
        row.doctype = kind.doctype
        row.company_tax_id = (companies.get(row.company) or "").strip()
        row.party_tax_id = (parties.get(row.get(kind.party_field)) or "").strip() if kind.party_doctype else row.company_tax_id
    return rows


def _fields(kind: Kind) -> list[str]:
    fields = ["name", "docstatus", "company", "posting_date", kind.number_field, kind.amount_field]
    if kind.party_field:
        fields.append(kind.party_field)
    if frappe.get_meta(kind.doctype).has_field(ETTN):
        fields.append(ETTN)
    return fields


def match(read: dict) -> tuple[str, frappe._dict | None, str]:
    """("already" | "found" | "none", the document, why not): the one submitted document of the
    company that sent ``read`` holding its number, whose party has a tax id the XML names."""
    rows = []
    for kind in _kinds(read):
        found = frappe.get_all(
            kind.doctype,
            filters={kind.number_field: read["number"], "docstatus": ["<", 2], **kind.filters},
            fields=_fields(kind),
        )
        rows += _with_tax_ids(kind, found)
    if not rows:
        return "none", None, _("{0} numaralı belge yok.").format(read["number"])
    eligible, reasons = [], []
    for row in rows:
        ettn = (row.get(ETTN) or "").upper()
        if ettn == read["ettn"]:
            return "already", row, _("{0} zaten eşleşmiş.").format(row.name)
        if ettn:
            reasons.append(_("{0} başka bir ETTN ile eşleşmiş: {1}.").format(row.name, ettn))
        elif row.docstatus != 1:
            reasons.append(_("{0} onaylanmış değil.").format(row.name))
        elif row.company_tax_id not in read["sender"]:
            reasons.append(
                _("Gönderen {0} şirketi değil (vergi no {1}).").format(row.company, ", ".join(sorted(read["sender"])) or "-")
            )
        elif row.party_tax_id not in read["customer"]:
            reasons.append(
                _("{0} karşı tarafının vergi numarası ({1}) XML'dekiyle ({2}) aynı değil.").format(
                    row.name, row.party_tax_id or "-", ", ".join(sorted(read["customer"])) or "-"
                )
            )
        else:
            eligible.append(row)
    if len(eligible) == 1:
        return "found", eligible[0], ""
    if eligible:
        return "none", None, _("Bu numarada birden çok belge var: {0}.").format(", ".join(r.name for r in eligible))
    return "none", None, " ".join(reasons)


def candidates(read: dict, company: str) -> list[dict]:
    """Submitted, not yet matched documents of ``company`` whose party has a tax id the XML names,
    nearest in date first: number, date and amount to set beside the XML's."""
    found = []
    company_tax_id = (frappe.get_cached_value("Company", company, "tax_id") or "").strip()
    for kind in _kinds(read):
        filters = {"company": company, "docstatus": 1, **kind.filters}
        if frappe.get_meta(kind.doctype).has_field(ETTN):
            filters[ETTN] = ["is", "not set"]
        if kind.party_doctype:
            parties = frappe.get_all(kind.party_doctype, filters={"tax_id": ["in", sorted(read["customer"])]}, pluck="name") if read["customer"] else []
            if not parties:
                continue
            filters[kind.party_field] = ["in", parties]
        elif company_tax_id not in read["customer"]:
            continue
        for row in frappe.get_all(kind.doctype, filters=filters, fields=_fields(kind), order_by="posting_date desc", limit=200):
            found.append(
                {
                    "doctype": kind.doctype,
                    "name": row.name,
                    "number": row.get(kind.number_field) or "",
                    "date": str(row.posting_date) if row.posting_date else "",
                    "amount": flt(row.get(kind.amount_field)),
                    "party": row.get(kind.party_field) or company,
                }
            )
    issued = getdate(read["issue_date"]) if read.get("issue_date") else None
    found.sort(key=lambda c: abs(date_diff(c["date"], issued)) if issued and c["date"] else 10**6)
    return found[:MAX_CANDIDATES]


def assign(read: dict, xml: bytes, doctype: str, name: str, integrator: str | None = None) -> None:
    """Match the sent e-document to ``doctype``/``name`` (see the module). ``integrator``: the id of
    the integrator the XML was fetched from; its sending record names it (not ``eslestir``), so its
    status is followed like that of one trebelge sent. An e-Belge already kept whose document was
    deleted is linked to this one instead (trebelge.deleting.relink): nothing is kept twice."""
    from trebelge.deleting import unlinked_record, relink

    record = unlinked_record(read["ettn"])
    if record:
        relink(record, doctype, name)
    else:
        _write(doctype, name, read, xml, integrator)


def _number_field(doctype: str) -> str | None:
    return next((k.number_field for kinds in SENT_KINDS.values() for k in kinds if k.doctype == doctype), None)


def _write(doctype: str, name: str, read: dict, xml: bytes, integrator: str | None = None) -> None:
    doc = frappe.get_doc(doctype, name)
    mark(doc, read["number"], read["ettn"], read.get("profile"))
    _keep_ebelge(doc, read, xml, integrator)
    doc.add_comment("Info", _("Başka sistemden gönderilmiş e-belge eşleştirildi: {0}, ETTN {1}.").format(read["number"], read["ettn"]))


def mark(doc, number: str | None, ettn: str, profile: str | None) -> None:
    """The document holds the e-Belge sent for it: its ETTN (so it counts as sent), closed for sending,
    the scenario it was issued with, its number when the number field is empty. Saved."""
    from trebelge.sent import is_sent

    doc.check_permission("write")
    if is_sent(doc):
        frappe.throw(_("{0} bu sistemden gönderilmiş.").format(doc.name))
    doc.set(ETTN, ettn)
    doc.set(CLOSED, 1)
    field = _number_field(doc.doctype)
    if field and number and doc.meta.has_field(field) and not (doc.get(field) or "").strip():
        doc.set(field, number)
    kind = frappe.db.get_value("UBL TR ProfileID", profile, "document_kind") if profile else None
    if doc.doctype == "Sales Invoice" and kind == "e-Fatura" and not doc.get("is_return"):
        doc.set(SCENARIO, profile)
    elif doc.doctype == "Delivery Note" and kind == "e-İrsaliye":
        doc.set(DESPATCH_SCENARIO, profile)
    doc.save()


def _keep_ebelge(doc, read: dict, xml: bytes, integrator: str | None = None) -> None:
    """The e-Belge of a matched document: UBL record, sending record and archive copy with XML and
    PDF; only the PDF on the document."""
    from trebelge import archive, sending
    from trebelge.files import attach
    from trebelge.incoming import read_despatch, read_invoice
    from trebelge.visual import received_pdf

    if read["tag"] == DESPATCH_TAG:
        document_type = "e-İrsaliye"
        read_despatch(xml)
    else:
        document_type = "e-Arşiv" if read["profile"] == "EARSIVFATURA" else "e-Fatura"
        read_invoice(xml)
    pdf = received_pdf(xml)
    record = sending.record_without_integrator(
        doc, integrator or sending.MATCHED, document_type, "Tamamlandı", read["number"], read["ettn"], read["profile"]
    )
    archive.keep_copy(record, doc.name, document_type, read["ettn"], read["number"], xml, pdf)
    attach(doc.doctype, doc.name, f"{read['number']}.pdf", pdf)
