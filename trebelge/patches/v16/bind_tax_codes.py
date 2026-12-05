"""C3c: exemption and withholding codes are read through the code lists' bindings, no longer from
Item Tax Template → "GİB Muafiyet Kodu" (gib_tax_exemption_reason) and "GİB Tevkifat Kodu"
(gib_withholding_code).

Each template with a code is bound to it in UBL TR TaxExemptionReasonCode / UBL TR Withholdingtaxcode;
templates already bound are left. The custom fields stay until package C4 removes them.
"""

import frappe

from trebelge.bindings import bind

FIELDS = {
    "gib_tax_exemption_reason": "UBL TR TaxExemptionReasonCode",
    "gib_withholding_code": "UBL TR Withholdingtaxcode",
}


def execute() -> None:
    for field, code_list in FIELDS.items():
        if not frappe.db.has_column("Item Tax Template", field):
            continue
        by_code: dict[str, list[str]] = {}
        for row in frappe.get_all("Item Tax Template", filters={field: ["is", "set"]}, fields=["name", field], order_by="name"):
            by_code.setdefault(row[field], []).append(row.name)
        for code, names in sorted(by_code.items()):
            if frappe.db.exists(code_list, code):
                bind(code_list, code, "Item Tax Template", names)
