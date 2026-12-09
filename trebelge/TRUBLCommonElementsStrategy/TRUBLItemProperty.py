from xml.etree.ElementTree import Element

import frappe
from frappe.model.document import Document
from trebelge.TRUBLCommonElementsStrategy.TRUBLCommonElement import TRUBLCommonElement
from trebelge.TRUBLCommonElementsStrategy.TRUBLDimension import TRUBLDimension
from trebelge.TRUBLCommonElementsStrategy.TRUBLPeriod import TRUBLPeriod

PERIOD_FIELDS = ('startdate', 'starttime', 'enddate', 'endtime', 'durationmeasure', 'durationmeasure_unitcode',
                 'description')


class TRUBLItemProperty(TRUBLCommonElement):
    """cac:AdditionalItemProperty (UBL-TR ItemPropertyType), kept whole: one record per property as
    written, with its repeated values, groups, usability period, range and range dimension."""
    _frappeDoctype: str = 'UBL TR ItemProperty'

    def process_element(self, element: Element, cbcnamespace: str, cacnamespace: str) -> Document:
        def text(parent: Element, tag: str) -> str:
            return (parent.findtext('./' + cbcnamespace + tag) or '').strip()

        frappedoc: dict = {}
        for tag, field in (('ID', 'id'), ('Name', 'propertyname'), ('NameCode', 'namecode'),
                           ('TestMethod', 'testmethod'), ('Value', 'value'), ('ImportanceCode', 'importancecode')):
            if text(element, tag):
                frappedoc[field] = text(element, tag)
        quantity: Element = element.find('./' + cbcnamespace + 'ValueQuantity')
        if quantity is not None and (quantity.text or '').strip():
            frappedoc['valuequantity'] = quantity.text.strip()
            frappedoc['valuequantityunitcode'] = quantity.attrib.get('unitCode')
        period: Element = element.find('./' + cacnamespace + 'UsabilityPeriod')
        if period is not None:
            values = TRUBLPeriod().process_elementasdict(period, cbcnamespace, cacnamespace) or {}
            frappedoc.update({key: values[key] for key in PERIOD_FIELDS if values.get(key) is not None})
        dimension: Element = element.find('./' + cacnamespace + 'RangeDimension')
        if dimension is not None:
            tmp = TRUBLDimension().process_element(dimension, cbcnamespace, cacnamespace)
            if tmp is not None:
                frappedoc['rangedimension'] = tmp.name
        valuerange: Element = element.find('./' + cacnamespace + 'ItemPropertyRange')
        if valuerange is not None:
            for tag, field in (('MinimumValue', 'minimumvalue'), ('MaximumValue', 'maximumvalue')):
                if text(valuerange, tag):
                    frappedoc[field] = text(valuerange, tag)
        qualifiers = [t.text.strip() for t in element.findall('./' + cbcnamespace + 'ValueQualifier') if (t.text or '').strip()]
        listvalues = [t.text.strip() for t in element.findall('./' + cbcnamespace + 'ListValue') if (t.text or '').strip()]
        groups = [
            {'id': text(group, 'ID'), 'groupname': text(group, 'Name'), 'importancecode': text(group, 'ImportanceCode')}
            for group in element.findall('./' + cacnamespace + 'ItemPropertyGroup')
        ]
        if not (frappedoc or qualifiers or listvalues or groups):
            return None
        frappedoc['doctype'] = self._frappeDoctype
        frappedoc['valuequalifier'] = [{'note': value} for value in qualifiers]
        frappedoc['listvalue'] = [{'note': value} for value in listvalues]
        frappedoc['itempropertygroup'] = groups
        # Child tables cannot be matched by a lookup: each property is its own record.
        return self._insert(frappe.get_doc(frappedoc))

    def process_elementasdict(self, element: Element, cbcnamespace: str, cacnamespace: str) -> dict:
        pass
