# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, getdate, nowdate
from lxml import etree
from trtaxoffices.dahilde_isleme.lines import LINE_CODE

from trebelge.tests.site_fields import ignore_other_apps_mandatory_fields
from trebelge.bindings import bind, record_for
from trebelge.codelists import sync_gib_code_lists
from trebelge.outgoing.invoice_xml import NS_CAC, NS_CBC
from trebelge.outgoing.sales_invoice import _address_record, amount_in_words, make_ubl_invoice, sent_despatches

YEAR = nowdate()[:4]
INVOICE_ID = f"ABC{YEAR}000000001"
RETURN_ID = f"ABC{YEAR}000000002"


def _leaf_account(company: str, root_type: str, account_type: str, name: str, currency: str | None = None) -> str:
    existing = frappe.db.get_value("Account", {"company": company, "account_name": name})
    if existing:
        return existing
    parent = frappe.db.get_value(
        "Account", {"company": company, "root_type": root_type, "is_group": 1}, "name", order_by="lft desc"
    )
    return (
        frappe.get_doc(
            {
                "doctype": "Account",
                "company": company,
                "account_name": name,
                "parent_account": parent,
                "account_type": account_type,
                "account_currency": currency,
                "is_group": 0,
            }
        )
        .insert()
        .name
    )


def _address(title: str, link_doctype: str, link_name: str) -> str:
    return (
        frappe.get_doc(
            {
                "doctype": "Address",
                "address_title": title,
                "address_type": "Billing",
                "address_line1": "Cumhuriyet Bulvarı No: 1",
                "city": "İzmir",
                "county": "Konak",
                "country": frappe.db.get_value("Country", {"code": "tr"}),
                "pincode": "35210",
                "is_primary_address": 1,
                "links": [{"link_doctype": link_doctype, "link_name": link_name}],
            }
        )
        .insert()
        .name
    )


def drop_ship_address(company: str, customer: str) -> str:
    """A customer's delivery address also linked to the company (drop shipping): primary, no district."""
    name = _address("_Test eBelge Doğrudan Sevk", "Customer", customer)
    address = frappe.get_doc("Address", name)
    address.update({"city": "Uşak", "county": None})
    address.append("links", {"link_doctype": "Company", "link_name": company})
    address.save()
    return name


