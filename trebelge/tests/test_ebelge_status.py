""""e-Belge Durumu" follows the document's newest sending record (trebelge.ebelge_status)."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import ebelge_status, hooks

CUSTOM = Path(__file__).resolve().parents[1] / "trebelge" / "custom"


def record(name="R2", **links):
    doc = frappe._dict({"doctype": "TR GIB Giden e-Belge", "name": name, "status": "Tamamlandı", **links})
    doc.meta = MagicMock(has_field=lambda field: field in links)
    return doc


class TestFollow(UnitTestCase):
    def follow(self, doc, newest):
        with (
            patch.object(ebelge_status.frappe, "get_all", return_value=[newest]),
            patch.object(ebelge_status, "set_status") as set_status,
            # The customs copy has its own tests; with get_all patched, loading a meta would fail.
            patch.object(ebelge_status, "set_customs"),
        ):
            ebelge_status.follow(doc)
        return set_status

    def test_the_newest_record_writes_its_status_on_its_document(self):
        self.follow(record(sales_invoice="SI-1"), "R2").assert_called_once_with("Sales Invoice", "SI-1", "Tamamlandı")
        self.follow(record(stock_entry="STE-1"), "R2").assert_called_once_with("Stock Entry", "STE-1", "Tamamlandı")

    def test_an_older_record_does_not_overwrite_it(self):
        self.follow(record(sales_invoice="SI-1"), "R3").assert_not_called()

    def test_a_record_without_a_document_writes_nothing(self):
        self.follow(record(sales_invoice=None), "R2").assert_not_called()


class TestSetStatus(UnitTestCase):
    def write(self, current, status, has_field=True):
        with (
            patch.object(ebelge_status.frappe, "get_meta", return_value=MagicMock(has_field=lambda f: has_field)),
            patch.object(ebelge_status.frappe.db, "get_value", return_value=current),
            patch.object(ebelge_status.frappe.db, "set_value") as set_value,
        ):
            ebelge_status.set_status("Sales Invoice", "SI-1", status)
        return set_value

    def test_written_without_touching_modified(self):
        self.write("Gönderildi", " Kabul Edildi ").assert_called_once_with(
            "Sales Invoice", "SI-1", "ebelge_status", "Kabul Edildi", update_modified=False
        )

    def test_unchanged_or_no_field_writes_nothing(self):
        self.write("Gönderildi", "Gönderildi").assert_not_called()
        self.write(None, "Gönderildi", has_field=False).assert_not_called()


class TestShipping(UnitTestCase):
    def test_every_document_sent_as_ebelge_has_the_read_only_filterable_field(self):
        for file in ("sales_invoice", "delivery_note", "purchase_invoice", "stock_entry"):
            fields = json.loads((CUSTOM / f"{file}.json").read_text(encoding="utf-8"))["custom_fields"]
            field = next(f for f in fields if f["fieldname"] == "ebelge_status")
            self.assertEqual(
                (field["fieldtype"], field["read_only"], field["allow_on_submit"], field["no_copy"], field["in_standard_filter"]),
                ("Data", 1, 1, 1, 1),
                file,
            )

    def test_trebelges_own_sending_record_is_followed(self):
        self.assertIn("trebelge.ebelge_status.follow", hooks.doc_events["TR GIB Giden e-Belge"]["on_change"])
