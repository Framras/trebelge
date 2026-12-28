# -*- coding: utf-8 -*-
from __future__ import unicode_literals

app_name = "trebelge"
app_title = "Trebelge"
app_publisher = "Framras AS-Izmir"
app_description = "TR Revenue Administration eBelge integration of e-invoice, e-waybill, etc for ErpNext"
app_icon = "octicon octicon-file-directory"
app_color = "grey"
app_email = "bilgi@framras.com.tr"
app_license = "MIT"

# Tax office (vergi_dairesi) on Company, Customer, Supplier and Sales Invoice comes from trtaxoffices,
# and so does DİİB (TR DIIB, the item fields diib, gib_diib_line_code and diib_tanim, read through
# trtaxoffices.dahilde_isleme.lines); trebelge's own item fields are placed after them.
required_apps = ["erpnext", "trtaxoffices"]

# On the apps screen; its rail (dock/trebelge) and menu (trebelge/sidebar/e_belge) were made in
# Manage Dock / the sidebar editor and exported. Integrator apps mount their menus on this rail.
# The route is the e-Belge workspace page (trebelge/workspace/e_belge).
add_to_apps_screen = [
    {
        "name": "trebelge",
        "logo": "/assets/trebelge/images/ebelge-logo.svg",
        "title": "e-Belge",
        "route": "/desk/e-belge",
    }
]

# User manuals in ERPNext's Help menu (see trebelge.manual)
standard_help_items = [
    {"item_label": "e-Belge Kılavuzu", "item_type": "Route", "route": "/kilavuz/e-belge", "is_standard": 1},
    {"item_label": "e-Belge Ayarları", "item_type": "Route", "route": "/kilavuz/e-belge-ayarlar", "is_standard": 1},
    {"item_label": "e-Belge Alan Eşlemeleri", "item_type": "Route", "route": "/kilavuz/e-belge-eslemeler", "is_standard": 1},
]

# Integration methods built into trebelge, by id (integrator apps add theirs the same way;
# see trebelge.integrators for the conventions).
trebelge_integrators = {"gib_portal": "trebelge.portal.GibPortal"}

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/trebelge/css/trebelge.css"
# app_include_js = "/assets/trebelge/js/trebelge.js"

# include js, css files in header of web template
# web_include_css = "/assets/trebelge/css/trebelge.css"
# web_include_js = "/assets/trebelge/js/trebelge.js"

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
#	"Role": "home_page"
# }

# Website user home page (by function)
# get_website_user_home_page = "trebelge.utils.get_home_page"

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Installation
# ------------

# before_install = "trebelge.install.before_install"
# after_install: see _CODE_LIST_SYNC below

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "trebelge.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
#	}
# }

# Scheduled Tasks
# ---------------

scheduler_events = {
    # Received records moved with their XML only: their PDFs, a batch an hour (trebelge.received)
    "hourly_long": [
        "trebelge.received.fetch_missing_pdfs",
    ],
    # Answer deadlines of received e-Belge: passed ones marked, reminders two days before (trebelge.answers)
    "hourly": [
        "trebelge.answers.expire",
    ],
    "daily": [
        "trebelge.answers.remind",
        "trebelge.rejections.remind",
        # Answers given outside ERPNext (the integrator's portal): asked on the background runner
        "trebelge.answer_check.queue_all",
        # Sent e-Belge from the integrator, only where "Gönderilmiş e-Belgeleri Her Gün Al" is set (trebelge.sent_fetch)
        "trebelge.sent_fetch.daily",
    ],
    # 	"all": [
    # 		"trebelge.tasks.all"
    # 	],
    # 	"daily": [
    # 		"trebelge.tasks.daily"
    # 	],
    # 	"hourly": [
    # 		"trebelge.tasks.hourly"
    # 	],
    # 	"weekly": [
    # 		"trebelge.tasks.weekly"
    # 	]
    # 	"monthly": [
    # 		"trebelge.tasks.monthly"
    # 	]
    "cron": {
        # Data work after an update, never inside migrate (trebelge.background)
        "* * * * *": ["trebelge.background.enqueue_pending"],
        "38 02 * * *":
            [
                "trebelge.tasks.every_day_at_02_38"
            ],
        # Entegratör: status of the documents sent through it (trebelge.sending)
        "*/10 * * * *": [
            "trebelge.sending.check_open",
        ],
        # Entegratör: the signed originals of the documents GİB completed (trebelge.sending)
        "10 * * * *": [
            "trebelge.sending.queue_signed_copies",
        ],
    }
}

