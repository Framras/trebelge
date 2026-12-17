from xml.etree.ElementTree import Element

import frappe
from frappe.model.document import Document
from trebelge.TRUBLCommonElementsStrategy.TRUBLCommonElement import TRUBLCommonElement, required_text
from trebelge.TRUBLCommonElementsStrategy.TRUBLFinancialAccount import TRUBLFinancialAccount


class TRUBLPaymentMeans(TRUBLCommonElement):
    _frappeDoctype: str = 'UBL TR PaymentMeans'

    def process_element(self, element: Element, cbcnamespace: str, cacnamespace: str) -> Document:
        # ['PaymentMeansCode'] = ('cbc', '', 'Zorunlu(1)')
        paymentmeanscode = required_text(element, cbcnamespace, 'PaymentMeansCode')
        if paymentmeanscode is None:
            return None
        paymentmeanscode = paymentmeanscode.strip()
        from trebelge.codelists import is_known, warn_on_read
        warn_on_read("PaymentMeansCode", paymentmeanscode)
        frappedoc: dict = dict(paymentmeanscode=paymentmeanscode)
        # ['PaymentDueDate'] = ('cbc', '', 'Seçimli (0...1)')
        # ['PaymentChannelCode'] = ('cbc', '', 'Seçimli (0...1)')
        # ['InstructionNote'] = ('cbc', '', 'Seçimli (0...1)')
        cbcsecimli01: list = ['PaymentDueDate', 'PaymentChannelCode', 'InstructionNote']
        for elementtag_ in cbcsecimli01:
            field_: Element = element.find('./' + cbcnamespace + elementtag_)
            if field_ is not None:
                if field_.text is not None:
                    frappedoc[elementtag_.lower()] = field_.text
        # ['PaymentID'] = ('cbc', 'paymentid', 'Seçimli (0...n)')
        paymentids: list = []
        for paymentid_ in element.findall('./' + cbcnamespace + 'PaymentID'):
            if paymentid_.text is not None and paymentid_.text.strip() != '':
                paymentids.append(paymentid_.text.strip())
        if paymentids:
            frappedoc['paymentid'] = "\n".join(paymentids)
        # ['PayerFinancialAccount'] = ('cac', 'FinancialAccount', 'Seçimli (0...1)')
        payerfinancialaccount_ = element.find('./' + cacnamespace + 'PayerFinancialAccount')
        if payerfinancialaccount_ is not None:
            tmp = TRUBLFinancialAccount().process_element(payerfinancialaccount_, cbcnamespace, cacnamespace)
            if tmp is not None:
                frappedoc['payerfinancialaccount'] = tmp.name
        # ['PayeeFinancialAccount'] = ('cac', 'FinancialAccount', 'Seçimli (0...1)')
        payeefinancialaccount_ = element.find('./' + cacnamespace + 'PayeeFinancialAccount')
        if payeefinancialaccount_ is not None:
            tmp = TRUBLFinancialAccount().process_element(payeefinancialaccount_, cbcnamespace, cacnamespace)
            if tmp is not None:
                frappedoc['payeefinancialaccount'] = tmp.name

        if not is_known("PaymentMeansCode", paymentmeanscode):
            document = frappe.get_doc({"doctype": self._frappeDoctype, **frappedoc})
            document.flags.ignore_links = True
            return document.insert()
        return self._get_frappedoc(self._frappeDoctype, frappedoc)

    def process_elementasdict(self, element: Element, cbcnamespace: str, cacnamespace: str) -> dict:
        pass
