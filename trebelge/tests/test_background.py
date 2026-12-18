# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Data work after an update runs on a worker in short runs, never inside migrate."""

from unittest.mock import patch

import frappe

from trebelge import background, received
from trebelge.tests.test_received import ReceivedCase


class TestBackground(ReceivedCase):
    def setUp(self):
        super().setUp()
        frappe.db.set_global(background.KEY, None)
        for target in ("frappe.db.commit",):  # the test's transaction is rolled back at its end
            patcher = patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_patches_only_record_the_work(self):
        from trebelge.patches.v16 import (
            read_unread_received_again,
            relink_amended_and_return_purchase_documents,
            reread_received_ubl_records,
            run_received_data_work_on_a_worker,
        )

        with patch("frappe.enqueue") as enqueue, patch("trebelge.received.read_again") as read, patch(
            "trebelge.reread.reread_received"
        ) as reread, patch("trebelge.received.link_all_by_number") as relink:
            for module in (read_unread_received_again, reread_received_ubl_records,
                           relink_amended_and_return_purchase_documents, run_received_data_work_on_a_worker):
                module.execute()

        for mock in (enqueue, read, reread, relink):
            mock.assert_not_called()
        self.assertEqual(background.pending_work(), {"read_unread": "", "reread": "", "relink": ""})

    def test_the_scheduler_queues_one_job_only_when_work_is_pending(self):
        with patch("frappe.enqueue") as enqueue:
            background.enqueue_pending()
            enqueue.assert_not_called()
            background.add("relink")
            background.enqueue_pending()
        self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
        self.assertTrue(enqueue.call_args.kwargs["deduplicate"])

    def test_a_run_stops_at_its_budget_and_the_next_goes_on(self):
        with patch("trebelge.incoming.read_invoice", side_effect=ValueError("okunamadı")):
            first, second = self._store(), self._store()
        background.add("read_unread")
        unread = sorted([first.name, second.name])

        with patch.object(background, "BUDGET_SECONDS", 0):
            background.run()  # no time: nothing done
        self.assertEqual(background.pending_work(), {"read_unread": ""})

        with patch.object(background, "_clock", side_effect=[0, 0, 99]):
            background.run()  # time for one record
        self.assertEqual(frappe.db.get_value(received.DOCTYPE, unread[0], "status"), "Alındı")
        self.assertIn("read_unread", background.pending_work())

        background.run()
        self.assertEqual(frappe.db.get_value(received.DOCTYPE, unread[1], "status"), "Alındı")
        self.assertEqual(background.pending_work(), {})

    def test_a_failing_record_is_logged_and_skipped(self):
        doc = self._store()
        background.add("reread")
        # Only this record: the site's own received records would use up the run's time.
        only = patch.object(background, "_next_received", side_effect=lambda cursor, **_kw: None if cursor else doc.name)
        with only, patch("trebelge.reread.reread_received", side_effect=ValueError("bozuk")):
            background.run()
        self.assertEqual(background.pending_work(), {})
        self.assertTrue(frappe.db.exists("Error Log", {"method": f"Gelen e-Belge yeniden okunamadı: {doc.name}"}))

    def test_an_unread_despatch_can_get_its_lines_when_read_again(self):
        doc = frappe.get_doc({"doctype": received.DOCTYPE, "status": "Alındı", "document_type": "e-İrsaliye"})
        doc.append("despatch_lines", {"line_id": "1", "item_name": "x", "received_qty": 5})
        before = frappe.get_doc({"doctype": received.DOCTYPE, "status": "Okunamadı", "document_type": "e-İrsaliye"})
        with patch.object(type(doc), "get_doc_before_save", return_value=before), patch(
            "trebelge.earlier_documents.keep_links"
        ):
            doc.validate()  # does not throw
