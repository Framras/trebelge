# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.utils import add_days, getdate
from lxml import etree

from trebelge import direct, earsiv_report
from trebelge.tests import test_direct

E = f"{{{earsiv_report.EARSIV}}}"


class TestEArşivRaporu(test_direct.EArşivCase):
    def _issued(self):
        si = self._invoice()
        si.submit()
        record, _mail = self._issue(si)
        self.assertEqual(record.status, direct.ISSUED, record.error)
        return si, record

    def test_past_days_are_reported_once_against_gibs_schema(self):
        si, record = self._issued()
        earsiv_report.prepare_reports()  # the invoice's day is not over yet
        self.assertFalse(frappe.db.get_value(direct.RECORD, record.name, "earsiv_report"))

        with patch("trebelge.earsiv_report.nowdate", return_value=str(add_days(si.posting_date, 1))):
            earsiv_report.prepare_reports()
            earsiv_report.prepare_reports()  # reported once
        name = frappe.db.get_value(direct.RECORD, record.name, "earsiv_report")
        report = frappe.get_doc(earsiv_report.REPORT, name)
        reported = frappe.get_all(direct.RECORD, filters={"earsiv_report": name}, pluck="invoice_number")
        self.assertEqual(
            (report.company, getdate(report.report_date), report.invoice_count, report.status),
            (self.company, getdate(si.posting_date), len(reported), "Hazırlandı"),
        )
        self.assertEqual(frappe.db.count(earsiv_report.REPORT, {"company": self.company}), 1)

        file = frappe.get_doc("File", {"attached_to_doctype": earsiv_report.REPORT, "attached_to_name": name})
        xml = file.get_content()
        xml = xml.encode() if isinstance(xml, str) else xml
        self.assertEqual(earsiv_report.validate(xml), [])
        root = etree.fromstring(xml)
        self.assertEqual(root.findtext(f"{E}baslik/{E}raporNo"), report.report_id)
        self.assertEqual(root.findtext(f"{E}baslik/{E}mukellef/{E}vkn"), frappe.db.get_value("Company", self.company, "tax_id"))
        self.assertEqual(sorted(e.findtext(f"{E}faturaNo") for e in root.findall(f"{E}fatura")), sorted(reported))
        [entry] = [e for e in root.findall(f"{E}fatura") if e.findtext(f"{E}faturaNo") == record.invoice_number]
        signed = direct._kept(record, f"{record.invoice_number}.xml")
        self.assertEqual(entry.findtext(f"{E}faturaNo"), record.invoice_number)
        self.assertEqual(entry.findtext(f"{E}faturaUUID"), record.ettn)
        self.assertEqual(entry.findtext(f"{E}ozetDeger"), __import__("hashlib").sha256(signed).hexdigest())
        self.assertEqual(entry.findtext(f"{E}odenecekTutar"), f"{si.rounded_total or si.grand_total:.2f}")

    def test_invoice_url_serves_the_signed_xml_to_its_key_only(self):
        _si, record = self._issued()
        url = earsiv_report.invoice_url(record.ettn)
        self.assertLessEqual(len(url), 255)
        key = url.rsplit("key=", 1)[1]
        response = earsiv_report.invoice(record.ettn, key)
        self.assertEqual((response.status_code, response.data), (200, direct._kept(record, f"{record.invoice_number}.xml")))
        self.assertEqual(earsiv_report.invoice(record.ettn, "0" * 32).status_code, 404)
        self.assertEqual(earsiv_report.invoice("x", key).status_code, 404)

    def test_gibs_schematron_runs(self):
        empty = earsiv_report.build(self.company, "229ABF7D-16EF-498A-8FCE-0CAC221459CC", getdate(), [])
        self.assertTrue(any("faturaIptal" in problem for problem in earsiv_report.validate(empty)))
