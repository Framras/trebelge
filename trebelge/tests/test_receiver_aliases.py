# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import os
import tempfile
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from trebelge import aliases, api

A, B, C = "urn:mail:a@x", "urn:mail:b@x", "urn:mail:c@x"
T = "2021-01-01T00:00:00"


def _rows(*items):
    return [{"document_type": k, "alias": a, "is_default": d, "creation_time": T} for k, a, d in items]


class TestMerge(UnitTestCase):
    def test_single_mailbox_becomes_default(self):
        rows, notes = aliases.merge([], [("e-Fatura", A, T)])
        self.assertEqual([(r["alias"], r["is_default"]) for r in rows], [(A, 1)])
        self.assertEqual(notes, [])

    def test_several_without_default_stay_unchosen(self):
        rows, notes = aliases.merge([], [("e-Fatura", A, T), ("e-Fatura", B, T)])
        self.assertEqual(sum(r["is_default"] for r in rows), 0)
        self.assertEqual(notes, [])

    def test_existing_default_is_kept(self):
        rows, _notes = aliases.merge(_rows(("e-Fatura", B, 1), ("e-Fatura", A, 0)), [("e-Fatura", A, T), ("e-Fatura", B, T)])
        self.assertEqual({r["alias"]: r["is_default"] for r in rows}, {A: 0, B: 1})

    def test_closed_default_moves_to_the_only_one_left(self):
        rows, notes = aliases.merge(_rows(("e-Fatura", A, 1), ("e-Fatura", B, 0)), [("e-Fatura", B, T)])
        self.assertEqual([(r["alias"], r["is_default"]) for r in rows], [(B, 1)])
        self.assertEqual(len(notes), 1)

    def test_closed_default_with_several_left_asks_for_a_choice(self):
        rows, notes = aliases.merge(
            _rows(("e-Fatura", A, 1)), [("e-Fatura", B, T), ("e-Fatura", C, T)]
        )
        self.assertEqual(sum(r["is_default"] for r in rows), 0)
        self.assertEqual(len(notes), 1)

    def test_types_are_independent(self):
        rows, _notes = aliases.merge([], [("e-Fatura", A, T), ("e-İrsaliye", B, T), ("e-İrsaliye", C, T)])
        self.assertEqual({(r["document_type"], r["alias"]): r["is_default"] for r in rows},
                         {("e-Fatura", A): 1, ("e-İrsaliye", B): 0, ("e-İrsaliye", C): 0})


def _list(*users):
    """A GİB list with users (tax id, [(type, alias, deleted)])."""
    body = ""
    for tax_id, labels in users:
        docs = {}
        for kind, alias, deleted in labels:
            docs.setdefault(kind, "")
            docs[kind] += (
                f"<Alias><Name>{alias}</Name><CreationTime>{T}</CreationTime>"
                + ("<DeletionTime>2024-01-01T00:00:00</DeletionTime>" if deleted else "")
                + "</Alias>"
            )
        body += (
            f"<User><Identifier>{tax_id}</Identifier><Title>F</Title><Documents>"
            + "".join(f'<Document type="{k}">{v}</Document>' for k, v in docs.items())
            + "</Documents></User>"
        )
    return f'<?xml version="1.0" encoding="UTF-8"?><UserList>{body}</UserList>'.encode()


class TestFindUser(UnitTestCase):
    def test_byte_search_reads_one_user(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "newUserPkList.xml")
            with open(path, "wb") as handle:
                handle.write(_list(("1111111111", [("Invoice", A, False)]), ("2222222222", [("Invoice", B, False), ("Invoice", C, True)])))
            found = aliases.find_user("2222222222", path)
            self.assertEqual(found["aliases"], [("e-Fatura", B, T)])
            self.assertTrue(found["is_efatura_user"])
            self.assertIsNone(aliases.find_user("3333333333", path))
            self.assertIsNone(aliases.find_user("not-a-vkn", path))


