# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Delivery Note -> UBL TR Despatch Advice records (outgoing e-İrsaliye).

Scope: the scenario chosen for the Delivery Note (TEMELIRSALIYE today; trebelge.scenarios), type
SEVK or MATBUDAN (for a printed delivery note), for submitted Delivery Notes that are not returns.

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

from trebelge.bindings import code_for
from trebelge.closed import refuse_closed
from trebelge.notes import automatic_notes, ebelge_notes
from trebelge.outgoing.order_lines import latest_delivery_dates, order_line_references, order_on_top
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

from trebelge.outgoing import hks, idis
from trebelge.scenarios import (
    DESPATCH_PROFILE,
    DESPATCH_TYPE,
    EIRSALIYE,
    PRINTED_DESPATCH_TYPE,
    PRINTED_DOCUMENT_TYPE,
    check_profile,
    printed_despatch_problem,
)

UNNAMED_PERSON = "11111111111"
# GİB: Turkish plate = province code 01-81, letters, digits.
TURKISH_PLATE = re.compile(r"^(0[1-9]|[1-7][0-9]|8[01])[A-Z]+[0-9]+$")
FOREIGN_PLATE = re.compile(r"^[A-Z0-9_-]+$")
TCKN = re.compile(r"^[1-9]\d{10}$")
PASSPORT = re.compile(r"^[A-Z0-9]{5,20}$")


def make_ubl_despatch(
    delivery_note: str, despatch_id: str, profile_id: str | None = None, ettn: str | None = None
) -> str:
    """Create the UBL TR Despatch Advice for a submitted Delivery Note and return its UUID (``ettn``
    when given: a despatch sent again keeps its ETTN). The scenario is the one chosen for it
    (trebelge.scenarios.despatch_profile) unless ``profile_id`` is given."""
    from trebelge.scenarios import despatch_profile

    dn: Document = frappe.get_doc("Delivery Note", delivery_note)
    refuse_closed(dn)
    profile_id = profile_id or despatch_profile(dn)
    _check(dn, despatch_id, profile_id)
    despatch = new_despatch(
        dn,
        despatch_id,
        profile_id,
        customer_party=_customer_party(dn),
        customer_contact=delivery_contact(dn),
        shipment=shipment(
            dn,
            delivery_address=dn.shipping_address_name or dn.customer_address,
            despatch_address=dn.get("dispatch_address_name"),
            transporter=dn.transporter,
        ),
        ettn=ettn,
        supplier_identifications=idis.supplier_identifications(dn, profile_id),
    )
    if dn.get("eirsaliye_type") == PRINTED_DESPATCH_TYPE:  # e-İrsaliye of a printed delivery note
        despatch.despatchadvicetypecode = PRINTED_DESPATCH_TYPE
        printed = _insert(
            "UBL TR DocumentReference",
            {"id": dn.printed_despatch_no, "issuedate": str(dn.printed_despatch_date), "documenttype": PRINTED_DOCUMENT_TYPE},
        )
        despatch.append("additionaldocumentreference", {"documentreference": printed})
    top_order = order_on_top(dn)
    if top_order:
        despatch.append("orderreference", {"orderreference": _insert("UBL TR OrderReference", top_order)})
    add_lines(
        despatch,
        dn.items,
        order_line_references(dn.items, orders_on_lines=not despatch.orderreference),
        {} if dn.is_return else latest_delivery_dates(dn.items),
        additional_ids=lambda item: [*hks.item_ids(item, profile_id), *idis.item_ids(item, profile_id)],
    )
    despatch.insert(ignore_permissions=True)
    return despatch.name


def new_despatch(
    source: Document,
    despatch_id: str,
    profile_id: str,
    customer_party: str,
    shipment: str,
    ettn: str | None = None,
    supplier_identifications: list[dict] | tuple = (),
    customer_contact: str | None = None,
) -> Document:
    """Unsaved UBL TR Despatch Advice header for a stock document (Delivery Note, Stock Entry);
    ``supplier_identifications``: more of the sender's PartyIdentification (IDIS: SEVKIYATNO)."""
    return frappe.get_doc(
        {
            "doctype": "UBL TR Despatch Advice",
            "uuid": ettn or str(uuid.uuid4()).upper(),
            "ublversionid": UBL_VERSION,
            "customizationid": CUSTOMIZATION_ID,
            "profileid": profile_id,
            "id": despatch_id,
            "copyindicator": "false",
            "issuedate": source.posting_date,
            "issuetime": _time(source),
            "despatchadvicetypecode": DESPATCH_TYPE,
            "linecountnumeric": len(source.items),
            "despatchsupplierparty": _supplier_party(source, supplier_identifications),
            "deliverycustomerparty": customer_party,
            "deliverycustomercontact": customer_contact,
            "shipment": shipment,
            "note": [{"note": note} for note in ebelge_notes(source, automatic_notes(source))],
        }
    )


