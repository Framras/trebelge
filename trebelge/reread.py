"""Read stored UBL-TR documents again from their own XML with the current reader.

Records read by an older reader miss what it skipped (a shipment without an ID, transport handling
units with only aggregates, contacts, item properties...). Re-reading builds the document again in
memory from the received record's XML and updates the stored UBL record in place:

- its name (the ETTN) stays, so every link from the received record and from ERPNext stays;
- a value the current reader finds replaces the stored one; a value it does not find is kept, so
  legacy fields and data the old reader stored are never lost;
- lines keep their records (received lines, ERPNext and integrators know them by name): each is
  updated in place from the fresh reading;
- nothing is deleted. Sub-records the old reading made stay as they were. When nothing is new, the
  fresh reading is rolled back and leaves no records behind; when something is, the fresh copies
  of the lines stay, unlinked.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import frappe
from frappe.model import default_fields, no_value_fields

from trebelge.incoming import CAC, CBC, DESPATCH_TAG, INVOICE_TAG, RECEIPT_TAG

REREAD_SAVEPOINT = "trebelge_reread"
RECORD_SAVEPOINT = "trebelge_reread_record"
# The UBL record a received record links to, by link field.
LINKS = {
    "ubl_invoice": ("UBL TR Invoice", INVOICE_TAG, "TRUBLInvoiceBuilder", "make_tr_ubl_invoice"),
    "ubl_despatch": ("UBL TR Despatch Advice", DESPATCH_TAG, "TRUBLDespatchAdviceBuilder", "make_tr_ubl_despatchadvice"),
    "ubl_receipt": ("UBL TR Receipt Advice", RECEIPT_TAG, "TRUBLReceiptAdviceBuilder", "make_tr_ubl_receiptadvice"),
}
KEEP = {"uuid", *default_fields}
_CONTENT: dict = {}  # what UBL records hold, while one document is re-read


def build_in_memory(root: ET.Element, builder_name: str, make: str):
    """The document as the current reader builds it, not inserted or saved."""
    import importlib

    from trebelge.TRUBLBuilder.TRUBLDirector import TRUBLDirector

    uuid = (root.findtext(CBC + "UUID") or "").strip()
    module = importlib.import_module(f"trebelge.TRUBLBuilder.{builder_name}")
    builder = getattr(module, builder_name)(root, CAC, CBC, uuid)
    builder.rebuild = True
    getattr(TRUBLDirector(builder), make)()
    builder.get_document()
    product = builder._product
    # Stored text is cleaned as Frappe cleans it on save; compare the fresh reading the same way.
    for doc in (product, *product.get_all_children()):
        doc._sanitize_content()
    return product


LINE_DOCTYPES = ("UBL TR InvoiceLine", "UBL TR DespatchLine", "UBL TR ReceiptLine", "UBL TR CreditNoteLine")


def reread(doctype: str, name: str, xml: bytes) -> list[str]:
    """Update the stored UBL record from its XML; return what changed. Does not commit."""
    from trebelge.incoming import _hold_read_lock

    root = ET.fromstring(xml)
    _hold_read_lock()
    doctype_, tag, builder_name, make = next(v for v in LINKS.values() if v[0] == doctype)
    if root.tag != tag or (root.findtext(CBC + "UUID") or "").strip() != name:
        frappe.throw(frappe._("{0} {1}: XML bu belgenin değil.").format(doctype, name))
    fresh = build_in_memory(root, builder_name, make)
    stored = frappe.get_doc(doctype, name)
    _CONTENT.clear()
    changed = merge(stored, fresh)
    _CONTENT.clear()
    if changed:
        stored.flags.ignore_mandatory = True
        stored.save(ignore_permissions=True)
    return changed


def merge(stored, fresh, prefix: str = "") -> list[str]:
    """Copy what the fresh reading found onto the stored document (not saved); return what changed.

    Lines keep their records: received lines, ERPNext documents and integrators know them by name.
    A stored line is updated in place from the fresh line at the same position (and saved); a line
    table is only filled when the old reading left it empty.
    """
    changed = []
    for df in stored.meta.fields:
        if df.fieldname in KEEP:
            continue
        if df.fieldtype in ("Table", "Table MultiSelect"):
            fresh_rows = fresh.get(df.fieldname) or []
            stored_rows = stored.get(df.fieldname) or []
            line_field = _line_field(df.options)
            if line_field and stored_rows:
                changed += _merge_lines(df.options, line_field, stored_rows, fresh_rows, prefix + df.fieldname)
                continue
            new_rows = [_row_values(row) for row in fresh_rows]
            same = [_doc_content(row, 1) for row in fresh_rows] == [_doc_content(row, 1) for row in stored_rows]
            if new_rows and not same:
                stored.set(df.fieldname, new_rows)
                changed.append(prefix + df.fieldname)
            continue
        if df.fieldtype in no_value_fields:
            continue
        value = fresh.get(df.fieldname)
        if value in (None, ""):
            continue
        if df.fieldtype == "Link" and (df.options or "").startswith("UBL TR "):
            old = stored.get(df.fieldname)
            if old == value or (old and _content(df.options, old) == _content(df.options, value)):
                continue
        elif _same(df.fieldtype, value, stored.get(df.fieldname)):
            continue
        stored.set(df.fieldname, value)
        changed.append(prefix + df.fieldname)
    return changed


def _row_values(row) -> dict:
    return {
        key: value
        for key, value in row.as_dict(no_default_fields=True).items()
        if key not in ("doctype", "idx") and value not in (None, "")
    }


def _content(doctype: str, name: str | None, depth: int = 0):
    """What a UBL record holds, following its links to other UBL records: two records read from the
    same XML hold the same, whatever their names."""
    if not name or depth > 12:
        return name
    if (doctype, name) not in _CONTENT:
        exists = frappe.db.exists(doctype, name)
        _CONTENT[(doctype, name)] = _doc_content(frappe.get_doc(doctype, name), depth) if exists else name
    return _CONTENT[(doctype, name)]


def _doc_content(doc, depth: int):
    values = []
    for df in doc.meta.fields:
        if df.fieldname in KEEP:
            continue
        value = doc.get(df.fieldname)
        if df.fieldtype in ("Table", "Table MultiSelect"):
            values.append((df.fieldname, tuple(_doc_content(row, depth + 1) for row in value or [])))
        elif df.fieldtype in no_value_fields or value in (None, "", 0):
            continue
        elif df.fieldtype == "Link" and (df.options or "").startswith("UBL TR "):
            values.append((df.fieldname, _content(df.options, value, depth + 1)))
        else:
            values.append((df.fieldname, str(value)))
    return tuple(values)


def _same(fieldtype: str, a, b) -> bool:
    """Whether two values of a field are the same, as stored ("1" read from XML is the stored 1.0)."""
    from frappe.utils import flt, get_datetime, get_time, getdate

    if b in (None, ""):
        return False
    try:
        if fieldtype in ("Float", "Currency", "Int", "Percent", "Check"):
            return flt(a) == flt(b)
        if fieldtype == "Date":
            return getdate(a) == getdate(b)
        if fieldtype == "Time":
            return get_time(a) == get_time(b)
        if fieldtype == "Datetime":
            return get_datetime(a) == get_datetime(b)
    except Exception:
        pass
    return str(a) == str(b)


def _line_field(child_doctype: str) -> str | None:
    """The field of a table row that names a line record, if the table lists lines."""
    for df in frappe.get_meta(child_doctype).fields:
        if df.fieldtype == "Link" and df.options in LINE_DOCTYPES:
            return df.fieldname
    return None


def _merge_lines(child_doctype: str, line_field: str, stored_rows, fresh_rows, label: str) -> list[str]:
    if len(stored_rows) != len(fresh_rows):
        return []  # lines cannot be paired safely; they are left as they are
    line_doctype = frappe.get_meta(child_doctype).get_field(line_field).options
    changed = []
    for stored_row, fresh_row in zip(stored_rows, fresh_rows):
        old, new = stored_row.get(line_field), fresh_row.get(line_field)
        if not old or not new or old == new or not frappe.db.exists(line_doctype, old):
            continue
        line = frappe.get_doc(line_doctype, old)
        found = merge(line, frappe.get_doc(line_doctype, new), f"{label}[{stored_row.idx}].")
        if found:
            line.flags.ignore_mandatory = line.flags.ignore_links = True  # as when the line was read
            line.save(ignore_permissions=True)
            changed += found
    return changed


def reread_received(name: str) -> dict:
    """Re-read the UBL record of one received record, from its own XML. Returns {doctype: changed fields}."""
    from trebelge.received import DOCTYPE, received_xml

    record = frappe.db.get_value(DOCTYPE, name, list(LINKS), as_dict=True)
    found = {field: value for field, value in (record or {}).items() if value}
    if not found:
        return {}
    xml = received_xml(name)
    result = {}
    frappe.db.savepoint(RECORD_SAVEPOINT)
    for field, ubl_name in found.items():
        doctype = LINKS[field][0]
        if frappe.db.exists(doctype, ubl_name):
            result[doctype] = reread(doctype, ubl_name, xml)
    if not any(result.values()):
        # Nothing new: drop the records the fresh reading made, so a re-read leaves no trace.
        frappe.db.rollback(save_point=RECORD_SAVEPOINT)
    return result


def reread_all_received(commit_every: int = 100) -> dict:
    """Re-read every received record that was read. One failing record is logged and left as it was;
    the others go on. Returns counts."""
    from trebelge.received import DOCTYPE

    names = frappe.get_all(
        DOCTYPE,
        or_filters={field: ["is", "set"] for field in LINKS},
        pluck="name",
        order_by="creation asc",
    )
    counts = {"records": len(names), "changed": 0, "unchanged": 0, "failed": 0}
    for index, name in enumerate(names, 1):
        frappe.db.savepoint(REREAD_SAVEPOINT)
        try:
            changed = reread_received(name)
            counts["changed" if any(changed.values()) else "unchanged"] += 1
        except Exception:
            frappe.db.rollback(save_point=REREAD_SAVEPOINT)
            frappe.log_error(title=frappe._("Gelen e-Belge yeniden okunamadı: {0}").format(name))
            counts["failed"] += 1
        if index % commit_every == 0:
            frappe.db.commit()  # also lets go of the read lock, so new documents are read meanwhile
    frappe.db.commit()
    frappe.logger("trebelge").info("Gelen e-Belgeler yeniden okundu: %s", counts)
    return counts
