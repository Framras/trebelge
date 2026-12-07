"""Moving e-Belge records between DocTypes or names without losing anything.

Used by the patches that bring records into trebelge (from an integrator app's DocTypes, or to
their ETTN as name): everything that points at a record (files, comments, versions, shares,
to-dos, tags, any Dynamic Link) follows it, one statement per table and chunk; the old DocType's
list columns and users' list settings are carried over.
"""

from __future__ import annotations

import json

import frappe
from frappe.query_builder import Case

STANDARD = ["name", "owner", "creation", "modified", "modified_by", "docstatus", "idx"]
CHILD_STANDARD = [*STANDARD, "parent", "parentfield", "parenttype"]
META_COLUMNS = ["_assign", "_comments", "_liked_by", "_user_tags"]
# Links that are not declared as Dynamic Link fields: DocType -> (doctype field, name field)
REFERENCES = {
    "File": ("attached_to_doctype", "attached_to_name"),
    "Comment": ("reference_doctype", "reference_name"),
    "Version": ("ref_doctype", "docname"),
    "DocShare": ("share_doctype", "share_name"),
    "ToDo": ("reference_type", "reference_name"),
    "Tag Link": ("document_type", "document_name"),
    "Communication": ("reference_doctype", "reference_name"),
    "Activity Log": ("reference_doctype", "reference_name"),
    "Document Follow": ("ref_doctype", "ref_docname"),
    "Notification Log": ("document_type", "document_name"),
}
CHUNK = 500


def references(*skip: str) -> list[tuple[str, str, str]]:
    """(DocType, doctype field, name field) of everything that can point at a document."""
    found = set((doctype, *fields) for doctype, fields in REFERENCES.items())
    for field in frappe.get_all(
        "DocField", filters={"fieldtype": "Dynamic Link"}, fields=["parent", "fieldname", "options"]
    ) + frappe.get_all("Custom Field", filters={"fieldtype": "Dynamic Link"}, fields=["dt as parent", "fieldname", "options"]):
        if field.options:
            found.add((field.parent, field.options, field.fieldname))
    return sorted(
        (doctype, type_field, name_field)
        for doctype, type_field, name_field in found
        if doctype not in (*skip, "Deleted Document")
        and frappe.db.table_exists(doctype)
        and frappe.db.has_column(doctype, type_field)
        and frappe.db.has_column(doctype, name_field)
    )


def move_references(refs: list, old: str, new: str, names: dict[str, str]) -> None:
    """Point what pointed at ``old`` records at ``new`` ones: ``names`` maps each old name to the
    new; one statement per table."""
    if not names:
        return
    renamed = {a: b for a, b in names.items() if a != b}
    for doctype, type_field, name_field in refs:
        table = frappe.qb.DocType(doctype)
        query = frappe.qb.update(table).set(table[type_field], new)
        if renamed:
            case = Case()
            for a, b in renamed.items():
                case = case.when(table[name_field] == a, b)
            query = query.set(table[name_field], case.else_(table[name_field]))
        query.where((table[type_field] == old) & (table[name_field].isin(list(names)))).run()


def rename_lines(child: str, parenttype: str, names: dict[str, str]) -> None:
    """Child rows follow their parent's new name (one statement)."""
    renamed = {a: b for a, b in names.items() if a != b}
    if not renamed:
        return
    table = frappe.qb.DocType(child)
    case = Case()
    for a, b in renamed.items():
        case = case.when(table.parent == a, b)
    (
        frappe.qb.update(table)
        .set(table.parent, case.else_(table.parent))
        .where((table.parenttype == parenttype) & (table.parent.isin(list(renamed))))
    ).run()


def shared_columns(old: str, new: str, standard: list[str], renamed: dict[str, str] | None = None) -> dict[str, str]:
    """Old column -> new field, for the new DocType's fields the old table holds (``renamed``: old
    column -> new field where they differ)."""
    old_columns = set(frappe.db.get_table_columns(old))
    new_fields = [*standard, *(f.fieldname for f in frappe.get_meta(new).fields if f.fieldtype not in frappe.model.no_value_fields)]
    renamed = renamed or {}
    by_new = {v: k for k, v in renamed.items()}
    out = {}
    for field in dict.fromkeys(new_fields):
        column = by_new.get(field) or (None if field in renamed else field)
        if column in old_columns:
            out[column] = field
    return out


