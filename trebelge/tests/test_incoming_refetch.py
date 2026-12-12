"""Gelen e-Belgeleri Yeniden Al (trebelge.incoming_refetch)."""

import datetime
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import hooks, incoming_refetch
from trebelge.integrators import Integrator, Refetched


class FakeIntegrator(Integrator):
    label = "Deneme"
    incoming_types = ("e-Fatura", "e-İrsaliye")
    result = Refetched(listed=12, added=3)

    def refetch_incoming(self, document_type, start_date):
        self.asked = (document_type, start_date)
        return self.result


class TestRefetch(UnitTestCase):
    def call(self, integrator, start="2026-12-01"):
        with (
            patch.object(incoming_refetch, "_check") as check,
            patch.object(incoming_refetch, "integrator_by_id", return_value=integrator) as by_id,
            patch.object(incoming_refetch, "today", return_value="2026-12-05"),
            patch.object(incoming_refetch.frappe, "enqueue") as enqueue,
        ):
            message = incoming_refetch.refetch("ABC Ltd.", "deneme", "e-Fatura", start)
        check.assert_called_once_with("ABC Ltd.")
        by_id.assert_called_with("ABC Ltd.", "deneme")  # the integrator whose settings the button is on
        return message, enqueue

    def test_queues_one_job_per_company_and_type(self):
        _message, enqueue = self.call(FakeIntegrator("ABC Ltd."))
        kwargs = enqueue.call_args.kwargs
        self.assertEqual(enqueue.call_args.args, ("trebelge.incoming_refetch.run",))
        self.assertEqual(
            (kwargs["company"], kwargs["integrator"], kwargs["document_type"], kwargs["start_date"]), ("ABC Ltd.", "deneme", "e-Fatura", "2026-12-01")
        )
        self.assertEqual(kwargs["job_id"], "trebelge_refetch::ABC Ltd.::deneme::e-Fatura")
        self.assertTrue(kwargs["deduplicate"])

    def test_refused_for_an_unsupported_type_or_a_future_date(self):
        class NoIncoming(Integrator):
            pass

        with self.assertRaises(frappe.ValidationError):
            self.call(NoIncoming("ABC Ltd."))
        with self.assertRaises(frappe.ValidationError):
            self.call(FakeIntegrator("ABC Ltd."), start="2026-12-06")

    def test_document_types_are_the_integrators(self):
        with patch.object(incoming_refetch, "_check"), patch.object(incoming_refetch, "integrator_by_id", return_value=FakeIntegrator("ABC Ltd.")):
            self.assertEqual(incoming_refetch.document_types("ABC Ltd.", "deneme"), ["e-Fatura", "e-İrsaliye"])

    def test_only_those_who_may_change_the_company_settings(self):
        settings = MagicMock(company="ABC Ltd.")
        with (
            patch.object(incoming_refetch.frappe.db, "get_value", return_value="ABC Ltd."),
            patch.object(incoming_refetch.frappe, "get_doc", return_value=settings) as get_doc,
        ):
            incoming_refetch._check("ABC Ltd.")
        get_doc.assert_called_once_with("TR GIB eBelge Company Settings", "ABC Ltd.")
        settings.check_permission.assert_called_once_with("write")
        with patch.object(incoming_refetch.frappe.db, "get_value", return_value=None), self.assertRaises(frappe.ValidationError):
            incoming_refetch._check("Ayarı olmayan")


class TestRun(UnitTestCase):
    def run_job(self, integrator):
        with (
            patch.object(incoming_refetch, "integrator_by_id", return_value=integrator),
            patch.object(incoming_refetch.frappe, "publish_realtime") as publish,
            patch.object(incoming_refetch.frappe, "get_doc", return_value=MagicMock()) as get_doc,
            patch.object(incoming_refetch.frappe, "log_error") as log_error,
        ):
            incoming_refetch.run("ABC Ltd.", "deneme", "e-Fatura", "2026-12-01", "muhasebe@example.com")
        message = publish.call_args.args[1]
        self.assertEqual(publish.call_args.kwargs["user"], "muhasebe@example.com")
        self.assertEqual(get_doc.call_args.args[0]["for_user"], "muhasebe@example.com")
        return message, log_error

    def test_the_integrator_is_asked_from_the_date_and_the_user_told(self):
        integrator = FakeIntegrator("ABC Ltd.")
        message, _log = self.run_job(integrator)
        self.assertEqual(integrator.asked, ("e-Fatura", datetime.date(2026, 12, 1)))
        self.assertEqual(message["indicator"], "green")
        self.assertIn("12", message["message"])
        self.assertIn("3", message["message"])

    def test_failures_and_incomplete_days_are_reported(self):
        integrator = FakeIntegrator("ABC Ltd.")
        integrator.result = Refetched(listed=100, added=90, failed=2, incomplete_days=["2026-12-02"])
        message, _log = self.run_job(integrator)
        self.assertEqual(message["indicator"], "orange")
        self.assertIn("2026-12-02", message["message"])

    def test_an_integrator_error_is_logged_and_reported(self):
        class Broken(FakeIntegrator):
            def refetch_incoming(self, document_type, start_date):
                raise ConnectionError("down")

        message, log_error = self.run_job(Broken("ABC Ltd."))
        log_error.assert_called_once()
        self.assertEqual(message["indicator"], "red")


class TestWiring(UnitTestCase):
    def test_the_dialog_is_trebelges_the_button_the_integrators(self):
        import os

        base = os.path.dirname(incoming_refetch.__file__)
        with open(os.path.join(base, "public", "js", "refetch_dialog.js"), encoding="utf-8") as handle:
            self.assertIn("trebelge.incoming_refetch.refetch", handle.read())
        path = os.path.join(base, "trebelge", "doctype", "tr_gib_ebelge_company_settings", "tr_gib_ebelge_company_settings.js")
        with open(path, encoding="utf-8") as handle:
            self.assertNotIn("Gelen e-Belgeleri Yeniden Al", handle.read())  # on the integrator's settings (user, 11 Dec 2026)
        scripts = [s for v in hooks.doctype_list_js.values() for s in (v if isinstance(v, list) else [v])]
        self.assertNotIn("public/js/refetch_list.js", scripts)

    def test_an_integrator_without_receiving_refuses(self):
        with self.assertRaises(NotImplementedError):
            Integrator("ABC Ltd.").refetch_incoming("e-Fatura", datetime.date(2026, 12, 1))
        self.assertEqual(Integrator.incoming_types, ())
