# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""UBL TR Invoice records -> UBL-TR 1.2.1 Invoice XML (unsigned).

Element order follows GİB's UBL-Invoice-2.1.xsd. ``ext:UBLExtensions/.../ext:ExtensionContent``
is left empty: the integrator puts the e-signature there. ``validate_unsigned`` therefore treats
exactly that XSD error as expected; every other XSD or schematron finding is an error.

``cac:Signature`` is not stored; it is derived from the supplier party (GİB requires the
signer's VKN/TCKN and address), with the integrator's signature referenced as ``#Signature``.

The visual template (XSLT) is embedded the way GİB's UBL-TR 1.2.1 samples do it:
``cac:AdditionalDocumentReference`` with ``cbc:DocumentType`` = ``XSLT`` and the stylesheet as
a Base64 ``EmbeddedDocumentBinaryObject`` (``mimeCode`` application/xml, UTF-8).
"""

from __future__ import annotations

import base64
import re
from decimal import Decimal

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_time, getdate
from lxml import etree

from trebelge.gib_validation import GIB_DIR, Finding, validate_schematron, validate_xsd
from trebelge.precision import amount_precision, quantity_precision, unit_precision

NS_INVOICE = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
NS_CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
NS_CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
NS_EXT = "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2"
NS_XSI = "http://www.w3.org/2001/XMLSchema-instance"
NSMAP = {None: NS_INVOICE, "cac": NS_CAC, "cbc": NS_CBC, "ext": NS_EXT, "xsi": NS_XSI}
SCHEMA_LOCATION = f"{NS_INVOICE} UBL-Invoice-2.1.xsd"
SIGNATURE_URI = "#Signature"
EARCHIVE_PROFILE = "EARSIVFATURA"


def invoice_xml(invoice_name: str, xslt: bytes | None = None) -> bytes:
    """Unsigned UBL-TR Invoice XML of a UBL TR Invoice record, with ``xslt`` embedded if given."""
    inv = frappe.get_doc("UBL TR Invoice", invoice_name)
    root = etree.Element(f"{{{NS_INVOICE}}}Invoice", nsmap=NSMAP)
    root.set(f"{{{NS_XSI}}}schemaLocation", SCHEMA_LOCATION)
    _sub(_sub(_sub(root, "ext", "UBLExtensions"), "ext", "UBLExtension"), "ext", "ExtensionContent")

    for tag, value in (
        ("UBLVersionID", inv.ublversionid),
        ("CustomizationID", inv.customizationid),
        ("ProfileID", inv.profileid),
        ("ID", inv.id),
        ("CopyIndicator", inv.copyindicator),
        ("UUID", inv.uuid),
        ("IssueDate", _date(inv.issuedate)),
        ("IssueTime", _time(inv.issuetime)),
        ("InvoiceTypeCode", inv.invoicetypecode),
    ):
        _cbc(root, tag, value)
    for note in inv.note:
        _cbc(root, "Note", note.note)
    _cbc(root, "DocumentCurrencyCode", inv.documentcurrencycode)
    _cbc(root, "AccountingCost", inv.get("accountingcost"))  # SGK: İlave Fatura Tipi
    _cbc(root, "LineCountNumeric", inv.linecountnumeric)
    if inv.get("startdate") or inv.get("enddate"):
        # The period the invoice covers (SGK: Dönem; SARJ / SARJANLIK: the charging, with times).
        period = _cac(root, "InvoicePeriod")
        _cbc(period, "StartDate", _date(inv.startdate))
        _cbc(period, "StartTime", _time(inv.get("starttime")))
        _cbc(period, "EndDate", _date(inv.enddate))
        _cbc(period, "EndTime", _time(inv.get("endtime")))

    if inv.orderreference:
        _order_reference(root, inv.orderreference)
    for row in inv.billingreference:
        reference = frappe.get_doc("UBL TR BillingReference", row.billingreference)
        if reference.invoice:
            _document_reference(_cac(root, "BillingReference"), "InvoiceDocumentReference", reference.invoice)
    for row in inv.despatchdocumentreference:
        reference = frappe.get_doc("UBL TR DocumentReference", row.documentreference)
        element = _cac(root, "DespatchDocumentReference")
        _cbc(element, "ID", reference.id)
        _cbc(element, "IssueDate", _date(reference.issuedate))

    for row in inv.get("contractdocumentreference") or []:
        # The investment incentive certificate: ID schemeID="YTBNO" and its date.
        reference = frappe.get_doc("UBL TR DocumentReference", row.documentreference)
        element = _cac(root, "ContractDocumentReference")
        _cbc(element, "ID", reference.id, **({"schemeID": reference.idschemeid} if reference.get("idschemeid") else {}))
        _cbc(element, "IssueDate", _date(reference.issuedate))
    if xslt:
        _embedded_xslt(root, inv, xslt)
    for row in inv.additionaldocumentreference:
        reference = frappe.get_doc("UBL TR DocumentReference", row.documentreference)
        element = _cac(root, "AdditionalDocumentReference")
        # schemeID: an ESU report (SARJ: ESURaporID).
        _cbc(element, "ID", reference.id, **({"schemeID": reference.idschemeid} if reference.get("idschemeid") else {}))
        _cbc(element, "IssueDate", _date(reference.issuedate))
        _cbc(element, "DocumentTypeCode", reference.documenttypecode)
        _cbc(element, "DocumentType", reference.documenttype)
        for description in reference.get("documentdescription") or []:
            _cbc(element, "DocumentDescription", description.note)

    supplier = frappe.get_doc("UBL TR Party", inv.accountingsupplierparty)
    _signature(root, supplier)
    _party(_cac(root, "AccountingSupplierParty"), supplier)
    _party(_cac(root, "AccountingCustomerParty"), frappe.get_doc("UBL TR Party", inv.accountingcustomerparty))
    if inv.get("buyercustomerparty"):
        _party(_cac(root, "BuyerCustomerParty"), frappe.get_doc("UBL TR Party", inv.buyercustomerparty))
    if inv.get("taxrepresentativeparty"):
        # A PartyType itself, not a wrapper (tax-free invoices: the intermediary institution).
        _party(root, frappe.get_doc("UBL TR Party", inv.taxrepresentativeparty), tag="TaxRepresentativeParty")

    for row in inv.delivery:
        _delivery(root, row.delivery)
    for row in inv.paymentmeans:
        means = frappe.get_doc("UBL TR PaymentMeans", row.paymentmeans)
        element = _cac(root, "PaymentMeans")
        _cbc(element, "PaymentMeansCode", means.paymentmeanscode)
        _cbc(element, "PaymentDueDate", _date(means.paymentduedate))
        _cbc(element, "InstructionNote", means.instructionnote)
        if means.payeefinancialaccount:
            account = frappe.get_doc("UBL TR FinancialAccount", means.payeefinancialaccount)
            payee = _cac(element, "PayeeFinancialAccount")
            _cbc(payee, "ID", account.id)
            _cbc(payee, "CurrencyCode", account.currencycode)
            _cbc(payee, "PaymentNote", account.paymentnote)
            if account.financialinstitutionbranch:
                branch = frappe.get_doc("UBL TR Branch", account.financialinstitutionbranch)
                branch_element = _cac(payee, "FinancialInstitutionBranch")
                _cbc(branch_element, "Name", branch.branchname)
                if branch.financialinstitution:
                    _cbc(_cac(branch_element, "FinancialInstitution"), "Name", branch.financialinstitution)
    if inv.paymentterms:
        terms = frappe.get_doc("UBL TR PaymentTerms", inv.paymentterms)
        element = _cac(root, "PaymentTerms")
        _cbc(element, "Note", terms.note)
        _cbc(element, "PaymentDueDate", _date(terms.paymentduedate))
    for row in inv.get("allowancecharge") or []:
        _allowance_charge(root, row.allowancecharge)
    if inv.pricingsourcecurrencycode:
        element = _cac(root, "PricingExchangeRate")
        _cbc(element, "SourceCurrencyCode", inv.pricingsourcecurrencycode)
        _cbc(element, "TargetCurrencyCode", inv.pricingtargetcurrencycode)
        _cbc(element, "CalculationRate", _number(inv.pricingcalculationrate, unit_precision()))
        _cbc(element, "Date", _date(inv.pricingcurrencydate))

    for row in inv.taxtotal:
        _tax_total(root, row.taxtotal)
    for row in inv.withholdingtaxtotal:
        _tax_total(root, row.taxtotal, tag="WithholdingTaxTotal")

    totals = _cac(root, "LegalMonetaryTotal")
    for tag, field in (
        ("LineExtensionAmount", "lineextensionamount"),
        ("TaxExclusiveAmount", "taxexclusiveamount"),
        ("TaxInclusiveAmount", "taxinclusiveamount"),
        ("AllowanceTotalAmount", "allowancetotalamount"),
        ("PayableRoundingAmount", "payableroundingamount"),
        ("PayableAmount", "payableamount"),
    ):
        optional = tag in ("AllowanceTotalAmount", "PayableRoundingAmount")
        if optional and not flt(inv.get(field)):
            continue
        _amount(totals, tag, inv.get(field), inv.get(f"{field}currencyid"))

    for row in inv.invoicelinesummary:
        _invoice_line(root, row.invoiceline)

    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def validate_unsigned(xml: bytes, profile_id: str) -> tuple[list[Finding], list[Finding]]:
    """(errors, expected) for XML that the integrator has not signed yet."""
    errors, expected = [], []
    for finding in validate_xsd(xml):
        (expected if _is_signature_placeholder(finding) else errors).append(finding)
    errors += validate_schematron(xml, earchive=profile_id == EARCHIVE_PROFILE)
    return errors, expected


# GİB: images inside the XSLT must not exceed 60 KB each; an envelope/request must stay under
# 5 MB, so the template is held well below that to leave room for the invoice itself.
XSLT_IMAGE_LIMIT = 60 * 1024
XSLT_SIZE_LIMIT = 1024 * 1024
_XSL = "http://www.w3.org/1999/XSL/Transform"
_DATA_IMAGE = re.compile(rb"data:image/[A-Za-z0-9.+-]+;base64,([A-Za-z0-9+/=\s]+)")


def check_xslt(xslt: bytes) -> list[str]:
    """Problems that keep a visual template (XSLT) from being embedded; empty when it is fine."""
    if len(xslt) > XSLT_SIZE_LIMIT:
        return [_("Şablon {0} KB; en fazla {1} KB olabilir.").format(len(xslt) // 1024, XSLT_SIZE_LIMIT // 1024)]
    try:
        root = etree.fromstring(xslt, etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))
    except etree.XMLSyntaxError as e:
        return [_("Şablon geçerli bir XML değil: {0}").format(e)]
    if etree.QName(root).namespace != _XSL or etree.QName(root).localname not in ("stylesheet", "transform"):
        return [_("Dosya bir XSLT şablonu değil.")]
    problems = []
    for number, match in enumerate(_DATA_IMAGE.finditer(xslt), start=1):
        size = len(base64.b64decode(re.sub(rb"\s", b"", match.group(1)), validate=False))
        if size > XSLT_IMAGE_LIMIT:
            problems.append(
                _("Şablondaki {0}. görsel {1} KB; GİB sınırı {2} KB.").format(
                    number, size // 1024, XSLT_IMAGE_LIMIT // 1024
                )
            )
    return problems


# GİB's standard visual templates: the invoice one from the UBL-TR 1.2.1 package, the despatch
# one taken from the package's e-İrsaliye sample (IDIS_Irsaliye.xml). See gib/README.md.
_GIB_TEMPLATES = {"invoice": "fatura.xslt", "despatch": "irsaliye.xslt"}


def gib_default_xslt(document: str) -> bytes:
    """GİB's standard visual template for ``document`` ("invoice" or "despatch")."""
    return (GIB_DIR / "xslt" / _GIB_TEMPLATES[document]).read_bytes()


def _is_signature_placeholder(finding: Finding) -> bool:
    return "ExtensionContent" in finding.message and "Missing child element" in finding.message


# Parts ----------------------------------------------------------------------------------------


def _embedded_xslt(root: etree._Element, inv: Document, xslt: bytes) -> None:
    reference = _cac(root, "AdditionalDocumentReference")
    _cbc(reference, "ID", inv.uuid)
    _cbc(reference, "IssueDate", _date(inv.issuedate))
    _cbc(reference, "DocumentType", "XSLT")
    _cbc(
        _cac(reference, "Attachment"),
        "EmbeddedDocumentBinaryObject",
        base64.b64encode(xslt).decode("ascii"),
        characterSetCode="UTF-8",
        encodingCode="Base64",
        filename=f"{inv.id}.xslt",
        mimeCode="application/xml",
    )



def _signature(root: etree._Element, supplier: Document) -> None:
    identification = supplier.partyidentification[0]
    signature = _cac(root, "Signature")
    _cbc(signature, "ID", identification.id, schemeID="VKN_TCKN")
    signatory = _cac(signature, "SignatoryParty")
    _cbc(_cac(signatory, "PartyIdentification"), "ID", identification.id, schemeID=identification.schemeid)
    _address(_cac(signatory, "PostalAddress"), supplier.postaladdress)
    _cbc(_cac(_cac(signature, "DigitalSignatureAttachment"), "ExternalReference"), "URI", SIGNATURE_URI)


def _party(parent: etree._Element, party: Document, tag: str = "Party") -> None:
    element = _cac(parent, tag)
    if party.websiteuri:
        _cbc(element, "WebsiteURI", party.websiteuri)
    for identification in party.partyidentification:
        _cbc(_cac(element, "PartyIdentification"), "ID", identification.id, schemeID=identification.schemeid)
    if party.partyname:
        _cbc(_cac(element, "PartyName"), "Name", party.partyname)
    _address(_cac(element, "PostalAddress"), party.postaladdress)
    if party.taxschemename:
        _cbc(_cac(_cac(element, "PartyTaxScheme"), "TaxScheme"), "Name", party.taxschemename)
    for row in party.get("partylegalentity") or []:
        entity = frappe.get_doc("UBL TR PartyLegalEntity", row.partylegalentity)
        element_entity = _cac(element, "PartyLegalEntity")
        _cbc(element_entity, "RegistrationName", entity.registrationname)
        _cbc(element_entity, "CompanyID", entity.companyid)
    _contact(element, party)
    if party.person:
        person = frappe.get_doc("UBL TR Person", party.person)
        element_person = _cac(element, "Person")
        _cbc(element_person, "FirstName", person.firstname)
        _cbc(element_person, "FamilyName", person.familyname)
        _cbc(element_person, "NationalityID", person.nationalityid)
        if person.get("documentreference"):
            # The passport of a tax-free buyer (IdentityDocumentReference: ID and IssueDate).
            reference = frappe.get_doc("UBL TR DocumentReference", person.documentreference)
            element_reference = _cac(element_person, "IdentityDocumentReference")
            _cbc(element_reference, "ID", reference.id)
            _cbc(element_reference, "IssueDate", _date(reference.issuedate))


def _address(element: etree._Element, address_name: str) -> None:
    address = frappe.get_doc("UBL TR Address", address_name)
    _cbc(element, "ID", address.id)
    _cbc(element, "Postbox", address.postbox)
    _cbc(element, "Room", address.room)
    _cbc(element, "StreetName", address.streetname)
    _cbc(element, "BlockName", address.blockname)
    _cbc(element, "BuildingName", address.buildingname)
    for row in address.buildingnumber:
        _cbc(element, "BuildingNumber", row.buildingnumber)
    _cbc(element, "CitySubdivisionName", address.citysubdivisionname)
    _cbc(element, "CityName", address.cityname)
    _cbc(element, "PostalZone", address.postalzone)
    _cbc(element, "Region", address.region)
    _cbc(element, "District", address.district)
    if not address.country:
        # Required by UBL-TR; a received address whose country could not be read has none.
        place = ", ".join(part for part in (address.streetname, address.citysubdivisionname, address.cityname) if part)
        frappe.throw(_("Adreste ülke yok ya da GİB ülke listesinde bulunamadı: {0}.").format(place or address.name), title=_("e-Belge"))
    country = frappe.get_doc("UBL TR Country", address.country)
    element_country = _cac(element, "Country")
    _cbc(element_country, "IdentificationCode", country.identificationcode)
    _cbc(element_country, "Name", country.countryname or country.identificationcode)


def _contact(element: etree._Element, party) -> None:
    """cac:Contact of a party: telephone, fax and e-mail, in UBL 2.1's order; none when all are empty."""
    if not party.contact:
        return
    contact = frappe.get_doc("UBL TR Contact", party.contact)
    if contact.telephone or contact.get("telefax") or contact.electronicmail:
        element_contact = _cac(element, "Contact")
        _cbc(element_contact, "Telephone", contact.telephone)
        _cbc(element_contact, "Telefax", contact.get("telefax"))
        _cbc(element_contact, "ElectronicMail", contact.electronicmail)


def _document_reference(parent: etree._Element, tag: str, name: str) -> None:
    reference = frappe.get_doc("UBL TR DocumentReference", name)
    element = _cac(parent, tag)
    _cbc(element, "ID", reference.id)
    _cbc(element, "IssueDate", _date(reference.issuedate))
    _cbc(element, "DocumentTypeCode", reference.documenttypecode)


def _tax_total(parent: etree._Element, name: str, tag: str = "TaxTotal") -> None:
    total = frappe.get_doc("UBL TR TaxTotal", name)
    element = _cac(parent, tag)
    _amount(element, "TaxAmount", total.taxamount, total.taxamountcurrencyid)
    for row in total.taxsubtotal:
        _tax_subtotal(element, row.taxsubtotal)


def _tax_subtotal(parent: etree._Element, name: str) -> None:
    subtotal = frappe.get_doc("UBL TR TaxSubtotal", name)
    element = _cac(parent, "TaxSubtotal")
    _amount(element, "TaxableAmount", subtotal.taxableamount, subtotal.taxableamountcurrencyid)
    _amount(element, "TaxAmount", subtotal.taxamount, subtotal.taxamountcurrencyid)
    # -1: shown, not added to the invoice amounts (the forgone KDV of an investment incentive).
    # Only when set: an empty one reads 0, and other invoices do not carry it.
    if subtotal.get("calculationsequencenumeric"):
        _cbc(element, "CalculationSequenceNumeric", subtotal.calculationsequencenumeric)
    _cbc(element, "Percent", _number(subtotal.percent, 2))
    category = _cac(element, "TaxCategory")
    _cbc(category, "TaxExemptionReasonCode", subtotal.taxexemptionreasoncode)
    _cbc(category, "TaxExemptionReason", subtotal.taxexemptionreason)
    scheme = _cac(category, "TaxScheme")
    _cbc(scheme, "Name", subtotal.taxschemename)
    _cbc(scheme, "TaxTypeCode", subtotal.taxtypecode)


def _line_reference(parent: etree._Element, tag: str, name: str) -> None:
    """A line of another document (an invoice line's e-İrsaliye line): its line ID and the
    document (ID, IssueDate)."""
    reference = frappe.get_doc("UBL TR LineReference", name)
    element = _cac(parent, tag)
    _cbc(element, "LineID", reference.lineid)
    if reference.documentreference:
        _document_reference(element, "DocumentReference", reference.documentreference)


def _order_line_reference(parent: etree._Element, name: str) -> None:
    reference = frappe.get_doc("UBL TR OrderLineReference", name)
    element = _cac(parent, "OrderLineReference")
    _cbc(element, "LineID", reference.lineid)
    _cbc(element, "SalesOrderLineID", reference.salesorderlineid)
    if reference.orderreference:
        _order_reference(element, reference.orderreference)


def _order_reference(parent: etree._Element, name: str) -> None:
    order = frappe.get_doc("UBL TR OrderReference", name)
    element = _cac(parent, "OrderReference")
    _cbc(element, "ID", order.id)
    _cbc(element, "SalesOrderID", order.salesorderid)
    _cbc(element, "IssueDate", _date(order.issuedate))


def _invoice_line(parent: etree._Element, name: str) -> None:
    line = frappe.get_doc("UBL TR InvoiceLine", name)
    currency = line.lineextensionamountcurrencyid
    element = _cac(parent, "InvoiceLine")
    _cbc(element, "ID", line.id)
    _cbc(element, "Note", line.note)
    _cbc(element, "InvoicedQuantity", _number(line.invoicedquantity, quantity_precision()), unitCode=line.invoicedquantityunitcode)
    _amount(element, "LineExtensionAmount", line.lineextensionamount, currency)
    for row in line.get("orderlinereference") or []:
        _order_line_reference(element, row.orderlinereference)
    for row in line.get("despatchlinereference") or []:
        _line_reference(element, "DespatchLineReference", row.linereference)
    for row in line.get("delivery") or []:
        _delivery(element, row.delivery)
    for row in line.allowancecharge:
        _allowance_charge(element, row.allowancecharge)
    if line.taxsubtotals:
        tax_total = _cac(element, "TaxTotal")
        _amount(tax_total, "TaxAmount", line.taxamount, line.taxamountcurrencyid)
        for row in line.taxsubtotals:
            _tax_subtotal(tax_total, row.taxsubtotal)

    item_element(element, line.item)
    _amount(_cac(element, "Price"), "PriceAmount", line.priceamount, line.priceamountcurrencyid, places=unit_precision())


def _allowance_charge(parent: etree._Element, name: str) -> None:
    """A discount (or charge): on a line, or on the whole invoice."""
    charge = frappe.get_doc("UBL TR AllowanceCharge", name)
    element = _cac(parent, "AllowanceCharge")
    _cbc(element, "ChargeIndicator", charge.chargeindicator)
    _cbc(element, "AllowanceChargeReason", charge.allowancechargereason)
    if charge.multiplierfactornumeric:
        # Stored as text; a tiny ratio may read "1e-05", which is not an xs:decimal.
        _cbc(element, "MultiplierFactorNumeric", _number(charge.multiplierfactornumeric, unit_precision()))
    _amount(element, "Amount", charge.amount, charge.amountcurrencyid)
    if charge.baseamount:
        _amount(element, "BaseAmount", charge.baseamount, charge.baseamountcurrencyid)


def item_element(parent: etree._Element, name: str) -> None:
    """cac:Item of a line, the same on every e-Belge (invoice, despatch and receipt advice): what
    the UBL TR Item holds, in UBL 2.1's order (Description, Name, Keyword, BrandName, ModelName,
    the buyer's, seller's and manufacturer's identification, AdditionalItemIdentification,
    OriginCountry, CommodityClassification, ItemInstance)."""
    item = frappe.get_doc("UBL TR Item", name)
    element = _cac(parent, "Item")
    _cbc(element, "Description", item.description)
    _cbc(element, "Name", item.itemname)
    _cbc(element, "Keyword", item.get("keyword"))
    _cbc(element, "BrandName", item.get("brandname"))
    _cbc(element, "ModelName", item.get("modelname"))
    for tag, field in (
        ("BuyersItemIdentification", "buyersitemid"),
        ("SellersItemIdentification", "sellersitemid"),
        ("ManufacturersItemIdentification", "manufacturersitemid"),
    ):
        if item.get(field):
            _cbc(_cac(element, tag), "ID", item.get(field))
    _additional_item_ids(element, item)
    if item.get("origincountry"):
        country = frappe.get_doc("UBL TR Country", item.origincountry)
        element_country = _cac(element, "OriginCountry")
        _cbc(element_country, "IdentificationCode", country.identificationcode)
        _cbc(element_country, "Name", country.countryname or country.identificationcode)
    for row in item.get("commodityclass") or []:
        classification = frappe.get_doc("UBL TR CommodityClassification", row.commodityclassification)
        _cbc(_cac(element, "CommodityClassification"), "ItemClassificationCode", classification.itemclassificationcode)
    _item_instances(element, item)


def _additional_item_ids(element_item: etree._Element, item: Document) -> None:
    """AdditionalItemIdentification with its schemeID: a Teknoloji Destek device (IMEI / serial
    number, TELEFON or TABLET_PC), an HKS künye number (KUNYENO)."""
    for row in item.get("additionalitemid") or []:
        identification = frappe.get_doc("UBL TR ItemIdentification", row.itemidentification)
        _cbc(
            _cac(element_item, "AdditionalItemIdentification"),
            "ID",
            identification.id,
            **({"schemeID": identification.idschemeid} if identification.get("idschemeid") else {}),
        )


def _item_instances(element_item: etree._Element, item: Document) -> None:
    """cac:ItemInstance of the goods, last in cac:Item: serial and trace numbers, and the batch
    (cac:LotIdentification: LotNumberID, ExpiryDate). Elements in UBL 2.1's order."""
    for row in item.get("iteminstance") or []:
        instance = frappe.get_doc("UBL TR ItemInstance", row.iteminstance)
        element = _cac(element_item, "ItemInstance")
        _cbc(element, "ProductTraceID", instance.producttraceid)
        _cbc(element, "ManufactureDate", _date(instance.manufactureddate))
        _cbc(element, "ManufactureTime", _time(instance.manufacturedtime))
        _cbc(element, "BestBeforeDate", _date(instance.bestbeforedate))
        _cbc(element, "RegistrationID", instance.registrationid)
        _cbc(element, "SerialID", instance.serialid)
        if instance.lotidentification:
            lot = _cac(element, "LotIdentification")
            _cbc(lot, "LotNumberID", instance.lotidentification)
            _cbc(lot, "ExpiryDate", _date(instance.get("lotexpirydate")))


def _delivery(parent: etree._Element, name: str) -> None:
    """Invoice delivery (address), or line delivery: delivered and deadline dates, export (address,
    Incoterm, GTİP, transport mode) or 702 (GTİP, DİİB line codes)."""
    delivery = frappe.get_doc("UBL TR Delivery", name)
    element = _cac(parent, "Delivery")
    _cbc(element, "ActualDeliveryDate", _date(delivery.actualdeliverydate))
    _cbc(element, "LatestDeliveryDate", _date(delivery.latestdeliverydate))
    if delivery.deliveryaddress:
        _address(_cac(element, "DeliveryAddress"), delivery.deliveryaddress)
    for row in delivery.deliveryterms:
        terms = frappe.get_doc("UBL TR DeliveryTerms", row.deliveryterms)
        _cbc(_cac(element, "DeliveryTerms"), "ID", terms.id, schemeID="INCOTERMS")
    if delivery.shipment:
        shipment = frappe.get_doc("UBL TR Shipment", delivery.shipment)
        element_shipment = _cac(element, "Shipment")
        _cbc(element_shipment, "ID", shipment.id)
        for row in shipment.goodsitem:
            goods = frappe.get_doc("UBL TR GoodsItem", row.goodsitem)
            _cbc(_cac(element_shipment, "GoodsItem"), "RequiredCustomsID", goods.requiredcustomsid)
        for row in shipment.shipmentstage:
            stage = frappe.get_doc("UBL TR ShipmentStage", row.shipmentstage)
            _cbc(_cac(element_shipment, "ShipmentStage"), "TransportModeCode", stage.transportmodecode)
        for row in shipment.transporthandlingunit:
            unit = frappe.get_doc("UBL TR TransportHandlingUnit", row.transporthandlingunit)
            element_unit = _cac(element_shipment, "TransportHandlingUnit")
            for declaration_row in unit.customsdeclaration:
                declaration = frappe.get_doc("UBL TR CustomsDeclaration", declaration_row.customsdeclaration)
                element_declaration = _cac(element_unit, "CustomsDeclaration")
                _cbc(element_declaration, "ID", declaration.id)
                if declaration.issuerparty:
                    _party(element_declaration, frappe.get_doc("UBL TR Party", declaration.issuerparty), "IssuerParty")


# Helpers --------------------------------------------------------------------------------------


def _sub(parent: etree._Element, prefix: str, tag: str) -> etree._Element:
    return etree.SubElement(parent, f"{{{NSMAP[prefix]}}}{tag}")


def _cac(parent: etree._Element, tag: str) -> etree._Element:
    return _sub(parent, "cac", tag)


def _cbc(parent: etree._Element, tag: str, value, **attributes) -> etree._Element | None:
    """Add cbc:tag only when there is a value."""
    if value is None or str(value).strip() == "":
        return None
    element = _sub(parent, "cbc", tag)
    element.text = str(value).strip()
    for key, attribute in attributes.items():
        if attribute:
            element.set(key, str(attribute))
    return element


def _amount(parent: etree._Element, tag: str, value, currency: str, places: int | None = None) -> None:
    """An amount with the currency's decimals (Smallest Currency Fraction Value); a unit price may
    carry more (``places``), never fewer."""
    decimals = amount_precision(currency)
    _cbc(parent, tag, _number(value, max(places or 0, decimals), minimum=decimals), currencyID=currency)


def _number(value, places: int, minimum: int = 0) -> str:
    """Fixed-point text with at most ``places`` decimals, at least ``minimum``."""
    text = f"{Decimal(str(flt(value, places))):.{places}f}"
    if "." in text:
        whole, fraction = text.split(".")
        fraction = fraction.rstrip("0").ljust(minimum, "0")
        text = f"{whole}.{fraction}" if fraction else whole
    return text


def _date(value) -> str | None:
    return getdate(value).isoformat() if value else None


def _time(value) -> str | None:
    """hh:mm:ss; the database returns times as timedelta, whose str() drops the leading zero."""
    return get_time(value).strftime("%H:%M:%S") if value not in (None, "") else None
