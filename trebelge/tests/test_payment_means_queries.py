# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge.outgoing import sales_invoice

MODES = [
    frappe._dict(name="Havale", type="Bank", gib_payment_means="42"),
    frappe._dict(name="Nakit", type="Cash", gib_payment_means="10"),
    frappe._dict(name="Kodsuz", type="Bank", gib_payment_means=None),
]


class TestÖdemeBilgisiSorguları(UnitTestCase):
    def test_modes_are_read_once_and_each_account_once(self):
        rows = [frappe._dict(mode_of_payment=m) for m in ("Havale", "Havale", "Nakit", "Kodsuz", None, "Havale")]
        si = frappe._dict(is_return=0, is_pos=0, payment_schedule=rows, payments=[])
        with (
            patch.object(sales_invoice.frappe, "get_all", return_value=MODES) as get_all,
            patch.object(sales_invoice.frappe.db, "get_value") as get_value,
            patch.object(sales_invoice, "_payee_account", return_value="IBAN") as payee,
            patch.object(sales_invoice, "_record", side_effect=lambda _doctype, values: tuple(values.values())),
            patch.object(sales_invoice, "validate_for_production"),
        ):
            self.assertEqual(sales_invoice._payment_means(si), [("42", "IBAN"), ("10", None)])
        get_all.assert_called_once()
        self.assertEqual(get_all.call_args.kwargs["filters"], {"name": ["in", ["Havale", "Kodsuz", "Nakit"]]})
        get_value.assert_not_called()
        payee.assert_called_once_with(si, "Havale")

    def test_no_modes_no_query(self):
        si = frappe._dict(is_return=0, is_pos=0, payment_schedule=[frappe._dict(mode_of_payment=None)], payments=[])
        with patch.object(sales_invoice.frappe, "get_all") as get_all:
            self.assertEqual(sales_invoice._payment_means(si), [])
        get_all.assert_not_called()
