# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The delivery notes of an invoice its buyer rejected (trebelge.rejected_delivery, user 17 December 2026):
cancelled when no e-Belge is bound to them; a sent one only by a System Manager by hand (a ToDo tells)."""

import uuid

import frappe
from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice

from trebelge import rejected_delivery, rejections
from trebelge.tests.test_outgoing_delivery_note import DeliveryNoteCase
from trebelge.trebelge.report.reddedilen_faturalarin_irsaliyeleri import reddedilen_faturalarin_irsaliyeleri as report


class TestRejectedDelivery(DeliveryNoteCase):
    def _invoice_of(self, dn, qty: float | None = None):
        si = make_sales_invoice(dn.name)
        for row in si.items:
            row.income_account = self.income
            if qty is not None:
                row.qty = qty
        si.insert()
        si.submit()
        return si

    def _rejected(self, si):
        """The invoice's sending record, rejected by its buyer."""
        record = frappe.get_doc(
            {
                "doctype": rejections.SENT,
                "sales_invoice": si.name,
                "company": si.company,
                "customer": si.customer,
                "integrator": "deneme",
                "document_type": "e-Fatura",
                "profile_id": rejections.COMMERCIAL,
                "status": rejections.REJECTED,
                "invoice_number": "DGR2026000000099",
                "ettn": str(uuid.uuid4()).upper(),
                "checked_at": frappe.utils.now_datetime(),
            }
        )
        record.name = record.ettn
        record.db_insert()
        return record

    def _reject(self, si):
        record = self._rejected(si)
        self.assertTrue(rejections.cancel("Sales Invoice", si.name, record, "Alıcı e-Belgeyi reddetti (test)."))
        return record

    def _state(self, dn) -> int:
        return frappe.db.get_value("Delivery Note", dn.name, "docstatus")

    def test_a_delivery_note_without_an_ebelge_is_cancelled_with_its_invoice(self):
        dn = self._delivery_note()
        si = self._invoice_of(dn)
        self._reject(si)
        self.assertEqual(frappe.db.get_value("Sales Invoice", si.name, "docstatus"), 2)
        self.assertEqual(self._state(dn), 2)

    def test_a_sent_delivery_note_is_left_to_the_system_manager(self):
        dn = self._delivery_note()
        si = self._invoice_of(dn)
        frappe.db.set_value("Delivery Note", dn.name, "ebelge_ettn", str(uuid.uuid4()).upper())
        self._reject(si)

        self.assertEqual(self._state(dn), 1)
        todos = frappe.get_all(
            "ToDo", filters={"reference_type": "Delivery Note", "reference_name": dn.name, "status": "Open"}, pluck="description"
        )
        self.assertTrue(todos and all(rejected_delivery.TODO_MARK in t for t in todos))
        [row] = [r for r in report.data(frappe._dict()) if r["delivery_note"] == dn.name]
        self.assertEqual(row["state"], rejected_delivery.WITH_ADMIN)

        # The System Manager cancels it by hand: the ToDo closes.
        frappe.get_doc("Delivery Note", dn.name).cancel()
        self.assertFalse(
            frappe.db.exists("ToDo", {"reference_type": "Delivery Note", "reference_name": dn.name, "status": "Open"})
        )

    def test_a_delivery_note_billed_by_another_invoice_stays(self):
        dn = self._delivery_note()
        first = self._invoice_of(dn, qty=1)
        second = self._invoice_of(dn)
        self.assertEqual(rejected_delivery.billed_elsewhere(dn.name, first.name), [second.name])
        self._reject(first)
        self.assertEqual(self._state(dn), 1)
        [row] = [r for r in report.data(frappe._dict()) if r["delivery_note"] == dn.name]
        self.assertEqual(row["state"], rejected_delivery.BILLED_ELSEWHERE)

    def test_an_invoice_made_from_a_delivery_note_takes_its_own_series(self):
        """The delivery note's e-İrsaliye series is not refused on the invoice made from it."""
        from trebelge import series

        dn = self._delivery_note()
        self.assertTrue(dn.ebelge_series)
        si = self._invoice_of(dn)
        kinds = {row.prefix: row.document_type for row in series.company_series(si.company)}
        self.assertNotEqual(si.ebelge_series, dn.ebelge_series)
        if si.ebelge_series:
            self.assertIn(kinds[si.ebelge_series], series.ALLOWED["Sales Invoice"])

    def test_the_system_manager_cancels_a_sent_delivery_note_by_hand(self):
        from trebelge import sent_cancel

        dn = self._delivery_note()
        record = frappe.get_doc(
            {
                "doctype": rejections.SENT,
                "delivery_note": dn.name,
                "company": dn.company,
                "customer": dn.customer,
                "integrator": "deneme",
                "document_type": "e-İrsaliye",
                "status": "Gönderildi",
                "invoice_number": "IRS2026000000099",
                "ettn": str(uuid.uuid4()).upper(),
            }
        )
        record.name = record.ettn
        record.db_insert()

        self.assertRaises(frappe.ValidationError, frappe.get_doc("Delivery Note", dn.name).cancel)
        self.assertEqual(self._state(dn), 1)
        self.assertEqual(sent_cancel.find_sent("Delivery Note", dn.name).name, record.name)

        sent_cancel.cancel_sent("Delivery Note", dn.name)
        self.assertEqual(self._state(dn), 2)
        self.assertEqual(frappe.db.get_value(rejections.SENT, record.name, "status"), "Gönderildi")