# Testing
# -------

# before_tests = "trebelge.install.before_tests"

_CODE_LIST_SYNC = [
    "trebelge.codelists.load_code_lists",
    "trebelge.codelists.sync_gib_code_lists",
    "trebelge.codelists.sync_tax_exemption_reasons",
    "trebelge.codelists.sync_withholding_codes",
    "trebelge.codelists.sync_tax_type_names",
    "trebelge.codelists.sync_transport_modes",
    "trebelge.codelists.sync_payment_means",
    "trebelge.codelists.sync_standard_disabled",
    # GİB's scenario / invoice type / exemption rules and what trebelge can produce.
    "trebelge.codelists.sync_scenario_rules",
    # Currency and country codes: unbound ones get the ERPNext record of the same code.
    "trebelge.bindings.sync_one_to_one",
]
# A new install has the GİB code lists (official names, transport modes) before its first migrate.
# Units are bound on the worker, after the setup wizard has created them (trebelge.bindings).
after_install = _CODE_LIST_SYNC + ["trebelge.bindings.bind_units_later"]
# A field order saved by Customize Form must not pull the e-Belge fields out of their tab (trebelge.layout).
after_migrate = _CODE_LIST_SYNC + [
    "trebelge.layout.keep_ebelge_fields_in_tab",
    # The Sales Order's "Mandatory Depends On" of the customer's order number and date (settings).
    "trebelge.customer_order.apply_conditions",
]
# Code lists offer only codes neither the user ("Devre Dışı") nor GİB ("Standart Dışı") closed.
standard_queries = {doctype: "trebelge.codelists.search" for doctype in (
    "UBL TR ProfileID", "UBL TR InvoiceTypeCode", "UBL TR Paymentmeanscode", "UBL TR TaxExemptionReasonCode",
    "UBL TR Withholdingtaxcode", "UBL TR Unitcodes", "UBL TR CurrencyCode", "UBL TR Country", "UBL TR TaxTypeCode",
    "UBL TR PartyIdentification Scheme", "UBL TR TransportModeCode",
)}

doctype_js = {
    "Sales Invoice": ["public/js/xml_preview.js", "public/js/ebelge_notes.js", "public/js/sales_invoice.js", "public/js/scenario_query.js", "public/js/receiver_alias.js", "public/js/ebelge_series.js", "public/js/signed_print.js", "public/js/ebelge_send.js", "public/js/ebelge_origin.js"],
    "Delivery Note": ["public/js/xml_preview.js", "public/js/ebelge_notes.js", "public/js/delivery_note.js", "public/js/scenario_query.js", "public/js/receiver_alias.js", "public/js/ebelge_series.js", "public/js/signed_print.js", "public/js/ebelge_send.js", "public/js/receipt_answer.js"],
    "Purchase Invoice": ["public/js/ebelge_notes.js", "public/js/receiver_alias.js", "public/js/ebelge_series.js", "public/js/ebelge_item.js", "public/js/signed_print.js", "public/js/ebelge_send.js", "public/js/ebelge_answer_decision.js", "public/js/ebelge_answer_check.js", "public/js/ebelge_origin.js"],
    "Stock Entry": ["public/js/signed_print.js", "public/js/ebelge_send.js", "public/js/receipt_answer.js"],
    "Purchase Receipt": ["public/js/ebelge_item.js", "public/js/ebelge_answer_check.js", "public/js/ebelge_origin.js"],
    "Customer": ["public/js/party.js", "public/js/scenario_query.js"],
    "Customer Group": ["public/js/customer_group.js", "public/js/scenario_query.js"],
    "TR GIB eBelge Company Settings": "public/js/scenario_query.js",
    "Supplier": "public/js/party.js",
    # Code lists: the ERPNext doctypes each list binds (trebelge.bindings).
    "UBL TR Unitcodes": "public/js/code_list_bindings.js",
    "UBL TR Paymentmeanscode": "public/js/code_list_bindings.js",
    "UBL TR TaxExemptionReasonCode": "public/js/code_list_bindings.js",
    "UBL TR Withholdingtaxcode": "public/js/code_list_bindings.js",
    # "Ağaç Görünümü": the document's XML as a tree (trebelge.ubl_tree.document_tree).
    "TR GIB Gelen e-Belge": "public/js/ebelge_tree.js",
    "TR GIB Giden e-Belge": "public/js/ebelge_tree.js",
    "UBL TR Invoice": "public/js/ebelge_tree.js",
    "UBL TR Despatch Advice": "public/js/ebelge_tree.js",
    "UBL TR Receipt Advice": "public/js/ebelge_tree.js",
    "UBL TR Credit Note": "public/js/ebelge_tree.js",
    "UBL TR Application Response": "public/js/ebelge_tree.js",
}

