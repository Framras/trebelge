from abc import ABC, abstractmethod
from datetime import datetime
from xml.etree.ElementTree import Element

import frappe
from frappe.model.document import Document


def clock_time(text: str | None) -> datetime:
    """The time as written; a fraction or time zone ("10:15:00.0000000+03:00") is left out."""
    return datetime.strptime((text or "").strip()[:8], "%H:%M:%S")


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
                return TRUBLCommonElement._insert(frappe.get_doc(newfrappedoc))
            else:
                return frappe.get_doc(
                    frappedoctype,
                    frappe.get_all(frappedoctype, filters=frappedoc)[0]["name"])
        else:
            newfrappedoc = dict(frappedoc)
            newfrappedoc['doctype'] = frappedoctype
            return TRUBLCommonElement._insert(frappe.get_doc(newfrappedoc))

    @staticmethod
    def _insert(document: Document) -> Document:
        """Insert as received: a code missing from its list is logged and kept, reading goes on."""
        # Checked on a copy: get_invalid_links clears the fields it cannot find.
        copy = frappe.get_doc(document.as_dict())
        unknown = [link for row in [copy, *copy.get_all_children()] for link in row.get_invalid_links()[0]]
        if unknown:
            frappe.logger("trebelge").warning(
                "Listede olmayan kod (%s): %s. Okuma devam ediyor.",
                document.doctype,
                ", ".join(str(link[2]) for link in unknown),
            )
            document.flags.ignore_links = True
        return document.insert()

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
