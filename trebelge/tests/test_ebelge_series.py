# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from trebelge import series
from trebelge.outgoing.invoice_xml import gib_default_xslt
from trebelge.tests.test_outgoing_sales_invoice import SalesInvoiceCase


class TestSeriesHelpers(UnitTestCase):
    ROW = frappe._dict(document_type="e-Fatura", prefix="ABC", start_counter=250, template=None, is_default=1)

    def test_placeholder_uses_prefix_year_and_start_counter(self):
        self.assertEqual(series.placeholder(self.ROW, "2027-01-02"), "ABC2027000000250")

    def test_counter_below_start(self):
        self.assertTrue(series.counter_below_start(self.ROW, "ABC2027000000003"))
        self.assertFalse(series.counter_below_start(self.ROW, "ABC2027000000250"))
        self.assertFalse(series.counter_below_start(self.ROW, None))


class TestLastNumber(UnitTestCase):
    """The integrator's last number is the series' counter (Son e-Belge No)."""

    def test_number_key(self):
        self.assertEqual(series.number_key("ABC2027000000250"), (2027, 250))
        self.assertIsNone(series.number_key("-"))
        self.assertIsNone(series.number_key(None))

    def test_only_a_later_number_is_kept(self):
        from unittest.mock import patch

        rows = [frappe._dict(name="r1", last_number="ABC2027000000250")]
        with patch.object(series.frappe, "get_all", return_value=rows), patch.object(series.frappe.db, "set_value") as set_value:
            series.record_number("Co", "e-Fatura", "ABC2027000000249")
            set_value.assert_not_called()
            series.record_number("Co", "e-Fatura", "ABC2027000000251")
            self.assertEqual(set_value.call_args.args[2]["last_number"], "ABC2027000000251")
            series.record_number("Co", "e-Fatura", "ABC2028000000001")  # a new year is later
            self.assertEqual(set_value.call_args.args[2]["last_number"], "ABC2028000000001")

    def test_next_number_continues_from_the_last_number(self):
        from unittest.mock import patch

        from trebelge import portal

        row = frappe._dict(prefix="ABC", start_counter=1, last_number="ABC2027000000250")
        with patch.object(portal, "_counters", return_value={2027: 12}):
            self.assertEqual(portal.next_number("Co", row, 2027), "ABC2027000000251")
            self.assertEqual(portal.next_number("Co", row, 2028), "ABC2028000000001")
        with patch.object(portal, "_counters", return_value={2027: 300}):
            self.assertEqual(portal.next_number("Co", row, 2027), "ABC2027000000301")


class TestPreviewHasNoNumber(UnitTestCase):
    def test_placeholders_show_as_a_dash(self):
        from trebelge.outgoing.preview import NO_NUMBER, without_number

        xml = (
            b'<Invoice xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">'
            b"<cbc:ID>TSK2027000000001</cbc:ID><cbc:UUID>U</cbc:UUID><cbc:ID>ABC2026000000007</cbc:ID></Invoice>"
        )
        shown = without_number(xml, "TSK2027000000001", None)
        self.assertIn(f"<cbc:ID>{NO_NUMBER}</cbc:ID>".encode(), shown)
        self.assertIn(b"<cbc:ID>ABC2026000000007</cbc:ID>", shown)  # a real number stays


