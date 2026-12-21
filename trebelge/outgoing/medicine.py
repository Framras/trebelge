# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""İlaç ve Tıbbi Cihaz (ILAC_TIBBICIHAZ): sales of medicines and medical devices.

GİB's guide (İlaç ve Tıbbi Cihaz Teslimlerine İlişkin Fatura Teknik Kılavuzu v1.2, 2.1.2) and
schematron (scenarios.json → medicine): every line carries at least one AdditionalItemIdentification,
schemeID ILAC (medicine), TIBBICIHAZ (medical device) or DIGER with ID 1111111111 (anything else).

Which goods are tracked, and their IDs, is not trebelge's: the app of the tracking system supplies them
(medical devices, ÜTS: trsbuts) through the hook ``trebelge_medicine_line_ids``, a method
``(item) -> list[(ID, schemeID)] | None`` called for every document row. None: not goods of that app.
An empty list: its goods, but the IDs cannot be given (the invoice stops). Without such an app trebelge
does not offer the scenario (``scenarios.supported_profiles``)."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document

HOOK = "trebelge_medicine_line_ids"


def rules() -> dict:
    from trebelge.codelists import scenario_rules

    return scenario_rules()["medicine"]


def applies(profile: str | None) -> bool:
    return profile == rules()["profile"]


def tracked_ids(item) -> list[tuple[str, str]] | None:
    """The row's (ID, schemeID) from the apps that supply them; None when it is no app's goods."""
    answers = [frappe.get_attr(method)(item) for method in frappe.get_hooks(HOOK)]
    given = [ids for ids in answers if ids is not None]
    return [tuple(row) for ids in given for row in ids] if given else None


def problems(doc: Document, profile: str | None) -> list[str]:
    if not applies(profile):
        return []
    return [
        _(
            "Kalem {0}: ilaç / tıbbi cihaz kimliği oluşturulamadı; ürünün takip bilgilerini, partisini, "
            "seri numarasını ve tarihlerini kontrol edin."
        ).format(item.idx)
        for item in doc.get("items") or []
        if tracked_ids(item) == []
    ]


def check(doc: Document, profile: str | None) -> None:
    found = problems(doc, profile)
    if found:
        frappe.throw("<br>".join(found), title=_("İlaç ve Tıbbi Cihaz"))


def item_ids(item, profile: str | None) -> list[tuple[str, str]]:
    if not applies(profile):
        return []
    ids = tracked_ids(item)
    if ids is None:
        other = rules()["other"]
        return [(other["id"], other["scheme"])]
    return ids
