"""Received e-Belge records are named by their ETTN (unique for every UBL TR document).

Records named otherwise before (GEF-2026-00001 ...) take their ETTN as name; their lines, the links
to them and everything that points at them (files, comments, versions, shares, ...) follow. An
answer waiting to be sent is queued again under the new name. Runs again without harm.
"""

import frappe
from frappe.query_builder import Case

from trebelge.migration import CHUNK, move_references, references, rename_lines

DOCTYPE = "TR GIB Gelen e-Belge"


def execute():
    if not frappe.db.table_exists(DOCTYPE):
        return
    rows = frappe.db.sql(
        f"select name, uuid from `tab{DOCTYPE}` where uuid is not null and uuid != '' and name != uuid order by creation",
        as_dict=True,
    )
    refs = references(DOCTYPE)
    children = [f.options for f in frappe.get_meta(DOCTYPE).get_table_fields()]
    links = _links()
    for start in range(0, len(rows), CHUNK):
        names = {row.name: row.uuid for row in rows[start : start + CHUNK]}
        table = frappe.qb.DocType(DOCTYPE)
        case = Case()
        for old, new in names.items():
            case = case.when(table.name == old, new)
        frappe.qb.update(table).set(table.name, case.else_(table.name)).where(table.name.isin(list(names))).run()
        for child in children:
            rename_lines(child, DOCTYPE, names)
        move_references(refs, DOCTYPE, DOCTYPE, names)
        for doctype, field in links:
            link = frappe.qb.DocType(doctype)
            case = Case()
            for old, new in names.items():
                case = case.when(link[field] == old, new)
            frappe.qb.update(link).set(link[field], case.else_(link[field])).where(link[field].isin(list(names))).run()
    unnamed = frappe.get_all(DOCTYPE, filters={"uuid": ["is", "not set"]}, pluck="name")
    if unnamed:
        frappe.throw(f"ETTN'siz gelen e-Belge: {', '.join(unnamed[:10])}")
    from trebelge.received import requeue_answers

    requeue_answers([row.uuid for row in rows])


def _links() -> list[tuple[str, str]]:
    """(DocType, field) of the Link fields to received records."""
    found = {
        (f.parent, f.fieldname)
        for f in frappe.get_all("DocField", filters={"fieldtype": "Link", "options": DOCTYPE}, fields=["parent", "fieldname"])
    } | {
        (f.dt, f.fieldname)
        for f in frappe.get_all("Custom Field", filters={"fieldtype": "Link", "options": DOCTYPE}, fields=["dt", "fieldname"])
    }
    return [
        (doctype, field)
        for doctype, field in sorted(found)
        if frappe.db.table_exists(doctype) and frappe.db.has_column(doctype, field) and not frappe.get_meta(doctype).issingle
    ]
