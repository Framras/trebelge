# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import base64
import os

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase
from lxml import etree

from trebelge import visual

SAMPLE = os.path.join(frappe.get_app_path("trebelge", "gib", "samples"), "TicariFaturaOrnegi.xml")
XSL = b'<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform">{0}</xsl:stylesheet>'


def _with_template(xslt: bytes | None) -> bytes:
    """GİB's sample invoice carrying ``xslt`` as its embedded template (none when None)."""
    root = etree.parse(SAMPLE).getroot()
    for reference in root.findall("cac:AdditionalDocumentReference", visual.NS):
        root.remove(reference)
    if xslt is not None:
        cac, cbc = (f"{{{visual.NS[p]}}}" for p in ("cac", "cbc"))
        reference = etree.SubElement(root, cac + "AdditionalDocumentReference")
        etree.SubElement(reference, cbc + "ID").text = "1"
        etree.SubElement(reference, cbc + "DocumentType").text = "XSLT"
        data = etree.SubElement(etree.SubElement(reference, cac + "Attachment"), cbc + "EmbeddedDocumentBinaryObject")
        data.set("filename", "sablon.xslt")
        data.text = base64.b64encode(xslt).decode()
    return etree.tostring(root)


class TestReceivedVisual(UnitTestCase):
    def test_senders_template_is_used(self):
        own = XSL.replace(b"{0}", b'<xsl:template match="/"><html><body>GONDEREN SABLONU</body></html></xsl:template>')
        self.assertIn("GONDEREN SABLONU", visual.render_received(_with_template(own)))

    def test_without_a_template_gibs_standard_one(self):
        html = visual.render_received(_with_template(None))
        self.assertIn("E-FATURA", html.upper())

    def test_a_template_cannot_read_files(self):
        spy = XSL.replace(
            b"{0}", b'<xsl:template match="/"><html><body><xsl:copy-of select="document(\'/etc/hostname\')"/></body></html></xsl:template>'
        )
        html = visual.render_received(_with_template(spy))
        self.assertIn("standart", html)  # refused, GİB's template used instead, with a note

    def test_receipt_advice_without_template_gets_a_summary(self):
        xml = (
            b'<ReceiptAdvice xmlns="urn:oasis:names:specification:ubl:schema:xsd:ReceiptAdvice-2" '
            b'xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2" '
            b'xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2">'
            b"<cbc:ID>IRY2026000000001</cbc:ID><cac:ReceiptLine><cbc:ID>1</cbc:ID>"
            b'<cbc:ReceivedQuantity unitCode="C62">5</cbc:ReceivedQuantity><cac:Item><cbc:Name>Parca</cbc:Name></cac:Item>'
            b"</cac:ReceiptLine></ReceiptAdvice>"
        )
        html = visual.render_received(xml)
        self.assertIn("IRY2026000000001", html)
        self.assertIn("Parca", html)


class TestFallback(UnitTestCase):
    def test_failing_template_falls_back_to_gib(self):
        root = etree.fromstring(_with_template(None))
        broken = XSL.replace(b"{0}", b'<xsl:template match="/"><xsl:value-of select="nosuchfn()"/></xsl:template>')
        html = visual.render(broken, root)
        self.assertIn("E-FATURA", html.upper())
        self.assertIn("standart", html)


XPATH2_TEMPLATE = b"""<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform">
<xsl:template match="/"><r><xsl:if test="exists(//a)">a</xsl:if><xsl:if test="empty(//b)">b</xsl:if>
<xsl:value-of select="count(//a[not(exists(@q))])"/><xsl:text>exists(x)</xsl:text></r></xsl:template>
</xsl:stylesheet>"""


class TestXPath2Functions(UnitTestCase):
    def test_exists_and_empty_run_as_their_xpath_1_equivalents(self):
        html = visual.transform(XPATH2_TEMPLATE, etree.fromstring(b"<x><a/><a q='1'/></x>"))
        self.assertIn("ab1exists(x)", html)  # text content is left alone

    def test_gibs_standard_invoice_template_compiles_without_xpath_2(self):
        with open(os.path.join(os.path.dirname(visual.__file__), "gib", "xslt", "fatura.xslt"), "rb") as f:
            stylesheet = visual.xpath1(etree.fromstring(f.read(), visual.PARSER))
        expressions = [
            value for element in stylesheet.iter(f"{{{visual.XSL}}}*")
            for name, value in element.attrib.items() if name in visual.XPATH_ATTRIBUTES
        ]
        self.assertFalse([value for value in expressions if visual.XPATH2.search(value)])


