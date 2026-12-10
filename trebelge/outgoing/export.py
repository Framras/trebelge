# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Export invoices (ProfileID IHRACAT, mal ihracatı).

GİB sends an export invoice to the Ministry of Trade's customs system, not to the buyer:
- AccountingCustomerParty is the Ministry (GTB, VKN 1460415308); the integrator sends the
  invoice to its mailbox ``urn:mail:ihracatpk@gtb.gov.tr``;
- the foreign buyer is BuyerCustomerParty, identified as PARTYTYPE = EXPORT, with its legal
  name and address;
- every line carries the delivery: address, Incoterm (Sales Invoice "Incoterm"), GTİP (the
  item's "Customs Tariff Number", 12 digits) and transport mode (Sales Invoice "GİB Taşıma
  Şekli");
- KDV is 0 % with exemption code 301 (11/1-a Mal İhracatı), from the Item Tax Template.
The Ministry answers with the customs declaration (GÇB) number and export date; the
integrator reports them with the invoice status.

Export-registered sales under a DİİB or temporary admission (ihraç kayıtlı, code 702) are
IHRACKAYITLI invoices to the domestic buyer, with KDV as for 701; GİB also wants every line's
GTİP and the buyer's DİİB line code (Sales Invoice Item "DİİB Satır Kodu", 11 characters) in
``Delivery/Shipment``, the code as the customs declaration issuer's ALICIDIBSATIRKOD.
"""

from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.model.document import Document

EXPORT_PROFILE = "IHRACAT"
EXPORT_CODE = "301"
GTB_VKN = "1460415308"
GTB_ALIAS = "urn:mail:ihracatpk@gtb.gov.tr"
GTB_NAME = "Ticaret Bakanlığı Gümrükler Genel Müdürlüğü-Bilgi İşlem Dairesi Başkanlığı"
GTB_TAX_OFFICE = "Ulus"
GTIP = re.compile(r"^\d{12}$")
DIIB_CODE = "702"
DIIB_SCHEME = "ALICIDIBSATIRKOD"
DIIB_LINE_CODE_LENGTH = 11


def is_export(exemptions: dict[str, dict]) -> bool:
    return any(e["code"] == EXPORT_CODE for e in exemptions.values())


def check(si: Document, exemptions: dict[str, dict]) -> None:
    """Everything GİB needs for an IHRACAT invoice is there."""
    from trebelge.codelists import gib_code_lists

    if any((exemptions.get(item.name) or {}).get("code") != EXPORT_CODE for item in si.items):
        frappe.throw(
            _("İhracat faturasında her kalemin kalem vergi şablonu muafiyet kodu {0} (mal ihracatı) taşımalı.").format(
                EXPORT_CODE
            )
        )
    if si.is_return:
        frappe.throw(_("İhracat iadesi e-belgeye aktarılamıyor."))
    if not si.get("incoterm"):
        frappe.throw(_("{0}: ihracat faturasında teslim şekli (Incoterm) seçilmeli.").format(si.name))
    if si.incoterm not in gib_code_lists().get("DeliveryTermCodeList", []):
        frappe.throw(_("{0}: teslim şekli {1} GİB listesinde yok.").format(si.name, si.incoterm))
    if not si.get("gib_transport_mode"):
        frappe.throw(_("{0}: ihracat faturasında GİB taşıma şekli seçilmeli.").format(si.name))
    if not frappe.get_cached_value("Company", si.company, "vergi_dairesi"):
        frappe.throw(_("{0} şirketinin vergi dairesi girilmemiş; ihracat faturası ister.").format(si.company))
    tariffs = gtip_codes(si)
    missing = [str(item.idx) for item in si.items if not GTIP.match(tariffs.get(item.item_code) or "")]
    if missing:
        frappe.throw(
            _("Kalem {0}: malın GTİP'i (Gümrük Tarife Numarası) 12 haneli olarak girilmemiş.").format(
                ", ".join(missing)
            )
        )


def is_diib(exemptions: dict[str, dict]) -> bool:
    return any(e["code"] == DIIB_CODE for e in exemptions.values())


def check_diib(si: Document) -> None:
    """GİB wants the GTİP and the buyer's DİİB line code on every line of a 702 invoice."""
    tariffs = gtip_codes(si)
    missing = [str(item.idx) for item in si.items if not GTIP.match(tariffs.get(item.item_code) or "")]
    if missing:
        frappe.throw(
            _("Kalem {0}: malın GTİP'i (Gümrük Tarife Numarası) 12 haneli olarak girilmemiş.").format(
                ", ".join(missing)
            )
        )
    missing = [
        str(item.idx)
        for item in si.items
        if len((item.get("gib_diib_line_code") or "").strip()) != DIIB_LINE_CODE_LENGTH
    ]
    if missing:
        frappe.throw(
            _("Kalem {0}: alıcının DİİB satır kodu {1} karakter olarak girilmemiş (muafiyet kodu {2}).").format(
                ", ".join(missing), DIIB_LINE_CODE_LENGTH, DIIB_CODE
            )
        )


def gtip_codes(si: Document) -> dict[str, str]:
    """Item code -> GTİP (the item's Customs Tariff Number, digits only)."""
    rows = frappe.get_all(
        "Item",
        filters={"name": ["in", list({item.item_code for item in si.items})]},
        fields=["name", "customs_tariff_number"],
    )
    return {row.name: re.sub(r"\D", "", row.customs_tariff_number or "") for row in rows}


def gtb_party() -> str:
    """The Ministry of Trade as AccountingCustomerParty."""
    from trebelge.outgoing.sales_invoice import _address_record, _insert

    address = _address_record({"citysubdivisionname": "Çankaya", "cityname": "Ankara", "country": "TR"})
    return _insert(
        "UBL TR Party",
        {
            "partyname": GTB_NAME,
            "postaladdress": address,
            "taxschemename": GTB_TAX_OFFICE,
            "partyidentification": [{"id": GTB_VKN, "schemeid": "VKN"}],
        },
    )


def buyer_party(si: Document) -> str:
    """The foreign buyer as BuyerCustomerParty (PARTYTYPE = EXPORT)."""
    from trebelge.outgoing.sales_invoice import _address, _insert

    if not si.customer_address:
        frappe.throw(_("{0} faturasında alıcının adresi seçilmemiş.").format(si.name))
    customer = frappe.get_cached_doc("Customer", si.customer)
    name = si.customer_name or customer.customer_name
    entity = _insert("UBL TR PartyLegalEntity", {"registrationname": name, "companyid": customer.tax_id})
    return _insert(
        "UBL TR Party",
        {
            "partyname": name,
            "postaladdress": _address(si.customer_address, _("Alıcı {0}").format(si.customer)),
            "partyidentification": [{"id": "EXPORT", "schemeid": "PARTYTYPE"}],
            "partylegalentity": [{"partylegalentity": entity}],
        },
    )


def line_delivery(si: Document, item: Document, gtip: str, dates: dict | None = None) -> str:
    """Delivery of one export line: address, Incoterm, GTİP and transport mode; ``dates`` are the
    line's delivery dates (``sales_invoice._line_delivery_dates``)."""
    from trebelge.outgoing.sales_invoice import _address, _insert, _record

    address = si.get("shipping_address_name") or si.customer_address
    shipment = _insert(
        "UBL TR Shipment",
        {
            "id": str(item.idx),
            "goodsitem": [{"goodsitem": _insert("UBL TR GoodsItem", {"requiredcustomsid": gtip})}],
            "shipmentstage": [
                {"shipmentstage": _insert("UBL TR ShipmentStage", {"transportmodecode": si.gib_transport_mode})}
            ],
        },
    )
    return _insert(
        "UBL TR Delivery",
        {
            "deliveryaddress": _address(address, _("Teslim adresi")),
            "deliveryterms": [{"deliveryterms": _record("UBL TR DeliveryTerms", {"id": si.incoterm})}],
            "shipment": shipment,
            **(dates or {}),
        },
    )


def diib_line_delivery(si: Document, item: Document, gtip: str, dates: dict | None = None) -> str:
    """Delivery of one 702 line: GTİP and the buyer's DİİB line code (customs declaration issuer);
    ``dates`` are the line's delivery dates."""
    from trebelge.outgoing.sales_invoice import _address, _insert

    issuer = _insert(
        "UBL TR Party",
        {
            "postaladdress": _address(si.customer_address, _("Alıcı {0}").format(si.customer)),
            "partyidentification": [{"id": item.gib_diib_line_code.strip(), "schemeid": DIIB_SCHEME}],
        },
    )
    declaration = _insert("UBL TR CustomsDeclaration", {"id": str(item.idx), "issuerparty": issuer})
    unit = _insert("UBL TR TransportHandlingUnit", {"customsdeclaration": [{"customsdeclaration": declaration}]})
    shipment = _insert(
        "UBL TR Shipment",
        {
            "id": str(item.idx),
            "goodsitem": [{"goodsitem": _insert("UBL TR GoodsItem", {"requiredcustomsid": gtip})}],
            "transporthandlingunit": [{"transporthandlingunit": unit}],
        },
    )
    return _insert("UBL TR Delivery", {"shipment": shipment, **(dates or {})})
