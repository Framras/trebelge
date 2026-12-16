# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from __future__ import annotations

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import hooks, submit_check
from trebelge.gib_validation import Finding

CHECK = "trebelge.submit_check.check"


def document(doctype: str = "Sales Invoice", **values) -> frappe._dict:
    return frappe._dict(doctype=doctype, name="TEST-1", company="Test", posting_date="2026-12-15", **values)


class TestSubmitCheck(UnitTestCase):
    def submit(self, doc, findings=(), build=None, sent_here: bool | Exception = True) -> MagicMock:
        """Run the check with these GİB findings; returns the mocked warning."""
        with (
            patch.object(submit_check.frappe, "db", new_callable=MagicMock) as self.db,
            patch.object(submit_check, "is_sent_here", side_effect=[sent_here]),
            patch.object(submit_check, "_unsigned_xml", side_effect=build, return_value=(b"<x/>", "TICARIFATURA")),
            patch("trebelge.outgoing.invoice_xml.validate_unsigned", return_value=(list(findings), [])) as self.validate,
            patch.object(submit_check.frappe, "log_error") as self.log_error,
            patch.object(submit_check.frappe, "msgprint") as warning,
        ):
            submit_check.check(doc)
        return warning

    def test_a_finding_refuses_the_submit_with_gibs_message(self) -> None:
        with self.assertRaisesRegex(frappe.ValidationError, "Geçersiz cbc:IssueDate"):
            self.submit(document(), [Finding("/Invoice", "Geçersiz cbc:IssueDate")])

    def test_a_valid_document_is_submitted_and_nothing_is_kept(self) -> None:
        self.submit(document()).assert_not_called()
        self.validate.assert_called_once()
        self.db.rollback.assert_called_once_with(save_point=submit_check.SAVEPOINT)

    def test_a_document_not_sent_here_is_not_checked(self) -> None:
        self.submit(document(), [Finding("/", "hata")], sent_here=False).assert_not_called()
        self.validate.assert_not_called()

    def test_an_xml_that_cannot_be_built_refuses_the_submit(self) -> None:
        with self.assertRaisesRegex(frappe.ValidationError, "eksik alan: County"):
            self.submit(document(), build=frappe.ValidationError("adresinde eksik alan: County"))

    def test_an_error_while_building_refuses_the_submit(self) -> None:
        with self.assertRaisesRegex(frappe.ValidationError, "oluşturulamadı.*KeyError"):
            self.submit(document(), build=KeyError("x"))
        self.log_error.assert_called_once()
        self.assertTrue(self.log_error.call_args.kwargs["defer_insert"])  # the refused submit is rolled back

    def test_a_fault_in_finding_out_whether_it_is_sent_does_not_stop_the_submit(self) -> None:
        self.submit(document(), sent_here=KeyError("x")).assert_called_once()
        self.log_error.assert_called_once()

    def sent_here(self, doc, sends: bool = True, received: bool = False) -> bool:
        with (
            patch("trebelge.sending.sends", return_value=sends),
            patch("trebelge.direct.sends_directly", return_value=False),
            patch("trebelge.series.document_type", return_value="e-Fatura"),
            patch.object(submit_check.frappe, "db", new_callable=MagicMock) as db,
        ):
            db.exists.return_value = received
            db.get_value.return_value = None
            return submit_check.is_sent_here(doc)

    def test_which_documents_are_checked(self) -> None:
        for doc, expected in (
            (document(), True),
            (document(is_return=1), True),
            (document(ebelge_closed=1), False),
            (document(is_opening="Yes"), False),
            (document("Purchase Invoice"), False),
            (document("Purchase Invoice", is_return=1), True),
            (document("Delivery Note"), True),
            (document("Delivery Note", is_return=1), False),
            (document("Stock Entry"), False),
            (document("Stock Entry", vehicle_no="35ABC123"), True),
            (document("Stock Entry", driver="DRV-1"), True),
        ):
            with self.subTest(doc=doc):
                self.assertEqual(self.sent_here(doc), expected)
        self.assertFalse(self.sent_here(document(), sends=False))
        self.assertFalse(self.sent_here(document(is_return=1), received=True))  # the customer's own return invoice

    def test_hooked_on_submit(self) -> None:
        for doctype in ("Sales Invoice", "Purchase Invoice", "Delivery Note", "Stock Entry"):
            events = hooks.doc_events[doctype]["on_submit"]
            self.assertIn(CHECK, [events] if isinstance(events, str) else events)
