"""U-E: references between documents (invoice line → e-İrsaliye line, İrsaliye Yanıtı → our
order) and the supplier's IBAN offered as a Bank Account."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import received
from trebelge.outgoing import sales_invoice


def _tables(tables):
    def get_all(doctype, filters=None, fields=None, pluck=None, **_kwargs):
        rows = [frappe._dict(r) for r in tables.get(doctype, [])]
        for field, value in (filters or {}).items():
            if isinstance(value, list) and value[0] == "in":
                rows = [r for r in rows if r.get(field) in value[1]]
            elif not isinstance(value, list):
                rows = [r for r in rows if r.get(field) == value]
        if pluck:
            return [r[pluck] for r in rows]
        if _kwargs.get("as_list"):
            return [tuple(r[f] for f in fields) for r in rows]
        return rows

    return get_all


class _Invoice(frappe._dict):
    """A Sales Invoice stand-in whose ``items`` is the table, as on a Document."""

    @property
    def items(self):
        return self["items"]


class TestDespatchLines(UnitTestCase):
    def test_only_the_referenced_e_irsaliye(self):
        si = _Invoice(items=[
            frappe._dict(name="S1", delivery_note="DN-1", dn_detail="D1"),
            frappe._dict(name="S2", delivery_note="DN-2", dn_detail="D2"),  # paper despatch: no number
            frappe._dict(name="S3", delivery_note=None, dn_detail=None),
        ])
        tables = {
            "Delivery Note Item": [{"name": "D1", "parent": "DN-1", "idx": 4}, {"name": "D2", "parent": "DN-2", "idx": 1}],
            "Delivery Note": [{"name": "DN-1", "eirsaliye_no": "ABC2026000000077", "posting_date": "2026-12-01"},
                              {"name": "DN-2", "eirsaliye_no": "", "posting_date": "2026-12-02"}],
        }
        made = []
        with (
            patch("trebelge.portal.NUMBER_FIELDS", {"Delivery Note": "eirsaliye_no"}),
            patch.object(frappe, "get_meta", return_value=frappe._dict(has_field=lambda field: True)),
            patch.object(frappe, "get_all", side_effect=_tables(tables)),
            patch.object(sales_invoice, "_record", side_effect=lambda doctype, values: made.append((doctype, values)) or f"R{len(made)}"),
        ):
            found = sales_invoice.despatch_line_references(si, {"ABC2026000000077"})
        self.assertEqual(list(found), ["S1"])
        self.assertEqual(made, [
            ("UBL TR DocumentReference", {"id": "ABC2026000000077", "issuedate": "2026-12-01"}),
            ("UBL TR LineReference", {"lineid": "4", "documentreference": "R1"}),
        ])
        self.assertEqual(sales_invoice.despatch_line_references(si, set()), {})


class TestOrderedRows(UnitTestCase):
    def test_order_date_and_row_no(self):
        tables = {
            "Purchase Order Item": [{"name": "P1", "parent": "PO-1", "idx": 2}],
            "Purchase Order": [{"name": "PO-1", "transaction_date": "2026-11-15"}],
        }
        with patch.object(frappe, "get_all", side_effect=_tables(tables)):
            self.assertEqual(received._ordered_rows(["P1"]), {"P1": ("PO-1", "2026-11-15", 2)})
        self.assertEqual(received._ordered_rows([]), {})


class TestSupplierIban(UnitTestCase):
    def test_known_and_new(self):
        doc = frappe._dict(document_type="e-Fatura", ubl_invoice="U", supplier="SUP", check_permission=lambda perm: None)
        tables = {
            "UBL TR Payment Means": [{"parent": "U", "parenttype": "UBL TR Invoice", "paymentmeans": "M1"},
                                     {"parent": "U", "parenttype": "UBL TR Invoice", "paymentmeans": "M2"}],
            "UBL TR PaymentMeans": [{"name": "M1", "payeefinancialaccount": "F1"}, {"name": "M2", "payeefinancialaccount": "F2"}],
            "UBL TR FinancialAccount": [{"name": "F1", "id": "TR33 0006 1005 1978 6457 8413 26"}, {"name": "F2", "id": "TR120006400000112345678901"}],
            "Bank Account": [{"name": "BA-1", "party_type": "Supplier", "party": "SUP", "iban": "tr330006100519786457841326", "bank_account_no": None}],
        }
        with patch.object(frappe, "get_doc", return_value=doc), patch.object(frappe, "get_all", side_effect=_tables(tables)):
            self.assertEqual(received.supplier_iban("X"), {"ibans": [
                {"iban": "TR330006100519786457841326", "bank_account": "BA-1"},
                {"iban": "TR120006400000112345678901", "bank_account": None},
            ]})

    def test_not_an_invoice(self):
        doc = frappe._dict(document_type="e-İrsaliye", ubl_invoice=None, check_permission=lambda perm: None)
        with patch.object(frappe, "get_doc", return_value=doc):
            self.assertEqual(received.supplier_iban("X"), {"ibans": []})
