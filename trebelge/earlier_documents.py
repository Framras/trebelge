# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Received e-Fatura and e-İrsaliye lines -> the rows of the earlier documents they bill or deliver.

As in ERPNext, a Purchase Invoice is made against a Purchase Receipt or a Purchase Order, a
Purchase Receipt against a Purchase Order. So an e-Fatura line is linked to a row of a Purchase
Receipt or a Purchase Order, an e-İrsaliye line to a row of a Purchase Order: a submitted
document of the record's supplier and company that is still open, whose row has quantity left
to bill (e-Fatura) or to receive (e-İrsaliye), with the line's item and unit (ERPNext requires
the same item and unit on the rows it links). The row is:

1. when the user chose the line's earlier document, a row of that document;
2. else the order line the line names (UBL-TR OrderLineReference: OrderReference/ID is the
   Purchase Order's name, LineID the row's No);
3. else the first row with the line's Item, or with the line's seller item id as its Supplier
   Part No, on the documents the e-document names when any of them is ours (the receipts whose
   supplier delivery note is an e-İrsaliye the e-Fatura names in DespatchDocumentReference, the
   orders it names in OrderReference), else on all the supplier's open documents; receipts
   before orders, the oldest first.

A row found by part number gives the line its Item. ``match_documents`` links the lines without a
row: when the record is received, when its supplier is connected and with "Önceki Belgelerle
Eşleştir"; ``keep_links`` (on save) removes a row that no longer fits its line and finds the row
in the document the user chose. The draft Purchase Invoice or Purchase Receipt carries the rows.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

EFATURA = "e-Fatura"
EIRSALIYE = "e-İrsaliye"
RETURN_TYPES = ("IADE", "TEVKIFATIADE")
ORDER = "Purchase Order"
RECEIPT = "Purchase Receipt"
# What each e-document's lines can be matched to, in the order rows are preferred.
EARLIER = {EFATURA: (RECEIPT, ORDER), EIRSALIYE: (ORDER,)}
SOURCES = {
    ORDER: frappe._dict(
        child="Purchase Order Item", date="transaction_date", not_open=("Closed", "On Hold", "Completed"), filters={}
    ),
    RECEIPT: frappe._dict(
        child="Purchase Receipt Item",
        date="posting_date",
        not_open=("Closed", "Completed", "Return Issued"),
        filters={"is_return": 0},
    ),
}
ROW_FIELDS = [
    "name", "parent", "parenttype", "idx", "item_code", "supplier_part_no", "uom", "qty", "received_qty", "amount", "billed_amt", "rate"
]


def match_documents(doc: Document) -> int:
    """Link the lines without a row of an earlier document; returns how many were linked."""
    lines = _lines(doc)
    if not lines:
        return 0
    rows = _open_rows(doc)
    if not rows:
        return 0
    keep_links(doc, rows)
    left = _left(doc, rows, lines)
    named = _named(doc, lines, rows)
    linked = 0
    for line in lines:
        if line.row.against_row:
            continue
        row = _row_for(line, rows, left, named)
        if row:
            _link(line, row, left)
            linked += 1
    return linked


def keep_links(doc: Document, rows: dict | None = None) -> None:
    """On save: drop a row that no longer fits its line; find the row in the document the user chose."""
    lines = [line for line in _lines(doc) if line.row.against_name or line.row.against_row]
    if not lines:
        return
    rows = dict(rows if rows is not None else _open_rows(doc))
    rows.update(_linked_rows(lines, rows))  # rows billed or received since still fit their line
    left = _left(doc, rows, [line for line in lines if line.row.against_row])
    for line in lines:
        current = rows.get(line.row.against_row)
        if current and (current.parenttype, current.parent) == (line.row.against_doctype, line.row.against_name) and _fits(line, current):
            continue
        line.row.against_row = None
        if not line.row.against_name:
            continue
        if line.row.against_doctype not in EARLIER[doc.document_type]:
            frappe.throw(_("Satır {0}: {1} bu belgeye önceki belge olamaz.").format(line.row.line_id, _(line.row.against_doctype)))
        row = _row_for(line, rows, left, [(line.row.against_doctype, line.row.against_name)], only_named=True)
        if not row:
            frappe.throw(
                _("Satır {0}: {1} belgesinde bu kalemin bu birimle açık satırı yok.").format(line.row.line_id, line.row.against_name)
            )
        _link(line, row, left)