def add_lines(
    despatch: Document,
    items: list[Document],
    order_lines: dict[str, str],
    deadlines: dict | None = None,
    additional_ids=None,
) -> None:
    """One DespatchLine per item row. GİB requires an order line: without one, the row's own number.

    A row with an order deadline (``deadlines``: row -> Sales Order row's delivery date) gets a line
    Shipment whose Delivery carries it as LatestDeliveryDate. ``additional_ids``: row -> its
    (ID, schemeID) AdditionalItemIdentification (HKSIRSALIYE: the künye number)."""
    for item in items:
        unit = _unit_code(item)
        values = {
            "id": str(item.idx),
            "deliveredquantity": abs(flt(item.qty)),
            "deliveredquantityunitcode": unit,
            "orderlinereference": order_lines.get(item.name)
            or _record("UBL TR OrderLineReference", {"lineid": str(item.idx)}),
            "item": _item(item, additional_ids=additional_ids(item) if additional_ids else ()),
        }
        note = line_note(item)
        if note:
            values["note"] = [{"note": note}]
        deadline = (deadlines or {}).get(item.name)
        if deadline:
            delivery = _insert("UBL TR Delivery", {"latestdeliverydate": deadline})
            shipment = _insert("UBL TR Shipment", {"id": str(item.idx), "delivery": delivery})
            values["shipment"] = [{"shipment": shipment}]
        line = _insert("UBL TR DespatchLine", values)
        despatch.append(
            "despatchline",
            {"itemname": item.item_name, "delivered": f"{abs(flt(item.qty))} {unit}", "despatchline": line},
        )


def line_note(item: Document) -> str | None:
    """The row's description as the line's Note, when it says more than the item name."""
    from frappe.utils import strip_html

    text = " ".join(strip_html(item.get("description") or "").split())
    return text if text and text != (item.item_name or "").strip() else None


# Checks ------------------------------------------------------------------------------------


def _check(dn: Document, despatch_id: str, profile_id: str) -> None:
    if dn.docstatus != 1:
        frappe.throw(_("{0} onaylanmamış; e-İrsaliyesi oluşturulamaz.").format(dn.name))
    if dn.is_return:
        frappe.throw(_("{0} bir iade; iade için e-İrsaliyeyi malı gönderen düzenler.").format(dn.name))
    check_profile(profile_id, EIRSALIYE)
    problem = printed_despatch_problem(dn)
    if problem:
        frappe.throw(problem)
    hks.check(dn, profile_id)
    idis.check(dn, profile_id)
    check_number(dn, despatch_id)
    tax_id = (frappe.db.get_value("Customer", dn.customer, "tax_id") or "").strip()
    if tax_id == UNNAMED_PERSON and not dn.get("contact_person"):
        frappe.throw(
            _(
                "{0}: isimsiz müşteriye (11111111111) irsaliyede alıcı kişi seçilmeli. Alıcısı sevk "
                "anında bilinmeyen sıcak satış, araca stok transferi ile \"Muhtelif Müşteriler\" "
                "(5555555555) e-İrsaliyesi olarak gönderilir (GİB e-İrsaliye Kılavuzu 8, 15.37)."
            ).format(dn.name)
        )
    check_transport(dn)


def check_number(source: Document, despatch_id: str) -> None:
    if not INVOICE_ID.match(despatch_id or "") or despatch_id[3:7] != str(source.posting_date)[:4]:
        frappe.throw(
            _("İrsaliye numarası {0} geçersiz: 3 karakter, irsaliye yılı ve 9 haneli sıra olmalı.").format(
                despatch_id
            )
        )


def check_transport(source: Document) -> None:
    if not source.get("transporter") and not source.get("driver"):
        frappe.throw(
            _("{0}: GİB e-İrsaliyede taşıyıcı (Transporter) veya şoför (Driver) ister.").format(source.name)
        )
    if source.get("driver") and not source.get("vehicle_no"):
        frappe.throw(_("{0}: şoför girilen irsaliyede araç plakası (Vehicle No) zorunlu.").format(source.name))


# Shipment ----------------------------------------------------------------------------------


