# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Electric vehicle charging invoices (types SARJ and SARJANLIK; scenario ENERJI on e-Fatura).

GİB schematron rules 177, 289, 382, 386, 509 and samples SARJ.xml, SARJANLIK.xml; the values are in
scenarios.json → energy. The type is chosen on the Sales Invoice (e-Belge Fatura Tipi):
- the vehicle's plate is a buyer identification (schemeID PLAKA);
- the charging time is InvoicePeriod with start and end date and time;
- SARJ: the ESU report is an AdditionalDocumentReference (ID schemeID ESURaporID, a GUID, and its date);
- SARJANLIK: every line has the charging unit's serial number (ItemInstance/SerialID).
"""

from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime

GUID = re.compile(r"^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$")  # rule 386


def rules() -> dict:
    from trebelge.codelists import scenario_rules

    return scenario_rules()["energy"]


def invoice_types() -> list[str]:
    from trebelge import scenarios

    return scenarios._listed(scenarios.profile_rule(rules()["profile"]).invoice_types)


def applies(invoice_type: str | None) -> bool:
    return bool(invoice_type) and invoice_type in invoice_types()


def plate(si: Document) -> str:
    return re.sub(r"\s+", "", si.get("vehicle_plate") or "").upper()


def problems(si: Document, invoice_type: str | None) -> list[str]:
    if not applies(invoice_type):
        return []
    found = []
    rule = rules()
    if not re.match(rule["plate_pattern"], plate(si)):
        found.append(_("{0} faturasında Araç Plakası girilmeli (harf, rakam; ör. 35ABC123).").format(invoice_type))
    start, end = si.get("charge_start"), si.get("charge_end")
    if not start or not end:
        found.append(_("{0} faturasında Şarj Başlangıcı ve Bitişi (tarih ve saat) girilmeli.").format(invoice_type))
    elif _ends_before_start(si):
        found.append(_("Şarj Bitişi başlangıçtan önce olamaz."))
    if invoice_type in rule["report_types"]:
        if not GUID.match((si.get("esu_report_id") or "").strip()):
            found.append(_("{0} faturasında ESU Rapor ID (GUID) girilmeli.").format(invoice_type))
        if not si.get("esu_report_date"):
            found.append(_("{0} faturasında ESU Rapor Tarihi girilmeli.").format(invoice_type))
    if invoice_type in rule["serial_types"] and not (si.get("esu_serial_no") or "").strip():
        found.append(_("{0} faturasında Şarj Ünitesi Seri No girilmeli.").format(invoice_type))
    return found


def _ends_before_start(si: Document) -> bool:
    start, end = si.get("charge_start"), si.get("charge_end")
    return bool(start and end and get_datetime(end) < get_datetime(start))


def check(si: Document, invoice_type: str | None) -> None:
    """Only what GİB's schematron does not refuse itself: it does not compare the two times."""
    if applies(invoice_type) and _ends_before_start(si):
        frappe.throw(_("Şarj Bitişi başlangıçtan önce olamaz."), title=_("Elektrikli Araç Şarjı"))


def identifications(si: Document, invoice_type: str | None) -> list[dict]:
    """The buyer's vehicle plate (rule 289)."""
    return [{"id": plate(si), "schemeid": rules()["plate_scheme"]}] if applies(invoice_type) and plate(si) else []


def add_fields(invoice: Document, si: Document, invoice_type: str | None) -> None:
    from trebelge.outgoing.sales_invoice import _insert

    if not applies(invoice_type):
        return
    # get_datetime makes "now" of an empty value: a missing time is left out, for GİB to refuse.
    if si.get("charge_start") and si.get("charge_end"):
        start, end = get_datetime(si.charge_start), get_datetime(si.charge_end)
        invoice.startdate, invoice.starttime = start.date(), start.strftime("%H:%M:%S")
        invoice.enddate, invoice.endtime = end.date(), end.strftime("%H:%M:%S")
    if invoice_type in rules()["report_types"] and (si.get("esu_report_id") or "").strip() and si.get("esu_report_date"):
        reference = _insert(
            "UBL TR DocumentReference",
            {"id": si.esu_report_id.strip(), "idschemeid": rules()["report_scheme"], "issuedate": str(si.esu_report_date)},
        )
        invoice.append("additionaldocumentreference", {"documentreference": reference})


def line_instances(si: Document, invoice_type: str | None) -> list[str]:
    """SARJANLIK: the charging unit's serial number on every line (rule 509)."""
    from trebelge.outgoing.sales_invoice import _record

    if not applies(invoice_type) or invoice_type not in rules()["serial_types"] or not (si.get("esu_serial_no") or "").strip():
        return []
    return [_record("UBL TR ItemInstance", {"serialid": si.esu_serial_no.strip()})]
