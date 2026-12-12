# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import uuid as uuidlib

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase
from frappe.utils import flt

from trebelge.bindings import bind
from trebelge.incoming import read_despatch, read_invoice
from trebelge.incoming_purchase import (
    _items_by_part_no,
    items_by_part_no_for_despatch,
    purchase_invoice_from_ubl,
    purchase_receipt_from_ubl,
    templates_for_invoice,
)
from trebelge.outgoing.delivery_note import make_ubl_despatch
from trebelge.outgoing.despatch_xml import despatch_xml
from trebelge.outgoing.invoice_xml import invoice_xml
from trebelge.outgoing.sales_invoice import make_ubl_invoice
from trebelge.tests.test_outgoing_delivery_note import DESPATCH_ID, DeliveryNoteCase
from trebelge.tests.test_outgoing_sales_invoice import INVOICE_ID, ItemTaxTemplateCase, _leaf_account


def _stock_accounts(company: str) -> None:
    srbnb = _leaf_account(company, "Liability", "Stock Received But Not Billed", "_Test eBelge Faturası Gelmemiş Alışlar")
    payable = _leaf_account(company, "Liability", "Payable", "_Test eBelge Satıcılar")
    frappe.db.set_value("Company", company, {"stock_received_but_not_billed": srbnb, "default_payable_account": payable})
    frappe.clear_document_cache("Company", company)


def _order(case, company: str, supplier: str, rows: list[tuple[str, float, float]]):
    """A submitted Purchase Order of stock items: (item, qty, rate) per row. The items are stock
    items for the test only."""
    from frappe.utils import nowdate

    from trebelge.bindings import record_for

    warehouse = frappe.db.get_value("Warehouse", {"company": company, "is_group": 0})
    # The unit the received lines are read in: the UOM the site binds C62 to.
    uom = record_for("UBL TR Unitcodes", "C62")
    for code, _qty, _rate in rows:
        frappe.db.set_value("Item", code, "is_stock_item", 1)
        case.addCleanup(frappe.db.set_value, "Item", code, "is_stock_item", 0)
        item = frappe.get_doc("Item", code)
        if not any(row.uom == uom for row in item.uoms):
            item.append("uoms", {"uom": uom, "conversion_factor": 1})
            item.save()
    po = frappe.get_doc(
        {
            "doctype": "Purchase Order",
            "company": company,
            "supplier": supplier,
            "transaction_date": nowdate(),
            "schedule_date": nowdate(),
            "items": [
                {"item_code": code, "qty": qty, "uom": uom, "rate": rate, "schedule_date": nowdate(), "warehouse": warehouse}
                for code, qty, rate in rows
            ],
        }
    ).insert()
    po.submit()
    return po


def _as_received(name: str, xml: bytes) -> bytes:
    """Our own XML with a new UUID, as if a supplier had sent it."""
    return xml.replace(name.encode(), str(uuidlib.uuid4()).upper().encode())


