# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt
"""The e-Belge fields stay in their own "e-Belge" tab.

Each document trebelge customizes with an ``ebelge_tab`` Tab Break hangs its e-Belge fields under that tab through
``insert_after``. Frappe applies a saved field order (the ``field_order`` Property Setter Customize Form writes) before
``insert_after``. A field order saved while an older trebelge placed these fields elsewhere (under the customer)
therefore keeps them there, and the tab stays empty and hidden. After every migrate this takes trebelge's own fields
that the saved order lists outside the tab out of it, so insert_after puts them back under the tab. Any other order
the user saved is kept.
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


def ordered_with_tab(order: list[str], block: list[str], fieldtypes: dict[str, str]) -> list[str]:
	"""The saved order without the block's fields it lists outside the e-Belge tab.

	Frappe places a field the order does not list by its insert_after, so the fields taken out go back under the
	tab. Fields already inside the tab, and every other field, keep their saved place.
	"""
	inside = set()
	if TAB in order:
		for name in order[order.index(TAB) + 1:]:
			if fieldtypes.get(name) == "Tab Break":
				break
			inside.add(name)
	misplaced = {name for name in block[1:] if name in order and name not in inside}
	return [name for name in order if name not in misplaced]


def keep_ebelge_fields_in_tab() -> None:
	for doctype, block in tab_blocks().items():
		setter = frappe.db.get_value(
			"Property Setter",
			{"doc_type": doctype, "property": "field_order", "doctype_or_field": "DocType"},
			["name", "value"],
			as_dict=True,
		)
		if not setter or not setter.value or not frappe.db.exists("Custom Field", {"dt": doctype, "fieldname": TAB}):
			continue
		order = json.loads(setter.value)
		meta = frappe.get_meta(doctype, cached=False)
		fieldtypes = {df.fieldname: df.fieldtype for df in meta.fields}
		new_order = ordered_with_tab(order, block, fieldtypes)
		if new_order != order:
			frappe.db.set_value("Property Setter", setter.name, "value", json.dumps(new_order))
			frappe.clear_cache(doctype=doctype)
