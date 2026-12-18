# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""e-Document series of a company and the visual preview of an e-document.

"TR GIB eBelge Company Settings" (one per company) holds the series in its "Seriler" table: per
document type (e-Fatura, e-Arşiv, e-İrsaliye, İrsaliye Yanıtı) one or more 3-character prefixes,
each with its starting counter and visual template ("TR GIB eBelge XSLT"), one of them the default. A document
carries its series in "e-Belge Serisi"; empty means the default of its type. The integrator
assigns the numbers from its own counter for the prefix; the starting counter here records where
that counter starts and warns when a lower number comes back.
"""

from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.model.naming import append_number_if_name_exists
from frappe.utils import cint, now_datetime

SETTINGS = "TR GIB eBelge Company Settings"
CHILD = "TR GIB eBelge Series"
TEMPLATE = "TR GIB eBelge XSLT"
EFATURA, EARSIV, EIRSALIYE, RECEIPT = "e-Fatura", "e-Arşiv", "e-İrsaliye", "İrsaliye Yanıtı"
RESPONSE = "Uygulama Yanıtı"  # KABUL / RED to a received commercial invoice
FIELD = "ebelge_series"
PREFIX = re.compile(r"^[A-Z0-9]{3}$")
# Document -> the series types it may use
ALLOWED = {
    "Sales Invoice": (EFATURA, EARSIV),
    "Purchase Invoice": (EFATURA, EARSIV),
    "Delivery Note": (EIRSALIYE,),
}
TEMPLATE_KIND = {EFATURA: "invoice", EARSIV: "invoice", EIRSALIYE: "despatch", RECEIPT: "despatch"}


# Settings -------------------------------------------------------------------------------------


def validate_series(settings) -> None:
    """Company settings: valid, unique prefixes, one default per type, usable templates."""
    chosen = [row.template for row in settings.get("series") or [] if row.template]
    template_types = dict(
        frappe.get_all(
            TEMPLATE, filters={"name": ["in", chosen], "docstatus": 1}, fields=["name", "document_type"], as_list=True
        )
        if chosen
        else []
    )
    seen = {}
    for row in settings.get("series") or []:
        row.prefix = (row.prefix or "").strip().upper()
        if not PREFIX.match(row.prefix):
            frappe.throw(_("Satır {0}: seri öneki 3 karakter, büyük harf veya rakam olmalı.").format(row.idx))
        if row.prefix in seen:
            frappe.throw(
                _("{0} öneki iki kez tanımlı ({1}, {2}); her seri ayrı önek kullanır.").format(
                    row.prefix, seen[row.prefix], row.document_type
                )
            )
        seen[row.prefix] = row.document_type
        if cint(row.start_counter) < 1:
            row.start_counter = 1
        if row.template and template_types.get(row.template) != row.document_type:
            frappe.throw(
                _("{0} serisi: {1}, onaylanmış bir {2} şablonu değil.").format(row.prefix, row.template, row.document_type)
            )
    for kind in (EFATURA, EARSIV, EIRSALIYE, RECEIPT, RESPONSE):
        rows = [row for row in settings.get("series") or [] if row.document_type == kind]
        defaults = [row for row in rows if cint(row.is_default)]
        if len(defaults) > 1:
            frappe.throw(_("{0} için yalnız bir varsayılan seri seçilebilir.").format(kind))
        if rows and not defaults:
            rows[0].is_default = 1


def company_series(company: str) -> list:
    return frappe.get_all(
        CHILD,
        filters={"parenttype": SETTINGS, "parent": company, "parentfield": "series"},
        fields=["document_type", "prefix", "start_counter", "last_number", "template", "is_default", "efatura_scenario", "description"],
        order_by="is_default desc, idx asc",
    )


def get_series(company: str, document_type: str, chosen: str | None = None):
    """The series to use: the chosen prefix if it is of ``document_type``, else the type's default."""
    rows = [row for row in company_series(company) if row.document_type == document_type]
    if chosen:
        row = next((row for row in rows if row.prefix == chosen), None)
        if row:
            return row
        frappe.throw(
            _("{0} serisi {1} için tanımlı bir {2} serisi değil.").format(chosen, company, document_type),
            title=_("e-Belge Serisi"),
        )
    row = next((row for row in rows if cint(row.is_default)), None) or (rows[0] if rows else None)
    if not row:
        frappe.throw(
            _("{0} için {1} serisi tanımlı değil: TR GIB eBelge Company Settings → Seriler.").format(
                company, document_type
            ),
            title=_("e-Belge Serisi"),
        )
    return row


def file_content(file_url: str) -> bytes:
    content = frappe.get_doc("File", {"file_url": file_url}).get_content()
    return content.encode("utf-8") if isinstance(content, str) else content


