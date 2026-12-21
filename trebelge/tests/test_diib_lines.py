# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import incoming_diib, scenarios
from trebelge.outgoing import export

TABLES = {
    "UBL TR Deliveries": [("L1", "D1"), ("L2", "D2"), ("L3", "D3")],
    "UBL TR TransportHandlingUnits": [("S1", "T1"), ("S2", "T2")],
    "UBL TR CustomsDeclarations": [("T1", "C1"), ("T2", "C2")],
}
LINKS = {
    "UBL TR Delivery": [("D1", "S1"), ("D2", "S2"), ("D3", None)],
    "UBL TR CustomsDeclaration": [("C1", "P1"), ("C2", "P2")],
}
FIELDS = {
    "UBL TR Deliveries": "delivery",
    "UBL TR TransportHandlingUnits": "transporthandlingunit",
    "UBL TR CustomsDeclarations": "customsdeclaration",
    "UBL TR Delivery": "shipment",
    "UBL TR CustomsDeclaration": "issuerparty",
}


def _get_all(doctype, filters=None, fields=None, **kwargs):
    if doctype == "UBL TR PartyIdentification":
        assert filters["schemeid"] == export.DIIB_SCHEME
        return [frappe._dict(parent="P1", id=" 12345678901 ")] if "P1" in filters["parent"][1] else []
    names = filters.get("parent", filters.get("name"))[1]
    key = "parent" if "parent" in filters else "name"
    rows = TABLES.get(doctype) or LINKS[doctype]
    return [frappe._dict({key: a, FIELDS[doctype]: b}) for a, b in rows if a in names]


class TestReceivedLineCodes(UnitTestCase):
    def test_codes_by_line(self):
        with patch.object(incoming_diib.frappe, "get_all", side_effect=_get_all):
            self.assertEqual(incoming_diib.line_codes(["L1", "L2", "L3"]), {"L1": "12345678901"})

    def test_no_lines_no_query(self):
        with patch.object(incoming_diib.frappe, "get_all") as get_all:
            self.assertEqual(incoming_diib.line_codes([]), {})
        get_all.assert_not_called()

    def test_row_values(self):
        self.assertEqual(incoming_diib.row_values("12345678901", ["DIIB-1"]), {"gib_diib_line_code": "12345678901", "gib_diib_line_code_fixed": 1, "diib": "DIIB-1"})
        self.assertEqual(incoming_diib.row_values("12345678901", ["DIIB-1", "DIIB-2"]), {"gib_diib_line_code": "12345678901", "gib_diib_line_code_fixed": 1})
        self.assertEqual(incoming_diib.row_values("12345678901", []), {"gib_diib_line_code": "12345678901", "gib_diib_line_code_fixed": 1})
        self.assertEqual(incoming_diib.row_values("12.3.45678.901", ["DIIB-1"]), {})
        self.assertEqual(incoming_diib.row_values(None, ["DIIB-1"]), {})

    def test_notes(self):
        cases = (
            ({}, [], 0),
            ({"L1": "12345678901"}, ["DIIB-1"], 0),
            ({"L1": "12345678901"}, [], 1),
            ({"L1": "12345678901"}, ["DIIB-1", "DIIB-2"], 1),
            ({"L1": "12.3.45678.901"}, ["DIIB-1"], 1),
        )
        for codes, permits, comments in cases:
            pi = frappe._dict(company="Co", add_comment=lambda *a: calls.append(a))
            calls = []
            incoming_diib.note(pi, codes, permits)
            self.assertEqual(len(calls), comments, (codes, permits))


def _line(idx, code=None, diib=None, item="I1"):
    return frappe._dict(idx=idx, item_code=item, gib_diib_line_code=code, diib=diib)


class TestDiibProblems(UnitTestCase):
    def _problems(self, *items, gtip="392690979014"):
        doc = frappe._dict(items=list(items))
        with patch.object(export, "gtip_codes", return_value={"I1": gtip}):
            return export.diib_problems(doc), export.diib_gib_problems(doc)

    def test_complete_lines(self):
        self.assertEqual(self._problems(_line(1, "12345678901", "DIIB-1")), ([], []))

    def test_missing_diib_is_only_a_warning(self):
        warned, refused = self._problems(_line(1, "12345678901"), _line(2, "12345678902", "DIIB-1"))
        self.assertEqual(refused, [])
        self.assertEqual(len(warned), 1)
        self.assertIn("1", warned[0])

    def test_our_diib_without_its_line_is_only_a_warning(self):
        line = _line(1, "12345678901", "DIIB-1")
        line.seller_diib = "DIIB-2"
        warned, refused = self._problems(line)
        self.assertEqual((len(warned), refused), (1, []))
        line.gib_seller_diib_line_code = "98765432101"
        self.assertEqual(self._problems(line), ([], []))

    def test_gib_rules_are_refused(self):
        warned, refused = self._problems(_line(1, "123", "DIIB-1"), _line(2, "12345678902", "DIIB-1"), gtip="3926")
        self.assertEqual(refused, [f"Kalem 1, 2: {export.GIB_702_MESSAGE}"])  # GİB's one message, as GİB words it
        self.assertEqual(warned, refused)
        with patch.object(export, "gtip_codes", return_value={"I1": "3926"}), self.assertRaises(frappe.ValidationError):
            export.check_diib(frappe._dict(items=[_line(1, "123", "DIIB-1")]))

    def test_hint_only_for_702(self):
        doc = frappe._dict(items=[_line(1)])
        self.assertIsNone(scenarios.diib_hint(doc, {"r1": {"code": "701"}}))
        with patch.object(export, "gtip_codes", return_value={"I1": "392690979014"}):
            self.assertIn("DİİB", scenarios.diib_hint(doc, {"r1": {"code": "702"}}))
