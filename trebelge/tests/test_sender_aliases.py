import os
import shutil
import tempfile
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from trebelge import integrators, sender_aliases
from trebelge.integrators import Integrator

TAX_ID = "7777777777"
GB_LIST = (
    b'<?xml version="1.0" encoding="UTF-8"?><UserList><User><Identifier>7777777777</Identifier>'
    b"<Title>Bizim Firma</Title><Type>OZEL</Type><FirstCreationTime>2020-01-02T00:00:00</FirstCreationTime>"
    b"<AccountType>OZELENTEGRASYON</AccountType><Documents>"
    b'<Document type="Invoice">'
    b"<Alias><Name>urn:mail:eskigb@x</Name><CreationTime>2020-01-02T00:00:00</CreationTime>"
    b"<DeletionTime>2026-01-01T00:00:00</DeletionTime></Alias>"
    b"<Alias><Name>urn:mail:defaultgb@x</Name><CreationTime>2024-01-01T00:00:00</CreationTime></Alias>"
    b"<Alias><Name>urn:mail:yenigb@x</Name><CreationTime>2026-01-01T00:00:00</CreationTime></Alias>"
    b"</Document>"
    b'<Document type="DespatchAdvice">'
    b"<Alias><Name>urn:mail:irsaliyegb@x</Name><CreationTime>2024-01-01T00:00:00</CreationTime></Alias>"
    b"</Document></Documents></User></UserList>"
)
ANSWER: dict[str, list[str]] = {}


class FakeIntegrator(Integrator):
    def sender_aliases(self):
        return ANSWER


REGISTERED = {"Deneme": "trebelge.tests.test_sender_aliases.FakeIntegrator"}


class TestChoose(IntegrationTestCase):
    def test_current_kept_while_active_else_newest(self):
        self.assertEqual(sender_aliases.choose("a", ["b", "a"]), "a")
        self.assertEqual(sender_aliases.choose("old", ["b", "a"]), "b")
        self.assertEqual(sender_aliases.choose(None, ["b"]), "b")
        self.assertEqual(sender_aliases.choose("a", []), "a")


