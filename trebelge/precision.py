"""Precisions of e-Belge amounts, from settings, never fixed numbers.

- Amounts (line totals, taxes, totals) are on the currency's Smallest Currency Fraction Value
  (Currency); without one, on the decimals of the currency's number format.
- Unit prices, exchange rates and ratios keep the system's precision (System Settings: Currency
  Precision, else Float Precision); quantities its Float Precision.
"""

from __future__ import annotations

from decimal import Decimal

import frappe
from frappe.utils import cint, flt
from frappe.utils.data import get_currency_precision
from frappe.utils.number_format import NumberFormat

DEFAULT_NUMBER_FORMAT = "#,###.##"


def smallest_fraction(currency: str | None) -> float:
    """The currency's Smallest Currency Fraction Value; else one unit of its number format's last decimal."""
    values = currency and frappe.db.get_value(
        "Currency", currency, ["smallest_currency_fraction_value", "number_format"], as_dict=True, cache=True
    )
    if values and flt(values.smallest_currency_fraction_value):
        return flt(values.smallest_currency_fraction_value)
    number_format = (values and values.number_format) or frappe.db.get_default("number_format") or DEFAULT_NUMBER_FORMAT
    return 10.0 ** -NumberFormat.from_string(number_format).precision


def amount_precision(currency: str | None) -> int:
    """Decimals of the currency's smallest fraction: 0.01 → 2, 0.05 → 2, 1 → 0."""
    exponent = Decimal(repr(smallest_fraction(currency))).normalize().as_tuple().exponent
    return max(0, -cint(exponent))


def quantity_precision() -> int:
    """System Settings: Float Precision; else Frappe's default for floats."""
    return cint(frappe.db.get_default("float_precision")) or 3


def unit_precision() -> int:
    """System Settings: Currency Precision, else Float Precision; else Frappe's default for floats."""
    precision = get_currency_precision()
    if precision is None:
        precision = quantity_precision()
    return precision