# A sender's template with "<!--" right before "@charset": the PDF library (cssutils) raised on it.
CSS_TRAP = XSL.replace(
    b"{0}",
    b'<xsl:output method="html"/><xsl:template match="/"><html><head><style type="text/css">'
    b'<xsl:text disable-output-escaping="yes">&lt;!--@charset "utf-8";p{color:#123456}--&gt;</xsl:text>'
    b"</style></head><body>GONDEREN SABLONU</body></html></xsl:template>",
)


class TestReceivedPdf(UnitTestCase):
    def test_the_senders_design_survives_comment_markers_before_at_rules(self):
        """"<!--@charset" made the PDF library raise (TypeError); spaced, the sender's own template is drawn."""
        from frappe.utils import pdf as frappe_pdf

        drawn = []
        real_get_pdf = frappe_pdf.get_pdf

        def spy(html, *args, **kwargs):
            drawn.append(html)
            return real_get_pdf(html, *args, **kwargs)

        with patch.object(frappe_pdf, "get_pdf", side_effect=spy), patch.object(visual.frappe, "log_error") as log_error:
            content = visual.received_pdf(_with_template(CSS_TRAP))
        self.assertTrue(content.startswith(b"%PDF"))
        self.assertEqual(len(drawn), 1)
        self.assertIn("GONDEREN SABLONU", drawn[0])  # the sender's design, not GİB's
        self.assertIn("<!-- @charset", drawn[0])
        log_error.assert_not_called()

    def test_markers_are_spaced_only_before_at_rules_in_style_blocks(self):
        html = (
            "<html><head><style>-->@charset 'utf-8';<!--@import url(x.css);<!-- @import url(y.css);<!--p{}</style>"
            "<STYLE type='text/css'>-->@namespace x url(y);</STYLE></head><body><!--@kept--></body></html>"
        )
        self.assertEqual(
            visual.css_markers_spaced(html),
            "<html><head><style>--> @charset 'utf-8';<!-- @import url(x.css);<!-- @import url(y.css);<!--p{}</style>"
            "<STYLE type='text/css'>--> @namespace x url(y);</STYLE></head><body><!--@kept--></body></html>",
        )

    def test_a_template_that_cannot_be_a_pdf_falls_back_to_gibs_with_a_note(self):
        """Any other page the PDF library refuses: GİB's standard template, with the reason on the page."""
        from frappe.utils import pdf as frappe_pdf

        drawn = []
        real_get_pdf = frappe_pdf.get_pdf

        def refuses_the_senders(html, *args, **kwargs):
            drawn.append(html)
            if "GONDEREN SABLONU" in html:
                raise TypeError("css")
            return real_get_pdf(html, *args, **kwargs)

        own = XSL.replace(b"{0}", b'<xsl:template match="/"><html><body>GONDEREN SABLONU</body></html></xsl:template>')
        with (
            patch.object(frappe_pdf, "get_pdf", side_effect=refuses_the_senders),
            patch.object(visual.frappe, "log_error") as log_error,
        ):
            content = visual.received_pdf(_with_template(own))
        self.assertTrue(content.startswith(b"%PDF"))
        self.assertEqual(len(drawn), 2)
        self.assertNotIn("GONDEREN SABLONU", drawn[1])  # GİB's standard template
        self.assertIn("standart şablonu kullanıldı", drawn[1])  # the note on the page
        self.assertIn("TypeError", drawn[1])
        log_error.assert_called_once()

    def test_without_an_own_template_the_failure_is_not_hidden(self):
        with patch.object(visual, "pdf", side_effect=OSError("no wkhtmltopdf")), self.assertRaises(OSError):
            visual.received_pdf(_with_template(None))

    def test_a_document_gib_has_no_template_for_is_not_redrawn(self):
        own = XSL.replace(b"{0}", b'<xsl:template match="/"><html><body>YANIT</body></html></xsl:template>')
        root = etree.fromstring(
            b'<ApplicationResponse xmlns="urn:oasis:names:specification:ubl:schema:xsd:ApplicationResponse-2" '
            b'xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2" '
            b'xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2">'
            b"<cbc:ID>R1</cbc:ID></ApplicationResponse>"
        )
        cac, cbc = (f"{{{visual.NS[p]}}}" for p in ("cac", "cbc"))
        reference = etree.SubElement(root, cac + "AdditionalDocumentReference")
        etree.SubElement(reference, cbc + "DocumentType").text = "XSLT"
        data = etree.SubElement(etree.SubElement(reference, cac + "Attachment"), cbc + "EmbeddedDocumentBinaryObject")
        data.text = base64.b64encode(own).decode()
        with patch.object(visual, "pdf", side_effect=TypeError("css")) as draw, self.assertRaises(TypeError):
            visual.received_pdf(etree.tostring(root))
        draw.assert_called_once()
