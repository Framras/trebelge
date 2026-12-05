# Copyright (c) 2026, Framras AS and contributors
# For license information, please see license.txt

"""Files of e-Belge records keep the name they are given, even when Frappe renames them on disk."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import files


def saved_as(file_name: str) -> MagicMock:
	"""The File Frappe returns from insert: renamed when the name was taken on disk."""
	file = MagicMock(file_name=file_name, file_url=f"/private/files/{file_name}")
	new = MagicMock()
	new.insert.return_value = file
	return new


class TestAttach(UnitTestCase):
	def test_a_name_frappe_changed_is_set_back(self):
		file = saved_as("GVN2026000043160d72e57.pdf")
		with patch.object(frappe, "get_doc", return_value=file) as get_doc:
			result = files.attach("Izibiz Gelen E-Fatura", "GEF-1", "GVN2026000043160.pdf", b"%PDF")
		self.assertEqual(get_doc.call_args.args[0]["file_name"], "GVN2026000043160.pdf")
		self.assertEqual(get_doc.call_args.args[0]["is_private"], 1)
		result.db_set.assert_called_once_with("file_name", "GVN2026000043160.pdf", update_modified=False)
		self.assertEqual(result.file_url, "/private/files/GVN2026000043160d72e57.pdf")

	def test_a_free_name_is_left_alone(self):
		file = saved_as("GVN2026000043160.pdf")
		with patch.object(frappe, "get_doc", return_value=file):
			result = files.attach("UBL TR Invoice", "E6CB", "GVN2026000043160.pdf", b"%PDF")
		result.db_set.assert_not_called()

	def test_owner_and_field(self):
		file = saved_as("A.xml")
		with patch.object(frappe, "get_doc", return_value=file) as get_doc:
			result = files.attach("TR GIB e-Belge Arsivi", "x", "A.xml", b"<a/>", field="xml_file", owner="Administrator")
		self.assertEqual(get_doc.call_args.args[0]["attached_to_field"], "xml_file")
		result.db_set.assert_called_once_with("owner", "Administrator", update_modified=False)
