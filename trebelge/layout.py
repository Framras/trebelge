# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt
"""The e-Belge fields stay in their own "e-Belge" tab.

Each document trebelge customizes with an ``ebelge_tab`` Tab Break hangs its e-Belge fields under that tab through
``insert_after``. Frappe applies a saved field order (the ``field_order`` Property Setter Customize Form writes) before
``insert_after``. A field order saved while an older trebelge placed these fields elsewhere (under the customer)
therefore keeps them there, and the tab stays empty and hidden; Frappe versions also differ in where they put the
fields a saved order does not list. After every migrate, a document whose e-Belge fields are outside the tab gets its
complete field order written: every other field where it is, the e-Belge tab and its fields as one block at the end of
the tab the tab break follows. A complete order is used as it is. Documents already right are not touched.
"""

from __future__ import annotations

import json
import os

import frappe

TAB = "ebelge_tab"
CUSTOM_DIR = os.path.join(os.path.dirname(__file__), "trebelge", "custom")


def tab_blocks() -> dict[str, list[str]]:
	"""Doctype -> the fields of its e-Belge tab in display order, the tab break first."""
	blocks = {}
	for filename in sorted(os.listdir(CUSTOM_DIR)):
		if not filename.endswith(".json"):
			continue
		with open(os.path.join(CUSTOM_DIR, filename), encoding="utf-8") as f:
			data = json.load(f)
		fields = data.get("custom_fields") or []
		if not any(cf["fieldname"] == TAB for cf in fields):
			continue
		order = [TAB]
		pending = [cf for cf in fields if cf["fieldname"] != TAB]
		placed = True
		while pending and placed:
			placed = False
			for cf in list(pending):
				anchor = cf.get("insert_after")
				if anchor in order:
					# after the anchor and after whatever already hangs under it
					position = order.index(anchor) + 1
					while position < len(order) and _hangs_under(order[position], anchor, fields, order):
						position += 1
					order.insert(position, cf["fieldname"])
					pending.remove(cf)
					placed = True
		blocks[data["doctype"]] = order
	return blocks


def _hangs_under(fieldname: str, anchor: str, fields: list[dict], order: list[str]) -> bool:
	"""Whether fieldname was placed (directly or through others) after anchor."""
	by_name = {cf["fieldname"]: cf.get("insert_after") for cf in fields}
	seen = set()
	while fieldname in by_name and fieldname not in seen:
		seen.add(fieldname)
		fieldname = by_name[fieldname]
		if fieldname == anchor:
			return True
	return False


def outside_tab(fields: list[tuple[str, str]], block: list[str]) -> list[str]:
	"""What is out of place in this (fieldname, fieldtype) order: the block's fields not under the e-Belge tab, and
	the tab break itself when it sits in the first tab (it would cut that tab in two)."""
	members = set(block[1:])
	current_tab = None
	outside = []
	for fieldname, fieldtype in fields:
		if fieldname == TAB and current_tab is None:
			outside.append(TAB)
		if fieldtype == "Tab Break":
			current_tab = fieldname
		if fieldname in members and current_tab != TAB:
			outside.append(fieldname)
	return outside


def full_order(fields: list[tuple[str, str]], block: list[str], anchor: str | None) -> list[str]:
	"""Every field in its current order, with the e-Belge tab and its fields as one block at the end of the tab the
	tab break's anchor is in (at the end when the anchor is gone)."""
	types = dict(fields)
	present = [name for name in block if name in types]
	rest = [name for name, _ in fields if name not in set(present)]
	position = len(rest)
	if anchor in rest:
		position = rest.index(anchor) + 1
		while position < len(rest) and types.get(rest[position]) != "Tab Break":
			position += 1
	return rest[:position] + present + rest[position:]


def keep_ebelge_fields_in_tab() -> None:
	"""Write the complete field order of a document whose e-Belge fields are outside the e-Belge tab.

	A field order that lists every field is used by Frappe as it is, whatever its version does with unlisted ones.
	Nothing is written when the fields already sit in the tab, wherever the tab is.
	"""
	for doctype, block in tab_blocks().items():
		tab = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": TAB}, ["fieldtype", "insert_after"], as_dict=True)
		if not tab or tab.fieldtype != "Tab Break":
			continue
		meta = frappe.get_meta(doctype, cached=False)
		fields = [(df.fieldname, df.fieldtype) for df in meta.fields]
		if not outside_tab(fields, block):
			continue
		value = json.dumps(full_order(fields, block, tab.insert_after))
		setter = frappe.db.get_value(
			"Property Setter", {"doc_type": doctype, "property": "field_order", "doctype_or_field": "DocType"}, "name"
		)
		if setter:
			frappe.db.set_value("Property Setter", setter, "value", value)
		else:
			frappe.make_property_setter(
				{"doctype": doctype, "doctype_or_field": "DocType", "property": "field_order", "value": value, "property_type": "Data"},
				validate_fields_for_doctype=False,
			)
		frappe.clear_cache(doctype=doctype)
