# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt
"""The e-Belge fields stay in their own places: "e-Belge Bilgileri" and the "e-Belge" tab.

The tab shows what became of the e-Belge (status, numbers, notes) and is visible once the document is submitted. What
the user fills in before that (scenario, series, mailbox, "e-Belge Gönderimine Kapalı", ...) is in sections of our own
in the tab before it, visible on drafts: GİB's check on submit (trebelge.submit_check) may ask for them.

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
INFO_SECTIONS = ("ebelge_info_section", "transport_section")  # the first section of what is filled in before submit
CUSTOM_DIR = os.path.join(os.path.dirname(__file__), "trebelge", "custom")


def tab_blocks() -> dict[str, list[str]]:
	"""Doctype -> the fields of its e-Belge tab in display order, the tab break first."""
	return {doctype: _block(fields, TAB) for doctype, fields in _custom_fields().items()}


def info_blocks() -> dict[str, tuple[list[str], str]]:
	"""Doctype -> (the fields filled in before submit in display order, their section first; the document's own field
	that section follows)."""
	blocks = {}
	for doctype, fields in _custom_fields().items():
		first = next((cf for cf in fields if cf["fieldname"] in INFO_SECTIONS), None)
		if first:
			blocks[doctype] = (_block(fields, first["fieldname"]), first["insert_after"])
	return blocks


def _custom_fields() -> dict[str, list[dict]]:
	"""Doctype -> its shipped custom fields, for the doctypes with an e-Belge tab."""
	shipped = {}
	for filename in sorted(os.listdir(CUSTOM_DIR)):
		if not filename.endswith(".json"):
			continue
		with open(os.path.join(CUSTOM_DIR, filename), encoding="utf-8") as f:
			data = json.load(f)
		fields = data.get("custom_fields") or []
		if any(cf["fieldname"] == TAB for cf in fields):
			shipped[data["doctype"]] = fields
	return shipped


def _block(fields: list[dict], root: str) -> list[str]:
	"""``root`` and the fields that hang under it through insert_after, in display order."""
	order = [root]
	pending = [cf for cf in fields if cf["fieldname"] != root]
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
	return order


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


def outside_info(fields: list[tuple[str, str]], info: list[str], anchor: str | None) -> list[str]:
	"""The fields of the info block that are not in its own sections in the anchor's tab (in the e-Belge tab, hidden on
	drafts, or among the document's own fields)."""
	members = set(info)
	places = {}
	tab = section = None
	for fieldname, fieldtype in fields:
		if fieldtype == "Tab Break":
			tab, section = fieldname, None
		elif fieldtype == "Section Break":
			section = fieldname
		places[fieldname] = (tab, section)
	anchor_tab = places[anchor][0] if anchor in places else None
	return [
		name
		for name in info
		if name in places
		and (places[name][1] not in members or places[name][0] == TAB or (anchor in places and places[name][0] != anchor_tab))
	]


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


def full_order(
	fields: list[tuple[str, str]],
	block: list[str],
	anchor: str | None,
	info: list[str] | None = None,
	info_anchor: str | None = None,
) -> list[str]:
	"""Every field in its current order, except two blocks. The e-Belge tab and its fields stay where the tab is, or go
	to the end of its anchor's tab when it cuts the first tab in two (to the end when the anchor is gone). ``info``
	goes after the section of ``info_anchor`` (right before the e-Belge tab when that field is gone)."""
	types = dict(fields)
	info = [name for name in info or [] if name in types]
	present = [name for name in block if name in types]
	moved = {*info, *present}
	names = [name for name, _ in fields]
	rest = [name for name in names if name not in moved]

	def after(field: str, *breaks: str) -> int:
		position = rest.index(field) + 1
		while position < len(rest) and types[rest[position]] not in breaks:
			position += 1
		return position

	if TAB in types and TAB not in outside_tab(fields, [TAB]):
		tab_at = sum(name not in moved for name in names[: names.index(TAB)])
	else:
		tab_at = after(anchor, "Tab Break") if anchor in rest else len(rest)
	info_at = after(info_anchor, "Section Break", "Tab Break") if info_anchor in rest else tab_at
	order = list(rest)
	if info_at > tab_at:
		order[info_at:info_at] = info
		order[tab_at:tab_at] = present
	else:
		order[tab_at:tab_at] = present
		order[info_at:info_at] = info
	return order


def keep_ebelge_fields_in_tab() -> None:
	"""Write the complete field order of a document whose e-Belge fields are outside their sections or the e-Belge tab.

	A field order that lists every field is used by Frappe as it is, whatever its version does with unlisted ones.
	Nothing is written when the fields already sit in the tab, wherever the tab is.
	"""
	info_by_doctype = info_blocks()
	for doctype, block in tab_blocks().items():
		tab = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": TAB}, ["fieldtype", "insert_after"], as_dict=True)
		if not tab or tab.fieldtype != "Tab Break":
			continue
		meta = frappe.get_meta(doctype, cached=False)
		fields = [(df.fieldname, df.fieldtype) for df in meta.fields]
		info, info_anchor = info_by_doctype.get(doctype, ([], None))
		if not outside_tab(fields, block) and not outside_info(fields, info, info_anchor):
			continue
		value = json.dumps(full_order(fields, block, tab.insert_after, info, info_anchor))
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
