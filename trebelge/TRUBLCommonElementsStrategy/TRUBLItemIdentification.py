from xml.etree.ElementTree import Element

from frappe.model.document import Document
from trebelge.TRUBLCommonElementsStrategy.TRUBLCommonElement import TRUBLCommonElement


class TRUBLItemIdentification(TRUBLCommonElement):
    _frappeDoctype: str = 'UBL TR ItemIdentification'

    def process_element(self, element: Element, cbcnamespace: str, cacnamespace: str) -> Document:
        # ['ID'] = ('cbc', 'id', 'Zorunlu(1)'), its schemeID ('idschemeid'): KUNYENO, TELEFON, ...
        id_: Element = element.find('./' + cbcnamespace + 'ID')
        if id_ is not None:
            element_ = id_.text
            if element_ is not None and element_.strip() != '':
                values = {'id': element_.strip()}
                scheme = (id_.get('schemeID') or '').strip()
                if scheme:
                    values['idschemeid'] = scheme
                return self._get_frappedoc(self._frappeDoctype, values)

        return None

    def process_elementasdict(self, element: Element, cbcnamespace: str, cacnamespace: str) -> dict:
        pass
