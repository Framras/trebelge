# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import frappe
from frappe.tests import UnitTestCase

from trebelge import series
from trebelge.tests.test_outgoing_sales_invoice import SalesInvoiceCase


class TestSeriesHelpers(UnitTestCase):
    ROW = frappe._dict(document_type="e-Fatura", prefix="FIA", start_counter=250, xslt=None, is_default=1)

    def test_placeholder_uses_prefix_year_and_start_counter(self):
        self.assertEqual(series.placeholder(self.ROW, "2027-01-02"), "FIA2027000000250")

    def test_counter_below_start(self):
        self.assertTrue(series.counter_below_start(self.ROW, "FIA2027000000003"))
        self.assertFalse(series.counter_below_start(self.ROW, "FIA2027000000250"))
        self.assertFalse(series.counter_below_start(self.ROW, None))


class TestCompanySeries(SalesInvoiceCase):
    def _settings(self, *rows):
        settings = frappe.get_doc(series.SETTINGS, self.company) if frappe.db.exists(series.SETTINGS, self.company) else frappe.new_doc(series.SETTINGS)
        settings.company = self.company
        settings.set("series", [])
        for kind, prefix, default in rows:
            settings.append("series", {"document_type": kind, "prefix": prefix, "is_default": default, "start_counter": 1})
        settings.save()
        return settings

    def test_rules_of_the_table(self):
        with self.assertRaisesRegex(frappe.ValidationError, "3 karakter"):
            self._settings(("e-Fatura", "fi", 1))
        with self.assertRaisesRegex(frappe.ValidationError, "iki kez"):
            self._settings(("e-Fatura", "FIA", 1), ("e-Arşiv", "FIA", 1))
        with self.assertRaisesRegex(frappe.ValidationError, "yalnız bir varsayılan"):
            self._settings(("e-Fatura", "FIA", 1), ("e-Fatura", "FIB", 1))
        settings = self._settings(("e-Fatura", "fia", 0), ("e-Fatura", "FIB", 0))
        self.assertEqual([(r.prefix, r.is_default) for r in settings.series], [("FIA", 1), ("FIB", 0)])

    def test_document_gets_the_default_of_its_kind_or_a_valid_choice(self):
        self._settings(("e-Fatura", "FIA", 1), ("e-Arşiv", "FAR", 1), ("e-Arşiv", "FAS", 0), ("e-İrsaliye", "FIR", 1))
        si = self._invoice()  # the test customer is not an e-Fatura user: e-Arşiv
        self.assertEqual(si.ebelge_series, "FAR")
        self.assertEqual(series.document_series(si).prefix, "FAR")
        si.ebelge_series = "FAS"
        si.save()
        self.assertEqual(series.document_series(si).prefix, "FAS")
        si.ebelge_series = "FIR"  # an e-İrsaliye series on an invoice
        with self.assertRaisesRegex(frappe.ValidationError, "tanımlı değil"):
            si.save()
        self.assertEqual(
            [o["value"] for o in series.get_series_options("Sales Invoice", self.company)], ["FIA", "FAR", "FAS"]
        )

    def test_without_series_nothing_is_refused(self):
        self._settings()
        si = self._invoice()
        self.assertFalse(si.ebelge_series)
        with self.assertRaisesRegex(frappe.ValidationError, "serisi tanımlı değil"):
            series.document_series(si)

    def test_xml_preview_reports_the_series_problem_the_pdf_preview_stops_at(self):
        from trebelge.outgoing.preview import preview_sales_invoice_xml

        self._settings()
        si = self._invoice()
        with self.assertRaises(frappe.ValidationError) as pdf:
            series.render_html(si)
        frappe.clear_messages()
        result = preview_sales_invoice_xml(si.name)
        self.assertEqual(result["series_problem"], str(pdf.exception))
        self.assertIn("<cbc:ID>", result["xml"])  # the XML is still shown
        self.assertEqual(frappe.get_message_log(), [])
        self._settings(("e-Arşiv", "FAR", 1))
        self.assertIsNone(preview_sales_invoice_xml(si.name)["series_problem"])

    def test_pdf_preview(self):
        self._settings(("e-Arşiv", "FAR", 1))
        si = self._invoice()
        before = frappe.db.count("UBL TR Invoice")
        html = series.render_html(si)
        self.assertIn("ÖNİZLEME", html)
        self.assertIn(f"FAR{str(si.posting_date)[:4]}000000001", html)
        self.assertEqual(frappe.db.count("UBL TR Invoice"), before)  # nothing kept
        series.preview_pdf("Sales Invoice", si.name)
        self.assertEqual(frappe.local.response.type, "pdf")
        self.assertTrue(frappe.local.response.filecontent.startswith(b"%PDF"))

    def test_preview_with_a_failing_template_uses_gibs(self):
        broken = (
            b'<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform">'
            b'<xsl:template match="/"><xsl:value-of select="nosuchfn()"/></xsl:template></xsl:stylesheet>'
        )
        url = frappe.get_doc({"doctype": "File", "file_name": "broken.xslt", "content": broken, "is_private": 1}).save().file_url
        settings = self._settings(("e-Arşiv", "FAR", 1))
        settings.series[0].xslt = url
        settings.save()
        html = series.render_html(self._invoice())
        self.assertIn("standart", html)
        self.assertIn("ÖNİZLEME", html)
