# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Hal Kayıt Sistemi (HKS): sales of goods registered in the wholesale market system.

GİB (scenarios.json → hks): an HKS invoice is the HKS scenario on e-Fatura (types as any invoice:
SATIS, …) and on e-Arşiv the HKS types (SATIS → HKSSATIS); a despatch is HKSIRSALIYE. Every line
carries the goods' 19-character künye number as AdditionalItemIdentification schemeID KUNYENO
(schematron HKSInvioceCheck, DespatchAdviceHKSKunyeCheck; sample HKS-Ornek1.xml), from the row's
HKS Künye No. The commission merchant's invoice (KOMISYONCU, HKSKOMISYONCU) is not produced: GİB
publishes no guide for its deduction lines."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document


def rules() -> dict:
    from trebelge.codelists import scenario_rules

    return scenario_rules()["hks"]


def applies(profile: str | None, invoice_type: str | None = None) -> bool:
    """An HKS invoice or despatch: its scenario, or on e-Arşiv an HKS type."""
    found = rules()
    return profile in (found["profile"], found["despatch_profile"]) or invoice_type in set(found["earchive_types"].values())


def earchive_type(invoice_type: str) -> str:
    """The e-Arşiv type of an HKS invoice's type (SATIS → HKSSATIS); others keep theirs."""
    return rules()["earchive_types"].get(invoice_type, invoice_type)


def kunye(item) -> str:
    return (item.get("hks_kunye_no") or "").strip()


def problems(doc: Document, profile: str | None, invoice_type: str | None = None) -> list[str]:
    if not applies(profile, invoice_type):
        return []
    length = rules()["length"]
    return [
        _("Kalem {0}: HKS Künye No {1} karakter olmalı.").format(item.idx, length)
        for item in doc.get("items") or []
        if len(kunye(item)) != length
    ]


def check(doc: Document, profile: str | None, invoice_type: str | None = None) -> None:
    found = problems(doc, profile, invoice_type)
    if found:
        frappe.throw("<br>".join(found), title=_("Hal Kayıt Sistemi (HKS)"))


def item_ids(item, profile: str | None, invoice_type: str | None = None) -> list[tuple[str, str]]:
    """(künye number, KUNYENO) of an HKS line."""
    if not applies(profile, invoice_type) or not kunye(item):
        return []
    return [(kunye(item), rules()["scheme"])]
