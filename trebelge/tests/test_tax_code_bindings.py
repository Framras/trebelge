"""C3c: exemption and withholding codes through the code lists' bindings (Item Tax Template)."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import incoming_taxes
from trebelge.outgoing import sales_invoice
from trebelge.patches.v16 import bind_tax_codes

class FakeInvoice:
    items = [frappe._dict(name="r1", item_tax_template="İstisna"), frappe._dict(name="r2", item_tax_template=None)]


SI = FakeInvoice()


def codes(by_list):
    return lambda code_list, doctype, names: {n: c for n, c in by_list.get(code_list, {}).items() if n in names}


class TestOutgoing(UnitTestCase):
    def test_exemption_from_the_binding_and_checked(self):
        detail = frappe._dict(name="301", taxexemptionreasoncodename="Mal ihracatı", invoicetypecode="ISTISNA")
        with (
            patch.object(sales_invoice, "codes_for", side_effect=codes({"UBL TR TaxExemptionReasonCode": {"İstisna": "301"}})) as codes_for,
            patch.object(sales_invoice.frappe, "get_all", return_value=[detail]),
            patch.object(sales_invoice, "validate_for_production") as validate,
        ):
            self.assertEqual(sales_invoice._exemptions(SI), {"r1": {"code": "301", "name": "Mal ihracatı", "family": "ISTISNA", "types": {"0015"}}})  # no tax named: KDV's (S7)
        codes_for.assert_called_once_with("UBL TR TaxExemptionReasonCode", "Item Tax Template", ["İstisna"])
        validate.assert_called_once_with("TaxExemptionReasonCode", "301")

    def test_no_binding_no_exemption(self):
        with patch.object(sales_invoice, "codes_for", return_value={}), patch.object(sales_invoice.frappe, "get_all") as get_all:
            self.assertEqual(sales_invoice._exemptions(SI), {})
            self.assertEqual(sales_invoice._withholdings(SI), {})
        get_all.assert_not_called()

    def test_withholding_from_the_binding(self):
        detail = frappe._dict(name="603-70", code="603", percent=70, disabled=0, standard_disabled=0)
        with (
            patch.object(sales_invoice, "codes_for", return_value={"İstisna": "603-70"}),
            patch.object(sales_invoice.frappe, "get_all", return_value=[detail]),
        ):
            self.assertEqual(sales_invoice._withholdings(SI), {"r1": {"code": "603", "percent": 70.0}})

    def test_a_closed_withholding_entry_is_refused(self):
        for flag in ("disabled", "standard_disabled"):
            detail = frappe._dict(name="603-70", code="603", percent=70, disabled=0, standard_disabled=0)
            detail[flag] = 1
            with (
                self.subTest(flag),
                patch.object(sales_invoice, "codes_for", return_value={"İstisna": "603-70"}),
                patch.object(sales_invoice.frappe, "get_all", return_value=[detail]),
                self.assertRaisesRegex(frappe.ValidationError, "603-70"),
            ):
                sales_invoice._withholdings(SI)


class TestIncoming(UnitTestCase):
    def test_templates_carry_their_bound_withholding_code(self):
        templates = [frappe._dict(name="Tevkifatlı"), frappe._dict(name="KDV 20")]
        with (
            patch.object(incoming_taxes.frappe, "get_all", side_effect=[templates, []]) as get_all,
            patch("trebelge.tax_direction.purchase_templates", return_value=set()),
            patch.object(incoming_taxes, "codes_for", return_value={"Tevkifatlı": "603-70"}) as codes_for,
        ):
            result = incoming_taxes._templates("ABC")
        self.assertEqual([t.withholding_code for t in result], ["603-70", None])
        self.assertNotIn("gib_withholding_code", get_all.call_args_list[0].kwargs["fields"])
        codes_for.assert_called_once_with("UBL TR Withholdingtaxcode", "Item Tax Template", ["Tevkifatlı", "KDV 20"])


class TestPatch(UnitTestCase):
    def test_templates_are_bound_in_both_lists(self):
        rows = {
            "gib_tax_exemption_reason": [frappe._dict(name="İhracat", gib_tax_exemption_reason="301"), frappe._dict(name="İhracat 2", gib_tax_exemption_reason="301")],
            "gib_withholding_code": [frappe._dict(name="Tevkifat", gib_withholding_code="603-70"), frappe._dict(name="Eski", gib_withholding_code="999-10")],
        }
        with (
            patch.object(bind_tax_codes.frappe.db, "has_column", return_value=True),
            patch.object(bind_tax_codes.frappe, "get_all", side_effect=lambda dt, filters, **k: rows[next(iter(filters))]),
            patch.object(bind_tax_codes.frappe.db, "exists", side_effect=lambda dt, code: code != "999-10"),
            patch.object(bind_tax_codes, "bind") as bind,
        ):
            bind_tax_codes.execute()
        self.assertEqual(
            [c.args for c in bind.call_args_list],
            [
                ("UBL TR TaxExemptionReasonCode", "301", "Item Tax Template", ["İhracat", "İhracat 2"]),
                ("UBL TR Withholdingtaxcode", "603-70", "Item Tax Template", ["Tevkifat"]),
            ],
        )
