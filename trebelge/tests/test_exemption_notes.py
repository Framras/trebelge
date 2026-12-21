# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from contextlib import nullcontext
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge.outgoing import exemption_notes, sales_invoice

REAL_GET_ALL = frappe.get_all
TEMPLATE = "{{ diib.belge_tarihi }} tarih ve {{ diib.belge_no }} sayılı DİİB ({{ line_code }}, {{ gtip }}, {{ diib_tanim }}): {{ row.item_name }}"


def _row(name, idx, item="I1", diib="D1", code="12345678901", item_name="Parça", tanim="Tampon"):
    return frappe._dict(name=name, idx=idx, item_code=item, diib=diib, gib_diib_line_code=code, diib_tanim=tanim, item_name=item_name)


def _get_all(doctype, filters=None, fields=None, **kwargs):
    if doctype == exemption_notes.CODE_DOCTYPE:
        return [frappe._dict(name="702", ebelge_note_template=TEMPLATE), frappe._dict(name="701", ebelge_note_template=" ")]
    if doctype == "TR DIIB":
        return [frappe._dict(name="D1", belge_no="2026/D1-1", belge_tarihi="2026-01-02", party_name="Alıcı", tax_id="1")]
    if doctype == "Item":
        return [frappe._dict(name="I1", customs_tariff_number="3926.90.97.90.14"), frappe._dict(name="I2", customs_tariff_number=None)]
    return REAL_GET_ALL(doctype, filters=filters, fields=fields, **kwargs)  # metadata


class TestTemplateNotes(UnitTestCase):
    def _notes(self, rows, codes, template=None):
        doc = frappe._dict(customer="C1", company="CO", items=rows)
        with (
            patch.object(exemption_notes.frappe, "get_all", side_effect=_get_all),
            patch.object(exemption_notes.frappe.db, "table_exists", return_value=True),
            patch.object(exemption_notes.company_format, "date_format", return_value="dd.mm.yyyy"),
            patch.object(exemption_notes.company_format, "number_format", return_value="#.###,##"),
            patch.object(exemption_notes, "templates", return_value={"702": template}) if template else nullcontext(),
        ):
            return exemption_notes.template_notes(doc, codes)

    def test_rendered_with_the_rows_diib(self):
        self.assertEqual(
            self._notes([_row("r1", 1)], {"r1": "702"}),
            ["Kalem 1: 02.01.2026 tarih ve 2026/D1-1 sayılı DİİB (12345678901, 392690979014, Tampon): Parça"],
        )

    def test_line_code_as_gib_gets_it_and_as_the_diib_prints_it(self):
        notes = self._notes([_row("r1", 1, code="26206176013")], {"r1": "702"}, template="{{ line_code }} {{ line_code_dotted }}")
        self.assertEqual(notes, ["Kalem 1: 26206176013 26.2.06176.013"])

    def test_other_dates_and_numbers_as_the_company_country_writes_them(self):
        row = _row("r1", 1)
        row.qty, row.posting = 1500, "2026-03-04"
        notes = self._notes([row], {"r1": "702"}, template="{{ format_date(row.posting) }} {{ format_number(row.qty, 0) }} {{ format_number(row.qty) }}")
        self.assertEqual(notes, ["Kalem 1: 04.03.2026 1.500 1.500,00"])

    def test_rows_with_the_same_wording_share_a_note_with_their_numbers(self):
        rows = [_row("r1", 1), _row("r2", 2, code="12345678902"), _row("r3", 3), _row("r4", 4)]
        notes = self._notes(rows, {"r1": "702", "r2": "702", "r3": "702"}, template="DİİB satırı {{ line_code }}")
        self.assertEqual(notes, ["Kalem 1, 3: DİİB satırı 12345678901", "Kalem 2: DİİB satırı 12345678902"])

    def test_no_template_no_note(self):
        self.assertEqual(self._notes([_row("r1", 1)], {"r1": "701"}), [])
        self.assertEqual(self._notes([_row("r1", 1)], {"r1": "301"}), [])
        with patch.object(exemption_notes.frappe, "get_all") as get_all:
            self.assertEqual(exemption_notes.template_notes(frappe._dict(items=[]), {}), [])
        get_all.assert_not_called()

    def test_broken_template_is_refused_with_its_code(self):
        def broken(doctype, **kwargs):
            if doctype == exemption_notes.CODE_DOCTYPE:
                return [frappe._dict(name="702", ebelge_note_template="{{ diib.belge_no ")]
            return _get_all(doctype, **kwargs)

        doc = frappe._dict(customer="C1", items=[_row("r1", 1)])
        with (
            patch.object(exemption_notes.frappe, "get_all", side_effect=broken),
            patch.object(exemption_notes.frappe.db, "table_exists", return_value=True),
            self.assertRaises(frappe.ValidationError) as raised,
        ):
            exemption_notes.template_notes(doc, {"r1": "702"})
        self.assertIn("702", str(raised.exception))


class TestInvoiceNotes(UnitTestCase):
    """The legal notes follow the other notes, with or without the notes hook."""

    def _notes(self, hooks):
        si = frappe._dict(remarks="Açıklama", items=[])
        line_taxes = {"r1": [{"code": "702", "reason": "DİİB"}], "r2": []}
        with (
            patch.object(sales_invoice, "amount_in_words", return_value="Yalnız"),
            patch.object(sales_invoice.frappe, "get_hooks", return_value=hooks),
            patch.object(sales_invoice.frappe, "get_attr", return_value=lambda si, context: ["Hook", "Yasal"]),
            patch.object(exemption_notes, "template_notes", return_value=["Yasal", "Yasal 2"]) as legal,
        ):
            return sales_invoice._notes(si, line_taxes), legal

    def test_without_hook(self):
        notes, legal = self._notes([])
        self.assertEqual(notes, ["Yalnız", "Açıklama", "Yasal", "Yasal 2"])
        self.assertEqual(legal.call_args.args[1], {"r1": "702"})

    def test_hook_still_applies(self):
        notes, _legal = self._notes(["app.notes"])
        self.assertEqual(notes, ["Hook", "Yasal", "Yasal 2"])
