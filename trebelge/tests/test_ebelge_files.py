# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import io
import json
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import ebelge_files as ef
from trebelge.tests.test_assign_sent import CUSTOMER, NS, OURS, despatch, invoice, party

APP = Path(__file__).resolve().parents[1] / "trebelge"


def receipt() -> bytes:
    return (
        f'<ReceiptAdvice xmlns="urn:oasis:names:specification:ubl:schema:xsd:ReceiptAdvice-2" {NS}>'
        "<cbc:ID>IRY2025000000001</cbc:ID><cbc:UUID>cccc-1</cbc:UUID>"
        "<cac:DespatchDocumentReference><cbc:ID>IRS2025000000001</cbc:ID></cac:DespatchDocumentReference>"
        f"<cac:DeliveryCustomerParty>{party(CUSTOMER)}</cac:DeliveryCustomerParty>"
        f"<cac:DespatchSupplierParty>{party(OURS)}</cac:DespatchSupplierParty>"
        "</ReceiptAdvice>"
    ).encode()


class FakeRow(frappe._dict):
    def save(self, **kwargs):
        self.saved = True

    def db_set(self, field, value=None, **kwargs):
        if isinstance(field, dict):
            self.update(field)
        else:
            self[field] = value

    def add_comment(self, *args):
        self.setdefault("comments", []).append(args)


class TestUpload(UnitTestCase):
    def test_zip_gives_its_xml_files(self):
        content = io.BytesIO()
        with zipfile.ZipFile(content, "w") as archive:
            archive.writestr("a/1.xml", invoice("N1"))
            archive.writestr("2.XML", despatch())
            archive.writestr("not.txt", "x")
        file = MagicMock(file_name="eski.zip")
        file.get_content.return_value = content.getvalue()
        with patch.object(ef.frappe, "get_doc", return_value=file):
            self.assertEqual([name for name, _xml in ef._xml_files("/private/files/eski.zip")], ["a/1.xml", "2.XML"])
        file.get_content.return_value = invoice()
        with patch.object(ef.frappe, "get_doc", return_value=file):
            self.assertEqual(len(ef._xml_files("/private/files/1.xml")), 1)

    def test_kept_files_are_not_extracted_earlier_uploads_are_retried(self):
        files = [("kept.xml", b"A"), ("again.xml", b"B"), ("new.xml", b"C"), ("copy.xml", b"C")]
        hashes = {content: ef.get_content_hash(content) for _name, content in files}
        known = {
            hashes[b"A"]: frappe._dict(attached_to_doctype="TR GIB Gelen e-Belge", attached_to_name="UUID-A"),
            hashes[b"B"]: frappe._dict(attached_to_doctype=ef.ROW, attached_to_name="ROW-B"),
        }
        with (
            patch.object(ef, "_known_hashes", return_value=known),
            patch.object(ef, "_folder", return_value="Home/e-Belge Yüklemeleri/U1"),
            patch.object(ef, "_queue") as queue,
            patch.object(ef.frappe.db, "set_value") as set_value,
        ):
            lines = ef.extract_files(files, "U1")
        self.assertIn("4 dosya: 1 işlenecek, 1 yeniden denenecek, 1 zaten var, 1 tekrar.", lines[0])
        queue.assert_called_once_with("new.xml", b"C", "Home/e-Belge Yüklemeleri/U1", "U1", None)
        set_value.assert_called_once_with(
            ef.ROW, "ROW-B", {"status": ef.WAITING, "reason": None, "upload": "U1", "integrator": None}
        )
        self.assertIn("kept.xml: zaten var", "\n".join(lines))

    def test_a_hash_on_an_ebelge_record_wins_over_an_upload(self):
        rows = [
            frappe._dict(content_hash="h", attached_to_doctype=ef.ROW, attached_to_name="ROW-1"),
            frappe._dict(content_hash="h", attached_to_doctype="TR GIB Giden e-Belge", attached_to_name="E1"),
        ]
        with patch.object(ef.frappe, "get_all", return_value=rows) as get_all:
            known = ef._known_hashes({"h"})
        self.assertEqual(known["h"].attached_to_name, "E1")
        self.assertEqual(get_all.call_args.kwargs["filters"]["content_hash"], ["in", ["h"]])

    def test_content_hash_is_indexed(self):
        setters = json.loads((APP / "custom" / "file.json").read_text())["property_setters"]
        self.assertEqual([(s["field_name"], s["property"], s["value"]) for s in setters], [("content_hash", "search_index", "1")])


