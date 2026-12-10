# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from datetime import datetime
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import answers

RECEIVED = datetime(2026, 12, 1, 10, 0)


def _record(**values) -> frappe._dict:
    base = {
        "name": "ETTN-1",
        "document_type": "e-Fatura",
        "profile_id": "TICARIFATURA",
        "status": "Alındı",
        "answer": None,
        "received_on": RECEIVED,
        "invoice_number": "ABC2026000000001",
        "booking_decision_on": None,
    }
    return frappe._dict({**base, **values})


class TestDeadline(UnitTestCase):
    """8 days for a commercial invoice, 7 for an e-İrsaliye, from the moment it reached the mailbox."""

    def test_commercial_invoice_eight_days(self):
        self.assertEqual(answers.deadline(_record()), datetime(2026, 12, 9, 10, 0))

    def test_despatch_seven_days(self):
        self.assertEqual(answers.deadline(_record(document_type="e-İrsaliye", profile_id="TEMELIRSALIYE")), datetime(2026, 12, 8, 10, 0))

    def test_not_answered(self):
        for record in (_record(profile_id="TEMELFATURA"), _record(document_type="İrsaliye Yanıtı"), _record(received_on=None)):
            self.assertIsNone(answers.deadline(record))
        self.assertIsNone(answers.answer_state(_record(profile_id="TEMELFATURA")))

    def test_states(self):
        self.assertEqual(answers.answer_state(_record(), datetime(2026, 12, 9, 9, 59)), answers.WAITING)
        self.assertEqual(answers.answer_state(_record(), datetime(2026, 12, 9, 10, 1)), answers.EXPIRED)
        self.assertEqual(answers.answer_state(_record(status="Kabul Edildi"), datetime(2026, 12, 20)), answers.ANSWERED)
        self.assertEqual(answers.answer_state(_record(status="Yanıt Kuyrukta")), answers.ANSWERED)

    def test_late_answer_refused(self):
        with patch.object(answers, "now_datetime", return_value=datetime(2026, 12, 9, 10, 1)):
            self.assertRaises(frappe.ValidationError, answers.refuse_late, _record())
        with patch.object(answers, "now_datetime", return_value=datetime(2026, 12, 8, 9, 0)):
            answers.refuse_late(_record(document_type="e-İrsaliye", profile_id="TEMELIRSALIYE"))
        with patch.object(answers, "now_datetime", return_value=datetime(2026, 12, 8, 10, 1)):
            self.assertRaises(frappe.ValidationError, answers.refuse_late, _record(document_type="e-İrsaliye"))


class TestBookingDecision(UnitTestCase):
    """Booking a commercial invoice that is not accepted is asked, never decided by trebelge."""

    def setUp(self):
        clock = patch.object(answers, "now_datetime", return_value=datetime(2026, 12, 2))  # within the 8 days
        clock.start()
        self.addCleanup(clock.stop)

    def test_needs_decision(self):
        self.assertTrue(answers.needs_decision(_record()))
        self.assertTrue(answers.needs_decision(_record(status="Reddedildi", answer="RED")))
        self.assertFalse(answers.needs_decision(_record(status="Kabul Edildi", answer="KABUL")))
        self.assertFalse(answers.needs_decision(_record(status="Yanıt Kuyrukta", answer="KABUL")))
        self.assertFalse(answers.needs_decision(_record(profile_id="TEMELFATURA")))
        self.assertFalse(answers.needs_decision(_record(booking_decision_on=datetime(2026, 12, 2))))
        self.assertFalse(answers.needs_decision(None))

    def test_past_deadline_unanswered_counts_as_accepted(self):
        late = datetime(2026, 12, 9, 10, 1)
        self.assertFalse(answers.needs_decision(_record(), late))  # TTK 21/2: nothing to decide
        self.assertTrue(answers.deemed_accepted(_record(), late))
        self.assertTrue(answers.needs_decision(_record(status="Reddedildi", answer="RED"), late))  # RED stays asked
        self.assertFalse(answers.deemed_accepted(_record(status="Reddedildi", answer="RED"), late))

    def test_situation_states_the_facts(self):
        with patch.object(answers, "now_datetime", return_value=datetime(2026, 12, 2)):
            self.assertIn("henüz yanıt verilmedi", answers.situation(_record()))
            self.assertIn("RED", answers.situation(_record(status="Reddedildi", answer="RED")))
        with patch.object(answers, "now_datetime", return_value=datetime(2026, 12, 10)):
            self.assertIn("21/2", answers.situation(_record()))

    def test_submit_asks_until_decided(self):
        pi = frappe._dict(name="PI-1")
        with patch.object(answers, "record_for_purchase_invoice", return_value=_record()):
            self.assertRaises(frappe.ValidationError, answers.before_submit, pi)
        with patch.object(answers, "record_for_purchase_invoice", return_value=_record(booking_decision_on=datetime(2026, 12, 2))):
            answers.before_submit(pi)
        with patch.object(answers, "record_for_purchase_invoice", return_value=None):
            answers.before_submit(pi)

    def test_decision_kept_and_commented(self):
        record = _record(add_comment=MagicMock(), check_permission=MagicMock())
        invoice = MagicMock()
        docs = {"TR GIB Gelen e-Belge": record, "Purchase Invoice": invoice}
        get_doc = frappe.get_doc
        with (
            patch("frappe.has_permission", return_value=True),
            patch("frappe.get_doc", side_effect=lambda doctype, *args, **kwargs: docs.get(doctype) or get_doc(doctype, *args, **kwargs)),
            patch("frappe.db.set_value") as set_value,
            patch.object(answers, "now_datetime", return_value=datetime(2026, 12, 2)),
        ):
            answers.record_decision("ETTN-1", "PI-1")
        kept = set_value.call_args.args[2]
        self.assertEqual(kept["booking_decision_by"], frappe.session.user)
        self.assertEqual(kept["booking_decision_on"], datetime(2026, 12, 2))
        self.assertIn("henüz yanıt verilmedi", kept["booking_decision_note"])
        for doc in (record, invoice):
            comment = doc.add_comment.call_args.args
            self.assertEqual(comment[0], "Info")
            self.assertIn("Kayıt kararı", comment[1])