class TestPartyMailboxes(IntegrationTestCase):
    def setUp(self):
        self.customer = frappe.get_doc(
            {
                "doctype": "Customer",
                "customer_name": "_Test eBelge Posta Kutusu",
                "customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}),
                "territory": frappe.db.get_value("Territory", {"is_group": 0}),
                "tax_id": "5550000001",
            }
        )
        with patch.object(aliases, "enqueue_lookup"):
            self.customer.insert()
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(self.directory.name, "newUserPkList.xml")
        self._file([("Invoice", A, False), ("Invoice", B, False), ("DespatchAdvice", C, False)])

    def _file(self, labels):
        with open(self.path, "wb") as handle:
            handle.write(_list(("5550000001", labels)))

    def _refresh(self):
        with patch.object(api, "user_list_path", return_value=self.path), patch.object(aliases.frappe, "publish_realtime"):
            return aliases.refresh_party("Customer", self.customer.name, "Administrator")

    def _table(self):
        return {(r.document_type, r.alias): r.is_default for r in frappe.get_doc("Customer", self.customer.name).ebelge_aliases}

    def test_lookup_writes_flags_and_mailboxes(self):
        result = self._refresh()
        self.assertTrue(result["found"])
        self.assertEqual(self._table(), {("e-Fatura", A): 0, ("e-Fatura", B): 0, ("e-İrsaliye", C): 1})
        self.assertEqual(frappe.db.get_value("Customer", self.customer.name, ["is_efatura_user", "is_eirsaliye_user"]), (1, 1))
        self.assertFalse(aliases.sync_parties("Customer", {self.customer.name: [("e-Fatura", A, T), ("e-Fatura", B, T), ("e-İrsaliye", C, T)]}))

    def test_not_in_the_list_clears_everything(self):
        self._refresh()
        self._file([])
        with open(self.path, "wb") as handle:
            handle.write(_list(("9999999999", [("Invoice", A, False)])))
        result = self._refresh()
        self.assertFalse(result["found"])
        self.assertIn("bulunamadı", result["message"])
        self.assertEqual(self._table(), {})

    def test_rows_are_not_edited_by_hand(self):
        self._refresh()
        doc = frappe.get_doc("Customer", self.customer.name)
        doc.append("ebelge_aliases", {"document_type": "e-Fatura", "alias": "urn:mail:hand@x"})
        with self.assertRaises(frappe.ValidationError):
            doc.save()

    def test_default_by_managers_only_and_one_per_type(self):
        self._refresh()
        frappe.set_user("Administrator")
        doc = frappe.get_doc("Customer", self.customer.name)
        for row in doc.ebelge_aliases:
            if row.alias == A:
                row.is_default = 1
        doc.save()  # Administrator has System Manager
        doc.reload()
        for row in doc.ebelge_aliases:
            if row.alias == B:
                row.is_default = 1
        with self.assertRaisesRegex(frappe.ValidationError, "yalnız bir varsayılan"):
            doc.save()
        with patch.object(aliases.frappe, "get_roles", return_value=["Sales User"]):
            doc.reload()
            for row in doc.ebelge_aliases:
                row.is_default = int(row.alias in (B, C))
            with self.assertRaises(frappe.PermissionError):
                doc.save()

    def test_document_mailbox(self):
        self._refresh()
        si = frappe._dict(doctype="Sales Invoice", name="SINV-X", customer=self.customer.name, efatura_alias=None)
        with self.assertRaisesRegex(frappe.ValidationError, "birden çok"):
            aliases.receiver_alias(si)  # two e-Fatura mailboxes, none chosen
        self.assertEqual(aliases.receiver_alias(si, B), B)
        with self.assertRaisesRegex(frappe.ValidationError, "aktif değil"):
            aliases.receiver_alias(si, "urn:mail:old@x")
        dn = frappe._dict(doctype="Delivery Note", name="DN-X", customer=self.customer.name, eirsaliye_alias=None)
        self.assertEqual(aliases.receiver_alias(dn), C)  # the only one: default
        self.assertEqual(aliases.get_party_aliases("Sales Invoice", self.customer.name), [A, B])

    def test_new_party_or_new_vkn_is_looked_up(self):
        with patch.object(api, "user_list_path", return_value=self.path), patch.object(aliases, "enqueue_lookup") as lookup:
            doc = frappe.get_doc("Customer", self.customer.name)
            doc.tax_id = "5550000002"
            doc.save()
        lookup.assert_called_once_with("Customer", self.customer.name)

    def test_validate_fills_the_default_or_leaves_it_to_the_send(self):
        self._refresh()
        dn = frappe.new_doc("Delivery Note")
        dn.customer = self.customer.name
        aliases.fill_receiver_alias(dn)
        self.assertEqual(dn.eirsaliye_alias, C)  # only mailbox -> default
        si = frappe.new_doc("Sales Invoice")
        si.customer = self.customer.name
        aliases.fill_receiver_alias(si)
        self.assertIsNone(si.efatura_alias)  # several, no default: chosen later, never blocks submit
        si.efatura_alias = "urn:mail:old@x"
        with self.assertRaises(frappe.ValidationError):
            aliases.fill_receiver_alias(si)
