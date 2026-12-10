# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""İnşaat Demiri İzleme Sistemi (IDIS): deliveries of reinforcing steel notified to the system.

GİB's guide (İDİS Kapsamında Yapılan Teslimlere İlişkin Fatura ve İrsaliye Teknik Kılavuzu v1.0) and
schematron (scenarios.json → idis): the IDIS invoice and IDISIRSALIYE despatch carry on the seller
the shipment number IDIS gave (PartyIdentification schemeID SEVKIYATNO: SE- or ES- and 7 digits)
and on every line at least one label number (AdditionalItemIdentification schemeID ETIKETNO: 2
letters and 7 digits). From the document's IDIS Sevkiyat No and the rows' IDIS Etiket No (one per
line of the field); both carry from the delivery note to its invoice. IDIS is an e-Fatura /
e-İrsaliye scenario; an invoice to a buyer who is no e-Fatura user is an ordinary e-Arşiv one."""

from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.model.document import Document


def rules() -> dict:
    from trebelge.codelists import scenario_rules

    return scenario_rules()["idis"]


def applies(profile: str | None) -> bool:
    found = rules()
    return profile in (found["profile"], found["despatch_profile"])


def shipment_no(doc) -> str:
    return (doc.get("idis_shipment_no") or "").strip().upper()


def labels(item) -> list[str]:
    return [line.strip().upper() for line in (item.get("idis_label_nos") or "").splitlines() if line.strip()]


def problems(doc: Document, profile: str | None) -> list[str]:
    if not applies(profile):
        return []
    found = rules()
    result = []
    if not re.fullmatch(found["shipment_pattern"], shipment_no(doc)):
        result.append(_("IDIS Sevkiyat No SE-0000000 ya da ES-0000000 biçiminde olmalı."))
    for item in doc.get("items") or []:
        values = labels(item)
        if not values:
            result.append(_("Kalem {0}: en az bir IDIS Etiket No girilmeli.").format(item.idx))
        wrong = [v for v in values if not re.fullmatch(found["label_pattern"], v)]
        if wrong:
            result.append(
                _("Kalem {0}: IDIS Etiket No 2 harf ve 7 rakam olmalı: {1}.").format(item.idx, ", ".join(wrong))
            )
    return result


def check(doc: Document, profile: str | None) -> None:
    found = problems(doc, profile)
    if found:
        frappe.throw("<br>".join(found), title=_("İnşaat Demiri İzleme Sistemi (IDIS)"))


def supplier_identifications(doc, profile: str | None) -> list[dict]:
    """The seller's SEVKIYATNO PartyIdentification on an IDIS document."""
    if not applies(profile) or not shipment_no(doc):
        return []
    return [{"id": shipment_no(doc), "schemeid": rules()["shipment_scheme"]}]


def item_ids(item, profile: str | None) -> list[tuple[str, str]]:
    """(label number, ETIKETNO) of each of an IDIS line's labels."""
    if not applies(profile):
        return []
    scheme = rules()["label_scheme"]
    return [(value, scheme) for value in labels(item)]
