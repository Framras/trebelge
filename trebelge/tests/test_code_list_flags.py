"""The two flags on GİB code lists: "Devre Dışı" (the user's) and "Standart Dışı" (ours)."""

import json
import os
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import codelists, hooks


class FakeTable:
    """Stored rows of one code list: name -> {"disabled", "standard_disabled"}."""

    def __init__(self, rows):
        self.rows = rows

    def get_all(self, doctype, filters=None, pluck=None, **kwargs):
        names = []
        for name, row in self.rows.get(doctype, {}).items():
            if filters and "standard_disabled" in filters and row["standard_disabled"] != filters["standard_disabled"]:
                continue
            if filters and "name" in filters and name not in filters["name"][1]:
                continue
            names.append(name)
        return names


class TestSyncStandardDisabled(UnitTestCase):
    def run_sync(self, rows, withdrawn):
        updates = []

        class Query:
            def __init__(self, doctype):
                self.doctype, self.value = doctype, None

            def set(self, field, value):
                self.value = value
                return self

            def where(self, condition):
                self.condition = condition
                return self

            def run(self):
                for name in rows[self.doctype]:
                    if f"'{name}'" in str(self.condition):
                        updates.append((self.doctype, name, "standard_disabled", self.value))
                        rows[self.doctype][name]["standard_disabled"] = self.value

        table = FakeTable(rows)
        with (
            patch.object(codelists, "withdrawn_codes", return_value=withdrawn),
            patch.object(codelists, "_add_withdrawn"),
            patch.object(codelists.frappe, "get_all", side_effect=table.get_all),
            patch.object(codelists.frappe.qb, "update", side_effect=lambda t: Query(t._table_name.removeprefix("tab"))),
        ):
            codelists.sync_standard_disabled()
        return updates

    def test_marks_withdrawn_and_clears_reinstated_but_never_touches_disabled(self):
        rows = {
            "UBL TR Unitcodes": {
                "OLD": {"disabled": 0, "standard_disabled": 0},
                "BACK": {"disabled": 1, "standard_disabled": 1},
                "C62": {"disabled": 1, "standard_disabled": 0},
            }
        }
        updates = self.run_sync(rows, {"UBL TR Unitcodes": {"OLD", "GONE"}})
        self.assertEqual(
            sorted(updates),
            [
                ("UBL TR Unitcodes", "BACK", "standard_disabled", 0),
                ("UBL TR Unitcodes", "OLD", "standard_disabled", 1),
            ],
        )
        self.assertEqual([row["disabled"] for row in rows["UBL TR Unitcodes"].values()], [0, 1, 1])

    def test_a_second_run_changes_nothing(self):
        rows = {"UBL TR Unitcodes": {"OLD": {"disabled": 0, "standard_disabled": 1}}}
        self.assertEqual(self.run_sync(rows, {"UBL TR Unitcodes": {"OLD"}}), [])


class TestProduction(UnitTestCase):
    def check(self, usable):
        with (
            patch.object(codelists, "is_known", return_value=True),
            patch.object(codelists.frappe.db, "exists", return_value=usable) as exists,
        ):
            codelists.validate_for_production("PaymentMeansCode", "42")
        return exists

    def test_a_flagged_code_is_not_produced(self):
        with self.assertRaises(frappe.ValidationError):
            self.check(usable=False)

    def test_a_usable_code_is_produced_and_both_flags_are_checked(self):
        exists = self.check(usable=True)
        exists.assert_called_once_with(
            "UBL TR Paymentmeanscode", {"name": "42", "disabled": 0, "standard_disabled": 0}
        )

    def test_withholding_codes_are_checked_by_code(self):
        with (
            patch.object(codelists, "is_known", return_value=True),
            patch.object(codelists.frappe.db, "exists", return_value=True) as exists,
        ):
            codelists.is_usable("WithholdingTaxCode", " 603 ")
        exists.assert_called_once_with("UBL TR Withholdingtaxcode", {"code": "603", "disabled": 0, "standard_disabled": 0})

    def test_reading_only_logs_a_flagged_code(self):
        with (
            patch.object(codelists, "is_known", return_value=True),
            patch.object(codelists, "is_usable", return_value=False),
            patch.object(codelists.frappe, "logger") as logger,
        ):
            codelists.warn_on_read("UnitCode", "OLD")
        self.assertIn("standart dışı", logger.return_value.warning.call_args.args[0])


class TestSearchAndShipping(UnitTestCase):
    def test_search_offers_only_usable_codes(self):
        with patch.object(codelists.frappe, "get_list", return_value=[]) as get_list:
            codelists.search("UBL TR Unitcodes", "adet", "name", 0, 20, {})
        kwargs = get_list.call_args.kwargs
        self.assertEqual((kwargs["filters"]["disabled"], kwargs["filters"]["standard_disabled"]), (0, 0))
        self.assertIn(["name", "like", "%adet%"], kwargs["or_filters"])

    def test_search_refuses_other_doctypes(self):
        with self.assertRaises(frappe.ValidationError):
            codelists.search("User", "", "name", 0, 20, {})

    def test_every_code_list_has_the_search_and_both_flags(self):
        self.assertEqual(set(hooks.standard_queries), set(codelists.CODE_LIST_DOCTYPES))
        self.assertIn("trebelge.codelists.sync_standard_disabled", hooks.after_migrate)
        for doctype in codelists.CODE_LIST_DOCTYPES:
            folder = frappe.scrub(doctype)
            path = os.path.join(os.path.dirname(codelists.__file__), "trebelge", "doctype", folder, f"{folder}.json")
            with open(path, encoding="utf-8") as handle:
                fields = {f["fieldname"]: f for f in json.load(handle)["fields"]}
            self.assertEqual(fields["disabled"]["fieldtype"], "Check", doctype)
            self.assertTrue(fields["standard_disabled"]["read_only"], doctype)

    def test_withdrawn_codes_are_not_in_gib_current_lists(self):
        # Per DocType: TRL, the lira's withdrawn code, is also a current unit code.
        lists = codelists.gib_code_lists()
        for doctype, codes in codelists.withdrawn_codes().items():
            self.assertIn(doctype, codelists.CODE_LIST_DOCTYPES)
            current = {
                code
                for list_name, (list_doctype, _field) in codelists.GIB_CODE_LISTS.items()
                if list_doctype == doctype
                for code in lists.get(list_name, [])
            }
            self.assertTrue(current, doctype)
            self.assertFalse(codes & current, doctype)
