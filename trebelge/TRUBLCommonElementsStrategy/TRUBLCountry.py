from xml.etree.ElementTree import Element

import frappe
from frappe.model.document import Document
from trebelge.TRUBLCommonElementsStrategy.TRUBLCommonElement import TRUBLCommonElement


def _key(name: str | None) -> str:
    """A country name compared without case or spacing, Turkish letters lowered as in Turkish."""
    text = " ".join((name or "").split()).replace("İ", "i").replace("I", "ı")
    return text.lower()


def country_by_name(name: str | None) -> str | None:
    """The code in GİB's country list (UBL TR Country) for the country named ``name``: through
    ERPNext's Country of that name and its binding to the list (trebelge.bindings), else by the
    list's own name; None when none or more than one fits."""
    from trebelge.bindings import code_for

    key = _key(name)
    if not key:
        return None
    countries = [row for row in frappe.get_all("Country", pluck="name") if _key(row) == key]
    codes = {code for code in (code_for("UBL TR Country", "Country", country) for country in countries) if code}
    if not codes:
        codes = {row.name for row in frappe.get_all("UBL TR Country", fields=["name", "countryname"]) if _key(row.countryname) == key}
    return codes.pop() if len(codes) == 1 else None


class TRUBLCountry(TRUBLCommonElement):
    _frappeDoctype: str = 'UBL TR Country'

    def process_element(self, element: Element, cbcnamespace: str, cacnamespace: str) -> Document:
        frappedoc: dict = {}
        # ['IdentificationCode'] = ('cbc', 'identificationcode', 'Seçimli (0...1)')
        identificationcode_: Element = element.find('./' + cbcnamespace + 'IdentificationCode')
        if identificationcode_ is not None:
            if identificationcode_.text is not None:
                frappedoc['identificationcode'] = identificationcode_.text.strip()
                if len(frappe.get_all(self._frappeDoctype, filters=frappedoc)) == 0:
                    # ['Name'] = ('cbc', 'countryname', 'Zorunlu(1)')
                    countryname = element.find('./' + cbcnamespace + 'Name')
                    if countryname is not None:
                        if countryname.text is not None:
                            frappedoc['countryname'] = countryname.text.strip()
                    # TODO connection to ERPNext Country is pending
                    # TODO this is weird nonconforming xml files without Name filled
        if frappedoc == {}:
            # Only the name (UBL-TR's IdentificationCode is optional; GİB's own samples write
            # "Türkiye" alone): the country of GİB's list with that name.
            name_ = element.find('./' + cbcnamespace + 'Name')
            code = country_by_name(name_.text if name_ is not None else None)
            return frappe.get_doc(self._frappeDoctype, code) if code else None

        return self._get_frappedoc(self._frappeDoctype, frappedoc)

    def process_elementasdict(self, element: Element, cbcnamespace: str, cacnamespace: str) -> dict:
        pass