def linked_rows(doc: Document) -> dict[str, frappe._dict]:
    """Row name -> the earlier document's row the record's lines are linked to, with its order row
    when it is a receipt row made from an order."""
    lines = [line for line in doc.get("lines") or [] if line.against_row] + [
        line for line in doc.get("despatch_lines") or [] if line.against_row
    ]
    found = {}
    for doctype in (ORDER, RECEIPT):
        names = [line.against_row for line in lines if line.against_doctype == doctype]
        if not names:
            continue
        fields = ROW_FIELDS + (["purchase_order", "purchase_order_item"] if doctype == RECEIPT else [])
        found.update(_by_name(frappe.get_all(SOURCES[doctype].child, filters={"name": ["in", names]}, fields=fields)))
    return found


# Lines -----------------------------------------------------------------------------------------


def _lines(doc: Document) -> list[frappe._dict]:
    """The record's lines with what matching reads: item, seller item id, quantity, unit, the order line it names."""
    if not doc.supplier or doc.purchase_invoice or doc.purchase_receipt:
        return []
    if doc.document_type == EFATURA and doc.ubl_invoice and doc.invoice_type_code not in RETURN_TYPES:
        return _invoice_lines(doc)
    if doc.document_type == EIRSALIYE and doc.ubl_despatch:
        return _despatch_lines(doc)
    return []


def _invoice_lines(doc: Document) -> list[frappe._dict]:
    names = [line.ubl_line for line in doc.lines if line.ubl_line]
    units = {
        line.name: line.invoicedquantityunitcode
        for line in frappe.get_all("UBL TR InvoiceLine", filters={"name": ["in", names]}, fields=["name", "invoicedquantityunitcode"])
    }
    references = _line_references(
        {
            row.parent: row.orderlinereference
            for row in frappe.get_all(
                "UBL TR OrderLineReferences",
                filters={"parenttype": "UBL TR InvoiceLine", "parent": ["in", names]},
                fields=["parent", "orderlinereference"],
                order_by="idx desc",  # the first one named wins
            )
        }
    )
    return [
        frappe._dict(
            row=line,
            item_code=line.item_code,
            seller_code=line.seller_code,
            qty=flt(line.qty),
            uom=_uom(units.get(line.ubl_line)),
            reference=references.get(line.ubl_line),
        )
        for line in doc.lines
    ]


def _despatch_lines(doc: Document) -> list[frappe._dict]:
    from trebelge.incoming_purchase import _item_codes

    summary = frappe.get_all(
        "UBL TR DespatchLine Summary", filters={"parent": doc.ubl_despatch, "parenttype": "UBL TR Despatch Advice"}, pluck="despatchline"
    )
    ubl = {
        line.id: line
        for line in frappe.get_all(
            "UBL TR DespatchLine",
            filters={"name": ["in", summary]},
            fields=["name", "id", "item", "orderlinereference", "deliveredquantityunitcode"],
        )
    }
    codes = _item_codes([line.item for line in ubl.values() if line.item])
    references = _line_references({line.name: line.orderlinereference for line in ubl.values() if line.orderlinereference})
    lines = []
    for line in doc.despatch_lines:
        sent = ubl.get(line.line_id) or frappe._dict()
        lines.append(
            frappe._dict(
                row=line,
                item_code=line.item_code,
                seller_code=codes.get(sent.item, (None, None))[0],
                qty=flt(line.received_qty) or flt(line.delivered_qty),
                uom=_uom(sent.deliveredquantityunitcode or line.unit),
                reference=references.get(sent.name),
            )
        )
    return lines


def _line_references(by_line: dict[str, str]) -> dict[str, tuple[str, str]]:
    """line -> (order number, order line number) the line names."""
    if not by_line:
        return {}
    references = {
        ref.name: ref
        for ref in frappe.get_all(
            "UBL TR OrderLineReference", filters={"name": ["in", list(set(by_line.values()))]}, fields=["name", "lineid", "orderreference"]
        )
    }
    orders = _ids("UBL TR OrderReference", [ref.orderreference for ref in references.values() if ref.orderreference])
    found = {}
    for line, name in by_line.items():
        ref = references.get(name)
        if ref and ref.lineid and orders.get(ref.orderreference):
            found[line] = (orders[ref.orderreference], ref.lineid.strip())
    return found


