# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Tax-free invoices (ProfileID YOLCUBERABERFATURA, yolcu beraberi eşya ihracı).

GİB e-Fatura Uygulaması Gümrük İşlemleri Kılavuzu (v1.8, chapter 4) and its sample YOLCUBERABER.xml:
- AccountingCustomerParty is the Ministry of Trade (VKN 1460415308); the invoice goes to its
  mailbox ``urn:mail:yolcuberaberpk@gtb.gov.tr`` (UBL TR ProfileID → Alıcı Posta Kutusu);
- the tourist is BuyerCustomerParty, identified as PARTYTYPE = TAXFREE: name, nationality (ISO
  3166 code of its Country), passport number and its issue date (Sales Invoice → Yolcu Beraberi), and address
  (the invoice's customer address);
- the intermediary institution that pays the KDV back is TaxRepresentativeParty: its VKN
  (ARACIKURUMVKN), its mailbox (ARACIKURUMETIKET) and address (TR GIB eBelge Company Settings →
  Tax Free Aracı Kurum, a Supplier);
- the invoice type is ISTISNA and the lines carry code 501 (Türkiye'de İkamet Etmeyenlere KDV
  Hesaplanarak Yapılan Satışlar) with the KDV calculated (rate above 0), from the Item Tax Template.
"""

from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.model.document import Document

from trebelge.scenarios import TAXFREE_CODE as CODE
from trebelge.scenarios import TAXFREE_PROFILE as PROFILE

INTERMEDIARY = "taxfree_intermediary"
INTERMEDIARY_ALIAS = "taxfree_intermediary_alias"
TAX_ID = re.compile(r"^\d{10,11}$")
TOURIST_FIELDS = {
    "taxfree_first_name": "Yolcunun Adı",
    "taxfree_family_name": "Yolcunun Soyadı",
    "taxfree_nationality": "Uyruğu",
    "taxfree_passport_no": "Pasaport No",
    "taxfree_passport_date": "Pasaport Tarihi",
}


def problems(si: Document, exemptions: dict[str, dict]) -> list[str]:
    """What GİB needs for a tax-free invoice and is missing (empty: it can be sent)."""
    found = []
    missing = [_(label) for field, label in TOURIST_FIELDS.items() if not si.get(field)]
    if missing:
        found.append(_("Yolcu beraberi faturada yolcunun bilgileri eksik: {0}.").format(", ".join(missing)))
    if si.get("taxfree_nationality") and not nationality_code(si.taxfree_nationality):
        found.append(_("Ülke {0} için iki harfli ISO kodu (Kod) yok.").format(si.taxfree_nationality))
    if not si.get("customer_address"):
        found.append(_("Yolcu beraberi faturada yolcunun adresi (müşteri adresi) seçilmeli."))
    if any((exemptions.get(item.name) or {}).get("code") != CODE for item in si.get("items") or []):
        found.append(
            _("Yolcu beraberi faturada her kalemin kalem vergi şablonu muafiyet kodu {0} taşımalı (KDV hesaplanır).").format(CODE)
        )
    if si.get("is_return"):
        found.append(_("Yolcu beraberi faturanın iadesi e-Belgeye aktarılamaz; GİB'de satış iptal / iade bildirimi aracı kurumla yapılır."))
    found += intermediary_problems(si.company)
    return found


def check(si: Document, exemptions: dict[str, dict]) -> None:
    found = problems(si, exemptions)
    if found:
        frappe.throw("<br>".join(found), title=_("Yolcu Beraberi Fatura"))


def intermediary(company: str) -> frappe._dict:
    from trebelge.integrators import SETTINGS_DOCTYPE

    values = frappe.db.get_value(SETTINGS_DOCTYPE, {"company": company}, [INTERMEDIARY, INTERMEDIARY_ALIAS], as_dict=True)
    return values or frappe._dict()


def intermediary_problems(company: str) -> list[str]:
    chosen = intermediary(company)
    if not chosen.get(INTERMEDIARY):
        return [_("{0} için Tax Free aracı kurumu seçilmemiş (e-Belge Şirket Ayarları).").format(company)]
    found = []
    tax_id = (frappe.db.get_value("Supplier", chosen[INTERMEDIARY], "tax_id") or "").strip()
    if not TAX_ID.match(tax_id):
        found.append(_("Tax Free aracı kurumu {0}: vergi numarası 10 ya da 11 hane olmalı.").format(chosen[INTERMEDIARY]))
    if not (chosen.get(INTERMEDIARY_ALIAS) or "").strip():
        found.append(_("Tax Free aracı kurumunun posta kutusu etiketi girilmemiş (e-Belge Şirket Ayarları)."))
    return found


def nationality_code(country: str) -> str | None:
    """ISO 3166-1 alpha-2 code of an ERPNext Country (its Code), as GİB's NationalityID wants it."""
    code = (frappe.db.get_value("Country", country, "code") or "").strip().upper()
    return code if len(code) == 2 and code.isalpha() else None


def buyer_party(si: Document) -> str:
    """The tourist as BuyerCustomerParty (PARTYTYPE = TAXFREE), with name, nationality and passport."""
    from trebelge.outgoing.sales_invoice import _address, _insert

    passport = _insert(
        "UBL TR DocumentReference", {"id": si.taxfree_passport_no.strip(), "issuedate": str(si.taxfree_passport_date)}
    )
    person = _insert(
        "UBL TR Person",
        {
            "firstname": si.taxfree_first_name.strip(),
            "familyname": si.taxfree_family_name.strip(),
            "nationalityid": nationality_code(si.taxfree_nationality),
            "documentreference": passport,
        },
    )
    return _insert(
        "UBL TR Party",
        {
            "postaladdress": _address(si.customer_address, _("Yolcu {0}").format(si.customer)),
            "partyidentification": [{"id": "TAXFREE", "schemeid": "PARTYTYPE"}],
            "person": person,
        },
    )


def representative_party(si: Document) -> str:
    """The intermediary institution as TaxRepresentativeParty (ARACIKURUMVKN, ARACIKURUMETIKET)."""
    from frappe.contacts.doctype.address.address import get_default_address

    from trebelge.outgoing.sales_invoice import _address, _insert
    from trebelge.party import supplier_address

    chosen = intermediary(si.company)
    supplier = chosen[INTERMEDIARY]
    address = supplier_address(supplier) or get_default_address("Supplier", supplier)
    if not address:
        frappe.throw(_("Tax Free aracı kurumu {0} için adres yok.").format(supplier), title=_("Yolcu Beraberi Fatura"))
    tax_id = (frappe.db.get_value("Supplier", supplier, "tax_id") or "").strip()
    return _insert(
        "UBL TR Party",
        {
            "postaladdress": _address(address, _("Aracı kurum {0}").format(supplier)),
            "partyidentification": [
                {"id": tax_id, "schemeid": "ARACIKURUMVKN"},
                {"id": chosen[INTERMEDIARY_ALIAS].strip(), "schemeid": "ARACIKURUMETIKET"},
            ],
        },
    )
