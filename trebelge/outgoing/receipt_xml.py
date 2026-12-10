# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""UBL TR Receipt Advice records -> UBL-TR 1.2.1 ReceiptAdvice XML (unsigned).

Element order follows GİB's UBL-ReceiptAdvice-2.1.xsd; parties and signature are written as
for invoices. Validate with ``invoice_xml.validate_unsigned``.
"""

from __future__ import annotations

import frappe
from lxml import etree

from trebelge.outgoing.invoice_xml import (
    NS_CAC,
    NS_CBC,
    NS_EXT,
    NS_XSI,
    _cac,
    _cbc,
    _date,
    _number,
    _order_line_reference,
    _order_reference,
    _party,
    _signature,
    _sub,
    _time,
)

NS_RECEIPT = "urn:oasis:names:specification:ubl:schema:xsd:ReceiptAdvice-2"
NSMAP = {None: NS_RECEIPT, "cac": NS_CAC, "cbc": NS_CBC, "ext": NS_EXT, "xsi": NS_XSI}
SCHEMA_LOCATION = f"{NS_RECEIPT} UBL-ReceiptAdvice-2.1.xsd"


def receipt_xml(receipt_name: str) -> bytes:
    """Unsigned UBL-TR ReceiptAdvice XML of a UBL TR Receipt Advice."""
    doc = frappe.get_doc("UBL TR Receipt Advice", receipt_name)
    root = etree.Element(f"{{{NS_RECEIPT}}}ReceiptAdvice", nsmap=NSMAP)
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
        ("ReceiptAdviceTypeCode", doc.receiptadvicetypecode),
    ):
        _cbc(root, tag, value)
    for note in doc.note:
        _cbc(root, "Note", note.note)
    _cbc(root, "LineCountNumeric", doc.linecountnumeric)
    for row in doc.get("orderreference") or []:
        _order_reference(root, row.orderreference)

    reference = frappe.get_doc("UBL TR DocumentReference", doc.despatchdocumentreference)
    element = _cac(root, "DespatchDocumentReference")
    _cbc(element, "ID", reference.id)
    _cbc(element, "IssueDate", _date(reference.issuedate))

    customer = frappe.get_doc("UBL TR Party", doc.deliverycustomerparty)
    _signature(root, customer)
    _party(_cac(root, "DeliveryCustomerParty"), customer)
    _party(_cac(root, "DespatchSupplierParty"), frappe.get_doc("UBL TR Party", doc.despatchsupplierparty))

    for row in doc.receiptline:
        _receipt_line(root, row.receiptline)

    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def _receipt_line(parent: etree._Element, name: str) -> None:
    line = frappe.get_doc("UBL TR ReceiptLine", name)
    element = _cac(parent, "ReceiptLine")
    _cbc(element, "ID", line.id)
    for tag, field in (
        ("ReceivedQuantity", "receivedquantity"),
        ("ShortQuantity", "shortquantity"),
        ("RejectedQuantity", "rejectedquantity"),
    ):
        if line.get(f"{field}unitcode"):
            _cbc(element, tag, _number(line.get(field), 6), unitCode=line.get(f"{field}unitcode"))
    for reason in line.rejectreason:
        _cbc(element, "RejectReason", reason.note)
    if line.oversupplyquantityunitcode:
        _cbc(element, "OversupplyQuantity", _number(line.oversupplyquantity, 6), unitCode=line.oversupplyquantityunitcode)
    _cbc(element, "ReceivedDate", _date(line.receiveddate))
    if line.orderlinereference:
        _order_line_reference(element, line.orderlinereference)
    if line.despatchlinereference:
        reference = frappe.get_doc("UBL TR LineReference", line.despatchlinereference)
        _cbc(_cac(element, "DespatchLineReference"), "LineID", reference.lineid)
    item = frappe.get_doc("UBL TR Item", line.item)
    element_item = _cac(element, "Item")
    _cbc(element_item, "Description", item.description)
    _cbc(element_item, "Name", item.itemname)
    if item.sellersitemid:
        _cbc(_cac(element_item, "SellersItemIdentification"), "ID", item.sellersitemid)
