# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Sender of a received e-document -> values of a new ERPNext Supplier.

The values fill the standard Supplier form; the user completes and saves it. The tax office is
found by its GİB code or its name; one that cannot be found is left to the user.
"""

from __future__ import annotations

import re
import unicodedata

import frappe
from frappe.utils import validate_email_address, validate_phone_number

# "VERGİ DAİRESİ MÜDÜRLÜĞÜ", "V.D.", "VD", "Malmüdürlüğü" after the office's name (letters folded).
_OFFICE_SUFFIX = re.compile(r"\W*\b(VERGI\s+D|V\W?\s?D\b|MAL\s?MUD).*$")


def supplier_values(party: str | None, tax_id: str, name: str | None = None) -> dict:
    """Supplier fields from a UBL TR Party, and ``written_tax_office`` when that was not found.

    ``party`` is None when the document could not be read: then only the name and tax id are known.
    The address fields are the ones ERPNext makes a new supplier's primary address from.
    """
    values = {"tax_id": tax_id, "supplier_type": "Individual" if len(tax_id) == 11 else "Company"}
    if party:
        doc = frappe.get_doc("UBL TR Party", party)
        name = doc.partyname or _person(doc.person) or doc.registrationname or name
        values.update(_address(doc.postaladdress))
        values.update(_contact(doc.contact))
        written = [text for text in (doc.taxschemename, doc.taxtypecode) if text]
        values["vergi_dairesi"] = find_tax_office(written, values.get("city"))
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


def _address(name: str | None) -> dict:
    if not name:
        return {}
    address = frappe.get_doc("UBL TR Address", name)
    numbers = [row.buildingnumber for row in address.buildingnumber]
    street = " ".join(filter(None, (address.streetname, address.buildingname, *numbers)))
    country = frappe.db.get_value("UBL TR Country", address.country, "country") if address.country else None
    if not address.cityname or not country:
        return {}  # ERPNext makes no address without them
    return {
        "address_line1": (street or address.citysubdivisionname or address.cityname)[:140],
        "address_line2": address.citysubdivisionname if street else None,
        "city": address.cityname,
        "pincode": address.postalzone,
        "country": country,
    }


def _contact(name: str | None) -> dict:
    if not name:
        return {}
    phone, email = frappe.db.get_value("UBL TR Contact", name, ["telephone", "electronicmail"])
    return {
        "mobile_no": phone if phone and validate_phone_number(phone) else None,
        "email_id": email if email and validate_email_address(email) == email else None,
    }
