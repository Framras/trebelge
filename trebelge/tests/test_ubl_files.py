"""The e-Belge is the UBL record: its XML and PDF are attached to it (trebelge.ubl_files)."""

import inspect
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import archive, incoming, ubl_files

INVOICE = b"""<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
 xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
<cbc:ID>ABC2026000000001</cbc:ID><cbc:UUID>F47AC10B-58CC-4372-A567-0E02B2C3D479</cbc:UUID></Invoice>"""
DESPATCH_NO_ID = b"""<DespatchAdvice xmlns="urn:oasis:names:specification:ubl:schema:xsd:DespatchAdvice-2"
 xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
<cbc:UUID>D47AC10B-58CC-4372-A567-0E02B2C3D479</cbc:UUID></DespatchAdvice>"""


class TestKeep(UnitTestCase):
    def keep(self, xml, pdf=None, stored=True, have=(), render=b"%PDF-rendered", file_name=None, draw=True):
        attached = []
        with (
            patch.object(ubl_files.frappe.db, "exists", side_effect=lambda dt, f: (f.get("file_name") in have) if dt == "File" else stored),
            patch.object(ubl_files.frappe, "get_doc", side_effect=lambda v: attached.append((v["attached_to_doctype"], v["attached_to_name"], v["file_name"], v["content"])) or frappe._dict(db_set=lambda *a, **k: None, insert=lambda **k: frappe._dict(db_set=lambda *a, **k: None))),
            patch("trebelge.visual.render_received", return_value="<html/>"),
            patch("trebelge.visual.pdf", side_effect=(lambda html: render) if not isinstance(render, Exception) else render),
            patch.object(ubl_files.frappe, "log_error") as log,
        ):
            name = ubl_files.keep(xml, pdf, file_name, draw=draw)
        return name, attached, log

    def test_a_received_invoice_gets_its_xml_and_rendered_pdf_by_number(self):
        name, attached, _log = self.keep(INVOICE)
        uuid = "F47AC10B-58CC-4372-A567-0E02B2C3D479"
        self.assertEqual(name, uuid)
        self.assertEqual(
            attached,
            [("UBL TR Invoice", uuid, "ABC2026000000001.xml", INVOICE), ("UBL TR Invoice", uuid, "ABC2026000000001.pdf", b"%PDF-rendered")],
        )

    def test_the_integrators_pdf_is_used_and_a_despatch_without_number_goes_by_uuid(self):
        _name, attached, _log = self.keep(DESPATCH_NO_ID, pdf=b"%PDF-izibiz")
        uuid = "D47AC10B-58CC-4372-A567-0E02B2C3D479"
        self.assertEqual([(a[0], a[2], a[3][:11]) for a in attached], [("UBL TR Despatch Advice", f"{uuid}.xml", DESPATCH_NO_ID[:11]), ("UBL TR Despatch Advice", f"{uuid}.pdf", b"%PDF-izibiz")])

    def test_files_already_there_are_not_attached_again(self):
        _name, attached, _log = self.keep(INVOICE, have=("ABC2026000000001.xml", "ABC2026000000001.pdf"))
        self.assertEqual(attached, [])

    def test_no_ubl_record_no_files(self):
        name, attached, _log = self.keep(INVOICE, stored=False)
        self.assertEqual((name, attached), (None, []))

    def test_a_pdf_that_cannot_be_made_keeps_the_xml_and_is_logged(self):
        _name, attached, log = self.keep(INVOICE, render=RuntimeError("wkhtmltopdf"))
        self.assertEqual([a[2] for a in attached], ["ABC2026000000001.xml"])
        log.assert_called_once()


    def test_read_without_drawing_keeps_only_the_xml(self):
        # An integrator that supplies PDFs reads with draw_pdf=False and gives its own afterwards.
        _name, attached, _log = self.keep(INVOICE, draw=False)
        self.assertEqual([a[2] for a in attached], ["ABC2026000000001.xml"])

    def test_the_integrators_pdf_given_afterwards_is_kept_and_nothing_is_drawn(self):
        with patch("trebelge.visual.pdf") as drawn:
            _name, attached, _log = self.keep(INVOICE, pdf=b"%PDF-izibiz", have=("ABC2026000000001.xml",))
        self.assertEqual([(a[2], a[3]) for a in attached], [("ABC2026000000001.pdf", b"%PDF-izibiz")])
        drawn.assert_not_called()


class TestWiring(UnitTestCase):
    def test_every_reader_keeps_the_files(self):
        for reader in (incoming.read_invoice, incoming.read_despatch, incoming.read_receipt):
            self.assertIn("_keep_files(xml, draw_pdf)", inspect.getsource(reader), reader.__name__)
            self.assertTrue(inspect.signature(reader).parameters["draw_pdf"].default, reader.__name__)

    def test_drawing_can_be_left_to_the_integrator(self):
        with patch("trebelge.ubl_files.keep") as keep:
            incoming._keep_files(INVOICE, False)
        keep.assert_called_once_with(INVOICE, draw=False)

    def test_every_archived_copy_goes_to_the_ubl_record(self):
        self.assertIn("keep(xml, pdf, file_name)", inspect.getsource(archive._keep))
