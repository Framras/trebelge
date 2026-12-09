from xml.etree.ElementTree import Element

import frappe
from frappe.model.document import Document
from trebelge.TRUBLCommonElementsStrategy.TRUBLCommonElement import TRUBLCommonElement
from trebelge.TRUBLCommonElementsStrategy.TRUBLValues import amount, flag, quantity, records, text, texts

PERIOD_FIELDS = ('startdate', 'starttime', 'enddate', 'endtime', 'durationmeasure', 'durationmeasure_unitcode',
                 'description')


class TRUBLCreditNoteLine(TRUBLCommonElement):
    """cac:CreditNoteLine, every element of UBL-TR CreditNoteLineType kept as written. Only stored: a
    CreditNote is not turned into an ERPNext document here, so reading it never waits on a mapping."""
    _frappeDoctype: str = 'UBL TR CreditNoteLine'

    def process_element(self, element: Element, cbcnamespace: str, cacnamespace: str) -> Document:
        from trebelge.TRUBLCommonElementsStrategy.TRUBLAllowanceCharge import TRUBLAllowanceCharge
        from trebelge.TRUBLCommonElementsStrategy.TRUBLBillingReference import TRUBLBillingReference
        from trebelge.TRUBLCommonElementsStrategy.TRUBLDelivery import TRUBLDelivery
        from trebelge.TRUBLCommonElementsStrategy.TRUBLDeliveryTerms import TRUBLDeliveryTerms
        from trebelge.TRUBLCommonElementsStrategy.TRUBLDocumentReference import TRUBLDocumentReference
        from trebelge.TRUBLCommonElementsStrategy.TRUBLItem import TRUBLItem
        from trebelge.TRUBLCommonElementsStrategy.TRUBLLineReference import TRUBLLineReference
        from trebelge.TRUBLCommonElementsStrategy.TRUBLOrderLineReference import TRUBLOrderLineReference
        from trebelge.TRUBLCommonElementsStrategy.TRUBLParty import TRUBLParty
        from trebelge.TRUBLCommonElementsStrategy.TRUBLPaymentTerms import TRUBLPaymentTerms
        from trebelge.TRUBLCommonElementsStrategy.TRUBLPeriod import TRUBLPeriod
        from trebelge.TRUBLCommonElementsStrategy.TRUBLPricingReference import TRUBLPricingReference
        from trebelge.TRUBLCommonElementsStrategy.TRUBLResponse import TRUBLResponse
        from trebelge.TRUBLCommonElementsStrategy.TRUBLTaxTotal import TRUBLTaxTotal

        cbc, cac = cbcnamespace, cacnamespace
        values: dict = {'doctype': self._frappeDoctype}
        for tag, field in (('ID', 'id'), ('UUID', 'uuid'), ('TaxPointDate', 'taxpointdate'),
                           ('AccountingCostCode', 'accountingcostcode'), ('AccountingCost', 'accountingcost'),
                           ('PaymentPurposeCode', 'paymentpurposecode')):
            if text(element, cbc, tag):
                values[field] = text(element, cbc, tag)
        if flag(element, cbc, 'FreeOfChargeIndicator') is not None:
            values['freeofchargeindicator'] = flag(element, cbc, 'FreeOfChargeIndicator')
        quantity(values, element, cbc, 'CreditedQuantity', 'creditedquantity')
        amount(values, element, cbc, 'LineExtensionAmount', 'lineextensionamount')
        price = element.find('./' + cac + 'Price')
        if price is not None:
            amount(values, price, cbc, 'PriceAmount', 'priceamount')
        extension = element.find('./' + cac + 'ItemPriceExtension')
        if extension is not None:
            amount(values, extension, cbc, 'Amount', 'itempriceextensionamount')
        for tag, field, strategy in (('Item', 'item', TRUBLItem), ('PricingReference', 'pricingreference', TRUBLPricingReference),
                                     ('OriginatorParty', 'originatorparty', TRUBLParty)):
            part = element.find('./' + cac + tag)
            tmp = strategy().process_element(part, cbc, cac) if part is not None else None
            if tmp is not None:
                values[field] = tmp.name
        values['note'] = [{'note': value} for value in texts(element, cbc, 'Note')]
        periods = []
        for period in element.findall('./' + cac + 'InvoicePeriod'):
            row = TRUBLPeriod().process_elementasdict(period, cbc, cac) or {}
            periods.append({key: row[key] for key in PERIOD_FIELDS if row.get(key) is not None})
        values['invoiceperiod'] = periods
        document = self._insert(frappe.get_doc(values))
        links = {
            'orderlinereference': records(TRUBLOrderLineReference, element, cbc, cac, 'OrderLineReference'),
            'discrepancyresponse': records(TRUBLResponse, element, cbc, cac, 'DiscrepancyResponse'),
            'despatchlinereference': records(TRUBLLineReference, element, cbc, cac, 'DespatchLineReference'),
            'receiptlinereference': records(TRUBLLineReference, element, cbc, cac, 'ReceiptLineReference'),
            'billingreference': records(TRUBLBillingReference, element, cbc, cac, 'BillingReference'),
            'documentreference': records(TRUBLDocumentReference, element, cbc, cac, 'DocumentReference'),
            'delivery': records(TRUBLDelivery, element, cbc, cac, 'Delivery'),
            'paymentterms': records(TRUBLPaymentTerms, element, cbc, cac, 'PaymentTerms'),
            'taxtotal': records(TRUBLTaxTotal, element, cbc, cac, 'TaxTotal'),
            'allowancecharge': records(TRUBLAllowanceCharge, element, cbc, cac, 'AllowanceCharge'),
            'deliveryterms': records(TRUBLDeliveryTerms, element, cbc, cac, 'DeliveryTerms'),
            'subcreditnoteline': records(TRUBLCreditNoteLine, element, cbc, cac, 'SubCreditNoteLine'),
            'itempriceextensiontaxtotal': records(TRUBLTaxTotal, extension, cbc, cac, 'TaxTotal') if extension is not None else [],
        }
        if any(links.values()):
            for fieldname, found in links.items():
                if found:
                    self._set_links(document, fieldname, found)
            document.save()
        return document

    def process_elementasdict(self, element: Element, cbcnamespace: str, cacnamespace: str) -> dict:
        pass
