# Copyright (c) 2026, Framras AS and contributors
# For license information, please see license.txt

"""The "e-Belge" group in the Connections of Customer and Supplier.

trebelge adds its own records here; an integrator app adds its records to the same group with
``add_items`` from its own ``override_doctype_dashboards`` hook. Each record is found through its
``customer`` or ``supplier`` field, the dashboard's default fieldname.
"""

from __future__ import annotations

from frappe import _


def add_items(data: dict, items: list[str]) -> dict:
	"""Add ``items`` (DocTypes) to the "e-Belge" group of a dashboard's ``data``, once each."""
	label = _("e-Belge")
	transactions = data.setdefault("transactions", [])
	group = next((g for g in transactions if g.get("label") == label), None)
	if group is None:
		group = {"label": label, "items": []}
		transactions.append(group)
	group["items"].extend(item for item in items if item not in group["items"])
	return data


def customer_dashboard(data: dict) -> dict:
	"""override_doctype_dashboards on Customer: the documents sent to the customer, and the return
	invoices and İrsaliye Yanıtı received from it."""
	return add_items(data, ["TR GIB Giden e-Belge", "TR GIB Gelen e-Belge"])


def supplier_dashboard(data: dict) -> dict:
	"""override_doctype_dashboards on Supplier: the return invoices sent to the supplier, and the
	e-Fatura and e-İrsaliye received from it."""
	return add_items(data, ["TR GIB Giden e-Belge", "TR GIB Gelen e-Belge"])
