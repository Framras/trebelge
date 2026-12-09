# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Giden e-Belge Durumu: ERPNext documents that go out as e-Belge beside their sending records."""

import uuid as uuidlib

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from trebelge.trebelge.report.giden_e_belge_durumu.giden_e_belge_durumu import RECORD, execute


class TestSentStatusReport(IntegrationTestCase):
	def setUp(self):
		self.company = frappe.get_all("Company", pluck="name", limit=1)[0]
		self.customer = frappe.get_all("Customer", pluck="name", limit=1)[0]

	def _invoice(self, days_ago=0, docstatus=1, **values):
		doc = frappe.get_doc({
			"doctype": "Sales Invoice", "name": f"_T-{uuidlib.uuid4().hex[:10]}", "company": self.company,
			"customer": self.customer, "docstatus": docstatus, "currency": "TRY", "grand_total": 1180,
			"posting_date": add_days(today(), -days_ago), "is_opening": "No", **values,
		})
		doc.db_insert()
		return doc

	def _record(self, invoice, status, **values):
		doc = frappe.get_doc({
			"doctype": RECORD, "name": f"_T-{uuidlib.uuid4().hex[:10]}", "company": self.company,
			"sales_invoice": invoice, "status": status, "document_type": "e-Fatura", **values,
		})
		doc.db_insert()
		return doc

	def _row(self, name, **filters):
		_columns, data, _m, _c, summary = execute({"company": self.company, "erp_doctype": "Sales Invoice", "only_open": 0, **filters})
		self.assertTrue(summary)
		rows = [row for row in data if row["erp_name"] == name]
		return rows[0] if rows else None

	def test_an_unsent_invoice_is_a_warning_then_an_error_after_seven_days(self):
		fresh, old = self._invoice(days_ago=1), self._invoice(days_ago=9)
		self.assertEqual(self._row(fresh.name)["severity"], "Uyarı")
		row = self._row(old.name)
		self.assertEqual((row["severity"], row["ebelge_status"]), ("Hata", None))
		self.assertIn("gönderilmedi (9 gündür; yasal süre 7 gün)", row["findings"])

	def test_the_newest_sending_record_decides(self):
		invoice = self._invoice()
		self._record(invoice.name, "Hata", error="şema hatası", creation=add_days(today(), -1))
		self._record(invoice.name, "Tamamlandı", invoice_number="ABC2026000000001")
		row = self._row(invoice.name)
		self.assertEqual((row["ebelge_status"], row["invoice_number"]), ("Tamamlandı", "ABC2026000000001"))
		self.assertEqual(row["severity"], "Bilgi")
		self.assertIn("2 gönderim denemesi", row["findings"])

	def test_failed_and_rejected_sends_say_what_to_do(self):
		failed, rejected = self._invoice(), self._invoice()
		self._record(failed.name, "Hata", error="şema hatası")
		self._record(rejected.name, "Reddedildi", status_description="fiyat yanlış")
		self.assertIn("Gönderim hata verdi: şema hatası", self._row(failed.name)["findings"])
		self.assertIn("Alıcı reddetti (fiyat yanlış)", self._row(rejected.name)["findings"])

	def test_cancelled_in_erpnext_but_sent_is_an_error(self):
		invoice = self._invoice(docstatus=2)
		self._record(invoice.name, "Tamamlandı")
		row = self._row(invoice.name)
		self.assertEqual((row["severity"], row["doc_state"]), ("Hata", "İptal"))

	def test_sent_another_way_needs_nothing(self):
		invoice = self._invoice(days_ago=30, ebelge_ettn=str(uuidlib.uuid4()))
		row = self._row(invoice.name)
		self.assertEqual((row["severity"], row["ebelge_status"]), ("", "Başka Yoldan Gönderildi"))

	def test_closed_and_opening_invoices_are_left_out_unless_asked(self):
		closed, opening = self._invoice(days_ago=30, ebelge_closed=1), self._invoice(days_ago=30, is_opening="Yes")
		self.assertIsNone(self._row(closed.name))
		self.assertIsNone(self._row(opening.name))
		self.assertTrue(self._row(closed.name, include_closed=1))

	def test_the_record_of_a_deleted_document_is_listed(self):
		record = self._record("_T-gone-" + uuidlib.uuid4().hex[:6], "Tamamlandı")
		row = self._row(record.sales_invoice)
		self.assertEqual((row["severity"], row["doc_state"], row["record"]), ("Hata", "Yok", record.name))

	def test_only_open_hides_finished_documents(self):
		done = self._invoice()
		self._record(done.name, "Tamamlandı")
		self.assertIsNone(self._row(done.name, only_open=1))
