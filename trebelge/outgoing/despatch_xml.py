# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""UBL TR Despatch Advice records -> UBL-TR 1.2.1 DespatchAdvice XML (unsigned).

Element order follows GİB's UBL-DespatchAdvice-2.1.xsd. Signature, parties, addresses and the
embedded visual template (XSLT) are written as for invoices (``invoice_xml``); validate the
result with ``invoice_xml.validate_unsigned``.
"""

from __future__ import annotations

import frappe
from lxml import etree

from trebelge.outgoing.invoice_xml import (
    NS_CAC,
    NS_CBC,
    NS_EXT,
    NS_XSI,
    _address,
    _cac,
    _cbc,
    _date,
    _order_line_reference,
    _order_reference,
    _embedded_xslt,
    item_element,
    _number,
    _party,
    _signature,
    _sub,
    _time,
)

NS_DESPATCH = "urn:oasis:names:specification:ubl:schema:xsd:DespatchAdvice-2"
NSMAP = {None: NS_DESPATCH, "cac": NS_CAC, "cbc": NS_CBC, "ext": NS_EXT, "xsi": NS_XSI}
SCHEMA_LOCATION = f"{NS_DESPATCH} UBL-DespatchAdvice-2.1.xsd"


def despatch_xml(despatch_name: str, xslt: bytes | None = None) -> bytes:
    """Unsigned UBL-TR DespatchAdvice XML of a UBL TR Despatch Advice, with ``xslt`` embedded."""
    doc = frappe.get_doc("UBL TR Despatch Advice", despatch_name)
    root = etree.Element(f"{{{NS_DESPATCH}}}DespatchAdvice", nsmap=NSMAP)
    root.set(f"{{{NS_XSI}}}schemaLocation", SCHEMA_LOCATION)
    _sub(_sub(_sub(root, "ext", "UBLExtensions"), "ext", "UBLExtension"), "ext", "ExtensionContent")

    for tag, value in (
        ("UBLVersionID", doc.ublversionid),
        ("CustomizationID", doc.customizationid),
        ("ProfileID", doc.profileid),
        ("ID", doc.id),
        ("CopyIndicator", doc.copyindicator),
        ("UUID", doc.uuid),
        ("IssueDate", _date(doc.issuedate)),
        ("IssueTime", _time(doc.issuetime)),
        ("DespatchAdviceTypeCode", doc.despatchadvicetypecode),
    ):
        _cbc(root, tag, value)
    for note in doc.note:
        _cbc(root, "Note", note.note)
    _cbc(root, "LineCountNumeric", doc.linecountnumeric)
    for row in doc.orderreference:
        _order_reference(root, row.orderreference)
    for row in doc.additionaldocumentreference:  # a printed delivery note (MATBUDAN)
        _printed_reference(root, row.documentreference)

    if xslt:
        _embedded_xslt(root, doc, xslt)

    supplier = frappe.get_doc("UBL TR Party", doc.despatchsupplierparty)
    _signature(root, supplier)
    _party(_cac(root, "DespatchSupplierParty"), supplier)
    customer = _cac(root, "DeliveryCustomerParty")
    _party(customer, frappe.get_doc("UBL TR Party", doc.deliverycustomerparty))
    if doc.get("deliverycustomercontact"):
        _delivery_contact(customer, doc.deliverycustomercontact)
    _shipment(root, doc.shipment)
    for row in doc.despatchline:
        _despatch_line(root, row.despatchline)

    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def _printed_reference(parent: etree._Element, name: str) -> None:
    reference = frappe.get_doc("UBL TR DocumentReference", name)
    element = _cac(parent, "AdditionalDocumentReference")
    _cbc(element, "ID", reference.id)
    _cbc(element, "IssueDate", _date(reference.issuedate))
    _cbc(element, "DocumentType", reference.documenttype)


def _shipment(parent: etree._Element, name: str) -> None:
    shipment = frappe.get_doc("UBL TR Shipment", name)
    element = _cac(parent, "Shipment")
    _cbc(element, "ID", shipment.id)
    for tag, field in (("GrossWeightMeasure", "grossweightmeasure"), ("NetWeightMeasure", "netweightmeasure")):
        if shipment.get(field):
            _cbc(element, tag, _number(shipment.get(field), 3), unitCode=shipment.get(f"{field}unitcode"))
    for row in shipment.shipmentstage:
        stage = frappe.get_doc("UBL TR ShipmentStage", row.shipmentstage)
        element_stage = _cac(element, "ShipmentStage")
        _cbc(element_stage, "TransportModeCode", stage.transportmodecode)
        if stage.transportmeans:
            means = frappe.get_doc("UBL TR TransportMeans", stage.transportmeans)
            if means.roadtransport:
                road = frappe.get_doc("UBL TR RoadTransport", means.roadtransport)
                _cbc(
                    _cac(_cac(element_stage, "TransportMeans"), "RoadTransport"),
                    "LicensePlateID",
                    road.licenseplateid,
                    schemeID=road.schemeid,
                )
        for driver in stage.driverperson:
            person = frappe.get_doc("UBL TR Person", driver.person)
            element_person = _cac(element_stage, "DriverPerson")
            _cbc(element_person, "FirstName", person.firstname)
            _cbc(element_person, "FamilyName", person.familyname)
            _cbc(element_person, "NationalityID", person.nationalityid)

    delivery = frappe.get_doc("UBL TR Delivery", shipment.delivery)
    element_delivery = _cac(element, "Delivery")
    _cbc(element_delivery, "ActualDeliveryDate", _date(delivery.actualdeliverydate))
    _cbc(element_delivery, "TrackingID", delivery.trackingid)
    if delivery.deliveryaddress:
        _address(_cac(element_delivery, "DeliveryAddress"), delivery.deliveryaddress)
    if delivery.carrierparty:
        _carrier(element_delivery, delivery.carrierparty)
    despatch = frappe.get_doc("UBL TR Despatch", delivery.despatch)
    element_despatch = _cac(element_delivery, "Despatch")
    _cbc(element_despatch, "ActualDespatchDate", _date(despatch.actualdespatchdate))
    _cbc(element_despatch, "ActualDespatchTime", _time(despatch.actualdespatchtime))
    if despatch.despatchaddress:
        _address(_cac(element_despatch, "DespatchAddress"), despatch.despatchaddress)
    for row in shipment.get("transporthandlingunit") or []:
        _handling_unit(element, row.transporthandlingunit)


def _handling_unit(parent: etree._Element, name: str) -> None:
    """TransportHandlingUnit: its trailer plates (TransportEquipment) and packages (ActualPackage),
    in UBL 2.1's order."""
    unit = frappe.get_doc("UBL TR TransportHandlingUnit", name)
    element = _cac(parent, "TransportHandlingUnit")
    for row in unit.actualpackage:
        package = frappe.get_doc("UBL TR Package", row.package)
        element_package = _cac(element, "ActualPackage")
        _cbc(element_package, "ID", package.id)
        _cbc(element_package, "Quantity", _number(package.quantity, 0))
    for row in unit.transportequipment:
        equipment = frappe.get_doc("UBL TR TransportEquipment", row.transportequipment)
        _cbc(_cac(element, "TransportEquipment"), "ID", equipment.id, schemeID=equipment.schemeid)


