# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The tests build their own records. Custom Fields that other apps on the site make mandatory
(a counter on Item, a letter on Customer, ...) are not what they test: such a field is not
required of the records they build. Standard fields and trebelge's own stay mandatory."""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.model.document import Document


def ignore_other_apps_mandatory_fields(case) -> None:
    """For a test class's run (call in setUpClass)."""
    ours = frappe.get_all("Module Def", filters={"app_name": "trebelge"}, pluck="name")
    foreign = {
        (row.dt, row.fieldname)
        for row in frappe.get_all(
            "Custom Field", filters={"reqd": 1, "module": ["not in", ours or [""]]}, fields=["dt", "fieldname"]
        )
    }
    if not foreign:
        return
    original = Document._get_missing_mandatory_fields

    def missing(self):
        return [(field, msg) for field, msg in original(self) if (self.doctype, field) not in foreign]

    patcher = patch.object(Document, "_get_missing_mandatory_fields", missing)
    patcher.start()
    case.addClassCleanup(patcher.stop)
