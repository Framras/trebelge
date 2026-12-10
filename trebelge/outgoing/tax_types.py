# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The GİB tax type of each tax row of a Sales Invoice.

The code is on the Item Tax Template, as for received invoices: each template row carries its GİB
Vergi Kodu (Item Tax Template Detail → gib_tax_code; ÖTV 0074, Konaklama Vergisi 0059, …). A tax row
of the invoice takes the code of its account on the templates of the invoice's lines. A row no line's
template codes, or codes with a withholding code (written under WithholdingTaxTotal, not here), is
KDV (0015), so invoices with KDV alone are unchanged.

Direction: the same codes are used on sales and purchases. A template marked "GİB Alış Şablonu" is a
purchase template (received invoices take their accounts from those); one on a sales line is warned
about on save (direction_hint), not refused: the user decides.

ÖTV (0071, 0073-0077, 9077) is a row of its own, on net total or as an amount. The KDV on top of it
(KDV's base includes ÖTV) is ERPNext's "On Previous Row Total" over the ÖTV row: its base on a line is
the net amount and the line's amounts of the rows up to that row (earlier_rows). Konaklama Vergisi
(0059) is a row of its own too; an invoice with it is KONAKLAMAVERGISI (scenarios.json →
accommodation_tax).

An exemption code is for one tax (its code-list entry's Vergi: KDV, ÖTV, Konaklama Vergisi; 703/704
both KDV and ÖTV): it is written on that tax's subtotals of the line only (scenarios.json →
tax_type_codes).
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document

KDV = "0015"
CODE_LIST = "UBL TR TaxTypeCode"
PREVIOUS_ROW_TOTAL = "On Previous Row Total"


def template_codes(templates) -> dict[str, dict[str, str]]:
    """Item Tax Template -> its tax accounts -> their GİB tax types (rows without one left out)."""
    from trebelge.codelists import gib_code_lists

    templates = sorted({t for t in templates if t})
    if not templates:
        return {}
    tax_types = set(gib_code_lists().get("TaxType", []))
    found: dict[str, dict[str, str]] = {}
    for row in frappe.get_all(
        "Item Tax Template Detail",
        filters={"parent": ["in", templates], "parenttype": "Item Tax Template"},
        fields=["parent", "tax_type", "gib_tax_code"],
    ):
        if row.gib_tax_code in tax_types:
            found.setdefault(row.parent, {})[row.tax_type] = row.gib_tax_code
    return found


def row_types(si: Document) -> dict[str, str]:
    """Tax row name -> its GİB tax type: the code of its account on the lines' Item Tax Templates,
    else KDV. One account with two different codes on the invoice's templates is refused."""
    codes = template_codes(item.get("item_tax_template") for item in si.get("items") or [])
    types = {}
    for tax in si.get("taxes") or []:
        found = {by_account[tax.account_head] for by_account in codes.values() if by_account.get(tax.account_head)}
        if len(found) > 1:
            frappe.throw(
                _("Satır {0} ({1}): kalemlerin vergi şablonlarında bu hesaba farklı GİB vergi kodları verilmiş: {2}.").format(
                    tax.idx, tax.account_head, ", ".join(sorted(found))
                )
            )
        types[tax.name] = found.pop() if found else KDV
    return types


def purchase_templates(templates) -> list[str]:
    """Those of ``templates`` marked GİB Alış Şablonu (purchase direction)."""
    templates = sorted({t for t in templates if t})
    if not templates:
        return []
    return frappe.get_all("Item Tax Template", filters={"name": ["in", templates], "gib_purchase_template": 1}, pluck="name")


def direction_hint(doc) -> str | None:
    """Save warning on a sales document whose lines use a purchase template (GİB Alış Şablonu)."""
    found = purchase_templates(item.get("item_tax_template") for item in doc.get("items") or [])
    if not found:
        return None
    return _(
        "Satış belgesinde alış için işaretli vergi şablonu (GİB Alış Şablonu) kullanılmış: {0}. GİB vergi kodları "
        "satışta ve alışta aynıdır; satışta işaretsiz (satış) şablonu seçin."
    ).format(", ".join(found))


def check_codes(types: dict[str, str]) -> None:
    from trebelge.codelists import validate_for_production

    for code in sorted(set(types.values()) - {KDV}):
        validate_for_production("TaxTypeCode", code)


def scheme_name(code: str) -> str:
    """TaxScheme/Name: KDV as in GİB's samples, else the code list's short name or name."""
    if code == KDV:
        return "KDV"
    values = frappe.db.get_value(CODE_LIST, code, ["taxtypeshortname", "taxtypename"], as_dict=True) or {}
    return values.get("taxtypeshortname") or values.get("taxtypename") or code


def codes_of(tax_label: str | None) -> set[str]:
    """The tax types the tax of an exemption code (its Vergi: "KDV", "ÖTV", "KDV, ÖTV", …) stands on."""
    from trebelge.codelists import scenario_rules

    mapping = scenario_rules()["tax_type_codes"]
    codes: set[str] = set()
    for label in (tax_label or "KDV").split(","):
        codes |= set(mapping.get(label.strip(), ()))
    return codes or {KDV}


def accommodation_rules() -> dict:
    from trebelge.codelists import scenario_rules

    return scenario_rules()["accommodation_tax"]


def has_accommodation_tax(si: Document, types: dict[str, str] | None = None) -> bool:
    """A Konaklama Vergisi row with an amount: the invoice is KONAKLAMAVERGISI."""
    types = types if types is not None else row_types(si)
    code = accommodation_rules()["tax_type"]
    return any(types.get(tax.name) == code and tax.get("tax_amount") for tax in si.get("taxes") or [])


def earlier_rows(si: Document, tax: Document) -> list[str]:
    """The rows an "On Previous Row Total" row is on: those up to its Reference Row #."""
    from frappe.utils import cint

    upto = cint(tax.row_id)
    if not upto or upto >= tax.idx:
        frappe.throw(_("Satır {0}: önceki satır toplamı üzerinden vergi, önceki bir satırı göstermeli.").format(tax.idx))
    return [other.name for other in si.taxes if other.idx <= upto]
