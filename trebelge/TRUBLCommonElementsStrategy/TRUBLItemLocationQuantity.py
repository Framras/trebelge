from xml.etree.ElementTree import Element

import frappe
from frappe.model.document import Document
from trebelge.TRUBLCommonElementsStrategy.TRUBLCommonElement import TRUBLCommonElement
from trebelge.TRUBLCommonElementsStrategy.TRUBLValues import amount, flag, quantity, records, text, texts


class TRUBLItemLocationQuantity(TRUBLCommonElement):
    """cac:ItemLocationQuantity (OriginalItemLocationQuantity of a PricingReference), kept whole."""
    _frappeDoctype: str = 'UBL TR ItemLocationQuantity'

    def process_element(self, element: Element, cbcnamespace: str, cacnamespace: str) -> Document:
        from trebelge.TRUBLCommonElementsStrategy.TRUBLAddress import TRUBLAddress
        from trebelge.TRUBLCommonElementsStrategy.TRUBLAllowanceCharge import TRUBLAllowanceCharge
        from trebelge.TRUBLCommonElementsStrategy.TRUBLLineReference import TRUBLLineReference
        from trebelge.TRUBLCommonElementsStrategy.TRUBLPackage import TRUBLPackage
        from trebelge.TRUBLCommonElementsStrategy.TRUBLTaxCategory import TRUBLTaxCategory

        cbc, cac = cbcnamespace, cacnamespace
        values: dict = {'doctype': self._frappeDoctype}
        for tag, field in (('LeadTimeMeasure', 'leadtimemeasure'), ('MinimumQuantity', 'minimumquantity'),
                           ('MaximumQuantity', 'maximumquantity')):
            quantity(values, element, cbc, tag, field)
        if flag(element, cbc, 'HazardousRiskIndicator') is not None:
            values['hazardousriskindicator'] = flag(element, cbc, 'HazardousRiskIndicator')
        price = element.find('./' + cac + 'Price')
        if price is not None:
            amount(values, price, cbc, 'PriceAmount', 'priceamount')
        package = element.find('./' + cac + 'Package')
        if package is not None:
            tmp = TRUBLPackage().process_element(package, cbc, cac)
            if tmp is not None:
                values['package'] = tmp.name
        dependent = element.find('./' + cac + 'DependentPriceReference')
        if dependent is not None:
            if text(dependent, cbc, 'Percent'):
                values['dependentpercent'] = text(dependent, cbc, 'Percent')
            for tag, field, strategy in (('LocationAddress', 'dependentlocationaddress', TRUBLAddress),
                                         ('DependentLineReference', 'dependentlinereference', TRUBLLineReference)):
                part = dependent.find('./' + cac + tag)
                tmp = strategy().process_element(part, cbc, cac) if part is not None else None
                if tmp is not None:
                    values[field] = tmp.name
        values['tradingrestrictions'] = [{'note': value} for value in texts(element, cbc, 'TradingRestrictions')]
        units = []
        for unit in element.findall('./' + cac + 'DeliveryUnit'):
            row: dict = {}
            quantity(row, unit, cbc, 'BatchQuantity', 'batchquantity')
            quantity(row, unit, cbc, 'ConsumerUnitQuantity', 'consumerunitquantity')
            if flag(unit, cbc, 'HazardousRiskIndicator') is not None:
                row['hazardousriskindicator'] = flag(unit, cbc, 'HazardousRiskIndicator')
            units.append(row)
        values['deliveryunit'] = units
        values['applicabletaxcategory'] = [
            TRUBLTaxCategory().process_elementasdict(category, cbc, cac)
            for category in element.findall('./' + cac + 'ApplicableTaxCategory')
        ]
        territories = records(TRUBLAddress, element, cbc, cac, 'ApplicableTerritoryAddress')
        allowances = records(TRUBLAllowanceCharge, element, cbc, cac, 'AllowanceCharge')
        if len(values) == 1 and not any((values['tradingrestrictions'], units, values['applicabletaxcategory'],
                                         territories, allowances)):
            return None
        document = frappe.get_doc(values)
        self._set_links(document, 'applicableterritoryaddress', territories)
        self._set_links(document, 'allowancecharge', allowances)
        return self._insert(document)

    def process_elementasdict(self, element: Element, cbcnamespace: str, cacnamespace: str) -> dict:
        pass
