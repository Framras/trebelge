# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""İlaç ve Tıbbi Cihaz (ILAC_TIBBICIHAZ): sales of medicines and medical devices notified to İTS / ÜTS.

GİB's guide (İlaç ve Tıbbi Cihaz Teslimlerine İlişkin Fatura Teknik Kılavuzu v1.2, 2.1.2) and
schematron (scenarios.json → medicine): every line carries at least one AdditionalItemIdentification:
- a medicine (Item → İTS / ÜTS Ürünü ILAC), schemeID ILAC, one per pack:
  (GTIN)…(BN)batch(SN)serial(XD)expiry YYMMDD;
- a medical device (TIBBICIHAZ), schemeID TIBBICIHAZ: (UNO)product no(LNO)lot(SNO)serial(URT)
  production date YYMMDD; without serial numbers (lot only) SNO is left out;
- any other goods or service on the invoice: schemeID DIGER, ID 1111111111.

The row's İTS / ÜTS Kimlikleri (one per line, as read from the pack) are written as they are. Left
empty, they are built from the row: the GTIN / product number is the Item's barcode of a GTIN type,
batch and serial numbers come from its Serial and Batch Bundle (that of the delivery note row it was
made from, when it has none), expiry and production dates from the Batch."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate


def rules() -> dict:
    from trebelge.codelists import scenario_rules

    return scenario_rules()["medicine"]


def applies(profile: str | None) -> bool:
    return profile == rules()["profile"]


def kind(item) -> str | None:
    value = item.get("gib_tracking_kind")
    return value if value in rules()["kinds"] else None


def typed_ids(item) -> list[str]:
    return [line.strip() for line in (item.get("gib_tracking_ids") or "").splitlines() if line.strip()]


def _yymmdd(value) -> str | None:
    return getdate(value).strftime("%y%m%d") if value else None


def gtin(item_code: str) -> str | None:
    """The Item's barcode of a GTIN type (GTIN, EAN-13, …), in the order of scenarios.json."""
    types = rules()["gtin_barcode_types"]
    rows = frappe.get_all("Item Barcode", filters={"parent": item_code, "barcode_type": ["in", types]}, fields=["barcode", "barcode_type"])
    rows.sort(key=lambda row: types.index(row.barcode_type))
    return rows[0].barcode.strip() if rows else None


def _entries(item) -> list[frappe._dict]:
    """(serial_no, batch_no) of the row's packs: its Serial and Batch Bundle, else that of the
    delivery note row it was made from, else its own Serial No / Batch No fields."""
    from trebelge.outgoing.sales_invoice import _BATCH_SOURCES

    bundle = item.get("serial_and_batch_bundle")
    for field, doctype in _BATCH_SOURCES:
        if not bundle and item.get(field):
            bundle = frappe.db.get_value(doctype, item.get(field), "serial_and_batch_bundle")
    if bundle:
        return frappe.get_all(
            "Serial and Batch Entry", filters={"parent": bundle}, fields=["serial_no", "batch_no"], order_by="idx"
        )
    serials = [s.strip() for s in (item.get("serial_no") or "").splitlines() if s.strip()]
    batch = item.get("batch_no")
    if serials:
        return [frappe._dict(serial_no=s, batch_no=batch) for s in serials]
    return [frappe._dict(serial_no=None, batch_no=batch)] if batch else []


def built_ids(item) -> list[str]:
    """The row's ILAC / TIBBICIHAZ IDs from its GTIN, batches and serial numbers; none when a part
    GİB requires is missing."""
    found_kind = kind(item)
    if not found_kind:
        return []
    rule = rules()["kinds"][found_kind]
    product, batch_part, serial_part, date_part = rule["parts"]
    number = gtin(item.item_code) if item.get("item_code") else None
    entries = _entries(item)
    if not number or not entries:
        return []
    batches = {
        row.name: row
        for row in frappe.get_all(
            "Batch",
            filters={"name": ["in", [e.batch_no for e in entries if e.batch_no]]},
            fields=["name", "batch_id", "expiry_date", "manufacturing_date"],
        )
    }
    ids = []
    for entry in entries:
        batch = batches.get(entry.batch_no)
        date = _yymmdd(batch and (batch.expiry_date if found_kind == "ILAC" else batch.manufacturing_date))
        if not batch or not date or (not entry.serial_no and not rule["serial_optional"]):
            return []
        serial = f"({serial_part}){entry.serial_no}" if entry.serial_no else ""
        ids.append(f"({product}){number}({batch_part}){batch.batch_id}{serial}({date_part}){date}")
    return list(dict.fromkeys(ids))  # a batch without serials is written once


def line_ids(item) -> list[tuple[str, str]]:
    """(ID, schemeID) of a line: its İTS / ÜTS IDs, or DIGER 1111111111 for other goods."""
    found_kind = kind(item)
    if not found_kind:
        other = rules()["other"]
        return [(other["id"], other["scheme"])]
    return [(value, found_kind) for value in typed_ids(item) or built_ids(item)]


def problems(doc: Document, profile: str | None) -> list[str]:
    if not applies(profile):
        return []
    result = []
    for item in doc.get("items") or []:
        if kind(item) and not line_ids(item):
            parts = rules()["kinds"][kind(item)]["parts"]
            result.append(
                _(
                    "Kalem {0}: İTS / ÜTS Kimlikleri girilmeli ya da kalemin GTIN barkodu, partisi, seri numarası ve "
                    "parti tarihleri bulunmalı ({1})."
                ).format(item.idx, ", ".join(parts))
            )
    return result


def check(doc: Document, profile: str | None) -> None:
    found = problems(doc, profile)
    if found:
        frappe.throw("<br>".join(found), title=_("İlaç ve Tıbbi Cihaz"))


def item_ids(item, profile: str | None) -> list[tuple[str, str]]:
    return line_ids(item) if applies(profile) else []
