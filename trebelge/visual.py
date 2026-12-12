# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Visual (HTML / PDF) of UBL-TR documents: outgoing previews and received documents.

A received document is shown with the sender's own template, embedded in it as an
AdditionalDocumentReference of DocumentType XSLT, as GİB requires; GİB's standard template is
used when there is none or it cannot be applied. A template comes from outside, so it runs with
every file and network access denied.
"""

from __future__ import annotations

import base64
import re

import frappe
from frappe import _
from lxml import etree

NS = {
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}
# No document(), no xsl:result-document, no network: a template may only transform the XML.
ACCESS = etree.XSLTAccessControl.DENY_ALL
PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=True)
GIB_KIND = {"Invoice": "invoice", "DespatchAdvice": "despatch"}


XSL = "http://www.w3.org/1999/XSL/Transform"
# Attributes of XSL elements that hold XPath expressions.
XPATH_ATTRIBUTES = ("test", "select", "match", "use", "count", "from", "value")
# XPath 2.0 functions with an exact XPath 1.0 equivalent on node sets. lxml (libxslt) runs XSLT 1.0
# only, and GİB's own fatura.xslt calls exists() on IHRACKAYITLI 702 invoices.
XPATH2 = re.compile(r"(?<![\w:.-])(exists|empty)\s*\(")
XPATH1 = {"exists": "boolean(", "empty": "not("}


def xpath1(stylesheet):
    """``stylesheet`` (parsed) with exists() / empty() in its XPath expressions as boolean() / not()."""
    for element in stylesheet.iter(f"{{{XSL}}}*"):
        for attribute in XPATH_ATTRIBUTES:
            value = element.get(attribute)
            if value and XPATH2.search(value):
                element.set(attribute, XPATH2.sub(lambda m: XPATH1[m.group(1)], value))
    return stylesheet


def transform(xslt: bytes, root) -> str:
    """Apply ``xslt`` to the parsed document ``root`` with all file and network access denied."""
    stylesheet = etree.XSLT(xpath1(etree.fromstring(xslt, PARSER)), access_control=ACCESS)
    return str(stylesheet(root))


def render(xslt: bytes | None, root, kind: str | None = None) -> str:
    """HTML of the parsed document ``root`` with ``xslt``; when that is missing or fails, GİB's
    standard template for the document (with a note saying so), and a plain summary for a document
    GİB has no template for. Used for every visual: previews, received documents, attachments."""
    from trebelge.outgoing.invoice_xml import gib_default_xslt

    kind = kind or etree.QName(root).localname
    note = None
    if xslt:
        try:
            return transform(xslt, root)
        except (etree.XSLTParseError, etree.XSLTApplyError, etree.XMLSyntaxError) as e:
            note = _("Şablon uygulanamadı ({0}); GİB'in standart şablonu kullanıldı.").format(e)
    html = transform(gib_default_xslt(GIB_KIND[kind]), root) if kind in GIB_KIND else summary(root)
    return _with_note(html, note) if note else html


def embedded_xslt(root) -> bytes | None:
    """The sender's template embedded in a UBL document, or None."""
    for reference in root.findall("cac:AdditionalDocumentReference", NS):
        kind = (reference.findtext("cbc:DocumentType", namespaces=NS) or "").strip().upper()
        data = reference.find("cac:Attachment/cbc:EmbeddedDocumentBinaryObject", NS)
        name = (data.get("filename") or "").lower() if data is not None else ""
        if data is not None and data.text and (kind == "XSLT" or name.endswith(".xslt")):
            try:
                return base64.b64decode("".join(data.text.split()))
            except ValueError:
                return None
    return None


def render_received(xml: bytes) -> str:
    """HTML of a received e-document: the sender's embedded template, else GİB's standard one."""
    root = etree.fromstring(xml, PARSER)
    return render(embedded_xslt(root), root)


def received_pdf(xml: bytes) -> bytes:
    """PDF of an e-document drawn with its own template (``render_received``). When that HTML cannot
    be made a PDF (e.g. CSS the PDF library cannot read), GİB's standard template is drawn instead,
    with a note saying so on the page, and the failure goes to the Error Log."""
    root = etree.fromstring(xml, PARSER)
    xslt = embedded_xslt(root)
    html = render(xslt, root)
    try:
        return pdf(html)
    except Exception as e:
        if not xslt or etree.QName(root).localname not in GIB_KIND:
            raise  # nothing else to draw it with
        number = root.findtext("cbc:ID", namespaces=NS) or root.findtext("cbc:UUID", namespaces=NS) or ""
        frappe.log_error(title=_("e-Belge şablonu PDF'e dönüştürülemedi: {0}").format(number))
        note = _(
            "Belgenin kendi şablonu PDF'e dönüştürülemedi ({0}); GİB'in standart şablonu kullanıldı. Ayrıntı Hata Günlüğünde."
        ).format(f"{type(e).__name__}: {e}")
        return pdf(_with_note(render(None, root), note))