class SalesInvoiceCase(IntegrationTestCase):
    """Company, customer, items and accounts for e-document tests; no tests of its own."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ignore_other_apps_mandatory_fields(cls)
        # The tests submit documents on purpose that GİB would refuse: whether the site's company sends
        # e-Belge does not matter here. The check on submit has its own tests.
        sends = patch("trebelge.submit_check.is_sent_here", return_value=False)
        sends.start()
        cls.addClassCleanup(sends.stop)
        # The site's own company bank accounts would be written as the IBAN or the bank list: the tests
        # start without them (the class rolls back, the site keeps them).
        frappe.db.set_value(
            "Bank Account",
            {"is_company_account": 1, "account_name": ["not like", "_Test eBelge%"]},
            "disabled",
            1,
        )

    def setUp(self):
        sync_gib_code_lists()
        self.company = frappe.db.get_value("Company", {}, "name")
        frappe.db.set_value("Company", self.company, "tax_id", "1234567890")
        self.company_address = _address("_Test eBelge Şirket", "Company", self.company)
        self.income = _leaf_account(self.company, "Income", "Income Account", "_Test eBelge Satışlar")
        self.vat = _leaf_account(self.company, "Liability", "Tax", "_Test eBelge Hesaplanan KDV")
        round_off = _leaf_account(self.company, "Expense", "Round Off", "_Test eBelge Yuvarlama")
        frappe.db.set_value(
            "Company",
            self.company,
            {
                "round_off_account": round_off,
                "round_off_cost_center": frappe.db.get_value("Company", self.company, "cost_center"),
            },
        )
        if not frappe.db.exists("UOM", "_Test eBelge Adet"):
            frappe.get_doc({"doctype": "UOM", "uom_name": "_Test eBelge Adet"}).insert()
        bind("UBL TR Unitcodes", "C62", "UOM", ["_Test eBelge Adet"])
        for code in ("_Test eBelge Kalem 1", "_Test eBelge Kalem 2"):
            if not frappe.db.exists("Item", code):
                frappe.get_doc(
                    {
                        "doctype": "Item",
                        "item_code": code,
                        "item_group": frappe.db.get_value("Item Group", {"is_group": 0}),
                        "stock_uom": "_Test eBelge Adet",
                        "is_stock_item": 0,
                    }
                ).insert()
        # Received lines in C62 are read in the UOM the site binds it to: the items take it too.
        site_uom = record_for("UBL TR Unitcodes", "C62")
        for code in ("_Test eBelge Kalem 1", "_Test eBelge Kalem 2"):
            item = frappe.get_doc("Item", code)
            if site_uom and site_uom != item.stock_uom and not any(row.uom == site_uom for row in item.uoms):
                item.append("uoms", {"uom": site_uom, "conversion_factor": 1})
                item.save()
        self.customer = frappe.get_doc(
            {
                "doctype": "Customer",
                "customer_name": "_Test eBelge Müşteri A.Ş.",
                "customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}),
                "territory": frappe.db.get_value("Territory", {"is_group": 0}),
                "tax_id": "9876543217",
            }
        ).insert()
        self.customer_address = _address("_Test eBelge Müşteri", "Customer", self.customer.name)

    def _invoice(self, currency: str = "TRY", conversion_rate: float = 1.0, **extra) -> frappe.model.document.Document:
        si = frappe.get_doc(
            {
                "doctype": "Sales Invoice",
                "company": self.company,
                "customer": self.customer.name,
                "customer_address": self.customer_address,
                "company_address": self.company_address,
                "currency": currency,
                "conversion_rate": conversion_rate,
                "posting_date": nowdate(),
                "due_date": nowdate(),
                "disable_rounded_total": 1,
                "items": [
                    {
                        "item_code": "_Test eBelge Kalem 1",
                        "qty": 3,
                        "uom": "_Test eBelge Adet",
                        "price_list_rate": 100,
                        "discount_percentage": 10,
                        "rate": 90,
                        "income_account": self.income,
                    },
                    {
                        "item_code": "_Test eBelge Kalem 2",
                        "qty": 2,
                        "uom": "_Test eBelge Adet",
                        "price_list_rate": 50.25,
                        "rate": 50.25,
                        "income_account": self.income,
                    },
                ],
                "taxes": [
                    {
                        "charge_type": "On Net Total",
                        "account_head": self.vat,
                        "description": "KDV %20",
                        "rate": 20,
                    }
                ],
                **extra,
            }
        )
        si.insert()
        si.submit()
        return si

    def _assert_lines_add_up(self, si, invoice):
        lines = [frappe.get_doc("UBL TR InvoiceLine", row.invoiceline) for row in invoice.invoicelinesummary]
        tax_total = frappe.get_doc("UBL TR TaxTotal", invoice.taxtotal[0].taxtotal)
        self.assertAlmostEqual(sum(flt(line.taxamount) for line in lines), flt(tax_total.taxamount), 2)
        self.assertAlmostEqual(flt(tax_total.taxamount), abs(flt(si.total_taxes_and_charges)), 2)
        # The lines add up to the invoice's LineExtensionAmount; the invoice's own discount is
        # the only thing between it and the net total.
        self.assertAlmostEqual(sum(flt(line.lineextensionamount) for line in lines), flt(invoice.lineextensionamount), 2)
        self.assertAlmostEqual(
            flt(invoice.lineextensionamount) - flt(invoice.allowancetotalamount), flt(invoice.taxexclusiveamount), 2
        )
        return lines



def _notes_hook(invoice, context):
    """Test hook for ``trebelge_invoice_notes``: records its context, returns its own notes."""
    _notes_hook.context = context
    return [context["amount_in_words"], "", f"Fatura {invoice.name}", context["remarks"]]


def _address_hook(address, values):
    """Test hook for ``trebelge_address``: adds fields trebelge has no source for."""
    return {**values, "room": "4", "buildingnumber": "12", "district": f"{address.city} Mahallesi"}


class TestSalesInvoiceMapping(SalesInvoiceCase):
    def test_try_invoice_with_line_and_document_discount(self):
        si = self._invoice(additional_discount_percentage=5, apply_discount_on="Net Total")
        invoice = frappe.get_doc("UBL TR Invoice", make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA"))

        self.assertEqual((invoice.invoicetypecode, invoice.profileid, invoice.id), ("SATIS", "TICARIFATURA", INVOICE_ID))
        self.assertEqual(invoice.documentcurrencycode, "TRY")
        self.assertEqual(invoice.linecountnumeric, 2)
        # Lines after their own discount: 3 x 90 + 2 x 50.25; the 5 % invoice discount is in the totals.
        self.assertAlmostEqual(flt(invoice.lineextensionamount), 370.50, 2)
        self.assertAlmostEqual(flt(invoice.allowancetotalamount), 370.50 - flt(si.net_total), 2)
        self.assertEqual(len(invoice.allowancecharge), 1)
        document_discount = frappe.get_doc("UBL TR AllowanceCharge", invoice.allowancecharge[0].allowancecharge)
        self.assertEqual((document_discount.multiplierfactornumeric, flt(document_discount.baseamount)), ("0.05", 370.5))
        self.assertAlmostEqual(flt(invoice.taxexclusiveamount), flt(si.net_total), 2)
        self.assertAlmostEqual(flt(invoice.payableamount), flt(si.grand_total), 2)
        lines = self._assert_lines_add_up(si, invoice)
        self.assertEqual(lines[0].invoicedquantityunitcode, "C62")
        self.assertAlmostEqual(flt(lines[0].priceamount), 100, 6)

        customer = frappe.get_doc("UBL TR Party", invoice.accountingcustomerparty)
        self.assertEqual(
            [(p.id, p.schemeid) for p in customer.partyidentification], [("9876543217", "VKN")]
        )
        address = frappe.get_doc("UBL TR Address", customer.postaladdress)
        self.assertEqual((address.cityname, address.citysubdivisionname, address.country), ("İzmir", "Konak", "TR"))

    def test_foreign_currency_invoice_keeps_rate_and_line_tax_in_document_currency(self):
        receivable = _leaf_account(self.company, "Asset", "Receivable", "_Test eBelge Alıcılar EUR", "EUR")
        si = self._invoice(currency="EUR", conversion_rate=36.123456, debit_to=receivable)
        invoice = frappe.get_doc("UBL TR Invoice", make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA"))

        self.assertEqual(invoice.documentcurrencycode, "EUR")
        self.assertEqual((invoice.pricingsourcecurrencycode, invoice.pricingtargetcurrencycode), ("EUR", "TRY"))
        self.assertAlmostEqual(flt(invoice.pricingcalculationrate), 36.123456, 6)
        self._assert_lines_add_up(si, invoice)

    def test_return_references_original_invoice(self):
        from erpnext.controllers.sales_and_purchase_return import make_return_doc

        si = self._invoice()
        credit = make_return_doc("Sales Invoice", si.name)
        credit.insert()
        credit.submit()

        with self.assertRaises(frappe.ValidationError):
            make_ubl_invoice(credit.name, RETURN_ID, "TEMELFATURA")  # original number missing
        with self.assertRaises(frappe.ValidationError):
            make_ubl_invoice(credit.name, RETURN_ID, "TICARIFATURA", INVOICE_ID)  # not allowed for IADE

        invoice = frappe.get_doc("UBL TR Invoice", make_ubl_invoice(credit.name, RETURN_ID, "TEMELFATURA", INVOICE_ID))
        self.assertEqual(invoice.invoicetypecode, "IADE")
        self.assertGreater(flt(invoice.payableamount), 0)
        reference = frappe.get_doc("UBL TR BillingReference", invoice.billingreference[0].billingreference)
        document = frappe.get_doc("UBL TR DocumentReference", reference.invoice)
        self.assertEqual((document.id, document.documenttypecode), (INVOICE_ID, "IADE"))
        self._assert_lines_add_up(credit, invoice)

    def test_refusals(self):
        si = self._invoice()
        for args in (
            (si.name, "ABC", "TICARIFATURA"),  # malformed number
            (si.name, f"ABC{int(YEAR) - 1}000000001", "TICARIFATURA"),  # wrong year
            (si.name, INVOICE_ID, "BOYLE_BIR_SENARYO_YOK"),
        ):
            with self.subTest(args=args), self.assertRaises(frappe.ValidationError):
                make_ubl_invoice(*args)

        row = frappe.db.get_value(
            "UBL TR ERPNext Binding", {"parenttype": "UBL TR Unitcodes", "reference_name": "_Test eBelge Adet"}, "name"
        )
        frappe.db.set_value("UBL TR ERPNext Binding", row, "reference_name", "_Test eBelge Yok")
        self.addCleanup(frappe.db.set_value, "UBL TR ERPNext Binding", row, "reference_name", "_Test eBelge Adet")
        with self.assertRaises(frappe.ValidationError):
            make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA")

    def test_vat_typed_without_a_rate_is_written_as_booked(self):
        """KDV entered as an amount with no rate anywhere: each line keeps ERPNext's share."""
        si = self._invoice(
            taxes=[{"charge_type": "Actual", "account_head": self.vat, "description": "KDV", "tax_amount": 10}]
        )
        invoice = frappe.get_doc("UBL TR Invoice", make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA"))
        lines = self._assert_lines_add_up(si, invoice)
        self.assertEqual(flt(sum(flt(line.taxamount) for line in lines), 2), 10)


class TestInvoiceXml(SalesInvoiceCase):
    """The generated XML passes GİB's XSD and schematron (apart from the unsigned placeholder)."""

    def _validated(self, si, invoice_id, profile, original=None):
        from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned

        xml = invoice_xml(make_ubl_invoice(si.name, invoice_id, profile, original))
        errors, expected = validate_unsigned(xml, profile)
        self.assertEqual(errors, [], xml.decode())
        self.assertEqual(len(expected), 1)
        return xml

    def _bank_account(self, name: str, iban: str, **values) -> frappe.model.document.Document:
        bank = "_Test eBelge Banka"
        if not frappe.db.exists("Bank", bank):
            frappe.get_doc({"doctype": "Bank", "bank_name": bank}).insert()
        account = _leaf_account(self.company, "Asset", "Bank", f"_Test eBelge {name}")
        doc = frappe.get_doc(
            {
                "doctype": "Bank Account",
                "account_name": f"_Test eBelge {name}",
                "bank": bank,
                "is_company_account": 1,
                "company": self.company,
                "account": account,
                "iban": iban,
                **values,
            }
        )
        return doc.insert()

    def _mode(self, name: str, code: str | None, type: str = "Bank", account: str | None = None) -> str:
        mode = frappe.get_doc(
            {"doctype": "Mode of Payment", "mode_of_payment": f"_Test eBelge {name}", "type": type}
        )
        if account:
            mode.append("accounts", {"company": self.company, "default_account": account})
        mode.insert()
        if code:
            bind("UBL TR Paymentmeanscode", code, "Mode of Payment", [mode.name])
        return mode.name

    def _payment_means(self, *modes: str) -> list[tuple[str, str | None]]:
        """(code, IBAN) of each PaymentMeans of an invoice paid in equal parts by ``modes``."""
        schedule = [
            {"due_date": add_days(nowdate(), n), "invoice_portion": 100 / len(modes), "mode_of_payment": mode}
            for n, mode in enumerate(modes)
        ]
        si = self._invoice(payment_schedule=schedule, due_date=add_days(nowdate(), len(modes) - 1))
        root = etree.fromstring(self._validated(si, INVOICE_ID, "TICARIFATURA"))
        ns = {"cac": NS_CAC, "cbc": NS_CBC}
        return [
            (e.findtext("cbc:PaymentMeansCode", namespaces=ns), e.findtext("cac:PayeeFinancialAccount/cbc:ID", namespaces=ns))
            for e in root.findall("cac:PaymentMeans", ns)
        ]

    def test_payment_means_and_the_account_it_is_paid_into(self):
        default, of_mode, of_customer = (
            "TR430009901111111111111111",
            "TR540009902222222222222222",
            "TR650009903333333333333333",
        )
        transfer = self._mode("Havale", "42")
        # No bank account at all: the code alone.
        self.assertEqual(self._payment_means(transfer), [("42", None)])
        self._bank_account("Varsayılan", default[:4] + " " + default[4:], is_default=1)
        self.assertEqual(self._payment_means(transfer), [("42", default)])
        # The account of the mode of payment comes before the default one.
        bank = self._bank_account("Şekil", of_mode)
        other = self._mode("Döviz Havale", "42", account=bank.account)
        self.assertEqual(self._payment_means(other), [("42", of_mode)])
        # Different modes: one each; each schedule row keeps its own due date, so the same code and
        # account on two rows are two PaymentMeans.
        again = self._mode("Havale 2", "42")
        cash = self._mode("Nakit", "10", type="Cash")
        uncoded = self._mode("Kodsuz", None)
        self.assertEqual(
            self._payment_means(transfer, other, again, cash, uncoded),
            [("42", default), ("42", of_mode), ("42", default), ("10", None)],
        )
        self.assertEqual(self._payment_means(uncoded), [])
        # The customer's own account comes first, unless it is disabled.
        customers = self._bank_account("Müşteri", of_customer)
        frappe.db.set_value("Customer", self.customer.name, "default_bank_account", customers.name)
        self.assertEqual(self._payment_means(other), [("42", of_customer)])
        customers.db_set("disabled", 1)
        self.assertEqual(self._payment_means(other), [("42", of_mode)])

    def test_schedule_due_dates_notes_and_terms_template(self):
        transfer = self._mode("Havale Vade", "42")
        first, second = add_days(nowdate(), 30), add_days(nowdate(), 60)
        schedule = [
            {"due_date": first, "invoice_portion": 50, "mode_of_payment": transfer, "description": "Peşinat"},
            {"due_date": second, "invoice_portion": 50, "mode_of_payment": transfer},
        ]
        si = self._invoice(payment_schedule=schedule, due_date=second)
        template = frappe.get_doc({"doctype": "Payment Terms Template", "template_name": "_Test 30-60 Vade", "terms": []})
        template.flags.ignore_mandatory = True
        template.db_insert()
        si.db_set("payment_terms_template", template.name)
        root = etree.fromstring(self._validated(si, INVOICE_ID, "TICARIFATURA"))
        ns = {"cac": NS_CAC, "cbc": NS_CBC}
        self.assertEqual(
            [
                (e.findtext("cbc:PaymentDueDate", namespaces=ns), e.findtext("cbc:InstructionNote", namespaces=ns))
                for e in root.findall("cac:PaymentMeans", ns)
            ],
            [(str(getdate(first)), "Peşinat"), (str(getdate(second)), None)],
        )
        self.assertEqual(root.findtext("cac:PaymentTerms/cbc:Note", namespaces=ns), "_Test 30-60 Vade")
        self.assertEqual(root.findtext("cac:PaymentTerms/cbc:PaymentDueDate", namespaces=ns), str(getdate(second)))

    def test_references_the_sent_despatches_of_its_delivery_notes(self):
        si = self._invoice()
        numbers = {"_Test DN e-İrsaliye": f" IRS{YEAR}000000007", "_Test DN kağıt": "A-123", "_Test DN numarasız": None}
        for name, number in numbers.items():
            frappe.get_doc(
                {"doctype": "Delivery Note", "name": name, "company": self.company, "posting_date": "2026-11-27", "custom_irsaliye_no": number}
            ).db_insert()
        si.items[0].delivery_note = "_Test DN e-İrsaliye"
        self.assertEqual([(n, str(d)) for n, d in sent_despatches(si)], [(f"IRS{YEAR}000000007", "2026-11-27")])
        si.items[0].delivery_note, si.items[1].delivery_note = "_Test DN kağıt", "_Test DN numarasız"
        self.assertEqual(sent_despatches(si), [])
        # Written without the caller giving them.
        si.items[0].db_set("delivery_note", "_Test DN e-İrsaliye")
        xml = self._validated(si, INVOICE_ID, "TICARIFATURA")
        self.assertIn(f"<cbc:ID>IRS{YEAR}000000007</cbc:ID>".encode(), xml)

    def test_despatch_references(self):
        from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned

        si = self._invoice()
        refs = [(f"IRS{YEAR}000000004", "2026-11-27"), (f"IRS{YEAR}000000005", "2026-11-28")]
        xml = invoice_xml(make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA", despatch_references=refs))
        errors, _expected = validate_unsigned(xml, "TICARIFATURA")
        self.assertEqual(errors, [], xml.decode())
        root = etree.fromstring(xml)
        ns = {"cac": NS_CAC, "cbc": NS_CBC}
        self.assertEqual(
            [
                (e.findtext("cbc:ID", namespaces=ns), e.findtext("cbc:IssueDate", namespaces=ns))
                for e in root.findall("cac:DespatchDocumentReference", ns)
            ],
            refs,
        )

    def test_customers_item_code_is_on_the_line_when_the_item_has_one(self):
        item = frappe.get_doc("Item", "_Test eBelge Kalem 1")
        item.append("customer_items", {"customer_name": self.customer.name, "ref_code": "MUSTERI-123"})
        item.save()
        root = etree.fromstring(self._validated(self._invoice(), INVOICE_ID, "TICARIFATURA"))
        ns = {"cac": NS_CAC, "cbc": NS_CBC}
        self.assertEqual(
            [
                (
                    line.findtext("cac:Item/cac:BuyersItemIdentification/cbc:ID", namespaces=ns),
                    line.findtext("cac:Item/cac:SellersItemIdentification/cbc:ID", namespaces=ns),
                )
                for line in root.findall("cac:InvoiceLine", ns)
            ],
            [("MUSTERI-123", "_Test eBelge Kalem 1"), (None, "_Test eBelge Kalem 2")],
        )

    def _shipping_address(self, **values) -> str:
        name = _address("_Test eBelge Depo", "Customer", self.customer.name)
        address = frappe.get_doc("Address", name)
        address.update({"address_type": "Shipping", "is_primary_address": 0, **values})
        return address.save().name

    def test_delivery_address_is_written_when_it_differs(self):
        shipping = self._shipping_address(address_line1="Depo Sokak No: 5", county="Bornova")
        si = self._invoice(shipping_address_name=shipping)
        root = etree.fromstring(self._validated(si, INVOICE_ID, "TICARIFATURA"))
        ns = {"cac": NS_CAC, "cbc": NS_CBC}
        addresses = root.findall("cac:Delivery/cac:DeliveryAddress", ns)
        self.assertEqual(
            [
                (a.findtext("cbc:StreetName", namespaces=ns), a.findtext("cbc:CitySubdivisionName", namespaces=ns))
                for a in addresses
            ],
            [("Depo Sokak No: 5", "Bornova")],
        )

    def test_no_delivery_address_when_it_is_the_same(self):
        ns = {"cac": NS_CAC}
        # The same Address record, and another record with the same content.
        for shipping in (self.customer_address, self._shipping_address()):
            with self.subTest(shipping=shipping):
                si = self._invoice(shipping_address_name=shipping)
                root = etree.fromstring(self._validated(si, INVOICE_ID, "TICARIFATURA"))
                self.assertIsNone(root.find("cac:Delivery", ns))

    def test_incomplete_delivery_address_does_not_stop_the_invoice(self):
        shipping = self._shipping_address(address_line1="Depo Sokak No: 5", county=None)
        si = self._invoice(shipping_address_name=shipping)
        frappe.clear_messages()
        root = etree.fromstring(self._validated(si, INVOICE_ID, "TICARIFATURA"))
        self.assertIsNone(root.find("cac:Delivery", {"cac": NS_CAC}))
        self.assertTrue(any(shipping in str(message) for message in frappe.get_message_log()))

    def test_address_hook_changes_every_address(self):
        si = self._invoice()
        original = frappe.get_hooks

        def get_hooks(hook=None, *args, **kwargs):
            if hook == "trebelge_address":
                return [f"{__name__}._address_hook"]
            return original(hook, *args, **kwargs)

        def parts(xml):
            address = "cac:{0}/cac:Party/cac:PostalAddress/cbc:{1}"
            return [
                etree.fromstring(xml).findtext(address.format(party, tag), namespaces={"cac": NS_CAC, "cbc": NS_CBC})
                for party in ("AccountingSupplierParty", "AccountingCustomerParty")
                for tag in ("Room", "BuildingNumber")
            ]

        with patch.object(frappe, "get_hooks", side_effect=get_hooks):
            xml = self._validated(si, INVOICE_ID, "TICARIFATURA")
        self.assertEqual(parts(xml), ["4", "12", "4", "12"])
        self.assertIn(b" Mahallesi</cbc:District>", xml)

    def test_an_address_with_a_building_number_is_not_taken_for_one_without(self):
        values = {"streetname": "Deneme Sokak", "citysubdivisionname": "Konak", "cityname": "_Test İl", "country": "TR"}
        numbered = _address_record({**values, "buildingnumber": "12"})
        plain = _address_record(values)
        self.assertNotEqual(plain, numbered)
        self.assertEqual(_address_record(values), plain)
        self.assertEqual(_address_record({**values, "buildingnumber": "12"}), numbered)

    def test_return_has_no_delivery_address(self):
        from erpnext.controllers.sales_and_purchase_return import make_return_doc

        si = self._invoice(shipping_address_name=self._shipping_address(address_line1="Depo Sokak No: 5"))
        credit = make_return_doc("Sales Invoice", si.name)
        credit.insert()
        credit.submit()
        self.assertTrue(credit.shipping_address_name)
        root = etree.fromstring(self._validated(credit, RETURN_ID, "TEMELFATURA", INVOICE_ID))
        self.assertIsNone(root.find("cac:Delivery", {"cac": NS_CAC}))

    def test_morning_time_keeps_two_digit_hour(self):
        # xs:time needs hh:mm:ss; the database returns 09:05:07 as a timedelta printed "9:05:07".
        si = self._invoice(set_posting_time=1, posting_time="09:05:07")
        xml = self._validated(si, INVOICE_ID, "EARSIVFATURA")
        self.assertIn(b"<cbc:IssueTime>09:05:07</cbc:IssueTime>", xml)

    def test_try_invoice_xml_is_valid(self):
        si = self._invoice(additional_discount_percentage=5, apply_discount_on="Net Total")
        xml = self._validated(si, INVOICE_ID, "TICARIFATURA")
        self.assertIn(b'<cbc:ID schemeID="VKN_TCKN">1234567890</cbc:ID>', xml)

    def test_notes_default_to_amount_in_words_and_remarks(self):
        si = self._invoice(remarks="Sipariş 42")
        original = frappe.get_hooks

        def get_hooks(hook=None, *args, **kwargs):  # trebelge's own notes: no app supplies them here
            return [] if hook == "trebelge_invoice_notes" else original(hook, *args, **kwargs)

        with patch.object(frappe, "get_hooks", side_effect=get_hooks):
            invoice = frappe.get_doc("UBL TR Invoice", make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA"))
        notes = [row.note for row in invoice.note]
        self.assertEqual(len(notes), 2)
        self.assertEqual(notes[0], amount_in_words(si))
        self.assertEqual(notes[1], "Sipariş 42")

    def test_notes_hook_supplies_the_notes(self):
        si = self._invoice(remarks="Sipariş 42")
        original = frappe.get_hooks

        def get_hooks(hook=None, *args, **kwargs):
            if hook == "trebelge_invoice_notes":
                return ["trebelge.tests.test_outgoing_sales_invoice._notes_hook"]
            return original(hook, *args, **kwargs)

        with patch.object(frappe, "get_hooks", side_effect=get_hooks):
            invoice = frappe.get_doc("UBL TR Invoice", make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA"))
        notes = [row.note for row in invoice.note]
        context = _notes_hook.context
        self.assertEqual(notes, [context["amount_in_words"], f"Fatura {si.name}", "Sipariş 42"])
        self.assertEqual(context["remarks"], "Sipariş 42")
        self.assertIsInstance(context["exemptions"], dict)

    def test_foreign_currency_xml_is_valid(self):
        receivable = _leaf_account(self.company, "Asset", "Receivable", "_Test eBelge Alıcılar EUR", "EUR")
        si = self._invoice(currency="EUR", conversion_rate=36.123456, debit_to=receivable)
        xml = self._validated(si, INVOICE_ID, "TICARIFATURA")
        self.assertIn(b"<cbc:CalculationRate>36.123456</cbc:CalculationRate>", xml)

    def test_earchive_and_return_xml_are_valid(self):
        from erpnext.controllers.sales_and_purchase_return import make_return_doc

        si = self._invoice()
        self._validated(si, INVOICE_ID, "EARSIVFATURA")
        credit = make_return_doc("Sales Invoice", si.name)
        credit.insert()
        credit.submit()
        xml = self._validated(credit, RETURN_ID, "TEMELFATURA", INVOICE_ID)
        self.assertIn(b"<cbc:DocumentTypeCode>IADE</cbc:DocumentTypeCode>", xml)


class TestBankList(SalesInvoiceCase):
    """e-Belge bank list; its accounts are kept apart from TestInvoiceXml's single-account tests."""

    _bank_account = TestInvoiceXml._bank_account
    _mode = TestInvoiceXml._mode
    _payment_means = TestInvoiceXml._payment_means
    _validated = TestInvoiceXml._validated

    def _bank_list_accounts(self) -> tuple[str, str, str, str]:
        """Selected: two company-currency accounts (one default, one with a branch) and one in EUR; one not
        selected. Returns the IBANs and the Mode of Payment (records stay until the class ends)."""
        first, default, foreign, unlisted = ('TR870009905555555555555555', 'TR980009906666666666666666', 'TR120009907777777777777777', 'TR230009908888888888888888')
        if not frappe.db.exists("Bank Account", {"iban": first}):
            self._bank_account("Liste Şube", first, ebelge_bank_list=1, branch_code="1145 - Merkez")
            self._bank_account("Liste Varsayılan", default, ebelge_bank_list=1, is_default=1)
            eur = _leaf_account(self.company, "Asset", "Bank", "_Test eBelge Liste Döviz", "EUR")
            self._bank_account("Liste Döviz", foreign, ebelge_bank_list=1, account=eur)
            self._bank_account("Listede Yok", unlisted)
            self._mode("Liste Havale", "42")
        return first, default, foreign, "_Test eBelge Liste Havale"

    def _payment_means_of(self, si) -> list[tuple[str, str | None]]:
        root = etree.fromstring(self._validated(si, INVOICE_ID, "TICARIFATURA"))
        ns = {"cac": NS_CAC, "cbc": NS_CBC}
        return [
            (e.findtext("cbc:PaymentMeansCode", namespaces=ns), e.findtext("cac:PayeeFinancialAccount/cbc:ID", namespaces=ns))
            for e in root.findall("cac:PaymentMeans", ns)
        ]

    def test_bank_list(self):
        """Everything in the company currency: its selected accounts, the default first."""
        first, default, foreign, transfer = self._bank_list_accounts()
        self.assertEqual(self._payment_means(transfer), [("42", default), ("42", first)])
        # An account chosen on the invoice is the only one written.
        chosen = frappe.db.get_value("Bank Account", {"iban": foreign}, "name")
        schedule = [{"due_date": nowdate(), "invoice_portion": 100, "mode_of_payment": transfer}]
        self.assertEqual(self._payment_means_of(self._invoice(payment_schedule=schedule, ebelge_bank_account=chosen)), [("42", foreign)])

    def test_bank_list_in_another_currency(self):
        """The company-currency accounts, then those in the invoice's currency, with bank and branch names."""
        company_currency = frappe.db.get_value("Company", self.company, "default_currency")
        first, default, foreign, transfer = self._bank_list_accounts()
        receivable = _leaf_account(self.company, "Asset", "Receivable", "_Test eBelge Alıcılar EUR", "EUR")
        schedule = [{"due_date": nowdate(), "invoice_portion": 100, "mode_of_payment": transfer}]
        si = self._invoice(currency="EUR", conversion_rate=36.5, debit_to=receivable, payment_schedule=schedule)
        root = etree.fromstring(self._validated(si, INVOICE_ID, "TICARIFATURA"))
        ns = {"cac": NS_CAC, "cbc": NS_CBC}
        accounts = root.findall("cac:PaymentMeans/cac:PayeeFinancialAccount", ns)
        self.assertEqual(
            [(a.findtext("cbc:ID", namespaces=ns), a.findtext("cbc:CurrencyCode", namespaces=ns)) for a in accounts],
            [(default, company_currency), (first, company_currency), (foreign, "EUR")],
        )
        branch = accounts[1].find("cac:FinancialInstitutionBranch", ns)
        self.assertEqual(branch.findtext("cbc:Name", namespaces=ns), "1145 - Merkez")
        self.assertEqual(branch.findtext("cac:FinancialInstitution/cbc:Name", namespaces=ns), "_Test eBelge Banka")
        # Customer in Türkiye like the company: no SWIFT.
        self.assertIsNone(accounts[0].find("cbc:PaymentNote", ns))


class TestTinyDiscount(SalesInvoiceCase):
    def test_tiny_discount_ratio_is_a_plain_decimal(self):
        """1 TL off 100,000 TL: the ratio 0.00001 must not be written as 1e-05 (not an xs:decimal)."""
        from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned

        si = self._invoice(
            items=[
                {
                    "item_code": "_Test eBelge Kalem 1",
                    "qty": 1,
                    "uom": "_Test eBelge Adet",
                    "price_list_rate": 100000,
                    "rate": 99999,
                    "income_account": self.income,
                }
            ]
        )
        xml = invoice_xml(make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA"))
        self.assertIn(b"<cbc:MultiplierFactorNumeric>0.00001</cbc:MultiplierFactorNumeric>", xml)
        errors, _expected = validate_unsigned(xml, "TICARIFATURA")
        self.assertEqual(errors, [], xml.decode())


class TestPreview(SalesInvoiceCase):
    def test_preview_returns_valid_xml_and_saves_nothing(self):
        from trebelge.outgoing.preview import preview_sales_invoice_xml

        si = self._invoice()
        before = frappe.db.count("UBL TR Invoice")
        result = preview_sales_invoice_xml(si.name)
        self.assertEqual(frappe.db.count("UBL TR Invoice"), before)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["profile"], "EARSIVFATURA")  # customer is not an e-Fatura user
        self.assertIn("<cbc:ProfileID>EARSIVFATURA</cbc:ProfileID>", result["xml"])

    def test_preview_needs_read_permission(self):
        from trebelge.outgoing.preview import preview_sales_invoice_xml

        si = self._invoice()
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")
        with self.assertRaises(frappe.PermissionError):
            preview_sales_invoice_xml(si.name)


class TestAmountInWords(SalesInvoiceCase):
    def test_note_uses_company_language_not_invoice_language(self):
        frappe.db.set_single_value("System Settings", "language", "en")  # must not matter
        si = self._invoice(language="en")
        invoice = frappe.get_doc("UBL TR Invoice", make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA"))
        # 3 x 90 + 2 x 50.25 = 370.50 net, + 20 % KDV = 444.60, in Turkish (the company's language).
        self.assertEqual(invoice.note[0].note, "Yalnız Dörtyüzkırkdört TL Altmış Kuruş")

    def test_company_language_follows_country(self):
        from trebelge.outgoing.sales_invoice import company_language

        country = frappe.db.get_value("Company", self.company, "country")
        self.addCleanup(frappe.db.set_value, "Company", self.company, "country", country)
        german = frappe.db.get_value("Language", "de", "enabled")  # a site setting: set here, put back after
        self.addCleanup(frappe.db.set_value, "Language", "de", "enabled", german)
        system = frappe.db.get_single_value("System Settings", "language")
        for code, enabled, expected in (("tr", 1, "tr"), ("de", 1, "de"), ("de", 0, system)):
            with self.subTest(code=code, german_enabled=enabled):
                frappe.db.set_value("Language", "de", "enabled", enabled)
                frappe.db.set_value("Company", self.company, "country", frappe.db.get_value("Country", {"code": code}))
                frappe.clear_document_cache("Company", self.company)
                self.assertEqual(company_language(self.company), expected)  # a disabled language: the system's


class TestEmbeddedXslt(SalesInvoiceCase):
    def setUp(self):
        super().setUp()
        from trebelge.gib_validation import GIB_DIR

        self.xslt = (GIB_DIR / "xslt" / "fatura.xslt").read_bytes()

    def test_template_is_embedded_and_invoice_stays_valid(self):
        import base64

        from lxml import etree

        from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned

        si = self._invoice()
        xml = invoice_xml(make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA"), xslt=self.xslt)
        errors, _expected = validate_unsigned(xml, "TICARIFATURA")
        self.assertEqual(errors, [])

        ns = {
            "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
            "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
        }
        root = etree.fromstring(xml)
        reference = root.find("cac:AdditionalDocumentReference", ns)
        self.assertEqual(reference.findtext("cbc:DocumentType", namespaces=ns), "XSLT")
        blob = reference.find("cac:Attachment/cbc:EmbeddedDocumentBinaryObject", ns)
        self.assertEqual(blob.get("mimeCode"), "application/xml")
        self.assertEqual(blob.get("filename"), f"{INVOICE_ID}.xslt")
        self.assertEqual(base64.b64decode(blob.text), self.xslt)

        # GİB's own template renders our invoice.
        html = str(etree.XSLT(etree.fromstring(self.xslt))(etree.fromstring(xml)))
        self.assertIn(INVOICE_ID, html)

    def test_template_checks(self):
        import base64

        from trebelge.outgoing.invoice_xml import XSLT_IMAGE_LIMIT, check_xslt

        self.assertEqual(check_xslt(self.xslt), [])
        self.assertTrue(check_xslt(b"<html/>"))
        self.assertTrue(check_xslt(b"not xml"))
        big = base64.b64encode(b"\0" * (XSLT_IMAGE_LIMIT + 1))
        too_big_image = (
            b'<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform">'
            b'<xsl:template match="/"><img src="data:image/png;base64,' + big + b'"/></xsl:template></xsl:stylesheet>'
        )
        self.assertTrue(check_xslt(too_big_image))


class ItemTaxTemplateCase(SalesInvoiceCase):
    """A common setup: the rate comes from an Item Tax Template, the KDV row itself has rate 0."""

    def setUp(self):
        super().setUp()
        self._codes: dict[str, str | None] = {}  # template -> exemption code of its invoices' Tax Category

    def _template(
        self, title: str, *rates: tuple[str, float], code: str | None = None, withholding: str | None = None
    ) -> str:
        """``code``: the exemption code of the Tax Category an invoice with this template gets."""
        name = frappe.db.get_value("Item Tax Template", {"title": title, "company": self.company})
        if name:
            self._codes[name] = code
            return name
        name = (
            frappe.get_doc(
                {
                    "doctype": "Item Tax Template",
                    "title": title,
                    "company": self.company,
                    "taxes": [{"tax_type": account, "tax_rate": rate} for account, rate in rates],
                }
            )
            .insert()
            .name
        )
        self._codes[name] = code
        if withholding:
            bind("UBL TR Withholdingtaxcode", withholding, "Item Tax Template", [name])
        return name

    def _category(self, code: str | None) -> str | None:
        """A Tax Category bound to the exemption ``code``."""
        if not code:
            return None
        name = f"_Test eBelge {code}"
        if not frappe.db.exists("Tax Category", name):
            frappe.get_doc({"doctype": "Tax Category", "title": name, "ebelge_direction": "Satış"}).insert()
        bind("UBL TR TaxExemptionReasonCode", code, "Tax Category", [name])
        return name

    def _fia_invoice(self, template: str, *taxes: dict, second_template: str | None = None):
        items = [
            {"item_code": "_Test eBelge Kalem 1", "qty": 3, "uom": "_Test eBelge Adet", "rate": 90},
            {"item_code": "_Test eBelge Kalem 2", "qty": 2, "uom": "_Test eBelge Adet", "rate": 50.25},
        ]
        for item in items:
            item.update({"income_account": self.income, "item_tax_template": template})
        if second_template:
            items[1]["item_tax_template"] = second_template
        return self._invoice(items=items, taxes=list(taxes), tax_category=self._category(self._codes.get(template)))

    def _xml(self, si) -> bytes:
        from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned

        invoice = frappe.get_doc("UBL TR Invoice", make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA"))
        lines = self._assert_lines_add_up(si, invoice)
        self.assertEqual([flt(line.taxamount) for line in lines], [54.0, 20.1])
        xml = invoice_xml(invoice.name)
        errors, _expected = validate_unsigned(xml, "TICARIFATURA")
        self.assertEqual(errors, [], xml.decode())
        return xml

    def _export_registered(self, title: str, code: str | None, second_template: str | None = None):
        """An IHRACKAYITLI template: +20 % KDV, taken back -20 % on a deferral account."""
        deferral = _leaf_account(self.company, "Asset", "Tax", "_Test eBelge İhraç Kayıtlı KDV")
        template = self._template(title, (self.vat, 20), (deferral, -20), code=code)
        return self._fia_invoice(
            template,
            {"charge_type": "On Net Total", "account_head": self.vat, "description": "KDV", "rate": 0},
            {"charge_type": "On Net Total", "account_head": deferral, "description": "İhraç kayıtlı", "rate": 0},
            second_template=second_template,
        )

    def _kdv(self) -> dict:
        return {"charge_type": "On Net Total", "account_head": self.vat, "description": "KDV", "rate": 0}

    def _validated_xml(self, si, profile: str = "TICARIFATURA") -> etree._Element:
        from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned

        xml = invoice_xml(make_ubl_invoice(si.name, INVOICE_ID, profile))
        errors, _expected = validate_unsigned(xml, profile)
        self.assertEqual(errors, [], xml.decode())
        return etree.fromstring(xml)

    def _withholding_template(self, title: str, rate: float, code: str = "603-70") -> str:
        withheld = _leaf_account(self.company, "Liability", "Tax", "_Test eBelge KDV Tevkifatı")
        return self._template(title, (self.vat, 20), (withheld, rate), withholding=code)

    def _withholding_invoice(self, template: str, **extra):
        withheld = _leaf_account(self.company, "Liability", "Tax", "_Test eBelge KDV Tevkifatı")
        return self._fia_invoice(
            template,
            self._kdv(),
            {"charge_type": "On Net Total", "account_head": withheld, "description": "KDV Tevkifatı", "rate": 0},
            **extra,
        )


class TestItemTaxTemplateRates(ItemTaxTemplateCase):
    def test_rate_from_item_tax_template(self):
        template = self._template("_Test eBelge SATIS %20", (self.vat, 20))
        si = self._fia_invoice(
            template, {"charge_type": "On Net Total", "account_head": self.vat, "description": "KDV", "rate": 0}
        )
        self.assertEqual(flt(si.total_taxes_and_charges), 74.1)
        self.assertIn(b"<cbc:Percent>20</cbc:Percent>", self._xml(si))

    def test_vat_entered_as_amount(self):
        template = self._template("_Test eBelge SATIS %20", (self.vat, 20))
        si = self._fia_invoice(
            template, {"charge_type": "Actual", "account_head": self.vat, "description": "KDV", "tax_amount": 74.1}
        )
        self._xml(si)

        # 75 is not 20 % of 370.50: written as booked, each line with its share and percentage.
        from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned

        typed = self._fia_invoice(
            template, {"charge_type": "Actual", "account_head": self.vat, "description": "KDV", "tax_amount": 75}
        )
        invoice = frappe.get_doc("UBL TR Invoice", make_ubl_invoice(typed.name, INVOICE_ID, "TICARIFATURA"))
        lines = self._assert_lines_add_up(typed, invoice)
        self.assertEqual(flt(sum(flt(line.taxamount) for line in lines), 2), 75)
        errors, _expected = validate_unsigned(invoice_xml(invoice.name), "TICARIFATURA")
        self.assertEqual(errors, [])

    def test_free_goods_line_gets_351(self):
        """Goods given free (price 0) under an ordinary rate: KDV 0 needs GİB's reason 351."""
        from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned

        template = self._template("_Test eBelge SATIS %20", (self.vat, 20))
        kdv = {"charge_type": "On Net Total", "account_head": self.vat, "description": "KDV", "rate": 0}
        items = [
            {"item_code": "_Test eBelge Kalem 1", "qty": 3, "uom": "_Test eBelge Adet", "rate": 90},
            # Given free: the whole list price is discounted, so the line's net amount is 0.
            {
                "item_code": "_Test eBelge Kalem 2",
                "qty": 2,
                "uom": "_Test eBelge Adet",
                "price_list_rate": 50.25,
                "discount_percentage": 100,
                "rate": 0,
            },
        ]
        for item in items:
            item.update({"income_account": self.income, "item_tax_template": template})
        for case, rows in (("mixed", items), ("all free", items[1:])):
            with self.subTest(case=case):
                si = self._invoice(items=[dict(row) for row in rows], taxes=[dict(kdv)])
                invoice = frappe.get_doc("UBL TR Invoice", make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA"))
                self.assertEqual(invoice.invoicetypecode, "SATIS")
                xml = invoice_xml(invoice.name)
                self.assertIn(b"<cbc:TaxExemptionReasonCode>351</cbc:TaxExemptionReasonCode>", xml)
                errors, _expected = validate_unsigned(xml, "TICARIFATURA")
                self.assertEqual(errors, [], xml.decode())

    def test_export_registered_sale(self):
        from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned

        si = self._export_registered("_Test eBelge IHRACKAYITLI 701", "701")
        self.assertEqual((flt(si.total_taxes_and_charges), flt(si.grand_total)), (0, 370.5))

        invoice = frappe.get_doc("UBL TR Invoice", make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA"))
        self.assertEqual(invoice.invoicetypecode, "IHRACKAYITLI")
        self.assertEqual(
            (flt(invoice.taxexclusiveamount), flt(invoice.taxinclusiveamount), flt(invoice.payableamount)),
            (370.5, 444.6, 370.5),
        )
        xml = invoice_xml(invoice.name)
        errors, _expected = validate_unsigned(xml, "TICARIFATURA")
        self.assertEqual(errors, [], xml.decode())
        root = etree.fromstring(xml)
        ns = {"cac": NS_CAC, "cbc": NS_CBC}
        header = root.find("cac:TaxTotal", ns)
        self.assertEqual(header.findtext("cbc:TaxAmount", namespaces=ns), "74.10")
        category = header.find("cac:TaxSubtotal/cac:TaxCategory", ns)
        self.assertEqual(category.findtext("cbc:TaxExemptionReasonCode", namespaces=ns), "701")
        self.assertIn("11/1-c", category.findtext("cbc:TaxExemptionReason", namespaces=ns))
        lines = root.findall("cac:InvoiceLine/cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory", ns)
        self.assertEqual([c.findtext("cbc:TaxExemptionReasonCode", namespaces=ns) for c in lines], ["701", "701"])

    def _export_registered_with_otv(self, code: str, otv_code: str):
        """703 / 704: ÖTV and KDV both calculated and taken back on deferral accounts."""
        title = f"_Test eBelge IHRACKAYITLI {code} ÖTV"
        name = frappe.db.get_value("Item Tax Template", {"title": title, "company": self.company})
        otv = _leaf_account(self.company, "Liability", "Tax", "_Test eBelge ÖTV")
        otv_deferral = _leaf_account(self.company, "Asset", "Tax", "_Test eBelge İhraç Kayıtlı ÖTV")
        deferral = _leaf_account(self.company, "Asset", "Tax", "_Test eBelge İhraç Kayıtlı KDV")
        if not name:
            name = frappe.get_doc(
                {
                    "doctype": "Item Tax Template",
                    "title": title,
                    "company": self.company,
                    "taxes": [
                        {"tax_type": otv, "tax_rate": 10, "gib_tax_code": otv_code},
                        {"tax_type": otv_deferral, "tax_rate": -10, "gib_tax_code": otv_code},
                        {"tax_type": self.vat, "tax_rate": 20, "gib_tax_code": "0015"},
                        {"tax_type": deferral, "tax_rate": -20, "gib_tax_code": "0015"},
                    ],
                }
            ).insert().name
        self._codes[name] = code
        return self._fia_invoice(
            name,
            {"charge_type": "On Net Total", "account_head": otv, "description": "ÖTV", "rate": 0},
            {"charge_type": "On Net Total", "account_head": otv_deferral, "description": "İhraç kayıtlı ÖTV", "rate": 0},
            {"charge_type": "On Net Total", "account_head": self.vat, "description": "KDV", "rate": 0},
            {"charge_type": "On Net Total", "account_head": deferral, "description": "İhraç kayıtlı KDV", "rate": 0},
        )

    def test_export_registered_with_otv(self):
        """703 / 704 (ÖTV 8/2): both taxes shown with the code, neither collected; valid for GİB."""
        ns = {"cac": NS_CAC, "cbc": NS_CBC}
        for code, otv_code in (("703", "0071"), ("704", "0071")):
            with self.subTest(code):
                si = self._export_registered_with_otv(code, otv_code)
                self.assertEqual((flt(si.total_taxes_and_charges), flt(si.grand_total)), (0, 370.5))
                root = self._validated_xml(si)
                self.assertEqual(root.findtext("cbc:InvoiceTypeCode", namespaces=ns), "IHRACKAYITLI")
                self.assertEqual(root.findtext("cac:LegalMonetaryTotal/cbc:PayableAmount", namespaces=ns), "370.50")
                subtotals = {
                    sub.findtext("cac:TaxCategory/cac:TaxScheme/cbc:TaxTypeCode", namespaces=ns): (
                        sub.findtext("cbc:TaxAmount", namespaces=ns),
                        sub.findtext("cac:TaxCategory/cbc:TaxExemptionReasonCode", namespaces=ns),
                    )
                    for sub in root.findall("cac:TaxTotal/cac:TaxSubtotal", ns)
                }
                self.assertEqual(subtotals, {otv_code: ("37.05", code), "0015": ("74.10", code)})

    def test_export_registered_return(self):
        """IADE with 701 lines (GİB rule 324): KDV shown with the code, not collected, against the sale."""
        from erpnext.controllers.sales_and_purchase_return import make_return_doc

        from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned

        si = self._export_registered("_Test eBelge IHRACKAYITLI 701", "701")
        credit = make_return_doc("Sales Invoice", si.name)
        credit.insert()
        credit.submit()
        invoice = frappe.get_doc("UBL TR Invoice", make_ubl_invoice(credit.name, RETURN_ID, "TEMELFATURA", INVOICE_ID))
        self.assertEqual(invoice.invoicetypecode, "IADE")
        self.assertEqual(
            (flt(invoice.taxexclusiveamount), flt(invoice.taxinclusiveamount), flt(invoice.payableamount)),
            (370.5, 444.6, 370.5),
        )
        xml = invoice_xml(invoice.name)
        errors, _expected = validate_unsigned(xml, "TEMELFATURA")
        self.assertEqual(errors, [], xml.decode())
        ns = {"cac": NS_CAC, "cbc": NS_CBC}
        root = etree.fromstring(xml)
        self.assertEqual(root.findtext("cac:TaxTotal/cbc:TaxAmount", namespaces=ns), "74.10")
        self.assertEqual(
            root.findtext("cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory/cbc:TaxExemptionReasonCode", namespaces=ns), "701"
        )
        self.assertEqual(
            root.findtext("cac:BillingReference/cac:InvoiceDocumentReference/cbc:ID", namespaces=ns), INVOICE_ID
        )

    def test_a_return_under_its_own_category_keeps_the_returned_code(self):
        """The return's category has no code: the 701 comes from the returned sale while the KDV is
        taken back, and not when the return collects it."""
        from trebelge.outgoing.sales_invoice import _exemptions

        si = self._export_registered("_Test eBelge IHRACKAYITLI 701", "701")
        credit = frappe.get_doc({"doctype": "Sales Invoice", "is_return": 1, "return_against": si.name,
                                 "items": [{"name": "r1"}],
                                 "item_wise_tax_details": [{"item_row": "r1", "rate": 20}, {"item_row": "r1", "rate": -20}]})
        self.assertEqual(_exemptions(credit)["r1"]["code"], "701")
        credit.item_wise_tax_details.pop()
        self.assertEqual(_exemptions(credit), {})

    def test_return_with_other_exemption_codes_stays_refused(self):
        from erpnext.controllers.sales_and_purchase_return import make_return_doc

        exempt = self._template("_Test eBelge ISTISNA 350", (self.vat, 0), code="350")
        si = self._fia_invoice(exempt, self._kdv())
        credit = make_return_doc("Sales Invoice", si.name)
        credit.insert()
        credit.submit()
        with self.assertRaises(frappe.ValidationError):
            make_ubl_invoice(credit.name, RETURN_ID, "TEMELFATURA", INVOICE_ID)

    def test_export_registered_refusals(self):
        for reason, args in (
            ("negative KDV without an export-registered code", ("_Test eBelge IHRACKAYITLI kodsuz", None)),
            ("702 without DİİB line codes", ("_Test eBelge IHRACKAYITLI 702", "702")),
            (
                "a line whose KDV is collected",
                ("_Test eBelge IHRACKAYITLI 701", "701", self._template("_Test eBelge SATIS %20", (self.vat, 20))),
            ),
        ):
            with self.subTest(reason), self.assertRaises(frappe.ValidationError):
                # 702 without line codes stops already at submit; the others when the e-Belge is made.
                si = self._export_registered(*args)
                make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA")

        collected = self._template("_Test eBelge 701 tecilsiz", (self.vat, 20), code="701")
        si = self._fia_invoice(
            collected, {"charge_type": "On Net Total", "account_head": self.vat, "description": "KDV", "rate": 0}
        )
        with self.assertRaisesRegex(frappe.ValidationError, "tahsil edilmez"):
            make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA")

    def test_exempt_sale(self):
        exempt = self._template("_Test eBelge ISTISNA 350", (self.vat, 0), code="350")
        si = self._fia_invoice(exempt, self._kdv())
        root = self._validated_xml(si)
        ns = {"cac": NS_CAC, "cbc": NS_CBC}

        self.assertEqual(root.findtext("cbc:InvoiceTypeCode", namespaces=ns), "ISTISNA")
        subtotal = root.find("cac:TaxTotal/cac:TaxSubtotal", ns)
        self.assertEqual(
            (subtotal.findtext("cbc:TaxAmount", namespaces=ns), subtotal.findtext("cbc:Percent", namespaces=ns)),
            ("0.00", "0"),
        )
        self.assertEqual(subtotal.findtext("cac:TaxCategory/cbc:TaxExemptionReasonCode", namespaces=ns), "350")
        self.assertEqual(subtotal.findtext("cac:TaxCategory/cbc:TaxExemptionReason", namespaces=ns), "Diğerleri")
        self.assertEqual(root.findtext("cac:LegalMonetaryTotal/cbc:PayableAmount", namespaces=ns), "370.50")

    def test_zero_rate_line_on_ordinary_sale(self):
        # 351: a 0 % line that is not an exemption, next to an ordinary 20 % line: the category's code is
        # written on the 0 % line only.
        zero = self._template("_Test eBelge KDV %0 351", (self.vat, 0))
        standard = self._template("_Test eBelge SATIS %20 351", (self.vat, 20), code="351")
        si = self._fia_invoice(standard, self._kdv(), second_template=zero)
        root = self._validated_xml(si, "EARSIVFATURA")
        ns = {"cac": NS_CAC, "cbc": NS_CBC}

        self.assertEqual(root.findtext("cbc:InvoiceTypeCode", namespaces=ns), "SATIS")
        codes = [
            (s.findtext("cbc:Percent", namespaces=ns), s.findtext("cac:TaxCategory/cbc:TaxExemptionReasonCode", namespaces=ns))
            for s in root.findall("cac:TaxTotal/cac:TaxSubtotal", ns)
        ]
        self.assertEqual(sorted(codes, key=str), sorted([("0", "351"), ("20", None)], key=str))

    def test_exemption_refusals(self):
        exempt = self._template("_Test eBelge ISTISNA 350", (self.vat, 0), code="350")
        standard = self._template("_Test eBelge SATIS %20", (self.vat, 20))
        cases = (
            ("0 % without a code", self._template("_Test eBelge ISTISNA %0", (self.vat, 0)), {}),
            ("a code on a 20 % template", self._template("_Test eBelge 350 %20", (self.vat, 20), code="350"), {}),
            ("a 20 % line in an exempt category", exempt, {"second_template": standard}),
        )
        for reason, template, extra in cases:
            with self.subTest(reason):
                si = self._fia_invoice(template, self._kdv(), **extra)
                with self.assertRaises(frappe.ValidationError):
                    make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA")

        # Warned on save, not refused (S1; the user decides): 301 outside IHRACAT is an ISTISNA invoice
        # (GİB's ISTISNA-1 sample).
        si = self._fia_invoice(self._template("_Test eBelge ISTISNA 301", (self.vat, 0), code="301"), self._kdv())
        invoice = frappe.get_doc("UBL TR Invoice", make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA"))
        self.assertEqual(invoice.invoicetypecode, "ISTISNA")

    def test_the_type_comes_only_from_the_tax_category(self):
        """The same lines and templates: the category alone makes the invoice ISTISNA."""
        template = self._template("_Test eBelge ISTISNA 350", (self.vat, 0), code="350")
        si = self._fia_invoice(template, self._kdv())
        invoice = frappe.get_doc("UBL TR Invoice", make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA"))
        self.assertEqual(invoice.invoicetypecode, "ISTISNA")
        self._codes[template] = None
        other = self._fia_invoice(template, self._kdv())
        with self.assertRaisesRegex(frappe.ValidationError, "Vergi Kategorisi bir GİB muafiyet koduna bağlı değil"):
            make_ubl_invoice(other.name, INVOICE_ID, "TICARIFATURA")

        untaxed = self._invoice(taxes=[])
        with self.assertRaisesRegex(frappe.ValidationError, "KDV satırı yok"):
            make_ubl_invoice(untaxed.name, INVOICE_ID, "TICARIFATURA")


    def test_withholding_sale(self):
        si = self._withholding_invoice(self._withholding_template("_Test eBelge TEVKIFAT 603-70", -14))
        self.assertEqual(flt(si.grand_total), 392.73)  # 370.50 + 74.10 KDV - 51.87 withheld (7/10)

        root = self._validated_xml(si)
        ns = {"cac": NS_CAC, "cbc": NS_CBC}
        self.assertEqual(root.findtext("cbc:InvoiceTypeCode", namespaces=ns), "TEVKIFAT")
        self.assertEqual(root.findtext("cac:TaxTotal/cbc:TaxAmount", namespaces=ns), "74.10")
        withholding = root.find("cac:WithholdingTaxTotal", ns)
        self.assertEqual(withholding.findtext("cbc:TaxAmount", namespaces=ns), "51.87")
        subtotal = withholding.find("cac:TaxSubtotal", ns)
        self.assertEqual(
            (
                subtotal.findtext("cbc:TaxableAmount", namespaces=ns),
                subtotal.findtext("cbc:Percent", namespaces=ns),
                subtotal.findtext("cac:TaxCategory/cac:TaxScheme/cbc:TaxTypeCode", namespaces=ns),
            ),
            ("74.10", "70", "603"),
        )
        totals = root.find("cac:LegalMonetaryTotal", ns)
        self.assertEqual(
            (totals.findtext("cbc:TaxInclusiveAmount", namespaces=ns), totals.findtext("cbc:PayableAmount", namespaces=ns)),
            ("444.60", "392.73"),
        )

    def test_withholding_refusals(self):
        wrong = self._withholding_invoice(self._withholding_template("_Test eBelge TEVKIFAT yanlış oran", -10))
        with self.assertRaisesRegex(frappe.ValidationError, "tevkifat satırı"):
            make_ubl_invoice(wrong.name, INVOICE_ID, "TICARIFATURA")

        template = self._withholding_template("_Test eBelge TEVKIFAT 603-70", -14)
        self._codes[template] = "350"
        mixed = self._withholding_invoice(template)
        with self.assertRaisesRegex(frappe.ValidationError, "hem tevkifat hem muafiyet"):
            make_ubl_invoice(mixed.name, INVOICE_ID, "TICARIFATURA")

class TestUnnamedBuyers(SalesInvoiceCase):
    """GİB placeholder customers: the tax number stays, the name comes from the document's contact."""

    def _unnamed(self, tax_id: str, name: str) -> tuple[str, str]:
        customer = frappe.db.get_value("Customer", {"tax_id": tax_id}) or (
            frappe.get_doc(
                {
                    "doctype": "Customer",
                    "customer_name": name,
                    "customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}),
                    "territory": frappe.db.get_value("Territory", {"is_group": 0}),
                }
            )
            .insert()
            .name
        )
        # GİB's numbers for unnamed buyers have no check digits, which other apps may refuse.
        frappe.db.set_value("Customer", customer, "tax_id", tax_id)
        contact = frappe.get_doc(
            {
                "doctype": "Contact",
                "first_name": "Ayşe Nur",
                "last_name": "Demir",
                "links": [{"link_doctype": "Customer", "link_name": customer}],
            }
        ).insert()
        return customer, contact.name

    def _buyer(self, si) -> frappe.model.document.Document:
        invoice = frappe.get_doc("UBL TR Invoice", make_ubl_invoice(si.name, INVOICE_ID, "EARSIVFATURA"))
        return frappe.get_doc("UBL TR Party", invoice.accountingcustomerparty)

    def test_domestic_unnamed_buyer_takes_the_contact_name(self):
        customer, contact = self._unnamed("11111111111", "Muhtelif Müşteriler")
        address = _address("_Test eBelge Muhtelif", "Customer", customer)
        si = self._invoice(customer=customer, customer_address=address, contact_person=contact)

        party = self._buyer(si)
        person = frappe.get_doc("UBL TR Person", party.person)
        self.assertEqual(
            (party.partyidentification[0].id, party.partyidentification[0].schemeid), ("11111111111", "TCKN")
        )
        self.assertEqual((person.firstname, person.familyname), ("Ayşe Nur", "Demir"))

    def test_without_contact_the_customer_name_is_used(self):
        customer, _contact = self._unnamed("11111111111", "Muhtelif Müşteriler")
        address = _address("_Test eBelge Muhtelif", "Customer", customer)
        si = self._invoice(customer=customer, customer_address=address)

        person = frappe.get_doc("UBL TR Person", self._buyer(si).person)
        self.assertEqual((person.firstname, person.familyname), ("Muhtelif", "Müşteriler"))

    def test_foreign_unnamed_buyer(self):
        customer, contact = self._unnamed("2222222222", "Yabancı Müşteriler")
        address = _address("_Test eBelge Yabancı", "Customer", customer)
        si = self._invoice(customer=customer, customer_address=address, contact_person=contact)

        party = self._buyer(si)
        self.assertEqual((party.partyidentification[0].id, party.partyname), ("2222222222", "Ayşe Nur Demir"))


class ExportCase(ItemTaxTemplateCase):
    """A foreign buyer, GTİP on the items and an IHRACAT 301 template; no tests of its own."""

    def setUp(self):
        super().setUp()
        office = frappe.db.get_value("TR Tax Offices", {}, "name")
        frappe.db.set_value("Company", self.company, "vergi_dairesi", office)
        frappe.clear_document_cache("Company", self.company)
        if not frappe.db.exists("Customs Tariff Number", "020622000000"):
            frappe.get_doc({"doctype": "Customs Tariff Number", "tariff_number": "020622000000"}).insert()
        for code in ("_Test eBelge Kalem 1", "_Test eBelge Kalem 2"):
            frappe.db.set_value("Item", code, "customs_tariff_number", "020622000000")
        self.buyer = frappe.db.get_value("Customer", {"customer_name": "_Test eBelge Export GmbH"}) or (
            frappe.get_doc(
                {
                    "doctype": "Customer",
                    "customer_name": "_Test eBelge Export GmbH",
                    "customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}),
                    "territory": frappe.db.get_value("Territory", {"is_group": 0}),
                }
            )
            .insert()
            .name
        )
        self.buyer_address = frappe.get_doc(
            {
                "doctype": "Address",
                "address_title": "_Test eBelge Export",
                "address_type": "Billing",
                "address_line1": "Hafenstraße 5",
                "city": "Hamburg",
                "country": frappe.db.get_value("Country", {"code": "de"}),
                "pincode": "20457",
                "links": [{"link_doctype": "Customer", "link_name": self.buyer}],
            }
        ).insert().name
        self.export_template = self._template("_Test eBelge IHRACAT 301", (self.vat, 0), code="301")

    def _export_invoice(self, **extra):
        items = [
            {"item_code": "_Test eBelge Kalem 1", "qty": 3, "uom": "_Test eBelge Adet", "rate": 90},
            {"item_code": "_Test eBelge Kalem 2", "qty": 2, "uom": "_Test eBelge Adet", "rate": 50.25},
        ]
        for item in items:
            item.update({"income_account": self.income, "item_tax_template": self.export_template})
        values = {
            "customer": self.buyer,
            "customer_address": self.buyer_address,
            "incoterm": "CIF",
            "gib_transport_mode": "1",
            "items": items,
            "taxes": [self._kdv()],
            "tax_category": self._category("301"),
        }
        values.update(extra)
        return self._invoice(**values)


class TestExport(ExportCase):
    """IHRACAT: to the Ministry of Trade, foreign buyer, GTİP, Incoterm and transport mode per line."""

    def test_export_invoice(self):
        from trebelge.outgoing.preview import invoice_profile

        si = self._export_invoice()
        self.assertEqual(invoice_profile(si), "IHRACAT")
        root = self._validated_xml(si, "IHRACAT")
        ns = {"cac": NS_CAC, "cbc": NS_CBC}

        self.assertEqual(root.findtext("cbc:InvoiceTypeCode", namespaces=ns), "ISTISNA")
        self.assertEqual(
            root.findtext("cac:AccountingCustomerParty/cac:Party/cac:PartyIdentification/cbc:ID", namespaces=ns),
            "1460415308",
        )
        buyer = root.find("cac:BuyerCustomerParty/cac:Party", ns)
        identification = buyer.find("cac:PartyIdentification/cbc:ID", ns)
        self.assertEqual((identification.text, identification.get("schemeID")), ("EXPORT", "PARTYTYPE"))
        self.assertEqual(
            buyer.findtext("cac:PartyLegalEntity/cbc:RegistrationName", namespaces=ns), "_Test eBelge Export GmbH"
        )
        delivery = root.find("cac:InvoiceLine/cac:Delivery", ns)
        self.assertEqual(delivery.find("cac:DeliveryTerms/cbc:ID", ns).get("schemeID"), "INCOTERMS")
        self.assertEqual(
            (
                delivery.findtext("cac:DeliveryTerms/cbc:ID", namespaces=ns),
                delivery.findtext("cac:Shipment/cac:GoodsItem/cbc:RequiredCustomsID", namespaces=ns),
                delivery.findtext("cac:Shipment/cac:ShipmentStage/cbc:TransportModeCode", namespaces=ns),
                delivery.findtext("cac:DeliveryAddress/cbc:CityName", namespaces=ns),
            ),
            ("CIF", "020622000000", "1", "Hamburg"),
        )
        self.assertEqual(
            root.findtext("cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory/cbc:TaxExemptionReasonCode", namespaces=ns),
            "301",
        )

    def test_export_refusals(self):
        frappe.db.set_value("Item", "_Test eBelge Kalem 2", "customs_tariff_number", None)
        si = self._export_invoice()
        with self.assertRaisesRegex(frappe.ValidationError, "GTİP"):
            make_ubl_invoice(si.name, INVOICE_ID, "IHRACAT")

        # Code 301 under another scenario is an ISTISNA invoice (GİB's ISTISNA-1 sample): the user
        # is warned on save (trebelge.scenarios.export_hint), not refused. TICARIFATURA needs a buyer
        # with a VKN / TCKN, so the domestic test customer, not the foreign one.
        frappe.db.set_value("Item", "_Test eBelge Kalem 2", "customs_tariff_number", "020622000000")
        domestic = self._export_invoice(customer=self.customer.name, customer_address=self.customer_address)
        invoice = frappe.get_doc("UBL TR Invoice", make_ubl_invoice(domestic.name, INVOICE_ID, "TICARIFATURA"))
        self.assertEqual(invoice.invoicetypecode, "ISTISNA")


class TestDiibExportRegistered(ExportCase):
    """IHRACKAYITLI with code 702: GTİP and the buyer's DİİB line code on every line."""

    def _diib_invoice(self, codes: tuple[str | None, str | None] = ("12345678901", "12345678902")):
        deferral = _leaf_account(self.company, "Asset", "Tax", "_Test eBelge İhraç Kayıtlı KDV")
        template = self._template("_Test eBelge IHRACKAYITLI 702", (self.vat, 20), (deferral, -20), code="702")
        items = [
            {"item_code": "_Test eBelge Kalem 1", "qty": 3, "uom": "_Test eBelge Adet", "rate": 90},
            {"item_code": "_Test eBelge Kalem 2", "qty": 2, "uom": "_Test eBelge Adet", "rate": 50.25},
        ]
        # The customer's DİİB has its own lines (code and Tanım, bound to no Item); each invoice line
        # chooses one (trtaxoffices fills the code and Tanım from it).
        permit = frappe.get_doc({
            "doctype": "TR DIIB", "belge_no": f"2026/D1-{frappe.generate_hash(length=5)}", "belge_tarihi": nowdate(),
            "party_type": "Customer", "party": self.customer.name,
            "lines": [{"line_code": code, "tanim": f"Tanım {idx}"} for idx, code in enumerate(codes, start=1) if code],
        }).insert()
        permit.submit()
        by_code = {line.line_code: line.name for line in permit.lines}
        for item, code in zip(items, codes, strict=True):
            item.update({
                "income_account": self.income, "item_tax_template": template, "diib": permit.name, "diib_line": by_code.get(code),
            })
        return self._invoice(
            items=items,
            taxes=[
                self._kdv(),
                {"charge_type": "On Net Total", "account_head": deferral, "description": "İhraç kayıtlı", "rate": 0},
            ],
            tax_category=self._category("702"),
        )

    def test_diib_sale(self):
        root = self._validated_xml(self._diib_invoice())
        ns = {"cac": NS_CAC, "cbc": NS_CBC}

        self.assertEqual(root.findtext("cbc:InvoiceTypeCode", namespaces=ns), "IHRACKAYITLI")
        self.assertEqual(
            root.findtext("cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory/cbc:TaxExemptionReasonCode", namespaces=ns),
            "702",
        )
        shipments = root.findall("cac:InvoiceLine/cac:Delivery/cac:Shipment", ns)
        self.assertEqual(
            [s.findtext("cac:GoodsItem/cbc:RequiredCustomsID", namespaces=ns) for s in shipments],
            ["020622000000", "020622000000"],
        )
        ids = [
            s.find("cac:TransportHandlingUnit/cac:CustomsDeclaration/cac:IssuerParty/cac:PartyIdentification/cbc:ID", ns)
            for s in shipments
        ]
        self.assertEqual([(i.text, i.get("schemeID")) for i in ids], [("12345678901", "ALICIDIBSATIRKOD"), ("12345678902", "ALICIDIBSATIRKOD")])
        self.assertEqual(self._counter_permits(root), [])  # not under a DİİB of ours
        # A domestic buyer: no Ministry, no export buyer.
        self.assertEqual(
            root.findtext("cac:AccountingCustomerParty/cac:Party/cac:PartyIdentification/cbc:ID", namespaces=ns),
            "9876543217",
        )

    def test_permit_to_permit(self):
        """A line made under our own DİİB: both line codes, and the buyer's DİİB as Karşı Belge No."""
        ours = frappe.get_doc({
            "doctype": "TR DIIB", "belge_no": f"2026/D1-{frappe.generate_hash(length=5)}", "belge_tarihi": nowdate(),
            "party_type": "Company", "party": self.company, "ongorulen_ihracat": 2, "ongorulen_ithalat": 1,
            "lines": [{"line_code": "98765432101", "tanim": "Bizim"}],
        }).insert()
        ours.submit()
        with patch.object(type(frappe.new_doc("Sales Invoice")), "submit"):
            si = self._diib_invoice()
        si.items[0].update({"seller_diib": ours.name, "seller_diib_line": ours.lines[0].name})
        si.save()
        si.submit()
        root = self._validated_xml(si)
        ns = {"cac": NS_CAC, "cbc": NS_CBC}
        path = "cac:Delivery/cac:Shipment/cac:TransportHandlingUnit/cac:CustomsDeclaration/cac:IssuerParty/cac:PartyIdentification/cbc:ID"
        self.assertEqual(
            [[(i.get("schemeID"), i.text) for i in line.findall(path, ns)] for line in root.findall("cac:InvoiceLine", ns)],
            [[("SATICIDIBSATIRKOD", "98765432101"), ("ALICIDIBSATIRKOD", "12345678901")], [("ALICIDIBSATIRKOD", "12345678902")]],
        )
        buyers = frappe.get_doc("TR DIIB", si.items[0].diib)
        self.assertEqual(self._counter_permits(root), [(buyers.belge_no, nowdate())])

    def _counter_permits(self, root):
        ns = {"cac": NS_CAC, "cbc": NS_CBC}
        found = root.findall("cac:AdditionalDocumentReference[cbc:DocumentType='KARSIBELGENO']", ns)
        return [(r.findtext("cbc:ID", namespaces=ns), r.findtext("cbc:IssueDate", namespaces=ns)) for r in found]

    def test_line_code_field_comes_from_trtaxoffices(self):
        module = frappe.db.get_value("Custom Field", {"dt": "Sales Invoice Item", "fieldname": LINE_CODE}, "module")
        self.assertEqual(frappe.db.get_value("Module Def", module, "app_name"), "trtaxoffices")

    def test_received_diib_line_codes(self):
        """Read back as a received e-Fatura, each line gives its ALICIDIBSATIRKOD (our own DİİB)."""
        from trebelge import incoming, incoming_diib
        from trebelge.outgoing.invoice_xml import invoice_xml

        xml = invoice_xml(make_ubl_invoice(self._diib_invoice().name, INVOICE_ID, "TICARIFATURA"))
        uuid = etree.fromstring(xml).findtext(f"{{{NS_CBC}}}UUID")
        xml = xml.replace(uuid.encode(), b"0b5c6a9e-4d1f-4f53-9a51-7d2c3e4f5a6b")
        with patch.object(incoming, "_keep_files"):
            name = incoming.read_invoice(xml, draw_pdf=False)
        lines = [row.invoiceline for row in frappe.get_doc("UBL TR Invoice", name).invoicelinesummary]
        self.assertEqual(
            [incoming_diib.line_codes(lines).get(line) for line in lines], ["12345678901", "12345678902"]
        )

    def test_a_702_invoice_without_line_codes_is_not_submitted(self):
        from trebelge import submit_check
        from trebelge.outgoing import export

        si = self._diib_invoice(("12345678901", None))  # this class does not check on submit
        with patch.object(submit_check, "is_sent_here", return_value=True):
            with self.assertRaisesRegex(frappe.ValidationError, f"^Kalem 2: {export.GIB_702_MESSAGE}$"):
                submit_check.check(si)
        si = self._diib_invoice()  # every line has its DİİB code: submitted
        self.assertEqual([row.get(LINE_CODE) for row in si.items], ["12345678901", "12345678902"])
        self.assertEqual([row.diib_tanim for row in si.items], ["Tanım 1", "Tanım 2"])

    def test_the_line_code_comes_only_from_the_diib(self):
        # only the invoice's save matters here; its DİİB is still submitted
        with patch.object(type(frappe.new_doc("Sales Invoice")), "submit"):
            si = self._diib_invoice(("12345678901", None))
        si.items[1].set(LINE_CODE, "99999999999")  # typed (or imported) on the line
        si.save()
        self.assertEqual([row.get(LINE_CODE) for row in si.items], ["12345678901", None])

    def test_the_message_is_gibs(self):
        from pathlib import Path

        from trebelge.outgoing import export

        schematron = (Path(frappe.get_app_path("trebelge")) / "gib" / "schematron" / "UBL-TR_Common_Schematron.xml").read_text("utf-8")
        self.assertIn(f">{export.GIB_702_MESSAGE}<", schematron)

    def test_diib_needs_line_codes_and_gtip(self):
        si = self._diib_invoice()
        frappe.db.set_value(si.items[1].doctype, si.items[1].name, LINE_CODE, "123")  # not as the DİİB gives it
        with self.assertRaisesRegex(frappe.ValidationError, "Alıcı Satır Kodu"):
            make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA")
        frappe.db.set_value("Item", "_Test eBelge Kalem 2", "customs_tariff_number", None)
        with self.assertRaisesRegex(frappe.ValidationError, "GTİP"):
            make_ubl_invoice(self._diib_invoice().name, INVOICE_ID, "TICARIFATURA")


class TestEArchiveSendingType(SalesInvoiceCase):
    """e-Arşiv carries its gönderim şekli as AdditionalDocumentReference SendingType."""

    NS = {
        "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
        "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
    }

    def _sending_type(self, si, profile="EARSIVFATURA"):
        from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned

        xml = invoice_xml(make_ubl_invoice(si.name, INVOICE_ID, profile))
        if profile == "EARSIVFATURA":
            errors, _expected = validate_unsigned(xml, profile)
            self.assertEqual(errors, [], xml.decode())
        root = etree.fromstring(xml)
        return [
            ref.findtext("cbc:DocumentType", namespaces=self.NS)
            for ref in root.findall("cac:AdditionalDocumentReference", self.NS)
            if ref.findtext("cbc:DocumentTypeCode", namespaces=self.NS) == "SendingType"
        ]

    def test_paper_without_contact_details(self):
        self.assertEqual(self._sending_type(self._invoice()), ["KAGIT"])

    def test_electronic_with_customer_email_or_mobile(self):
        frappe.db.set_value("Customer", self.customer.name, "email_id", "alici@example.com")
        self.assertEqual(self._sending_type(self._invoice()), ["ELEKTRONIK"])
        frappe.db.set_value("Customer", self.customer.name, {"email_id": None, "mobile_no": "5321234567"})
        self.assertEqual(self._sending_type(self._invoice()), ["ELEKTRONIK"])

    def test_only_on_e_archive(self):
        self.assertEqual(self._sending_type(self._invoice(), "TICARIFATURA"), [])

    def test_resend_keeps_the_ettn(self):
        si = self._invoice()
        first = make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA")
        frappe.delete_doc("UBL TR Invoice", first, force=True, ignore_permissions=True)
        self.assertEqual(make_ubl_invoice(si.name, INVOICE_ID, "TICARIFATURA", ettn=first), first)


class TestEArchiveRecipient(SalesInvoiceCase):
    """The e-Arşiv e-mail: billing address first, then the customer's default, then the contact."""

    def test_billing_address_email_comes_first(self):
        from trebelge.outgoing.sales_invoice import buyer_contact

        frappe.db.set_value("Customer", self.customer.name, "email_id", "musteri@example.com")
        si = self._invoice()
        self.assertEqual(buyer_contact(si)[0], "musteri@example.com")  # address has no e-mail
        frappe.db.set_value("Address", si.customer_address, "email_id", "fatura@example.com")
        self.assertEqual(buyer_contact(si)[0], "fatura@example.com")

    def test_default_billing_address_when_the_invoice_has_none(self):
        from trebelge.outgoing.sales_invoice import buyer_contact

        si = self._invoice()
        frappe.db.set_value("Address", si.customer_address, "email_id", "fatura@example.com")
        frappe.db.set_value("Customer", self.customer.name, "customer_primary_address", si.customer_address)
        si.customer_address = None
        self.assertEqual(buyer_contact(si)[0], "fatura@example.com")

    def test_contact_email_is_the_last_fallback(self):
        from trebelge.outgoing.sales_invoice import buyer_contact

        si = self._invoice()
        frappe.db.set_value("Customer", self.customer.name, "email_id", None)
        si.contact_email = "kisi@example.com"
        self.assertEqual(buyer_contact(si)[0], "kisi@example.com")
