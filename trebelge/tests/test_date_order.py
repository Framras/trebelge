# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The save warning for an invoice dated before the last e-Belge sent in its series (trebelge.date_order)."""

from unittest.mock import patch

import frappe
from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import make_debit_note

from trebelge import date_order, scenarios
from trebelge.tests.test_outgoing_purchase_return import PurchaseReturnCase

SERIES = frappe._dict(document_type="e-Fatura", prefix="TSO")
# A year of its own: the class rolls back, and the site has no e-Belge of it.
JANUARY, NOVEMBER, DECEMBER = "2001-01-12", "2001-11-30", "2001-12-17"


class TestDateOrder(PurchaseReturnCase):
    def setUp(self):
        super().setUp()
        frappe.db.delete(date_order.RECORD, {"invoice_number": ["like", "TSO%"]})
        for target, value in (("trebelge.submit_check.is_sent_here", True), ("trebelge.series.document_series", SERIES)):
            patcher = patch(target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _sent(self, date: str, number: str, status: str = "Tamamlandı", **values) -> None:
        doctype = values.pop("doctype", "Sales Invoice")
        source = frappe.get_doc({"doctype": doctype, "name": frappe.generate_hash(length=12), "company": self.company, "posting_date": date})
        source.db_insert()
        frappe.get_doc(
            {
                "doctype": date_order.RECORD,
                "name": frappe.generate_hash(length=12),
                "company": self.company,
                "document_type": "e-Fatura",
                "status": status,
                "invoice_number": number,
                frappe.scrub(doctype): source.name,
                **values,
            }
        ).db_insert()

    def _hint(self, date: str, doctype: str = "Sales Invoice") -> str | None:
        return date_order.hint(frappe._dict(doctype=doctype, company=self.company, posting_date=date))

    def test_older_than_the_last_one_sent(self):
        self._sent(NOVEMBER, "TSO2001000000001")
        self._sent(DECEMBER, "TSO2001000000002", doctype="Purchase Invoice")
        for doctype in ("Sales Invoice", "Purchase Invoice"):
            message = self._hint(JANUARY, doctype)
            for part in ("TSO2001000000002", frappe.utils.formatdate(JANUARY), frappe.utils.formatdate(DECEMBER)):
                self.assertIn(part, message)
        self.assertIsNone(self._hint(DECEMBER))  # the same day is in order
        self.assertIsNone(self._hint("2001-12-18"))

    def test_only_what_was_sent_in_the_same_series_type_and_year(self):
        self._sent(DECEMBER, "TSO2001000000003", status="Hata")
        self._sent(DECEMBER, "TSO2001000000004", document_type="e-Arşiv")
        self._sent(DECEMBER, "TSX2001000000005")
        self._sent("2002-01-02", "TSO2002000000001")
        self.assertIsNone(self._hint(JANUARY))

    def test_nothing_for_a_document_trebelge_does_not_send(self):
        self._sent(DECEMBER, "TSO2001000000006")
        with patch("trebelge.submit_check.is_sent_here", return_value=False):
            self.assertIsNone(self._hint(JANUARY))
        self.assertIsNone(self._hint(JANUARY, "Sales Order"))

    def _saved(self, doc, date: str) -> str:
        """What the save of ``doc`` with ``date`` warns; it is saved in any case."""
        doc.update({"set_posting_time": 1, "posting_date": date, "due_date": date, "payment_schedule": []})
        with patch.object(scenarios.frappe, "msgprint") as msgprint:
            doc.save()
        self.assertTrue(frappe.db.exists(doc.doctype, doc.name))
        return " ".join(str(call.args[0]) for call in msgprint.call_args_list if call.args)

    def test_saving_a_purchase_return_and_a_sales_invoice_warns(self):
        today = frappe.utils.getdate()
        yesterday = frappe.utils.add_days(today, -1)
        if yesterday.year != today.year:
            self.skipTest("1 January: yesterday's numbers are of another year")
        number = f"TSO{today.year}000000009"
        self._sent(today, number)
        template = self._template("_Test eBelge Alış KDV %20", (self.input_vat, 20))
        with patch("trebelge.submit_check.is_sent_here", return_value=False):  # these are submitted, not sent
            returned = self._purchase(template, self.input_vat)
            returned.cancel()  # so that the goods can be returned again
            sale = frappe.copy_doc(self._invoice())
        sale.docstatus = 0  # in tests copy_doc keeps the submitted state
        frappe.db.set_value("Purchase Invoice", returned.return_against, "posting_date", yesterday)
        for doc in (make_debit_note(returned.return_against), sale):
            with self.subTest(doc.doctype):
                self.assertIn(number, self._saved(doc, yesterday))
                self.assertNotIn(number, self._saved(doc, today))

    def test_not_for_a_purchase_invoice_that_is_not_a_return(self):
        with patch.object(date_order, "hint") as hint:
            scenarios.warn_return(frappe._dict(doctype="Purchase Invoice", docstatus=0, is_return=0))
        hint.assert_not_called()
