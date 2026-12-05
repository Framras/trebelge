"""ERPNext records bound to GİB code-list entries (trebelge.bindings)."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import bindings, hooks


def entry(doctype, name, rows=(), **values):
    doc = frappe._dict(doctype=doctype, name=name, **values)
    doc.erpnext_records = [
        frappe._dict(idx=i, reference_doctype=d, reference_name=n, is_default=default)
        for i, (d, n, default) in enumerate(rows, 1)
    ]
    return doc


class TestValidate(UnitTestCase):
    def validate(self, doc, bound_elsewhere=None):
        with patch.object(bindings.frappe.db, "get_value", return_value=bound_elsewhere) as get_value:
            bindings.validate(doc)
        return get_value

    def test_many_records_share_one_code(self):
        self.validate(entry("UBL TR Unitcodes", "C62", [("UOM", "Adet", 1), ("UOM", "Nos", 0)]))

    def test_a_record_is_bound_once_per_list(self):
        with self.assertRaisesRegex(frappe.ValidationError, "H87"):
            self.validate(entry("UBL TR Unitcodes", "C62", [("UOM", "Adet", 0)]), bound_elsewhere="H87")

    def test_the_same_record_twice_in_one_entry(self):
        with self.assertRaises(frappe.ValidationError):
            self.validate(entry("UBL TR Unitcodes", "C62", [("UOM", "Adet", 0), ("UOM", "Adet", 0)]))

    def test_only_the_lists_doctype(self):
        with self.assertRaises(frappe.ValidationError):
            self.validate(entry("UBL TR Paymentmeanscode", "42", [("UOM", "Adet", 0)]))

    def test_one_default(self):
        with self.assertRaises(frappe.ValidationError):
            self.validate(entry("UBL TR Unitcodes", "C62", [("UOM", "Adet", 1), ("UOM", "Nos", 1)]))

    def test_one_to_one_lists(self):
        get_value = self.validate(entry("UBL TR CurrencyCode", "TRY", currency="TRY"))
        self.assertEqual(get_value.call_args.args[1], {"currency": "TRY", "name": ["!=", "TRY"]})
        with self.assertRaises(frappe.ValidationError):
            self.validate(entry("UBL TR Country", "CTR", country="Türkiye"), bound_elsewhere="TR")


class TestResolution(UnitTestCase):
    def test_code_for_a_bound_record(self):
        with patch.object(bindings.frappe.db, "get_value", return_value="C62") as get_value:
            self.assertEqual(bindings.code_for("UBL TR Unitcodes", "UOM", "Nos"), "C62")
        self.assertEqual(
            get_value.call_args.args[1],
            {"parenttype": "UBL TR Unitcodes", "parentfield": "erpnext_records", "reference_doctype": "UOM", "reference_name": "Nos"},
        )

    def test_code_for_other_doctypes_and_empty_names(self):
        with patch.object(bindings.frappe.db, "get_value") as get_value:
            self.assertIsNone(bindings.code_for("UBL TR Unitcodes", "Item", "Nos"))
            self.assertIsNone(bindings.code_for("UBL TR Unitcodes", "UOM", None))
            self.assertIsNone(bindings.code_for("UBL TR CurrencyCode", "Country", "TRY"))
        get_value.assert_not_called()

    def test_code_for_one_to_one_and_an_ambiguous_binding(self):
        with patch.object(bindings.frappe, "get_all", return_value=["TR"]):
            self.assertEqual(bindings.code_for("UBL TR Country", "Country", "Türkiye"), "TR")
        with patch.object(bindings.frappe, "get_all", return_value=["AN", "TR"]):
            with self.assertRaisesRegex(frappe.ValidationError, "AN, TR"):
                bindings.code_for("UBL TR Country", "Country", "Türkiye")

    def test_record_for_takes_the_default_first(self):
        with patch.object(bindings.frappe, "get_all", return_value=[frappe._dict(reference_name="Adet", is_default=1)]) as get_all:
            self.assertEqual(bindings.record_for("UBL TR Unitcodes", "C62"), "Adet")
        self.assertEqual(get_all.call_args.kwargs["order_by"], "is_default desc, idx asc")
        with patch.object(bindings.frappe, "get_all", return_value=[]):
            self.assertIsNone(bindings.record_for("UBL TR Unitcodes", "XYZ"))

    def test_record_for_one_to_one(self):
        with patch.object(bindings.frappe.db, "get_value", return_value="TRY") as get_value:
            self.assertEqual(bindings.record_for("UBL TR CurrencyCode", "TRY"), "TRY")
        get_value.assert_called_once_with("UBL TR CurrencyCode", "TRY", "currency")

    def test_closed_codes_still_resolve(self):
        """A bound code with Devre Dışı / Standart Dışı is returned: production refuses it with that reason."""
        with patch.object(bindings.frappe.db, "get_value", return_value="OLD") as get_value:
            bindings.code_for("UBL TR Unitcodes", "UOM", "Nos")
        self.assertNotIn("disabled", get_value.call_args.args[1])


class TestWiring(UnitTestCase):
    def test_every_bound_list_validates(self):
        for doctype in [*bindings.BOUND, *bindings.SINGLE]:
            self.assertEqual(hooks.doc_events[doctype]["validate"], "trebelge.bindings.validate")
        for doctype in bindings.BOUND:
            self.assertEqual(hooks.doctype_js[doctype], "public/js/code_list_bindings.js")

    def test_the_doctypes_carry_the_bindings(self):
        import json
        import os

        def fields(doctype):
            folder = frappe.scrub(doctype)
            path = os.path.join(os.path.dirname(bindings.__file__), "trebelge", "doctype", folder, f"{folder}.json")
            with open(path, encoding="utf-8") as handle:
                return {f["fieldname"]: f for f in json.load(handle)["fields"]}

        for doctype in bindings.BOUND:
            self.assertEqual(fields(doctype)["erpnext_records"]["options"], bindings.BINDING, doctype)
        for doctype, (field, erpnext) in bindings.SINGLE.items():
            self.assertEqual(fields(doctype)[field]["options"], erpnext, doctype)
        child = fields(bindings.BINDING)
        self.assertEqual(child["reference_name"]["options"], "reference_doctype")
