from xml.etree.ElementTree import Element

from frappe.model.document import Document
from trebelge.TRUBLCommonElementsStrategy.TRUBLCommonElement import TRUBLCommonElement, clock_time
from trebelge.TRUBLCommonElementsStrategy.TRUBLItemProperty import TRUBLItemProperty


class TRUBLItemInstance(TRUBLCommonElement):
    _frappeDoctype: str = 'UBL TR ItemInstance'

    def process_element(self, element: Element, cbcnamespace: str, cacnamespace: str) -> Document:
        frappedoc: dict = {}
        # ['ProductTraceID'] = ('cbc', '', 'Seçimli (0...1)')
        # ['ManufactureDate'] = ('cbc', '', 'Seçimli (0...1)')
        # ['ManufactureTime'] = ('cbc', '', 'Seçimli (0...1)')
        # ['BestBeforeDate'] = ('cbc', '', 'Seçimli (0...1)')
        # ['RegistrationID'] = ('cbc', '', 'Seçimli (0...1)')
        # ['SerialID'] = ('cbc', '', 'Seçimli (0...1)')
        FIELDS = {'ManufactureDate': 'manufactureddate'}
        cbcsecimli01: list = ['ProductTraceID', 'ManufactureDate', 'BestBeforeDate', 'RegistrationID', 'SerialID']
        for elementtag_ in cbcsecimli01:
            field_: Element = element.find('./' + cbcnamespace + elementtag_)
            if field_ is not None:
                if field_.text is not None:
                    # The field keeps its older name: ManufactureDate -> manufactureddate.
                    frappedoc[FIELDS.get(elementtag_, elementtag_.lower())] = field_.text
        manufacturedtime_: Element = element.find('./' + cbcnamespace + 'ManufactureTime')
        if manufacturedtime_ is not None:
            try:
                frappedoc['manufacturedtime'] = clock_time(manufacturedtime_.text)
            except ValueError:
                pass
        # ['AdditionalItemProperty'] = ('cac', 'ItemProperty', 'Seçimli (0...n)'): see _properties.
        # ['LotIdentification'] = ('cac', 'LotIdentification', 'Seçimli (0...1)'): the sender's lot
        # (LotNumberID) and its expiry date (ExpiryDate), as trebelge writes them on outgoing lines.
        lot: Element = element.find('./' + cacnamespace + 'LotIdentification')
        if lot is not None:
            for tag, field in (('LotNumberID', 'lotidentification'), ('ExpiryDate', 'lotexpirydate')):
                value = lot.findtext('./' + cbcnamespace + tag)
                if value is not None and value.strip():
                    frappedoc[field] = value.strip()
        properties = self._properties(element, cbcnamespace, cacnamespace)
        lotproperties = self._properties(lot, cbcnamespace, cacnamespace) if lot is not None else []
        if frappedoc == {} and not properties and not lotproperties:
            return None
        if not properties and not lotproperties:
            return self._get_frappedoc(self._frappeDoctype, frappedoc)
        document: Document = self._get_frappedoc(self._frappeDoctype, frappedoc, False)
        self._set_links(document, "additionalitemproperties", properties)
        self._set_links(document, "lotadditionalitemproperties", lotproperties)
        document.save()
        return document

    @staticmethod
    def _properties(element: Element, cbcnamespace: str, cacnamespace: str) -> list:
        """The cac:AdditionalItemProperty records directly under an element."""
        found = [TRUBLItemProperty().process_element(property_, cbcnamespace, cacnamespace)
                 for property_ in element.findall('./' + cacnamespace + 'AdditionalItemProperty')]
        return [property_ for property_ in found if property_ is not None]

    def process_elementasdict(self, element: Element, cbcnamespace: str, cacnamespace: str) -> dict:
        pass
