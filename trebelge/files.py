# Copyright (c) 2026, Framras AS and contributors
# For license information, please see license.txt

"""Files of e-Belge records, kept under the name they are given (the document number).

Frappe stores every public or private file of a site in one folder. When a file with new content
gets a name already used on disk, Frappe renames the File record itself (``GVN…d72e57.pdf``,
``generate_file_name``). Two different files under one number are normal here: İzibiz's PDF and
trebelge's drawing of the same e-Fatura, the sent and the signed copy. The record keeps its unique
path on disk (``file_url``); its name is set back, so lists show the number and the lookups by
name (``attached_to_*`` + ``file_name``) find it.
"""

from __future__ import annotations

import frappe


def attach(doctype: str, name: str, file_name: str, content: bytes, field: str | None = None, owner: str | None = None):
	"""A private File with ``content`` attached to ``doctype``/``name`` and named ``file_name``."""
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": file_name,
			"attached_to_doctype": doctype,
			"attached_to_name": name,
			"attached_to_field": field,
			"is_private": 1,
			"content": content,
		}
	).insert(ignore_permissions=True)
	if file.file_name != file_name:
		file.db_set("file_name", file_name, update_modified=False)
	if owner:
		# Frappe lets a file's owner change it, whatever the record allows.
		file.db_set("owner", owner, update_modified=False)
	return file


def attach_existing(file_url: str, doctype: str, name: str, file_name: str):
	"""Attach the file already at ``file_url`` to ``doctype``/``name`` under ``file_name``: a new File
	record pointing at the same file on disk; nothing is read or written again."""
	found = frappe.db.get_value(
		"File", {"attached_to_doctype": doctype, "attached_to_name": name, "file_url": file_url}, "name"
	)
	if found:
		return frappe.get_doc("File", found)
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_url": file_url,
			"file_name": file_name,
			"attached_to_doctype": doctype,
			"attached_to_name": name,
			"is_private": 1 if file_url.startswith("/private/") else 0,
		}
	).insert(ignore_permissions=True)
	if file.file_name != file_name:
		file.db_set("file_name", file_name, update_modified=False)
	return file
