# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from datetime import datetime
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import answer_check, answers
from trebelge.integrators import Integrator, ReceivedAnswer

RECEIVED = datetime(2026, 12, 1, 10, 0)


class Record(frappe._dict):
    """A received record in memory, with what answer_check calls on it."""

    def __init__(self, **values):
        base = {
            "name": "ETTN-1",
            "doctype": "TR GIB Gelen e-Belge",
            "document_type": "e-Fatura",
            "profile_id": "TICARIFATURA",
            "status": "Alındı",
            "answer": None,
            "received_on": RECEIVED,
            "invoice_number": "ABC2026000000001",
            "answer_state": "Yanıt Bekliyor",
            "company": "C",
            "integrator": "x",
            "uuid": "INV-ETTN",
        }
        super().__init__({**base, **values})
        self.save = MagicMock()
        self.add_comment = MagicMock()

    def db_set(self, field, value, **kwargs):
        self[field] = value


class Knows(Integrator):
    """An integrator that can tell the answer (``found``: what it says)."""

    found = None

    def received_answer(self, document_type, ettn):
        return self.found


def _clock(when):
    return patch.multiple(answer_check, now_datetime=MagicMock(return_value=when)), patch.object(
        answers, "now_datetime", return_value=when
    )


class TestAnswerCheck(UnitTestCase):
    def _check(self, record, found, when):
        Knows.found = found
        a, b = _clock(when)
        with a, b, patch("trebelge.integrators.integrator_by_id", return_value=Knows("C")):
            found = answer_check.ask(record)
            return answer_check.applied(record, found) if found else answer_check.unanswered(record)

    def test_answer_given_in_the_portal_is_written(self):
        record = Record()
        message = self._check(record, ReceivedAnswer("KABUL", "Alindi", datetime(2026, 12, 3, 9, 0)), datetime(2026, 12, 4))
        self.assertEqual((record.status, record.answer, record.answer_description), ("Kabul Edildi", "KABUL", "Alindi"))
        self.assertEqual(record.answered_on, datetime(2026, 12, 3, 9, 0))
        self.assertIn("KABUL", message)
        record.save.assert_called_once()
        record.add_comment.assert_called_once()

    def test_within_the_deadline_the_time_left(self):
        record = Record()
        message = self._check(record, None, datetime(2026, 12, 4, 10, 0))
        self.assertIn("henüz yanıt verilmemiş", message)
        self.assertIn("5 gün", message)  # 9 Dec 10:00 - 4 Dec 10:00
        self.assertEqual(record.status, "Alındı")

    def test_past_the_deadline_counts_as_accepted(self):
        record = Record()
        message = self._check(record, None, datetime(2026, 12, 10))
        self.assertIn("21/2", message)
        self.assertEqual(record.answer_state, answers.EXPIRED)
        self.assertEqual(record.status, "Alındı")  # nothing is answered on the user's behalf

    def test_despatch_answer(self):
        record = Record(document_type="e-İrsaliye", profile_id="TEMELIRSALIYE")
        self._check(record, ReceivedAnswer("KABUL", ettn="R-ETTN", number="IRY2026000000001"), datetime(2026, 12, 2))
        self.assertEqual((record.status, record.receipt_uuid, record.receipt_number), ("Yanıtlandı", "R-ETTN", "IRY2026000000001"))

    def test_integrator_that_cannot_tell(self):
        with patch("trebelge.integrators.integrator_by_id", return_value=Integrator("C")):
            self.assertRaises(frappe.ValidationError, answer_check.ask, Record())

    def test_waiting(self):
        self.assertTrue(answer_check.waiting(Record()))
        self.assertTrue(answer_check.waiting(Record(status="Okunamadı")))
        self.assertFalse(answer_check.waiting(Record(status="Kabul Edildi")))
        self.assertFalse(answer_check.waiting(Record(profile_id="TEMELFATURA")))
        self.assertTrue(answer_check.waiting(Record(document_type="e-İrsaliye", profile_id="TEMELIRSALIYE")))
        self.assertFalse(answer_check.waiting(Record(document_type="e-İrsaliye", status="Yanıtlandı")))
