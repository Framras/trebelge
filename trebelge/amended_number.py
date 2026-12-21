# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The e-Belge number (Fatura No) of an amended Sales Invoice.

"Fatura No" is unique and a cancelled invoice kept it, so the amended invoice could not be saved with
the number of the e-Belge it books; users wrote "FIA2026000000767-1" instead, which is no e-Belge
number: a return against it cannot name it and a received return does not find it. The number now goes
to the amended invoice and leaves the cancelled ones it was amended from, with a comment on them.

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
    """The cancelled invoices ``amended_from`` and those before it that hold ``number``."""
    found, seen = [], set()
    while amended_from and amended_from not in seen:
        seen.add(amended_from)
        row = frappe.db.get_value(
            "Sales Invoice", amended_from, ["name", "docstatus", "amended_from", NUMBER_FIELD], as_dict=True
        )
        if not row:
            break
        if row.docstatus == 2 and bare(row[NUMBER_FIELD]) == number:
            found.append(row)
        amended_from = row.amended_from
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
    """Take the number from the cancelled invoices, with a comment saying where it went."""
    for row in holders:
        frappe.db.set_value("Sales Invoice", row.name, NUMBER_FIELD, None, update_modified=False)
        frappe.get_doc("Sales Invoice", row.name).add_comment("Info", _moved(row[NUMBER_FIELD], new_name, number))


def _moved(old: str, new_name: str, number: str) -> str:
    return _("Fatura No {0} bu iptal edilmiş faturadan alındı; {1} numarası {2} faturasında.").format(old, number, new_name)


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
    """after_delete: the number a deleted amendment took goes back to the invoice it was amended from."""
    number = (doc.get(NUMBER_FIELD) or "").strip()
    if not number or not doc.get("amended_from"):
        return
    if frappe.db.get_value("Sales Invoice", doc.amended_from, NUMBER_FIELD) or frappe.db.exists("Sales Invoice", {NUMBER_FIELD: number}):
        return
    # Only a number that was taken from it: its comment names the number and this invoice.
    taken = frappe.get_all(
        "Comment",
        filters={"reference_doctype": "Sales Invoice", "reference_name": doc.amended_from, "comment_type": "Info"},
        pluck="content",
    )
    if any(number in (content or "") and doc.name in content for content in taken):
        frappe.db.set_value("Sales Invoice", doc.amended_from, NUMBER_FIELD, number, update_modified=False)
        frappe.get_doc("Sales Invoice", doc.amended_from).add_comment(
            "Info", _("Fatura No {0} geri yazıldı: {1} silindi.").format(number, doc.name)
        )