class TestSenderAliases(IntegrationTestCase):
    def setUp(self):
        self.company = frappe.db.get_value("Company", {}, "name")
        frappe.db.set_value("Company", self.company, "tax_id", TAX_ID)
        self.settings = frappe.db.get_value(sender_aliases.SETTINGS_DOCTYPE, {"company": self.company}) or frappe.get_doc(
            {"doctype": sender_aliases.SETTINGS_DOCTYPE, "company": self.company}
        ).insert().name
        frappe.db.set_value(
            sender_aliases.SETTINGS_DOCTYPE,
            self.settings,
            {"integrator": None, "efatura_sender_alias": None, "eirsaliye_sender_alias": None},
        )
        directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, directory)
        self.path = os.path.join(directory, "newUserGbList.xml")
        with open(self.path, "wb") as handle:
            handle.write(GB_LIST)
        ANSWER.clear()

    def _run(self, path="list", integrator=None):
        if integrator:
            frappe.db.set_value(sender_aliases.SETTINGS_DOCTYPE, self.settings, "integrator", integrator)
        with (
            patch.object(sender_aliases, "gb_list_path", return_value=self.path if path == "list" else path),
            patch.object(integrators, "integrators", return_value=REGISTERED),
        ):
            messages = sender_aliases.update_sender_aliases(self.settings)
        values = frappe.db.get_value(
            sender_aliases.SETTINGS_DOCTYPE, self.settings, ["efatura_sender_alias", "eirsaliye_sender_alias"]
        )
        return tuple(values), messages

    def test_gib_list_fills_newest_active_mailboxes(self):
        values, _messages = self._run()
        self.assertEqual(values, ("urn:mail:yenigb@x", "urn:mail:irsaliyegb@x"))

    def test_active_mailbox_already_set_is_kept(self):
        frappe.db.set_value(sender_aliases.SETTINGS_DOCTYPE, self.settings, "efatura_sender_alias", "urn:mail:defaultgb@x")
        values, _messages = self._run()
        self.assertEqual(values[0], "urn:mail:defaultgb@x")

    def test_integrator_answer_wins_where_it_differs(self):
        ANSWER.update({"e-Fatura": ["urn:mail:entegratorgb@x"]})
        values, messages = self._run(integrator="Deneme")
        self.assertEqual(values, ("urn:mail:entegratorgb@x", "urn:mail:irsaliyegb@x"))
        self.assertTrue(any("Deneme" in m for m in messages), messages)

    def test_integrator_agreeing_with_gib_changes_nothing(self):
        ANSWER.update({"e-Fatura": ["urn:mail:yenigb@x", "urn:mail:defaultgb@x"], "e-İrsaliye": ["urn:mail:irsaliyegb@x"]})
        values, messages = self._run(integrator="Deneme")
        self.assertEqual(values, ("urn:mail:yenigb@x", "urn:mail:irsaliyegb@x"))
        self.assertFalse(any("Deneme" in m for m in messages), messages)

    def test_integrator_alone_without_gib_list(self):
        ANSWER.update({"e-İrsaliye": ["urn:mail:entegratorirsaliye@x"]})
        values, _messages = self._run(path=None, integrator="Deneme")
        self.assertEqual(values, (None, "urn:mail:entegratorirsaliye@x"))

    def test_unknown_integrator_is_refused(self):
        doc = frappe.get_doc(sender_aliases.SETTINGS_DOCTYPE, self.settings)
        doc.integrator = "Yok"
        with patch.object(integrators, "integrators", return_value=REGISTERED):
            with self.assertRaises(frappe.ValidationError):
                integrators.validate_integrator(doc)
            doc.integrator = "Deneme"
            integrators.validate_integrator(doc)
            with patch.object(integrators, "label", return_value="Deneme A.Ş."):
                self.assertEqual(integrators.integrator_options(), [{"value": "Deneme", "label": "Deneme A.Ş."}])

    def test_fill_runs_on_a_worker(self):
        with (
            patch.object(sender_aliases, "gb_list_path", return_value=self.path),
            patch.object(sender_aliases.frappe, "enqueue") as enqueue,
        ):
            sender_aliases.fill_sender_aliases(self.settings)
        self.assertEqual(enqueue.call_args.args[0], "trebelge.sender_aliases.update_sender_aliases")


class TestRegistry(IntegrationTestCase):
    def _hooks(self, per_app):
        return (
            patch.object(integrators.frappe, "get_installed_apps", return_value=list(per_app)),
            patch.object(integrators.frappe, "get_hooks", side_effect=lambda hook, app_name=None: per_app[app_name]),
        )

    def test_integrators_come_from_every_apps_hooks(self):
        first, second = self._hooks({"frappe": [], "app_a": {"deneme": ["a.Deneme"], "bos": []}, "app_b": {"diger": ["b.Diger"]}})
        with first, second:
            self.assertEqual(integrators.integrators(), {"deneme": "a.Deneme", "diger": "b.Diger"})

    def test_an_id_registered_by_two_apps_is_refused(self):
        first, second = self._hooks({"app_a": {"deneme": ["a.Deneme"]}, "app_b": {"deneme": ["b.Deneme"]}})
        with first, second, self.assertRaisesRegex(frappe.ValidationError, "app_a ve app_b"):
            integrators.integrators()

    def test_trebelges_own_method_is_listed_by_label(self):
        self.assertIn({"value": "gib_portal", "label": "GİB Portal"}, integrators.integrator_options())

    def test_stored_labels_become_ids(self):
        name = frappe.db.get_value(sender_aliases.SETTINGS_DOCTYPE, {}) or frappe.get_doc(
            {"doctype": sender_aliases.SETTINGS_DOCTYPE, "company": frappe.db.get_value("Company", {}, "name")}
        ).insert().name
        frappe.db.set_value(sender_aliases.SETTINGS_DOCTYPE, name, "integrator", "GİB Portal")
        integrators.labels_to_ids()
        self.assertEqual(frappe.db.get_value(sender_aliases.SETTINGS_DOCTYPE, name, "integrator"), "gib_portal")
