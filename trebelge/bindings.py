"""ERPNext records bound to GİB code-list entries.

ERPNext's own records are not changed: the user binds them to a code on the code-list entry.
- Lists where several ERPNext records may share one code have the table "ERPNext Kayıtları"
  (UBL TR ERPNext Binding): units (UOM "Adet" and "Nos" -> C62), payment means, exemption and
  withholding codes. One row may be "Varsayılan": the record a received document's code is read into.
- One-to-one lists use a single Link: UBL TR CurrencyCode.currency, UBL TR Country.country.
A record is bound to one code per list.

``code_for`` gives the code of an ERPNext record (outgoing documents), ``record_for`` the record of
a code (received documents). Neither looks at "Devre Dışı" / "Standart Dışı": a bound code that is
closed is refused by ``codelists.validate_for_production``, with that reason, not reported as unbound.
"""

from __future__ import annotations

import frappe
from frappe import _

BINDING = "UBL TR ERPNext Binding"
TABLE = "erpnext_records"
# code list -> the ERPNext doctypes it binds
BOUND: dict[str, tuple[str, ...]] = {
    "UBL TR Unitcodes": ("UOM",),
    "UBL TR Paymentmeanscode": ("Mode of Payment",),
    "UBL TR TaxExemptionReasonCode": ("Item Tax Template",),
    "UBL TR Withholdingtaxcode": ("Item Tax Template",),
}
# one-to-one code list -> (Link field, ERPNext doctype)
SINGLE: dict[str, tuple[str, str]] = {
    "UBL TR CurrencyCode": ("currency", "Currency"),
    "UBL TR Country": ("country", "Country"),
}


def validate(doc, method=None) -> None:
    """doc_events validate on the code lists: allowed doctypes, one default, each record once per list."""
    if doc.doctype in SINGLE:
        field, _erpnext = SINGLE[doc.doctype]
        value = doc.get(field)
        if value:
            other = frappe.db.get_value(doc.doctype, {field: value, "name": ["!=", doc.name or ""]}, "name")
            if other:
                frappe.throw(_("{0} zaten {1} koduna bağlı.").format(value, other))
        return
    allowed = BOUND[doc.doctype]
    seen = set()
    for row in doc.get(TABLE) or []:
        if row.reference_doctype not in allowed:
            frappe.throw(
                _("Satır {0}: bu listeye yalnız {1} bağlanabilir.").format(row.idx, ", ".join(_(d) for d in allowed))
            )
        key = (row.reference_doctype, row.reference_name)
        if key in seen:
            frappe.throw(_("Satır {0}: {1} iki kez bağlanmış.").format(row.idx, row.reference_name))
        seen.add(key)
        other = frappe.db.get_value(
            BINDING,
            {
                "parenttype": doc.doctype,
                "parentfield": TABLE,
                "reference_doctype": row.reference_doctype,
                "reference_name": row.reference_name,
                "parent": ["!=", doc.name or ""],
            },
            "parent",
        )
        if other:
            frappe.throw(_("Satır {0}: {1} zaten {2} koduna bağlı.").format(row.idx, row.reference_name, other))
    if sum(1 for row in doc.get(TABLE) or [] if row.is_default) > 1:
        frappe.throw(_("Yalnız bir kayıt Varsayılan olabilir."))


def code_for(code_list: str, doctype: str, name: str | None) -> str | None:
    """The code an ERPNext record is bound to in ``code_list``, or None."""
    if not name:
        return None
    if code_list in SINGLE:
        field, erpnext = SINGLE[code_list]
        if doctype != erpnext:
            return None
        codes = frappe.get_all(code_list, filters={field: name}, pluck="name", order_by="name")
        if len(codes) > 1:  # bound before the check above existed
            frappe.throw(_("{0} birden çok koda bağlı ({1}): {2} listesinde birini bırakın.").format(name, ", ".join(codes), _(code_list)))
        return codes[0] if codes else None
    if doctype not in BOUND.get(code_list, ()):
        return None
    return frappe.db.get_value(
        BINDING,
        {"parenttype": code_list, "parentfield": TABLE, "reference_doctype": doctype, "reference_name": name},
        "parent",
    )


def codes_for(code_list: str, doctype: str, names: list[str]) -> dict[str, str]:
    """``code_for`` of several records of a table-bound list in one query: name -> code."""
    if not names or doctype not in BOUND.get(code_list, ()):
        return {}
    return dict(
        frappe.get_all(
            BINDING,
            filters={"parenttype": code_list, "parentfield": TABLE, "reference_doctype": doctype, "reference_name": ["in", names]},
            fields=["reference_name", "parent"],
            as_list=True,
        )
    )


def record_for(code_list: str, code: str | None) -> str | None:
    """The ERPNext record a code is read into: the only one bound, else the "Varsayılan" one, else the
    first row. None when nothing is bound."""
    if not code:
        return None
    if code_list in SINGLE:
        return frappe.db.get_value(code_list, code, SINGLE[code_list][0])
    rows = frappe.get_all(
        BINDING,
        filters={"parenttype": code_list, "parentfield": TABLE, "parent": code},
        fields=["reference_name", "is_default"],
        order_by="is_default desc, idx asc",
        limit=1,
    )
    return rows[0].reference_name if rows else None


def bind(code_list: str, code: str, doctype: str, names: list[str]) -> list[str]:
    """Bind ERPNext records to ``code`` in ``code_list``; records already bound in the list are left
    where they are. Returns the names bound now."""
    doc = frappe.get_doc(code_list, code)
    new = [name for name in names if name and not code_for(code_list, doctype, name)]
    for name in new:
        doc.append(TABLE, {"reference_doctype": doctype, "reference_name": name})
    if new:
        doc.save(ignore_permissions=True)
    return new


def sync_one_to_one() -> None:
    """after_install and after_migrate: bind each currency and country code that has no ERPNext record
    to the record GİB's code names (the currency of the same name, the country whose code it is),
    unless that record is bound to another code. The user's bindings are never changed."""
    _fill(
        "UBL TR CurrencyCode", "currency", {name: name for name in frappe.get_all("Currency", pluck="name")}
    )
    _fill(
        "UBL TR Country",
        "country",
        {c.code.upper(): c.name for c in frappe.get_all("Country", fields=["name", "code"]) if c.code},
    )


def _fill(code_list: str, field: str, record_of_code: dict[str, str]) -> None:
    current = dict(frappe.get_all(code_list, fields=["name", field], as_list=True))
    bound = {record for record in current.values() if record}
    for code, record in sorted(current.items()):
        target = record_of_code.get(code)
        if not record and target and target not in bound:
            frappe.db.set_value(code_list, code, field, target, update_modified=False)
            bound.add(target)
