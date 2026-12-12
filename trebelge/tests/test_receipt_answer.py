"""U-J: the customer's İrsaliye Yanıtı shown on the Delivery Note / Stock Entry it answers."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import received

REAL_GET_ALL = frappe.get_all


class TestReceiptAnswer(UnitTestCase):
    def run_answer(self, sent, lines):
        calls = []

        def get_all(doctype, *args, **kwargs):
            if doctype == received.SENT:
                calls.append(kwargs["filters"])
                return sent
            if doctype == "TR GIB Gelen e-Belge Yanit Satiri":
                calls.append(kwargs["filters"])
                return lines
            return REAL_GET_ALL(doctype, *args, **kwargs)

        with (
            patch.object(received.frappe, "get_all", side_effect=get_all),
            patch.object(received.frappe, "get_doc", return_value=MagicMock()),
        ):
            return received.receipt_answer("Delivery Note", "DN-1"), calls

    def test_lines_of_the_newest_answer(self):
        line = frappe._dict(line_id="1", item_name="Kalem", received_qty=2, rejected_qty=1, reject_reason="Kırık")
        found, calls = self.run_answer([frappe._dict(name="S-1", receipt="R-1", receipt_result="Kısmi Kabul")], [line])
        self.assertEqual(found, {"receipt": "R-1", "result": "Kısmi Kabul", "lines": [line]})
        self.assertEqual(calls[0]["delivery_note"], "DN-1")
        self.assertEqual(calls[1]["parent"], "R-1")

    def test_no_answer_yet(self):
        self.assertIsNone(self.run_answer([], [])[0])

    def test_only_despatch_documents(self):
        with self.assertRaises(frappe.ValidationError):
            received.receipt_answer("Sales Invoice", "SI-1")
