# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Special base invoices (özel matrah, KDV Kanunu md. 23; GİB codes 801-812, type OZELMATRAH).

The KDV is in the price: the Item Tax Template bound to the code has KDV 0 %, so ERPNext adds none.
The e-Belge shows the KDV on the line's special base (Sales Invoice Item → Özel Matrah) at the
template's Özel Matrah KDV Oranı; it counts in the tax totals but not in the payable amount, as in
GİB's sample OZELMATRAH.xml (TaxInclusiveAmount = TaxExclusiveAmount).
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

INVOICE_TYPE = "OZELMATRAH"


def _lines(si: Document, exemptions: dict[str, dict]) -> list:
    return [item for item in si.get("items") or [] if (exemptions.get(item.name) or {}).get("family") == INVOICE_TYPE]


def rate(item) -> float:
    template = item.get("item_tax_template")
    return flt(frappe.db.get_value("Item Tax Template", template, "special_base_rate")) if template else 0.0


def problems(si: Document, exemptions: dict[str, dict]) -> list[str]:
    found = []
    for item in _lines(si, exemptions):
        code = exemptions[item.name]["code"]
        if flt(item.get("gib_special_base")) <= 0:
            found.append(_("Kalem {0}: özel matrah kodu {1} ile kalemin Özel Matrah tutarı girilmeli.").format(item.idx, code))
        if rate(item) <= 0:
            found.append(_("Kalem {0}: {1} kodlu şablonda (Item Tax Template) Özel Matrah KDV Oranı girilmeli.").format(item.idx, code))
    return found


def check(si: Document, exemptions: dict[str, dict]) -> None:
    found = problems(si, exemptions)
    if found:
        frappe.throw("<br>".join(found), title=_("Özel Matrah"))


def apply(si: Document, line_taxes: dict[str, list[dict]], exemptions: dict[str, dict], precision: int) -> None:
    """The KDV rows of the special base lines: the special base, the template's rate and the KDV on it."""
    for item in _lines(si, exemptions):
        code = exemptions[item.name]["code"]
        base = abs(flt(item.get("gib_special_base"), precision))
        percent = rate(item)
        for row in line_taxes.get(item.name, []):
            if row.get("code") == code:
                row.update(taxable=base, rate=percent, tax=flt(base * percent / 100, precision), included=True)
