"""e-Belge Notları: automatic rows rebuilt, the user's rows kept after them (trebelge.notes)."""

from types import SimpleNamespace

from frappe.tests import UnitTestCase

from trebelge.notes import AUTOMATIC, MANUAL, ebelge_notes, rows_after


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

    def test_an_edited_automatic_row_does_not_survive(self) -> None:
        rows = [_row("elle değiştirilmiş tutar", AUTOMATIC)]
        self.assertEqual(rows_after(rows, ["Yalnız Yüz TL"]), [{"note": "Yalnız Yüz TL", "source": AUTOMATIC}])

    def test_empty_rows_are_dropped(self) -> None:
        rows = [_row("  ", MANUAL), _row(None, MANUAL)]
        self.assertEqual(rows_after(rows, ["", "Yalnız Yüz TL"]), [{"note": "Yalnız Yüz TL", "source": AUTOMATIC}])

    def test_the_ebelge_gets_the_automatic_notes_then_the_users(self) -> None:
        doc = SimpleNamespace(get=lambda key, default=None: [
            _row("eski", AUTOMATIC), _row(" Teslimat: depo 2 ", MANUAL), _row("", MANUAL)
        ])
        self.assertEqual(ebelge_notes(doc, ["Yalnız Yüz TL"]), ["Yalnız Yüz TL", "Teslimat: depo 2"])