# "e-Belge Gönderimine Kapat / Aç" on the lists of the documents sent as e-documents (trebelge.closed).
doctype_list_js = {
    "Sales Invoice": "public/js/ebelge_closed_list.js",
    "Purchase Invoice": "public/js/ebelge_closed_list.js",
    "Delivery Note": "public/js/ebelge_closed_list.js",
    "Stock Entry": "public/js/ebelge_closed_list.js",
}

# A received e-Belge never blocks deleting the ERPNext document made from it, so Frappe's "delete
# all linked documents" does not offer it: the document's on_trash (trebelge.received.on_trash)
# unlinks it and sets it back to İşlenmedi, and the record itself refuses deletion.
# The same for a sent one: the form's Delete offered to delete the sending record and its archive copies
# with the document, which they refuse, so the document could not be deleted. trebelge.deleting.on_trash
# decides who may delete it and unlinks the record; keep_party keeps the customer, supplier and company.
ignore_links_on_delete = ["TR GIB Gelen e-Belge", "TR GIB Giden e-Belge"]

# e-Fatura / e-İrsaliye user flags: changed by hand only with the System Manager role.
doc_events = {
    # Code lists: ERPNext records bound once per list (trebelge.bindings).
    **{
        doctype: {"validate": "trebelge.bindings.validate"}
        for doctype in (
            "UBL TR Unitcodes", "UBL TR Paymentmeanscode", "UBL TR TaxExemptionReasonCode",
            "UBL TR Withholdingtaxcode", "UBL TR CurrencyCode", "UBL TR Country",
        )
    },
    "Address": {"on_trash": "trebelge.aliases.release_address"},
    "Company": {"validate": "trebelge.party.check_company_numbers", "on_trash": "trebelge.deleting.keep_party"},
    # e-Belge bank list: why a selected account would not be listed (warning only).
    "Bank Account": {"validate": "trebelge.outgoing.bank_list.check_bank_account"},
    "Customer": {
        "on_trash": "trebelge.deleting.keep_party",
        "validate": ["trebelge.party.guard_ebelge_flags", "trebelge.aliases.guard_aliases"],
        "after_insert": "trebelge.aliases.lookup_on_tax_id",
        "on_update": "trebelge.aliases.lookup_on_tax_id",
    },
    "Supplier": {
        "on_trash": "trebelge.deleting.keep_party",
        "validate": ["trebelge.party.guard_ebelge_flags", "trebelge.aliases.guard_aliases"],
        "after_insert": "trebelge.aliases.lookup_on_tax_id",
        # A new supplier gets its address from the e-Belge received from its tax number; saving connects them.
        "on_update": [
            "trebelge.aliases.lookup_on_tax_id",
            "trebelge.incoming_supplier.create_address",
            "trebelge.received.connect_supplier",
        ],
    },
    # Receiver mailbox (posta kutusu): the party's default unless another is chosen.
    # The order's lines become the invoice's: exemption codes trebelge cannot send are said early.
    "Sales Order": {
        "validate": "trebelge.scenarios.warn",
        # The customer's order number and date together, when the company's settings ask for it.
        "before_submit": "trebelge.customer_order.check_submit",
    },
    "Sales Invoice": {
        "onload": "trebelge.sent.onload",
        "before_cancel": "trebelge.sending.block_cancel",
        # Deleting the invoice keeps its e-Belge files and records: a System Manager's delete unlinks
        # its sending records (trebelge.deleting), a received return's record is unlinked.
        "on_trash": ["trebelge.deleting.on_trash", "trebelge.kept_attachments.keep", "trebelge.received.on_trash"],
        # "ERPNext İşlemi" of a received return invoice follows its Sales Invoice return.
        # An e-Belge GİB's XSD or schematron refuses: the invoice is not submitted.
        "on_submit": ["trebelge.submit_check.check", "trebelge.received.on_submit"],
        "on_cancel": "trebelge.received.on_cancel",
        # A deleted amendment gives the number back to the cancelled invoice.
        "after_delete": "trebelge.amended_number.give_back",
        "validate": [
            # An amended invoice takes the Fatura No of the cancelled one, which gets it with "-0", "-1" ...
            "trebelge.amended_number.take_over",
            "trebelge.aliases.fill_receiver_alias",
            "trebelge.aliases.alert_mailbox",
            "trebelge.series.fill_series",
            "trebelge.outgoing.preview.fill_scenario",
            "trebelge.closed.validate",
            "trebelge.notes.refresh",
            # What would stop the e-Belge later (scenario, invoice type, exemption codes), said now.
            "trebelge.scenarios.warn",
        ],
        # The mailbox and the series stay editable after submit (until sent): checked there too.
        "before_update_after_submit": [
            "trebelge.sent.lock_fields",
            "trebelge.notes.lock",
            "trebelge.aliases.fill_receiver_alias",
            "trebelge.series.fill_series",
            "trebelge.closed.validate",
            "trebelge.notes.refresh",
        ],
    },
    "Purchase Invoice": {
        "onload": "trebelge.sent.onload",
        "before_cancel": "trebelge.sending.block_cancel",
        "on_trash": ["trebelge.deleting.on_trash", "trebelge.kept_attachments.keep", "trebelge.received.on_trash"],
        # "ERPNext İşlemi" of the received e-Fatura follows its Purchase Invoice.
        # A return whose e-Belge GİB's XSD or schematron refuses is not submitted.
        "on_submit": ["trebelge.submit_check.check", "trebelge.received.on_submit"],
        "on_cancel": "trebelge.received.on_cancel",
        # A Purchase Invoice entered by hand is linked to the received e-Fatura by its bill_no.
        "on_update": ["trebelge.supplier_item_names.remember", "trebelge.received.link_by_number"],
        "before_validate": "trebelge.incoming_taxes.ignore_item_template_taxes",
        # A commercial invoice not accepted is booked only on the user's decision (trebelge.answers).
        "before_submit": "trebelge.answers.before_submit",
        "validate": [
            "trebelge.aliases.fill_receiver_alias",
            "trebelge.aliases.alert_mailbox",
            "trebelge.series.fill_series",
            "trebelge.incoming_purchase.warn_ebelge_differences",
            "trebelge.closed.validate",
            "trebelge.notes.refresh",
            # A return dated before the last e-Belge sent in its series.
            "trebelge.scenarios.warn_return",
        ],
        # The mailbox and the series stay editable after submit (until sent): checked there too.
        "before_update_after_submit": [
            "trebelge.sent.lock_fields",
            "trebelge.notes.lock",
            "trebelge.aliases.fill_receiver_alias",
            "trebelge.series.fill_series",
            "trebelge.closed.validate",
            "trebelge.notes.refresh",
        ],
    },
    "Purchase Receipt": {
        # "ERPNext İşlemi" of the received e-İrsaliye follows its Purchase Receipt; one entered by
        # hand is linked to it by its supplier delivery note number.
        "on_update": "trebelge.received.link_by_number",
        "on_submit": "trebelge.received.on_submit",
        "on_cancel": "trebelge.received.on_cancel",
        "on_trash": ["trebelge.kept_attachments.keep", "trebelge.received.on_trash"],
    },
    "Delivery Note": {
        "onload": "trebelge.sent.onload",
        # An e-İrsaliye GİB's XSD or schematron refuses: the delivery note is not submitted.
        "on_submit": "trebelge.submit_check.check",
        "before_cancel": "trebelge.sending.block_cancel",
        "on_trash": ["trebelge.deleting.on_trash", "trebelge.kept_attachments.keep", "trebelge.received.on_trash"],
        "validate": [
            "trebelge.aliases.fill_receiver_alias",
            "trebelge.aliases.alert_mailbox",
            "trebelge.series.fill_series",
            "trebelge.scenarios.warn",
            "trebelge.closed.validate",
            "trebelge.notes.refresh",
        ],
        # The mailbox and the series stay editable after submit (until sent): checked there too.
        "before_update_after_submit": [
            "trebelge.sent.lock_fields",
            "trebelge.notes.lock",
            "trebelge.aliases.fill_receiver_alias",
            "trebelge.series.fill_series",
            "trebelge.closed.validate",
            "trebelge.notes.refresh",
        ],
    },
    # "e-Belge Gönderimine Kapalı": an opening invoice is closed; a sent document keeps its state.
    "Stock Entry": {
        "onload": "trebelge.sent.onload",
        # A document at GİB is not cancelled here (trebelge.sending).
        "before_cancel": "trebelge.sending.block_cancel",
        "validate": ["trebelge.closed.validate", "trebelge.scenarios.warn"],
        # A transfer that goes as an e-İrsaliye GİB's XSD or schematron refuses is not submitted.
        "on_submit": "trebelge.submit_check.check",
        "before_update_after_submit": "trebelge.closed.validate",
        "on_trash": ["trebelge.deleting.on_trash", "trebelge.kept_attachments.keep", "trebelge.received.on_trash"],
    },
    # "e-Belge Durumu" on the document follows its newest sending record (trebelge.ebelge_status).
    # A rejected e-Belge's ERPNext document is cancelled, both directions (trebelge.rejections).
    "TR GIB Giden e-Belge": {"on_change": ["trebelge.ebelge_status.follow", "trebelge.rejections.sent_changed"]},
    "TR GIB Gelen e-Belge": {"on_change": "trebelge.rejections.received_changed"},
}

