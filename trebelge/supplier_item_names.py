# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Suppliers' own names for our Items, learned from the Purchase Invoices drafted from e-documents.

When such an invoice is saved, the name the supplier wrote on a row is kept on the row's Item
(Item -> Supplier Items -> "Supplier Part Name"). The next e-document of that supplier finds the
Item by it. A name kept on several Items is no match: the user chooses.
"""

from __future__ import annotations

from collections import defaultdict

import frappe

TABLE = "Item Supplier"
NAME = "custom_supplier_part_name"
LENGTH = 140  # of a Data field


def as_kept(name: str | None) -> str:
    return " ".join((name or "").split())[:LENGTH].strip()


def items_by_name(supplier: str, names: dict[str, str]) -> dict[str, str]:
    """Line -> Item, for ``names`` (line -> the supplier's item name) kept on exactly one enabled Item."""
    names = {line: as_kept(name) for line, name in names.items() if as_kept(name)}
    if not names:
        return {}
    rows = frappe.get_all(
        TABLE,
        filters={"parenttype": "Item", "supplier": supplier, NAME: ["in", list(set(names.values()))]},
        fields=["parent", NAME],
    )
    if not rows:
        return {}
    enabled = set(
        frappe.get_all("Item", filters={"name": ["in", list({r.parent for r in rows})], "disabled": 0}, pluck="name")
    )
    items = defaultdict(set)
    for row in rows:
        if row.parent in enabled:
            items[as_kept(row[NAME])].add(row.parent)
    return {line: next(iter(items[name])) for line, name in names.items() if len(items.get(name, ())) == 1}


def remember(doc, method=None) -> None:
    """on_update of Purchase Invoice: keep the supplier's item names on the Items the rows are matched to.

    Only the Item's supplier rows are written, not the Item: an invoice is never refused because of it.
    """
    if doc.is_return or not doc.supplier:
        return
    received = [row for row in doc.items if row.item_code and row.get("ebelge_item_name")]
    if not received:
        return
    matched = {(row.item_code, row.ebelge_item_name) for row in received}
    before = doc.get_doc_before_save()
    earlier = {row.name: row.item_code for row in before.items} if before else {}
    # The user chose another Item for the row: the name no longer belongs to the earlier one.
    corrected = {(earlier[row.name], row.ebelge_item_name) for row in received if earlier.get(row.name)} - matched

    kept = defaultdict(list)
    for row in frappe.get_all(
        TABLE,
        filters={
            "parenttype": "Item",
            "supplier": doc.supplier,
            "parent": ["in", list({item for item, _name in matched | corrected})],
        },
        fields=["name", "parent", "supplier_part_no", NAME],
        order_by="idx",
    ):
        kept[row.parent].append(row)

    changed = set()
    for item, name in corrected:
        for row in kept[item]:
            if row[NAME] == name:
                frappe.db.set_value(TABLE, row.name, NAME, None)
                changed.add(item)
    for item, name in sorted(matched):
        rows = kept[item]
        if any(as_kept(row[NAME]) == name for row in rows):
            continue
        unnamed = next((row for row in rows if not row[NAME]), None)
        if unnamed:
            frappe.db.set_value(TABLE, unnamed.name, NAME, name)
            unnamed[NAME] = name
        else:
            rows.append(_add(item, doc.supplier, name, rows[0].supplier_part_no if rows else None))
        changed.add(item)
    for item in changed:
        frappe.clear_document_cache("Item", item)


def _add(item: str, supplier: str, name: str, part_no: str | None):
    row = frappe.get_doc(
        {
            "doctype": TABLE,
            "parenttype": "Item",
            "parentfield": "supplier_items",
            "parent": item,
            "idx": frappe.db.count(TABLE, {"parenttype": "Item", "parent": item}) + 1,
            "supplier": supplier,
            "supplier_part_no": part_no,  # the same supplier's code, whichever row is read
            NAME: name,
        }
    )
    row.db_insert()
    return frappe._dict(name=row.name, parent=item, supplier_part_no=part_no, **{NAME: name})