class TestItemMatching(UnitTestCase):
    """Lines -> Items, with the tables below in place of the database."""

    TABLES = {
        "UBL TR DespatchLine": [{"id": "1", "item": "I1"}, {"id": "2", "item": "I2"}, {"id": "3", "item": "I3"}],
        "UBL TR Item": [
            {"name": "I1", "sellersitemid": "S1", "buyersitemid": None},
            {"name": "I2", "sellersitemid": None, "buyersitemid": "B2"},
            {"name": "I3", "sellersitemid": "S3", "buyersitemid": None, "itemname": "Parça  3"},
        ],
        "UBL TR ItemIdentification": [
            {"name": "S1", "id": "PART-1"},
            {"name": "B2", "id": "ITEM-2"},
            {"name": "S3", "id": "UNKNOWN"},
        ],
        "Item Supplier": [
            {"parent": "ITEM-1", "supplier_part_no": "PART-1"},
            {"parent": "ITEM-3", "supplier_part_no": None, "custom_supplier_part_name": "Parça 3"},
        ],
        "Item": ["ITEM-2", "ITEM-3"],
        "UBL TR ItemIdentifications": [],
        "Item Barcode": [],
    }

    def _get_all(self, doctype: str, **_kwargs) -> list:
        return [frappe._dict(row) if isinstance(row, dict) else row for row in self.TABLES[doctype]]

    def test_invoice_lines_match_on_exact_codes_then_on_the_suppliers_name(self):
        lines = [frappe._dict(name=f"L{n}", item=f"I{n}") for n in (1, 2, 3)]
        with patch.object(frappe, "get_all", side_effect=self._get_all) as get_all:
            self.assertEqual(_items_by_part_no("S", lines), {"L1": "ITEM-1", "L2": "ITEM-2", "L3": "ITEM-3"})
        self.assertEqual(get_all.call_count, 8)  # however many lines

    def test_despatch_lines_match_as_invoice_lines(self):
        despatch = frappe._dict(despatchline=[frappe._dict(despatchline=f"D{n}") for n in (1, 2, 3)])
        with (
            patch.object(frappe, "get_doc", return_value=despatch),
            patch.object(frappe, "get_all", side_effect=self._get_all) as get_all,
        ):
            self.assertEqual(items_by_part_no_for_despatch("S", "UBL"), {"1": "ITEM-1", "2": "ITEM-2", "3": "ITEM-3"})
        self.assertEqual(get_all.call_count, 9)

    def test_order_buyers_code_then_barcode_then_part_number(self):
        """U-B: our code written by the supplier wins; a barcode (no GİB scheme) of exactly one
        enabled Item comes before the supplier's part number; a GİB-scheme id is no barcode."""
        tables = {
            **self.TABLES,
            "UBL TR Item": [
                {"name": "I1", "sellersitemid": "S1", "buyersitemid": None},  # barcode beats part no
                {"name": "I2", "sellersitemid": "S1", "buyersitemid": "B2"},  # buyer's code wins
                {"name": "I3", "sellersitemid": None, "buyersitemid": None, "itemname": "x"},  # KUNYENO only
            ],
            "UBL TR ItemIdentifications": [
                {"parent": "I1", "itemidentification": "BC"},
                {"parent": "I3", "itemidentification": "K"},
            ],
            "UBL TR ItemIdentification": [
                {"name": "S1", "id": "PART-1"},
                {"name": "B2", "id": "ITEM-2"},
                {"name": "BC", "id": "8690000000001", "idschemeid": None},
                {"name": "K", "id": "1231231231231231123", "idschemeid": "KUNYENO"},
            ],
            "Item Barcode": [{"parent": "ITEM-3", "barcode": "8690000000001"}],
            "Item": ["ITEM-2", "ITEM-3"],
            "Item Supplier": [{"parent": "ITEM-1", "supplier_part_no": "PART-1"}],
        }

        def get_all(doctype, **kwargs):
            rows = [frappe._dict(r) if isinstance(r, dict) else r for r in tables[doctype]]
            barcodes = (kwargs.get("filters") or {}).get("barcode")
            if doctype == "Item Barcode" and barcodes:
                rows = [r for r in rows if r.barcode in barcodes[1]]
            return rows

        from trebelge.incoming_purchase import match_items

        with patch.object(frappe, "get_all", side_effect=get_all), patch("trebelge.incoming_purchase.items_by_name", return_value={}):
            self.assertEqual(match_items("S", {"L1": "I1", "L2": "I2", "L3": "I3"}), {"L1": "ITEM-3", "L2": "ITEM-2"})


