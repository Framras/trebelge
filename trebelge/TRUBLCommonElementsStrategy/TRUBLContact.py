from xml.etree.ElementTree import Element

import frappe
from frappe.model.document import Document
from trebelge.TRUBLCommonElementsStrategy.TRUBLCommonElement import TRUBLCommonElement
from trebelge.TRUBLCommonElementsStrategy.TRUBLCommunication import TRUBLCommunication


class TRUBLContact(TRUBLCommonElement):
    _frappeDoctype: str = 'UBL TR Contact'

    def process_element(self, element: Element, cbcnamespace: str, cacnamespace: str) -> Document:
        frappedoc: dict = {}
        # ['ID'] = ('cbc', 'id', 'Seçimli (0...1)')
        # ['Telephone'] = ('cbc', 'telephone', 'Seçimli (0...1)')
        # ['Telefax'] = ('cbc', 'telefax', 'Seçimli (0...1)')
        # ['ElectronicMail'] = ('cbc', 'electronicmail', 'Seçimli (0...1)')
        # ['Note'] = ('cbc', 'note', 'Seçimli (0...1)')
        cbcsecimli01: list = ['ID', 'Telephone', 'Telefax', 'ElectronicMail', 'Note']
        for elementtag_ in cbcsecimli01:
            field_: Element = element.find('./' + cbcnamespace + elementtag_)
            if field_ is not None:
                if field_.text is not None:
                    if field_.text.strip() != '':
                        frappedoc[elementtag_.lower()] = field_.text.strip()
        # ['Name'] = ('cbc', 'name', 'Seçimli (0...1)')
        name_: Element = element.find('./' + cbcnamespace + 'Name')
        if name_ is not None:
            if name_.text is not None:
                if name_.text.strip() != '':
                    frappedoc['contactname'] = name_.text.strip()
        # ['OtherCommunication'] = ('cac', 'Communication', 'Seçimli(0..n)')
        communications = list()
        othercommunications_: list = element.findall('./' + cacnamespace + 'OtherCommunication')
        if len(othercommunications_) != 0:
            for othercommunication in othercommunications_:
                tmp = TRUBLCommunication().process_element(othercommunication, cbcnamespace, cacnamespace)
                if tmp is not None:
                    communications.append(tmp)
        if not frappedoc and not communications:
            return None
        return self._matching_contact(frappedoc, [communication.name for communication in communications])

    def _matching_contact(self, frappedoc: dict, communications: list[str]) -> Document:
        """An existing contact with the same fields and communications, else a new one."""
        filters = [[self._frappeDoctype, field, "=", value] for field, value in frappedoc.items()]
        if communications:
            filters.append(["UBL TR Communications", "othercommunication", "=", communications[0]])
        for name in frappe.get_all(self._frappeDoctype, filters=filters, pluck="name", distinct=True):
            doc = frappe.get_doc(self._frappeDoctype, name)
            if sorted(row.othercommunication for row in doc.othercommunication) == sorted(communications):
                return doc
        document = frappe.get_doc({"doctype": self._frappeDoctype, **frappedoc})
        self._set_links(document, "othercommunication", communications)
        return self._insert(document)

    def process_elementasdict(self, element: Element, cbcnamespace: str, cacnamespace: str) -> dict:
        pass
