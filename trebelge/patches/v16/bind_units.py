"""C3a: units are read through the code list's bindings, no longer from UOM.common_code.

Each UOM with a Common Code is bound to that code in UBL TR Unitcodes (the code entry is created
when missing, as the builder used to). UOMs already bound are left. When several UOMs share a code,
the one used most in documents comes first: received documents read the code into it, unless the
user marks another row Varsayılan. UOM.common_code itself is ERPNext's and is not changed.
"""

from collections import Counter

import frappe

from trebelge.bindings import bind

UNITS = "UBL TR Unitcodes"


def execute() -> None:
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
