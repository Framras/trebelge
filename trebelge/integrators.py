# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The integrator facade: how a company sends its e-documents to GİB (its Entegratör).

trebelge is integrator-neutral. Each integration method is a class subclassing ``Integrator``,
registered by an app in its hooks.py under a stable id, the value stored on "TR GIB eBelge
Company Settings" → Entegratör::

    trebelge_integrators = {"izibiz": "izibiz_erpnext.integrator.Izibiz"}

Conventions: the app is ``<integrator>_erpnext`` and its id the integrator's name in lower case
(letters, digits, "_"; ids never change once used); the class sets ``label``, the name users see. trebelge's own method is
``gib_portal`` (GİB Portal). An id registered by two apps is refused: which one sends would be a
guess. A company without an integrator works from GİB's files alone.

Before sending anything an integrator asks ``may_send``: it is the one place that knows which
document types the company sends by Doğrudan Entegrasyon (trebelge.direct, not an integrator)
and which integrator is chosen, so an e-document is never issued by two routes.

Sending is trebelge's (trebelge.sending: the queue, the UBL-TR built and checked against GİB's
rules, the record "TR GIB Giden e-Belge", the number written back, the status followed). An
integrator gives only its web service: ``send_invoice``, ``find_invoice`` and ``invoice_status``.