def summary(root) -> str:
    """A plain view of a document without a template (ReceiptAdvice, ApplicationResponse): header and lines."""
    esc = frappe.utils.escape_html
    head = [
        (_("Belge"), etree.QName(root).localname),
        (_("Numara"), root.findtext("cbc:ID", namespaces=NS)),
        (_("ETTN"), root.findtext("cbc:UUID", namespaces=NS)),
        (_("Tarih"), root.findtext("cbc:IssueDate", namespaces=NS)),
        (_("İrsaliye"), root.findtext("cac:DespatchDocumentReference/cbc:ID", namespaces=NS)),
    ]
    if etree.QName(root).localname == "ApplicationResponse":
        response = "cac:DocumentResponse/cac:Response/"
        head[-1:] = [
            (_("Yanıt"), root.findtext(f"{response}cbc:ResponseCode", namespaces=NS)),
            (_("Açıklama"), " ".join(e.text or "" for e in root.findall(f"{response}cbc:Description", NS))),
            (_("Yanıtlanan Belge"), root.findtext("cac:DocumentResponse/cac:DocumentReference/cbc:ID", namespaces=NS)),
            (_("Gönderen"), root.findtext("cac:SenderParty/cac:PartyIdentification/cbc:ID", namespaces=NS)),
            (_("Alıcı"), root.findtext("cac:ReceiverParty/cac:PartyIdentification/cbc:ID", namespaces=NS)),
        ]
    rows = "".join(f"<tr><th>{esc(k)}</th><td>{esc(v or '')}</td></tr>" for k, v in head)
    lines = ""
    for line in root.findall("cac:ReceiptLine", NS):
        values = [
            line.findtext("cbc:ID", namespaces=NS),
            line.findtext("cac:Item/cbc:Name", namespaces=NS),
            line.findtext("cbc:ReceivedQuantity", namespaces=NS),
            line.findtext("cbc:ShortQuantity", namespaces=NS),
            line.findtext("cbc:RejectedQuantity", namespaces=NS),
            line.findtext("cbc:OversupplyQuantity", namespaces=NS),
            line.findtext("cbc:RejectReason", namespaces=NS),
        ]
        lines += "<tr>" + "".join(f"<td>{esc(v or '')}</td>" for v in values) + "</tr>"
    labels = [_("Satır"), _("Mal"), _("Teslim Alınan"), _("Eksik"), _("Reddedilen"), _("Fazla"), _("Red Gerekçesi")]
    header = "".join(f"<th>{esc(label)}</th>" for label in labels)
    return (
        '<html><body style="font-family:sans-serif;font-size:12px">'
        f'<table border="1" cellpadding="4" style="border-collapse:collapse">{rows}</table><br>'
        f'<table border="1" cellpadding="4" style="border-collapse:collapse"><tr>{header}</tr>{lines}</table>'
        "</body></html>"
    )


def _with_note(html: str, note: str) -> str:
    banner = (
        '<div style="border:1px solid #c80;color:#c80;font:12px sans-serif;padding:4px;margin:4px 0">'
        f"{frappe.utils.escape_html(note)}</div>"
    )
    lower = html.lower()
    at = lower.find("<body")
    if at == -1:
        return banner + html
    end = lower.find(">", at) + 1
    return html[:end] + banner + html[end:]


STYLE_BLOCK = re.compile(r"(<style\b[^>]*>)(.*?)(</style\s*>)", re.I | re.S)
# "<!--" or "-->" right before an at-rule: the PDF library's CSS parser (cssutils 2.11.1) raises a
# TypeError on "<!--@import", "<!--@charset", "<!--@namespace". CSS ignores both the marker and
# whitespace, so a space between them changes nothing in the design.
CSS_MARKER = re.compile(r"(<!--|-->)(?=@)")


def css_markers_spaced(html: str) -> str:
    """``html`` with a space between an HTML comment marker and an at-rule in its style blocks."""
    return STYLE_BLOCK.sub(lambda m: m.group(1) + CSS_MARKER.sub(r"\1 ", m.group(2)) + m.group(3), html)


def pdf(html: str) -> bytes:
    """A4 PDF; GİB's templates are wider than A4 portrait, so they are shrunk to the page."""
    from frappe.utils.pdf import get_pdf

    return get_pdf(css_markers_spaced(html), options={"page-size": "A4"}, smart_shrinking=True)
