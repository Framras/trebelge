# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import frappe
from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import make_debit_note
from frappe.utils import flt, nowdate
from lxml import etree

from trebelge.outgoing.invoice_xml import NS_CAC, NS_CBC, invoice_xml, validate_unsigned
from trebelge.outgoing.purchase_return import make_ubl_purchase_return, return_profile
from trebelge.tests.test_incoming_purchase import _stock_accounts
from trebelge.tests.test_outgoing_sales_invoice import YEAR, ItemTaxTemplateCase, _address, _leaf_account, drop_ship_address

NS = {"cac": NS_CAC, "cbc": NS_CBC}
RETURN_ID = f"TST{YEAR}000000001"
SUPPLIER_INVOICE = f"TDR{YEAR}000000123"


class PurchaseReturnCase(ItemTaxTemplateCase):
    """A supplier registered for e-Fatura and purchase accounts; no tests of its own."""

    def setUp(self):
        super().setUp()
        # Each test books the same supplier invoice number; the site may ask for a unique one.
        frappe.db.set_single_value("Accounts Settings", "check_supplier_invoice_uniqueness", 0)
        name = "_Test eBelge İade Tedarikçi A.Ş."
        if not frappe.db.exists("Supplier", name):
            frappe.get_doc(
                {
                    "doctype": "Supplier",
                    "supplier_name": name,
                    "supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}),
                    "tax_id": "1288331525",
                    "is_efatura_user": 1,
                }
            ).insert()
        self.supplier = name
        frappe.db.set_value("Supplier", name, "is_efatura_user", 1)  # a test may have cleared it
        self.supplier_address = _address("_Test eBelge İade Tedarikçi", "Supplier", name)
        self.input_vat = _leaf_account(self.company, "Asset", "Tax", "_Test eBelge İndirilecek KDV")
        self.withheld = _leaf_account(self.company, "Liability", "Tax", "_Test eBelge Sorumlu KDV")
        self.expense = _leaf_account(self.company, "Expense", "", "_Test eBelge Gider")
        _stock_accounts(self.company)

    def _purchase(self, template: str, *accounts: str, bill_no: str = SUPPLIER_INVOICE, **extra):
        pi = frappe.get_doc(
            {
                "doctype": "Purchase Invoice",
                "company": self.company,
                "supplier": self.supplier,
                "supplier_address": self.supplier_address,
                "bill_no": bill_no,
                "bill_date": nowdate(),
                "posting_date": nowdate(),
                "items": [
                    {
                        "item_code": "_Test eBelge Kalem 1",
                        "qty": 2,
                        "uom": "_Test eBelge Adet",
                        "rate": 100,
                        "expense_account": self.expense,
                        "item_tax_template": template,
                    }
                ],
                "taxes": [
                    {"charge_type": "On Net Total", "account_head": account, "description": account, "rate": 0}
                    for account in accounts
                ],
                **extra,
            }
        ).insert()
        pi.submit()
        debit_note = make_debit_note(pi.name)
        debit_note.insert()
        debit_note.submit()
        return debit_note