def template_from_file(document_type: str, file_url: str, name: str) -> str | None:
    """The submitted template of ``document_type`` with this file, created if there is none yet;
    None when the file is gone. For patches that move attached files to templates."""
    existing = frappe.db.get_value(TEMPLATE, {"document_type": document_type, "xslt_file": file_url, "docstatus": 1})
    if existing:
        return existing
    file = frappe.db.get_value("File", {"file_url": file_url})
    if not file or not frappe.get_doc("File", file).exists_on_disk():
        return None  # e.g. a site restored from a database backup without its files
    template = frappe.get_doc({"doctype": TEMPLATE, "document_type": document_type, "xslt_file": file_url})
    template.name = append_number_if_name_exists(TEMPLATE, name)
    template.insert(ignore_permissions=True)
    template.submit()
    return template.name


def series_template(row) -> bytes:
    """The series' visual template, or GİB's standard one."""
    from trebelge.outgoing.invoice_xml import gib_default_xslt

    if row.template:
        return file_content(frappe.db.get_value(TEMPLATE, row.template, "xslt_file"))
    return gib_default_xslt(TEMPLATE_KIND[row.document_type])


def placeholder(row, posting_date) -> str:
    """The number written before the integrator assigns the real one: prefix, year, start counter."""
    return f"{row.prefix}{str(posting_date)[:4]}{max(cint(row.start_counter), 1):09d}"


def number_key(number: str | None) -> tuple[int, int] | None:
    """(year, counter) of a GİB number (3 characters, year, 9-digit counter), else None."""
    number = (number or "").strip()
    if len(number) != 16 or not number[3:].isdigit():
        return None
    return int(number[3:7]), int(number[7:])


def record_number(company: str, document_type: str, number: str | None) -> None:
    """A number the integrator returned (or trebelge gave) becomes the series' last number, when it is
    later than the one kept: the counter of its series' master data (Son e-Belge No)."""
    key = number_key(number)
    if not key:
        return
    rows = frappe.get_all(
        CHILD,
        filters={"parenttype": SETTINGS, "parent": company, "parentfield": "series", "document_type": document_type, "prefix": number[:3]},
        fields=["name", "last_number"],
    )
    for row in rows:
        if (number_key(row.last_number) or (0, 0)) < key:
            frappe.db.set_value(CHILD, row.name, {"last_number": number, "last_number_on": now_datetime()}, update_modified=False)


def counter_below_start(row, number: str | None) -> bool:
    """Did the integrator return a number below the series' starting counter?"""
    tail = (number or "")[7:]
    return bool(row and tail.isdigit() and int(tail) < cint(row.start_counter))


# The document's series ----------------------------------------------------------------------


def document_type(doc) -> str:
    """e-Fatura or e-Arşiv for an invoice (by its GİB profile), e-İrsaliye for a delivery note or a
    stock entry."""
    if doc.doctype in ("Delivery Note", "Stock Entry"):
        return EIRSALIYE
    if doc.doctype == "Purchase Invoice":
        from trebelge.outgoing.purchase_return import return_profile

        profile = return_profile(doc)
    else:
        from trebelge.outgoing.preview import invoice_profile

        profile = invoice_profile(doc)
    return EARSIV if profile == "EARSIVFATURA" else EFATURA


def document_series(doc):
    """The series ``doc`` is sent with (its chosen one, else the default of its type)."""
    return get_series(doc.company, document_type(doc), doc.get(FIELD))


def series_problem(doc) -> str | None:
    """Why ``doc`` has no usable series or template (it can be neither sent nor shown as PDF), or None."""
    try:
        series_template(document_series(doc))
    except frappe.ValidationError as e:
        frappe.clear_last_message()  # returned to the caller, not also popped up
        return str(e)
    return None


def fill_series(doc, method=None) -> None:
    """validate on Sales Invoice, Purchase Invoice (returns) and Delivery Note: a chosen series must
    be one of the company's series of the document's kind; empty takes the default when the
    company has one. A series of another kind on a draft came from the document its items were taken
    from and is put right. Nothing is refused when the company has no series yet."""
    if doc.doctype not in ALLOWED or (doc.doctype == "Purchase Invoice" and not doc.get("is_return")):
        return
    if not doc.meta.has_field(FIELD) or not doc.get("company"):
        return
    every = company_series(doc.company)
    rows = [row for row in every if row.document_type in ALLOWED[doc.doctype]]
    chosen = doc.get(FIELD)
    # Items taken from another document (an invoice from a delivery note) bring that document's series, of
    # another kind: a draft keeps the series it was saved with, a new document takes its kind's default.
    before = doc.get_doc_before_save()
    own = {row.prefix for row in rows}
    if chosen and chosen not in own and chosen in {row.prefix for row in every} and (not before or before.docstatus == 0):
        saved = before.get(FIELD) if before else None
        chosen = saved if saved in own else None
        doc.set(FIELD, chosen)
    if chosen:
        if chosen not in {row.prefix for row in rows}:
            frappe.throw(
                _("{0} serisi bu belge için tanımlı değil; {1} serilerinden birini seçin.").format(
                    chosen, " / ".join(ALLOWED[doc.doctype])
                ),
                title=_("e-Belge Serisi"),
            )
        return
    if not rows:
        return
    try:
        kind = document_type(doc)
    except Exception:
        return  # the profile is decided only once the document is complete; set when sent
    default = next((row for row in rows if row.document_type == kind and cint(row.is_default)), None)
    if default:
        doc.set(FIELD, default.prefix)


