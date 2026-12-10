# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Which side of trade a tax is for: e-Belge Yönü on Tax Category (Satış / Alış).

GİB tax codes (0015, 0074, 624, …) are the same on sales and purchases, so the codes on an Item Tax
Template cannot tell its side. ERPNext ties a template to a use the standard way: Item (or Item
Group) → Item Tax rows (template + tax category), and the document's tax category picks the row.
trebelge only states each category's side; a return category keeps the side of its documents
(a sales return category is Satış, a purchase return category Alış). Whether a document is a
return is the document's own is_return.

- Received purchase invoices: the draft gets the supplier's tax category, else the company's
  **Alış Vergi Kategorisi** (TR GIB eBelge Company Settings), and of the templates that fit a line
  the one ERPNext gives its item for that category, else the only purchase template, is offered.
- Sales documents: a purchase category or a template listed only under purchase categories is
  warned about on save, never refused: the user decides.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

import frappe
from frappe import _

FIELD = "ebelge_direction"
SALES, PURCHASE = "Satış", "Alış"
SETTINGS = "TR GIB eBelge Company Settings"
SETTING = "purchase_tax_category"


def category_direction(tax_category: str | None) -> str | None:
    if not tax_category:
        return None
    return frappe.get_cached_value("Tax Category", tax_category, FIELD) or None


def template_directions(templates: Iterable[str] | None = None) -> dict[str, set[str]]:
    """Item Tax Template -> the sides of the tax categories it is listed under on Items and Item
    Groups (Item Tax rows). A row without a category, or a category without a side, says nothing."""
    directions = {
        row.name: row.get(FIELD)
        for row in frappe.get_all("Tax Category", filters={FIELD: ["is", "set"]}, fields=["name", FIELD])
    }
    if not directions:
        return {}
    filters = {"tax_category": ["in", list(directions)], "parenttype": ["in", ["Item", "Item Group"]]}
    if templates is not None:
        templates = sorted({t for t in templates if t})
        if not templates:
            return {}
        filters["item_tax_template"] = ["in", templates]
    found = defaultdict(set)
    for row in frappe.get_all("Item Tax", filters=filters, fields=["item_tax_template", "tax_category"]):
        found[row.item_tax_template].add(directions[row.tax_category])
    return dict(found)


def purchase_templates(templates: Iterable[str] | None = None) -> set[str]:
    """The templates listed under purchase categories and under no sales category."""
    return {name for name, sides in template_directions(templates).items() if sides == {PURCHASE}}


def purchase_tax_category(company: str, supplier: str | None = None) -> str | None:
    """Tax category of a draft made from a received purchase invoice: the supplier's own, else the
    company's Alış Vergi Kategorisi."""
    own = frappe.get_cached_value("Supplier", supplier, "tax_category") if supplier else None
    return own or frappe.db.get_value(SETTINGS, company, SETTING)


def item_template(item_code: str | None, company: str, tax_category: str | None) -> str | None:
    """The Item Tax Template ERPNext gives the item on a Purchase Invoice of that tax category."""
    if not item_code or not tax_category:
        return None
    from erpnext.stock.get_item_details import get_item_tax_template

    found = get_item_tax_template(
        frappe._dict(
            item_code=item_code, company=company, tax_category=tax_category, child_doctype="Purchase Invoice Item"
        )
    )
    return found if isinstance(found, str) else None


def sales_hint(doc) -> str | None:
    """Save warning on a sales document with a purchase tax category or purchase templates."""
    problems = []
    if category_direction(doc.get("tax_category")) == PURCHASE:
        problems.append(_("vergi kategorisi {0} alış içindir").format(doc.tax_category))
    found = sorted(purchase_templates(item.get("item_tax_template") for item in doc.get("items") or []))
    if found:
        problems.append(_("vergi şablonu yalnız alış kategorilerinde: {0}").format(", ".join(found)))
    if not problems:
        return None
    return _(
        "Satış belgesinde {0} (Vergi Kategorisi → e-Belge Yönü). GİB vergi kodları satışta ve alışta aynıdır; "
        "doğruysa devam edin."
    ).format("; ".join(problems))


def convert_purchase_marks() -> None:
    """Background work after the update: "GİB Alış Şablonu" (Item Tax Template) is retired. A tax
    category without a side, listed on Items / Item Groups only with templates that were marked,
    gets the side Alış; every other marked template is noted for the user, who sets the sides."""
    if not frappe.db.has_column("Item Tax Template", "gib_purchase_template"):
        return
    marked = set(frappe.get_all("Item Tax Template", filters={"gib_purchase_template": 1}, pluck="name"))
    if not marked:
        return
    rows = frappe.get_all(
        "Item Tax", filters={"parenttype": ["in", ["Item", "Item Group"]], "tax_category": ["is", "set"]},
        fields=["item_tax_template", "tax_category"],
    )
    by_category = defaultdict(set)
    for row in rows:
        by_category[row.tax_category].add(row.item_tax_template)
    settled = set()
    for category, templates in sorted(by_category.items()):
        if not templates <= marked or category_direction(category):
            continue
        frappe.db.set_value("Tax Category", category, FIELD, PURCHASE)
        frappe.get_doc("Tax Category", category).add_comment(
            "Comment",
            _("e-Belge Yönü Alış yapıldı: bu kategorideki şablonlar ({0}) GİB Alış Şablonu olarak işaretliydi. "
              "O alan kaldırıldı (güncelleme).").format(", ".join(sorted(templates))),
        )
        settled |= templates
    for name in sorted(marked - settled):
        frappe.get_doc("Item Tax Template", name).add_comment(
            "Comment",
            _("Bu şablon GİB Alış Şablonu olarak işaretliydi; o alan kaldırıldı. Alış için kullanıldığı vergi "
              "kategorisinin e-Belge Yönü'nü Alış seçin (Vergi Kategorisi)."),
        )
