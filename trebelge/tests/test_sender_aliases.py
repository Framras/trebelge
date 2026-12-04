from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from trebelge import integrators, sender_aliases
from trebelge.integrators import Integrator

TAX_ID = "7777777777"
LISTED = {
    "mailboxes": [
        {"document_type": kind, "alias": alias, "creation_time": created, "active": active}
        for kind, alias, created, active in (
            ("e-Fatura", "urn:mail:eskigb@x", "2020", False),
            ("e-Fatura", "urn:mail:defaultpk@x", "2026", True),
            ("e-Fatura", "urn:mail:gibgb@x", "2024", True),
            ("e-İrsaliye", "urn:mail:defaultpk@x", "2026", True),
        )
    ]
}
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
        ANSWER.clear()

    def _run(self, listed=False):
        frappe.db.set_value(sender_aliases.SETTINGS_DOCTYPE, self.settings, "integrator", "Deneme")
        with (
            patch.object(integrators, "integrators", return_value=REGISTERED),
            patch.object(sender_aliases, "user_list_path", return_value="list" if listed else None),
            patch.object(sender_aliases, "user_details", return_value=LISTED),
        ):
            messages = sender_aliases.update_sender_aliases(self.settings)
        values = frappe.db.get_value(
            sender_aliases.SETTINGS_DOCTYPE, self.settings, ["efatura_sender_alias", "eirsaliye_sender_alias"]
        )
        return tuple(values), messages

    def test_integrator_fills_newest_active_mailboxes(self):
        ANSWER.update({"e-Fatura": ["urn:mail:yenigb@x", "urn:mail:defaultgb@x"], "e-İrsaliye": ["urn:mail:irsaliyegb@x"]})
        values, messages = self._run()
        self.assertEqual(values, ("urn:mail:yenigb@x", "urn:mail:irsaliyegb@x"))
        self.assertTrue(any("Deneme" in m for m in messages), messages)

    def test_active_mailbox_already_set_is_kept(self):
        frappe.db.set_value(sender_aliases.SETTINGS_DOCTYPE, self.settings, "efatura_sender_alias", "urn:mail:defaultgb@x")
        ANSWER.update({"e-Fatura": ["urn:mail:yenigb@x", "urn:mail:defaultgb@x"]})
        values, messages = self._run()
        self.assertEqual(values[0], "urn:mail:defaultgb@x")
        self.assertEqual(len(messages), 1)

    def test_integrator_without_an_answer_changes_nothing(self):
        frappe.db.set_value(sender_aliases.SETTINGS_DOCTYPE, self.settings, "efatura_sender_alias", "urn:mail:defaultgb@x")
        values, messages = self._run()
        self.assertEqual(values, ("urn:mail:defaultgb@x", None))
        self.assertEqual(len(messages), 1)

    def test_gib_list_is_shown_and_only_its_sender_label_is_taken(self):
        values, _messages = self._run(listed=True)
        self.assertEqual(values, ("urn:mail:gibgb@x", None))
        shown = frappe.db.get_value(
            sender_aliases.SETTINGS_DOCTYPE, self.settings, ["gib_efatura_aliases", "gib_eirsaliye_aliases"]
        )
        self.assertEqual(shown, ("urn:mail:defaultpk@x\nurn:mail:gibgb@x", "urn:mail:defaultpk@x"))

    def test_integrator_wins_over_the_gib_list(self):
        ANSWER.update({"e-Fatura": ["urn:mail:entegratorgb@x"]})
        values, _messages = self._run(listed=True)
        self.assertEqual(values[0], "urn:mail:entegratorgb@x")

    def test_fill_needs_the_list_or_an_integrator(self):
        with patch.object(sender_aliases, "user_list_path", return_value=None):
            with self.assertRaises(frappe.ValidationError):
                sender_aliases.fill_sender_aliases(self.settings)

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
        frappe.db.set_value(sender_aliases.SETTINGS_DOCTYPE, self.settings, "integrator", "Deneme")
        with patch.object(sender_aliases.frappe, "enqueue") as enqueue:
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
