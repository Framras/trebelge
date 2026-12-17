"""Printing the signed e-Belge from a document's e-Belge menu (trebelge.signed_print)."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import hooks, signed_print


class TestSignedCopy(UnitTestCase):
    def find(self, copies, records, doctype="Sales Invoice"):
        """``records``: {(record doctype, name): (linked document, status)}."""

        def exists(doctype_, filters=None):
            if doctype_ == "DocType":
                return True
            linked = records.get((doctype_, filters["name"]))
            link = signed_print.LINKS["Sales Invoice"] if doctype == "Sales Invoice" else signed_print.LINKS[doctype]
            return bool(linked and linked[0] == filters[link] and linked[1] not in signed_print.NOT_SENT)

        with (
            patch.object(signed_print.frappe, "get_all", return_value=[frappe._dict(c) for c in copies]) as get_all,
            patch.object(signed_print.frappe.db, "exists", side_effect=exists),
            patch.object(signed_print.frappe, "get_meta", return_value=MagicMock(has_field=lambda f: True)),
        ):
            found = signed_print.signed_copy(doctype, "SI-1")
        return found, get_all

    def test_the_newest_signed_copy_of_a_live_record_linking_the_document(self):
        copies = [
            {"name": "A3", "record_doctype": "TR GIB Giden e-Belge", "record_name": "R3"},  # cancelled
            {"name": "A2", "record_doctype": "TR GIB Giden e-Belge", "record_name": "R2"},  # another document of that name
            {"name": "A1", "record_doctype": "TR GIB Giden e-Belge", "record_name": "R1"},
        ]
        records = {
            ("TR GIB Giden e-Belge", "R3"): ("SI-1", "İptal Edildi"),
            ("TR GIB Giden e-Belge", "R2"): ("OTHER", "Tamamlandı"),
            ("TR GIB Giden e-Belge", "R1"): ("SI-1", "Gönderildi"),
        }
        found, get_all = self.find(copies, records)
        self.assertEqual(found, "A1")
        filters = get_all.call_args.kwargs["filters"]
        self.assertEqual((filters["copy_type"], filters["docstatus"]), (signed_print.SIGNED, 1))
        self.assertEqual(get_all.call_args.kwargs["order_by"], "creation desc")

    def test_no_signed_copy_nothing_to_print(self):
        self.assertIsNone(self.find([], {})[0])

    def test_a_document_that_is_never_sent_has_none(self):
        self.assertIsNone(signed_print.signed_copy("Purchase Receipt", "PR-1"))


class TestPrint(UnitTestCase):
    def test_unsigned_is_refused_and_permission_is_checked(self):
        doc = MagicMock()
        with (
            patch.object(signed_print.frappe, "get_doc", return_value=doc),
            patch.object(signed_print, "signed_copy", return_value=None),
            self.assertRaisesRegex(frappe.ValidationError, "imzalanmadan"),
        ):
            signed_print.signed_pdf("Sales Invoice", "SI-1")
        doc.check_permission.assert_called_once_with("print")

    def test_the_signed_pdf_is_served_inline(self):
        file = MagicMock(get_content=lambda: b"%PDF-signed")
        with (
            patch.object(signed_print.frappe, "get_doc", side_effect=lambda *a: file if a[0] == "File" else MagicMock()),
            patch.object(signed_print, "signed_copy", return_value="A1"),
            patch.object(signed_print.frappe.db, "get_value", return_value=("/private/files/X.pdf", "EAR2026000000001")),
        ):
            signed_print.signed_pdf("Sales Invoice", "SI-1")
            response = signed_print.frappe.local.response
            self.assertEqual((response.type, response.filename, response.filecontent), ("pdf", "EAR2026000000001.pdf", b"%PDF-signed"))
            for key in ("type", "filename", "filecontent"):
                response.pop(key, None)

    def test_the_button_is_on_every_document_that_can_be_sent(self):
        for doctype in ("Sales Invoice", "Delivery Note", "Purchase Invoice", "Stock Entry"):
            scripts = hooks.doctype_js[doctype]
            self.assertIn("public/js/signed_print.js", scripts if isinstance(scripts, list) else [scripts], doctype)
