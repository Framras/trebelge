"""ERPNext records bound to GİB code-list entries.

ERPNext's own records are not changed: the user binds them to a code on the code-list entry.
- Lists where several ERPNext records may share one code have the table "ERPNext Kayıtları"
  (UBL TR ERPNext Binding): units (UOM "Adet" and "Nos" -> C62), payment means, exemption codes (the
  document's Tax Category) and withholding codes (the line's Item Tax Template). One row may be "Varsayılan": the record a received document's code is read into.
- One-to-one lists use a single Link: UBL TR CurrencyCode.currency, UBL TR Country.country.
A record is bound to one code per list.

``code_for`` gives the code of an ERPNext record (outgoing documents), ``record_for`` the record of
a code (received documents). Neither looks at "Devre Dışı" / "Standart Dışı": a bound code that is
closed is refused by ``codelists.validate_for_production``, with that reason, not reported as unbound.
"""

from __future__ import annotations

from collections import Counter

import frappe
from frappe import _

BINDING = "UBL TR ERPNext Binding"
UNITS = "UBL TR Unitcodes"
TABLE = "erpnext_records"
# code list -> the ERPNext doctypes it binds
BOUND: dict[str, tuple[str, ...]] = {
    "UBL TR Unitcodes": ("UOM",),
    "UBL TR Paymentmeanscode": ("Mode of Payment",),
    "UBL TR TaxExemptionReasonCode": ("Tax Category",),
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


def bind_units_by_common_code() -> None:
    """Bind each UOM with a Common Code to that code in UBL TR Unitcodes (the code entry is created
    when missing). UOMs already bound are left. When several UOMs share a code, the one used most in
    documents comes first: received documents read the code into it, unless the user marks another
    row Varsayılan. UOM.common_code itself is ERPNext's and is not changed."""
    used = Counter()
    for table in ("Sales Invoice Item", "Delivery Note Item", "Purchase Invoice Item", "Purchase Receipt Item"):
        for uom, count in frappe.get_all(table, fields=["uom", {"COUNT": "*", "as": "n"}], group_by="uom", as_list=True):
            used[uom] += count
    by_code: dict[str, list[str]] = {}
    for uom in frappe.get_all("UOM", filters={"common_code": ["is", "set"]}, fields=["name", "common_code"]):
        code = uom.common_code.strip()
        if code:
            by_code.setdefault(code, []).append(uom.name)
    for code, names in sorted(by_code.items()):
        names.sort(key=lambda name: (-used[name], name))
        if not frappe.db.exists(UNITS, code):
            frappe.get_doc({"doctype": UNITS, "unitcode": code, "unitcodename": names[0], "type": "UNECE Rec.20"}).insert(
                ignore_permissions=True
            )
        bind(UNITS, code, "UOM", names)


def bind_units_later() -> None:
    """after_install: a new install runs no patches. The worker binds the units, once the scheduler
    runs: the setup wizard turns it on, and ERPNext creates its UOMs there."""
    from trebelge import background

    background.add("unit_bindings")


def move_exemptions_to_categories() -> None:
    """Background work after the update: exemption codes were bound to Item Tax Templates, now to the Tax
    Category. A category gets a code when every template listed under it (Item / Item Group → Item Tax)
    is bound to that one code. A template with no such category, or also listed under another one, keeps
    its row for the user to settle (report e-Belge Kurulum Kontrolü)."""
    code_list = "UBL TR TaxExemptionReasonCode"
    code_of = exemption_templates()
    if not code_of:
        return
    templates_of: dict[str, set[str]] = {}
    for row in frappe.get_all(
        "Item Tax",
        filters={"parenttype": ["in", ["Item", "Item Group"]], "tax_category": ["is", "set"]},
        fields=["item_tax_template", "tax_category"],
    ):
        templates_of.setdefault(row.tax_category, set()).add(row.item_tax_template)
    codes = codes_for(code_list, "Tax Category", list(templates_of))
    for category, templates in templates_of.items():
        found = {code_of.get(template) for template in templates}
        if category not in codes and len(found) == 1 and None not in found:
            codes[category] = found.pop()
    for code in sorted(set(code_of.values())):
        doc = frappe.get_doc(code_list, code)
        bound = {row.reference_name for row in doc.get(TABLE) if row.reference_doctype == "Tax Category"}
        for category in sorted(name for name, its_code in codes.items() if its_code == code and name not in bound):
            doc.append(TABLE, {"reference_doctype": "Tax Category", "reference_name": category})
        for row in list(doc.get(TABLE)):
            if row.reference_doctype != "Item Tax Template":
                continue
            listed = [name for name, templates in templates_of.items() if row.reference_name in templates]
            if listed and all(codes.get(name) == code for name in listed):
                doc.remove(row)
        doc.flags.ignore_validate = True  # a template row left for the user is no longer allowed
        doc.save(ignore_permissions=True)


def exemption_templates() -> dict[str, str]:
    """Item Tax Template -> exemption code, for the rows from before the codes moved to the Tax Category."""
    return dict(
        frappe.get_all(
            BINDING,
            filters={
                "parenttype": "UBL TR TaxExemptionReasonCode",
                "parentfield": TABLE,
                "reference_doctype": "Item Tax Template",
            },
            fields=["reference_name", "parent"],
            as_list=True,
        )
    )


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
