"""A received address whose country is given by name only (IdentificationCode is optional in
UBL-TR; GİB's samples write <cbc:Name>Türkiye</cbc:Name> alone) gets its country from GİB's list."""

from unittest.mock import patch
from xml.etree import ElementTree as ET

import frappe
from frappe.tests import UnitTestCase

from trebelge.TRUBLCommonElementsStrategy import TRUBLCountry as module

CBC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2}"
CAC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2}"
# ERPNext's Country records and their binding to GİB's list; the list's own names.
COUNTRIES = ["Turkey", "Germany"]
BOUND = {"Turkey": "TR", "Germany": "DE"}
LIST = [
    frappe._dict(name="TR", countryname="Türkiye"),
    frappe._dict(name="DE", countryname="Almanya"),
    frappe._dict(name="XX", countryname="İki"),
    frappe._dict(name="YY", countryname="iki"),
]


def _get_all(doctype, **kwargs):
    return COUNTRIES if doctype == "Country" else LIST


def _code_for(code_list, doctype, name):
    return BOUND.get(name)


class TestCountryByName(UnitTestCase):
    def test_by_list_or_erpnext_name(self):
        with patch.object(frappe, "get_all", side_effect=_get_all), patch("trebelge.bindings.code_for", side_effect=_code_for):
            self.assertEqual(module.country_by_name("TÜRKİYE"), "TR")  # GİB's list name
            self.assertEqual(module.country_by_name("  türkiye "), "TR")
            self.assertEqual(module.country_by_name("Turkey"), "TR")  # ERPNext's Country, by its binding
            self.assertEqual(module.country_by_name("germany"), "DE")
            self.assertEqual(module.country_by_name("Almanya"), "DE")
            self.assertIsNone(module.country_by_name("Atlantis"))
            self.assertIsNone(module.country_by_name("iki"))  # two match: none chosen
            self.assertIsNone(module.country_by_name(""))

    def test_element_without_code(self):
        element = ET.fromstring(f'<c xmlns:cbc="{CBC[1:-1]}"><cbc:Name>Türkiye</cbc:Name></c>')
        with (
            patch.object(frappe, "get_all", side_effect=_get_all),
            patch("trebelge.bindings.code_for", side_effect=_code_for),
            patch.object(frappe, "get_doc", side_effect=lambda doctype, name: frappe._dict(name=name)),
        ):
            self.assertEqual(module.TRUBLCountry().process_element(element, CBC, CAC).name, "TR")
        empty = ET.fromstring(f'<c xmlns:cbc="{CBC[1:-1]}"><cbc:Name>Atlantis</cbc:Name></c>')
        with patch.object(frappe, "get_all", side_effect=_get_all), patch("trebelge.bindings.code_for", side_effect=_code_for):
            self.assertIsNone(module.TRUBLCountry().process_element(empty, CBC, CAC))
