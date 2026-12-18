# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import bindings
from trebelge.outgoing import sales_invoice
from trebelge.patches.v16 import bind_payment_means

CODES = {"Havale": "42", "Nakit": "10"}  # "Kodsuz" is bound to no code
TYPES = [("Havale", "Bank"), ("Nakit", "Cash")]


class TestÖdemeBilgisiSorguları(UnitTestCase):
    def test_codes_and_types_are_read_once_and_each_account_once(self):
        rows = [frappe._dict(mode_of_payment=m) for m in ("Havale", "Havale", "Nakit", "Kodsuz", None, "Havale")]
        si = frappe._dict(is_return=0, is_pos=0, payment_schedule=rows, payments=[])
        with (
            patch.object(sales_invoice, "codes_for", return_value=CODES) as codes_for,
            patch.object(sales_invoice.frappe, "get_all", return_value=TYPES) as get_all,
            patch.object(sales_invoice.frappe.db, "get_value") as get_value,
            patch.object(sales_invoice, "_payee_accounts", return_value=["IBAN"]) as payee,
            patch.object(sales_invoice, "_record", side_effect=lambda _doctype, values: tuple(values.values())),
            patch.object(sales_invoice, "validate_for_production") as validate,
        ):
            self.assertEqual(sales_invoice._payment_means(si), [("42", None, None, "IBAN"), ("10", None, None, None)])
        codes_for.assert_called_once_with("UBL TR Paymentmeanscode", "Mode of Payment", ["Havale", "Kodsuz", "Nakit"])
        get_all.assert_called_once()
        self.assertNotIn("gib_payment_means", get_all.call_args.kwargs["fields"])
        get_value.assert_not_called()
        payee.assert_called_once_with(si, "Havale")
        self.assertEqual({c.args for c in validate.call_args_list}, {("PaymentMeansCode", "42"), ("PaymentMeansCode", "10")})

    def test_no_modes_no_query(self):
        si = frappe._dict(is_return=0, is_pos=0, payment_schedule=[frappe._dict(mode_of_payment=None)], payments=[])
        with patch.object(sales_invoice.frappe, "get_all") as get_all:
            self.assertEqual(sales_invoice._payment_means(si), [])
        get_all.assert_not_called()

    def test_unbound_modes_are_not_written(self):
        si = frappe._dict(is_return=0, is_pos=0, payment_schedule=[frappe._dict(mode_of_payment="Kodsuz")], payments=[])
        with patch.object(sales_invoice, "codes_for", return_value={}), patch.object(sales_invoice.frappe, "get_all") as get_all:
            self.assertEqual(sales_invoice._payment_means(si), [])
        get_all.assert_not_called()


class TestCodesFor(UnitTestCase):
    def test_one_query_for_several_records(self):
        with patch.object(bindings.frappe, "get_all", return_value=[("Havale", "42")]) as get_all:
            self.assertEqual(bindings.codes_for("UBL TR Paymentmeanscode", "Mode of Payment", ["Havale", "Nakit"]), {"Havale": "42"})
        self.assertEqual(get_all.call_args.kwargs["filters"]["reference_name"], ["in", ["Havale", "Nakit"]])
        with patch.object(bindings.frappe, "get_all") as get_all:
            self.assertEqual(bindings.codes_for("UBL TR Paymentmeanscode", "UOM", ["Adet"]), {})
            self.assertEqual(bindings.codes_for("UBL TR Paymentmeanscode", "Mode of Payment", []), {})
        get_all.assert_not_called()


class TestPatch(UnitTestCase):
    def test_modes_are_bound_to_their_code(self):
        modes = [frappe._dict(name="Havale", gib_payment_means="42"), frappe._dict(name="EFT", gib_payment_means="42"), frappe._dict(name="Eski", gib_payment_means="ZZZ")]
        with (
            patch.object(bind_payment_means.frappe.db, "has_column", return_value=True),
            patch.object(bind_payment_means.frappe, "get_all", return_value=modes),
            patch.object(bind_payment_means.frappe.db, "exists", side_effect=lambda dt, code: code == "42"),
            patch.object(bind_payment_means, "bind") as bind,
        ):
            bind_payment_means.execute()
        bind.assert_called_once_with("UBL TR Paymentmeanscode", "42", "Mode of Payment", ["Havale", "EFT"])

    def test_nothing_when_the_field_is_gone(self):
        with patch.object(bind_payment_means.frappe.db, "has_column", return_value=False), patch.object(bind_payment_means, "bind") as bind:
            bind_payment_means.execute()
        bind.assert_not_called()
