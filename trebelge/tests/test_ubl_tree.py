# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils.user import UserPermissions
from lxml import etree

from trebelge.ubl_tree import DOCTYPE, SAMPLES, build_rows, get_children, store, to_xml

ALL_SAMPLES = [SAMPLES / "TemelFaturaOrnegi.xml", *sorted((SAMPLES / "ubltr").glob("*.xml"))]
TEMEL = SAMPLES / "TemelFaturaOrnegi.xml"
UUID = "F47AC10B-58CC-4372-A567-0E02B2C3D479"


def content(xml: bytes) -> list[tuple]:
    """Every element with its depth, namespace, attributes and text; indentation left out."""
    root = etree.fromstring(xml, etree.XMLParser(remove_comments=True, remove_pis=True))
    return [
        (len(list(e.iterancestors())), e.tag, sorted(e.attrib.items()), None if len(e) else e.text or None)
        for e in root.iter()
    ]


class TestUBLTree(UnitTestCase):
    def test_every_element_is_one_node(self):
        for path in ALL_SAMPLES:
            with self.subTest(path.name):
                xml = path.read_bytes()
                self.assertEqual(len(build_rows(xml)), len(content(xml)))

    def test_nested_set_numbers(self):
        rows = build_rows((SAMPLES / "TicariFaturaOrnegi.xml").read_bytes(), offset=100)
        by_name = {row["name"]: row for row in rows}
        root = rows[0]
        self.assertEqual((root["lft"], root["rgt"]), (101, 100 + 2 * len(rows)))
        for row in rows[1:]:
            parent = by_name[row["parent_ubl_tr_node"]]
            self.assertTrue(parent["lft"] < row["lft"] < row["rgt"] < parent["rgt"])
            self.assertEqual(row["is_group"], int(row["rgt"] - row["lft"] > 1))

    def test_leaves_carry_values_and_attributes(self):
        rows = build_rows(TEMEL.read_bytes())
        payable = next(r for r in rows if r["element"] == "PayableAmount")
        self.assertEqual(payable["node_label"], f"cbc:PayableAmount = {payable['value']}")
        self.assertIn('"currencyID": "TRY"', payable["attributes"])
        self.assertEqual(payable["xpath"], "Invoice/cac:LegalMonetaryTotal/cbc:PayableAmount")

    def test_paths_do_not_depend_on_the_senders_prefixes(self):
        xml = TEMEL.read_bytes()
        renamed = xml.replace(b"cbc:", b"q1:").replace(b"xmlns:cbc=", b"xmlns:q1=")
        self.assertNotEqual(xml, renamed)
        self.assertEqual([r["xpath"] for r in build_rows(renamed)], [r["xpath"] for r in build_rows(xml)])


class TestUBLTreeStored(IntegrationTestCase):
    def test_every_sample_is_stored_and_rebuilt(self):
        for path in ALL_SAMPLES:
            with self.subTest(path.name):
                xml = path.read_bytes()
                result = store(xml)
                self.assertEqual(content(to_xml(result["uuid"])), content(xml))

    def test_loading_again_replaces_the_nodes(self):
        first, second = store(TEMEL.read_bytes()), store(TEMEL.read_bytes())
        self.assertEqual(first, second)
        self.assertEqual(frappe.db.count(DOCTYPE, {"document_uuid": UUID}), first["nodes"])

    def test_uuids_with_the_same_start_are_two_documents(self):
        xml = TEMEL.read_bytes()
        other = f"{UUID[:8]}-0000-4000-8000-000000000000"
        one, two = store(xml), store(xml.replace(UUID.encode(), other.encode()))
        self.assertNotEqual(one["document"], two["document"])
        roots = frappe.get_all(
            DOCTYPE, filters={"name": ["in", [one["document"], two["document"]]]}, fields=["lft", "rgt"], order_by="lft"
        )
        self.assertLess(roots[0].rgt, roots[1].lft)

    def test_a_node_cannot_be_changed_or_deleted(self):
        name = store(TEMEL.read_bytes())["document"]
        doc = frappe.get_doc(DOCTYPE, name)
        doc.value = "x"
        self.assertRaises(frappe.ValidationError, doc.save)
        self.assertRaises(frappe.ValidationError, frappe.delete_doc, DOCTYPE, name)
        self.assertRaises(frappe.ValidationError, frappe.rename_doc, DOCTYPE, name, "x")

    def test_tree_view_lists_children_in_document_order(self):
        name = store(TEMEL.read_bytes())["document"]
        self.assertEqual([n["value"] for n in get_children(is_root=True, document_uuid=UUID)], [name])
        titles = [n["title"] for n in get_children(parent=name)]
        rows = [r for r in build_rows(TEMEL.read_bytes()) if r["depth"] == 1]
        self.assertEqual(len(titles), len(rows))
        self.assertTrue(titles[0].startswith(rows[0]["node_label"].split(" = ")[0]))

    def test_tree_view_gets_the_label_unescaped(self):
        # The tree view escapes it; escaped here too, "&" was shown as "&amp;".
        xml = etree.fromstring(TEMEL.read_bytes())
        note = next(e for e in xml.iter("{*}ID") if e.getparent() is xml)
        note.text = "A&B"
        name = store(etree.tostring(xml))["document"]
        self.assertIn("cbc:ID = A&B", [n["title"] for n in get_children(parent=name)])

    def test_readers_have_a_page(self):
        # A DocType marked "read only" has no desk page for users who can only read it.
        for role in ("System Manager", "Accounts Manager"):
            user = frappe.get_doc(
                doctype="User", email=f"{frappe.scrub(role)}@ubl-tree.test", first_name=role, send_welcome_email=0
            )
            user.append("roles", {"role": role})
            user.insert(ignore_permissions=True)
            with self.subTest(role), self.set_user(user.name):
                permissions = UserPermissions(user.name)
                permissions.build_permissions()
                self.assertIn(DOCTYPE, permissions.can_read)
                self.assertNotIn(DOCTYPE, permissions.can_write)