Receiving: the integrator app only connects. It lists the received documents, hands each one's
XML to trebelge (trebelge.received.store_invoice), which keeps the record "TR GIB Gelen e-Belge",
and marks it received at its side. trebelge asks it to fetch now (``fetch_incoming``), to answer a
commercial invoice (``send_application_response``; ``answer_invoice`` while that is missing), for its own PDF of a document (``document_pdf``), and,
from "Gelen e-Belgeleri Yeniden Al" (trebelge.incoming_refetch; the button is on the integrator app's
own company settings, opening trebelge's dialog ``public/js/refetch_dialog.js``), to list the received
documents again from a date and store those the system does not hold (``incoming_types``,
``refetch_incoming``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

import frappe
from frappe import _

HOOK = "trebelge_integrators"
SETTINGS_DOCTYPE = "TR GIB eBelge Company Settings"


@dataclass
class Outgoing:
    """A document ready for the integrator: GİB-valid UBL-TR, not signed (the integrator signs)."""

    document_type: str  # "e-Fatura", "e-Arşiv", "e-İrsaliye", "İrsaliye Yanıtı" or "Uygulama Yanıtı"
    profile: str  # ProfileID, e.g. TICARIFATURA, EARSIVFATURA
    xml: bytes
    ettn: str  # the same for every attempt, so a lost answer is found again (find_invoice)
    number: str  # the final number, or the series' placeholder when the integrator numbers
    prefix: str | None  # the series prefix when the integrator is to number it; None: ``number`` is final
    sender_tax_id: str
    sender_alias: str | None  # the company's GB (e-Fatura, e-İrsaliye)
    receiver_tax_id: str
    receiver_alias: str | None  # the receiver's PK (e-Fatura, e-İrsaliye)
    emails: list[str] = field(default_factory=list)  # e-Arşiv sent electronically
    template: str | None = None  # the visual template (TR GIB eBelge XSLT) in ``xml``; None: GİB's standard one


@dataclass
class Status:
    """What the integrator says about a sent invoice: ``status`` is one of the record's
    (Gönderildi while in progress, Tamamlandı, Kabul Edildi, Reddedildi, Hata, İptal Edildi)."""

    status: str
    code: str | None = None
    description: str | None = None
    # e-Arşiv: the integrator has signed it (its signed copy can be kept, the buyer e-mailed).
    signed: bool = False
    # Values GİB reports back for the record, by its field name (e.g. an export invoice's customs
    # declaration: gtb_refno, gcb_tescil_no, fiili_ihracat_tarihi).
    details: dict = field(default_factory=dict)
    # The receiver's Uygulama Yanıtı as XML, when the integrator gives it: GTB's answer to an export
    # invoice carries the customs declaration (read by trebelge.outgoing.export.answer_details).
    response_xml: bytes | None = None


@dataclass
class ReceivedAnswer:
    """The answer given to a received document, as its integrator knows it, wherever it was given
    (through trebelge, or the integrator's portal): ``answer`` KABUL or RED for a commercial
    invoice, KABUL for an e-İrsaliye answered with an İrsaliye Yanıtı; the answer document's own
    ETTN, number and signed XML when the integrator gives them."""

    answer: str
    description: str | None = None
    answered_on: datetime | None = None
    ettn: str | None = None
    number: str | None = None
    xml: bytes | None = None


@dataclass
class Refetched:
    """What a re-fetch of received documents found: ``listed`` by the integrator, ``added`` to the
    system (the others it already held), ``failed`` to store (in the Error Log), and the days the
    integrator may not have listed in full (it lists a limited number per call)."""

    listed: int = 0
    added: int = 0
    failed: int = 0
    incomplete_days: list[str] = field(default_factory=list)


class Integrator:
    """One company's integrator app: it implements the transfer of the UBL-TR documents trebelge
    builds and keeps, in both directions (sending, status, receiving); trebelge never transfers one itself."""

    label = ""  # the name shown in the Entegratör list; the id when empty
    # True: the integrator gives the number from the series prefix (``send_invoice`` returns
    # it). False: trebelge numbers the invoice when it is queued, as the GİB Portal would.
    assigns_numbers = True
    # True: an e-Fatura is refused here without the receiver's mailbox (PK). False: the integrator
    # chooses one of the receiver's mailboxes itself.
    needs_receiver_alias = True
    # True: the integrator e-mails an e-Arşiv invoice only when asked (``email_invoice``), and
    # trebelge asks once the invoice is signed. False: it e-mails ``outgoing.emails`` itself.
    emails_after_signing = False

    def __init__(self, company: str):
        self.company = company

    def send_invoice(self, outgoing: Outgoing) -> str:
        """Send the invoice; returns its number. Raise on any refusal (the message is shown)."""
        raise NotImplementedError

    def find_invoice(self, outgoing: Outgoing) -> str | None:
        """The number of the invoice the integrator already holds under ``outgoing.ettn`` (an
        earlier attempt whose answer was lost), or None. Asked before an invoice is sent again."""
        raise NotImplementedError

    def invoice_status(self, document_type: str, profile: str, ettn: str) -> Status:
        """The status of a sent invoice (``profile``: its ProfileID, e.g. TICARIFATURA, whose
        buyer may accept or reject it)."""
        raise NotImplementedError

    def send_despatch(self, outgoing: Outgoing) -> str:
        """Send an e-İrsaliye; returns its number. Raise on any refusal (the message is shown)."""
        raise NotImplementedError

    def find_despatch(self, outgoing: Outgoing) -> str | None:
        """The number of the e-İrsaliye the integrator already holds under ``outgoing.ettn``, or None."""
        raise NotImplementedError

    def despatch_status(self, ettn: str) -> Status:
        """The status of a sent e-İrsaliye."""
        raise NotImplementedError

    def cancel_invoice(self, document_type: str, ettn: str, number: str, note: str | None, emails: list[str]) -> None:
        """Cancel a sent e-Arşiv invoice (reported to GİB as cancelled); ``emails``: the buyer's, to
        be told. Raise on any refusal."""
        raise NotImplementedError

    def email_invoice(self, document_type: str, ettn: str, emails: list[str]) -> None:
        """E-mail a signed e-Arşiv invoice to the buyer. Raise on any refusal."""
        raise NotImplementedError

    def signed_xml(self, document_type: str, ettn: str) -> bytes | None:
        """The signed XML of a sent document, the legal original, or None while there is none."""
        return None

    def sender_aliases(self) -> dict[str, list[str]]:
        """The company's active sender mailboxes (GB) at the integrator, newest first, per
        document type ("e-Fatura", "e-İrsaliye"). A type the integrator does not know is left out."""
        raise NotImplementedError

    def fetch_incoming(self, document_type: str) -> None:
        """Take the ``document_type`` documents received since the last fetch now, on a worker."""
        raise NotImplementedError

    def answer_invoice(self, ettn: str, answer: str, description: str | None) -> None:
        """Send KABUL or RED for a received commercial invoice, the integrator building the answer.
        Used only while ``send_application_response`` is not implemented. Raise on any refusal."""
        raise NotImplementedError

    def send_application_response(self, outgoing: Outgoing) -> str:
        """Sign and send our Uygulama Yanıtı (ApplicationResponse, KABUL / RED) that trebelge built;
        returns its number. ``outgoing.document_type`` is "Uygulama Yanıtı", ``outgoing.ettn`` the
        answer's own ETTN; the receiver is the invoice's seller. Raise on any refusal."""
        raise NotImplementedError

    def received_answer(self, document_type: str, ettn: str) -> ReceivedAnswer | None:
        """The answer given to the received ``document_type`` ("e-Fatura", "e-İrsaliye") of ``ettn``,
        or None while it has none. Raise NotImplementedError for a type it cannot tell."""
        raise NotImplementedError

    def answer_status(self, document_type: str, ettn: str) -> Status:
        """The status of an answer we sent ("Uygulama Yanıtı" or "İrsaliye Yanıtı", by its own ETTN)."""
        raise NotImplementedError

    def send_receipt_advice(self, outgoing: Outgoing) -> str:
        """Send our İrsaliye Yanıtı (ReceiptAdvice) to a received e-İrsaliye; returns its number.
        ``outgoing.document_type`` is "İrsaliye Yanıtı"; the receiver is the despatch's sender."""
        raise NotImplementedError

    def document_pdf(self, document_type: str, ettn: str, direction: str) -> bytes | None:
        """The integrator's own PDF of an e-document (``direction`` "IN" received, "OUT" sent), or None."""
        return None

    # Sent document types ("e-Fatura", "e-Arşiv", "e-İrsaliye") ``fetch_sent`` can list.
    sent_types: tuple[str, ...] = ()

    def fetch_sent(self, document_type: str, start_date: date, end_date: date):
        """The ``document_type`` documents the company sent from ``start_date`` to ``end_date``,
        whatever sent them (trebelge, the integrator's portal, another system): an iterable of
        (file name, signed UBL XML). Nothing is stored here; trebelge matches each one
        (trebelge.sent_fetch). Runs on a worker."""
        raise NotImplementedError

    # Received document types ("e-Fatura", "e-İrsaliye") ``refetch_incoming`` can list again.
    incoming_types: tuple[str, ...] = ()

    def refetch_incoming(self, document_type: str, start_date: date) -> Refetched:
        """List again the ``document_type`` documents that reached the company from ``start_date`` to
        today, those already received included, and store the ones the system does not hold (a
        document is never stored twice). Runs on a worker."""
        raise NotImplementedError


def integrators() -> dict[str, str]:
    """Registered integrators: id -> dotted path of the class, from every installed app."""
    found: dict[str, tuple[str, str]] = {}
    for app in frappe.get_installed_apps():
        hooks = frappe.get_hooks(HOOK, app_name=app)
        for key, paths in (hooks.items() if isinstance(hooks, dict) else ()):
            path = (paths[-1] if paths else None) if isinstance(paths, list) else paths
            if not path:
                continue
            if key in found and found[key][0] != app:
                frappe.throw(
                    _("{0} entegratörünü iki uygulama tanımlıyor: {1} ve {2}.").format(key, found[key][0], app),
                    title=_("Entegratör"),
                )
            found[key] = (app, path)
    return {key: path for key, (_app, path) in found.items()}


def label(key: str, path: str) -> str:
    return getattr(frappe.get_attr(path), "label", "") or key


@frappe.whitelist()
def integrator_options() -> list[dict]:
    """For the Entegratör list: [{value: id, label: shown name}], by label."""
    return sorted(
        ({"value": key, "label": label(key, path)} for key, path in integrators().items()),
        key=lambda option: option["label"],
    )


def validate_integrator(settings) -> None:
    """The chosen integrator must be one an installed app registers."""
    name = settings.get("integrator")
    if name and name not in integrators():
        frappe.throw(
            _("{0} entegratörü kurulu değil; kurulu entegratörler: {1}").format(
                name, ", ".join(option["label"] for option in integrator_options()) or _("yok")
            ),
            title=_("Entegratör"),
        )


def get_integrator(company: str) -> Integrator | None:
    """The company's integrator, or None when none is chosen."""
    name = frappe.db.get_value(SETTINGS_DOCTYPE, {"company": company}, "integrator")
    if not name:
        return None
    path = integrators().get(name)
    if not path:
        frappe.throw(_("{0} entegratörü kurulu değil.").format(name), title=_("Entegratör"))
    return frappe.get_attr(path)(company)


# A received e-Belge kept from an uploaded file (trebelge.ebelge_files): no integrator holds it.
FILE = "dosya"


def integrator_by_id(company: str, key: str) -> Integrator:
    """The integrator ``key`` (its id) for ``company``: the one a received document came through."""
    if key == FILE:
        frappe.throw(
            _("Bu e-Belge dosyadan alındı; entegratör üzerinden sorgulanamaz ve yanıtlanamaz."), title=_("Entegratör")
        )
    path = integrators().get(key)
    if not path:
        frappe.throw(_("{0} entegratörü kurulu değil.").format(key), title=_("Entegratör"))
    return frappe.get_attr(path)(company)


def may_send(company: str, document_type: str, integrator: str, doctype: str, throw: bool = False) -> bool:
    """May ``integrator`` (its id) send ``company``'s ``document_type`` ("e-Fatura", "e-Arşiv",
    "e-İrsaliye", "İrsaliye Yanıtı") made from a ``doctype`` (e.g. "Sales Invoice")?

    No when the company sends that type by Doğrudan Entegrasyon, or when another integrator (or
    none) is chosen. With ``throw`` the reason is raised instead of returning False."""
    from trebelge.direct import sends_directly

    name = label(integrator, integrators()[integrator]) if integrator in integrators() else integrator
    reason = None
    if sends_directly(company, document_type, doctype):
        reason = _("{0} {1} belgelerini Doğrudan Entegrasyonla gönderiyor; {2} ile gönderilmez.").format(company, document_type, name)
    elif frappe.db.get_value(SETTINGS_DOCTYPE, {"company": company}, "integrator") != integrator:
        reason = _("{0} için Entegratör {1} değil; {1} ile gönderilmez.").format(company, name)
    if reason and throw:
        frappe.throw(reason, title=_("Entegratör"))
    return not reason


def labels_to_ids() -> None:
    """Settings that still hold an integrator's shown name (before ids) get its id.

    Run by trebelge's patch, and by an integrator app's patch when it moves to an id."""
    known = integrators()
    by_label = {label(key, path): key for key, path in known.items()}
    for name, value in frappe.get_all(SETTINGS_DOCTYPE, filters={"integrator": ["is", "set"]}, fields=["name", "integrator"], as_list=True):
        if value not in known and value in by_label:
            frappe.db.set_value(SETTINGS_DOCTYPE, name, "integrator", by_label[value], update_modified=False)
