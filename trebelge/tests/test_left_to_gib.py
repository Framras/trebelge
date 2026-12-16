# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""What trebelge leaves to GİB's check: each document is complete and valid, one value is taken away, the XML
is still built and GİB's schematron (not only the XSD) refuses it."""

from __future__ import annotations

from unittest.mock import patch

import frappe
from lxml import etree

from trebelge.gib_validation import validate_schematron
from trebelge.outgoing import taxfree
from trebelge.outgoing.delivery_note import make_ubl_despatch
from trebelge.outgoing.despatch_xml import despatch_xml
from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned
from trebelge.outgoing.sales_invoice import make_ubl_invoice
from trebelge.outgoing.stock_entry import make_ubl_despatch_from_stock_entry
from trebelge.tests.test_outgoing_delivery_note import DESPATCH_ID, DeliveryNoteCase
from trebelge.tests.test_outgoing_sales_invoice import INVOICE_ID, ExportCase
from trebelge.tests.test_outgoing_stock_entry import StockEntryCase

KUNYE = "1234567890123456789"


class LeftToGib:
    """``build(doc, profile)`` gives the XML as the submit check builds it."""

    def assert_refused(self, doc, profile: str, changes: dict[str, dict], row_changes: dict[str, dict] | None = None):
        """``changes`` / ``row_changes``: what is missing -> the fields of the document / its first row."""
        errors, _expected = validate_unsigned(self.build(doc, profile), profile)
        self.assertEqual(errors, [], "the complete document must be valid")
        targets = [(doc, reason, values) for reason, values in changes.items()]
        targets += [(doc.items[0], reason, values) for reason, values in (row_changes or {}).items()]
        for target, reason, values in targets:
            before = {field: target.get(field) for field in values}
            with self.subTest(reason):
                target.db_set(values, update_modified=False)
                xml = self.build(doc, profile)
                self.assertTrue(validate_schematron(xml, earchive=profile == "EARSIVFATURA"), xml.decode())
            target.db_set(before, update_modified=False)


class TestDespatch(LeftToGib, DeliveryNoteCase):
    def build(self, doc, profile):
        return despatch_xml(make_ubl_despatch(doc.name, DESPATCH_ID, profile))

    def test_transport(self):
        dn = self._delivery_note(driver=self.driver.name, vehicle_no="35ABC123", gib_trailer_plate="35DR456")
        self.assert_refused(
            dn,
            "TEMELIRSALIYE",
            {
                "neither carrier nor driver": {"driver": None, "vehicle_no": None},
                "driver without plate": {"vehicle_no": None},
                "invalid plate": {"vehicle_no": "35 ABC/123"},
                "invalid trailer plate": {"gib_trailer_plate": "35 DR 45*"},
            },
        )

    def test_the_submit_is_refused_with_gibs_message(self):
        from trebelge import submit_check

        dn = self._delivery_note()  # no carrier, no driver; this class does not check on submit
        with patch.object(submit_check, "is_sent_here", return_value=True):
            with self.assertRaisesRegex(frappe.ValidationError, "DriverPerson veya .*CarrierParty"):
                submit_check.check(dn)

    def test_hks(self):
        dn = self._delivery_note(transporter=self.transporter.name)
        for row in dn.items:
            row.db_set("hks_kunye_no", KUNYE)
        self.assert_refused(dn, "HKSIRSALIYE", {}, {"no künye": {"hks_kunye_no": None}, "short": {"hks_kunye_no": "123"}})

    def test_idis(self):
        dn = self._delivery_note(transporter=self.transporter.name)
        dn.db_set("idis_shipment_no", "SE-1345840")
        for row in dn.items:
            row.db_set("idis_label_nos", "AB1234567")
        self.assert_refused(
            dn,
            "IDISIRSALIYE",
            {"no shipment": {"idis_shipment_no": None}, "bad shipment": {"idis_shipment_no": "X1"}},
            {"no label": {"idis_label_nos": None}, "bad label": {"idis_label_nos": "X1"}},
        )


class TestStockEntry(LeftToGib, StockEntryCase):
    def build(self, doc, profile):
        return despatch_xml(make_ubl_despatch_from_stock_entry(doc.name, DESPATCH_ID))

    def test_transport(self):
        self.assert_refused(
            self._stock_entry(),
            "TEMELIRSALIYE",
            {"no driver": {"driver": None, "vehicle_no": None}, "no plate": {"vehicle_no": None}},
        )


