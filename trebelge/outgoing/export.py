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
The Ministry answers with an Uygulama Yanıtı (ProfileID IHRACAT; GİB Gümrük İşlemleri Kılavuzu
3.2.2, schematron 519-520): KABUL with its reference number (GTB_REFNO), the customs declaration
(GÇB) number (GTB_GCB_TESCILNO) and the actual export date (GTB_FIILI_IHRACAT_TARIHI) as its
SenderParty's identifications, or RED with the reason in its Note. The integrator reports them with
the invoice status, as values or as that answer's XML (``answer_details``); the sending record keeps
them and the Sales Invoice shows the GÇB number and export date (trebelge.ebelge_status).

Export-registered sales under a DİİB or temporary admission (ihraç kayıtlı, code 702) are
IHRACKAYITLI invoices to the domestic buyer, with KDV as for 701; GİB also wants every line's
GTİP and the buyer's DİİB line code (Sales Invoice Item "DİİB Satır Kodu": field, length and
reading all trtaxoffices', ``trtaxoffices.dahilde_isleme.lines``) in
``Delivery/Shipment``, the code as the customs declaration issuer's ALICIDIBSATIRKOD.
"""

from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.model.document import Document

from trtaxoffices.dahilde_isleme.lines import FIELD as DIIB_FIELD
from trtaxoffices.dahilde_isleme.lines import LINE_CODE_LENGTH, line_code

EXPORT_PROFILE = "IHRACAT"
EXPORT_CODE = "301"
GTB_VKN = "1460415308"
GTB_ALIAS = "urn:mail:ihracatpk@gtb.gov.tr"
GTB_NAME = "Ticaret Bakanlığı Gümrükler Genel Müdürlüğü-Bilgi İşlem Dairesi Başkanlığı"
GTB_TAX_OFFICE = "Ulus"
GTIP = re.compile(r"^\d{12}$")
DIIB_CODE = "702"
DIIB_SCHEME = "ALICIDIBSATIRKOD"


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
    """GİB wants the GTİP and the buyer's DİİB line code on every line of a 702 invoice: refused
    without them, as GİB refuses the invoice."""
    problems = diib_gib_problems(si)
    if problems:
        frappe.throw(" ".join(problems))


def diib_gib_problems(si: Document) -> list[str]:
    """What GİB refuses on a 702 invoice: a line without a 12-digit GTİP or an 11-character line code."""
    problems = []
    rows = si.get("items") or []
    tariffs = gtip_codes(si)
    missing = [str(item.idx) for item in rows if not GTIP.match(tariffs.get(item.item_code) or "")]
    if missing:
        problems.append(
            _("Kalem {0}: malın GTİP'i (Gümrük Tarife Numarası) 12 haneli olarak girilmemiş.").format(", ".join(missing))
        )
    missing = missing_line_codes(si)
    if missing:
        problems.append(line_code_message(missing))
    return problems


def missing_line_codes(si: Document) -> list[str]:
    """Lines without an 11-character DİİB line code (it comes only from the item's Customer Items)."""
    return [str(item.idx) for item in si.get("items") or [] if len(line_code(item)) != LINE_CODE_LENGTH]


def line_code_message(missing: list[str]) -> str:
    return _(
        "Kalem {0}: alıcının {1} karakterlik DİİB satır kodu yok (muafiyet kodu {2}). Kod yalnız ürün kaydında, "
        "Satış → Müşteri Kalemleri tablosunda bu müşteri ya da müşteri grubu için DİİB Satır Kodu olarak tanımlanır."
    ).format(", ".join(missing), LINE_CODE_LENGTH, DIIB_CODE)


def check_line_codes(si: Document, method: str | None = None) -> None:
    """before_submit: a 702 invoice going as an e-Belge is not submitted while a line lacks its
    DİİB line code (GİB refuses it without one)."""
    from trebelge.outgoing.sales_invoice import _exemptions

    if si.get("ebelge_closed") or not is_diib(_exemptions(si, check=False)):
        return
    missing = missing_line_codes(si)
    if missing:
        frappe.throw(line_code_message(missing), title=_("DİİB Satır Kodu"))


def diib_problems(doc: Document) -> list[str]:
    """Said on save of a 702 sales document: GİB's rules, and lines naming no DİİB (TR DIIB) of the
    customer. A missing DİİB does not stop the e-Belge (GİB does not ask for it); the user decides."""
    problems = diib_gib_problems(doc)
    missing = [str(item.idx) for item in doc.get("items") or [] if not item.get(DIIB_FIELD)]
    if missing:
        problems.append(_("Kalem {0}: satırda müşterinin DİİB'i seçilmemiş.").format(", ".join(missing)))
    return problems


def gtip_codes(si: Document) -> dict[str, str]:
    """Item code -> GTİP (the item's Customs Tariff Number, digits only)."""
    rows = frappe.get_all(
        "Item",
        filters={"name": ["in", list({item.item_code for item in si.get("items") or []})]},
        fields=["name", "customs_tariff_number"],
    )
    return {row.name: re.sub(r"\D", "", row.customs_tariff_number or "") for row in rows}


# GTB's answer: SenderParty identification scheme -> sending record field.
ANSWER_IDS = {"GTB_REFNO": "gtb_refno", "GTB_GCB_TESCILNO": "gcb_tescil_no", "GTB_FIILI_IHRACAT_TARIHI": "fiili_ihracat_tarihi"}


def answer_details(xml: bytes | None) -> dict:
    """The values of GTB's Uygulama Yanıtı to an export invoice, by the sending record's field
    (gtb_refno, gcb_tescil_no, fiili_ihracat_tarihi), plus ``answer`` (KABUL / RED) and ``note``
    (the reason of a RED). Empty for any other document."""
    from lxml import etree

    from trebelge.incoming import APPLICATION_RESPONSE_TAG, CAC, CBC

    if not xml:
        return {}
    try:
        root = etree.fromstring(xml, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError:
        return {}
    ns = {"cbc": CBC[1:-1], "cac": CAC[1:-1]}
    if root.tag != APPLICATION_RESPONSE_TAG or (root.findtext("cbc:ProfileID", namespaces=ns) or "").strip() != EXPORT_PROFILE:
        return {}
    found = {}
    for node in root.iterfind("cac:SenderParty/cac:PartyIdentification/cbc:ID", ns):
        field = ANSWER_IDS.get(node.get("schemeID"))
        if field and (node.text or "").strip():
            found[field] = node.text.strip()
    if found.get("fiili_ihracat_tarihi"):
        found["fiili_ihracat_tarihi"] = export_date(found["fiili_ihracat_tarihi"])
    answer = (root.findtext("cac:DocumentResponse/cac:Response/cbc:ResponseCode", namespaces=ns) or "").strip()
    if answer:
        found["answer"] = answer
    note = " ".join((n.text or "").strip() for n in root.iterfind("cbc:Note", ns) if (n.text or "").strip())
    if note:
        found["note"] = note
    return found


def export_date(value) -> str | None:
    """The actual export date as YYYY-MM-DD (GİB's form, rule 520) from what an integrator gives
    (a date, YYYY-MM-DD, DD.MM.YYYY, with or without a time); anything else is kept as given."""
    from frappe.utils import getdate

    if not value:
        return None
    text = str(value).strip()
    match = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", text) or re.match(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})", text)
    if not match:
        return text
    parts = match.groups()
    year, month, day = (parts if len(parts[0]) == 4 else parts[::-1])
    try:
        return getdate(f"{year}-{month}-{day}").isoformat()
    except Exception:
        return text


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
            "partyidentification": [{"id": line_code(item), "schemeid": DIIB_SCHEME}],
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
