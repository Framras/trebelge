# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Incoming despatch + what was received -> UBL TR Receipt Advice records (e-İrsaliye yanıtı).

The receipt advice answers a stored incoming UBL TR Despatch Advice: the company receiving the
goods is ``DeliveryCustomerParty`` (and signs), the despatch's sender is
``DespatchSupplierParty``. Each line refers to its despatch line and carries the quantity
received and, where any, short, rejected (with a reason) and oversupplied, in the despatch
line's unit.
"""

from __future__ import annotations

import uuid

import frappe
from frappe import _
from frappe.utils import flt, get_time, getdate, now_datetime

from trebelge.outgoing.sales_invoice import (
    CUSTOMIZATION_ID,
    INVOICE_ID,
    UBL_VERSION,
    _insert,
    _record,
    _supplier_party,
)

RECEIPT_TYPE = "SEVK"
QUANTITIES = ("received", "short", "rejected", "oversupply")


def make_ubl_receipt(
    despatch: str, receipt_id: str, company: str, lines: list[dict], received_date=None, ettn: str | None = None
) -> str:
    """Create the UBL TR Receipt Advice answering ``despatch`` and return its UUID.

    ``lines``: one dict per despatch line, ``{"line_id", "received", "short", "rejected",
    "oversupply", "reject_reason", "order"}``; quantities default to 0; ``order``: (name, date,
    row No) of our Purchase Order row the line delivers, when it is linked to one. Every despatch
    line must be answered. ``ettn``: the answer's ETTN when it is sent again.

    The orders become OrderReference: on the answer when all its lines deliver one order (the
    lines then name only its row), else on each linked line.
    """
    advice = frappe.get_doc("UBL TR Despatch Advice", despatch)
    despatch_lines = _despatch_lines(advice)
    answers = {str(line["line_id"]): line for line in lines}
    _check(advice, receipt_id, despatch_lines, answers)
    now = now_datetime()
    received_date = getdate(received_date or now)

    receipt = frappe.get_doc(
        {
            "doctype": "UBL TR Receipt Advice",
            "uuid": ettn or str(uuid.uuid4()).upper(),
            "ublversionid": UBL_VERSION,
            "customizationid": CUSTOMIZATION_ID,
            "profileid": advice.profileid,
            "id": receipt_id,
            "copyindicator": "false",
            "issuedate": now.date(),
            "issuetime": get_time(now).strftime("%H:%M:%S"),
            "receiptadvicetypecode": RECEIPT_TYPE,
            "linecountnumeric": len(despatch_lines),
            "despatchdocumentreference": _insert(
                "UBL TR DocumentReference", {"id": advice.id, "issuedate": advice.issuedate}
            ),
            "deliverycustomerparty": _supplier_party(frappe._dict(company=company, company_address=None)),
            "despatchsupplierparty": advice.despatchsupplierparty,
        }
    )
    orders = {str(line.id): answers[str(line.id)].get("order") for line in despatch_lines}
    single = {order[:2] for order in orders.values() if order}
    on_top = len(single) == 1 and all(orders.values())
    if on_top:
        name, date = next(iter(single))
        receipt.append("orderreference", {"orderreference": _record("UBL TR OrderReference", {"id": name, "issuedate": date})})
    for index, line in enumerate(despatch_lines, start=1):
        answer = answers[str(line.id)]
        order = orders[str(line.id)]
        unit = line.deliveredquantityunitcode
        values = {
            "id": str(index),
            "item": line.item,
            "receiveddate": received_date,
            "despatchlinereference": _record("UBL TR LineReference", {"lineid": line.id}),
        }
        if order:
            reference = {"lineid": str(order[2])}
            if not on_top:
                reference["orderreference"] = _record("UBL TR OrderReference", {"id": order[0], "issuedate": order[1]})
            values["orderlinereference"] = _record("UBL TR OrderLineReference", reference)
        for kind in QUANTITIES:
            quantity = flt(answer.get(kind))
            if quantity or kind == "received":
                values[f"{kind}quantity"] = quantity
                values[f"{kind}quantityunitcode"] = unit
        if answer.get("reject_reason"):
            values["rejectreason"] = [{"note": answer["reject_reason"]}]
        receipt.append("receiptline", {"receiptline": _insert("UBL TR ReceiptLine", values)})
    receipt.insert(ignore_permissions=True)
    return receipt.name


def _despatch_lines(advice) -> list:
    names = [row.despatchline for row in advice.despatchline if row.despatchline]
    return [frappe.get_doc("UBL TR DespatchLine", name) for name in names]


def _check(advice, receipt_id: str, despatch_lines: list, answers: dict[str, dict]) -> None:
    if not INVOICE_ID.match(receipt_id or ""):
        frappe.throw(_("İrsaliye yanıtı numarası {0} geçersiz: 3 karakter, yıl ve 9 haneli sıra.").format(receipt_id))
    if not despatch_lines:
        frappe.throw(_("{0} irsaliyesinin satırları okunamamış.").format(advice.id))
    missing = [line.id for line in despatch_lines if str(line.id) not in answers]
    if missing:
        frappe.throw(_("Yanıtta eksik irsaliye satırları: {0}.").format(", ".join(missing)))
    for line_id, answer in answers.items():
        if any(flt(answer.get(kind)) < 0 for kind in QUANTITIES):
            frappe.throw(_("Satır {0}: miktarlar negatif olamaz.").format(line_id))
        if flt(answer.get("rejected")) and not (answer.get("reject_reason") or "").strip():
            frappe.throw(_("Satır {0}: reddedilen miktar için gerekçe yazın.").format(line_id))
