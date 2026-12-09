from xml.etree.ElementTree import Element

import frappe
from frappe.model.document import Document
from trebelge.TRUBLCommonElementsStrategy.TRUBLCommonElement import TRUBLCommonElement
from trebelge.TRUBLCommonElementsStrategy.TRUBLItemLocationQuantity import TRUBLItemLocationQuantity
from trebelge.TRUBLCommonElementsStrategy.TRUBLValues import amount


class TRUBLPricingReference(TRUBLCommonElement):
    """cac:PricingReference: the original quantity and price, and alternative condition prices."""
    _frappeDoctype: str = 'UBL TR PricingReference'

    def process_element(self, element: Element, cbcnamespace: str, cacnamespace: str) -> Document:
        values: dict = {'doctype': self._frappeDoctype}
        original = element.find('./' + cacnamespace + 'OriginalItemLocationQuantity')
        if original is not None:
            tmp = TRUBLItemLocationQuantity().process_element(original, cbcnamespace, cacnamespace)
            if tmp is not None:
                values['originalitemlocationquantity'] = tmp.name
        prices = []
        for price in element.findall('./' + cacnamespace + 'AlternativeConditionPrice'):
            row: dict = {}
            amount(row, price, cbcnamespace, 'PriceAmount', 'priceamount')
            if row:
                prices.append(row)
        values['alternativeconditionprice'] = prices
        if 'originalitemlocationquantity' not in values and not prices:
            return None
        return self._insert(frappe.get_doc(values))

    def process_elementasdict(self, element: Element, cbcnamespace: str, cacnamespace: str) -> dict:
        pass
