# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt
"""Every trebelge field of an ERPNext document stays in its own tab: "e-Belge" (``ebelge_tab``), and "ÜTS"
(``uts_tab``, Item and Sales Invoice Item) for the ÜTS tracking fields (user, 17 December 2026).

The e-Belge tab is visible on drafts too: it holds what the user fills in before submit (scenario, series, mailbox,
"e-Belge Gönderimine Kapalı", ...) as well as what became of the e-Belge (status, numbers, notes). Child tables have
their tabs in the row form.

Each document's fields hang under their tab break through ``insert_after``. Frappe applies a saved field order (the
``field_order`` Property Setter Customize Form writes) before ``insert_after``. A field order saved while an older
trebelge placed these fields elsewhere therefore keeps them there; Frappe versions also differ in where they put the
fields a saved order does not list. After every migrate, a document whose fields are outside their tab gets its
complete field order written: every other field where it is, the tab and its fields as one block at the end of the
tab the tab break follows. A complete order is used as it is. Documents already right are not touched.
"""

from __future__ import annotations

import json
import os

import frappe

TAB = "ebelge_tab"
UTS_TAB = "uts_tab"
TABS = (TAB, UTS_TAB)
CUSTOM_DIR = os.path.join(os.path.dirname(__file__), "trebelge", "custom")


def tab_blocks(tab: str = TAB) -> dict[str, list[str]]:
	"""Doctype -> the fields of its ``tab`` in display order, the tab break first."""
	blocks = {}
	for doctype, fields in _custom_fields().items():
		if not any(cf["fieldname"] == tab for cf in fields):
			continue
		# Another of our tabs (and what hangs under it) is not part of this one.
		blocks[doctype] = _block([cf for cf in fields if cf["fieldname"] == tab or cf["fieldname"] not in TABS], tab)
	return blocks


def _custom_fields() -> dict[str, list[dict]]:
	"""Doctype -> its shipped custom fields, for the doctypes with one of our tabs."""
	shipped = {}
	for filename in sorted(os.listdir(CUSTOM_DIR)):
		if not filename.endswith(".json"):
			continue
		with open(os.path.join(CUSTOM_DIR, filename), encoding="utf-8") as f:
			data = json.load(f)
		fields = data.get("custom_fields") or []
		if any(cf["fieldname"] in TABS for cf in fields):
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


def outside_tab(fields: list[tuple[str, str]], block: list[str]) -> list[str]:
	"""What is out of place in this (fieldname, fieldtype) order: the block's fields not under its tab, and the tab
	break itself when it cuts the first tab in two (the document's own fields follow it there)."""
	tab, members = block[0], set(block[1:])
	current_tab = None
	in_first = False
	outside = []
	for fieldname, fieldtype in fields:
		if fieldname == tab and current_tab is None:
			in_first = True
		elif fieldtype == "Tab Break":
			in_first = False
		elif in_first and fieldname not in members and tab not in outside:
			outside.append(tab)
		if fieldtype == "Tab Break":
			current_tab = fieldname
		if fieldname in members and current_tab != tab:
			outside.append(fieldname)
	return outside


def full_order(fields: list[tuple[str, str]], block: list[str], anchor: str | None) -> list[str]:
	"""Every field in its current order, except the block: the tab and its fields stay where the tab is, or go to the
	end of its anchor's tab when it cuts the first tab in two (to the end when the anchor is gone)."""
	types = dict(fields)
	present = [name for name in block if name in types]
	names = [name for name, _ in fields]
	rest = [name for name in names if name not in present]
	tab = block[0]
	if tab in types and tab not in outside_tab(fields, [tab]):
		at = sum(name not in present for name in names[: names.index(tab)])
	elif anchor in rest:
		at = rest.index(anchor) + 1
		while at < len(rest) and types[rest[at]] != "Tab Break":
			at += 1
	else:
		at = len(rest)
	return rest[:at] + present + rest[at:]


def keep_ebelge_fields_in_tab() -> None:
	"""Write the complete field order of a document whose trebelge fields are outside their tab.

	A field order that lists every field is used by Frappe as it is, whatever its version does with unlisted ones.
	Nothing is written when the fields already sit in their tab, wherever the tab is.
	"""
	for tab in TABS:
		for doctype, block in tab_blocks(tab).items():
			found = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": tab}, ["fieldtype", "insert_after"], as_dict=True)
			if not found or found.fieldtype != "Tab Break":
				continue
			fields = [(df.fieldname, df.fieldtype) for df in frappe.get_meta(doctype, cached=False).fields]
			if not outside_tab(fields, block):
				continue
			value = json.dumps(full_order(fields, block, found.insert_after))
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