@frappe.whitelist()
def get_series_options(doctype: str, company: str) -> list[dict]:
    """Series offered on a document: {value: prefix, label: "ABC – e-Fatura"}, defaults first."""
    if doctype not in ALLOWED:
        return []
    frappe.has_permission(doctype, "read", throw=True)
    return [
        {"value": row.prefix, "label": f"{row.prefix} – {row.document_type}"}
        for row in company_series(company)
        if row.document_type in ALLOWED[doctype]
    ]


# Visual preview (PDF) ---------------------------------------------------------------------------

PREVIEW_BANNER = (
    '<div style="border:2px solid #c00;color:#c00;font:bold 14px sans-serif;padding:6px;margin:6px 0;'
    'text-align:center">{0}</div>'
)


@frappe.whitelist()
def preview_pdf(doctype: str, name: str) -> None:
    """The e-document as it would be sent, rendered with its series' template, as a PDF.

    Nothing is saved or sent; the document has no number yet ("-": the integrator gives it).
    It opens in a new tab, so the reason it cannot be made is shown there as a page.
    """
    if doctype not in ALLOWED:
        frappe.throw(_("Desteklenmeyen belge türü."))
    doc = frappe.get_doc(doctype, name)
    doc.check_permission("read")
    if doctype == "Purchase Invoice" and not doc.is_return:
        frappe.throw(_("Alış faturasının e-belgesi yalnız iade için gönderilir."))
    from trebelge.visual import pdf

    try:
        content = pdf(render_html(doc))
    except frappe.ValidationError as e:
        frappe.clear_last_message()  # shown on the page
        message = frappe.utils.sanitize_html(str(e), always_sanitize=True)
        frappe.respond_as_web_page(
            _("PDF Önizle"),
            message,
            http_status_code=e.http_status_code,
            primary_action=doc.get_url(),
            primary_label=_("Belgeye dön"),
        )
        return
    frappe.local.response.filename = f"{name} - e-Belge önizleme.pdf"
    frappe.local.response.filecontent = content
    frappe.local.response.type = "pdf"


def render_html(doc) -> str:
    """The e-document's visual (HTML) from its UBL-TR XML and its series' template, under the
    company's draft banner (TR GIB eBelge Company Settings → Taslak Afiş Mesajı; none when empty)."""
    from lxml import etree

    from trebelge.visual import render

    from trebelge.outgoing.preview import PREVIEW_PREFIX, without_number

    row = document_series(doc)
    number = placeholder(row, doc.posting_date)
    xslt = series_template(row)
    savepoint = "trebelge_pdf_preview"
    frappe.db.savepoint(savepoint)
    try:
        xml = _xml(doc, number, xslt)
    finally:
        frappe.db.rollback(save_point=savepoint)
    # No number before the integrator gives one: the placeholders show as "-".
    xml = without_number(xml, number, f"{PREVIEW_PREFIX}{str(doc.posting_date)[:4]}000000000")
    # A template that fails falls back to GİB's standard one (with a note), as on every visual.
    html = render(xslt, etree.fromstring(xml))
    message = frappe.db.get_value(SETTINGS, {"company": doc.company}, "preview_banner")
    if not message:  # the company chose no banner
        return html
    banner = PREVIEW_BANNER.format(frappe.utils.escape_html(message))
    return re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + banner, html, count=1, flags=re.I) if "<body" in html.lower() else banner + html


def _xml(doc, number: str, xslt: bytes) -> bytes:
    if doc.doctype == "Delivery Note":
        from trebelge.outgoing.delivery_note import make_ubl_despatch
        from trebelge.outgoing.despatch_xml import despatch_xml

        return despatch_xml(make_ubl_despatch(doc.name, number), xslt=xslt)
    from trebelge.outgoing.invoice_xml import invoice_xml

    if doc.doctype == "Purchase Invoice":
        from trebelge.outgoing.purchase_return import make_ubl_purchase_return, return_profile

        return invoice_xml(make_ubl_purchase_return(doc.name, number, return_profile(doc)), xslt=xslt)
    from trebelge.outgoing.preview import PREVIEW_PREFIX, invoice_profile, original_number
    from trebelge.outgoing.sales_invoice import make_ubl_invoice

    original = (original_number(doc) or f"{PREVIEW_PREFIX}{str(doc.posting_date)[:4]}000000000") if doc.is_return else None
    return invoice_xml(make_ubl_invoice(doc.name, number, invoice_profile(doc), original), xslt=xslt)