def _delivery_contact(parent: etree._Element, name: str) -> None:
    contact = frappe.get_doc("UBL TR Contact", name)
    element = _cac(parent, "DeliveryContact")
    _cbc(element, "Name", contact.contactname)
    _cbc(element, "Telephone", contact.telephone)
    _cbc(element, "ElectronicMail", contact.electronicmail)


def _carrier(parent: etree._Element, name: str) -> None:
    """CarrierParty is a PartyType itself (no cac:Party wrapper)."""
    wrapper = etree.Element("wrapper")
    _party(wrapper, frappe.get_doc("UBL TR Party", name))
    party = wrapper[0]
    party.tag = f"{{{NS_CAC}}}CarrierParty"
    parent.append(party)


def _despatch_line(parent: etree._Element, name: str) -> None:
    line = frappe.get_doc("UBL TR DespatchLine", name)
    element = _cac(parent, "DespatchLine")
    _cbc(element, "ID", line.id)
    for note in line.get("note") or []:
        _cbc(element, "Note", note.note)
    _cbc(element, "DeliveredQuantity", _number(line.deliveredquantity, 6), unitCode=line.deliveredquantityunitcode)
    _order_line_reference(element, line.orderlinereference)
    item_element(element, line.item)
    for row in line.get("shipment") or []:
        _line_shipment(element, row.shipment)


def _line_shipment(parent: etree._Element, name: str) -> None:
    """A line's Shipment: its Delivery's order deadline (LatestDeliveryDate)."""
    shipment = frappe.get_doc("UBL TR Shipment", name)
    element = _cac(parent, "Shipment")
    _cbc(element, "ID", shipment.id)
    if shipment.delivery:
        delivery = frappe.get_doc("UBL TR Delivery", shipment.delivery)
        _cbc(_cac(element, "Delivery"), "LatestDeliveryDate", _date(delivery.latestdeliverydate))
