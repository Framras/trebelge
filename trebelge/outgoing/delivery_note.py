# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Delivery Note -> UBL TR Despatch Advice records (outgoing e-İrsaliye).

Scope: TEMELIRSALIYE, type SEVK, for submitted Delivery Notes that are not returns.

Transport (GİB: a carrier or a driver is required, both may be given):
- Transporter (a Supplier, so it has a VKN) -> ``Shipment/Delivery/CarrierParty``;
- Driver -> ``Shipment/ShipmentStage/DriverPerson`` with the driver's TCKN or passport number
  (Driver "TCKN / Pasaport No"); a driver needs the Delivery Note's Vehicle No as the plate
  (``RoadTransport/LicensePlateID``, PLAKA for Turkish plates, otherwise YABANCIPLAKA).

The delivery address is the Delivery Note's shipping address, else the customer address.
Party, address, item and unit records are built as for invoices (``sales_invoice``).
"""

from __future__ import annotations

import re
import uuid

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_time

from trebelge.codelists import validate_for_production
from trebelge.outgoing.sales_invoice import (
    CUSTOMIZATION_ID,
    INVOICE_ID,
    UBL_VERSION,
    _address,
    _customer_party,
    _insert,
    _item,
    _party,
    _record,
    _supplier_party,
    _unit_code,
)

DESPATCH_PROFILE = "TEMELIRSALIYE"
UNNAMED_PERSON = "11111111111"
DESPATCH_TYPE = "SEVK"
# GİB: Turkish plate = province code 01-81, letters, digits.
TURKISH_PLATE = re.compile(r"^(0[1-9]|[1-7][0-9]|8[01])[A-Z]+[0-9]+$")
FOREIGN_PLATE = re.compile(r"^[A-Z0-9_-]+$")
TCKN = re.compile(r"^[1-9]\d{10}$")
PASSPORT = re.compile(r"^[A-Z0-9]{5,20}$")


def make_ubl_despatch(delivery_note: str, despatch_id: str, profile_id: str = DESPATCH_PROFILE) -> str:
    """Create the UBL TR Despatch Advice for a submitted Delivery Note and return its UUID."""
    dn: Document = frappe.get_doc("Delivery Note", delivery_note)
    _check(dn, despatch_id, profile_id)
    order_lines = _order_line_ids(dn)

    despatch = frappe.get_doc(
        {
            "doctype": "UBL TR Despatch Advice",
            "uuid": str(uuid.uuid4()).upper(),
            "ublversionid": UBL_VERSION,
            "customizationid": CUSTOMIZATION_ID,
            "profileid": profile_id,
            "id": despatch_id,
            "copyindicator": "false",
            "issuedate": dn.posting_date,
            "issuetime": _time(dn),
            "despatchadvicetypecode": DESPATCH_TYPE,
            "linecountnumeric": len(dn.items),
            "despatchsupplierparty": _supplier_party(dn),
            "deliverycustomerparty": _customer_party(dn),
            "shipment": _shipment(dn),
            "note": [{"note": dn.remarks}] if dn.get("remarks") and dn.remarks != "No Remarks" else [],
        }
    )
    if dn.po_no and dn.po_date:
        despatch.append(
            "orderreference",
            {"orderreference": _insert("UBL TR OrderReference", {"id": dn.po_no, "issuedate": dn.po_date})},
        )
    for item in dn.items:
        unit = _unit_code(item)
        line = _insert(
            "UBL TR DespatchLine",
            {
                "id": str(item.idx),
                "deliveredquantity": abs(flt(item.qty)),
                "deliveredquantityunitcode": unit,
                "orderlinereference": _record(
                    "UBL TR OrderLineReference", {"lineid": order_lines.get(item.name, str(item.idx))}
                ),
                "item": _item(item),
            },
        )
        despatch.append(
            "despatchline",
            {"itemname": item.item_name, "delivered": f"{abs(flt(item.qty))} {unit}", "despatchline": line},
        )
    despatch.insert(ignore_permissions=True)
    return despatch.name


# Checks ------------------------------------------------------------------------------------


def _check(dn: Document, despatch_id: str, profile_id: str) -> None:
    if dn.docstatus != 1:
        frappe.throw(_("{0} onaylanmamış; e-İrsaliyesi oluşturulamaz.").format(dn.name))
    if dn.is_return:
        frappe.throw(_("{0} bir iade; iade için e-İrsaliyeyi malı gönderen düzenler.").format(dn.name))
    if profile_id != DESPATCH_PROFILE:
        frappe.throw(_("Şimdilik yalnız {0} senaryosu destekleniyor.").format(DESPATCH_PROFILE))
    validate_for_production("ProfileID", profile_id)
    if not INVOICE_ID.match(despatch_id or "") or despatch_id[3:7] != str(dn.posting_date)[:4]:
        frappe.throw(
            _("İrsaliye numarası {0} geçersiz: 3 karakter, irsaliye yılı ve 9 haneli sıra olmalı.").format(
                despatch_id
            )
        )
    tax_id = (frappe.db.get_value("Customer", dn.customer, "tax_id") or "").strip()
    if tax_id == UNNAMED_PERSON and not dn.get("contact_person"):
        frappe.throw(
            _(
                "{0}: isimsiz müşteriye (11111111111) irsaliyede alıcı kişi seçilmeli. Alıcısı sevk "
                "anında bilinmeyen sıcak satış, araca stok transferi ile \"Muhtelif Müşteriler\" "
                "(5555555555) e-İrsaliyesi olarak gönderilir (GİB e-İrsaliye Kılavuzu 8, 15.37)."
            ).format(dn.name)
        )
    if not dn.transporter and not dn.driver:
        frappe.throw(
            _("{0}: GİB e-İrsaliyede taşıyıcı (Transporter) veya şoför (Driver) ister.").format(dn.name)
        )
    if dn.driver and not dn.vehicle_no:
        frappe.throw(_("{0}: şoför girilen irsaliyede araç plakası (Vehicle No) zorunlu.").format(dn.name))


# Shipment ----------------------------------------------------------------------------------


def _shipment(dn: Document) -> str:
    delivery_address = dn.shipping_address_name or dn.customer_address
    if not delivery_address:
        frappe.throw(_("{0}: teslimat adresi seçilmemiş.").format(dn.name))
    despatch = {"actualdespatchdate": dn.posting_date, "actualdespatchtime": _time(dn)}
    if dn.get("dispatch_address_name"):
        despatch["despatchaddress"] = _address(dn.dispatch_address_name, _("Sevk adresi"))
    delivery = {
        "deliveryaddress": _address(delivery_address, _("Teslimat adresi")),
        "despatch": _insert("UBL TR Despatch", despatch),
    }
    if dn.transporter:
        delivery["carrierparty"] = _carrier_party(dn.transporter)
    shipment = {"id": "1", "delivery": _insert("UBL TR Delivery", delivery)}
    if dn.driver:
        shipment["shipmentstage"] = [{"shipmentstage": _shipment_stage(dn)}]
    return _insert("UBL TR Shipment", shipment)


def _carrier_party(transporter: str) -> str:
    from frappe.contacts.doctype.address.address import get_default_address

    supplier = frappe.get_cached_doc("Supplier", transporter)
    label = _("Taşıyıcı {0}").format(transporter)
    address = supplier.get("supplier_primary_address") or get_default_address("Supplier", transporter)
    if not address:
        frappe.throw(_("{0}: adresi yok; GİB taşıyıcı adresini ister.").format(label))
    return _party(
        tax_id=supplier.tax_id,
        name=supplier.supplier_name,
        address=address,
        tax_office=supplier.get("vergi_dairesi"),
        telephone=None,
        email=None,
        label=label,
    )


def _shipment_stage(dn: Document) -> str:
    driver = frappe.get_cached_doc("Driver", dn.driver)
    label = _("Şoför {0}").format(dn.driver)
    identity = re.sub(r"\s", "", driver.get("nationality_id") or "").upper()
    if not (TCKN.match(identity) or (not identity.isdigit() and PASSPORT.match(identity))):
        frappe.throw(_("{0}: TCKN (11 hane) veya pasaport numarası girilmemiş ya da hatalı.").format(label))
    first, _sep, family = (driver.full_name or "").strip().rpartition(" ")
    if not first or not family:
        frappe.throw(_("{0}: ad ve soyad gerekli ({1}).").format(label, driver.full_name))
    person = _record("UBL TR Person", {"firstname": first, "familyname": family, "nationalityid": identity})

    plate = re.sub(r"[\s-]", "", dn.vehicle_no or "").upper()
    if TURKISH_PLATE.match(plate):
        scheme = "PLAKA"
    elif FOREIGN_PLATE.match(plate):
        scheme = "YABANCIPLAKA"
    else:
        frappe.throw(_("{0}: plaka {1} geçersiz.").format(dn.name, dn.vehicle_no))
    if not frappe.db.exists("UBL TR RoadTransport", plate):
        _insert("UBL TR RoadTransport", {"licenseplateid": plate, "schemeid": scheme})
    means = _record("UBL TR TransportMeans", {"roadtransport": plate})
    return _insert("UBL TR ShipmentStage", {"transportmeans": means, "driverperson": [{"person": person}]})


# Helpers -----------------------------------------------------------------------------------


def _order_line_ids(dn: Document) -> dict[str, str]:
    """Delivery Note row -> line number on its Sales Order, for rows made from an order."""
    so_rows = {item.so_detail: item.name for item in dn.items if item.so_detail}
    if not so_rows:
        return {}
    return {
        so_rows[row.name]: str(row.idx)
        for row in frappe.get_all(
            "Sales Order Item", filters={"name": ["in", list(so_rows)]}, fields=["name", "idx"]
        )
    }


def _time(dn: Document) -> str:
    return get_time(dn.posting_time).strftime("%H:%M:%S")