class TestCompanySeries(SalesInvoiceCase):
    def _settings(self, *rows):
        settings = frappe.get_doc(series.SETTINGS, self.company) if frappe.db.exists(series.SETTINGS, self.company) else frappe.new_doc(series.SETTINGS)
        settings.company = self.company
        settings.set("series", [])
        for kind, prefix, default in rows:
            settings.append("series", {"document_type": kind, "prefix": prefix, "is_default": default, "start_counter": 1})
        settings.save()
        return settings

    def _template(self, name: str, kind: str, content: bytes, submit: bool = True):
        file = frappe.get_doc({"doctype": "File", "file_name": "sablon.xslt", "content": content, "is_private": 1}).save()
        template = frappe.get_doc({"doctype": series.TEMPLATE, "document_type": kind, "xslt_file": file.file_url})
        template.name = name
        template.insert()
        return template.submit() if submit else template

    def test_a_series_takes_a_submitted_template_of_its_type(self):
        content = gib_default_xslt("invoice").replace(b"<body", b'<body data-sablon="bizim"', 1)
        settings = self._settings(("e-Arşiv", "FAR", 1))
        draft = self._template("_Test Taslak", "e-Arşiv", content, submit=False)
        other = self._template("_Test e-Fatura", "e-Fatura", content)
        for name in (draft.name, other.name):
            settings.reload()
            settings.series[0].template = name
            with self.subTest(template=name), self.assertRaisesRegex(frappe.ValidationError, "onaylanmış bir e-Arşiv"):
                settings.save()
        draft.submit()
        settings.reload()
        settings.series[0].template = draft.name
        settings.save()
        self.assertEqual(series.series_template(series.get_series(self.company, "e-Arşiv")), content)
        with self.assertRaisesRegex(frappe.ValidationError, "FAR"):
            draft.cancel()  # in use
        other.cancel()

    def test_a_file_becomes_one_template_per_document_type(self):
        content = gib_default_xslt("invoice")
        url = frappe.get_doc({"doctype": "File", "file_name": "eski.xslt", "content": content, "is_private": 1}).save().file_url
        first = series.template_from_file("e-Arşiv", url, "_Test Eski")
        self.assertEqual(series.template_from_file("e-Arşiv", url, "_Test Eski"), first)
        self.assertNotEqual(series.template_from_file("e-Fatura", url, "_Test Eski"), first)
        self.assertIsNone(series.template_from_file("e-Fatura", "/private/files/_test_yok.xslt", "_Test Yok"))

    def test_a_file_that_is_not_a_template_is_refused(self):
        with self.assertRaisesRegex(frappe.ValidationError, "XSLT şablonu değil"):
            self._template("_Test HTML", "e-Fatura", b"<html><body/></html>")

    def test_rules_of_the_table(self):
        with self.assertRaisesRegex(frappe.ValidationError, "3 karakter"):
            self._settings(("e-Fatura", "fi", 1))
        with self.assertRaisesRegex(frappe.ValidationError, "iki kez"):
            self._settings(("e-Fatura", "ABC", 1), ("e-Arşiv", "ABC", 1))
        with self.assertRaisesRegex(frappe.ValidationError, "yalnız bir varsayılan"):
            self._settings(("e-Fatura", "ABC", 1), ("e-Fatura", "FIB", 1))
        settings = self._settings(("e-Fatura", "abc", 0), ("e-Fatura", "FIB", 0))
        self.assertEqual([(r.prefix, r.is_default) for r in settings.series], [("ABC", 1), ("FIB", 0)])

    def test_document_gets_the_default_of_its_kind_or_a_valid_choice(self):
        self._settings(("e-Fatura", "ABC", 1), ("e-Arşiv", "FAR", 1), ("e-Arşiv", "FAS", 0), ("e-İrsaliye", "FIR", 1))
        si = self._invoice()  # the test customer is not an e-Fatura user: e-Arşiv
        self.assertEqual(si.ebelge_series, "FAR")
        self.assertEqual(series.document_series(si).prefix, "FAR")
        si.ebelge_series = "FAS"
        si.save()
        self.assertEqual(series.document_series(si).prefix, "FAS")
        si.ebelge_series = "YOK"  # no series of the company
        with self.assertRaisesRegex(frappe.ValidationError, "tanımlı değil"):
            si.save()
        self.assertEqual(
            [o["value"] for o in series.get_series_options("Sales Invoice", self.company)], ["ABC", "FAR", "FAS"]
        )

    def test_a_saved_draft_keeps_its_series_when_items_come_from_a_delivery_note(self):
        """Get Items From → Delivery Note brought the e-İrsaliye series into a saved invoice, which was then refused."""
        self._settings(("e-Fatura", "ABC", 1), ("e-Arşiv", "FAR", 1), ("e-Arşiv", "FAS", 0), ("e-İrsaliye", "FIR", 1))
        si = self._invoice()
        draft = frappe.copy_doc(si)
        for row in (draft, *draft.get_all_children()):
            row.docstatus = 0  # in tests copy_doc keeps it
        draft.ebelge_series = "FIR"  # a new document: the default
        draft.insert()
        self.assertEqual((draft.docstatus, draft.ebelge_series), (0, "FAR"))
        draft.ebelge_series = "FAS"
        draft.save()
        draft.ebelge_series = "FIR"  # a saved one: the series it had
        draft.save()
        self.assertEqual(draft.ebelge_series, "FAS")
        draft.db_set("ebelge_series", "FIR")  # saved wrong before: the default
        draft.reload()
        draft.save()
        self.assertEqual(draft.ebelge_series, "FAR")

    def test_a_submitted_invoice_is_refused_a_series_of_another_kind(self):
        self._settings(("e-Arşiv", "FAR", 1), ("e-İrsaliye", "FIR", 1))
        si = self._invoice()
        self.assertEqual(si.docstatus, 1)
        si.ebelge_series = "FIR"
        with self.assertRaisesRegex(frappe.ValidationError, "tanımlı değil"):
            si.save()

    def test_the_series_is_not_copied_between_documents(self):
        """The field has the same name on every document, so a mapping would carry another kind's series."""
        from frappe.model.mapper import get_mapped_doc

        for doctype in series.ALLOWED:
            with self.subTest(doctype=doctype):
                self.assertTrue(frappe.get_meta(doctype).get_field(series.FIELD).no_copy)
        self._settings(("e-Arşiv", "FAR", 1), ("e-İrsaliye", "FIR", 1))
        si = self._invoice()
        target = frappe.new_doc("Delivery Note")
        target.ebelge_series = "FIR"
        get_mapped_doc("Sales Invoice", si.name, {"Sales Invoice": {"doctype": "Delivery Note"}}, target)
        self.assertEqual((target.customer, target.ebelge_series), (si.customer, "FIR"))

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
        self.assertIn('text-align:center">ÖNİZLEME</div>', html)  # the company's message (default), centred
        frappe.db.set_value(series.SETTINGS, {"company": si.company}, "preview_banner", "TASLAK – GÖNDERİLMEDİ")
        self.assertIn('text-align:center">TASLAK – GÖNDERİLMEDİ</div>', series.render_html(si))
        frappe.db.set_value(series.SETTINGS, {"company": si.company}, "preview_banner", None)
        self.assertNotIn("text-align:center", series.render_html(si))  # empty: no banner
        frappe.db.set_value(series.SETTINGS, {"company": si.company}, "preview_banner", "ÖNİZLEME")  # the class rolls back only at its end
        self.assertNotIn(f"FAR{str(si.posting_date)[:4]}000000001", html)  # no number before the integrator gives one
        self.assertIn('Fatura No:</span></td><td align="left">-</td>', html)  # shown as "-"
        self.assertEqual(frappe.db.count("UBL TR Invoice"), before)  # nothing kept
        series.preview_pdf("Sales Invoice", si.name)
        self.assertEqual(frappe.local.response.type, "pdf")
        self.assertTrue(frappe.local.response.filecontent.startswith(b"%PDF"))

    def test_pdf_preview_shows_why_it_cannot_be_made(self):
        self._settings()
        series.preview_pdf("Sales Invoice", self._invoice().name)
        self.assertEqual(frappe.local.response.type, "page")
        self.assertIn("serisi tanımlı değil", frappe.local.message)

    def test_preview_with_a_failing_template_uses_gibs(self):
        broken = (
            b'<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform">'
            b'<xsl:template match="/"><xsl:value-of select="nosuchfn()"/></xsl:template></xsl:stylesheet>'
        )
        settings = self._settings(("e-Arşiv", "FAR", 1))
        settings.series[0].template = self._template("_Test Bozuk", "e-Arşiv", broken).name
        settings.save()
        html = series.render_html(self._invoice())
        self.assertIn("standart", html)
        self.assertIn("ÖNİZLEME", html)


class TestPreviewBannerPatch(IntegrationTestCase):
    def test_settings_without_a_message_get_the_fields_default_and_others_keep_theirs(self):
        from trebelge.patches.v16 import preview_banner_default

        names = frappe.get_all(series.SETTINGS, pluck="name")
        if not names:
            self.skipTest("no company e-Belge settings on the site")
        frappe.db.set_value(series.SETTINGS, names[0], "preview_banner", None)
        if len(names) > 1:
            frappe.db.set_value(series.SETTINGS, names[1], "preview_banner", "BİZİM")
        preview_banner_default.execute()
        self.assertEqual(frappe.db.get_value(series.SETTINGS, names[0], "preview_banner"), "ÖNİZLEME")
        if len(names) > 1:
            self.assertEqual(frappe.db.get_value(series.SETTINGS, names[1], "preview_banner"), "BİZİM")
