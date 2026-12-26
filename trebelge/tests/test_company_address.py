# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The company address of an e-document whose ERPNext document names none (trebelge.party.company_address)."""

import frappe
from lxml import etree

from trebelge.outgoing.despatch_xml import despatch_xml
from trebelge.outgoing.invoice_xml import invoice_xml
from trebelge.outgoing.sales_invoice import _supplier_party, make_ubl_invoice
from trebelge.outgoing.stock_entry import make_ubl_despatch_from_stock_entry
from trebelge.party import company_address
from trebelge.tests.test_outgoing_delivery_note import DESPATCH_ID, NS
from trebelge.tests.test_outgoing_sales_invoice import INVOICE_ID, SalesInvoiceCase, _address, drop_ship_address
from trebelge.tests.test_outgoing_stock_entry import StockEntryCase


def _only_address(company: str, address: str) -> None:
    """The company's other addresses on the site are disabled; ``address`` is not its primary one."""
    for name in frappe.get_all(
        "Address",
        filters=[["Dynamic Link", "link_doctype", "=", "Company"], ["Dynamic Link", "link_name", "=", company]],
        pluck="name",
    ):
        frappe.db.set_value("Address", name, "disabled", int(name != address))
    frappe.db.set_value("Address", address, {"is_primary_address": 0, "county": "Bornova"})


class TestCompanyAddress(SalesInvoiceCase):
    def setUp(self):
        super().setUp()
        _only_address(self.company, self.company_address)

    def test_drop_ship_address_is_passed_over(self):
        drop_ship = drop_ship_address(self.company, self.customer.name)
        self.assertEqual(frappe.db.get_value("Address", drop_ship, "is_your_company_address"), 1)
        self.assertEqual(company_address(self.company), self.company_address)

    def test_shared_address_when_there_is_no_other(self):
        drop_ship = drop_ship_address(self.company, self.customer.name)
        frappe.db.set_value("Address", self.company_address, "disabled", 1)
        self.assertEqual(company_address(self.company), drop_ship)
        frappe.db.set_value("Address", drop_ship, "disabled", 1)
        self.assertIsNone(company_address(self.company))

    def test_primary_address_among_the_companys_own(self):
        primary = _address("_Test eBelge Merkez", "Company", self.company)
        self.assertEqual(company_address(self.company), primary)

    def test_address_of_the_companys_internal_customer_is_its_own(self):
        shared = drop_ship_address(self.company, self.customer.name)
        frappe.db.set_value(
            "Customer", self.customer.name, {"is_internal_customer": 1, "represents_company": self.company}
        )
        self.assertEqual(company_address(self.company), shared)

    def test_sales_invoice(self):
        """The address chosen on the invoice, else the company's own."""
        chosen = _address("_Test eBelge Şube", "Company", self.company)
        frappe.db.set_value("Address", chosen, {"is_primary_address": 0, "county": "Karşıyaka"})
        drop_ship_address(self.company, self.customer.name)
        si = self._invoice(company_address=chosen)
        for address, county in ((chosen, "Karşıyaka"), (None, "Bornova")):
            si.db_set("company_address", address)
            root = etree.fromstring(invoice_xml(make_ubl_invoice(si.name, INVOICE_ID, "TEMELFATURA")))
            self.assertEqual(
                root.findtext(
                    "cac:AccountingSupplierParty/cac:Party/cac:PostalAddress/cbc:CitySubdivisionName", namespaces=NS
                ),
                county,
            )

    def test_answers_to_received_documents(self):
        """A receipt advice and an application response name only the company."""
        drop_ship_address(self.company, self.customer.name)
        party = _supplier_party(frappe._dict(company=self.company, company_address=None))
        address = frappe.db.get_value("UBL TR Party", party, "postaladdress")
        self.assertEqual(frappe.db.get_value("UBL TR Address", address, "citysubdivisionname"), "Bornova")


class TestStockEntryCompanyAddress(StockEntryCase):
    def test_sender_address(self):
        _only_address(self.company, self.company_address)
        drop_ship_address(self.company, self.customer.name)
        root = etree.fromstring(despatch_xml(make_ubl_despatch_from_stock_entry(self._stock_entry().name, DESPATCH_ID)))
        self.assertEqual(
            root.findtext("cac:DespatchSupplierParty/cac:Party/cac:PostalAddress/cbc:CitySubdivisionName", namespaces=NS),
            "Bornova",
        )
