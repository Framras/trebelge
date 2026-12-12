# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""E2: sent e-Belge fetched from the integrator are matched like uploaded files, and their sending
record names the integrator."""

from datetime import date
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import ebelge_files as ef
from trebelge import sent_fetch
from trebelge.tests.test_assign_sent import OURS, invoice
from trebelge.tests.test_ebelge_files import FakeRow


class FakeIntegrator:
    label = "Deneme"
    sent_types = ("e-Fatura",)

    def __init__(self, files):
        self.files, self.asked = files, None

    def fetch_sent(self, document_type, start, end):
        self.asked = (document_type, start, end)
        yield from self.files


class TestRun(UnitTestCase):
    def run_fetch(self, files):
        integrator = FakeIntegrator(files)
        with (
            patch.object(sent_fetch, "integrator_by_id", return_value=integrator),
            patch("trebelge.ebelge_files.extract_files", side_effect=lambda f, u, i: [f"{len(f)}", *(f"{n}: {i}" for n, _x in f)]) as extract,
            patch.object(sent_fetch.frappe.db, "set_single_value") as settings,
            patch.object(sent_fetch.frappe.db, "commit"),
            patch("trebelge.background.add") as add,
            patch.object(sent_fetch, "_tell") as tell,
        ):
            sent_fetch.run("Şirket", "deneme", "e-Fatura", "2026-12-01", "2026-12-10", "u@example.com")
        return integrator, extract, settings, add, tell

    def test_files_are_queued_with_the_integrator_and_matched_in_the_background(self):
        files = [(f"F{i}.xml", b"<x/>") for i in range(sent_fetch.BATCH + 1)]
        integrator, extract, settings, add, tell = self.run_fetch(files)
        self.assertEqual(integrator.asked, ("e-Fatura", date(2026, 12, 1), date(2026, 12, 10)))
        self.assertEqual([len(c.args[0]) for c in extract.call_args_list], [sent_fetch.BATCH, 1])
        self.assertEqual({c.args[2] for c in extract.call_args_list}, {"deneme"})
        self.assertTrue(extract.call_args.args[1].startswith("deneme-"))
        self.assertIn(str(sent_fetch.BATCH + 1), settings.call_args.args[1]["assign_result"])
        add.assert_called_once_with(ef.WORK)
        self.assertIn(str(sent_fetch.BATCH + 1), tell.call_args.args[1])

    def test_a_document_type_the_integrator_does_not_give_is_refused(self):
        with patch.object(sent_fetch, "integrator_by_id", return_value=FakeIntegrator([])):
            with self.assertRaises(frappe.ValidationError):
                sent_fetch._integrator("Şirket", "deneme", "e-İrsaliye")

    def test_period_rules(self):
        with self.assertRaises(frappe.ValidationError):
            sent_fetch._period("2026-12-10", "2026-12-01")
        with self.assertRaises(frappe.ValidationError):
            sent_fetch._period("2024-01-01", "2026-12-01")
        with self.assertRaises(frappe.ValidationError):
            sent_fetch._period("2026-01-01", "2999-01-01")


class TestDaily(UnitTestCase):
    def test_only_companies_that_turned_it_on(self):
        rows = [frappe._dict(company="Şirket", integrator="deneme", fetch_sent_days=3)]
        with (
            patch.object(sent_fetch.frappe, "get_all", return_value=rows) as get_all,
            patch.object(sent_fetch, "integrator_by_id", return_value=FakeIntegrator([])),
            patch.object(sent_fetch, "enqueue") as enqueue,
            patch.object(sent_fetch, "today", return_value="2026-12-13"),
        ):
            sent_fetch.daily()
        self.assertEqual(get_all.call_args.kwargs["filters"], {"fetch_sent_days": [">", 0]})
        self.assertEqual(enqueue.call_args.args[:5], ("Şirket", "deneme", "e-Fatura", date(2026, 12, 10), date(2026, 12, 13)))


class TestIntegratorOnTheRecord(UnitTestCase):
    def test_a_fetched_file_is_matched_under_its_integrator(self):
        doc = frappe._dict(doctype="Sales Invoice", name="SI-1")
        row = FakeRow(name="ROW-1", file="F1", status=ef.WAITING, integrator="deneme")
        with (
            patch.object(ef.frappe, "get_doc", return_value=row),
            patch.object(ef, "_content", return_value=invoice()),
            patch.object(ef, "_companies", return_value={OURS: "Şirket"}),
            patch.object(ef, "_kept", return_value=None),
            patch.object(ef.assign_sent, "match", return_value=("found", doc, "")),
            patch.object(ef.assign_sent, "assign") as assign,
            patch.object(ef, "_move"),
        ):
            ef.process("ROW-1")
        self.assertEqual(assign.call_args.kwargs, {"integrator": "deneme"})

    def test_the_sending_record_names_the_integrator(self):
        from trebelge import assign_sent

        read = {"tag": "x", "profile": "TICARIFATURA", "number": "N1", "ettn": "E1"}
        source = MagicMock(doctype="Sales Invoice", company="Şirket")
        source.name = "SI-1"
        with (
            patch("trebelge.incoming.read_invoice"),
            patch("trebelge.visual.render_received"),
            patch("trebelge.visual.pdf", return_value=b"%PDF"),
            patch("trebelge.sending.record_without_integrator") as record,
            patch("trebelge.archive.keep_copy"),
            patch("trebelge.files.attach"),
        ):
            assign_sent._keep_ebelge(source, read, b"<x/>", "deneme")
            assign_sent._keep_ebelge(source, read, b"<x/>")
        self.assertEqual([c.args[1] for c in record.call_args_list], ["deneme", "eslestir"])
