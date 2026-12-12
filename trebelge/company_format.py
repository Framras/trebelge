# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Dates, times and numbers in the text of an e-Belge as the company's country writes them.

Text written for people (notes, values given to note templates, texts written into ERPNext records
from received e-Belgeler) follows the company's country, not the user's or the site's settings:

- dates and times: the country's Country record (Date Format, Time Format);
- numbers: the Currency record of the country's currency (Number Format), the currency being the
  one Frappe's country data names for the country.

What a record leaves empty comes from the site's System Settings. The UBL-TR XML itself keeps the
formats GİB's schema requires (ISO dates, plain decimals); this module is never used for it.
"""

from __future__ import annotations

import frappe
from frappe.utils import flt, fmt_money, format_date as frappe_format_date, format_time as frappe_format_time


def country(company: str | None) -> str | None:
    return frappe.get_cached_value("Company", company, "country") if company else None


def date_format(company: str | None) -> str | None:
    """The country's Date Format (Frappe notation, e.g. dd-mm-yyyy), else None (the site's)."""
    name = country(company)
    return (frappe.get_cached_value("Country", name, "date_format") or None) if name else None


def time_format(company: str | None) -> str | None:
    name = country(company)
    return (frappe.get_cached_value("Country", name, "time_format") or None) if name else None


def number_format(company: str | None) -> str | None:
    """Number Format of the country's currency, else the one Frappe's country data gives, else None."""
    from frappe.geo.country_info import get_country_info

    name = country(company)
    if not name:
        return None
    info = get_country_info(name) or {}
    currency = info.get("currency")
    return (currency and frappe.get_cached_value("Currency", currency, "number_format")) or info.get("number_format") or None


def format_date(value, company: str | None) -> str:
    return frappe_format_date(value, date_format(company)) if value else ""


def format_time(value, company: str | None) -> str:
    return frappe_format_time(value, time_format(company)) if value else ""


def format_number(value, company: str | None, precision: int = 2) -> str:
    """``value`` with the country's separators and ``precision`` decimals (fewer when they are zeros
    beyond two, as Frappe writes amounts)."""
    return fmt_money(flt(value, precision), precision, format=number_format(company))