class TestPurchaseInvoiceFromEFatura(ItemTaxTemplateCase):
    def setUp(self):
        super().setUp()
        name = "_Test eBelge Tedarikçi A.Ş."
        if not frappe.db.exists("Supplier", name):
            frappe.get_doc(
                {
                    "doctype": "Supplier",
                    "supplier_name": name,
                    "supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}),
                    "tax_id": "1234567890",
                }
            ).insert()
        self.supplier = name
        item = frappe.get_doc("Item", "_Test eBelge Kalem 1")
        if not any(row.supplier == name for row in item.supplier_items):
            item.append("supplier_items", {"supplier": name, "supplier_part_no": "_Test eBelge Kalem 1"})
            item.save()
        self.input_vat = _leaf_account(self.company, "Asset", "Tax", "_Test eBelge İndirilecek KDV")
        self.expense = _leaf_account(self.company, "Expense", "", "_Test eBelge Gider")
        frappe.db.set_value("Company", self.company, "default_expense_account", self.expense)
        frappe.clear_document_cache("Company", self.company)
        _stock_accounts(self.company)
        # The tests of this class make several drafts of the same received invoice.
        frappe.db.set_single_value("Accounts Settings", "check_supplier_invoice_uniqueness", 0)
        # Purchase templates (D1): those _purchase_template makes, as if listed under an Alış tax category.
        self.purchase = set()
        patcher = patch(
            "trebelge.tax_direction.purchase_templates",
            side_effect=lambda templates=None: self.purchase & set(templates if templates is not None else self.purchase),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _purchase_template(self, title: str, *rates, withholding: str | None = None) -> str:
        name = frappe.db.get_value("Item Tax Template", {"title": title, "company": self.company})
        if name:
            self.purchase.add(name)
            return name
        name = (
            frappe.get_doc(
                {
                    "doctype": "Item Tax Template",
                    "title": title,
                    "company": self.company,
                    # GİB tax codes: KDV, and on the negative row the withholding code
                    "taxes": [
                        {"tax_type": account, "tax_rate": rate, "gib_tax_code": "0015" if rate >= 0 else withholding.split("-")[0]}
                        for account, rate in rates
                    ],
                }
            )
            .insert()
            .name
        )
        if withholding:
            bind("UBL TR Withholdingtaxcode", withholding, "Item Tax Template", [name])
        self.purchase.add(name)
        return name

    def _received(self, si, profile: str = "TICARIFATURA") -> str:
        name = make_ubl_invoice(si.name, INVOICE_ID, profile)
        return read_invoice(_as_received(name, invoice_xml(name)))

    def test_invoice_line_is_billed_against_the_receipt_made_from_the_order(self):
        from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_receipt

        from trebelge.earlier_documents import linked_rows

        self._purchase_template("_Test eBelge Alış %20", (self.input_vat, 20))
        ubl = self._received(self._fia_invoice(self._template("_Test eBelge SATIS %20", (self.vat, 20)), self._kdv()))
        po = _order(self, self.company, self.supplier, [("_Test eBelge Kalem 1", 3, 90)])
        pr = make_purchase_receipt(po.name)
        pr.insert()
        pr.submit()
        line = frappe.get_doc("UBL TR Invoice", ubl).invoicelinesummary[0].invoiceline
        rows = linked_rows(frappe._dict(lines=[frappe._dict(against_doctype="Purchase Receipt", against_row=pr.items[0].name)]))

        pi = purchase_invoice_from_ubl(ubl, self.company, self.supplier, earlier={line: rows[pr.items[0].name]})

        row = pi.items[0]
        self.assertEqual(
            (row.item_code, row.purchase_receipt, row.pr_detail, row.purchase_order, row.po_detail),
            ("_Test eBelge Kalem 1", pr.name, pr.items[0].name, po.name, po.items[0].name),
        )

    def test_standard_invoice(self):
        self._purchase_template("_Test eBelge Alış %20", (self.input_vat, 20))
        sold = self._fia_invoice(self._template("_Test eBelge SATIS %20", (self.vat, 20)), self._kdv())
        ubl = self._received(sold)

        pi = purchase_invoice_from_ubl(ubl, self.company, self.supplier)

        self.assertEqual((pi.docstatus, pi.bill_no, pi.supplier), (0, INVOICE_ID, self.supplier))
        self.assertEqual(pi.items[0].item_code, "_Test eBelge Kalem 1")  # matched by supplier part number
        self.assertFalse(pi.items[1].item_code)  # no part number: a description line
        self.assertEqual(pi.items[1].expense_account, self.expense)
        self.assertEqual([t.account_head for t in pi.taxes], [self.input_vat])
        self.assertEqual((flt(pi.net_total), flt(pi.total_taxes_and_charges), flt(pi.grand_total)), (370.5, 74.1, 444.6))
        # No total-difference warning (a setup warning depends on the site's setup, not on this invoice).
        comments = frappe.get_all(
            "Comment", filters={"reference_name": pi.name, "comment_type": "Comment"}, pluck="content"
        )
        self.assertFalse([c for c in comments if "genel toplam" in (c or "")])

    def _late(self, ubl: str, days: int = 60) -> str:
        """The received invoice dated ``days`` ago (it arrives late)."""
        from frappe.utils import add_days, nowdate

        frappe.db.set_value("UBL TR Invoice", ubl, "issuedate", add_days(nowdate(), -days))
        return add_days(nowdate(), -days)

    def test_late_invoice_counts_the_terms_from_its_date(self):
        from frappe.utils import add_days, getdate

        terms = "_Test eBelge 30 Gün"
        if not frappe.db.exists("Payment Terms Template", terms):
            frappe.get_doc(
                {
                    "doctype": "Payment Terms Template",
                    "template_name": terms,
                    "terms": [{"invoice_portion": 100, "due_date_based_on": "Day(s) after invoice date", "credit_days": 30}],
                }
            ).insert()
        frappe.db.set_value("Supplier", self.supplier, "payment_terms", terms)
        self._purchase_template("_Test eBelge Alış %20", (self.input_vat, 20))
        ubl = self._received(self._fia_invoice(self._template("_Test eBelge SATIS %20", (self.vat, 20)), self._kdv()))
        frappe.db.set_value("UBL TR Invoice", ubl, "paymentterms", None)
        issued = self._late(ubl)

        pi = purchase_invoice_from_ubl(ubl, self.company, self.supplier)  # refused before: due date past the terms

        self.assertEqual(getdate(pi.due_date), getdate(add_days(issued, 30)))

    def test_stated_due_date_wins(self):
        from frappe.utils import add_days, getdate

        self._purchase_template("_Test eBelge Alış %20", (self.input_vat, 20))
        ubl = self._received(self._fia_invoice(self._template("_Test eBelge SATIS %20", (self.vat, 20)), self._kdv()))
        issued = self._late(ubl)
        stated = add_days(issued, 75)
        terms = frappe.db.get_value("UBL TR Invoice", ubl, "paymentterms")
        if terms:
            frappe.db.set_value("UBL TR PaymentTerms", terms, "paymentduedate", stated)
        else:
            self.skipTest("the sample invoice has no payment terms")

        pi = purchase_invoice_from_ubl(ubl, self.company, self.supplier)

        self.assertEqual(getdate(pi.due_date), getdate(stated))

    def test_rows_show_the_senders_item_and_only_exact_codes_match(self):
        self._purchase_template("_Test eBelge Alış %20", (self.input_vat, 20))
        ubl = self._received(self._fia_invoice(self._template("_Test eBelge SATIS %20", (self.vat, 20)), self._kdv()))

        pi = purchase_invoice_from_ubl(ubl, self.company, self.supplier)

        matched, unmatched = pi.items[0], pi.items[1]
        self.assertEqual(matched.item_code, "_Test eBelge Kalem 1")  # exact supplier part number
        self.assertFalse(unmatched.item_code)  # no exact code: left to the user
        for row in pi.items:
            self.assertTrue(row.ebelge_item)
            self.assertEqual((flt(row.ebelge_rate), flt(row.ebelge_qty)), (flt(row.rate), flt(row.qty)))
        self.assertIn("_Test eBelge Kalem 1", matched.ebelge_item)

    def test_item_name_is_learned_on_save_and_matches_the_next_invoice(self):
        from trebelge.supplier_item_names import NAME, TABLE

        def names(item):
            return frappe.get_all(TABLE, filters={"parent": item, "supplier": self.supplier, NAME: ["is", "set"]}, pluck=NAME)

        self._purchase_template("_Test eBelge Alış %20", (self.input_vat, 20))
        ubl = self._received(self._fia_invoice(self._template("_Test eBelge SATIS %20", (self.vat, 20)), self._kdv()))
        pi = purchase_invoice_from_ubl(ubl, self.company, self.supplier)
        row = pi.items[1]
        # What is learned here is forgotten after the test: the other tests expect the line unmatched.
        self.addCleanup(
            lambda: [
                frappe.db.set_value(TABLE, name, NAME, None)
                for name in frappe.get_all(TABLE, filters={"supplier": self.supplier, NAME: ["is", "set"]}, pluck="name")
            ]
        )
        self.assertFalse(row.item_code)
        row.item_code = "_Test eBelge Kalem 1"  # a wrong choice, corrected below
        pi.save()
        self.assertIn(row.ebelge_item_name, names("_Test eBelge Kalem 1"))
        pi.items[1].item_code = "_Test eBelge Kalem 2"
        pi.save()
        pi.save()  # kept once
        self.assertNotIn(row.ebelge_item_name, names("_Test eBelge Kalem 1"))
        self.assertEqual(names("_Test eBelge Kalem 2"), [row.ebelge_item_name])

        again = purchase_invoice_from_ubl(ubl, self.company, self.supplier)
        self.assertEqual(again.items[1].item_code, "_Test eBelge Kalem 2")

    def test_changed_price_is_pointed_out_not_refused(self):
        from trebelge.incoming_purchase import warn_ebelge_differences

        doc = frappe._dict(items=[frappe._dict(idx=1, ebelge_item="X — Y", ebelge_rate=10, ebelge_qty=2, rate=12, qty=2)])
        with patch.object(frappe, "msgprint") as msgprint:
            warn_ebelge_differences(doc)
        self.assertIn("Satır 1", msgprint.call_args.args[0])

    def test_withholding_invoice(self):
        withheld = _leaf_account(self.company, "Liability", "Tax", "_Test eBelge Sorumlu Sıfatıyla KDV")
        self._purchase_template("_Test eBelge Alış %20 603-70", (self.input_vat, 20), (withheld, -14), withholding="603-70")
        sold = self._withholding_invoice(self._withholding_template("_Test eBelge TEVKIFAT 603-70", -14))
        ubl = self._received(sold)

        pi = purchase_invoice_from_ubl(ubl, self.company, self.supplier)

        self.assertEqual(flt(pi.grand_total), 392.73)  # what the supplier asks: net + KDV - withheld
        self.assertEqual(sorted(t.account_head for t in pi.taxes), sorted([self.input_vat, withheld]))

    def test_invoice_without_kdv_gets_none(self):
        sold = self._fia_invoice(self._template("_Test eBelge 350 ISTISNA", (self.vat, 0), code="350"), self._kdv())

        pi = purchase_invoice_from_ubl(self._received(sold), self.company, self.supplier)

        self.assertEqual(flt(pi.grand_total), flt(pi.net_total))

    def test_tax_row_shows_what_the_e_invoice_states(self):
        self._purchase_template("_Test eBelge Alış %20", (self.input_vat, 20))
        sold = self._fia_invoice(self._template("_Test eBelge SATIS %20", (self.vat, 20)), self._kdv())

        pi = purchase_invoice_from_ubl(self._received(sold), self.company, self.supplier)

        self.assertEqual((pi.taxes[0].ebelge_tax_key, flt(pi.taxes[0].tax_amount)), ("0015-20", 74.1))
        self.assertIn("KDV %20", pi.taxes[0].ebelge_tax)

    def test_line_discount_shows_on_the_senders_price(self):
        self._purchase_template("_Test eBelge Alış %20", (self.input_vat, 20))
        template = self._template("_Test eBelge SATIS %20", (self.vat, 20))
        sold = self._invoice(
            items=[
                {
                    "item_code": "_Test eBelge Kalem 1", "qty": 3, "uom": "_Test eBelge Adet", "price_list_rate": 100,
                    "discount_percentage": 10, "rate": 90, "income_account": self.income, "item_tax_template": template,
                },
                {
                    "item_code": "_Test eBelge Kalem 2", "qty": 2, "uom": "_Test eBelge Adet", "rate": 50.25,
                    "income_account": self.income, "item_tax_template": template,
                },
            ],
            taxes=[self._kdv()],
        )

        pi = purchase_invoice_from_ubl(self._received(sold), self.company, self.supplier)

        discounted, plain = pi.items
        self.assertEqual(
            (flt(discounted.price_list_rate), flt(discounted.discount_amount), flt(discounted.rate)), (100, 10, 90)
        )
        self.assertFalse(flt(plain.discount_amount))
        self.assertEqual((flt(pi.net_total), flt(pi.grand_total)), (370.5, 444.6))

    def test_amounts_with_kdv_included_are_taken_as_such(self):
        self._purchase_template("_Test eBelge Alış %20", (self.input_vat, 20))
        ubl = self._received(self._fia_invoice(self._template("_Test eBelge SATIS %20", (self.vat, 20)), self._kdv()))
        # A sender stating its line amounts with KDV, against UBL-TR; its totals show it.
        for row in frappe.get_doc("UBL TR Invoice", ubl).invoicelinesummary:
            net = frappe.db.get_value("UBL TR InvoiceLine", row.invoiceline, "lineextensionamount")
            frappe.db.set_value("UBL TR InvoiceLine", row.invoiceline, "lineextensionamount", flt(flt(net) * 1.2, 2))
        frappe.db.set_value(
            "UBL TR Invoice", ubl, {"taxexclusiveamount": 444.6, "taxinclusiveamount": 444.6, "payableamount": 444.6}
        )

        pi = purchase_invoice_from_ubl(ubl, self.company, self.supplier)  # refused before: item-wise tax mismatch

        self.assertEqual((flt(pi.net_total), flt(pi.total_taxes_and_charges), flt(pi.grand_total)), (370.5, 74.1, 444.6))
        self.assertTrue(pi.taxes[0].included_in_print_rate)

    def test_chosen_template_goes_to_the_row_and_books_its_account(self):
        suggested = self._purchase_template("_Test eBelge Alış %20", (self.input_vat, 20))
        other_vat = _leaf_account(self.company, "Asset", "Tax", "_Test eBelge İndirilecek KDV 2")
        chosen = frappe.db.get_value("Item Tax Template", {"title": "_Test eBelge Alış %20 B", "company": self.company})
        chosen = chosen or (
            frappe.get_doc(
                {
                    "doctype": "Item Tax Template",
                    "title": "_Test eBelge Alış %20 B",
                    "company": self.company,
                    "taxes": [{"tax_type": other_vat, "tax_rate": 20}],
                }
            )
            .insert()
            .name
        )
        ubl = self._received(self._fia_invoice(self._template("_Test eBelge SATIS %20", (self.vat, 20)), self._kdv()))
        lines = [row.invoiceline for row in frappe.get_doc("UBL TR Invoice", ubl).invoicelinesummary]
        # Only the template with GİB codes satisfies the lines' (0015, 20); the other one has none.
        self.assertEqual(templates_for_invoice(self.company, lines), dict.fromkeys(lines, suggested))

        pi = purchase_invoice_from_ubl(ubl, self.company, self.supplier, templates=dict.fromkeys(lines, chosen))

        self.assertEqual([row.item_tax_template for row in pi.items], [chosen, chosen])
        self.assertEqual([tax.account_head for tax in pi.taxes], [other_vat])
        self.assertEqual(flt(pi.grand_total), 444.6)


class TestPurchaseReceiptFromEIrsaliye(DeliveryNoteCase):
    def setUp(self):
        super().setUp()
        _stock_accounts(self.company)

    def test_receipt_with_rejected_quantity(self):
        dn = self._delivery_note(transporter=self.transporter.name)
        name = make_ubl_despatch(dn.name, DESPATCH_ID)
        ubl = read_despatch(_as_received(name, despatch_xml(name)))
        # A rejected warehouse other than the one the items' accepted goods go to by default.
        defaults = frappe.get_all(
            "Item Default", filters={"parent": ["in", ["_Test eBelge Kalem 1", "_Test eBelge Kalem 2"]]}, pluck="default_warehouse"
        )
        warehouse = frappe.db.get_value(
            "Warehouse", {"company": self.company, "is_group": 0, "name": ["not in", [w for w in defaults if w] or [""]]}
        )
        for code in ("_Test eBelge Kalem 1", "_Test eBelge Kalem 2"):
            frappe.db.set_value("Item", code, "is_stock_item", 1)
        self.addCleanup(lambda: [frappe.db.set_value("Item", c, "is_stock_item", 0) for c in ("_Test eBelge Kalem 1", "_Test eBelge Kalem 2")])
        supplier = self.transporter.name

        pr = purchase_receipt_from_ubl(
            ubl,
            self.company,
            supplier,
            [
                {"item_code": "_Test eBelge Kalem 1", "received_qty": 2, "rejected_qty": 1, "unit": "C62"},
                {"item_code": "_Test eBelge Kalem 2", "received_qty": 2.5, "rejected_qty": 0, "unit": "C62"},
            ],
            rejected_warehouse=warehouse,
        )
        self.assertEqual((pr.docstatus, pr.supplier_delivery_note), (0, DESPATCH_ID))
        if pr.meta.has_field("irsaliye_tarihi"):
            self.assertEqual(str(pr.irsaliye_tarihi), frappe.utils.nowdate())
        self.assertEqual(
            [(r.item_code, flt(r.qty), flt(r.rejected_qty)) for r in pr.items],
            [("_Test eBelge Kalem 1", 2, 1), ("_Test eBelge Kalem 2", 2.5, 0)],
        )

    def test_line_without_item_is_refused(self):
        dn = self._delivery_note(transporter=self.transporter.name)
        name = make_ubl_despatch(dn.name, DESPATCH_ID)
        ubl = read_despatch(_as_received(name, despatch_xml(name)))
        with self.assertRaisesRegex(frappe.ValidationError, "kalemi seçilmemiş"):
            purchase_receipt_from_ubl(ubl, self.company, self.transporter.name, [{"received_qty": 1}])

    def test_despatch_lines_are_received_against_the_open_order(self):
        from trebelge import received
        from trebelge.earlier_documents import linked_rows, match_documents

        dn = self._delivery_note(transporter=self.transporter.name)
        ubl = read_despatch(_as_received(make_ubl_despatch(dn.name, DESPATCH_ID), despatch_xml(make_ubl_despatch(dn.name, DESPATCH_ID))))
        supplier = self.transporter.name
        po = _order(self, self.company, supplier, [("_Test eBelge Kalem 1", 5, 90), ("_Test eBelge Kalem 2", 5, 50)])
        doc = frappe.get_doc(
            {
                "doctype": received.DOCTYPE,
                "document_type": "e-İrsaliye",
                "company": self.company,
                "supplier": supplier,
                "ubl_despatch": ubl,
                "despatch_lines": received._despatch_lines(ubl),
            }
        )
        for line, code in zip(doc.despatch_lines, ("_Test eBelge Kalem 1", "_Test eBelge Kalem 2")):
            line.item_code = code

        self.assertEqual(match_documents(doc), 2)
        self.assertEqual([(line.against_doctype, line.against_row) for line in doc.despatch_lines], [("Purchase Order", row.name) for row in po.items])

        rows = linked_rows(doc)
        pr = purchase_receipt_from_ubl(
            ubl,
            self.company,
            supplier,
            [
                {"item_code": line.item_code, "received_qty": line.received_qty, "rejected_qty": 0, "unit": line.unit, "earlier": rows[line.against_row]}
                for line in doc.despatch_lines
            ],
        )
        self.assertEqual([(row.purchase_order, row.purchase_order_item) for row in pr.items], [(po.name, row.name) for row in po.items])
        pr.submit()  # ERPNext accepts the rows as made from the order and counts them received on it
        self.assertEqual(flt(frappe.db.get_value("Purchase Order Item", po.items[0].name, "received_qty")), 3)