class TestEachFile(UnitTestCase):
    def process(self, xml, kept=None, match=("none", None, "yok"), companies=None):
        row = FakeRow(name="ROW-1", file="F1", status=ef.WAITING)
        stored = MagicMock(doctype="TR GIB Gelen e-Belge")
        stored.name = "UUID-1"
        with (
            patch.object(ef.frappe, "get_doc", return_value=row),
            patch.object(ef, "_content", return_value=xml),
            patch.object(ef, "_companies", return_value={OURS: "Şirket"} if companies is None else companies),
            patch.object(ef, "_kept", return_value=kept),
            patch.object(ef.assign_sent, "match", return_value=match),
            patch.object(ef.assign_sent, "candidates", return_value=[{"doctype": "Sales Invoice", "name": "SI-9"}]),
            patch.object(ef.assign_sent, "assign") as assign,
            patch("trebelge.received.store_invoice", return_value=stored) as store_invoice,
            patch("trebelge.received.store_receipt", return_value=stored) as store_receipt,
            patch.object(ef, "_move") as move,
        ):
            ef.process("ROW-1")
        return row, assign, store_invoice, store_receipt, move

    def test_a_sent_file_with_one_document_is_matched_and_moved(self):
        doc = frappe._dict(doctype="Sales Invoice", name="SI-1")
        row, assign, _store, _receipt, move = self.process(invoice(), match=("found", doc, ""))
        self.assertEqual((row.status, row.direction, row.result_name, row.party_tax_id), (ef.MATCHED, ef.SENT, "SI-1", CUSTOMER))
        self.assertEqual(assign.call_args.args[2:], ("Sales Invoice", "SI-1"))
        move.assert_called_once()

    def test_a_sent_file_without_one_document_lists_candidates_for_the_user(self):
        row, assign, _store, _receipt, move = self.process(invoice(), match=("none", None, "N1 numaralı belge yok."))
        self.assertEqual((row.status, row.reason), (ef.UNMATCHED, "N1 numaralı belge yok."))
        self.assertEqual(json.loads(row.candidates), [{"doctype": "Sales Invoice", "name": "SI-9"}])
        assign.assert_not_called()
        move.assert_not_called()

    def test_a_received_file_is_kept_through_the_pseudo_integrator(self):
        from trebelge.integrators import FILE

        row, _assign, store_invoice, _receipt, move = self.process(invoice(sender=CUSTOMER, customer=OURS))
        self.assertEqual((row.status, row.direction, row.company, row.result_name), (ef.KEPT, ef.RECEIVED, "Şirket", "UUID-1"))
        company, integrator, _xml, listed = store_invoice.call_args.args
        self.assertEqual((company, integrator, listed["uuid"], listed["sender"]), ("Şirket", FILE, "AAAA-1", CUSTOMER))
        move.assert_called_once()

    def test_a_received_despatch_answer_is_kept(self):
        row, _assign, _invoice, store_receipt, _move = self.process(receipt())
        self.assertEqual((row.status, row.direction, row.document_type), (ef.KEPT, ef.RECEIVED, "İrsaliye Yanıtı"))
        self.assertEqual(store_receipt.call_args.args[3]["despatch_number"], "IRS2025000000001")

    def test_files_of_others_unreadable_or_already_kept_are_left(self):
        row, *_ = self.process(invoice(), companies={})
        self.assertEqual(row.status, ef.SKIPPED)
        row, *_ = self.process(b"<Order/>")
        self.assertEqual(row.status, ef.SKIPPED)
        row, assign, *_ = self.process(invoice(), kept=("TR GIB Giden e-Belge", "AAAA-1"))
        self.assertEqual((row.status, row.result_name), (ef.ALREADY, "AAAA-1"))
        assign.assert_not_called()

    def test_a_failing_file_is_marked_and_the_work_goes_on(self):
        with (
            patch.object(ef, "next_waiting", return_value="ROW-1"),
            patch.object(ef, "process", side_effect=frappe.ValidationError("bozuk")),
            patch.object(ef.frappe.db, "savepoint"),
            patch.object(ef.frappe.db, "rollback"),
            patch.object(ef.frappe, "log_error"),
            patch.object(ef.frappe.db, "set_value") as set_value,
        ):
            self.assertEqual(ef.process_next(), "ROW-1")
        set_value.assert_called_once_with(ef.ROW, "ROW-1", {"status": ef.FAILED, "reason": "bozuk"})
        with patch.object(ef, "next_waiting", return_value=None), patch.object(ef, "finish") as finish:
            self.assertIsNone(ef.process_next())
        finish.assert_called_once()

    def test_the_background_work_runs_the_files(self):
        from trebelge import background

        self.assertIn(ef.WORK, background.WORKS)


