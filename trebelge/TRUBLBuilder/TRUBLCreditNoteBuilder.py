from xml.etree.ElementTree import Element

import frappe
from trebelge.TRUBLCommonElementsStrategy.TRUBLCommonElement import TRUBLCommonElement, clock_time, required_text, required_element
from trebelge.TRUBLBuilder.TRUBLBuilder import TRUBLBuilder
from trebelge.TRUBLCommonElementsStrategy.TRUBLAllowanceCharge import TRUBLAllowanceCharge
from trebelge.TRUBLCommonElementsStrategy.TRUBLBillingReference import TRUBLBillingReference
from trebelge.TRUBLCommonElementsStrategy.TRUBLDelivery import TRUBLDelivery
from trebelge.TRUBLCommonElementsStrategy.TRUBLDeliveryTerms import TRUBLDeliveryTerms
from trebelge.TRUBLCommonElementsStrategy.TRUBLDocumentReference import TRUBLDocumentReference
from trebelge.TRUBLCommonElementsStrategy.TRUBLExchangeRate import TRUBLExchangeRate
from trebelge.TRUBLCommonElementsStrategy.TRUBLLegalMonetaryTotal import TRUBLLegalMonetaryTotal
from trebelge.TRUBLCommonElementsStrategy.TRUBLOrderReference import TRUBLOrderReference
from trebelge.TRUBLCommonElementsStrategy.TRUBLParty import TRUBLParty
from trebelge.TRUBLCommonElementsStrategy.TRUBLPaymentMeans import TRUBLPaymentMeans
from trebelge.TRUBLCommonElementsStrategy.TRUBLPaymentTerms import TRUBLPaymentTerms
from trebelge.TRUBLCommonElementsStrategy.TRUBLPeriod import TRUBLPeriod
from trebelge.TRUBLCommonElementsStrategy.TRUBLTaxTotal import TRUBLTaxTotal