class TestPurchaseReturnInvoice(PurchaseReturnCase):
    def _validated(self, name: str, profile: str = "TEMELFATURA") -> etree._Element:
        xml = invoice_xml(make_ubl_purchase_return(name, RETURN_ID, profile))
        errors, _expected = validate_unsigned(xml, profile)
        self.assertEqual(errors, [], xml.decode())
        return etree.fromstring(xml)

    def test_company_address_is_the_billing_address(self):
        """A customer's drop-ship address linked to the company is its primary one and has no district:
        the return still carries the company address chosen on the invoice."""
        frappe.db.set_value("Address", self.company_address, {"is_primary_address": 0, "county": "Bornova"})
        drop_ship_address(self.company, self.customer.name)
        template = self._template("_Test eBelge Alış KDV 20", (self.input_vat, 20))
        debit_note = self._purchase(template, self.input_vat, billing_address=self.company_address)
        self.assertEqual(debit_note.billing_address, self.company_address)

        root = self._validated(debit_note.name)
        address = root.find("cac:AccountingSupplierParty/cac:Party/cac:PostalAddress", NS)
        self.assertEqual(address.findtext("cbc:CitySubdivisionName", namespaces=NS), "Bornova")
        self.assertEqual(address.findtext("cbc:CityName", namespaces=NS), "İzmir")

    def test_withholding_return(self):
        template = self._template(
            "_Test eBelge Alış Tevkifat 7/10", (self.input_vat, 20), (self.withheld, -14), withholding="603-70"
        )
        debit_note = self._purchase(template, self.input_vat, self.withheld)
        self.assertEqual(flt(debit_note.grand_total), -212)  # 200 + 40 KDV - 28 withheld
        self.assertEqual(return_profile(debit_note), "TEMELFATURA")

        root = self._validated(debit_note.name)
        self.assertEqual(root.findtext("cbc:InvoiceTypeCode", namespaces=NS), "TEVKIFATIADE")
        self.assertIsNone(root.find("cac:WithholdingTaxTotal", NS))
        reference = root.find("cac:BillingReference/cac:InvoiceDocumentReference", NS)
        self.assertEqual(
            (reference.findtext("cbc:ID", namespaces=NS), reference.findtext("cbc:DocumentTypeCode", namespaces=NS)),
            (SUPPLIER_INVOICE, "IADE"),
        )
        self.assertEqual(
            root.findtext("cac:AccountingSupplierParty/cac:Party/cac:PartyIdentification/cbc:ID", namespaces=NS),
            "1234567890",
        )
        self.assertEqual(
            root.findtext("cac:AccountingCustomerParty/cac:Party/cac:PartyIdentification/cbc:ID", namespaces=NS),
            "1288331525",
        )
        subtotal = root.find("cac:TaxTotal/cac:TaxSubtotal", NS)
        self.assertEqual(
            (
                subtotal.findtext("cbc:TaxableAmount", namespaces=NS),
                subtotal.findtext("cbc:TaxAmount", namespaces=NS),
                subtotal.findtext("cbc:Percent", namespaces=NS),
            ),
            ("200.00", "12.00", "20"),
        )
        totals = root.find("cac:LegalMonetaryTotal", NS)
        self.assertEqual(
            [totals.findtext(f"cbc:{tag}", namespaces=NS) for tag in ("TaxExclusiveAmount", "TaxInclusiveAmount", "PayableAmount")],
            ["200.00", "212.00", "212.00"],
        )

    def test_plain_return(self):
        template = self._template("_Test eBelge Alış KDV %20", (self.input_vat, 20))
        debit_note = self._purchase(template, self.input_vat)
        root = self._validated(debit_note.name)
        self.assertEqual(root.findtext("cbc:InvoiceTypeCode", namespaces=NS), "IADE")
        self.assertEqual(root.findtext("cac:TaxTotal/cbc:TaxAmount", namespaces=NS), "40.00")
        self.assertEqual(root.findtext("cac:LegalMonetaryTotal/cbc:PayableAmount", namespaces=NS), "240.00")

    def test_return_of_vat_typed_as_amount(self):
        """KDV typed as an amount on the purchase: the debit note's KDV is written as booked."""
        pi = frappe.get_doc(
            {
                "doctype": "Purchase Invoice",
                "company": self.company,
                "supplier": self.supplier,
                "supplier_address": self.supplier_address,
                "bill_no": SUPPLIER_INVOICE,
                "bill_date": nowdate(),
                "posting_date": nowdate(),
                "items": [
                    {
                        "item_code": "_Test eBelge Kalem 1",
                        "qty": 2,
                        "uom": "_Test eBelge Adet",
                        "rate": 100,
                        "expense_account": self.expense,
                    }
                ],
                "taxes": [
                    {"charge_type": "Actual", "account_head": self.input_vat, "description": "KDV", "tax_amount": 40}
                ],
            }
        ).insert()
        pi.submit()
        debit_note = make_debit_note(pi.name)
        debit_note.insert()
        debit_note.submit()
        root = self._validated(debit_note.name)
        self.assertEqual(root.findtext("cbc:InvoiceTypeCode", namespaces=NS), "IADE")
        self.assertEqual(root.findtext("cac:TaxTotal/cbc:TaxAmount", namespaces=NS), "40.00")
        self.assertEqual(root.findtext("cac:TaxTotal/cac:TaxSubtotal/cbc:Percent", namespaces=NS), "20")

    def _purchase_with_amount_withholding(self, key: str | None):
        """A purchase made from a received e-Fatura: KDV by rate, the withholding as the amount it stated."""
        withholding = {"charge_type": "Actual", "account_head": self.withheld, "description": "Tevkifat", "tax_amount": -28}
        if key:
            withholding.update({"ebelge_tax": "Tevkifat 603 %70", "ebelge_tax_key": key, "ebelge_tax_amount": -28})
        pi = frappe.get_doc(
            {
                "doctype": "Purchase Invoice",
                "company": self.company,
                "supplier": self.supplier,
                "supplier_address": self.supplier_address,
                "bill_no": SUPPLIER_INVOICE,
                "bill_date": nowdate(),
                "posting_date": nowdate(),
                "items": [
                    {"item_code": "_Test eBelge Kalem 1", "qty": 2, "uom": "_Test eBelge Adet", "rate": 100, "expense_account": self.expense}
                ],
                "taxes": [
                    {"charge_type": "On Net Total", "account_head": self.input_vat, "description": "KDV", "rate": 20},
                    withholding,
                ],
            }
        ).insert()
        pi.submit()
        debit_note = make_debit_note(pi.name)
        debit_note.insert()
        debit_note.submit()
        return debit_note

    def test_return_of_withholding_typed_as_amount(self):
        """The rate and code come from the original's e-Fatura row: TEVKIFATIADE as with a template."""
        debit_note = self._purchase_with_amount_withholding("603-70")
        self.assertEqual(flt(debit_note.grand_total), -212)
        root = self._validated(debit_note.name)
        self.assertEqual(root.findtext("cbc:InvoiceTypeCode", namespaces=NS), "TEVKIFATIADE")
        self.assertEqual(root.findtext("cac:TaxTotal/cac:TaxSubtotal/cbc:TaxAmount", namespaces=NS), "12.00")
        self.assertEqual(root.findtext("cac:LegalMonetaryTotal/cbc:PayableAmount", namespaces=NS), "212.00")

    def test_withholding_typed_as_amount_without_its_rate_is_refused(self):
        debit_note = self._purchase_with_amount_withholding(None)
        with self.assertRaisesRegex(frappe.ValidationError, "oranı bilinmiyor"):
            make_ubl_purchase_return(debit_note.name, RETURN_ID, "TEMELFATURA")

    def test_refusals(self):
        template = self._template("_Test eBelge Alış KDV %20", (self.input_vat, 20))
        debit_note = self._purchase(template, self.input_vat)
        original = debit_note.return_against
        with self.assertRaisesRegex(frappe.ValidationError, "alış iadesi değil"):
            make_ubl_purchase_return(original, RETURN_ID, "TEMELFATURA")
        with self.assertRaises(frappe.ValidationError):
            make_ubl_purchase_return(debit_note.name, RETURN_ID, "TICARIFATURA")
        frappe.db.set_value("Purchase Invoice", original, "bill_no", "12345")
        with self.assertRaisesRegex(frappe.ValidationError, "tedarikçi fatura numarası"):
            make_ubl_purchase_return(debit_note.name, RETURN_ID, "TEMELFATURA")

    def test_unregistered_supplier_gets_earchive(self):
        template = self._template("_Test eBelge Alış KDV %20", (self.input_vat, 20))
        frappe.db.set_value("Supplier", self.supplier, "is_efatura_user", 0)
        debit_note = self._purchase(template, self.input_vat)
        self.assertEqual(return_profile(debit_note), "EARSIVFATURA")
        self._validated(debit_note.name, "EARSIVFATURA")
