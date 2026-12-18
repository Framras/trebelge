# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import os
import tempfile
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from trebelge import aliases, api
from trebelge.tests.site_fields import ignore_other_apps_mandatory_fields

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
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ignore_other_apps_mandatory_fields(cls)

    def setUp(self):
        self.customer = frappe.get_doc(
            {
                "doctype": "Customer",
                "customer_name": "_Test eBelge Posta Kutusu",
                "customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}),
                "territory": frappe.db.get_value("Territory", {"is_group": 0}),
                "tax_id": "5550000008",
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
            handle.write(_list(("5550000008", labels)))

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

    def _address(self, title: str, party: str | None = None) -> str:
        return (
            frappe.get_doc(
                {
                    "doctype": "Address",
                    "address_title": title,
                    "address_type": "Billing",
                    "address_line1": "Sokak 1",
                    "city": "Bursa",
                    "country": frappe.db.get_value("Country", {"code": "tr"}),
                    "links": [{"link_doctype": "Customer", "link_name": party or self.customer.name}],
                }
            )
            .insert()
            .name
        )

    def _assign(self, **addresses) -> None:
        doc = frappe.get_doc("Customer", self.customer.name)
        for row in doc.ebelge_aliases:
            row.address = addresses.get(row.alias[9])  # urn:mail:a@x -> a
            row.is_default = int(row.alias in (A, C))
        doc.save()

    def test_mailbox_of_the_billing_address(self):
        self._refresh()
        branch, other = self._address("_Test Şube"), self._address("_Test Merkez")
        self._assign(b=branch)
        si = frappe.new_doc("Sales Invoice")
        si.update({"customer": self.customer.name, "customer_address": branch})
        aliases.fill_receiver_alias(si)
        self.assertEqual(si.efatura_alias, B)
        self.assertEqual(aliases.receiver_alias(si, ""), B)
        # A changed address brings its own mailbox, but never replaces one the user chose.
        before = frappe.copy_doc(si)
        si.customer_address = other
        with patch.object(si, "get_doc_before_save", return_value=before):
            aliases.fill_receiver_alias(si)
            self.assertEqual(si.efatura_alias, A)
            before.update({"customer_address": other, "efatura_alias": B})
            si.update({"customer_address": branch, "efatura_alias": B})
            aliases.fill_receiver_alias(si)
            self.assertEqual(si.efatura_alias, B)
        # GİB's list keeps the assignment; a closed mailbox leaves a note.
        self._refresh()
        row = {"parent": self.customer.name, "alias": B}
        self.assertEqual(frappe.db.get_value(aliases.CHILD, row, "address"), branch)
        self._file([("Invoice", A, False), ("DespatchAdvice", C, False)])
        self._refresh()
        notes = frappe.get_all("Comment", {"reference_name": self.customer.name, "content": ["like", f"%{branch}%"]})
        self.assertEqual(len(notes), 1)

    def test_address_must_be_the_partys_and_used_once(self):
        self._refresh()
        mine = self._address("_Test Adres")
        with self.assertRaisesRegex(frappe.ValidationError, "yalnız bir posta kutusu"):
            self._assign(a=mine, b=mine)
        with patch.object(aliases, "enqueue_lookup"):
            stranger = frappe.copy_doc(self.customer).update({"customer_name": "_Test Başka"}).insert()
        with self.assertRaisesRegex(frappe.ValidationError, "ait değil"):
            self._assign(a=self._address("_Test Yabancı", stranger.name))
        self._assign(a=mine, c=mine)  # one for each document type
        # A party with assigned addresses can be deleted.
        frappe.delete_doc("Customer", self.customer.name)
        self.assertFalse(frappe.db.exists("Address", mine))

    def test_new_party_or_new_vkn_is_looked_up(self):
        with patch.object(api, "user_list_path", return_value=self.path), patch.object(aliases, "enqueue_lookup") as lookup:
            doc = frappe.get_doc("Customer", self.customer.name)
            doc.tax_id = "5550000016"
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


class TestCompanyDetails(UnitTestCase):
    LIST = (
        b'<?xml version="1.0" encoding="UTF-8"?><UserList>'
        b"<User><Identifier>1111111111</Identifier><Title>Baska</Title></User>"
        b"<User><Identifier>7777777777</Identifier><Title>Bizim Firma</Title><Type>OZEL</Type>"
        b"<FirstCreationTime>2020-01-02T13:52:21</FirstCreationTime><AccountType>OZELENTEGRASYON</AccountType>"
        b'<Documents><Document type="Invoice">'
        b"<Alias><Name>urn:mail:yeni@x</Name><CreationTime>2024-01-01T00:00:00</CreationTime></Alias>"
        b"<Alias><Name>urn:mail:eski@y</Name><CreationTime>2020-01-02T00:00:00</CreationTime>"
        b"<DeletionTime>2023-12-31T00:00:00</DeletionTime></Alias>"
        b"</Document></Documents></User></UserList>"
    )

    def _check(self, details):
        self.assertEqual((details["title"], details["type"], details["account_type"]), ("Bizim Firma", "OZEL", "OZELENTEGRASYON"))
        self.assertEqual(
            [(m["alias"], m["active"], m["deletion_time"]) for m in details["mailboxes"]],
            [("urn:mail:yeni@x", True, None), ("urn:mail:eski@y", False, "2023-12-31T00:00:00")],
        )

    def test_plain_and_zipped_list(self):
        import zipfile

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "newUserPkList.xml")
            with open(path, "wb") as handle:
                handle.write(self.LIST)
            self._check(aliases.user_details("7777777777", path))
            self.assertIsNone(aliases.user_details("2222222222", path))
            archive = os.path.join(directory, "newUserPkList.zip")
            with zipfile.ZipFile(archive, "w") as handle:
                handle.write(path, "newUserPkList.xml")
            self._check(aliases.user_details("7777777777", archive))


class TestCompanyDetailsJob(IntegrationTestCase):
    def test_details_are_sent_to_the_user(self):
        company = frappe.db.get_value("Company", {}, "name")
        settings = frappe.db.get_value(aliases.SETTINGS_DOCTYPE, {"company": company}) or frappe.get_doc(
            {"doctype": aliases.SETTINGS_DOCTYPE, "company": company}
        ).insert().name
        frappe.db.set_value("Company", company, "tax_id", "7777777777")
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "newUserPkList.xml")
            with open(path, "wb") as handle:
                handle.write(TestCompanyDetails.LIST)
            with patch.object(api, "user_list_path", return_value=path), patch.object(aliases.frappe, "enqueue") as enqueue:
                aliases.company_details(settings)
                self.assertEqual(enqueue.call_args.args[0], "trebelge.aliases.publish_company_details")
                with patch.object(aliases.frappe, "publish_realtime") as publish:
                    result = aliases.publish_company_details(settings, "Administrator")
        self.assertEqual(result["details"]["title"], "Bizim Firma")
        self.assertEqual(publish.call_args.args[0], "trebelge_company_details")
        self.assertEqual(publish.call_args.kwargs["user"], "Administrator")

    def test_mailbox_changed_after_submit_is_checked(self):
        from trebelge import hooks

        for doctype in ("Sales Invoice", "Purchase Invoice", "Delivery Note"):
            self.assertIn("trebelge.aliases.fill_receiver_alias", hooks.doc_events[doctype]["before_update_after_submit"])


