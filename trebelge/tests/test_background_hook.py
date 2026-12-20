# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Another app's work on trebelge's background runner (hook ``trebelge_background_works``)."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from trebelge import background

DONE: list[str] = []


def step(cursor: str) -> str | None:
    """Two records, one a call."""
    DONE.append(cursor)
    return {"": "1", "1": "2"}.get(cursor)


def hooks(name=None, *args, **kwargs):
    return {"other_app_work": [f"{__name__}.step"]} if name == "trebelge_background_works" else original(name, *args, **kwargs)


original = frappe.get_hooks


class TestBackgroundHook(IntegrationTestCase):
    def setUp(self):
        frappe.db.set_global(background.KEY, None)
        DONE.clear()
        for patcher in (patch("frappe.db.commit"), patch.object(background.frappe, "get_hooks", side_effect=hooks)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_an_apps_work_is_recorded_and_run_to_the_end(self):
        background.add("other_app_work")
        self.assertEqual(background.pending_work(), {"other_app_work": ""})

        background.run()

        self.assertEqual(DONE, ["", "1", "2"])
        self.assertEqual(background.pending_work(), {})

    def test_unknown_work_is_refused(self):
        with self.assertRaises(frappe.ValidationError):
            background.add("nobody_registered_this")


def hooks_without_other_apps(name=None, default="_KEEP_DEFAULT_LIST", app_name=None):
    """As frappe answers where no installed app has the hook: the default, or an empty list."""
    if name == "trebelge_background_works":
        return [] if default == "_KEEP_DEFAULT_LIST" else default
    return original(name, default, app_name)


class TestNoOtherApp(IntegrationTestCase):
    """A site with trebelge but no integrator app."""

    def setUp(self):
        frappe.db.set_global(background.KEY, None)
        patcher = patch.object(background.frappe, "get_hooks", side_effect=hooks_without_other_apps)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_trebelges_own_work_is_recorded(self):
        background.add("exemption_categories")

        self.assertEqual(background.pending_work(), {"exemption_categories": ""})
        self.assertEqual(background.works(), background.WORKS)
