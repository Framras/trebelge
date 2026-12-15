# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import incoming_supplier, party
from trebelge.incoming_supplier import find_tax_office, supplier_values

OFFICES = [
    frappe._dict(name=f"{name} V.D. ({city})", tax_office_code=code, tax_office_name=name, province_name=city)
    for code, name, city in (
        ("16253", "Çekirge", "BURSA"),
        ("35250", "Ereğli", "KONYA"),
        ("67250", "Ereğli", "ZONGULDAK"),
        ("34001", "Hasan Tahsin", "İZMİR"),
    )
]


class TestIncomingSupplier(UnitTestCase):
    def setUp(self):
        patcher = patch.object(incoming_supplier.frappe, "get_all", return_value=OFFICES)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_tax_office_is_found_by_code_or_name(self):
        for written in (
            "16253", "ÇEKİRGE VERGİ DAİRESİ MÜDÜRLÜĞÜ", "Çekirge V.D.", "CEKIRGE VD", "çekirge", "Çekirge Vergi Dairesi",
        ):
            with self.subTest(written=written):
                self.assertEqual(find_tax_office([written]), "Çekirge V.D. (BURSA)")
        self.assertEqual(find_tax_office(["HASAN TAHSİN VERGİ DAİRESİ"]), "Hasan Tahsin V.D. (İZMİR)")

    def test_tax_office_that_is_not_certain_is_left_to_the_user(self):
        self.assertIsNone(find_tax_office(["Bilinmeyen V.D."]))
        self.assertIsNone(find_tax_office(["KDV", "0015", "V.D."]))
        self.assertIsNone(find_tax_office(["Ereğli"]))
        self.assertEqual(find_tax_office(["Ereğli"], "Zonguldak"), "Ereğli V.D. (ZONGULDAK)")

    def test_unread_document_gives_name_and_tax_id(self):
        self.assertEqual(
            supplier_values(None, "12345678901", "Ali  Veli"),
            {"tax_id": "12345678901", "supplier_type": "Individual", "supplier_name": "Ali Veli"},
        )


class TestSupplierAddress(UnitTestCase):
    """The default billing address a new supplier gets from its received e-Belge."""

    VALUES = {"address_line1": "Deneme Cad. 1", "county": "Nilüfer", "city": "Bursa", "country": "Türkiye"}

    def _create(self, linked=None, values=None, in_insert=True):
        doc = MagicMock(supplier_name="Deneme A.Ş.", tax_id="1234567890")
        doc.name, doc.flags = "S-1", frappe._dict(in_insert=in_insert)
        with (
            patch.object(incoming_supplier.frappe, "db", MagicMock(exists=MagicMock(return_value=linked))),
            patch.object(incoming_supplier.frappe, "get_doc") as get_doc,
            patch.object(incoming_supplier, "address_values", return_value=values),
            patch.object(incoming_supplier, "get_address_display", return_value="display"),
        ):
            get_doc.return_value.insert.return_value.name = "A-1"
            incoming_supplier.create_address(doc)
        return doc, get_doc

    def test_new_supplier_gets_a_default_billing_address(self):
        doc, get_doc = self._create(values=self.VALUES)
        address = get_doc.call_args.args[0]
        self.assertEqual((address["doctype"], address["address_type"], address["is_primary_address"]), ("Address", "Billing", 1))
        self.assertEqual(address["links"], [{"link_doctype": "Supplier", "link_name": "S-1"}])
        self.assertEqual(address["county"], "Nilüfer")
        doc.db_set.assert_called_once_with({"supplier_primary_address": "A-1", "primary_address": "display"})

    def test_no_address_for_a_saved_supplier_one_that_has_one_or_without_e_belge(self):
        for case in ({"in_insert": False, "values": self.VALUES}, {"linked": "A-0", "values": self.VALUES}, {"values": None}):
            with self.subTest(case=case):
                self.assertFalse(self._create(**case)[1].called)

    def test_country_left_out_of_the_document_is_turkey(self):
        written = frappe._dict(streetname="Deneme Cad.", buildingname=None, buildingnumber=[], citysubdivisionname="Nilüfer",
            cityname="Bursa", postalzone=None, country=None)
        with (
            patch.object(incoming_supplier.frappe, "get_doc", return_value=written),
            patch.object(incoming_supplier, "record_for", side_effect=lambda _list, code: {"TR": "Türkiye"}.get(code)),
        ):
            self.assertEqual(incoming_supplier._address("x")["country"], "Türkiye")


class TestAddressOfSupplier(UnitTestCase):
    """party.supplier_address: the card's address before the document's."""

    def _address(self, assigned=None, disabled=0, default=(), written="INVOICE"):
        db = MagicMock()
        db.get_value.side_effect = lambda doctype, name, field: assigned if doctype == "Supplier" else disabled
        with patch.object(party.frappe, "db", db), patch.object(party.frappe, "get_all", return_value=list(default)):
            return party.supplier_address("S-1", written)

    def test_order(self):
        self.assertEqual(self._address(assigned="CARD", default=["DEFAULT"]), "CARD")
        self.assertEqual(self._address(assigned="CARD", disabled=1, default=["DEFAULT"]), "DEFAULT")
        self.assertEqual(self._address(default=["DEFAULT"]), "DEFAULT")
        self.assertEqual(self._address(), "INVOICE")
        self.assertIsNone(self._address(written=None))
