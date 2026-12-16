# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""UBL-TR documents as a tree: every XML element is a UBL TR Node.

Load a GİB sample and open the tree view (/desk/ubl-tr-node/view/tree):

    bench --site <site> execute trebelge.ubl_tree.load_sample
    bench --site <site> execute trebelge.ubl_tree.load_sample --kwargs "{'sample': 'IDIS_Irsaliye.xml'}"

Nodes are written with one bulk insert. ``lft``/``rgt`` are numbered here, after the highest
``rgt`` in the table, because NestedSet's per-row hooks renumber the whole table on each insert.
Loading the same document (UUID) again replaces its nodes.

Prefixes are the standard ones of each namespace (``PREFIXES``), not the sender's: a sender may
write ``q1:ID`` for ``cbc:ID``, and the same element must have the same path in every document.
"""

import json
from pathlib import Path

import frappe
from frappe import _
from frappe.utils import now_datetime
from lxml import etree

from trebelge.incoming import _hold_read_lock

DOCTYPE = "UBL TR Node"
SAMPLES = Path(__file__).parent / "gib" / "samples"
CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
PREFIXES = {
    "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2": "cac",
    CBC: "cbc",
    "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2": "ext",
    "http://www.w3.org/2000/09/xmldsig#": "ds",
    "http://www.w3.org/2009/xmldsig11#": "dsig11",
    "http://uri.etsi.org/01903/v1.3.2#": "xades",
    "http://uri.etsi.org/01903/v1.4.1#": "xades141",
    "http://www.w3.org/2001/XMLSchema-instance": "xsi",
}
FIELDS = (
    "name", "parent_ubl_tr_node", "is_group", "lft", "rgt", "node_label", "document_type", "document_uuid",
    "prefix", "element", "namespace", "value", "attributes", "xpath", "depth", "position",
)
_PARSER = etree.XMLParser(
    resolve_entities=False, no_network=True, load_dtd=False, remove_comments=True, remove_pis=True
)


def _tag(element: etree._Element) -> tuple[str | None, str, str | None]:
    """(standard prefix, local name, namespace); no prefix for the root's and unknown namespaces."""
    qname = etree.QName(element)
    return PREFIXES.get(qname.namespace), qname.localname, qname.namespace


def build_rows(xml: bytes, offset: int = 0) -> list[dict]:
    """The document's elements in document order, each a row with its nested-set numbers.

    ``offset`` is the highest ``rgt`` already in the table: this document's root starts after it.
    """
    root = etree.fromstring(xml, _PARSER)
    document_type = etree.QName(root).localname
    uuid = (root.findtext(f"{{{CBC}}}UUID") or "").strip()
    number = (root.findtext(f"{{{CBC}}}ID") or "").strip()
    if not uuid:
        frappe.throw(_("{0}: belgede UUID (ETTN) yok.").format(document_type))
    # The whole UUID: many share their first characters (those made from a MAC address, for example).
    key = uuid.upper()
    rows: list[dict] = []
    counter = offset

    def walk(element: etree._Element, parent: dict | None, position: int) -> None:
        nonlocal counter
        counter += 1
        prefix, name, namespace = _tag(element)
        tag = f"{prefix}:{name}" if prefix else name
        children = list(element)
        value = None if children else element.text
        shown = (value or "").strip()
        if parent is None:
            label = f"{document_type} {number}".strip()
        else:
            label = f"{tag} = {shown}" if shown else tag
        row = {
            "name": f"{key}-{len(rows) + 1:04d}",
            "parent_ubl_tr_node": parent["name"] if parent else None,
            "is_group": 1 if children else 0,
            "lft": counter,
            "rgt": None,
            "node_label": label[:255],
            "document_type": document_type,
            "document_uuid": uuid,
            "prefix": prefix,
            "element": name,
            "namespace": namespace,
            "value": value,
            "attributes": json.dumps(dict(element.attrib), ensure_ascii=False) if element.attrib else None,
            "xpath": f"{parent['xpath']}/{tag}" if parent else tag,
            "depth": parent["depth"] + 1 if parent else 0,
            "position": position,
        }
        rows.append(row)
        for index, child in enumerate(children, start=1):
            walk(child, row, index)
        counter += 1
        row["rgt"] = counter

    walk(root, None, 1)
    return rows


