# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""A UBL-TR document as a tree, for "Ağaç Görünümü" on the e-Belge records (public/js/ebelge_tree.js).

Read from the XML attached to the record each time it is asked for; nothing is stored.

Prefixes are the standard ones of each namespace (``PREFIXES``), not the sender's: a sender may
write ``q1:ID`` for ``cbc:ID``, and the same element must look the same in every document.
"""

import frappe
from frappe import _
from lxml import etree

from trebelge.ubl_files import DOCTYPES
from trebelge.visual import PARSER

# The records that keep a document's XML.
VIEWED = ("TR GIB Gelen e-Belge", "TR GIB Giden e-Belge", *DOCTYPES.values())
PREFIXES = {
    "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2": "cac",
    "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2": "cbc",
    "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2": "ext",
    "http://www.w3.org/2000/09/xmldsig#": "ds",
    "http://www.w3.org/2009/xmldsig11#": "dsig11",
    "http://uri.etsi.org/01903/v1.3.2#": "xades",
    "http://uri.etsi.org/01903/v1.4.1#": "xades141",
}
LABEL_LENGTH = 255  # an embedded template or PDF is a value of several hundred KB


@frappe.whitelist()
def document_tree(doctype: str, name: str) -> list[dict]:
    """The elements of the XML attached to an e-Belge record, in document order."""
    if doctype not in VIEWED:
        frappe.throw(_("{0} için ağaç görünümü yok.").format(_(doctype)))
    frappe.get_doc(doctype, name).check_permission("read")
    return nodes(_attached_xml(doctype, name))


def nodes(xml: bytes) -> list[dict]:
    """Every element as a node of frappe.ui.Tree; ``parent`` is the parent node's ``value``."""
    root = etree.fromstring(xml, PARSER)
    found: list[dict] = []

    def walk(element: etree._Element, parent: str | None) -> None:
        qname = etree.QName(element)
        prefix = PREFIXES.get(qname.namespace)
        tag = f"{prefix}:{qname.localname}" if prefix else qname.localname
        children = [child for child in element if isinstance(child.tag, str)]  # no comments
        text = "" if children else "".join(element.xpath("text()")).strip()  # xpath: text on both sides of a comment
        if parent is None:
            text = (root.findtext("{*}ID") or "").strip()
            title = f"{tag} {text}".strip()
        else:
            title = f"{tag} = {text}" if text else tag
        node = {
            "value": str(len(found) + 1),
            "parent": parent,
            "title": title[:LABEL_LENGTH],
            "expandable": int(bool(children)),
            # Namespaced ones (xsi:schemaLocation) say nothing about the document's content.
            "attributes": "  ".join(f"{k}={v}" for k, v in element.attrib.items() if not k.startswith("{")),
        }
        found.append(node)
        for child in children:
            walk(child, node["value"])

    walk(root, None)
    return found


def _attached_xml(doctype: str, name: str) -> bytes:
    """The record's XML, the latest when there are several (a sent document's signed copy)."""
    file = frappe.get_all(
        "File",
        filters={"attached_to_doctype": doctype, "attached_to_name": name, "file_name": ["like", "%.xml"]},
        order_by="creation desc",
        limit=1,
        pluck="name",
    )
    if not file:
        frappe.throw(_("{0} kaydında belgenin XML dosyası yok.").format(name))
    content = frappe.get_doc("File", file[0]).get_content()
    return content.encode("utf-8") if isinstance(content, str) else content