class TestMailboxProblem(UnitTestCase):
    """Issuing an e-Belge whose receiver mailbox cannot be chosen with certainty: a red alert, and
    sending stops only when there is no target at all."""

    def _doc(self, **values):
        doc = frappe.get_doc({"doctype": "Sales Invoice", "customer": "C-1", "customer_address": "ADR-1", **values})
        return doc

    def _problem(self, rows, goes=True, **values):
        rows = [frappe._dict(alias=alias, is_default=default, address=address) for alias, default, address in rows]
        with (
            patch.object(aliases, "_goes_to_mailbox", return_value=goes),
            patch.object(aliases, "party_aliases", return_value=rows),
        ):
            return aliases.mailbox_problem(self._doc(**values))

    def test_no_problem(self):
        self.assertIsNone(self._problem([("urn:A", 1, None)]))  # one mailbox
        self.assertIsNone(self._problem([("urn:A", 1, None), ("urn:B", 0, "ADR-1")]))  # the address's own
        self.assertIsNone(self._problem([("urn:A", 1, None), ("urn:B", 0, None)], efatura_alias="urn:B"))  # chosen
        self.assertIsNone(self._problem([], goes=False))  # e-Arşiv, export, closed

    def test_several_without_default_or_address_has_no_target(self):
        message, stop = self._problem([("urn:A", 0, None), ("urn:B", 0, "ADR-2")])
        self.assertTrue(stop)
        self.assertIn("seçilemez", message)

    def test_default_used_for_an_address_without_its_mailbox(self):
        message, stop = self._problem([("urn:A", 1, None), ("urn:B", 0, "ADR-2")], efatura_alias="urn:A")
        self.assertFalse(stop)
        self.assertIn("urn:A", message)
        self.assertIn("ADR-1", message)

    def test_no_mailbox_on_record(self):
        message, stop = self._problem([])
        self.assertFalse(stop)
        self.assertIn("GİB Listesinde Ara", message)

    def test_alert_and_send_check(self):
        doc = self._doc()
        with patch.object(aliases, "mailbox_problem", return_value=("x", True)), patch("frappe.msgprint") as msgprint:
            aliases.alert_mailbox(doc)
            self.assertEqual(msgprint.call_args.kwargs["indicator"], "red")
            self.assertRaises(frappe.ValidationError, aliases.check_mailbox_before_sending, doc)
        with patch.object(aliases, "mailbox_problem", return_value=("x", False)), patch("frappe.msgprint") as msgprint:
            aliases.check_mailbox_before_sending(doc)
            msgprint.assert_called_once()
