# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""trebelge.rejections: which changes cancel the ERPNext document of a rejected e-Belge, and the
e-Belge group in the Connections of the documents. Nothing is written (mocks)."""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from trebelge import connections, rejections


def _record(changed=True, **values):
    doc = frappe._dict(values)
    doc.has_value_changed = lambda field: changed
    return doc


class TestOutward(unittest.TestCase):
    def test_only_a_commercial_invoice_turning_rejected(self):
        with patch.object(rejections, "_cancel_source") as cancel:
            rejections.sent_changed(_record(document_type="e-Fatura", profile_id="TICARIFATURA", status="Reddedildi"))
            self.assertEqual(cancel.call_count, 1)
            for doc in (
                _record(document_type="e-Fatura", profile_id="IHRACAT", status="Reddedildi"),  # GTB, not the buyer
                _record(document_type="e-Fatura", profile_id="TICARIFATURA", status="Tamamlandı"),
                _record(False, document_type="e-Fatura", profile_id="TICARIFATURA", status="Reddedildi"),  # a later save
                _record(document_type="Uygulama Yanıtı", profile_id="TICARIFATURA", status="Reddedildi"),  # our own answer
            ):
                rejections.sent_changed(doc)
            self.assertEqual(cancel.call_count, 1)

    def test_despatch_only_when_red_arrives(self):
        with patch.object(rejections, "_cancel_source") as cancel, patch.object(frappe, "get_doc", return_value=frappe._dict(invoice_number="X")):
            rejections.sent_despatch_answered("R", "Kısmi Kabul", None)
            rejections.sent_despatch_answered("R", "Red", "Red")  # read again: known already
            self.assertEqual(cancel.call_count, 0)
            rejections.sent_despatch_answered("R", "Red", "Tam Kabul")
            self.assertEqual(cancel.call_count, 1)

    def test_rejected_sent_lets_cancel_through(self):
        self.assertTrue(rejections.rejected_sent(frappe._dict(status="Reddedildi")))
        self.assertTrue(rejections.rejected_sent(frappe._dict(status="Tamamlandı", receipt_result="Red")))
        self.assertFalse(rejections.rejected_sent(frappe._dict(status="Tamamlandı", receipt_result="Kısmi Kabul")))


class TestInward(unittest.TestCase):
    def test_waiting_for_answer(self):
        with patch("trebelge.answers.answer_state", return_value="Yanıt Bekliyor"):
            self.assertTrue(rejections.waiting_for_answer(frappe._dict(status="Alındı")))
        with patch("trebelge.answers.answer_state", return_value="Süre Doldu"):
            self.assertFalse(rejections.waiting_for_answer(frappe._dict(status="Alındı")))
            self.assertTrue(rejections.waiting_for_answer(frappe._dict(status="Yanıt Kuyrukta")))  # not sent yet
        with patch("trebelge.answers.answer_state", return_value="Yanıtlandı"):
            self.assertFalse(rejections.waiting_for_answer(frappe._dict(status="Kabul Edildi")))

    def test_only_our_rejection_cancels(self):
        with patch.object(rejections, "cancel") as cancel, patch.object(frappe.db, "exists", return_value=True):
            rejections.received_changed(_record(document_type="e-Fatura", status="Kabul Edildi", purchase_invoice="PI"))
            rejections.received_changed(_record(False, document_type="e-Fatura", status="Reddedildi", purchase_invoice="PI"))
            self.assertEqual(cancel.call_count, 0)
            rejections.received_changed(_record(document_type="e-Fatura", status="Reddedildi", purchase_invoice="PI"))
            self.assertEqual(cancel.call_args[0][:2], ("Purchase Invoice", "PI"))
            cancel.reset_mock()
            line = {"received_qty": 0}
            rejections.received_changed(_record(document_type="e-İrsaliye", status="Yanıtlandı", purchase_receipt="PR", despatch_lines=[line]))
            self.assertEqual(cancel.call_args[0][:2], ("Purchase Receipt", "PR"))
            cancel.reset_mock()
            line = {"received_qty": 2, "rejected_qty": 1}  # Kısmi Kabul: kept
            rejections.received_changed(_record(document_type="e-İrsaliye", status="Yanıtlandı", purchase_receipt="PR", despatch_lines=[line]))
            self.assertEqual(cancel.call_count, 0)


class TestConnections(unittest.TestCase):
    def test_records_found_through_the_documents_field(self):
        data = connections.purchase_receipt_dashboard({"fieldname": "purchase_receipt_no", "transactions": []})
        self.assertEqual(data["non_standard_fieldnames"]["TR GIB Gelen e-Belge"], "purchase_receipt")
        data = connections.sales_invoice_dashboard({"fieldname": "sales_invoice", "transactions": []})
        self.assertNotIn("non_standard_fieldnames", data)
        self.assertEqual(data["transactions"][0]["items"], ["TR GIB Giden e-Belge", "TR GIB Gelen e-Belge"])


class TestOpenOnes(unittest.TestCase):
    def test_hooks_close_before_the_links_are_cleared(self):
        from trebelge import hooks

        for doctype in rejections.DOCUMENTS:
            events = hooks.doc_events[doctype]
            self.assertEqual(events["on_trash"][0], "trebelge.rejections.resolve")  # before received.on_trash
            self.assertIn("trebelge.rejections.resolve", events["on_cancel"])
            self.assertIn("trebelge.rejections.onload", events["onload"])
            self.assertIn("public/js/ebelge_rejection.js", hooks.doctype_js[doctype])
        self.assertIn("trebelge.rejections.remind", hooks.scheduler_events["daily"])

    def test_every_outcome_is_kept_on_the_record(self):
        record = frappe._dict(doctype="TR GIB Giden e-Belge", name="R", add_comment=MagicMock())
        doc = MagicMock(docstatus=0)
        with patch.object(frappe, "get_doc", return_value=doc), patch.object(frappe.db, "set_value") as set_value, patch.object(rejections, "_alert"):
            self.assertFalse(rejections.cancel("Sales Invoice", "SI", record, "neden"))
            self.assertEqual(set_value.call_args.args[2]["rejection_action"], "Taslak")
            doc.docstatus = 1
            doc.cancel.side_effect = frappe.LinkExistsError("Ödeme bağlı")
            with patch.object(frappe.db, "savepoint"), patch.object(frappe.db, "rollback"), patch.object(frappe, "log_error"):
                self.assertFalse(rejections.cancel("Sales Invoice", "SI", record, "neden"))
            self.assertEqual(set_value.call_args.args[2]["rejection_action"], "İptal Edilemedi")
            self.assertIn("Ödeme bağlı", set_value.call_args.args[2]["rejection_note"])
            doc.cancel.side_effect = None
            with patch.object(frappe.db, "savepoint"):
                self.assertTrue(rejections.cancel("Sales Invoice", "SI", record, "neden"))
            self.assertEqual(set_value.call_args.args[2], {"rejection_action": "İptal Edildi", "rejection_note": None})