class TestChoice(UnitTestCase):
    def test_the_user_picks_one_of_the_candidates_and_it_is_logged(self):
        row = FakeRow(name="ROW-1", file="F1", status=ef.UNMATCHED, candidates=json.dumps([{"doctype": "Sales Invoice", "name": "SI-9"}]))
        with (
            patch.object(ef.frappe, "has_permission"),
            patch.object(ef.frappe, "get_doc", return_value=row),
            patch.object(ef, "_content", return_value=invoice()),
            patch.object(ef.assign_sent, "assign") as assign,
            patch.object(ef, "_move"),
        ):
            with self.assertRaises(frappe.ValidationError):
                ef.choose("ROW-1", "Sales Invoice", "SI-OTHER")
            ef.choose("ROW-1", "Sales Invoice", "SI-9")
        self.assertEqual(assign.call_args.args[2:], ("Sales Invoice", "SI-9"))
        self.assertEqual((row.status, row.result_name), (ef.MATCHED, "SI-9"))
        self.assertIn("SI-9", row.comments[0][1])


class TestPseudoIntegrator(UnitTestCase):
    def test_a_record_kept_from_a_file_is_not_asked_of_an_integrator(self):
        from trebelge import answer_check, received
        from trebelge.integrators import FILE, integrator_by_id

        with self.assertRaisesRegex(frappe.ValidationError, "dosyadan alındı"):
            integrator_by_id("Şirket", FILE)
        self.assertIsNone(received._integrator_pdf(frappe._dict(integrator=FILE, company="Şirket")))
        with (
            patch.object(answer_check.frappe, "get_doc", return_value=frappe._dict(integrator=FILE)),
            patch.object(answer_check, "waiting", return_value=True),
            patch("trebelge.integrators.integrator_by_id") as by_id,
        ):
            answer_check.check_one("UUID-1")
        by_id.assert_not_called()


class TestWorkspace(UnitTestCase):
    def test_the_screens_are_in_the_workspace_and_sidebar(self):
        workspace = json.loads((APP / "workspace" / "e_belge" / "e_belge.json").read_text())
        sidebar = json.loads((APP / "sidebar" / "e_belge" / "e_belge.json").read_text())
        for doctype in (ef.ROW, ef.SETTINGS):
            self.assertIn(doctype, [s["link_to"] for s in workspace["shortcuts"]])
            self.assertIn(doctype, [i.get("link_to") for i in sidebar["items"]])


class TestMove(UnitTestCase):
    """``_move`` unmocked: the row's own Link to the upload's File must not block deleting it."""

    def setUp(self):
        frappe.db.savepoint("test_move")
        url = "/private/files/_test_move_twin.xml"  # shared by both Files: one file on disk, none written here
        holder = sorted(ef.EBELGE_DOCTYPES)[0]
        self.upload = self._file("_test_move_upload", url, None, None)
        self.twin = self._file("_test_move_twin", url, holder, "_test_holder")
        self.row = frappe.get_doc({"doctype": ef.ROW, "status": ef.WAITING, "file": self.upload}).insert(
            ignore_permissions=True, ignore_mandatory=True
        )

    def tearDown(self):
        frappe.db.rollback(save_point="test_move")

    def _file(self, name, url, doctype, docname):
        frappe.get_doc(
            {
                "doctype": "File",
                "name": name,
                "file_name": f"{name}.xml",
                "file_url": url,
                "is_private": 1,
                "content_hash": "_test_move_hash",
                "attached_to_doctype": doctype,
                "attached_to_name": docname,
            }
        ).db_insert()
        return name

    def test_upload_file_goes_and_the_row_lets_it_go(self):
        ef._move(self.row)
        self.assertFalse(frappe.db.exists("File", self.upload))
        self.assertIsNone(frappe.db.get_value(ef.ROW, self.row.name, "file"))
        self.assertTrue(frappe.db.exists("File", self.twin))  # the e-Belge record's File is untouched

    def test_kept_when_no_ebelge_record_holds_the_content(self):
        frappe.db.set_value("File", self.twin, "attached_to_doctype", None)
        ef._move(self.row)
        self.assertTrue(frappe.db.exists("File", self.upload))
        self.assertEqual(frappe.db.get_value(ef.ROW, self.row.name, "file"), self.upload)