def meta_columns(old: str, new: str) -> list[str]:
    return [c for c in META_COLUMNS if frappe.db.has_column(old, c) and frappe.db.has_column(new, c)]


def carry_over_list_settings(old: str, new: str) -> None:
    """The old DocType's customised list columns and each user's list settings, where the new
    DocType has none of its own."""
    new_fields = {f.fieldname for f in frappe.get_meta(new).fields}
    for setter in frappe.get_all(
        "Property Setter",
        filters={"doc_type": old, "doctype_or_field": "DocField"},
        fields=["field_name", "property", "value", "property_type"],
    ):
        if setter.field_name in new_fields and not frappe.db.exists(
            "Property Setter", {"doc_type": new, "field_name": setter.field_name, "property": setter.property}
        ):
            frappe.make_property_setter(
                {
                    "doctype": new,
                    "doctype_or_field": "DocField",
                    "fieldname": setter.field_name,
                    "property": setter.property,
                    "value": setter.value,
                    "property_type": setter.property_type,
                },
                validate_fields_for_doctype=False,
            )
    settings = frappe.qb.Table("__UserSettings")
    held = set(frappe.qb.from_(settings).select(settings.user).where(settings.doctype == new).run(pluck=True))
    for user, data in frappe.qb.from_(settings).select(settings.user, settings.data).where(settings.doctype == old).run():
        if user not in held:
            frappe.qb.into(settings).columns(settings.user, settings.doctype, settings.data).insert(
                user, new, data or json.dumps({})
            ).run()
            held.add(user)
    frappe.clear_cache(doctype=new)


def name_by(doctype: str, field: str) -> list[str]:
    """Name every ``doctype`` record by its ``field`` (e.g. its ETTN) where it is named otherwise:
    its child rows, the Link fields to it and everything pointing at it follow. Returns the new
    names. A record without the value stops the migration."""
    from frappe.query_builder import Case

    rows = frappe.db.sql(
        f"select name, `{field}` as value from `tab{doctype}` where `{field}` is not null and `{field}` != '' "
        f"and name != `{field}` order by creation",
        as_dict=True,
    )
    refs = references(doctype)
    children = [f.options for f in frappe.get_meta(doctype).get_table_fields()]
    links = _links_to(doctype)
    for start in range(0, len(rows), CHUNK):
        names = {row.name: row.value for row in rows[start : start + CHUNK]}
        table = frappe.qb.DocType(doctype)
        case = Case()
        for old, new in names.items():
            case = case.when(table.name == old, new)
        frappe.qb.update(table).set(table.name, case.else_(table.name)).where(table.name.isin(list(names))).run()
        for child in children:
            rename_lines(child, doctype, names)
        move_references(refs, doctype, doctype, names)
        for link_doctype, link_field in links:
            link = frappe.qb.DocType(link_doctype)
            case = Case()
            for old, new in names.items():
                case = case.when(link[link_field] == old, new)
            frappe.qb.update(link).set(link[link_field], case.else_(link[link_field])).where(link[link_field].isin(list(names))).run()
    unnamed = frappe.get_all(doctype, filters={field: ["is", "not set"]}, pluck="name")
    if unnamed:
        frappe.throw(f"{doctype}: {field} değeri olmayan kayıt: {', '.join(unnamed[:10])}")
    return [row.value for row in rows]


def _links_to(doctype: str) -> list[tuple[str, str]]:
    """(DocType, field) of the Link fields to ``doctype``."""
    found = {
        (f.parent, f.fieldname)
        for f in frappe.get_all("DocField", filters={"fieldtype": "Link", "options": doctype}, fields=["parent", "fieldname"])
    } | {
        (f.dt, f.fieldname)
        for f in frappe.get_all("Custom Field", filters={"fieldtype": "Link", "options": doctype}, fields=["dt", "fieldname"])
    }
    return [
        (dt, field)
        for dt, field in sorted(found)
        if frappe.db.table_exists(dt) and frappe.db.has_column(dt, field) and not frappe.get_meta(dt).issingle
    ]