def store(xml: bytes) -> dict:
    """Write the document's tree, replacing an earlier load of the same document. Does not commit."""
    _hold_read_lock()  # until the transaction ends: two workers must not number from the same offset
    uuid = build_rows(xml)[0]["document_uuid"]
    frappe.db.delete(DOCTYPE, {"document_uuid": uuid})
    # A locking read sees what others committed after this transaction's snapshot was taken.
    node = frappe.qb.DocType(DOCTYPE)
    last = frappe.qb.from_(node).select(node.rgt).orderby(node.rgt, order=frappe.qb.desc).limit(1).for_update().run()
    rows = build_rows(xml, last[0][0] if last else 0)
    now, user = now_datetime(), frappe.session.user
    columns = (*FIELDS, "creation", "modified", "owner", "modified_by", "docstatus", "idx")
    values = [(*(row[f] for f in FIELDS), now, now, user, user, 0, 0) for row in rows]
    frappe.db.bulk_insert(DOCTYPE, columns, values)
    return {"document": rows[0]["name"], "uuid": uuid, "nodes": len(rows)}


@frappe.whitelist(methods=["POST"])
def load_sample(sample: str = "TemelFaturaOrnegi.xml") -> dict:
    """Load one of GİB's sample documents from ``gib/samples`` (or ``gib/samples/ubltr``)."""
    frappe.only_for("System Manager")
    name = Path(sample).name  # no paths from the caller
    path = SAMPLES / name if (SAMPLES / name).is_file() else SAMPLES / "ubltr" / name
    if not path.is_file():
        frappe.throw(_("Örnek bulunamadı: {0}").format(name))
    return store(path.read_bytes())


@frappe.whitelist()
def get_children(
    doctype: str | None = None,
    parent: str | None = None,
    is_root: bool | str = False,
    document_uuid: str | None = None,
    **kwargs,
) -> list[dict]:
    """Tree view children in document order (the default orders by name)."""
    frappe.has_permission(DOCTYPE, "read", throw=True)
    top = is_root in (True, 1, "1", "true") or not parent or parent == "UBL-TR"
    filters = {"parent_ubl_tr_node": ["is", "not set"] if top else parent}
    if document_uuid:
        filters["document_uuid"] = document_uuid.strip()
    nodes = frappe.get_list(
        DOCTYPE,
        filters=filters,
        fields=["name", "node_label", "is_group", "attributes"],
        order_by="lft asc",
        limit_page_length=0,
    )
    return [
        {
            "value": node.name,
            "title": node.node_label or node.name,  # escaped by the tree view
            "expandable": node.is_group,
            # Namespaced ones (xsi:schemaLocation) say nothing about the document's content.
            "attributes": "  ".join(
                f"{k}={v}" for k, v in json.loads(node.attributes or "{}").items() if not k.startswith("{")
            ),
        }
        for node in nodes
    ]


def to_xml(uuid: str) -> bytes:
    """The stored document's XML, rebuilt from its nodes: same elements, namespaces, attributes and values.

    Not the signed file: prefixes are the standard ones, comments and indentation are not kept, so
    the e-signature does not verify on it. The document itself is the XML attached to its record.
    """
    nodes = frappe.get_all(
        DOCTYPE,
        filters={"document_uuid": uuid},
        fields=["name", "parent_ubl_tr_node", "element", "namespace", "value", "attributes"],
        order_by="lft asc",
        limit_page_length=0,
    )
    if not nodes:
        frappe.throw(_("{0} için belge ağacı yok.").format(uuid))
    nsmap = {prefix: namespace for namespace, prefix in PREFIXES.items()}
    if nodes[0].namespace:
        nsmap[None] = nodes[0].namespace
    elements: dict[str, etree._Element] = {}
    for node in nodes:
        tag = etree.QName(node.namespace or None, node.element)
        parent = elements.get(node.parent_ubl_tr_node)
        element = etree.Element(tag, nsmap=nsmap) if parent is None else etree.SubElement(parent, tag)
        element.text = node.value
        for key, value in json.loads(node.attributes or "{}").items():
            element.set(key, value)
        elements[node.name] = element
    root = elements[nodes[0].name]
    etree.cleanup_namespaces(root)
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True)
