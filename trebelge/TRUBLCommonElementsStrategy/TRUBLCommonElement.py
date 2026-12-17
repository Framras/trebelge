from abc import ABC, abstractmethod
from datetime import datetime
from xml.etree.ElementTree import Element

import frappe
from frappe.model.document import Document


def clock_time(text: str | None) -> datetime:
    """The time as written; a fraction or time zone ("10:15:00.0000000+03:00") is left out."""
    return datetime.strptime((text or "").strip()[:8], "%H:%M:%S")


def required_element(element: Element, namespace: str, tag: str) -> Element:
    """A child element the document must have; reading stops with a message naming it when the
    document does not have it (an older or broken document)."""
    found = element.find('./' + namespace + tag)
    if found is None:
        prefix = 'cbc' if 'CommonBasicComponents' in namespace else 'cac'
        parent = element.tag.rsplit('}', 1)[-1]
        frappe.throw(
            frappe._("Belge okunamadı: {0} içinde zorunlu {1} elemanı yok.").format(parent, f"{prefix}:{tag}")
        )
    return found


def required_text(element: Element, namespace: str, tag: str) -> str | None:
    """The text of a child element the document must have (``required_element``)."""
    return required_element(element, namespace, tag).text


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
        """A new record for this element of this document.

        Records are no longer shared between documents (``leaf`` is kept for the callers): a lookup
        by the plain values matched records whose child rows differ, and callers that append child
        rows after the lookup changed a record other documents link to.
        """
        meta = frappe.get_meta(frappedoctype)
        autoname = meta.autoname or ''
        if autoname.startswith('field:'):
            # Named by its own value (an identification, a country): one record per value.
            name = frappedoc.get(autoname[len('field:'):])
            if name and frappe.db.exists(frappedoctype, name):
                return frappe.get_doc(frappedoctype, name)
        for df in meta.fields:
            # A value that must be unique (an external reference's URI): one record per value.
            if df.unique and frappedoc.get(df.fieldname):
                name = frappe.db.get_value(frappedoctype, {df.fieldname: frappedoc[df.fieldname]})
                if name:
                    return frappe.get_doc(frappedoctype, name)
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
        # Kept as received: a value the sender left out must not stop reading the document.
        document.flags.ignore_mandatory = True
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
