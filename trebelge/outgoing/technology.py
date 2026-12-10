# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Teknoloji Destek invoices (type TEKNOLOJIDESTEK, e-Arşiv only): phones and tablets sold under the
technology support programme. GİB schematron rules 178, 262, 459 (scenarios.json → technology_support):
the buyer is a person (TCKN) and every line names its device, AdditionalItemIdentification with
schemeID TELEFON or TABLET_PC (Item → Teknoloji Destek Cihazı) and the IMEI / serial number (Sales
Invoice Item → Cihaz IMEI / Seri No; the line's only serial number when empty)."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document


def rules() -> dict:
    from trebelge.codelists import scenario_rules

    return scenario_rules()["technology_support"]


def applies(invoice_type: str | None) -> bool:
    return invoice_type == rules()["invoice_type"]


def device_id(item) -> str:
    own = (item.get("gib_device_id") or "").strip()
    if own:
        return own
    serials = [s.strip() for s in (item.get("serial_no") or "").splitlines() if s.strip()]
    return serials[0] if len(serials) == 1 else ""


def problems(si: Document, invoice_type: str | None) -> list[str]:
    if not applies(invoice_type):
        return []
    from trebelge import scenarios

    found = []
    tax_id = (scenarios.customer_tax_id(si) or "").strip()
    if not (tax_id.isdigit() and len(tax_id) == 11):
        found.append(_("{0} faturasında alıcı TCKN'li (11 haneli) bir kişi olmalı.").format(invoice_type))
    schemes = rules()["device_schemes"]
    for item in si.get("items") or []:
        if item.get("gib_device_kind") not in schemes:
            found.append(_("Kalem {0}: Teknoloji Destek Cihazı seçilmeli ({1}).").format(item.idx, ", ".join(schemes)))
        if not device_id(item):
            found.append(_("Kalem {0}: Cihaz IMEI / Seri No girilmeli.").format(item.idx))
    return found


def check(si: Document, invoice_type: str | None) -> None:
    found = problems(si, invoice_type)
    if found:
        frappe.throw("<br>".join(found), title=_("Teknoloji Destek"))


def item_ids(item, invoice_type: str | None) -> list[tuple[str, str]]:
    """(IMEI / serial number, TELEFON | TABLET_PC) of a line (rule 459)."""
    if not applies(invoice_type) or not item.get("gib_device_kind"):
        return []
    return [(device_id(item), item.gib_device_kind)]
