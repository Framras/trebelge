# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import json
from pathlib import Path

from frappe.tests import UnitTestCase

CUSTOM_DIR = Path(__file__).resolve().parents[1] / "trebelge" / "custom"


class TestCustomizations(UnitTestCase):
    def test_no_property_setters_on_standard_doctypes(self):
        """trebelge adds fields only; how a site shows or requires standard fields is the site's choice."""
        index = ("File", "content_hash", "search_index")  # an index only (patch index_file_content_hash)
        files = sorted(CUSTOM_DIR.glob("*.json"))
        self.assertTrue(files)
        for path in files:
            with self.subTest(file=path.name):
                setters = json.loads(path.read_text(encoding="utf-8")).get("property_setters") or []
                self.assertEqual([s for s in setters if (s["doc_type"], s["field_name"], s["property"]) != index], [])
