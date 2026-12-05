# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Stock Entry -> "Muhtelif Müşteriler" e-İrsaliye (hot sale, sıcak satış).

When the buyers and quantities are not known at dispatch (goods loaded on a sales van), GİB
requires an e-İrsaliye issued to "Muhtelif Müşteriler" with VKN 5555555555 before the goods
leave (GİB e-İrsaliye Uygulama Kılavuzu v1.2, 8 and 15.37). Invoices (e-Fatura / e-Arşiv) are
issued to the actual buyers at delivery.

In ERPNext the loading is a Material Transfer Stock Entry from the depot to the van warehouse:
- despatch address = the Stock Entry's source warehouse address, delivery address (and the
  receiver's address) = its target warehouse address;
- transport = the Stock Entry's driver and plate (trebelge custom fields "Şoför" and "Araç
  Plakası"), written as for Delivery Notes;
- lines = the Stock Entry rows with their quantity and unit.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document

from trebelge.closed import refuse_closed
from trebelge.outgoing.delivery_note import (
    DESPATCH_PROFILE,
    add_lines,
    check_number,
    check_transport,
    new_despatch,
    shipment,
)
from trebelge.outgoing.sales_invoice import _party

MISC_CUSTOMERS_TAX_ID = "5555555555"
MISC_CUSTOMERS_NAME = "Muhtelif Müşteriler"
TRANSFER = "Material Transfer"


def make_ubl_despatch_from_stock_entry(stock_entry: str, despatch_id: str, ettn: str | None = None) -> str:
    """Create the "Muhtelif Müşteriler" UBL TR Despatch Advice of a Stock Entry; return its UUID
    (``ettn`` when given: a despatch sent again keeps its ETTN)."""
    se: Document = frappe.get_doc("Stock Entry", stock_entry)
    refuse_closed(se)
    _check(se, despatch_id)
    receiver = _party(
        tax_id=MISC_CUSTOMERS_TAX_ID,
        name=MISC_CUSTOMERS_NAME,
        address=se.target_warehouse_address,
        tax_office=None,
        telephone=None,
        email=None,
        label=MISC_CUSTOMERS_NAME,
    )
    despatch = new_despatch(
        se,
        despatch_id,
        DESPATCH_PROFILE,
        customer_party=receiver,
        shipment=shipment(
            se,
            delivery_address=se.target_warehouse_address,
            despatch_address=se.source_warehouse_address,
            transporter=None,
        ),
        ettn=ettn,
    )
    add_lines(despatch, se.items, {})
    despatch.insert(ignore_permissions=True)
    return despatch.name


def _check(se: Document, despatch_id: str) -> None:
    if se.docstatus != 1:
        frappe.throw(_("{0} onaylanmamış; e-İrsaliyesi oluşturulamaz.").format(se.name))
    if se.purpose != TRANSFER:
        frappe.throw(_("{0}: yalnız depolar arası transfer (Material Transfer) sıcak satış e-İrsaliyesi olur.").format(se.name))
    if any(not row.s_warehouse or not row.t_warehouse for row in se.items):
        frappe.throw(_("{0}: her satırda kaynak ve hedef depo olmalı.").format(se.name))
    if not se.source_warehouse_address:
        frappe.throw(_("{0}: kaynak depo adresi (sevk adresi) seçilmemiş.").format(se.name))
    if not se.target_warehouse_address:
        frappe.throw(_("{0}: hedef depo adresi (teslimat adresi) seçilmemiş.").format(se.name))
    check_number(se, despatch_id)
    check_transport(se)
