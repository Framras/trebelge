"""C3a: units through the code list's bindings (UBL TR Unitcodes → ERPNext Kayıtları)."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import bindings, incoming_purchase
from trebelge.outgoing import sales_invoice
from trebelge.patches.v16 import bind_units

ITEM = frappe._dict(uom="Adet", idx=3)


class TestOutgoing(UnitTestCase):
    def test_the_bound_code_is_written_and_checked(self):
        with (
            patch.object(sales_invoice, "code_for", return_value="C62") as code_for,
            patch.object(sales_invoice, "validate_for_production") as validate,
        ):
            self.assertEqual(sales_invoice._unit_code(ITEM), "C62")
        code_for.assert_called_once_with("UBL TR Unitcodes", "UOM", "Adet")
        validate.assert_called_once_with("UnitCode", "C62")

    def test_an_unbound_unit_is_refused(self):
        with patch.object(sales_invoice, "code_for", return_value=None):
            with self.assertRaisesRegex(frappe.ValidationError, "Adet birimi"):
                sales_invoice._unit_code(ITEM)

    def test_common_code_is_no_longer_read(self):
        with (
            patch.object(sales_invoice, "code_for", return_value="C62"),
            patch.object(sales_invoice, "validate_for_production"),
            patch.object(sales_invoice.frappe.db, "get_value") as get_value,
        ):
            sales_invoice._unit_code(ITEM)
        get_value.assert_not_called()


class TestIncoming(UnitTestCase):
    def test_a_received_code_is_read_into_its_bound_uom(self):
        with patch.object(incoming_purchase, "record_for", return_value="Adet") as record_for:
            self.assertEqual(incoming_purchase._uom("C62"), "Adet")
        record_for.assert_called_once_with("UBL TR Unitcodes", "C62")


class TestPatch(UnitTestCase):
    def run_patch(self, uoms, used, stored_codes):
        def get_all(doctype, **kwargs):
            if doctype == "UOM":
                return [frappe._dict(name=n, common_code=c) for n, c in uoms]
            return [(uom, n) for uom, n in used.items()] if doctype == "Sales Invoice Item" else []

        with (
            patch.object(bind_units.frappe, "get_all", side_effect=get_all),
            patch.object(bind_units.frappe.db, "exists", side_effect=lambda dt, code: code in stored_codes),
            patch.object(bind_units.frappe, "get_doc") as get_doc,
            patch.object(bind_units, "bind") as bind,
        ):
            bind_units.execute()
        return [c.args for c in bind.call_args_list], get_doc

    def test_several_uoms_on_one_code_most_used_first(self):
        calls, get_doc = self.run_patch(
            [("Nos", "C62"), ("Unit", "C62"), ("Adet", "C62 "), ("Meter", "MTR"), ("Boş", "  ")],
            {"Adet": 40, "Meter": 3},
            {"C62", "MTR"},
        )
        self.assertEqual(
            calls,
            [("UBL TR Unitcodes", "C62", "UOM", ["Adet", "Nos", "Unit"]), ("UBL TR Unitcodes", "MTR", "UOM", ["Meter"])],
        )
        get_doc.assert_not_called()

    def test_a_missing_code_entry_is_created_as_the_builder_did(self):
        _calls, get_doc = self.run_patch([("Koli", "XBX")], {}, set())
        get_doc.assert_called_once_with({"doctype": "UBL TR Unitcodes", "unitcode": "XBX", "unitcodename": "Koli", "type": "UNECE Rec.20"})


class TestBind(UnitTestCase):
    def test_bind_skips_records_bound_in_the_list_and_saves_once(self):
        doc = frappe._dict(append=lambda *a: rows.append(a), save=lambda **k: saves.append(k))
        rows, saves = [], []
        with (
            patch.object(bindings.frappe, "get_doc", return_value=doc),
            patch.object(bindings, "code_for", side_effect=lambda cl, dt, name: "H87" if name == "Nos" else None),
        ):
            self.assertEqual(bindings.bind("UBL TR Unitcodes", "C62", "UOM", ["Adet", "Nos"]), ["Adet"])
        self.assertEqual(rows, [("erpnext_records", {"reference_doctype": "UOM", "reference_name": "Adet"})])
        self.assertEqual(len(saves), 1)
        with patch.object(bindings.frappe, "get_doc", return_value=doc), patch.object(bindings, "code_for", return_value="C62"):
            self.assertEqual(bindings.bind("UBL TR Unitcodes", "C62", "UOM", ["Adet"]), [])
        self.assertEqual(len(saves), 1)
