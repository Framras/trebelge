from xml.etree.ElementTree import Element

import frappe
from frappe.model.document import Document
from trebelge.TRUBLCommonElementsStrategy.TRUBLAllowanceCharge import TRUBLAllowanceCharge
from trebelge.TRUBLCommonElementsStrategy.TRUBLCommonElement import TRUBLCommonElement, required_element
from trebelge.TRUBLCommonElementsStrategy.TRUBLItem import TRUBLItem
from trebelge.TRUBLCommonElementsStrategy.TRUBLLineReference import TRUBLLineReference
from trebelge.TRUBLCommonElementsStrategy.TRUBLOrderLineReference import TRUBLOrderLineReference
from trebelge.TRUBLCommonElementsStrategy.TRUBLTaxSubtotal import TRUBLTaxSubtotal
from trebelge.TRUBLCommonElementsStrategy.TRUBLTaxTotal import TRUBLTaxTotal


class TRUBLInvoiceLine(TRUBLCommonElement):
    _frappeDoctype: str = 'UBL TR InvoiceLine'

    def process_element(self, element: Element, cbcnamespace: str, cacnamespace: str) -> Document:
        from trebelge.TRUBLCommonElementsStrategy.TRUBLDelivery import TRUBLDelivery
        frappedoc: dict = {}
        # ['ID'] = ('cbc', '', 'Zorunlu(1)')
        # Kalem sıra numarası girilir.
        id_: Element = element.find('./' + cbcnamespace + 'ID')
        if id_ is not None:
            if id_.text is not None:
                frappedoc['id'] = id_.text.strip()
        # ['InvoicedQuantity'] = ('cbc', '', 'Zorunlu (1)')
        # Mal/hizmet miktarı birimi ile birlikte girilir.
        invoicedquantity: Element = element.find('./' + cbcnamespace + 'InvoicedQuantity')
        if invoicedquantity is not None:
            if invoicedquantity.text is not None:
                frappedoc['invoicedquantity'] = invoicedquantity.text.strip()
                unitcode = invoicedquantity.attrib.get('unitCode')
                if unitcode is not None:
                    frappedoc['invoicedquantityunitcode'] = unitcode.strip()
                    from trebelge.codelists import warn_on_read
                    warn_on_read("UnitCode", unitcode.strip())
        # ['LineExtensionAmount'] = ('cbc', '', 'Zorunlu (1)')
        # Mal/hizmet miktarı ile Mal/hizmet birim fiyatının çarpımı ile bulunan tutardır (varsa iskonto
        # düşülür).
        lineextensionamount: Element = element.find('./' + cbcnamespace + 'LineExtensionAmount')
        if lineextensionamount is not None:
            if lineextensionamount.text is not None:
                frappedoc['lineextensionamount'] = lineextensionamount.text.strip()
                frappedoc['lineextensionamountcurrencyid'] = lineextensionamount.attrib.get('currencyID').strip()
        # ['Note'] = ('cbc', 'note', 'Seçimli (0...1)')
        note_ = element.find('./' + cbcnamespace + 'Note')
        if note_ is not None:
            if note_.text is not None:
                frappedoc['note'] = note_.text.strip()
        # ['FreeOfChargeIndicator'] = ('cbc', 'freeofchargeindicator', 'Seçimli (0...1)')
        freeofcharge_: Element = element.find('./' + cbcnamespace + 'FreeOfChargeIndicator')
        if freeofcharge_ is not None and freeofcharge_.text is not None:
            frappedoc['freeofchargeindicator'] = 1 if freeofcharge_.text.strip().lower() in ('true', '1') else 0
        # ['Item'] = ('cac', 'Item', 'Zorunlu (1)')
        # Mal/hizmet hakkında bilgiler buraya girilir.
        item_: Element = required_element(element, cacnamespace, 'Item')
        tmp = TRUBLItem().process_element(item_, cbcnamespace, cacnamespace)
        if tmp is not None:
            frappedoc['item'] = tmp.name
        # ['Price'] = ('cac', 'Price', 'Zorunlu (1)')
        # Mal/hizmet birim fiyatı hakkında bilgiler buraya girilir.
        price_: Element = element.find('./' + cacnamespace + 'Price')
        if price_ is None:
            price_ = Element('Price')  # no price given: nothing to read below
        # ['PriceAmount'] = ('cbc', '', 'Zorunlu(1)')
        priceamount: Element = price_.find('./' + cbcnamespace + 'PriceAmount')
        if priceamount is not None:
            if priceamount.text is not None:
                frappedoc['priceamount'] = priceamount.text.strip()
                frappedoc['priceamountcurrencyid'] = priceamount.attrib.get('currencyID').strip()
        # ['BaseQuantity'] = ('cbc', 'basequantity', 'Seçimli (0...1)')
        # Fiyatın uygulandığı miktar ve birimi. Satır miktarından ayrıdır.
        basequantity: Element = price_.find('./' + cbcnamespace + 'BaseQuantity')
        if basequantity is not None and basequantity.text is not None:
            frappedoc['basequantity'] = basequantity.text.strip()
            baseunit = basequantity.attrib.get('unitCode')
            if baseunit is not None:
                frappedoc['basequantityunitcode'] = baseunit.strip()
                from trebelge.codelists import warn_on_read
                warn_on_read("UnitCode", baseunit.strip())
        document: Document = self._insert_invoiceline(frappedoc)
        # ['Price/AllowanceCharge'] = ('cac', 'AllowanceCharge', 'Seçimli (0...n)')
        # Birim fiyat altındaki iskonto/artırım. Satır AllowanceCharge döngüsünden ayrı tutulur.
        priceallowances: list = price_.findall('./' + cacnamespace + 'AllowanceCharge')
        if len(priceallowances) != 0:
            for priceallowance_ in priceallowances:
                tmp = TRUBLAllowanceCharge().process_element(priceallowance_, cbcnamespace, cacnamespace)
                if tmp is not None:
                    doc_append = document.append("priceallowancecharge", {})
                    doc_append.allowancecharge = tmp.name
                    document.save()
        # ['TaxTotal'] = ('cac', 'TaxTotal', 'Seçimli (0...1)')
        taxtotal_: Element = element.find('./' + cacnamespace + 'TaxTotal')
        if taxtotal_ is not None:
            # ['TaxAmount'] = ('cbc', 'taxamount', 'Zorunlu(1)')
            taxamount_: Element = taxtotal_.find('./' + cbcnamespace + 'TaxAmount')
            if taxamount_ is not None:
                if taxamount_.text != '':
                    document.taxamount = taxamount_.text.strip()
                    document.taxamountcurrencyid = taxamount_.attrib.get('currencyID')
                    document.save()
            # ['TaxSubtotal'] = ('cac', 'taxsubtotals', 'Zorunlu(1..n)', 'taxsubtotal')
            taxsubtotals = list()
            for taxsubtotal_ in taxtotal_.findall('./' + cacnamespace + 'TaxSubtotal'):
                tmp = TRUBLTaxSubtotal().process_element(taxsubtotal_, cbcnamespace, cacnamespace)
                if tmp is not None:
                    taxsubtotals.append(tmp)
            if len(taxsubtotals) != 0:
                self._set_links(document, "taxsubtotals", taxsubtotals)
                document.save()
        # ['OrderLineReference'] = ('cac', 'OrderLineReference', 'Seçimli (0...n)')
        tagelements_: list = element.findall('./' + cacnamespace + 'OrderLineReference')
        if len(tagelements_) != 0:
            for tagelement_ in tagelements_:
                tmp = TRUBLOrderLineReference().process_element(tagelement_, cbcnamespace, cacnamespace)
                doc_append = document.append("orderlinereference", {})
                if tmp is not None:
                    doc_append.orderlinereference = tmp.name
                    document.save()
        # ['DespatchLineReference'] = ('cac', 'LineReference', 'Seçimli (0...n)')
        tagelements_: list = element.findall('./' + cacnamespace + 'DespatchLineReference')
        if len(tagelements_) != 0:
            for tagelement_ in tagelements_:
                tmp = TRUBLLineReference().process_element(tagelement_, cbcnamespace, cacnamespace)
                doc_append = document.append("despatchlinereference", {})
                if tmp is not None:
                    doc_append.linereference = tmp.name
                    document.save()
        # ['ReceiptLineReference'] = ('cac', 'LineReference', 'Seçimli (0...n)')
        tagelements_: list = element.findall('./' + cacnamespace + 'ReceiptLineReference')
        if len(tagelements_) != 0:
            for tagelement_ in tagelements_:
                tmp = TRUBLLineReference().process_element(tagelement_, cbcnamespace, cacnamespace)
                doc_append = document.append("receiptlinereference", {})
                if tmp is not None:
                    doc_append.linereference = tmp.name
                    document.save()
        # ['Delivery'] = ('cac', 'Delivery', 'Seçimli (0...n)')
        tagelements_: list = element.findall('./' + cacnamespace + 'Delivery')
        if len(tagelements_) != 0:
            for tagelement_ in tagelements_:
                tmp = TRUBLDelivery().process_element(tagelement_, cbcnamespace, cacnamespace)
                doc_append = document.append("delivery", {})
                if tmp is not None:
                    doc_append.delivery = tmp.name
                    document.save()
        # ['WithholdingTaxTotal'] = ('cac', 'TaxTotal', 'Seçimli (0...n)')
        tagelements_: list = element.findall('./' + cacnamespace + 'WithholdingTaxTotal')
        if len(tagelements_) != 0:
            for tagelement_ in tagelements_:
                tmp = TRUBLTaxTotal().process_element(tagelement_, cbcnamespace, cacnamespace)
                doc_append = document.append("withholdingtaxtotal", {})
                if tmp is not None:
                    doc_append.taxtotal = tmp.name
                    document.save()
        # ['AllowanceCharge'] = ('cac', 'AllowanceCharge', 'Seçimli (0...n)')
        tagelements_: list = element.findall('./' + cacnamespace + 'AllowanceCharge')
        if len(tagelements_) != 0:
            for tagelement_ in tagelements_:
                tmp = TRUBLAllowanceCharge().process_element(tagelement_, cbcnamespace, cacnamespace)
                doc_append = document.append("allowancecharge", {})
                if tmp is not None:
                    doc_append.allowancecharge = tmp.name
                    document.save()
        # ['SubInvoiceLine'] = ('cac', 'InvoiceLine', 'Seçimli (0...n)')
        tagelements_: list = element.findall('./' + cacnamespace + 'SubInvoiceLine')
        if len(tagelements_) != 0:
            for tagelement_ in tagelements_:
                tmp = TRUBLInvoiceLine().process_element(tagelement_, cbcnamespace, cacnamespace)
                doc_append = document.append("subinvoiceline", {})
                if tmp is not None:
                    doc_append.invoiceline = tmp.name
                    document.save()

        return document

    def _insert_invoiceline(self, frappedoc: dict) -> Document:
        """Insert the line. An unknown unit code is logged and does not stop parsing."""
        from trebelge.codelists import is_known

        document = frappe.get_doc({"doctype": self._frappeDoctype, **frappedoc})
        # Incoming documents are stored as received: GİB's own ISTISNA sample has no unit, and a
        # line of a despatch's GoodsItem may have no ID or price.
        document.flags.ignore_mandatory = True
        for unit in (frappedoc.get("invoicedquantityunitcode"), frappedoc.get("basequantityunitcode")):
            if unit and not is_known("UnitCode", unit):
                document.flags.ignore_links = True
                break
        return document.insert()

    def process_elementasdict(self, element: Element, cbcnamespace: str, cacnamespace: str) -> dict:
        pass
