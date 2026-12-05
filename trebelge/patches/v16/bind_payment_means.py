"""C3b: payment means are read through the code list's bindings, no longer from
Mode of Payment → "GİB Ödeme Şekli" (gib_payment_means).

Each Mode of Payment with a GİB code is bound to it in UBL TR Paymentmeanscode; modes already bound
are left. The custom field stays until package C4 removes it.
"""

import frappe

from trebelge.bindings import bind

MEANS = "UBL TR Paymentmeanscode"


def execute() -> None:
    if not frappe.db.has_column("Mode of Payment", "gib_payment_means"):
        return
    by_code: dict[str, list[str]] = {}
    for mode in frappe.get_all("Mode of Payment", filters={"gib_payment_means": ["is", "set"]}, fields=["name", "gib_payment_means"], order_by="name"):
        by_code.setdefault(mode.gib_payment_means, []).append(mode.name)
    for code, names in sorted(by_code.items()):
        if frappe.db.exists(MEANS, code):
            bind(MEANS, code, "Mode of Payment", names)
