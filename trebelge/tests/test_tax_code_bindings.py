"""C3c: exemption and withholding codes through the code lists' bindings (Item Tax Template)."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from trebelge import bindings, incoming_taxes
from trebelge.outgoing import sales_invoice
from trebelge.patches.v16 import bind_tax_codes

class FakeInvoice:
    items = [frappe._dict(name="r1", item_tax_template="İstisna"), frappe._dict(name="r2", item_tax_template=None)]

    def get(self, key):
        return {"tax_category": "IHRACAT"}.get(key)


SI = FakeInvoice()


class TestOutgoing(UnitTestCase):
    def test_exemption_of_the_tax_category_is_on_every_line(self):
        detail = frappe._dict(taxexemptionreasoncodename="Mal ihracatı", invoicetypecode="ISTISNA")
        with (
            patch.object(sales_invoice, "code_for", return_value="301") as code_for,
            patch.object(sales_invoice.frappe.db, "get_value", return_value=detail),
            patch.object(sales_invoice, "validate_for_production") as validate,
        ):
            expected = {"code": "301", "name": "Mal ihracatı", "family": "ISTISNA", "types": {"0015"}}  # no tax named: KDV's (S7)
            self.assertEqual(sales_invoice._exemptions(SI), {"r1": expected, "r2": expected})
        code_for.assert_called_once_with("UBL TR TaxExemptionReasonCode", "Tax Category", "IHRACAT")
        validate.assert_called_once_with("TaxExemptionReasonCode", "301")

    def test_no_binding_no_code(self):
        with patch.object(sales_invoice, "code_for", return_value=None), patch.object(sales_invoice, "codes_for", return_value={}):
            self.assertEqual(sales_invoice._exemptions(SI), {})
            self.assertEqual(sales_invoice._withholdings(SI), {})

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
            patch.object(bind_tax_codes, "_bind_exemption") as bind_exemption,
        ):
            bind_tax_codes.execute()
        self.assertEqual(
            [c.args for c in bind.call_args_list],
            [("UBL TR Withholdingtaxcode", "603-70", "Item Tax Template", ["Tevkifat"])],
        )
        bind_exemption.assert_called_once_with("UBL TR TaxExemptionReasonCode", "301", ["İhracat", "İhracat 2"])


class TestExemptionsMoveToCategories(IntegrationTestCase):
    """Background work "exemption_categories"."""

    LIST = "UBL TR TaxExemptionReasonCode"

    def setUp(self):
        self.addCleanup(frappe.db.rollback)
        frappe.db.delete(bindings.BINDING, {"parenttype": self.LIST})
        frappe.db.delete("Item Tax", {"parenttype": ["in", ["Item", "Item Group"]]})
        self.company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.account = frappe.get_all("Account", {"company": self.company, "account_type": "Tax", "is_group": 0}, pluck="name", limit=1)[0]
        self.group = frappe.get_doc({"doctype": "Item Group", "item_group_name": "_Test Muafiyet", "parent_item_group": frappe.db.get_value("Item Group", {"is_group": 1})}).insert(ignore_mandatory=True)

    def _listed(self, category: str, *templates: str) -> None:
        if not frappe.db.exists("Tax Category", category):
            frappe.get_doc({"doctype": "Tax Category", "title": category}).insert()
        for template in templates:
            self.group.append("taxes", {"item_tax_template": self._template(template), "tax_category": category})
        self.group.save()

    def _template(self, title: str) -> str:
        return frappe.db.get_value("Item Tax Template", {"title": title}) or frappe.get_doc(
            {"doctype": "Item Tax Template", "title": title, "company": self.company, "taxes": [{"tax_type": self.account, "tax_rate": 0}]}
        ).insert().name

    def test_move(self):
        self._listed("_Test İhraç", "_Test T702")
        self._listed("_Test Karışık", "_Test T350", "_Test Sıradan")  # an ordinary template too: not settled
        bind_tax_codes._bind_exemption(self.LIST, "702", [self._template("_Test T702")])
        bind_tax_codes._bind_exemption(self.LIST, "350", [self._template("_Test T350")])
        bind_tax_codes._bind_exemption(self.LIST, "301", [self._template("_Test Kategorisiz")])
        for _run in range(2):  # safe to run again
            bindings.move_exemptions_to_categories()
            rows = frappe.get_all(bindings.BINDING, {"parenttype": self.LIST}, ["parent", "reference_doctype", "reference_name"], as_list=True)
            self.assertEqual(
                sorted(rows),
                [
                    ("301", "Item Tax Template", self._template("_Test Kategorisiz")),
                    ("350", "Item Tax Template", self._template("_Test T350")),
                    ("702", "Tax Category", "_Test İhraç"),
                ],
            )

    def test_a_template_is_refused_in_the_list(self):
        doc = frappe.get_doc(self.LIST, "301")
        doc.append(bindings.TABLE, {"reference_doctype": "Item Tax Template", "reference_name": self._template("_Test T301")})
        with self.assertRaisesRegex(frappe.ValidationError, "bu listeye yalnız"):
            doc.save()
