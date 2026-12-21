"""e-Belge Notları: automatic rows rebuilt, the user's rows kept after them (trebelge.notes)."""

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge.notes import AUTOMATIC, EDITED, MANUAL, TABLE, differences, ebelge_notes, rows_after
from trebelge.outgoing.sales_invoice import make_ubl_invoice
from trebelge.scenarios import send_warnings
from trebelge.tests.test_outgoing_sales_invoice import INVOICE_ID, SalesInvoiceCase


def _row(note, source):
    return SimpleNamespace(note=note, source=source)


class TestNotesTable(UnitTestCase):
    def test_automatic_rows_are_rebuilt_and_manual_rows_kept_after_them(self) -> None:
        rows = [
            _row("Yalnız Yüz TL", AUTOMATIC),
            _row("Teslimat: depo 2", MANUAL),
            _row("eski banka hesabı", AUTOMATIC),
            _row("Sipariş no 17", MANUAL),
        ]
        self.assertEqual(
            rows_after(rows, ["Yalnız Yüzon TL", "Vade: 31.12.2026"]),
            [
                {"note": "Yalnız Yüzon TL", "source": AUTOMATIC},
                {"note": "Vade: 31.12.2026", "source": AUTOMATIC},
                {"note": "Teslimat: depo 2", "source": MANUAL},
                {"note": "Sipariş no 17", "source": MANUAL},
            ],
        )

    def test_an_outdated_automatic_row_does_not_survive(self) -> None:
        rows = [_row("eski tutar", AUTOMATIC)]
        self.assertEqual(rows_after(rows, ["Yalnız Yüz TL"]), [{"note": "Yalnız Yüz TL", "source": AUTOMATIC}])

    def test_empty_rows_are_dropped(self) -> None:
        rows = [_row("  ", MANUAL), _row(None, MANUAL)]
        self.assertEqual(rows_after(rows, ["", "Yalnız Yüz TL"]), [{"note": "Yalnız Yüz TL", "source": AUTOMATIC}])

    def test_the_ebelge_gets_the_automatic_notes_then_the_users(self) -> None:
        doc = frappe._dict({TABLE: [_row("eski", AUTOMATIC), _row(" Teslimat: depo 2 ", MANUAL), _row("", MANUAL)]})
        self.assertEqual(ebelge_notes(doc, ["Yalnız Yüz TL"]), ["Yalnız Yüz TL", "Teslimat: depo 2"])

    def test_edited_notes_go_as_they_are(self) -> None:
        rows = [_row("Benim notum", AUTOMATIC), _row(" Teslimat: depo 2 ", MANUAL), _row("", MANUAL)]
        doc = frappe._dict({TABLE: rows, EDITED: 1})
        self.assertEqual(ebelge_notes(doc, ["Yalnız Yüz TL"]), ["Benim notum", "Teslimat: depo 2"])


class TestEditedNotes(SalesInvoiceCase):
    """The user edits or deletes an automatic row: the e-Belge gets the rows as they are."""

    NOTE = "Kapıda teslim"

    def _change(self, si, text: str, new: str | None = None):
        """As the form does: the document saved with the row edited, or without it."""
        si = frappe.get_doc(si.doctype, si.name)
        row = next(row for row in si.get(TABLE) if row.note == text)
        if new:
            row.note = new
        else:
            si.set(TABLE, [r for r in si.get(TABLE) if r is not row])
        si.save()
        return frappe.get_doc(si.doctype, si.name)

    def _draft(self, **values):
        draft = frappe.copy_doc(self._invoice(**values))
        draft.docstatus = 0
        return draft.insert()

    def _texts(self, si) -> list[str]:
        return [row.note for row in si.get(TABLE)]

    def _sent(self, si) -> list[str]:
        ubl = make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA")
        return [row.note for row in frappe.get_doc("UBL TR Invoice", ubl).note]

    def test_deleted_after_submit(self) -> None:
        si = self._invoice(remarks=self.NOTE)
        self.assertFalse(si.get(EDITED))
        self.assertIn(self.NOTE, self._sent(si))
        si = self._change(si, self.NOTE)
        self.assertTrue(si.get(EDITED))
        si.save()  # not built again
        self.assertNotIn(self.NOTE, self._texts(si))
        self.assertEqual(self._sent(si), self._texts(si))

    def test_edited_after_submit(self) -> None:
        si = self._change(self._invoice(remarks=self.NOTE), self.NOTE, "Depoda teslim")
        si.save()
        self.assertIn("Depoda teslim", self._sent(si))
        self.assertNotIn(self.NOTE, self._sent(si))

    def test_changed_on_a_draft_and_submitted(self) -> None:
        draft = self._change(self._draft(remarks=self.NOTE), self.NOTE)
        draft.submit()
        self.assertNotIn(self.NOTE, self._sent(draft))

    def test_unticked_the_automatic_notes_are_built_again(self) -> None:
        si = self._invoice(remarks=self.NOTE)
        notes = self._texts(si)
        si = self._change(si, self.NOTE)
        si.append(TABLE, {"note": "Elle not", "source": MANUAL})
        si.set(EDITED, 0)
        si.save()
        self.assertEqual(self._texts(si), [*notes, "Elle not"])
        self.assertFalse(si.get(EDITED))

    def _said(self, action) -> str:
        frappe.clear_messages()
        action()
        return str(frappe.get_message_log())

    def test_differences_are_said_when_they_change_and_on_submit(self) -> None:
        draft = self._draft(remarks=self.NOTE)
        words = self._texts(draft)[0]
        draft = self._change(draft, words)
        self.assertEqual(differences(draft), [f"Belgeden oluşan not e-Belgede yok: {words}"])
        self.assertNotIn(words, self._said(draft.save))  # said when it was deleted
        draft.remarks = "Depoda teslim"
        said = self._said(draft.save)
        self.assertIn(self.NOTE, self._texts(draft))  # kept as the user left it
        self.assertIn(f"uyuşmuyor: {self.NOTE}", said)
        self.assertIn("e-Belgede yok: Depoda teslim", said)
        self.assertIn(f"uyuşmuyor: {self.NOTE}", self._said(draft.submit))

    def test_deleting_a_row_is_said(self) -> None:
        si = self._invoice(remarks=self.NOTE)
        self.assertIn(f"e-Belgede yok: {self.NOTE}", self._said(lambda: self._change(si, self.NOTE)))

    def test_the_send_confirmation_lists_the_differences(self) -> None:
        si = self._invoice(remarks=self.NOTE)
        self.assertFalse([m for m in send_warnings(si.doctype, si.name) if self.NOTE in m])
        self._change(si, self.NOTE, "Depoda teslim")
        found = send_warnings(si.doctype, si.name)
        self.assertIn("e-Belge Notu belgeyle uyuşmuyor: Depoda teslim", found)
        self.assertIn(f"Belgeden oluşan not e-Belgede yok: {self.NOTE}", found)

    def test_manual_rows_do_not_stop_the_automatic_ones(self) -> None:
        si = self._invoice()
        si.append(TABLE, {"note": "Elle not", "source": MANUAL})
        si.save()
        si = self._change(si, "Elle not")
        self.assertFalse(si.get(EDITED))

    def test_a_sent_documents_notes_are_fixed(self) -> None:
        si = self._change(self._invoice(remarks=self.NOTE), self.NOTE)
        si.set(EDITED, 0)
        with patch("trebelge.sent.is_sent", return_value=True), self.assertRaises(frappe.ValidationError):
            si.save()
