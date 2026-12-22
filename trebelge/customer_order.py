# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The customer's order on a Sales Order: number (``po_no``), date (``po_date``), line numbers.

GİB's schema refuses an order number without its date, so an e-Belge leaves such an order out
(``trebelge.outgoing.order_lines``). A company that ticks "Müşteri Sipariş No ve Tarihi Birlikte
Zorunlu" in its TR GIB eBelge Company Settings has them asked for together on the Sales Order:
through ERPNext's own field setting "Mandatory Depends On" (Property Setters, written when the
settings are saved and after every migrate), no form script. The line number is never mandatory.

That setting works in the form only; an order that came another way is refused at submit
(``check_submit``). One submitted before is named in the send confirmation (``missing_dates``); the
user decides."""

from __future__ import annotations

import json

import frappe
from frappe import _

from trebelge.series import SETTINGS

ORDER, ORDER_ITEM = "Sales Order", "Sales Order Item"
ROWS = (ORDER_ITEM, "Delivery Note Item", "Sales Invoice Item")
PROPERTY = "mandatory_depends_on"
MARK = "/* trebelge */"  # tells our condition from one the user wrote, which stays


@frappe.whitelist()
def line_field_options() -> list[dict]:
    """The settings' choices: the text and number fields an app or the user added to Sales Order Item."""
    frappe.has_permission(SETTINGS, "read", throw=True)
    return [
        {"value": field.fieldname, "label": f"{_(field.label or field.fieldname)} ({field.fieldname})"}
        for field in frappe.get_meta(ORDER_ITEM).fields
        if field.get("is_custom_field") and field.fieldtype in ("Data", "Int")
    ]


def validate_settings(settings) -> None:
    """The chosen field exists on the Sales Order's rows; where the other rows lack it, say so (their
    e-Belge reads the Sales Order's row)."""
    field = settings.customer_order_line_field
    if not field:
        return
    if not frappe.get_meta(ORDER_ITEM).has_field(field):
        frappe.throw(_("{0} alanı Satış Siparişi kalemlerinde yok.").format(field), title=_("Satır No Alanı"))
    lacking = [_(doctype) for doctype in ROWS[1:] if not frappe.get_meta(doctype).has_field(field)]
    if lacking:
        frappe.msgprint(
            _("{0} alanı şu tablolarda yok: {1}. Bu belgelerde satış siparişinin satırındaki numara kullanılır.").format(
                field, ", ".join(lacking)
            ),
            title=_("Satır No Alanı"),
            indicator="orange",
        )


def conditions() -> dict[str, str | None]:
    """Sales Order field -> its "Mandatory Depends On", for the companies that ask for it; None: no condition."""
    companies = frappe.get_all(
        SETTINGS, filters={"customer_order_date_required": 1}, fields=["company", "customer_order_line_field"], order_by="company"
    )
    if not companies:
        return {"po_no": None, "po_date": None}
    names = json.dumps([row.company for row in companies], ensure_ascii=False)
    number = ["doc.po_date"]
    meta = frappe.get_meta(ORDER_ITEM)
    for field in sorted({row.customer_order_line_field for row in companies if row.customer_order_line_field}):
        if meta.has_field(field):
            number.append(f"(doc.items || []).some((row) => row.{field})")
    return {
        "po_no": f"eval:{MARK} {names}.includes(doc.company) && ({' || '.join(number)})",
        "po_date": f"eval:{MARK} {names}.includes(doc.company) && doc.po_no",
    }


def apply_conditions(doc=None, method=None) -> None:
    """Write the conditions as Property Setters, or take ours away. One the user wrote is not touched."""
    changed = False
    for field, value in conditions().items():
        setter = frappe.db.get_value(
            "Property Setter", {"doc_type": ORDER, "field_name": field, "property": PROPERTY}, ["name", "value"], as_dict=True
        )
        if setter and setter.value and MARK not in setter.value or (setter.value if setter else None) == value:
            continue
        changed = True
        if value is None:
            frappe.delete_doc("Property Setter", setter.name, ignore_permissions=True)
        elif setter:
            frappe.db.set_value("Property Setter", setter.name, "value", value)
        else:
            frappe.make_property_setter(
                {"doctype": ORDER, "fieldname": field, "property": PROPERTY, "value": value, "property_type": "Code"},
                validate_fields_for_doctype=False,
            )
    if changed:
        frappe.clear_cache(doctype=ORDER)


def check_submit(doc, method=None) -> None:
    """before_submit on Sales Order: number and date together, when the company asks for it."""
    settings = frappe.db.get_value(
        SETTINGS, {"company": doc.company}, ["customer_order_date_required", "customer_order_line_field"], as_dict=True
    )
    if not (settings and settings.customer_order_date_required):
        return
    number = str(doc.get("po_no") or "").strip()
    line_field = settings.customer_order_line_field
    line_numbers = line_field and any(str(row.get(line_field) or "").strip() for row in doc.get("items") or [])
    if number and not doc.get("po_date"):
        frappe.throw(_("Müşteri sipariş numarası girilmiş, tarihi boş. GİB sipariş numarasını yalnız tarihiyle kabul eder."), title=_("Müşteri Siparişi"))
    if not number and (doc.get("po_date") or line_numbers):
        frappe.throw(_("Müşteri sipariş tarihi ya da satır numarası girilmiş, sipariş numarası boş."), title=_("Müşteri Siparişi"))


def missing_dates(doc) -> list[str]:
    """For the send confirmation: the customer's orders the e-Belge cannot name, as their date is missing."""
    if not frappe.db.get_value(SETTINGS, {"company": doc.company}, "customer_order_date_required"):
        return []
    from trebelge.outgoing.order_lines import _sales_orders

    _rows, orders = _sales_orders(doc.get("items") or [])
    if not orders:
        orders = {doc.name: frappe._dict(name=doc.name, po_no=doc.get("po_no"), po_date=doc.get("po_date"))}
    return [
        _("{0}: müşteri sipariş numarası {1}, tarihi boş. e-Belgenin sipariş alanına yazılmaz.").format(order.name, order.po_no)
        for order in orders.values()
        if order.po_no and not order.po_date
    ]