def _named(doc: Document, lines: list[frappe._dict], rows: dict) -> list[tuple[str, str]]:
    """The earlier documents the e-document names that are ours: (doctype, name)."""
    if doc.document_type == EFATURA:
        orders = [frappe.db.get_value("UBL TR Invoice", doc.ubl_invoice, "orderreference")]
        despatches = frappe.get_all(
            "UBL TR DocumentReferences",
            filters={"parent": doc.ubl_invoice, "parenttype": "UBL TR Invoice", "parentfield": "despatchdocumentreference"},
            pluck="documentreference",
        )
    else:
        orders = frappe.get_all(
            "UBL TR OrderReferences", filters={"parent": doc.ubl_despatch, "parenttype": "UBL TR Despatch Advice"}, pluck="orderreference"
        )
        despatches = []
    numbers = set(_ids("UBL TR OrderReference", [name for name in orders if name]).values())
    numbers |= {line.reference[0] for line in lines if line.reference}
    named = [(ORDER, number) for number in numbers]
    despatch_numbers = list(_ids("UBL TR DocumentReference", despatches).values())
    if despatch_numbers:
        receipts = frappe.get_all(
            RECEIPT,
            filters={"supplier": doc.supplier, "company": doc.company, "docstatus": 1, "supplier_delivery_note": ["in", despatch_numbers]},
            pluck="name",
        )
        named += [(RECEIPT, name) for name in receipts]
    ours = {(row.parenttype, row.parent) for row in rows.values()}
    return [document for document in named if document in ours]


def _ids(doctype: str, names: list[str]) -> dict[str, str]:
    if not names:
        return {}
    return {ref.name: ref.id.strip() for ref in frappe.get_all(doctype, filters={"name": ["in", names]}, fields=["name", "id"]) if ref.id}


def _uom(unit_code: str | None) -> str | None:
    from trebelge.bindings import record_for

    return record_for("UBL TR Unitcodes", unit_code) if unit_code else None


# Rows of earlier documents ---------------------------------------------------------------------


def _open_rows(doc: Document) -> dict[str, frappe._dict]:
    """The rows of the supplier's open earlier documents: receipts before orders, the oldest first."""
    found = {}
    for doctype in EARLIER[doc.document_type]:
        source = SOURCES[doctype]
        filters = {
            "supplier": doc.supplier,
            "company": doc.company,
            "docstatus": 1,
            "status": ["not in", source.not_open],
            **source.filters,
        }
        if doc.document_type == EFATURA and doc.currency:
            filters["currency"] = doc.currency
        dates = {d.name: d.get(source.date) for d in frappe.get_all(doctype, filters=filters, fields=["name", source.date])}
        if not dates:
            continue
        rows = frappe.get_all(source.child, filters={"parent": ["in", list(dates)], "parenttype": doctype}, fields=ROW_FIELDS)
        rows.sort(key=lambda row: (dates[row.parent], row.parent, row.idx))
        found.update(_by_name(rows))
    return found


def _linked_rows(lines: list[frappe._dict], rows: dict) -> dict[str, frappe._dict]:
    found = {}
    for doctype in (ORDER, RECEIPT):
        names = [line.row.against_row for line in lines if line.row.against_row not in rows and line.row.against_doctype == doctype]
        if names:
            found.update(_by_name(frappe.get_all(SOURCES[doctype].child, filters={"name": ["in", names]}, fields=ROW_FIELDS)))
    return found


def _by_name(rows: list) -> dict[str, frappe._dict]:
    return {row.name: row for row in rows}


def _left(doc: Document, rows: dict, lines: list[frappe._dict]) -> dict[str, float]:
    """Row -> quantity still to receive or bill, less what the record's lines already take."""
    left = {}
    for row in rows.values():
        if doc.document_type == EIRSALIYE:
            left[row.name] = flt(row.qty) - flt(row.get("received_qty"))
        else:
            unbilled = flt(row.amount) - flt(row.billed_amt)
            left[row.name] = unbilled / flt(row.rate) if flt(row.rate) else (flt(row.qty) if unbilled > 0 else 0)
    for line in lines:
        if line.row.against_row in left:
            left[line.row.against_row] -= line.qty
    return left


def _row_for(line, rows: dict, left: dict, named: list[tuple[str, str]], only_named: bool = False):
    candidates = [row for row in rows.values() if left.get(row.name, 0) > 0 and _fits(line, row)]
    if line.reference and not only_named:
        number, line_no = line.reference
        found = [row for row in candidates if (row.parenttype, row.parent) == (ORDER, number) and str(row.idx) == line_no.lstrip("0")]
        if found:
            return found[0]
    if named:
        found = [row for row in candidates if (row.parenttype, row.parent) in named]
        if found or only_named:
            candidates = found
    return next(iter(candidates), None)


def _fits(line, row) -> bool:
    if line.item_code:
        if row.item_code != line.item_code:
            return False
    elif not (line.seller_code and row.supplier_part_no == line.seller_code):
        return False
    return not line.uom or line.uom == row.uom


def _link(line, row, left: dict) -> None:
    line.row.against_doctype = row.parenttype
    line.row.against_name = row.parent
    line.row.against_row = row.name
    if not line.row.item_code:
        line.row.item_code = line.item_code = row.item_code
    left[row.name] = left.get(row.name, 0) - line.qty
