# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import incoming_supplier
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
