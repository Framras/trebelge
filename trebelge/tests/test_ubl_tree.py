# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from lxml import etree

from trebelge.gib_validation import GIB_DIR
from trebelge.ubl_tree import VIEWED, document_tree, nodes

SAMPLES = GIB_DIR / "samples"
TEMEL = SAMPLES / "TemelFaturaOrnegi.xml"


class TestNodes(UnitTestCase):
    def test_every_element_is_a_node_under_its_parent(self):
        for path in [TEMEL, *sorted((SAMPLES / "ubltr").glob("*.xml"))]:
            with self.subTest(path.name):
                xml = path.read_bytes()
                found = nodes(xml)
                by_value = {node["value"]: node for node in found}
                elements = list(etree.fromstring(xml).iter("*"))
                self.assertEqual(len(by_value), len(elements))
                for node, element in zip(found, elements, strict=True):
                    depth = 0
                    while node["parent"]:
                        node, depth = by_value[node["parent"]], depth + 1
                    self.assertEqual(depth, len(list(element.iterancestors())))

    def test_values_and_attributes_are_shown(self):
        found = nodes(TEMEL.read_bytes())
        self.assertEqual(found[0]["title"], "Invoice GIB20090000000001")
        payable = next(n for n in found if n["title"].startswith("cbc:PayableAmount"))
        self.assertEqual((payable["title"], payable["attributes"]), ("cbc:PayableAmount = 17.88", "currencyID=TRY"))
        self.assertFalse(payable["expandable"])

    def test_titles_do_not_depend_on_the_senders_prefixes(self):
        xml = TEMEL.read_bytes()
        renamed = xml.replace(b"cbc:", b"q1:").replace(b"xmlns:cbc=", b"xmlns:q1=")
        self.assertNotEqual(xml, renamed)
        self.assertEqual(nodes(renamed), nodes(xml))

    def test_every_viewed_record_has_the_button(self):
        hooks = frappe.get_hooks("doctype_js", app_name="trebelge")
        for doctype in VIEWED:
            self.assertIn("public/js/ebelge_tree.js", hooks.get(doctype, []), doctype)


class TestDocumentTree(IntegrationTestCase):
    def setUp(self):
        self.record = frappe.get_doc(doctype="UBL TR Invoice", uuid=frappe.generate_hash())
        self.record.flags.ignore_mandatory = self.record.flags.ignore_links = True
        self.record.insert()

    def attach(self, xml: bytes) -> None:
        frappe.get_doc(
            doctype="File",
            file_name=f"{frappe.generate_hash()}.xml",
            content=xml,
            is_private=1,
            attached_to_doctype=self.record.doctype,
            attached_to_name=self.record.name,
        ).insert()

    def test_the_attached_xml_is_shown(self):
        self.attach(TEMEL.read_bytes())
        self.assertEqual(document_tree(self.record.doctype, self.record.name), nodes(TEMEL.read_bytes()))

    def test_refusals(self):
        self.assertRaises(frappe.ValidationError, document_tree, self.record.doctype, self.record.name)  # no XML
        self.assertRaises(frappe.ValidationError, document_tree, "User", "Administrator")
        self.attach(TEMEL.read_bytes())
        with self.set_user("Guest"):
            self.assertRaises(frappe.PermissionError, document_tree, self.record.doctype, self.record.name)