class TestInvoice(LeftToGib, ExportCase):
    def build(self, doc, profile):
        return invoice_xml(make_ubl_invoice(doc.name, INVOICE_ID, profile))

    def test_export(self):
        si = self._export_invoice()
        self.assert_refused(
            si,
            "IHRACAT",
            {
                "no Incoterm": {"incoterm": None},
                "Incoterm not in GİB's list": {"incoterm": "XXX"},
                "no transport mode": {"gib_transport_mode": None},
            },
        )
        frappe.db.set_value("Company", self.company, "vergi_dairesi", None)
        frappe.clear_document_cache("Company", self.company)
        self.assertTrue(validate_schematron(self.build(si, "IHRACAT")))

    def test_hks(self):
        si = self._invoice()
        for row in si.items:
            row.db_set("hks_kunye_no", KUNYE)
        self.assert_refused(si, "HKS", {}, {"no künye": {"hks_kunye_no": None}, "short": {"hks_kunye_no": "123"}})

    def test_idis(self):
        si = self._invoice()
        si.db_set("idis_shipment_no", "SE-1345840")
        for row in si.items:
            row.db_set("idis_label_nos", "AB1234567")
        self.assert_refused(
            si,
            "IDIS",
            {"no shipment": {"idis_shipment_no": None}, "bad shipment": {"idis_shipment_no": "X1"}},
            {"no label": {"idis_label_nos": None}, "bad label": {"idis_label_nos": "X1"}},
        )

    def test_charging(self):
        si = self._invoice()
        common = {"vehicle_plate": "35ABC123", "charge_start": "2026-12-01 08:00:00", "charge_end": "2026-12-01 09:00:00"}
        missing = {
            "no plate": {"vehicle_plate": None},
            "no start": {"charge_start": None},
            "no end": {"charge_end": None},
        }
        report = {"esu_report_id": "B0E502A8-122C-4061-BE02-8133A5788177", "esu_report_date": "2026-12-01"}
        si.db_set({"ebelge_invoice_type": "SARJ", **common, **report})
        self.assert_refused(
            si,
            "ENERJI",
            {
                **missing,
                "no report": {"esu_report_id": None},
                "report no GUID": {"esu_report_id": "x1"},
                "no report date": {"esu_report_date": None},
            },
        )
        si.db_set({"ebelge_invoice_type": "SARJANLIK", "esu_serial_no": "45225"})
        self.assert_refused(si, "ENERJI", {**missing, "no serial number": {"esu_serial_no": None}})

    def test_investment_incentive(self):
        si = self._invoice()
        si.db_set({"ytb_no": "123456", "ytb_date": "2025-01-01"})
        for row in si.items:
            row.db_set("ytb_expense_type", "04")
        self.assert_refused(
            si,
            "YATIRIMTESVIK",
            {"no certificate": {"ytb_no": None}, "short certificate": {"ytb_no": "12"}},
            {"no expense type": {"ytb_expense_type": None}},
        )

    def test_tax_free(self):
        supplier = frappe.get_doc(
            {
                "doctype": "Supplier",
                "supplier_name": "_Test eBelge Aracı Kurum",
                "supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}),
                "tax_id": "1111111114",
            }
        ).insert()
        from trebelge.tests.test_outgoing_sales_invoice import _address

        _address("_Test eBelge Aracı Kurum", "Supplier", supplier.name)
        si = self._fia_invoice(self._template("_Test eBelge ISTISNA 501", (self.vat, 20), code="501"), self._kdv())
        si.db_set(
            {
                "taxfree_first_name": "John",
                "taxfree_family_name": "Doe",
                "taxfree_nationality": frappe.db.get_value("Country", {"code": "gb"}),
                "taxfree_passport_no": "123456789",
                "taxfree_passport_date": "2020-01-15",
            }
        )
        chosen = frappe._dict({taxfree.INTERMEDIARY: supplier.name, taxfree.INTERMEDIARY_ALIAS: "urn:mail:a@example.com"})
        with patch.object(taxfree, "intermediary", return_value=chosen) as intermediary:
            self.assert_refused(
                si,
                taxfree.PROFILE,
                {"no passport": {"taxfree_passport_no": None}, "no nationality": {"taxfree_nationality": None}},
            )
            for reason, value in (
                ("no intermediary", frappe._dict()),
                ("no alias", frappe._dict({taxfree.INTERMEDIARY: supplier.name})),
            ):
                with self.subTest(reason):
                    intermediary.return_value = value
                    xml = self.build(si, taxfree.PROFILE)
                    self.assertTrue(validate_schematron(xml), etree.tostring(etree.fromstring(xml)).decode())
