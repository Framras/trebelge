# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import json
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import closed, hooks, sending
from trebelge.outgoing import delivery_note, purchase_return, sales_invoice, stock_entry

CUSTOM_DIR = Path(__file__).resolve().parents[1] / "trebelge" / "custom"


class FakeDoc:
    """A document without the database: fields, and the copy before this save."""

    def __init__(self, **values):
        self.__dict__.update(values)

    def get(self, field, default=None):
        return self.__dict__.get(field, default)

    def set(self, field, value):
        self.__dict__[field] = value

    def get_doc_before_save(self):
        return self.get("before")

    def check_permission(self, ptype=None):
        pass


def doc(doctype="Sales Invoice", before=None, **values):
    return FakeDoc(doctype=doctype, name="ACC-0001", before=before, **values)


class TestKapalıBelge(UnitTestCase):
    def test_field_on_every_document_sent(self):
        files = {"Sales Invoice": "sales_invoice", "Purchase Invoice": "purchase_invoice", "Delivery Note": "delivery_note", "Stock Entry": "stock_entry"}
        self.assertEqual(set(files), set(closed.DOCTYPES))
        for doctype, file in files.items():
            with self.subTest(doctype=doctype):
                fields = json.loads((CUSTOM_DIR / f"{file}.json").read_text())["custom_fields"]
                field = next(f for f in fields if f["fieldname"] == closed.FIELD)
                self.assertEqual((field["fieldtype"], field["allow_on_submit"], field["no_copy"]), ("Check", 1, 1))

    def test_opening_invoice_is_always_closed(self):
        for doctype in closed.INVOICES:
            opening = doc(doctype, is_opening="Yes", ebelge_closed=0)
            self.assertTrue(closed.is_closed(opening))
            closed.validate(opening)
            self.assertEqual(opening.ebelge_closed, 1)
        # Only invoices have opening entries closed by themselves.
        self.assertFalse(closed.is_closed(doc("Stock Entry", is_opening="Yes")))
        self.assertFalse(closed.is_closed(doc(is_opening="No")))

    def test_return_of_an_opening_invoice_can_be_sent(self):
        """ERPNext copies is_opening into the return; the return is issued now, as an e-document."""
        for doctype in closed.INVOICES:
            with self.subTest(doctype=doctype):
                credit_note = doc(doctype, is_opening="Yes", is_return=1, ebelge_closed=0)
                self.assertFalse(closed.is_closed(credit_note))
                closed.validate(credit_note)
                self.assertEqual(credit_note.ebelge_closed, 0)
                self.assertTrue(closed.is_closed(doc(doctype, is_opening="Yes", is_return=1, ebelge_closed=1)))

    def test_ticked_document_is_not_built(self):
        builders = (
            (sales_invoice, "make_ubl_invoice", ("ACC-0001", "ABC2026000000001", "TEMELFATURA")),
            (purchase_return, "make_ubl_purchase_return", ("ACC-0001", "ABC2026000000001", "TEMELFATURA")),
            (delivery_note, "make_ubl_despatch", ("ACC-0001", "IRS2026000000001")),
            (stock_entry, "make_ubl_despatch_from_stock_entry", ("ACC-0001", "IRS2026000000001")),
        )
        for module, builder, args in builders:
            with self.subTest(builder=builder), patch.object(module.frappe, "get_doc", return_value=doc(ebelge_closed=1)):
                with self.assertRaisesRegex(frappe.ValidationError, "gönderimine kapalı"):
                    getattr(module, builder)(*args)

    def test_trebelge_does_not_queue_a_closed_invoice(self):
        invoice = doc(docstatus=1, is_opening="Yes")
        with patch.object(sending.frappe, "get_doc", return_value=invoice), patch.object(sending, "_integrator") as integrator:
            with self.assertRaisesRegex(frappe.ValidationError, "gönderimine kapalı"):
                sending.send_sales_invoice("ACC-0001")
        integrator.assert_not_called()

    def test_sent_document_keeps_its_state(self):
        before = doc(ebelge_closed=0)
        with patch("trebelge.sent.is_sent", return_value=True):
            with self.assertRaisesRegex(frappe.ValidationError, "gönderildi"):
                closed.validate(doc(before=before, ebelge_closed=1))
            closed.validate(doc(before=before, ebelge_closed=0, efatura_alias="x"))  # other changes: not this check's
        with patch("trebelge.sent.is_sent", return_value=False):
            closed.validate(doc(before=before, ebelge_closed=1))

    def test_closed_delivery_note_does_not_stop_the_invoice(self):
        invoice = FakeDoc(items=[FakeDoc(delivery_note="DN-1"), FakeDoc(delivery_note="DN-2")])
        records = {"Kayıt": ["DN-1", "DN-2"]}

        def get_all(doctype, filters=None, pluck=None, **kwargs):
            if doctype in records:
                return records[doctype]
            if doctype == "Delivery Note" and filters.get(closed.FIELD):
                return ["DN-1"]
            return []

        with (
            patch.object(sales_invoice.frappe, "get_hooks", return_value=["Kayıt"]),
            patch.object(sales_invoice.frappe, "get_meta") as meta,
            patch.object(frappe, "get_all", side_effect=get_all),
        ):
            meta.return_value.has_field.return_value = True
            with self.assertRaisesRegex(frappe.ValidationError, "DN-2") as raised:
                sales_invoice.sent_despatches(invoice)
            self.assertNotIn("DN-1", str(raised.exception))
            records["Kayıt"] = ["DN-1"]
            self.assertEqual(sales_invoice.sent_despatches(invoice), [])

    def test_bulk_closes_each_document_by_saving_it(self):
        rows = [
            frappe._dict(name="A", docstatus=1, ebelge_closed=0),
            frappe._dict(name="B", docstatus=1, ebelge_closed=1),  # already closed
            frappe._dict(name="C", docstatus=2, ebelge_closed=0),  # cancelled
            frappe._dict(name="D", docstatus=1, ebelge_closed=0),  # its save fails
        ]
        saved = []

        def get_doc(doctype, name):
            document = FakeDoc(doctype=doctype, name=name)

            def save():
                if name == "D":
                    frappe.throw("D gönderildi")
                saved.append((name, document.ebelge_closed))

            document.save = save
            return document

        with (
            patch.object(closed.frappe, "get_all", return_value=rows),
            patch.object(closed.frappe, "get_doc", side_effect=get_doc),
            patch.object(closed.frappe.db, "savepoint"),
            patch.object(closed.frappe.db, "rollback") as rollback,
        ):
            result = closed.apply("Sales Invoice", ["A", "B", "C", "D"], 1)
        self.assertEqual(saved, [("A", 1)])
        self.assertEqual((result["changed"], result["unchanged"], list(result["failed"])), (["A"], ["B", "C"], ["D"]))
        rollback.assert_called_once_with(save_point=closed.SAVEPOINT)

    def test_bulk_refuses_other_doctypes(self):
        with self.assertRaises(frappe.ValidationError):
            closed.set_closed("Journal Entry", ["JV-1"])

    def test_hooks_check_every_document(self):
        for doctype in closed.DOCTYPES:
            with self.subTest(doctype=doctype):
                events = hooks.doc_events[doctype]
                for event in ("validate", "before_update_after_submit"):
                    methods = events[event] if isinstance(events[event], list) else [events[event]]
                    self.assertIn("trebelge.closed.validate", methods)
                scripts = hooks.doctype_list_js[doctype]
                self.assertIn("public/js/ebelge_closed_list.js", scripts if isinstance(scripts, list) else [scripts])
