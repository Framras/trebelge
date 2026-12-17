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