# The code lists' initial sets are in trebelge/code_lists (loaded by _CODE_LIST_SYNC), not in
# fixtures: Frappe imports those over the users' edits on every migrate.

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "trebelge.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
override_doctype_dashboards = {
	"Customer": "trebelge.connections.customer_dashboard",
	"Supplier": "trebelge.connections.supplier_dashboard",
	"Sales Invoice": "trebelge.connections.sales_invoice_dashboard",
	"Purchase Invoice": "trebelge.connections.purchase_invoice_dashboard",
	"Purchase Receipt": "trebelge.connections.purchase_receipt_dashboard",
	"Delivery Note": "trebelge.connections.delivery_note_dashboard",
}

# A rejected e-Belge's document (trebelge.rejections): an open "Red İşlemi" is shown on it, and its
# cancel or delete closes it; on delete before trebelge.received.on_trash clears the links.
for _doctype in ("Sales Invoice", "Purchase Invoice", "Purchase Receipt", "Delivery Note", "Stock Entry"):
    _events = doc_events.setdefault(_doctype, {})
    for _event, _first in (("onload", False), ("on_cancel", False), ("on_trash", True)):
        _current = _events.get(_event) or []
        _current = _current if isinstance(_current, list) else [_current]
        _method = "trebelge.rejections.onload" if _event == "onload" else "trebelge.rejections.resolve"
        _events[_event] = [_method, *_current] if _first else [*_current, _method]
        # A rejected invoice's delivery note sent as e-İrsaliye: its ToDo closes once it is cancelled or deleted.
        if _doctype == "Delivery Note" and _event in ("on_cancel", "on_trash"):
            _events[_event].append("trebelge.rejected_delivery.close_todos")
    _scripts = doctype_js.get(_doctype) or []
    doctype_js[_doctype] = [*(_scripts if isinstance(_scripts, list) else [_scripts]), "public/js/ebelge_rejection.js"]

# A System Manager cancels a sent document by hand, after a warning (trebelge.sent_cancel).
for _doctype in ("Delivery Note", "Stock Entry", "Purchase Invoice"):
    _scripts = doctype_js.get(_doctype) or []
    doctype_js[_doctype] = [*(_scripts if isinstance(_scripts, list) else [_scripts]), "public/js/ebelge_sent_cancel.js"]
