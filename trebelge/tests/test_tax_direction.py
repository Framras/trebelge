"""D1: the side of a tax is the Tax Category's e-Belge Yönü; nothing is read from template names."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import tax_direction
from trebelge.tax_direction import PURCHASE, SALES

CATEGORIES = [frappe._dict(name="Yurt İçi Alış", ebelge_direction=PURCHASE), frappe._dict(name="IADE", ebelge_direction=PURCHASE),
              frappe._dict(name="SATIS", ebelge_direction=SALES), frappe._dict(name="Satıştan İade", ebelge_direction=SALES)]
ITEM_TAX = [
    frappe._dict(item_tax_template="Alış %20", tax_category="Yurt İçi Alış"),
    frappe._dict(item_tax_template="Alış İadesi %20", tax_category="IADE"),
    frappe._dict(item_tax_template="Satış %20", tax_category="SATIS"),
    frappe._dict(item_tax_template="Satış İadesi %20", tax_category="Satıştan İade"),
    frappe._dict(item_tax_template="Ortak %20", tax_category="SATIS"),
    frappe._dict(item_tax_template="Ortak %20", tax_category="Yurt İçi Alış"),
]


def _get_all(doctype, filters=None, **kwargs):
    if doctype == "Tax Category":
        return CATEGORIES
    templates = (filters or {}).get("item_tax_template", [None, None])[1]
    return [row for row in ITEM_TAX if templates is None or row.item_tax_template in templates]


class TestDirections(UnitTestCase):
    def setUp(self):
        patcher = patch.object(tax_direction.frappe, "get_all", side_effect=_get_all)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_regular_and_return_categories_keep_their_side(self):
        found = tax_direction.template_directions()
        self.assertEqual(found["Alış %20"], {PURCHASE})
        self.assertEqual(found["Alış İadesi %20"], {PURCHASE})  # purchase return: Alış
        self.assertEqual(found["Satış İadesi %20"], {SALES})  # sales return: Satış
        self.assertEqual(found["Ortak %20"], {SALES, PURCHASE})

    def test_purchase_templates_are_only_under_purchase_categories(self):
        self.assertEqual(tax_direction.purchase_templates(), {"Alış %20", "Alış İadesi %20"})
        self.assertEqual(tax_direction.purchase_templates(["Satış %20", "Ortak %20", None]), set())

    def test_sales_document_warning(self):
        doc = frappe._dict(tax_category="SATIS", items=[frappe._dict(item_tax_template="Alış %20"), frappe._dict(item_tax_template="Ortak %20")])
        with patch.object(tax_direction, "category_direction", side_effect=lambda name: {"SATIS": SALES, "Yurt İçi Alış": PURCHASE}.get(name)):
            self.assertIn("Alış %20", tax_direction.sales_hint(doc))
            doc.tax_category = "Yurt İçi Alış"
            doc.items = [frappe._dict(item_tax_template="Satış %20")]
            self.assertIn("Yurt İçi Alış", tax_direction.sales_hint(doc))
            doc.tax_category = "SATIS"
            self.assertIsNone(tax_direction.sales_hint(doc))


class TestPurchaseDraft(UnitTestCase):
    def test_the_suppliers_category_else_the_companys(self):
        with (
            patch.object(tax_direction.frappe, "get_cached_value", side_effect=lambda dt, name, field: {"S1": "Özel"}.get(name)),
            patch.object(tax_direction.frappe.db, "get_value", return_value="Yurt İçi Alış"),
        ):
            self.assertEqual(tax_direction.purchase_tax_category("C", "S1"), "Özel")
            self.assertEqual(tax_direction.purchase_tax_category("C", "S2"), "Yurt İçi Alış")

    def test_item_template_is_erpnexts_choice(self):
        with patch("erpnext.stock.get_item_details.get_item_tax_template", return_value="Alış %20") as erpnext:
            self.assertEqual(tax_direction.item_template("ITEM", "C", "Yurt İçi Alış"), "Alış %20")
        self.assertEqual(erpnext.call_args.args[0].tax_category, "Yurt İçi Alış")
        self.assertIsNone(tax_direction.item_template(None, "C", "Yurt İçi Alış"))
        self.assertIsNone(tax_direction.item_template("ITEM", "C", None))


class TestConvertMarks(UnitTestCase):
    def test_unambiguous_categories_become_purchase_others_are_noted(self):
        rows = [
            frappe._dict(item_tax_template="Alış %20", tax_category="Yurt İçi Alış"),
            frappe._dict(item_tax_template="Ortak", tax_category="Karışık"),
            frappe._dict(item_tax_template="Satış", tax_category="Karışık"),
        ]
        docs = {}

        def get_doc(doctype, name):
            return docs.setdefault((doctype, name), MagicMock())

        with (
            patch.object(tax_direction.frappe.db, "has_column", return_value=True),
            patch.object(tax_direction.frappe, "get_all", side_effect=lambda doctype, **kw: ["Alış %20", "Ortak"] if doctype == "Item Tax Template" else rows),
            patch.object(tax_direction, "category_direction", return_value=None),
            patch.object(tax_direction.frappe.db, "set_value") as set_value,
            patch.object(tax_direction.frappe, "get_doc", side_effect=get_doc),
        ):
            tax_direction.convert_purchase_marks()
        set_value.assert_called_once_with("Tax Category", "Yurt İçi Alış", "ebelge_direction", PURCHASE)
        self.assertEqual(set(docs), {("Tax Category", "Yurt İçi Alış"), ("Item Tax Template", "Ortak")})

    def test_nothing_without_the_old_column(self):
        with (
            patch.object(tax_direction.frappe.db, "has_column", return_value=False),
            patch.object(tax_direction.frappe, "get_all") as get_all,
        ):
            tax_direction.convert_purchase_marks()
        get_all.assert_not_called()
