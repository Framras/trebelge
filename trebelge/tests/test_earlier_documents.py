# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Received lines -> rows of the supplier's Purchase Receipts and Purchase Orders (trebelge.earlier_documents)."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import earlier_documents as earlier
from trebelge.incoming_purchase import against_earlier


def _row(name, doctype, parent, idx, item, qty=10, uom="Adet", part=None, billed=0, received=0, rate=1, **extra):
    return frappe._dict(
        name=name,
        parenttype=doctype,
        parent=parent,
        idx=idx,
        item_code=item,
        supplier_part_no=part,
        uom=uom,
        qty=qty,
        received_qty=received,
        amount=qty * rate,
        billed_amt=billed,
        rate=rate,
        **extra,
    )


def _line(item=None, seller=None, qty=1, uom="Adet", reference=None, **chosen):
    row = frappe._dict(line_id="1", item_code=item, against_doctype=None, against_name=None, against_row=None, **chosen)
    return frappe._dict(row=row, item_code=item, seller_code=seller, qty=qty, uom=uom, reference=reference)


class TestMatching(UnitTestCase):
    # In the order _open_rows gives them: receipts before orders, the oldest first.
    ROWS = [
        _row("PR-1-1", "Purchase Receipt", "PR-1", 1, "A", qty=2),
        _row("PO-1-1", "Purchase Order", "PO-1", 1, "A"),
        _row("PO-1-2", "Purchase Order", "PO-1", 2, "B", part="SB"),
        _row("PO-2-1", "Purchase Order", "PO-2", 1, "A"),
        _row("PO-2-2", "Purchase Order", "PO-2", 2, "C", uom="Kg"),
    ]

    def _match(self, lines, named=(), document_type="e-Fatura", rows=None):
        doc = frappe._dict(document_type=document_type)
        rows = {row.name: row for row in (rows or self.ROWS)}
        with (
            patch.object(earlier, "_lines", return_value=lines),
            patch.object(earlier, "_open_rows", return_value=rows),
            patch.object(earlier, "_named", return_value=list(named)),
        ):
            linked = earlier.match_documents(doc)
        return linked, [line.row.against_row for line in lines]

    def test_receipt_before_order_and_quantity_is_taken(self):
        self.assertEqual(self._match([_line("A", qty=2), _line("A", qty=1)]), (2, ["PR-1-1", "PO-1-1"]))

    def test_order_line_the_document_names_wins(self):
        self.assertEqual(self._match([_line("A", reference=("PO-2", "001"))])[1], ["PO-2-1"])

    def test_documents_the_e_document_names_come_first(self):
        self.assertEqual(self._match([_line("A")], named=[("Purchase Order", "PO-2")])[1], ["PO-2-1"])

    def test_part_number_finds_the_row_and_gives_the_item(self):
        lines = [_line(seller="SB")]
        self.assertEqual(self._match(lines)[1], ["PO-1-2"])
        self.assertEqual((lines[0].row.item_code, lines[0].row.against_doctype, lines[0].row.against_name), ("B", "Purchase Order", "PO-1"))

    def test_another_unit_or_item_is_not_matched(self):
        self.assertEqual(self._match([_line("C"), _line("D"), _line()]), (0, [None, None, None]))

    def test_received_order_row_is_not_open_for_a_despatch(self):
        rows = [_row("PO-0-1", "Purchase Order", "PO-0", 1, "A", received=10)] + [row for row in self.ROWS if row.parenttype == "Purchase Order"]
        self.assertEqual(self._match([_line("A")], document_type="e-İrsaliye", rows=rows)[1], ["PO-1-1"])

    def test_billed_row_is_not_open(self):
        rows = [_row("PR-1-1", "Purchase Receipt", "PR-1", 1, "A", qty=2, billed=2), *self.ROWS[1:]]
        self.assertEqual(self._match([_line("A")], rows=rows)[1], ["PO-1-1"])


class TestKeepLinks(UnitTestCase):
    ROWS = {row.name: row for row in TestMatching.ROWS}

    def _keep(self, lines):
        with (
            patch.object(earlier, "_lines", return_value=lines),
            patch.object(earlier, "_open_rows", return_value=dict(self.ROWS)),
            patch.object(earlier, "_linked_rows", return_value={}),
        ):
            earlier.keep_links(frappe._dict(document_type="e-Fatura"))

    def test_chosen_document_gets_its_row(self):
        line = _line("A")
        line.row.update(against_doctype="Purchase Order", against_name="PO-2")
        self._keep([line])
        self.assertEqual(line.row.against_row, "PO-2-1")

    def test_row_of_another_item_is_dropped_and_found_again(self):
        line = _line("A")
        line.row.update(against_doctype="Purchase Order", against_name="PO-1", against_row="PO-1-2")
        self._keep([line])
        self.assertEqual(line.row.against_row, "PO-1-1")

    def test_chosen_document_without_the_item_is_refused(self):
        line = _line("C")
        line.row.update(against_doctype="Purchase Order", against_name="PO-1")
        with self.assertRaisesRegex(frappe.ValidationError, "PO-1"):
            self._keep([line])

    def test_receipt_is_not_earlier_than_a_despatch(self):
        line = _line("A")
        line.row.update(against_doctype="Purchase Receipt", against_name="PR-1")
        with (
            patch.object(earlier, "_lines", return_value=[line]),
            patch.object(earlier, "_open_rows", return_value=dict(self.ROWS)),
            patch.object(earlier, "_linked_rows", return_value={}),
            self.assertRaises(frappe.ValidationError),
        ):
            earlier.keep_links(frappe._dict(document_type="e-İrsaliye"))


class TestRowFields(UnitTestCase):
    def test_invoice_row_against_a_receipt_row_made_from_an_order(self):
        row = _row("PR-1-1", "Purchase Receipt", "PR-1", 1, "A", purchase_order="PO-1", purchase_order_item="PO-1-1")
        self.assertEqual(
            against_earlier(row, "Purchase Invoice"),
            {"item_code": "A", "uom": "Adet", "purchase_receipt": "PR-1", "pr_detail": "PR-1-1", "purchase_order": "PO-1", "po_detail": "PO-1-1"},
        )

    def test_receipt_and_invoice_rows_against_an_order_row(self):
        row = _row("PO-1-1", "Purchase Order", "PO-1", 1, "A")
        self.assertEqual(against_earlier(row, "Purchase Receipt")["purchase_order_item"], "PO-1-1")
        self.assertEqual(against_earlier(row, "Purchase Invoice")["po_detail"], "PO-1-1")
        self.assertEqual(against_earlier(None, "Purchase Invoice"), {})
