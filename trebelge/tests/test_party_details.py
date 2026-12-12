"""U-G: region, telefax, the buyer's MERSİS no and our customer number on outgoing parties."""

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase
from lxml import etree

from trebelge.outgoing import invoice_xml, sales_invoice

CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"


class TestCustomerIdentifications(UnitTestCase):
    def customer(self, name, customer_name, mersis=None):
        return frappe._dict(name=name, customer_name=customer_name, mersis_no=mersis)

    def identifications(self, customer, naming):
        with patch.object(sales_invoice.frappe.db, "get_single_value", return_value=naming):
            return sales_invoice.customer_identifications(customer)

    def test_coded_customer_gets_its_number_and_mersis(self):
        found = self.identifications(self.customer("C-0042", "Örnek Ltd", " 0123456789000015 "), "Naming Series")
        self.assertEqual(
            found,
            [{"id": "0123456789000015", "schemeid": "MERSISNO"}, {"id": "C-0042", "schemeid": "MUSTERINO"}],
        )

    def test_customers_named_by_their_name_have_no_number(self):
        self.assertEqual(self.identifications(self.customer("Örnek Ltd - 3", "Örnek Ltd"), "Customer Name"), [])
        self.assertEqual(
            self.identifications(self.customer("CUST-0007", "Örnek Ltd"), "Auto Name"),
            [{"id": "CUST-0007", "schemeid": "MUSTERINO"}],
        )


class TestAddressRegion(UnitTestCase):
    def test_state_is_the_region(self):
        address = frappe._dict(
            address_line1="Cad. 1", address_line2=None, county="Merkez", city="Ankara", pincode="06000", state=" İç Anadolu ", country="Turkey"
        )
        with (
            patch.object(sales_invoice.frappe, "get_cached_doc", return_value=address),
            patch.object(sales_invoice, "code_for", return_value="TR"),
            patch.object(sales_invoice.frappe, "get_hooks", return_value=[]),
        ):
            self.assertEqual(sales_invoice._address_values("A-1")["region"], "İç Anadolu")
            address.state = ""
            self.assertIsNone(sales_invoice._address_values("A-1")["region"])


class TestContactXml(UnitTestCase):
    def test_telefax_between_telephone_and_mail(self):
        contact = frappe._dict(telephone="0312 000 00 00", telefax="0312 000 00 01", electronicmail="a@example.com")
        root = etree.Element(f"{{{CAC}}}Party")
        party = SimpleNamespace(contact="X")
        with patch.object(invoice_xml.frappe, "get_doc", return_value=contact):
            invoice_xml._contact(root, party)
        tags = [etree.QName(child).localname for child in root.find(f"{{{CAC}}}Contact")]
        self.assertEqual(tags, ["Telephone", "Telefax", "ElectronicMail"])
