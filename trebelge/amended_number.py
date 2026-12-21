# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The e-Belge number (Fatura No) of an amended Sales Invoice.

"Fatura No" is unique and a cancelled invoice kept it, so the amended invoice could not be saved with
the number of the e-Belge it books; users wrote "FIA2026000000767-1" instead, which is no e-Belge
number: a return against it cannot name it and a received return does not find it. The number now goes
to the amended invoice; the cancelled ones it was amended from get the ending instead: "-0" the first,
"-1" the next, as ERPNext numbers the amendments. The valid invoice always has the e-Belge's own number.

An e-Belge sent for the cancelled invoice (e.g. one its buyer rejected) keeps its number there: the
amended invoice is a new e-Belge and gets its own number when it is sent."""

from __future__ import annotations

import re

import frappe
from frappe import _

from trebelge.portal import NUMBER_FIELD

SENDING_RECORD = "TR GIB Giden e-Belge"
WITH_ENDING = re.compile(r"^([A-Z0-9]{3}\d{13})(?:-\d+)+$")


def bare(number: str | None) -> str:
    """``number`` without spaces around it and the "-1" written after an e-Belge number."""
    number = (number or "").strip()
    match = WITH_ENDING.match(number)
    return match.group(1) if match else number


def earlier_holders(amended_from: str | None, number: str) -> list[frappe._dict]:
    """The cancelled invoices ``amended_from`` and those before it that hold ``number``, the newest first;
    ``position``: 0 for the first invoice, 1 for its amendment, ..."""
    found, seen = [], set()
    while amended_from and amended_from not in seen:
        seen.add(amended_from)
        row = frappe.db.get_value(
            "Sales Invoice", amended_from, ["name", "docstatus", "amended_from", NUMBER_FIELD], as_dict=True
        )
        if not row:
            break
        if row.docstatus == 2 and bare(row[NUMBER_FIELD]) == number:
            row.before = len(seen)
            found.append(row)
        amended_from = row.amended_from
    for row in found:
        row.position = len(seen) - row.pop("before")
    return found


def has_own_ebelge(names: list[str]) -> bool:
    """Was an e-Belge with a number sent (or packed for GİB Portal) for one of the invoices ``names``?"""
    if frappe.db.exists(SENDING_RECORD, {"sales_invoice": ["in", names], "invoice_number": ["is", "set"]}):
        return True
    from trebelge.sent import _has_portal_package

    fields = ["name", NUMBER_FIELD]
    rows = frappe.get_all("Sales Invoice", filters={"name": ["in", names]}, fields=fields)
    return any(_has_portal_package(frappe._dict(row, doctype="Sales Invoice")) for row in rows)


def release(holders: list[frappe._dict], new_name: str, number: str) -> None:
    """Free ``number`` for the invoice ``new_name``: the cancelled ones get it with their ending, with a
    comment saying where the number went."""
    names = [row.name for row in holders]
    taken = set(
        frappe.get_all(
            "Sales Invoice", filters={NUMBER_FIELD: ["like", f"{number}-%"], "name": ["not in", names]}, pluck=NUMBER_FIELD
        )
    )
    # Emptied first: one may get what another still holds.
    frappe.db.set_value("Sales Invoice", {"name": ["in", names]}, NUMBER_FIELD, None, update_modified=False)
    for row in sorted(holders, key=lambda row: row.position):
        ending = row.position
        while f"{number}-{ending}" in taken:
            ending += 1
        row.new_number = f"{number}-{ending}"
        taken.add(row.new_number)
        frappe.db.set_value("Sales Invoice", row.name, NUMBER_FIELD, row.new_number, update_modified=False)
        if row.new_number != row[NUMBER_FIELD]:
            frappe.get_doc("Sales Invoice", row.name).add_comment(
                "Info", _("Fatura No {0} yerine {1} yazıldı; {2} numarası {3} faturasında.").format(row[NUMBER_FIELD], row.new_number, number, new_name)
            )


def take_over(doc, method=None) -> None:
    """validate of a new Sales Invoice: the number of the invoice it amends goes to it."""
    if not doc.is_new() or not doc.get("amended_from") or not doc.meta.has_field(NUMBER_FIELD):
        return
    number = bare(doc.get(NUMBER_FIELD))
    holders = earlier_holders(doc.amended_from, number) if number else []
    if not holders:
        return
    if has_own_ebelge([row.name for row in holders]):
        doc.set(NUMBER_FIELD, None)
        frappe.msgprint(
            _("{0} numaralı e-Belge iptal edilen {1} için gönderildi. Bu fatura yeni bir e-Belge olur; Fatura No gönderilince yazılır.").format(
                number, doc.amended_from
            ),
            title=_("Fatura No"),
            indicator="blue",
        )
        return
    release(holders, doc.name, number)
    doc.set(NUMBER_FIELD, number)


def give_back(doc, method=None) -> None:
    """after_delete: the number of a deleted amendment goes back to the invoice it was amended from."""
    number = (doc.get(NUMBER_FIELD) or "").strip()
    if not number or not doc.get("amended_from"):
        return
    old = frappe.db.get_value("Sales Invoice", doc.amended_from, NUMBER_FIELD)
    # Only from this number with its ending: another one was not taken from it.
    if not re.fullmatch(rf"{re.escape(number)}-\d+", old or "") or frappe.db.exists("Sales Invoice", {NUMBER_FIELD: number}):
        return
    frappe.db.set_value("Sales Invoice", doc.amended_from, NUMBER_FIELD, number, update_modified=False)
    frappe.get_doc("Sales Invoice", doc.amended_from).add_comment(
        "Info", _("Fatura No {0} geri yazıldı: {1} silindi.").format(number, doc.name)
    )
