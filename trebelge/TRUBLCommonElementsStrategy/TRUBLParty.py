from xml.etree.ElementTree import Element

import frappe
from frappe.model.document import Document
from trebelge.TRUBLCommonElementsStrategy.TRUBLAddress import TRUBLAddress
from trebelge.TRUBLCommonElementsStrategy.TRUBLCommonElement import TRUBLCommonElement
from trebelge.TRUBLCommonElementsStrategy.TRUBLContact import TRUBLContact
from trebelge.TRUBLCommonElementsStrategy.TRUBLLocation import TRUBLLocation
from trebelge.TRUBLCommonElementsStrategy.TRUBLPartyLegalEntity import TRUBLPartyLegalEntity
from trebelge.TRUBLCommonElementsStrategy.TRUBLPartyTaxScheme import TRUBLPartyTaxScheme
from trebelge.TRUBLCommonElementsStrategy.TRUBLPerson import TRUBLPerson


class TRUBLParty(TRUBLCommonElement):
    _frappeDoctype: str = 'UBL TR Party'

    def process_element(self, element: Element, cbcnamespace: str, cacnamespace: str) -> Document:
        frappedoc = dict()
        # ['PostalAddress'] = ('cac', Address(), 'Zorunlu (1)', 'postaladdress')
        postaladdress_: Element = element.find('./' + cacnamespace + 'PostalAddress')
        tmp: Document = TRUBLAddress().process_element(postaladdress_, cbcnamespace, cacnamespace)
        if tmp is not None:
            frappedoc['postaladdress'] = tmp.name
        # ['WebsiteURI'] = ('cbc', 'websiteuri', 'Seçimli (0...1)')
        # ['EndpointID'] = ('cbc', 'endpointid', 'Seçimli (0...1)')
        # ['IndustryClassificationCode'] = ('cbc', 'industryclassificationcode', 'Seçimli (0...1)')
        cbcsecimli01: list = ['WebsiteURI', 'EndpointID', 'IndustryClassificationCode']
        for elementtag_ in cbcsecimli01:
            field_: Element = element.find('./' + cbcnamespace + elementtag_)
            if field_ is not None:
                if field_.text is not None:
                    frappedoc[elementtag_.lower()] = field_.text
        # ['PartyName'] = ('cac', PartyName(), 'Seçimli (0...1)', partyname)
        tagelement_: Element = element.find('./' + cacnamespace + 'PartyName')
        if tagelement_ is not None:
            partyname_: Element = tagelement_.find('./' + cbcnamespace + 'Name')
            if partyname_ is not None and partyname_.text is not None:
                frappedoc['partyname'] = partyname_.text
        # ['PhysicalLocation'] = ('cac', Location(), 'Seçimli (0...1)', 'physicallocation')
        tagelement_: Element = element.find('./' + cacnamespace + 'PhysicalLocation')
        if tagelement_ is not None:
            tmp: Document = TRUBLLocation().process_element(tagelement_, cbcnamespace, cacnamespace)
            if tmp is not None:
                frappedoc['physicallocation'] = tmp.name
        # ['PartyTaxScheme'] = ('cac', PartyTaxScheme(), 'Seçimli (0...1)', 'partytaxscheme')
        tagelement_: Element = element.find('./' + cacnamespace + 'PartyTaxScheme')
        if tagelement_ is not None:
            tmp: dict = TRUBLPartyTaxScheme().process_elementasdict(tagelement_, cbcnamespace, cacnamespace)
            if tmp != {}:
                for key in tmp.keys():
                    try:
                        frappedoc[key] = tmp[key]
                    except KeyError:
                        pass
        # ['Contact'] = ('cac', Contact(), 'Seçimli (0...1)', 'contact')
        tagelement_: Element = element.find('./' + cacnamespace + 'Contact')
        if tagelement_ is not None:
            tmp: Document = TRUBLContact().process_element(tagelement_, cbcnamespace, cacnamespace)
            if tmp is not None:
                frappedoc['contact'] = tmp.name
        # ['Person'] = ('cac', Person(), 'Seçimli (0...1)', 'person')
        tagelement_: Element = element.find('./' + cacnamespace + 'Person')
        if tagelement_ is not None:
            tmp: Document = TRUBLPerson().process_element(tagelement_, cbcnamespace, cacnamespace)
            if tmp is not None:
                frappedoc['person'] = tmp.name
        # ['AgentParty'] = ('cac', Party(), 'Seçimli (0...1)', 'agentparty')
        tagelement_: Element = element.find('./' + cacnamespace + 'AgentParty')
        if tagelement_ is not None:
            tmp: Document = TRUBLParty().process_element(tagelement_, cbcnamespace, cacnamespace)
            if tmp is not None:
                frappedoc['agentparty'] = tmp.name

        # ['PartyIdentification'] = ('cac', PartyIdentification(), 'Zorunlu (1...n)', partyidentification)
        partyidentifications = list()
        partyidentifications_: list = element.findall('./' + cacnamespace + 'PartyIdentification')
        for partyidentification in partyidentifications_:
            partyidentification_: Element = partyidentification.find('./' + cbcnamespace + 'ID')
            if partyidentification_ is not None and partyidentification_.text is not None:
                partyidentifications.append(dict(id=partyidentification_.text,
                                                 schemeid=partyidentification_.attrib.get('schemeID')))
        # ['PartyLegalEntity'] = ('cac', PartyLegalEntity(), 'Seçimli (0...n)', 'partylegalentity')
        partylegalentities = list()
        partylegalentity_: list = element.findall('./' + cacnamespace + 'PartyLegalEntity')
        if len(partylegalentity_) != 0:
            for partylegalentity in partylegalentity_:
                tmp: Document = TRUBLPartyLegalEntity().process_element(partylegalentity, cbcnamespace, cacnamespace)
                if tmp is not None:
                    partylegalentities.append(tmp)
        if frappedoc == {} and not partyidentifications and not partylegalentities:
            return None
        return self._matching_party(frappedoc, partyidentifications, partylegalentities)

    def _matching_party(self, frappedoc: dict, partyidentifications: list, partylegalentities: list) -> Document:
        """An existing party with the same fields, identifications and legal entities, else a new one.

        Child tables are compared on the loaded documents: frappe.get_all does not return them,
        so a party matching only on its fields would otherwise be reused without its VKN/TCKN.
        """
        wanted_ids = sorted((p["id"], p.get("schemeid") or "") for p in partyidentifications)
        wanted_legal = sorted(entity.name for entity in partylegalentities)
        filters = [[self._frappeDoctype, field, "=", value] for field, value in frappedoc.items()]
        if wanted_ids:
            # Narrow the candidates by the first identification instead of loading every party.
            filters.append(["UBL TR PartyIdentification", "id", "=", wanted_ids[0][0]])
        for name in frappe.get_all(self._frappeDoctype, filters=filters, pluck="name", distinct=True):
            doc = frappe.get_doc(self._frappeDoctype, name)
            ids = sorted((row.id, row.schemeid or "") for row in doc.partyidentification)
            legal = sorted(row.partylegalentity for row in doc.partylegalentity)
            if ids == wanted_ids and legal == wanted_legal:
                return doc
        values = dict(frappedoc)
        values["partyidentification"] = [
            {"id": p["id"], "schemeid": p.get("schemeid")} for p in partyidentifications
        ]
        values["partylegalentity"] = [{"partylegalentity": entity.name} for entity in partylegalentities]
        document = frappe.get_doc({"doctype": self._frappeDoctype, **values})
        from trebelge.codelists import is_known, warn_on_read

        for p in partyidentifications:
            if p.get("schemeid") and not is_known("PartyIdentificationScheme", p["schemeid"]):
                # An unknown scheme (e.g. PROTOCOLNO) is logged and does not stop reading.
                warn_on_read("PartyIdentificationScheme", p["schemeid"])
                document.flags.ignore_links = True
        return document.insert()

    def process_elementasdict(self, element: Element, cbcnamespace: str, cacnamespace: str) -> dict:
        pass
