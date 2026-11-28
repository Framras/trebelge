from abc import ABC, abstractmethod
from xml.etree.ElementTree import Element

import frappe
from frappe.model.document import Document


class TRUBLCommonElement(ABC):
    """
    The Strategy interface declares operations common to all supported versions
    of some algorithm.

    The Context uses this interface to call the algorithm defined by Concrete
    Strategies.
    """

    @property
    def nullcriteria(self) -> str:
        return str('is null')

    @staticmethod
    def _get_frappedoc(frappedoctype: str, frappedoc: dict, leaf: bool = True) -> Document:
        if leaf:
            if len(frappe.get_all(frappedoctype, filters=frappedoc)) == 0:
                newfrappedoc = dict(frappedoc)
                newfrappedoc['doctype'] = frappedoctype
                frappedoc_ = frappe.get_doc(newfrappedoc)
                return frappedoc_.insert()
            else:
                return frappe.get_doc(
                    frappedoctype,
                    frappe.get_all(frappedoctype, filters=frappedoc)[0]["name"])
        else:
            newfrappedoc = dict(frappedoc)
            newfrappedoc['doctype'] = frappedoctype
            frappedoc_ = frappe.get_doc(newfrappedoc)
            return frappedoc_.insert()

    @staticmethod
    def _set_links(document: Document, fieldname: str, records: list) -> None:
        """Fill a table of links (Table MultiSelect) with one row per record.

        The child table's own Link field holds the record; assigning the records themselves to
        the table, as this reader used to, stored no links at all.
        """
        child = document.meta.get_field(fieldname).options
        link = next(df.fieldname for df in frappe.get_meta(child).fields if df.fieldtype == "Link")
        document.set(fieldname, [{link: record.name if hasattr(record, "name") else record} for record in records])

    @abstractmethod
    def process_element(self, element: Element, cbcnamespace: str, cacnamespace: str) -> Document:
        pass

    @abstractmethod
    def process_elementasdict(self, element: Element, cbcnamespace: str, cacnamespace: str) -> dict:
        pass