class TRUBLCreditNoteBuilder(TRUBLBuilder):
    """
    The Concrete Builder classes follow the Builder interface and provide
    specific implementations of the building steps. Your program may have
    several variations of Builders, implemented differently.
    """

    _frappeDoctype: str = 'UBL TR Credit Note'

    def __init__(self, root: Element, cac_ns: str, cbc_ns: str, uuid: str) -> None:
        """
        A fresh builder instance should contain a blank product object, which is
        used in further assembly.
        """
        self.root = root
        self._cac_ns = cac_ns
        self._cbc_ns = cbc_ns
        self._uuid = uuid
        self._product = None

    def reset(self) -> None:
        if self.rebuild or not frappe.db.exists(self._frappeDoctype, {'uuid': self._uuid}):
            creditnote_ = frappe.new_doc(self._frappeDoctype)
            creditnote_.uuid = self._uuid
            creditnote_.ublversionid = required_text(self.root, self._cbc_ns, 'UBLVersionID')
            creditnote_.customizationid = required_text(self.root, self._cbc_ns, 'CustomizationID')
            creditnote_.profileid = required_text(self.root, self._cbc_ns, 'ProfileID')
            profileexecutionid_: Element = self.root.find('./' + self._cbc_ns + 'ProfileExecutionID')
            if profileexecutionid_ is not None:
                creditnote_.profileexecutioniid = profileexecutionid_.text  # the field keeps its misspelt name
            creditnote_.id = required_text(self.root, self._cbc_ns, 'ID')
            creditnote_.copyindicator = required_text(self.root, self._cbc_ns, 'CopyIndicator')
            creditnote_.issuedate = required_text(self.root, self._cbc_ns, 'IssueDate')
            taxpointdate_ = self.root.find('./' + self._cbc_ns + 'TaxPointDate')
            if taxpointdate_ is not None:
                creditnote_.taxpointdate = taxpointdate_.text
            creditnote_.creditnotetypecode = required_text(self.root, self._cbc_ns, 'CreditNoteTypeCode')
            documentcurrencycode_: Element = self.root.find('./' + self._cbc_ns + 'DocumentCurrencyCode')
            if documentcurrencycode_ is not None:
                creditnote_.documentcurrencycode = documentcurrencycode_.text
            taxcurrencycode_: Element = self.root.find('./' + self._cbc_ns + 'TaxCurrencyCode')
            if taxcurrencycode_ is not None:
                creditnote_.taxcurrencycode = taxcurrencycode_.text
            pricingcurrencycode_: Element = self.root.find('./' + self._cbc_ns + 'PricingCurrencyCode')
            if pricingcurrencycode_ is not None:
                creditnote_.pricingcurrencycode = pricingcurrencycode_.text
            paymentcurrencycode_: Element = self.root.find('./' + self._cbc_ns + 'PaymentCurrencyCode')
            if paymentcurrencycode_ is not None:
                creditnote_.paymentcurrencycode = paymentcurrencycode_.text
            paymentalternativecurrencycode_: Element = self.root.find(
                './' + self._cbc_ns + 'PaymentAlternativeCurrencyCode')
            if paymentalternativecurrencycode_ is not None:
                creditnote_.paymentalternativecurrencycode = paymentalternativecurrencycode_.text
            accountingcostcode_: Element = self.root.find('./' + self._cbc_ns + 'AccountingCostCode')
            if accountingcostcode_ is not None:
                creditnote_.accountingcostcode = accountingcostcode_.text
            accountingcost_: Element = self.root.find('./' + self._cbc_ns + 'AccountingCost')
            if accountingcost_ is not None:
                creditnote_.accountingcost = accountingcost_.text
            creditnote_.linecountnumeric = required_text(self.root, self._cbc_ns, 'LineCountNumeric')
            buyerreference_: Element = self.root.find('./' + self._cbc_ns + 'BuyerReference')
            if buyerreference_ is not None:
                creditnote_.buyerreference = buyerreference_.text
            if self.rebuild:
                self._product = creditnote_
                return
            creditnote_.insert()
        self._product = frappe.get_doc(self._frappeDoctype, self._uuid)

    def build_issuetime(self) -> None:
        # ['IssueTime'] = ('cbc', 'issuetime', 'Seçimli (0...1)')
        issuetime_: Element = self.root.find('./' + self._cbc_ns + 'IssueTime')
        if issuetime_ is not None:
            try:
                self._product.issuetime = clock_time(issuetime_.text)
            except ValueError as e:
                frappe.log_error(title=f"UBL Parse Error - {self._uuid}", message=str(e))
        else:
            self._product.issuetime = ""

    def build_note(self) -> None:
        # ['Note'] = ('cbc', 'note', 'Seçimli (0...n)', 'note')
        notes_: list = self.root.findall('./' + self._cbc_ns + 'Note')
        if len(notes_) != 0:
            for note_ in notes_:
                element_ = note_.text
                if element_ is not None and element_.strip() != '':
                    self._product.append("note", dict(note=element_.strip()))

    def build_invoiceperiod(self) -> None:
        # ['InvoicePeriod'] = ('cac', Period(), 'Seçimli (0...1)', 'invoiceperiod')
        # InvoicePeriod is 0..n on a CreditNote: all of them as rows; the first also fills the
        # period fields, as before.
        rows = []
        for period_ in self.root.findall('./' + self._cac_ns + 'InvoicePeriod'):
            values = TRUBLPeriod().process_elementasdict(period_, self._cbc_ns, self._cac_ns) or {}
            rows.append({key: value for key, value in values.items() if value is not None})
        if rows:
            self._product.set("invoiceperiods", rows)
        invoiceperiod_: Element = self.root.find('./' + self._cac_ns + 'InvoicePeriod')
        if invoiceperiod_ is not None:
            tmp: dict = TRUBLPeriod().process_elementasdict(invoiceperiod_, self._cbc_ns, self._cac_ns)
            if tmp != {}:
                try:
                    self._product.startdate = tmp['startdate']
                    self._product.starttime = tmp['starttime']
                except KeyError:
                    pass
                try:
                    self._product.enddate = tmp['enddate']
                    self._product.endtime = tmp['endtime']
                except KeyError:
                    pass
                try:
                    self._product.durationmeasure = tmp['durationmeasure']
                    self._product.durationmeasure_unitcode = tmp['durationmeasure_unitcode']
                except KeyError:
                    pass
                try:
                    self._product.description = tmp['description']
                except KeyError:
                    pass

    def build_discrepancyresponse(self) -> None:
        # ['DiscrepancyResponse'] = ('cac', Response(), 'Seçimli (0...n)', 'discrepancyresponses')
        from trebelge.TRUBLCommonElementsStrategy.TRUBLResponse import TRUBLResponse
        from trebelge.TRUBLCommonElementsStrategy.TRUBLValues import records

        found = records(TRUBLResponse, self.root, self._cbc_ns, self._cac_ns, 'DiscrepancyResponse')
        if found:
            TRUBLCommonElement._set_links(self._product, "discrepancyresponses", found)

    def build_orderreference(self) -> None:
        # ['OrderReference'] = ('cac', OrderReference(), 'Seçimli (0...1)', 'orderreference')
        orderreference_: Element = self.root.find('./' + self._cac_ns + 'OrderReference')
        if orderreference_ is not None:
            tmp = TRUBLOrderReference().process_element(orderreference_, self._cbc_ns, self._cac_ns)
            if tmp is not None:
                self._product.orderreference = tmp.name

    def build_billingreference(self) -> None:
        # ['BillingReference'] = ('cac', BillingReference(), 'Seçimli (0...n)', 'billingreference')
        billingreferences_: list = self.root.findall('./' + self._cac_ns + 'BillingReference')
        if len(billingreferences_) != 0:
            doc_append = self._product.append("billingreference", {})
            for billingreference_ in billingreferences_:
                tmp = TRUBLBillingReference().process_element(billingreference_, self._cbc_ns, self._cac_ns)
                if tmp is not None:
                    doc_append.billingreference = tmp.name

    def build_despatchdocumentreference(self) -> None:
        # ['DespatchDocumentReference'] = ('cac', DocumentReference(), 'Seçimli (0...n)', 'despatchdocumentreference')
        documentreferences_: list = self.root.findall('./' + self._cac_ns + 'DespatchDocumentReference')
        if len(documentreferences_) != 0:
            doc_append = self._product.append("despatchdocumentreference", {})
            for documentreference_ in documentreferences_:
                tmp = TRUBLDocumentReference().process_element(documentreference_, self._cbc_ns, self._cac_ns)
                if tmp is not None:
                    doc_append.documentreference = tmp.name

    def build_receiptdocumentreference(self) -> None:
        # ['ReceiptDocumentReference'] = ('cac', DocumentReference(), 'Seçimli (0...n)', 'receiptdocumentreference')
        documentreferences_: list = self.root.findall('./' + self._cac_ns + 'ReceiptDocumentReference')
        if len(documentreferences_) != 0:
            doc_append = self._product.append("receiptdocumentreference", {})
            for documentreference_ in documentreferences_:
                tmp = TRUBLDocumentReference().process_element(documentreference_, self._cbc_ns, self._cac_ns)
                if tmp is not None:
                    doc_append.documentreference = tmp.name

    def build_originatordocumentreference(self) -> None:
        # ['OriginatorDocumentReference'] = ('cac', DocumentReference(), 'Seçimli (0...n)',
        # 'originatordocumentreference')
        documentreferences_: list = self.root.findall('./' + self._cac_ns + 'OriginatorDocumentReference')
        if len(documentreferences_) != 0:
            doc_append = self._product.append("originatordocumentreference", {})
            for documentreference_ in documentreferences_:
                tmp = TRUBLDocumentReference().process_element(documentreference_, self._cbc_ns, self._cac_ns)
                if tmp is not None:
                    doc_append.documentreference = tmp.name

    def build_contractdocumentreference(self) -> None:
        # ['ContractDocumentReference'] = ('cac', DocumentReference(), 'Seçimli (0...n)', 'contractdocumentreference')
        documentreferences_: list = self.root.findall('./' + self._cac_ns + 'ContractDocumentReference')
        if len(documentreferences_) != 0:
            doc_append = self._product.append("contractdocumentreference", {})
            for documentreference_ in documentreferences_:
                tmp = TRUBLDocumentReference().process_element(documentreference_, self._cbc_ns, self._cac_ns)
                if tmp is not None:
                    doc_append.documentreference = tmp.name

    def build_additionaldocumentreference(self) -> None:
        # ['AdditionalDocumentReference'] = ('cac', DocumentReference(), 'Seçimli (0...n)',
        # 'additionaldocumentreference')
        documentreferences_: list = self.root.findall('./' + self._cac_ns + 'AdditionalDocumentReference')
        if len(documentreferences_) != 0:
            doc_append = self._product.append("additionaldocumentreference", {})
            for documentreference_ in documentreferences_:
                tmp = TRUBLDocumentReference().process_element(documentreference_, self._cbc_ns, self._cac_ns)
                if tmp is not None:
                    doc_append.documentreference = tmp.name

    def build_statementdocumentreference(self) -> None:
        # ['StatementDocumentReference'] = ('cac', DocumentReference(), 'Seçimli (0...n)',
        # 'statementdocumentreference')
        documentreferences_: list = self.root.findall('./' + self._cac_ns + 'StatementDocumentReference')
        if len(documentreferences_) != 0:
            doc_append = self._product.append("statementdocumentreference", {})
            for documentreference_ in documentreferences_:
                tmp = TRUBLDocumentReference().process_element(documentreference_, self._cbc_ns, self._cac_ns)
                if tmp is not None:
                    doc_append.documentreference = tmp.name

    def build_accountingsupplierparty(self) -> None:
        # ['AccountingSupplierParty'] = ('cac', SupplierParty(), 'Zorunlu (1)', 'accountingsupplierparty')
        accountingsupplierparty_: Element = required_element(self.root, self._cac_ns, 'AccountingSupplierParty')
        # ['Party'] = ('cac', 'Party()', 'Zorunlu(1)', 'party')
        party_: Element = required_element(accountingsupplierparty_, self._cac_ns, 'Party')
        party = TRUBLParty().process_element(party_, self._cbc_ns, self._cac_ns)
        self._product.accountingsupplierparty = party.name

    def build_accountingcustomerparty(self) -> None:
        # ['AccountingCustomerParty'] = ('cac', CustomerParty(), 'Zorunlu (1)', 'accountingcustomerparty')
        accountingcustomerparty_: Element = required_element(self.root, self._cac_ns, 'AccountingCustomerParty')
        # ['Party'] = ('cac', 'Party()', 'Zorunlu(1)', 'party')
        party_: Element = required_element(accountingcustomerparty_, self._cac_ns, 'Party')
        party = TRUBLParty().process_element(party_, self._cbc_ns, self._cac_ns)
        self._product.accountingcustomerparty = party.name

    def build_payeeparty(self) -> None:
        # <xsd:element ref="cac:PayeeParty" minOccurs="0" maxOccurs="1"/>
        payeeparty_: Element = self.root.find('./' + self._cac_ns + 'PayeeParty')
        if payeeparty_ is not None:
            # ['Party'] = ('cac', 'Party()', 'Zorunlu(1)', 'party')
            party_: Element = required_element(payeeparty_, self._cac_ns, 'Party')
            party = TRUBLParty().process_element(party_, self._cbc_ns, self._cac_ns)
            self._product.payeeparty = party.name

    def build_buyercustomerparty(self) -> None:
        # ['BuyerCustomerParty'] = ('cac', CustomerParty(), 'Seçimli (0..1)', 'buyercustomerparty')
        buyercustomerparty_: Element = self.root.find('./' + self._cac_ns + 'BuyerCustomerParty')
        if buyercustomerparty_ is not None:
            # ['Party'] = ('cac', 'Party()', 'Zorunlu(1)', 'party')
            party_: Element = required_element(buyercustomerparty_, self._cac_ns, 'Party')
            party = TRUBLParty().process_element(party_, self._cbc_ns, self._cac_ns)
            self._product.buyercustomerparty = party.name

    def build_sellersupplierparty(self) -> None:
        # ['SellerSupplierParty'] = ('cac', SupplierParty(), 'Seçimli (0..1)', 'sellersupplierparty')
        sellersupplierparty_: Element = self.root.find('./' + self._cac_ns + 'SellerSupplierParty')
        if sellersupplierparty_ is not None:
            # ['Party'] = ('cac', 'Party()', 'Zorunlu(1)', 'party')
            party_: Element = required_element(sellersupplierparty_, self._cac_ns, 'Party')
            party = TRUBLParty().process_element(party_, self._cbc_ns, self._cac_ns)
            self._product.sellersupplierparty = party.name

    def build_taxrepresentativeparty(self) -> None:
        # ['TaxRepresentativeParty'] = ('cac', Party(), 'Seçimli (0..1)', 'taxrepresentativeparty')
        taxrepresentativeparty_: Element = self.root.find('./' + self._cac_ns + 'TaxRepresentativeParty')
        if taxrepresentativeparty_ is not None:
            tmp = TRUBLParty().process_element(taxrepresentativeparty_, self._cbc_ns, self._cac_ns)
            if tmp is not None:
                self._product.taxrepresentativeparty = tmp.name

    def build_delivery(self) -> None:
        # ['Delivery'] = ('cac', Delivery(), 'Seçimli (0...n)', 'delivery')
        deliveries_: list = self.root.findall('./' + self._cac_ns + 'Delivery')
        if len(deliveries_) != 0:
            doc_append = self._product.append("delivery", {})
            for delivery_ in deliveries_:
                tmp = TRUBLDelivery().process_element(delivery_, self._cbc_ns, self._cac_ns)
                if tmp is not None:
                    doc_append.delivery = tmp.name

    def build_deliveryterms(self) -> None:
        # ['DeliveryTerms'] = ('cac', DeliveryTerms(), 'Seçimli (0...n)', 'deliveryterms')
        # One row per DeliveryTerms (appending to the old Data field failed).
        from trebelge.TRUBLCommonElementsStrategy.TRUBLValues import records

        found = records(TRUBLDeliveryTerms, self.root, self._cbc_ns, self._cac_ns, 'DeliveryTerms')
        if found:
            TRUBLCommonElement._set_links(self._product, "deliverytermlines", found)

    def build_paymentmeans(self) -> None:
        # ['PaymentMeans'] = ('cac', PaymentMeans(), 'Seçimli (0...n)', 'paymentmeans')
        paymentmeans_: list = self.root.findall('./' + self._cac_ns + 'PaymentMeans')
        if len(paymentmeans_) != 0:
            doc_append = self._product.append("paymentmeans", {})
            for payment_means_ in paymentmeans_:
                tmp = TRUBLPaymentMeans().process_element(payment_means_, self._cbc_ns, self._cac_ns)
                if tmp is not None:
                    doc_append.paymentmeans = tmp.name

    def build_paymentterms(self) -> None:
        # ['PaymentMeans'] = ('cac', PaymentMeans(), 'Seçimli (0...n)', 'paymentmeans')
        # PaymentTerms is 0..n on a CreditNote: one row each (appending to the Link field failed).
        from trebelge.TRUBLCommonElementsStrategy.TRUBLValues import records

        found = records(TRUBLPaymentTerms, self.root, self._cbc_ns, self._cac_ns, 'PaymentTerms')
        if found:
            TRUBLCommonElement._set_links(self._product, "paymenttermlines", found)

    def build_allowancecharge(self) -> None:
        # ['AllowanceCharge'] = ('cac', AllowanceCharge(), 'Seçimli (0...n)', 'allowancecharge')
        allowancecharges_: list = self.root.findall('./' + self._cac_ns + 'AllowanceCharge')
        if len(allowancecharges_) != 0:
            doc_append = self._product.append("allowancecharge", {})
            for allowancecharge_ in allowancecharges_:
                tmp = TRUBLAllowanceCharge().process_element(allowancecharge_, self._cbc_ns, self._cac_ns)
                if tmp is not None:
                    doc_append.allowancecharge = tmp.name

    def build_taxexchangerate(self) -> None:
        # ['TaxExchangeRate'] = ('cac', ExchangeRate(), 'Seçimli (0..1)', 'taxexchangerate')
        taxexchangerate_: Element = self.root.find('./' + self._cac_ns + 'TaxExchangeRate')
        if taxexchangerate_ is not None:
            tmp: dict = TRUBLExchangeRate().process_elementasdict(taxexchangerate_, self._cbc_ns, self._cac_ns)
            if tmp != {}:
                try:
                    self._product.taxsourcecurrencycode = tmp['sourcecurrencycode']
                    self._product.taxtargetcurrencycode = tmp['targetcurrencycode']
                    self._product.taxcalculationrate = tmp['calculationrate']
                except KeyError:
                    pass
                try:
                    self._product.taxcurrencydate = tmp['date']
                except KeyError:
                    pass

    def build_pricingexchangerate(self) -> None:
        # ['PricingExchangeRate'] = ('cac', ExchangeRate(), 'Seçimli (0..1)', 'pricingexchangerate')
        pricingexchangerate_: Element = self.root.find('./' + self._cac_ns + 'PricingExchangeRate')
        if pricingexchangerate_ is not None:
            tmp: dict = TRUBLExchangeRate().process_elementasdict(pricingexchangerate_, self._cbc_ns, self._cac_ns)
            if tmp != {}:
                try:
                    self._product.pricingsourcecurrencycode = tmp['sourcecurrencycode']
                    self._product.pricingtargetcurrencycode = tmp['targetcurrencycode']
                    self._product.pricingcalculationrate = tmp['calculationrate']
                except KeyError:
                    pass
                try:
                    self._product.pricingcurrencydate = tmp['date']
                except KeyError:
                    pass

    def build_paymentexchangerate(self) -> None:
        # ['PaymentExchangeRate'] = ('cac', ExchangeRate(), 'Seçimli (0..1)', 'paymentexchangerate')
        paymentexchangerate_: Element = self.root.find('./' + self._cac_ns + 'PaymentExchangeRate')
        if paymentexchangerate_ is not None:
            tmp: dict = TRUBLExchangeRate().process_elementasdict(paymentexchangerate_, self._cbc_ns, self._cac_ns)
            if tmp != {}:
                try:
                    self._product.paymentsourcecurrencycode = tmp['sourcecurrencycode']
                    self._product.paymenttargetcurrencycode = tmp['targetcurrencycode']
                    self._product.paymentcalculationrate = tmp['calculationrate']
                except KeyError:
                    pass
                try:
                    self._product.paymentcurrencydate = tmp['date']
                except KeyError:
                    pass

    def build_paymentalternativeexchangerate(self) -> None:
        # ['PaymentAlternativeExchangeRate'] = ('cac', ExchangeRate(), 'Seçimli (0..1)',
        # 'paymentalternativeexchangerate')
        paymentalternativeexchangerate_: Element = self.root.find(
            './' + self._cac_ns + 'PaymentAlternativeExchangeRate')
        if paymentalternativeexchangerate_ is not None:
            tmp: dict = TRUBLExchangeRate().process_elementasdict(paymentalternativeexchangerate_, self._cbc_ns, self._cac_ns)
            if tmp != {}:
                try:
                    self._product.alternativesourcecurrencycode = tmp['sourcecurrencycode']
                    self._product.alternativetargetcurrencycode = tmp['targetcurrencycode']
                    self._product.alternativecalculationrate = tmp['calculationrate']
                except KeyError:
                    pass
                try:
                    self._product.alternativecurrencydate = tmp['date']
                except KeyError:
                    pass

    def build_taxtotal(self) -> None:
        # ['TaxTotal'] = ('cac', TaxTotal(), 'Seçimli (0...n)', 'taxtotal')
        taxtotals_: list = self.root.findall('./' + self._cac_ns + 'TaxTotal')
        if len(taxtotals_) != 0:
            doc_append = self._product.append("taxtotal", {})
            for taxtotal_ in taxtotals_:
                tmp = TRUBLTaxTotal().process_element(taxtotal_, self._cbc_ns, self._cac_ns)
                if tmp is not None:
                    doc_append.taxtotal = tmp.name

    def build_withholdingtaxtotal(self) -> None:
        pass

    def build_legalmonetarytotal(self) -> None:
        # ['LegalMonetaryTotal'] = ('cac', MonetaryTotal(), 'Zorunlu (1)', 'legalmonetarytotal')
        legalmonetarytotal_: Element = required_element(self.root, self._cac_ns, 'LegalMonetaryTotal')
        tmp = TRUBLLegalMonetaryTotal().process_elementasdict(legalmonetarytotal_, self._cbc_ns, self._cac_ns)
        # ['LineExtensionAmount'] = ('cbc', 'lineextensionamount', 'Zorunlu(1)')
        self._product.lineextensionamount = tmp['lineextensionamount']
        self._product.lineextensionamountcurrencyid = tmp['lineextensionamountcurrencyid']
        # ['TaxExclusiveAmount'] = ('cbc', 'taxexclusiveamount', 'Zorunlu(1)')
        self._product.taxexclusiveamount = tmp['taxexclusiveamount']
        self._product.taxexclusiveamountcurrencyid = tmp['taxexclusiveamountcurrencyid']
        # ['TaxInclusiveAmount'] = ('cbc', 'taxinclusiveamount', 'Zorunlu(1)')
        self._product.taxinclusiveamount = tmp['taxinclusiveamount']
        self._product.taxinclusiveamountcurrencyid = tmp['taxinclusiveamountcurrencyid']
        # ['PayableAmount'] = ('cbc', 'payableamount', 'Zorunlu(1)')
        self._product.payableamount = tmp['payableamount']
        self._product.payableamountcurrencyid = tmp['payableamountcurrencyid']
        # ['AllowanceTotalAmount'] = ('cbc', 'allowancetotalamount', 'Seçimli (0...1)')
        try:
            self._product.allowancetotalamount = tmp['allowancetotalamount']
            self._product.allowancetotalamountcurrencyid = tmp['allowancetotalamountcurrencyid']
        except KeyError:
            pass
        # ['ChargeTotalAmount'] = ('cbc', 'chargetotalamount', 'Seçimli (0...1)')
        try:
            self._product.chargetotalamount = tmp['chargetotalamount']
            self._product.chargetotalamountcurrencyid = tmp['chargetotalamountcurrencyid']
        except KeyError:
            pass
        # ['PayableRoundingAmount'] = ('cbc', 'payableroundingamount', 'Seçimli (0...1)')
        try:
            self._product.payableroundingamount = tmp['payableroundingamount']
            self._product.payableroundingamountcurrencyid = tmp['payableroundingamountcurrencyid']
        except KeyError:
            pass
        # ['PrepaidAmount'] = ('cbc', 'prepaidamount', 'Seçimli (0...1)')
        try:
            self._product.prepaidamount = tmp['prepaidamount']
            self._product.prepaidamountcurrencyid = tmp['prepaidamountcurrencyid']
        except KeyError:
            pass

    def build_prepaidpayment(self) -> None:
        pass

    def build_invoiceline(self) -> None:
        pass

    def build_despatchline(self) -> None:
        pass

    def build_receiptline(self) -> None:
        pass

    def build_creditnoteline(self) -> None:
        # ['CreditNoteLine'] = ('cac', CreditNoteLine(), 'Zorunlu (1...n)', 'creditnotelines')
        from trebelge.TRUBLCommonElementsStrategy.TRUBLCreditNoteLine import TRUBLCreditNoteLine
        from trebelge.TRUBLCommonElementsStrategy.TRUBLValues import records

        found = records(TRUBLCreditNoteLine, self.root, self._cbc_ns, self._cac_ns, 'CreditNoteLine')
        if found:
            TRUBLCommonElement._set_links(self._product, "creditnotelines", found)

    def build_senderparty(self) -> None:
        pass

    def build_receiverparty(self) -> None:
        pass

    def build_documentresponse(self) -> None:
        pass

    def build_shipment(self) -> None:
        pass

    def build_originatorcustomerparty(self) -> None:
        pass

    def build_deliverycustomerparty(self) -> None:
        pass

    def build_despatchsupplierparty(self) -> None:
        pass

    def get_document(self) -> None:
        self.read_party_contacts()
        if not self.rebuild:
            self._product.save()
