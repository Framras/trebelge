# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import frappe
from frappe.tests import UnitTestCase

from trebelge.amended_number import bare
from trebelge.portal import NUMBER_FIELD
from trebelge.sending import RECORD
from trebelge.tests.test_outgoing_sales_invoice import YEAR, SalesInvoiceCase

NUMBER = f"TNO{YEAR}000000767"


class TestBareNumber(UnitTestCase):
    def test_only_an_ending_after_an_ebelge_number_goes(self):
        for written, number in {
            f"{NUMBER}-0": NUMBER, f"{NUMBER}-1": NUMBER, f" {NUMBER}-2": NUMBER, f"{NUMBER}-1-1": NUMBER, f" {NUMBER}": NUMBER, NUMBER: NUMBER,
            "A-1": "A-1", "2026-15": "2026-15", None: "", "": "",
        }.items():
            with self.subTest(written=written):
                self.assertEqual(bare(written), number)


class TestAmendedNumber(SalesInvoiceCase):
    def setUp(self):
        super().setUp()
        if not frappe.get_meta("Sales Invoice").has_field(NUMBER_FIELD):
            self.skipTest("Fatura No is trtaxoffices' field")
        frappe.db.set_value("Sales Invoice", {NUMBER_FIELD: ["like", f"{NUMBER}%"]}, NUMBER_FIELD, None)

    def _cancelled(self, number=NUMBER, **values):
        si = self._invoice(**values)
        si.db_set(NUMBER_FIELD, number)
        si.reload()
        si.cancel()
        return si

    def _amend(self, si, number=None):
        """As the form's Amend: every value is copied, the number too."""
        new = frappe.copy_doc(si)
        new.update({"amended_from": si.name, NUMBER_FIELD: number or si.get(NUMBER_FIELD), "docstatus": 0})
        return new.insert()

    def _number(self, si):
        return frappe.db.get_value("Sales Invoice", si.name, NUMBER_FIELD)

    def _comments(self, si) -> str:
        return " ".join(
            frappe.get_all("Comment", {"reference_doctype": "Sales Invoice", "reference_name": si.name, "comment_type": "Info"}, pluck="content")
        )

    def test_the_number_goes_to_the_amended_invoice(self):
        old = self._cancelled()
        new = self._amend(old)
        self.assertEqual((self._number(old), self._number(new)), (f"{NUMBER}-0", NUMBER))
        self.assertIn(NUMBER, self._comments(old))
        self.assertIn(new.name, self._comments(old))
        new.submit()
        self.assertEqual(self._number(new), NUMBER)

    def test_an_ending_written_by_hand_goes(self):
        old = self._cancelled()
        self.assertEqual(self._number(self._amend(old, f"{NUMBER}-1")), NUMBER)
        self.assertEqual(self._number(old), f"{NUMBER}-0")

    def test_every_cancelled_one_keeps_its_own_ending(self):
        first = self._cancelled()
        second = self._amend(first)
        second.submit()
        second.cancel()
        third = self._amend(second)
        self.assertEqual([self._number(si) for si in (first, second, third)], [f"{NUMBER}-0", f"{NUMBER}-1", NUMBER])
        third.delete()  # the draft: its number goes back to the one it was amended from
        self.assertEqual([self._number(si) for si in (first, second)], [f"{NUMBER}-0", NUMBER])

    def test_an_ending_another_invoice_holds_is_passed_over(self):
        self._cancelled(f"{NUMBER}-0")
        old = self._cancelled()
        self.assertEqual(self._number(self._amend(old)), NUMBER)
        self.assertEqual(self._number(old), f"{NUMBER}-1")

    def test_amended_twice_with_endings_from_before(self):
        first = self._cancelled()
        second = self._cancelled(f"{NUMBER}-1")
        second.db_set("amended_from", first.name)
        third = self._amend(second)
        self.assertEqual([self._number(si) for si in (first, second, third)], [f"{NUMBER}-0", f"{NUMBER}-1", NUMBER])

    def test_a_corrected_number_leaves_the_old_one(self):
        old = self._cancelled()
        other = f"TNO{YEAR}000000768"
        self.assertEqual(self._number(self._amend(old, other)), other)
        self.assertEqual(self._number(old), NUMBER)

    def test_the_number_of_a_sent_ebelge_stays(self):
        old = self._cancelled()
        frappe.get_doc(
            {
                "doctype": RECORD, "ettn": frappe.generate_hash(length=32).upper(), "sales_invoice": old.name, "company": old.company,
                "customer": old.customer, "integrator": "deneme", "document_type": "e-Fatura", "status": "Reddedildi", "invoice_number": NUMBER,
            }
        ).insert(ignore_permissions=True)
        new = self._amend(old, f"{NUMBER}-1")
        self.assertEqual((self._number(old), self._number(new)), (NUMBER, None))

    def test_a_deleted_amendment_gives_it_back(self):
        old = self._cancelled()
        new = self._amend(old)
        new.delete()
        self.assertEqual(self._number(old), NUMBER)
        # and it can be amended again
        self.assertEqual(self._number(self._amend(old)), NUMBER)

    def test_a_number_that_was_not_taken_is_not_written_back(self):
        old = self._cancelled(None)
        new = self._amend(old)
        new.db_set(NUMBER_FIELD, NUMBER)
        new.delete()
        self.assertIsNone(self._number(old))
