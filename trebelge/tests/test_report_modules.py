# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Frappe runs a report from the folder its name scrubs to; a name whose letters scrub to another folder
(Turkish ı, İ) cannot run (live, 18.12.2026: "Reddedilen Faturaların İrsaliyeleri")."""

import json
from pathlib import Path

import frappe
from frappe.tests import UnitTestCase

REPORTS = Path(frappe.get_app_path("trebelge", "trebelge", "report"))


class TestReportModules(UnitTestCase):
	def test_every_report_name_finds_its_folder(self):
		for path in REPORTS.glob("*/*.json"):
			name = json.loads(path.read_text(encoding="utf-8"))["name"]
			with self.subTest(report=name):
				self.assertEqual(frappe.scrub(name), path.parent.name)
