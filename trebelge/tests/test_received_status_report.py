# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Gelen e-Belge Durumu: received e-Belge beside their ERPNext documents, with what to do."""

import uuid as uuidlib
from unittest.mock import patch

import frappe

from trebelge import received
from trebelge.tests.test_received import ReceivedCase
from trebelge.trebelge.report.gelen_e_belge_durumu.gelen_e_belge_durumu import execute


class TestReceivedStatusReport(ReceivedCase):
    def _rows(self, record: str, **filters) -> list[dict]:
        _columns, data, _message, _chart, summary = execute({"company": self.company, "only_open": 0, **filters})
        self.assertTrue(summary)
        return [row for row in data if row["record"] == record]

    def _invoice(self, docstatus=1, **values):
        doc = frappe.get_doc(
            {
                "doctype": "Purchase Invoice",
                "name": f"_T-{uuidlib.uuid4().hex[:10]}",
                "company": self.company,
                "supplier": self.supplier,
                "docstatus": docstatus,
                "currency": "TRY",
                "grand_total": 29755.47,
                **values,
            }
        )
        doc.db_insert()
        return doc

    def setUp(self):
        super().setUp()
        self.supplier = frappe.get_all("Supplier", pluck="name", limit=1)[0]

    def test_an_unknown_sender_and_no_erpnext_document_say_what_to_do(self):
        doc = self._store()

        (row,) = self._rows(doc.name)

        self.assertEqual(row["severity"], "Hata")
        self.assertIn("hiçbir tedarikçide yok", row["findings"])
        self.assertIn("ERPNext belgesi yok", row["findings"])
        self.assertEqual((row["erp_name"], row["status"], row["line_count"]), (None, "Alındı", len(doc.lines)))

    def test_an_unreadable_record_shows_why(self):
        with patch("trebelge.incoming.read_invoice", side_effect=ValueError("bozuk etiket")):
            doc = self._store()

        (row,) = self._rows(doc.name, status="Okunamadı")

        self.assertEqual(row["severity"], "Hata")
        self.assertIn("Belge okunamadı: bozuk etiket", row["findings"])

    def test_beside_its_erpnext_document_differences_are_shown(self):
        doc = self._store()
        frappe.db.set_value("Supplier", self.supplier, "tax_id", " 0000000001 ")  # not the sender's
        cancelled = self._invoice(docstatus=2, bill_no=doc.invoice_number)
        amended = self._invoice(docstatus=0, amended_from=cancelled.name, grand_total=100)
        frappe.db.set_value(received.DOCTYPE, doc.name, {"supplier": self.supplier, "purchase_invoice": cancelled.name})

        (row,) = self._rows(doc.name)

        self.assertEqual((row["erp_doctype"], row["erp_name"], row["erp_state"]), ("Purchase Invoice", cancelled.name, "İptal"))
        self.assertIn(f"düzeltilmiş belge {amended.name} bağlanmalı", row["findings"])
        self.assertIn("vergi numarası (0000000001)", row["findings"])

        frappe.db.set_value(received.DOCTYPE, doc.name, "purchase_invoice", amended.name)
        (row,) = self._rows(doc.name)
        self.assertEqual(row["erp_state"], "Taslak")
        self.assertIn("ERPNext tutar 100.0, e-Belgede 29755.47", row["findings"])
        self.assertEqual(row["difference"], round(100 - 29755.47, 2))

    def test_a_deleted_erpnext_document_is_an_error(self):
        doc = self._store()
        frappe.db.set_value(received.DOCTYPE, doc.name, {"supplier": self.supplier, "purchase_invoice": "_T-silinmis"})

        (row,) = self._rows(doc.name)

        self.assertEqual(row["severity"], "Hata")
        self.assertIn("artık yok (silinmiş)", row["findings"])
        self.assertEqual(row["erp_state"], "Yok")

    def test_only_open_and_severity_filters(self):
        doc = self._store()
        self.assertTrue(self._rows(doc.name, only_open=1, severity="Hata"))
        frappe.db.set_value("Supplier", self.supplier, "tax_id", doc.sender_vkn)
        clean = self._invoice(bill_no=doc.invoice_number)
        frappe.db.set_value(received.DOCTYPE, doc.name, {"supplier": self.supplier, "purchase_invoice": clean.name})
        frappe.db.set_value("TR GIB Gelen e-Belge Satiri", {"parent": doc.name}, "item_code", frappe.get_all("Item", pluck="name", limit=1)[0])
        frappe.db.set_value("TR GIB Gelen e-Belge Satiri", {"parent": doc.name}, "item_tax_template", None)
        self.assertFalse(self._rows(doc.name, only_open=1, severity="Uyarı"))
