# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Received export-registered (702) e-Fatura: our own DİİB on the Purchase Invoice rows.

A supplier selling to us under our DİİB writes on every line the DİİB line code as the customs
declaration issuer's ALICIDIBSATIRKOD (``InvoiceLine/Delivery/Shipment/TransportHandlingUnit/
CustomsDeclaration/IssuerParty``). The draft Purchase Invoice row gets that code
(``gib_diib_line_code``, trtaxoffices), read-only there: it is the supplier's. The code does not name the DİİB itself: the row's ``diib``
is filled only when the company has exactly one submitted DİİB; otherwise the user picks it.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document

from trebelge.outgoing.export import DIIB_SCHEME
from trtaxoffices.dahilde_isleme.lines import FIELD, LINE_CODE, LINE_CODE_FIXED, LINE_CODE_LENGTH


def line_codes(lines: list[str]) -> dict[str, str]:
    """UBL TR InvoiceLine -> its ALICIDIBSATIRKOD (the first one), for the lines carrying one."""
    if not lines:
        return {}
    deliveries = _children("UBL TR Deliveries", lines, "delivery")
    shipments = _links("UBL TR Delivery", _values(deliveries), "shipment")
    units = _children("UBL TR TransportHandlingUnits", _values(shipments), "transporthandlingunit")
    declarations = _children("UBL TR CustomsDeclarations", _values(units), "customsdeclaration")
    issuers = _links("UBL TR CustomsDeclaration", _values(declarations), "issuerparty")
    codes: dict[str, str] = {}
    if _values(issuers):
        for row in frappe.get_all(
            "UBL TR PartyIdentification",
            filters={"parenttype": "UBL TR Party", "parent": ["in", _values(issuers)], "schemeid": DIIB_SCHEME},
            fields=["parent", "id"],
            order_by="idx asc",
        ):
            codes.setdefault(row.parent, (row.id or "").strip())

    found: dict[str, str] = {}
    for line in lines:
        for delivery in deliveries.get(line, []):
            for unit in units.get(shipments.get(delivery), []):
                for declaration in declarations.get(unit, []):
                    code = codes.get(issuers.get(declaration))
                    if code:
                        found.setdefault(line, code)
    return found


def _children(doctype: str, parents: list[str], field: str) -> dict[str, list[str]]:
    """Rows of a Table MultiSelect child: parent -> [linked names], in row order."""
    result: dict[str, list[str]] = {}
    if not parents:
        return result
    for row in frappe.get_all(
        doctype, filters={"parent": ["in", parents]}, fields=["parent", field], order_by="idx asc"
    ):
        if row.get(field):
            result.setdefault(row.parent, []).append(row.get(field))
    return result


def _links(doctype: str, names: list[str], field: str) -> dict[str, str]:
    if not names:
        return {}
    return {
        row.name: row.get(field)
        for row in frappe.get_all(doctype, filters={"name": ["in", names]}, fields=["name", field])
        if row.get(field)
    }


def _values(mapping: dict) -> list[str]:
    values = []
    for value in mapping.values():
        values.extend(value if isinstance(value, list) else [value])
    return list(dict.fromkeys(values))


def company_permits(company: str) -> list[str]:
    """The company's submitted DİİBs (TR DIIB held by the Company)."""
    return frappe.get_all(
        "TR DIIB",
        filters={"party_type": "Company", "party": company, "docstatus": 1},
        pluck="name",
        order_by="belge_tarihi desc",
    )


def row_values(code: str | None, permits: list[str]) -> dict:
    """The Purchase Invoice row's DİİB fields for a received line code."""
    if not code or len(code) > LINE_CODE_LENGTH:
        return {}
    values = {LINE_CODE: code, LINE_CODE_FIXED: 1}
    if len(permits) == 1:
        values[FIELD] = permits[0]
    return values


def note(pi: Document, codes: dict[str, str], permits: list[str]) -> None:
    """Say on the draft what the user still has to do about the DİİB."""
    if not codes:
        return
    too_long = sorted({code for code in codes.values() if len(code) > LINE_CODE_LENGTH})
    if too_long:
        pi.add_comment(
            "Comment",
            _("Uyarı: e-faturadaki DİİB satır kodu {0} karakterden uzun, satıra yazılmadı: {1}.").format(
                LINE_CODE_LENGTH, ", ".join(too_long)
            ),
        )
    if not permits:
        pi.add_comment(
            "Comment",
            _("Uyarı: e-fatura ihraç kayıtlı (DİİB satır kodlarıyla) ama {0} şirketinin onaylanmış bir DİİB'i yok. "
              "DİİB'i girip satırlarda seçin.").format(pi.company),
        )
    elif len(permits) > 1:
        pi.add_comment(
            "Comment",
            _("e-fatura ihraç kayıtlı (DİİB satır kodlarıyla); şirketin birden çok DİİB'i var: satırlarda doğru DİİB'i seçin."),
        )
