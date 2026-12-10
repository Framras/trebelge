# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""How the goods of a line are identified on every e-Belge we write (UBL-TR cac:Item; e-Fatura,
e-Arşiv, e-İrsaliye; the İrsaliye Yanıtı repeats the received line's item), from ERPNext:

- SellersItemIdentification: our item code;
- BuyersItemIdentification: the buyer's own code: on a sale the row's Customer Item Code (the
  item's "Customer Items" table), on a purchase return the supplier's part number (its
  "Supplier Items" table);
- ManufacturersItemIdentification: the row's Manufacturer Part Number, else the item's default;
- AdditionalItemIdentification: the barcode (the row's, else the item's barcodes of the row's unit
  or of no unit), without schemeID (GİB's schemes are for KUNYENO, ILAC, TIBBICIHAZ, TELEFON,
  TABLET_PC, DIGER, ETIKETNO: written by their own scenarios);
- BrandName: the row's brand, else the item's;
- OriginCountry: the item's Country of Origin, by its binding to GİB's country list;
- CommodityClassification: the GİB tariff number (GTİP: the item's Customs Tariff Number, digits
  only), unless the invoice already writes GTİP in the line's Delivery (IHRACAT, DİİB) or uses the
  classification for something else (investment incentive: the expense type).
Every value is optional in UBL-TR; what ERPNext does not hold is left out.
"""

from __future__ import annotations

import re

import frappe
from frappe.model.document import Document

COUNTRY_LIST = "UBL TR Country"


def identification(row: Document, buyer_code: str | None = None, gtip: bool = True) -> dict:
    """The identification of an ERPNext item row (Sales Invoice Item, Delivery Note Item, Stock
    Entry Detail, Purchase Invoice Item): {buyers, manufacturers, barcodes, brand, origin, gtip};
    ``buyer_code``: the buyer's code when the row has none of its own (a purchase return)."""
    item = frappe.get_cached_doc("Item", row.item_code) if row.get("item_code") else None
    get = item.get if item else (lambda field: None)
    buyers = (row.get("customer_item_code") or buyer_code or "").strip() or None
    manufacturers = (row.get("manufacturer_part_no") or get("default_manufacturer_part_no") or "").strip() or None
    origin = None
    if get("country_of_origin"):
        from trebelge.bindings import code_for

        origin = code_for(COUNTRY_LIST, "Country", get("country_of_origin"))
    tariff = re.sub(r"\D", "", get("customs_tariff_number") or "") if gtip else ""
    return {
        "buyers": buyers,
        "manufacturers": manufacturers,
        "barcodes": barcodes(row, item),
        "brand": (row.get("brand") or get("brand") or "").strip() or None,
        "origin": origin,
        "gtip": tariff or None,
    }


def barcodes(row: Document, item: Document | None) -> list[str]:
    """The row's barcode, else the item's barcodes of the row's unit or of no unit."""
    if (row.get("barcode") or "").strip():
        return [row.barcode.strip()]
    if not item:
        return []
    unit = row.get("uom")
    found = []
    for barcode in item.get("barcodes") or []:
        code = (barcode.barcode or "").strip()
        if code and (not barcode.uom or barcode.uom == unit) and code not in found:
            found.append(code)
    return found


def supplier_part_no(item_code: str | None, supplier: str | None) -> str | None:
    """The supplier's own code for our item (Item → Supplier Items)."""
    if not item_code or not supplier:
        return None
    return frappe.db.get_value("Item Supplier", {"parent": item_code, "parenttype": "Item", "supplier": supplier}, "supplier_part_no") or None
