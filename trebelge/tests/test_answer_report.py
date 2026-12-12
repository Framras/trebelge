# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import frappe
from frappe.tests import UnitTestCase
from frappe.utils import add_days, now_datetime

from trebelge.trebelge.report.giden_yanit_durumu import giden_yanit_durumu as report


def _record(state="Yanıt Bekliyor", days=3, error=None):
    return frappe._dict(answer_state=state, answer_deadline=add_days(now_datetime(), days), answer_error=error)


class TestAnswerResult(UnitTestCase):
    def test_results(self):
        cases = (
            (_record(), None, "Bekliyor"),
            (_record(days=-1), None, "Süre Doldu"),
            (_record(state="Süre Doldu", days=-1), None, "Süre Doldu"),
            (_record(error="bağlantı"), None, "Hata"),
            (_record(state="Yanıtlandı"), frappe._dict(status="Gönderildi"), "Gönderildi"),
            (_record(state="Yanıtlandı"), frappe._dict(status="Kuyrukta"), "Kuyrukta"),
            (_record(state="Yanıtlandı"), frappe._dict(status="Hata"), "Hata"),
            (_record(state="Yanıtlandı"), None, "Gönderildi"),
        )
        for record, answer, expected in cases:
            with self.subTest(expected=expected, state=record.answer_state):
                self.assertEqual(report.result(record, answer), expected)

    def test_columns_and_summary(self):
        rows = [{"answer": "KABUL", "result": "Gönderildi"}, {"answer": "RED", "result": "Hata"}, {"answer": None, "result": "Bekliyor"}]
        summary = {s["label"]: s["value"] for s in report._summary(rows)}
        self.assertEqual(summary["KABUL gönderildi"], 1)
        self.assertEqual(summary["RED gönderildi"], 0)
        self.assertEqual((summary["Hata"], summary["Bekliyor"]), (1, 1))
        self.assertEqual(report._columns()[0]["fieldname"], "result")
