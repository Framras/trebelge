# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import base64
import os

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
