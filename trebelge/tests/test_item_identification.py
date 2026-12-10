"""U-B: the goods of every e-Belge line identified from ERPNext (trebelge.outgoing.item_ids)."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge.outgoing import item_ids, sales_invoice


def _item(**values):
    item = frappe._dict(brand=None, default_manufacturer_part_no=None, country_of_origin=None, customs_tariff_number=None, barcodes=[])
    item.update(values)
    return item


class TestIdentification(UnitTestCase):
    def _found(self, row, item, **kwargs):
        with patch.object(frappe, "get_cached_doc", return_value=item), patch("trebelge.bindings.code_for", return_value="DE"):
            return item_ids.identification(frappe._dict(item_code="X", **row), **kwargs)

    def test_from_the_row_then_the_item(self):
        item = _item(brand="Marka", default_manufacturer_part_no="MPN", country_of_origin="Germany", customs_tariff_number="8708.99.97.00.00",
                     barcodes=[frappe._dict(barcode="111", uom=None), frappe._dict(barcode="222", uom="Kutu"), frappe._dict(barcode="333", uom="Nos")])
        self.assertEqual(self._found({"uom": "Nos", "customer_item_code": " C-1 "}, item), {
            "buyers": "C-1", "manufacturers": "MPN", "barcodes": ["111", "333"], "brand": "Marka", "origin": "DE", "gtip": "870899970000"})
        found = self._found({"uom": "Nos", "barcode": "999", "brand": "Satır", "manufacturer_part_no": "ROW-MPN"}, item, buyer_code="SUP-1")
        self.assertEqual((found["buyers"], found["barcodes"], found["brand"], found["manufacturers"]), ("SUP-1", ["999"], "Satır", "ROW-MPN"))

    def test_gtip_only_where_asked(self):
        found = self._found({}, _item(customs_tariff_number="870899970000"), gtip=False)
        self.assertIsNone(found["gtip"])

    def test_nothing_held_nothing_written(self):
        found = self._found({}, _item())
        self.assertEqual(found, {"buyers": None, "manufacturers": None, "barcodes": [], "brand": None, "origin": None, "gtip": None})


class TestOnTheLine(UnitTestCase):
    def _item_values(self, row, found, **kwargs):
        made = []

        def insert(doctype, values):
            made.append((doctype, values))
            return f"{doctype}-{len(made)}"

        with (
            patch.object(item_ids, "identification", return_value=found) as identification,
            patch.object(sales_invoice, "_named_record", side_effect=lambda doctype, name, values: name),
            patch.object(sales_invoice, "_record", side_effect=insert),
            patch.object(sales_invoice, "_insert", side_effect=insert),
            patch.object(sales_invoice, "_batches", return_value=[]),
            patch("trebelge.outgoing.ytb.item_values", return_value=({}, [])),
        ):
            sales_invoice._item(row, **kwargs)
        return identification.call_args.kwargs, dict(made[-1][1])

    def test_all_identifications_and_no_duplicate_ids(self):
        row = frappe._dict(item_code="X", item_name="Mal", description="Mal")
        found = {"buyers": "C-1", "manufacturers": "MPN", "barcodes": ["8690000000017", "AB1234567"], "brand": "Marka", "origin": "DE", "gtip": "870899970000"}
        asked, values = self._item_values(row, found, additional_ids=[("AB1234567", "ETIKETNO")])
        self.assertEqual(asked, {"buyer_code": None, "gtip": True})
        self.assertEqual((values["buyersitemid"], values["sellersitemid"], values["manufacturersitemid"], values["brandname"], values["origincountry"]),
                         ("C-1", "X", "MPN", "Marka", "DE"))
        self.assertEqual([row["itemidentification"] for row in values["additionalitemid"]], ["AB1234567", "8690000000017"])
        self.assertEqual(len(values["commodityclass"]), 1)

    def test_investment_incentive_keeps_the_classification_for_the_expense_type(self):
        row = frappe._dict(item_code="X", item_name="Mal", description=None)
        asked, _values = self._item_values(row, dict.fromkeys(("buyers", "manufacturers", "brand", "origin", "gtip")) | {"barcodes": []},
                                           investment_incentive=True)
        self.assertFalse(asked["gtip"])

    def test_purchase_return_buyer_is_the_supplier(self):
        with patch.object(item_ids, "supplier_part_no", return_value="SUP-1") as part_no:
            self.assertEqual(sales_invoice._supplier_part_no(frappe._dict(doctype="Purchase Invoice", supplier="S"), frappe._dict(item_code="X")), "SUP-1")
        part_no.assert_called_once_with("X", "S")
        self.assertIsNone(sales_invoice._supplier_part_no(frappe._dict(doctype="Sales Invoice"), frappe._dict(item_code="X")))
