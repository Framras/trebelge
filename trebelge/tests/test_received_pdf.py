"""The PDF of a received e-Belge: the integrator's, drawn locally only when the integrator gives none,
kept on receipt, and the same file on disk for the UBL record and the ERPNext documents made from it."""

from __future__ import annotations

from unittest.mock import patch

import frappe

from trebelge import received
from trebelge.tests.test_received import _pdf
from trebelge.tests.test_received_despatch import DESPATCH_ID, DespatchCase


def _pdf_files(doctype: str, name: str) -> list:
    return frappe.get_all(
        "File",
        filters={"attached_to_doctype": doctype, "attached_to_name": name, "file_name": ["like", "%.pdf"]},
        fields=["file_name", "file_url"],
    )


class TestReceivedPdf(DespatchCase):
    def test_integrator_pdf_is_kept_on_receipt_and_never_drawn(self):
        with patch("trebelge.visual.pdf", side_effect=AssertionError("drawn")):
            doc = self._store()

        [kept] = _pdf_files(received.DOCTYPE, doc.name)
        self.assertEqual(kept.file_name, "GIB2009000000011.pdf")
        [on_ubl] = _pdf_files("UBL TR Invoice", doc.uuid)
        self.assertEqual(on_ubl.file_url, kept.file_url)  # the same file on disk

    def test_despatch_pdf_is_drawn_only_when_the_integrator_gives_none(self):
        self.integrator.document_pdf.return_value = _pdf()
        with patch("trebelge.visual.pdf", side_effect=AssertionError("drawn")):
            given = self._despatch()
        self.integrator.document_pdf.assert_called_with("e-İrsaliye", given.uuid, "IN")
        self.assertTrue(_pdf_files(received.DOCTYPE, given.name))

        self.integrator.document_pdf.return_value = None
        with patch("trebelge.visual.pdf", return_value=_pdf()) as draw:
            drawn = self._despatch()
        draw.assert_called_once()
        [kept] = _pdf_files(received.DOCTYPE, drawn.name)
        self.assertEqual(kept.file_name, f"{DESPATCH_ID}.pdf")
        self.assertEqual([f.file_url for f in _pdf_files("UBL TR Despatch Advice", drawn.uuid)], [kept.file_url])

    def test_the_draft_gets_the_records_file_not_a_copy(self):
        invoice = frappe.get_all("Purchase Invoice", pluck="name", limit=1)
        if not invoice:
            self.skipTest("no Purchase Invoice on the site")
        doc = self._store()
        [kept] = _pdf_files(received.DOCTYPE, doc.name)

        with patch("trebelge.received._integrator_pdf", side_effect=AssertionError("asked again")):
            received._link(doc, "Purchase Invoice", invoice[0])
            received._link(doc, "Purchase Invoice", invoice[0])  # once only

        attached = [f for f in _pdf_files("Purchase Invoice", invoice[0]) if f.file_name == "GIB2009000000011.pdf"]
        self.assertEqual([f.file_url for f in attached], [kept.file_url])


class TestMovedRecordsPdf(DespatchCase):
    """Records moved before trebelge kept received documents: XML only, PDF fetched afterwards."""

    def setUp(self):
        super().setUp()
        cache = {}  # the marks of failed records must not leak between tests
        for target, fake in (
            ("get_value", lambda key, *a, **k: cache.get(key)),
            ("set_value", lambda key, value, *a, **k: cache.__setitem__(key, value)),
        ):
            patcher = patch.object(frappe.cache, target, side_effect=fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        for target in ("commit", "rollback"):  # the job commits per record; the test rolls back
            patcher = patch.object(frappe.db, target)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _moved(self, despatch: bool = False):
        """A record stored while neither the integrator nor a drawing gave a PDF: its XML only."""
        self.integrator.document_pdf.return_value = None
        with patch("trebelge.visual.pdf", side_effect=RuntimeError("no drawing")):
            doc = self._despatch() if despatch else self._store()
        self.assertFalse(_pdf_files(received.DOCTYPE, doc.name))
        self.integrator.document_pdf.reset_mock()
        return doc

    def test_the_integrators_pdf_is_fetched_and_shared_with_the_ubl_record(self):
        doc = self._moved()
        self.integrator.document_pdf.return_value = _pdf()

        with patch("trebelge.visual.pdf", side_effect=AssertionError("drawn")):
            self.assertEqual(received.fetch_missing_pdfs([doc.name]), 1)

        self.integrator.document_pdf.assert_called_once_with("e-Fatura", doc.uuid, "IN")
        [kept] = _pdf_files(received.DOCTYPE, doc.name)
        self.assertEqual([f.file_url for f in _pdf_files("UBL TR Invoice", doc.uuid)], [kept.file_url])

        self.assertEqual(received.fetch_missing_pdfs([doc.name]), 0)  # kept: not asked again
        self.integrator.document_pdf.assert_called_once()

    def test_a_failed_fetch_draws_nothing_and_waits_for_the_next_run(self):
        doc = self._moved(despatch=True)
        self.integrator.document_pdf.side_effect = RuntimeError("integrator down")

        with patch("trebelge.visual.pdf", side_effect=AssertionError("drawn")):
            self.assertEqual(received.fetch_missing_pdfs([doc.name]), 0)
        self.assertFalse(_pdf_files(received.DOCTYPE, doc.name))

    def test_drawn_only_when_the_integrator_gives_none(self):
        doc = self._moved(despatch=True)

        with patch("trebelge.visual.pdf", return_value=_pdf()) as draw:
            self.assertEqual(received.fetch_missing_pdfs([doc.name]), 1)
        draw.assert_called_once()
        self.assertEqual([f.file_name for f in _pdf_files(received.DOCTYPE, doc.name)], [f"{DESPATCH_ID}.pdf"])

    def test_a_failed_record_waits_a_day_and_a_run_takes_a_batch(self):
        first, second = self._moved(), self._moved()
        self.integrator.document_pdf.side_effect = RuntimeError("integrator down")
        self.assertEqual(received.fetch_missing_pdfs([first.name, second.name], limit=1), 0)
        self.assertEqual(self.integrator.document_pdf.call_count, 1)  # one record a run of one

        self.integrator.document_pdf.side_effect = None
        self.integrator.document_pdf.return_value = _pdf()
        self.assertEqual(received.fetch_missing_pdfs([first.name, second.name]), 1)  # the failed one waits
        self.assertEqual(len([d for d in (first, second) if _pdf_files(received.DOCTYPE, d.name)]), 1)

    def test_it_is_an_hourly_job_on_the_long_queue_not_a_migration_step(self):
        from trebelge import hooks

        self.assertIn("trebelge.received.fetch_missing_pdfs", hooks.scheduler_events["hourly_long"])
        with open(frappe.get_app_path("trebelge", "patches.txt")) as handle:
            self.assertNotIn("fetch_pdfs", handle.read())
