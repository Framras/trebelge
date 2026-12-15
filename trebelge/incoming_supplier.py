# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Sender of a received e-document -> values of a new ERPNext Supplier.

The values fill the standard Supplier form; the user completes and saves it. The tax office is
found by its GİB code or its name; one that cannot be found is left to the user.

The sender's address, phone and e-mail are not values of the Supplier: the form drops fields the
doctype does not have as soon as a supplier group is chosen, and ERPNext makes a Contact from a phone
or an e-mail. ``create_address`` makes the supplier's default billing Address from them on save.
"""

from __future__ import annotations

import re
import unicodedata

import frappe
from frappe.contacts.doctype.address.address import get_address_display
from frappe.utils import validate_email_address, validate_phone_number

from trebelge.bindings import record_for

# "VERGİ DAİRESİ MÜDÜRLÜĞÜ", "V.D.", "VD", "Malmüdürlüğü" after the office's name (letters folded).
_OFFICE_SUFFIX = re.compile(r"\W*\b(VERGI\s+D|V\W?\s?D\b|MAL\s?MUD).*$")


def supplier_values(party: str | None, tax_id: str, name: str | None = None) -> dict:
    """Supplier fields from a UBL TR Party, and ``written_tax_office`` when that was not found.

    ``party`` is None when the document could not be read: then only the name and tax id are known.    """
    values = {"tax_id": tax_id, "supplier_type": "Individual" if len(tax_id) == 11 else "Company"}
    if party:
        doc = frappe.get_doc("UBL TR Party", party)
        name = doc.partyname or _person(doc.person) or doc.registrationname or name
        written = [text for text in (doc.taxschemename, doc.taxtypecode) if text]
        values["vergi_dairesi"] = find_tax_office(written, _city(doc.postaladdress))
        if written and not values["vergi_dairesi"]:
            values["written_tax_office"] = written[0]
    values["supplier_name"] = " ".join((name or "").split())[:140]
    return {field: value for field, value in values.items() if value}


def find_tax_office(written: list[str], city: str | None = None) -> str | None:
    """The one enabled TR Tax Offices record with this code or name; None when none or several fit."""
    offices = frappe.get_all(
        "TR Tax Offices",
        filters={"disabled": 0},
        fields=["name", "tax_office_code", "tax_office_name", "province_name"],
    )
    for text in written:
        key = _OFFICE_SUFFIX.sub("", _fold(text))
        found = [o for o in offices if text.strip() == o.tax_office_code or (key and key == _fold(o.tax_office_name))]
        if len(found) > 1:
            found = [o for o in found if _fold(o.province_name) == _fold(city)]
        if len(found) == 1:
            return found[0].name
    return None


def _fold(text: str | None) -> str:
    """Upper case without Turkish letters, so "Çekirge", "ÇEKİRGE" and "CEKIRGE" are equal."""
    decomposed = unicodedata.normalize("NFKD", (text or "").replace("ı", "i"))
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).upper().split())


def _person(name: str | None) -> str | None:
    if not name:
        return None
    return " ".join(filter(None, frappe.db.get_value("UBL TR Person", name, ["firstname", "familyname"])))


def _city(name: str | None) -> str | None:
    return frappe.db.get_value("UBL TR Address", name, "cityname") if name else None


def create_address(doc, method=None) -> None:
    """on_update on Supplier, after ERPNext's own: a new supplier without an address gets the one in the
    newest e-Fatura or e-İrsaliye received from its tax number, as its default billing address."""
    if not doc.flags.in_insert or not doc.tax_id:
        return
    if frappe.db.exists("Dynamic Link", {"parenttype": "Address", "link_doctype": "Supplier", "link_name": doc.name}):
        return
    values = address_values(doc.tax_id)
    if not values:
        return
    address = frappe.get_doc(
        {
            "doctype": "Address",
            "address_title": doc.supplier_name,
            "address_type": "Billing",
            "is_primary_address": 1,
            "links": [{"link_doctype": "Supplier", "link_name": doc.name}],
            **values,
        }
    ).insert(ignore_permissions=True)  # part of the supplier the user may create
    doc.db_set({"supplier_primary_address": address.name, "primary_address": get_address_display(address.name)})


def address_values(tax_id: str) -> dict | None:
    """Address fields from the newest received e-Belge of ``tax_id`` whose sender's address is usable."""
    received = frappe.get_all(
        "TR GIB Gelen e-Belge",
        filters={"sender_vkn": tax_id, "document_type": ["in", ["e-Fatura", "e-İrsaliye"]]},
        fields=["ubl_invoice", "ubl_despatch"],
        order_by="creation desc",
        limit=20,
    )
    for row in received:
        party = sender_party(row)
        if not party:
            continue
        address, contact = frappe.db.get_value("UBL TR Party", party, ["postaladdress", "contact"])
        values = _address(address)
        if values:
            return {**values, **_contact(contact)}
    return None


def sender_party(received) -> str | None:
    """The sender's UBL TR Party of a received e-Fatura or e-İrsaliye; None when it was not read."""
    if received.ubl_despatch:
        return frappe.db.get_value("UBL TR Despatch Advice", received.ubl_despatch, "despatchsupplierparty")
    if received.ubl_invoice:
        return frappe.db.get_value("UBL TR Invoice", received.ubl_invoice, "accountingsupplierparty")
    return None


def _address(name: str | None) -> dict:
    if not name:
        return {}
    address = frappe.get_doc("UBL TR Address", name)
    numbers = [row.buildingnumber for row in address.buildingnumber]
    street = " ".join(filter(None, (address.streetname, address.buildingname, *numbers)))
    # The sender is a Turkish taxpayer; many documents leave the country's code out.
    country = record_for("UBL TR Country", address.country or "TR")
    if not address.cityname or not country:
        return {}  # mandatory on an Address
    return {
        "address_line1": (street or address.citysubdivisionname or address.cityname)[:140],
        "county": address.citysubdivisionname,
        "city": address.cityname,
        "pincode": address.postalzone,
        "country": country,
    }


def _contact(name: str | None) -> dict:
    if not name:
        return {}
    phone, email = frappe.db.get_value("UBL TR Contact", name, ["telephone", "electronicmail"])
    return {
        "phone": phone if phone and validate_phone_number(phone) else None,
        "email_id": email if email and validate_email_address(email) == email else None,
    }