def shipment(
    source: Document, delivery_address: str | None, despatch_address: str | None, transporter: str | None
) -> str:
    """Shipment: delivery and despatch addresses, carrier and/or driver with plate."""
    if not delivery_address:
        frappe.throw(_("{0}: teslimat adresi seçilmemiş.").format(source.name))
    despatch = {"actualdespatchdate": source.posting_date, "actualdespatchtime": _time(source)}
    if despatch_address:
        despatch["despatchaddress"] = _address(despatch_address, _("Sevk adresi"))
    delivery = {
        "deliveryaddress": _address(delivery_address, _("Teslimat adresi")),
        "despatch": _insert("UBL TR Despatch", despatch),
    }
    if transporter:
        delivery["carrierparty"] = _carrier_party(transporter)
    # The carrier's waybill (LR) number and date, when the delivery note has them.
    if (source.get("lr_no") or "").strip():
        delivery["trackingid"] = source.lr_no.strip()
    if source.get("lr_date"):
        delivery["actualdeliverydate"] = source.lr_date
    values = {"id": "1", "delivery": _insert("UBL TR Delivery", delivery), **_weights(source)}
    stage = _shipment_stage(source) if source.get("driver") else None
    if source.get("gib_transport_mode"):
        if stage:
            frappe.db.set_value("UBL TR ShipmentStage", stage, "transportmodecode", source.gib_transport_mode)
        else:
            stage = _insert("UBL TR ShipmentStage", {"transportmodecode": source.gib_transport_mode})
    if stage:
        values["shipmentstage"] = [{"shipmentstage": stage}]
    unit = _handling_unit(source)
    if unit:
        values["transporthandlingunit"] = [{"transporthandlingunit": unit}]
    return _insert("UBL TR Shipment", values)


def _weight_unit(uoms: set) -> str | None:
    """The GİB unit code of the one UOM ``uoms`` share; None when they differ or it is bound to none."""
    uoms = {uom for uom in uoms if uom}
    if len(uoms) != 1:
        return None
    return code_for("UBL TR Unitcodes", "UOM", uoms.pop())


def packing_slips(source: Document) -> list[frappe._dict]:
    """The submitted Packing Slips of a Delivery Note, by case number."""
    if source.doctype != "Delivery Note":
        return []
    return frappe.get_all(
        "Packing Slip",
        filters={"delivery_note": source.name, "docstatus": 1},
        fields=["name", "from_case_no", "to_case_no", "gross_weight_pkg", "gross_weight_uom"],
        order_by="from_case_no",
    )


def _weights(source: Document) -> dict:
    """Shipment weights: net = the Delivery Note's Total Net Weight in its rows' weight UOM, gross =
    the sum of its Packing Slips' gross weights. A weight whose UOM differs between rows or slips,
    or is bound to no GİB unit code (GİB Kod Listeleri → Birim), is not written."""
    values = {}
    net = flt(source.get("total_net_weight"))
    unit = net and _weight_unit({row.get("weight_uom") for row in source.items if flt(row.get("total_weight"))})
    if net and unit:
        values.update(netweightmeasure=net, netweightmeasureunitcode=unit)
    slips = packing_slips(source)
    gross = sum(flt(slip.gross_weight_pkg) for slip in slips)
    unit = gross and _weight_unit({slip.gross_weight_uom for slip in slips})
    if gross and unit:
        values.update(grossweightmeasure=gross, grossweightmeasureunitcode=unit)
    return values


def _handling_unit(source: Document) -> str | None:
    """TransportHandlingUnit: one ActualPackage per Packing Slip (ID its case numbers, Quantity how
    many cases) and the trailer plate (TransportEquipment, schemeID DORSEPLAKA)."""
    packages = []
    for slip in packing_slips(source):
        first, last = int(slip.from_case_no or 0), int(slip.to_case_no or slip.from_case_no or 0)
        packages.append(
            _insert(
                "UBL TR Package",
                {"id": str(first) if last <= first else f"{first}-{last}", "quantity": max(last - first + 1, 1)},
            )
        )
    plate = re.sub(r"[\s-]", "", source.get("gib_trailer_plate") or "").upper()
    equipment = []
    if plate:
        if not (TURKISH_PLATE.match(plate) or FOREIGN_PLATE.match(plate)):
            frappe.throw(_("{0}: dorse plakası {1} geçersiz.").format(source.name, source.gib_trailer_plate))
        equipment.append(_record("UBL TR TransportEquipment", {"id": plate, "schemeid": "DORSEPLAKA"}))
    if not packages and not equipment:
        return None
    return _insert(
        "UBL TR TransportHandlingUnit",
        {
            "actualpackage": [{"package": package} for package in packages],
            "transportequipment": [{"transportequipment": item} for item in equipment],
        },
    )


def delivery_contact(source: Document) -> str | None:
    """DeliveryCustomerParty/DeliveryContact: the Delivery Note's contact person with their mobile
    and e-mail; None without a contact person."""
    if not source.get("contact_person"):
        return None
    name = (source.get("contact_display") or source.contact_person).strip()
    return _record(
        "UBL TR Contact",
        {"contactname": name, "telephone": source.get("contact_mobile") or None, "electronicmail": source.get("contact_email") or None},
    )


def _carrier_party(transporter: str) -> str:
    from frappe.contacts.doctype.address.address import get_default_address

    from trebelge.party import supplier_address

    supplier = frappe.get_cached_doc("Supplier", transporter)
    label = _("Taşıyıcı {0}").format(transporter)
    address = supplier_address(transporter) or get_default_address("Supplier", transporter)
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
    """Driver and plate of a Delivery Note, or of a Stock Entry (trebelge's custom fields)."""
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


def _time(source: Document) -> str:
    return get_time(source.posting_time).strftime("%H:%M:%S")
