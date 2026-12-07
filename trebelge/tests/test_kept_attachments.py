"""Deleting an ERPNext document keeps its e-Belge files (trebelge.kept_attachments)."""

import inspect
from unittest.mock import patch

import frappe
from frappe.model import delete_doc
from frappe.tests import UnitTestCase

from trebelge import hooks, kept_attachments


class TestKeep(UnitTestCase):
    def keep(self, files, folders=()):
        doc = frappe._dict(doctype="Purchase Invoice", name="1710158958-BKA202600000001900001")
        made, updates = [], []

        def get_doc(values):
            made.append(f"{values['folder']}/{values['file_name']}")
            return frappe._dict(insert=lambda **kwargs: None)

        with (
            patch.object(kept_attachments.frappe, "get_all", return_value=files) as get_all,
            patch.object(kept_attachments.frappe.db, "exists", side_effect=lambda dt, name: name in folders),
            patch.object(kept_attachments.frappe, "get_doc", side_effect=get_doc),
            patch.object(kept_attachments.frappe.db, "set_value", side_effect=lambda *args, **kwargs: updates.append(args[1:3])),
        ):
            kept_attachments.keep(doc)
        return get_all, made, updates

    def test_the_documents_files_move_to_its_own_folder_and_lose_the_attachment(self):
        get_all, made, updates = self.keep(["f1", "f2"])
        self.assertEqual(
            get_all.call_args.kwargs["filters"],
            {"attached_to_doctype": "Purchase Invoice", "attached_to_name": "1710158958-BKA202600000001900001", "is_folder": 0},
        )
        folder = "Home/Silinen Belge Ekleri/Purchase Invoice 1710158958-BKA202600000001900001"
        self.assertEqual(made, ["Home/Silinen Belge Ekleri", folder])
        empty = {"attached_to_doctype": None, "attached_to_name": None, "attached_to_field": None, "folder": folder}
        self.assertEqual(updates, [("f1", empty), ("f2", empty)])

    def test_existing_folders_are_reused(self):
        folders = ("Home/Silinen Belge Ekleri", "Home/Silinen Belge Ekleri/Purchase Invoice 1710158958-BKA202600000001900001")
        _get_all, made, updates = self.keep(["f1"], folders)
        self.assertEqual((made, len(updates)), ([], 1))

    def test_no_files_no_folder(self):
        _get_all, made, updates = self.keep([])
        self.assertEqual((made, updates), ([], []))

    def test_a_slash_in_the_name_does_not_make_subfolders(self):
        doc = frappe._dict(doctype="Sales Invoice", name="FT/2026/1")
        with (
            patch.object(kept_attachments.frappe, "get_all", return_value=["f1"]),
            patch.object(kept_attachments, "_folder", return_value="F") as folder,
            patch.object(kept_attachments.frappe.db, "set_value"),
        ):
            kept_attachments.keep(doc)
        folder.assert_called_once_with("Sales Invoice FT-2026-1")


class TestWiring(UnitTestCase):
    def test_every_document_with_e_belge_keeps_its_files_on_delete(self):
        for doctype in kept_attachments.DOCTYPES:
            on_trash = hooks.doc_events[doctype]["on_trash"]
            self.assertIn("trebelge.kept_attachments.keep", [on_trash] if isinstance(on_trash, str) else on_trash, doctype)

    def test_frappe_calls_on_trash_before_it_removes_attachments(self):
        source = inspect.getsource(delete_doc.delete_doc)
        self.assertLess(source.index('run_method("on_trash")'), source.index("remove_all("))
