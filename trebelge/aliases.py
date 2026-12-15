# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Receiver mailboxes (GİB posta kutusu, PK alias) of Customers and Suppliers.

GİB delivers an e-Fatura or e-İrsaliye to one mailbox of the receiver, and a receiver may have
several (branches, group companies, two integrators during a switch-over). Each party keeps its
active mailboxes from GİB's user list in the table "e-Belge Posta Kutuları"; one per document
type is the default, and a mailbox may be assigned to one of the party's addresses. A document's
own mailbox field (e-Fatura / e-İrsaliye Posta Kutusu) takes the mailbox of its billing address,
else the default, unless the user picks another of the party's mailboxes.

- Only GİB's list writes the rows (nightly, or "GİB Listesinde Ara" for one party); a person may
  change only the Varsayılan tick and the address: Sales Manager on Customers, Purchase Manager on Suppliers, or
  System Manager.
- A party with exactly one active mailbox of a type has it as default automatically. When the
  default mailbox is closed at GİB, the only one left becomes the default; with several left, a
  manager must choose (a comment on the party says so).
"""

from __future__ import annotations

import os
import re
from datetime import datetime

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

CHILD = "TR GIB eBelge Alias"
TABLE = "ebelge_aliases"
FLAGS = ("is_efatura_user", "is_eirsaliye_user")
EFATURA, EIRSALIYE = "e-Fatura", "e-İrsaliye"
DEFAULT_ROLES = {"Customer": ("Sales Manager", "System Manager"), "Supplier": ("Purchase Manager", "System Manager")}
# Document -> (party type, party field, document type of its mailbox, its mailbox field)
DOCUMENTS = {
    "Sales Invoice": ("Customer", "customer", EFATURA, "efatura_alias"),
    "Purchase Invoice": ("Supplier", "supplier", EFATURA, "efatura_alias"),
    "Delivery Note": ("Customer", "customer", EIRSALIYE, "eirsaliye_alias"),
}
# Document -> its billing address
ADDRESS_FIELDS = {
    "Sales Invoice": "customer_address",
    "Purchase Invoice": "supplier_address",
    "Delivery Note": "customer_address",
}


# Writing the rows from GİB's list -------------------------------------------------------------


def sync_parties(party_type: str, found: dict[str, list[tuple[str, str, str | None]]]) -> int:
    """Rewrite the mailboxes of ``party_type`` parties: {party name: [(type, alias, created)]}.

    Rows are written directly, and only for parties whose set of mailboxes or defaults changes;
    returns how many parties changed.
    """
    if not found or not frappe.get_meta(party_type).has_field(TABLE):
        return 0
    current: dict[str, list[dict]] = {}
    for row in frappe.get_all(
        CHILD,
        filters={"parenttype": party_type, "parentfield": TABLE, "parent": ["in", list(found)]},
        fields=["parent", "document_type", "alias", "address", "is_default", "creation_time"],
        order_by="idx asc",
    ):
        current.setdefault(row.parent, []).append(row)
    changed = 0
    for party, aliases in found.items():
        rows, notes = merge(current.get(party, []), aliases)
        if _key(rows) != _key(current.get(party, [])):
            _write(party_type, party, rows)
            changed += 1
        for note in notes:
            _comment(party_type, party, note)
    return changed


def merge(existing: list[dict], aliases: list[tuple[str, str, str | None]]) -> tuple[list[dict], list[str]]:
    """New rows from GİB's active mailboxes, keeping the defaults and addresses that still exist.

    Returns (rows, notes): notes explain a default that moved or must be chosen, and an address
    that lost its mailbox.
    """
    addresses = {(row["document_type"], row["alias"]): row.get("address") for row in existing if row.get("address")}
    defaults = {(row["document_type"], row["alias"]) for row in existing if cint(row["is_default"])}
    rows = [
        {
            "document_type": kind,
            "alias": alias,
            "address": addresses.pop((kind, alias), None),
            "creation_time": created,
            "is_default": int((kind, alias) in defaults),
        }
        for kind, alias, created in sorted(set(aliases), key=lambda a: (a[0], a[2] or "", a[1]))
    ]
    notes = [
        _("{0} adresinin {1} posta kutusu {2} GİB'de kapatıldı; adrese başka bir posta kutusu seçilmeli.").format(
            address, kind, alias
        )
        for (kind, alias), address in addresses.items()
    ]
    for kind in (EFATURA, EIRSALIYE):
        of_kind = [row for row in rows if row["document_type"] == kind]
        if not of_kind or any(row["is_default"] for row in of_kind):
            continue
        had_default = any(k == kind for k, _alias in defaults)
        if len(of_kind) == 1:
            of_kind[0]["is_default"] = 1
            if had_default:
                notes.append(
                    _("{0} varsayılan posta kutusu GİB'de kapatıldı; kalan tek posta kutusu {1} varsayılan oldu.").format(
                        kind, of_kind[0]["alias"]
                    )
                )
        elif had_default:
            notes.append(
                _("{0} varsayılan posta kutusu GİB'de kapatıldı; {1} posta kutusundan biri varsayılan seçilmeli.").format(
                    kind, len(of_kind)
                )
            )
    return rows, notes


def _key(rows) -> list[tuple]:
    return sorted(
        (r.get("document_type"), r.get("alias"), cint(r.get("is_default")), r.get("address") or "") for r in rows
    )


def _write(party_type: str, party: str, rows: list[dict]) -> None:
    frappe.db.delete(CHILD, {"parenttype": party_type, "parent": party, "parentfield": TABLE})
    for idx, row in enumerate(rows, start=1):
        frappe.get_doc(
            {
                "doctype": CHILD,
                "parenttype": party_type,
                "parent": party,
                "parentfield": TABLE,
                "idx": idx,
                **row,
            }
        ).db_insert()
    # A form opened before this change must not save its stale rows back: touching the party
    # makes Frappe ask to reload it.
    frappe.db.set_value(party_type, party, "modified", now_datetime(), update_modified=False)


def _comment(party_type: str, party: str, text: str) -> None:
    frappe.get_doc(
        {
            "doctype": "Comment",
            "comment_type": "Comment",
            "reference_doctype": party_type,
            "reference_name": party,
            "content": text,
        }
    ).insert(ignore_permissions=True)


# Guard on Customer / Supplier ---------------------------------------------------------------


def guard_aliases(doc, method=None) -> None:
    """validate: the rows come from GİB; only Varsayılan and the address may change, by the managers."""
    if not doc.meta.has_field(TABLE):
        return
    rows = doc.get(TABLE) or []
    before = doc.get_doc_before_save()
    old = before.get(TABLE) if before else []
    if sorted((r.document_type, r.alias) for r in rows) != sorted((r.document_type, r.alias) for r in old):
        frappe.throw(
            _("Posta kutuları GİB kullanıcı listesinden gelir ve elle değiştirilemez; formu yenileyin."),
            title=_("e-Belge Posta Kutuları"),
        )
    if _key(rows) != _key(old):
        roles = DEFAULT_ROLES.get(doc.doctype, ("System Manager",))
        if not set(roles) & set(frappe.get_roles()):
            frappe.throw(
                _("Varsayılan posta kutusunu ve adresini yalnız {0} değiştirebilir.").format(" / ".join(_(r) for r in roles)),
                frappe.PermissionError,
            )
    for kind in (EFATURA, EIRSALIYE):
        if sum(cint(r.is_default) for r in rows if r.document_type == kind) > 1:
            frappe.throw(_("{0} için yalnız bir varsayılan posta kutusu seçilebilir.").format(kind))
        addresses = [r.address for r in rows if r.document_type == kind and r.address]
        for address in set(addresses):
            if addresses.count(address) > 1:
                frappe.throw(_("{0} adresine {1} için yalnız bir posta kutusu seçilebilir.").format(address, kind))
    before_addresses = {r.address for r in old}
    for address in {r.address for r in rows if r.address} - before_addresses:
        if not frappe.db.exists(
            "Dynamic Link",
            {"parenttype": "Address", "parent": address, "link_doctype": doc.doctype, "link_name": doc.name},
        ):
            frappe.throw(_("{0} adresi {1} carisine ait değil.").format(address, doc.name))


def release_address(doc, method=None) -> None:
    """on_trash of Address: its mailboxes are no longer assigned (the address, or its party, may go)."""
    frappe.db.set_value(CHILD, {"address": doc.name}, "address", None)


# A document's receiver mailbox -----------------------------------------------------------------


def party_aliases(party_type: str, party: str, document_type: str) -> list[dict]:
    if not party:
        return []
    return frappe.get_all(
        CHILD,
        filters={"parenttype": party_type, "parent": party, "parentfield": TABLE, "document_type": document_type},
        fields=["alias", "is_default", "address"],
        order_by="is_default desc, idx asc",
    )


@frappe.whitelist()
def get_party_aliases(doctype: str, party: str) -> list[str]:
    """The mailboxes offered on a document of ``doctype`` for ``party`` (default first)."""
    if doctype not in DOCUMENTS:
        return []
    party_type, _field, document_type, _alias_field = DOCUMENTS[doctype]
    frappe.has_permission(party_type, "read", doc=party, throw=True)
    return [row.alias for row in party_aliases(party_type, party, document_type)]


def receiver_alias(doc, chosen: str | None = None) -> str | None:
    """The mailbox to send ``doc`` to: the one chosen on it, else that of its billing address, else
    the party's default.

    None when the party has no mailbox on record. Refuses a mailbox the party no longer has, and
    a party with several mailboxes and none chosen.
    """
    party_type, party_field, document_type, alias_field = DOCUMENTS[doc.doctype]
    chosen = chosen if chosen is not None else doc.get(alias_field)
    aliases = party_aliases(party_type, doc.get(party_field), document_type)
    if chosen:
        if aliases and chosen not in {row.alias for row in aliases}:
            frappe.throw(
                _("{0} posta kutusu {1} için GİB'de aktif değil; carinin posta kutularından birini seçin.").format(
                    chosen, doc.get(party_field)
                ),
                title=_("Posta Kutusu"),
            )
        return chosen
    default = _own_alias(aliases, doc)
    if default or not aliases:
        return default
    frappe.throw(
        _("{0} carisinin birden çok {1} posta kutusu var; {2} belgesinde posta kutusunu seçin.").format(
            doc.get(party_field), document_type, doc.name
        ),
        title=_("Posta Kutusu"),
    )


def _billing_address(doc) -> str | None:
    """The address the document's e-Belge carries: a supplier's comes from its card (party.supplier_address)."""
    written = doc.get(ADDRESS_FIELDS[doc.doctype])
    if doc.doctype == "Purchase Invoice" and doc.get("supplier"):
        from trebelge.party import supplier_address

        return supplier_address(doc.supplier, written)
    return written


def _own_alias(aliases: list[dict], doc) -> str | None:
    """The mailbox of the document's billing address, else the default one."""
    address = _billing_address(doc)
    of_address = next((row.alias for row in aliases if address and row.address == address), None)
    return of_address or next((row.alias for row in aliases if cint(row.is_default)), None)


def fill_receiver_alias(doc, method=None) -> None:
    """validate on Sales Invoice, Purchase Invoice (returns) and Delivery Note: take the mailbox
    of the billing address or the default when none is chosen, again when that address changes; refuse one the party does not have. Submit is never blocked for a
    missing choice: that is asked only when the document is sent."""
    if doc.doctype not in DOCUMENTS or (doc.doctype == "Purchase Invoice" and not doc.get("is_return")):
        return
    _party_type, _party_field, _document_type, alias_field = DOCUMENTS[doc.doctype]
    if not doc.meta.has_field(alias_field):
        return
    party_type, party_field, document_type, _field = DOCUMENTS[doc.doctype]
    aliases = party_aliases(party_type, doc.get(party_field), document_type)
    before = doc.get_doc_before_save()
    address_field = ADDRESS_FIELDS[doc.doctype]
    if (
        before
        and before.get(address_field) != doc.get(address_field)
        and before.get(alias_field) == doc.get(alias_field) == _own_alias(aliases, before)
    ):
        doc.set(alias_field, None)  # filled in from the old address, not chosen
    if doc.get(alias_field):
        receiver_alias(doc)  # refuses a mailbox the party does not have
        return
    doc.set(alias_field, _own_alias(aliases, doc))


def mailbox_problem(doc) -> tuple[str, bool] | None:
    """(why, whether sending must stop) when the receiver mailbox of ``doc`` cannot be chosen from
    its party's records with certainty; None when it can.

    Only for a document that goes to a registered receiver's mailbox (e-Fatura, e-İrsaliye to an
    e-İrsaliye user; not e-Arşiv, export or a document closed to e-Belge). A mailbox chosen on the
    document, other than the one filled in, is the user's. Otherwise the mailbox is that of the
    billing address, else the default. A party with several mailboxes and neither has no target
    (sending stops, as ``receiver_alias`` would); one whose billing address has none gets the
    default, which may not be the right one; one with no mailbox on record is looked up again.
    """
    if doc.doctype not in DOCUMENTS or (doc.doctype == "Purchase Invoice" and not doc.get("is_return")):
        return None
    party_type, party_field, document_type, alias_field = DOCUMENTS[doc.doctype]
    party = doc.get(party_field)
    if not party or not doc.meta.has_field(alias_field) or not _goes_to_mailbox(doc):
        return None
    aliases = party_aliases(party_type, party, document_type)
    if doc.get(alias_field) and doc.get(alias_field) != _own_alias(aliases, doc):
        return None  # chosen on the document
    if not aliases:
        message = _(
            "{0} carisi GİB'de {1} kullanıcısı ama kayıtlı posta kutusu yok; hedef posta kutusu seçilemez. "
            "Carinin formunda <b>GİB Listesinde Ara</b> ile posta kutularını alın."
        ).format(party, document_type)
        return message, False
    address = _billing_address(doc)
    if len(aliases) == 1 or (address and any(row.address == address for row in aliases)):
        return None
    default = next((row.alias for row in aliases if cint(row.is_default)), None)
    where = (
        _("{0} adresine atanmış {1} posta kutusu yok").format(address, document_type)
        if address
        else _("belgede adres seçilmemiş")
    )
    if not default:
        message = _(
            "{0} carisinin {1} {2} posta kutusu var; varsayılan seçilmemiş ve {3}: hedef posta kutusu seçilemez, "
            "belge gönderilemez. Belgede <b>Posta Kutusu</b> alanından birini seçin ya da carinin "
            "<b>e-Belge Posta Kutuları</b> tablosunda varsayılanı ya da adresin posta kutusunu belirleyin."
        ).format(party, len(aliases), document_type, where)
        return message, True
    message = _(
        "{0} carisinin {1} {2} posta kutusu var ve {3}: belge varsayılan posta kutusuna (<b>{4}</b>) gider. "
        "Doğru posta kutusu bu değilse belgede <b>Posta Kutusu</b> alanından seçin ya da carinin "
        "<b>e-Belge Posta Kutuları</b> tablosunda adrese posta kutusu atayın."
    ).format(party, len(aliases), document_type, where, default)
    return message, False


def _goes_to_mailbox(doc) -> bool:
    from trebelge.closed import is_closed

    if is_closed(doc):
        return False
    if doc.doctype == "Delivery Note":
        from trebelge.sending import VIRTUAL_RECEIVER, despatch_receiver

        return despatch_receiver(doc.customer) != VIRTUAL_RECEIVER
    party_type, party_field, _kind, _field = DOCUMENTS[doc.doctype]
    if not frappe.db.get_value(party_type, doc.get(party_field), "is_efatura_user"):
        return False
    if doc.doctype == "Sales Invoice":  # an export invoice goes to the customs mailbox
        from trebelge.bindings import codes_for
        from trebelge.outgoing.export import EXPORT_CODE

        templates = sorted({item.item_tax_template for item in doc.items if item.item_tax_template})
        codes = codes_for("UBL TR TaxExemptionReasonCode", "Item Tax Template", templates) if templates else {}
        return EXPORT_CODE not in set(codes.values())
    return True


def alert_mailbox(doc, method=None) -> None:
    """validate (save and submit) of Sales Invoice, Purchase Invoice returns and Delivery Note: a red
    message when the receiver mailbox cannot be chosen, or falls back to the default."""
    problem = mailbox_problem(doc)
    if problem:
        frappe.msgprint(problem[0], title=_("Posta Kutusu"), indicator="red")


def check_mailbox_before_sending(doc) -> None:
    """Sending: no target among several mailboxes stops it (it could not be delivered); the rest is
    shown, and sending goes on."""
    problem = mailbox_problem(doc)
    if not problem:
        return
    message, no_target = problem
    if no_target:
        frappe.throw(message, title=_("Posta Kutusu"))
    frappe.msgprint(message, title=_("Posta Kutusu"), indicator="red")


# One party from GİB's list ---------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def lookup_party(doctype: str, name: str) -> str:
    """"GİB Listesinde Ara": refresh one party's flags and mailboxes from the list, in the background."""
    if doctype not in DEFAULT_ROLES:
        frappe.throw(_("Desteklenmeyen belge türü."))
    frappe.has_permission(doctype, "write", doc=name, throw=True)
    from trebelge.api import user_list_path

    if not user_list_path():
        frappe.throw(_("GİB kullanıcı listesi dosyası yok."), title=_("GİB Listesi"))
    enqueue_lookup(doctype, name, frappe.session.user)
    return _("GİB listesinde aranıyor; bitince form yenilenir.")


def enqueue_lookup(doctype: str, name: str, user: str | None = None) -> None:
    frappe.enqueue(
        "trebelge.aliases.refresh_party",
        queue="long",
        doctype=doctype,
        name=name,
        user=user,
        job_id=f"trebelge_lookup::{doctype}::{name}",
        deduplicate=True,
        enqueue_after_commit=True,
    )


def lookup_on_tax_id(doc, method=None) -> None:
    """after_insert / on_update of Customer and Supplier: look a new party or a new VKN up."""
    from trebelge.api import user_list_path

    if (doc.get("tax_id") or "").strip() and (method == "after_insert" or doc.has_value_changed("tax_id")):
        if user_list_path():
            enqueue_lookup(doc.doctype, doc.name)


def refresh_party(doctype: str, name: str, user: str | None = None) -> dict:
    """Worker: one party's flags and mailboxes from the list; tells ``user`` the result."""
    from trebelge.api import user_list_path

    tax_id = (frappe.db.get_value(doctype, name, "tax_id") or "").strip()
    path = user_list_path()
    found = find_user(tax_id, path) if tax_id and path else None
    data = found or {"is_efatura_user": False, "is_eirsaliye_user": False, "aliases": []}
    flags = {flag: int(bool(data.get(flag))) for flag in FLAGS}
    frappe.db.set_value(doctype, name, flags)
    sync_parties(doctype, {name: data["aliases"]})
    if found:
        counts = {kind: sum(1 for a in data["aliases"] if a[0] == kind) for kind in (EFATURA, EIRSALIYE)}
        message = _("{0} aktif e-Fatura, {1} e-İrsaliye posta kutusu bulundu.").format(
            counts[EFATURA], counts[EIRSALIYE]
        )
    else:
        dated = frappe.utils.formatdate(datetime.fromtimestamp(os.path.getmtime(path)).date()) if path else "-"
        message = _("{0} GİB listesinde ({1} tarihli) bulunamadı.").format(tax_id or name, dated)
    if user:
        frappe.publish_realtime(
            "trebelge_party_lookup", {"doctype": doctype, "name": name, "message": message}, user=user
        )
    return {"found": bool(found), "message": message}


CHUNK = 64 * 1024 * 1024


def find_user(tax_id: str, path: str) -> dict | None:
    """One user's entry from the list, found by a byte search instead of parsing the whole file
    (seconds instead of minutes); a zipped list is read through the stream parser."""
    import zipfile

    from trebelge.api import get_ebelge_users

    if not re.fullmatch(r"\d{10,11}", tax_id):
        return None
    if zipfile.is_zipfile(path):
        return get_ebelge_users({tax_id}, path).get(tax_id)
    fragment = _user_fragment(path, f"<Identifier>{tax_id}</Identifier>".encode())
    if not fragment:
        return None
    from xml.etree.ElementTree import XMLParser

    from trebelge.EbelgeUsers import EbelgeUsers

    parser = XMLParser(target=EbelgeUsers(wanted={tax_id}))
    parser.feed(fragment)
    return parser.close().get(tax_id)


def _user_fragment(path: str, needle: bytes) -> bytes | None:
    """The <User>...</User> element containing ``needle``."""
    with open(path, "rb") as source:
        offset, tail = 0, b""
        while chunk := source.read(CHUNK):
            buffer = tail + chunk
            at = buffer.find(needle)
            if at != -1:
                position = offset - len(tail) + at
                break
            tail = buffer[-len(needle) :]
            offset += len(chunk)
        else:
            return None
        start = max(0, position - 1024 * 1024)
        source.seek(start)
        before = source.read(position - start)
        begin = before.rfind(b"<User>")
        if begin == -1:
            return None
        rest, after = b"", b""
        while (end := rest.find(b"</User>")) == -1:
            after = source.read(1024 * 1024)
            if not after:
                return None
            rest += after
        return before[begin:] + rest[: end + len(b"</User>")]


# The company's own entry -----------------------------------------------------------------------

SETTINGS_DOCTYPE = "TR GIB eBelge Company Settings"
GIB_DOCUMENT_TYPES = {"Invoice": EFATURA, "DespatchAdvice": EIRSALIYE}


@frappe.whitelist(methods=["POST"])
def company_details(settings: str) -> str:
    """"GİB Listesinde Firmamız": the company's own entry in GİB's list, shown when found."""
    frappe.has_permission(SETTINGS_DOCTYPE, "read", doc=settings, throw=True)
    from trebelge.api import user_list_path

    company = frappe.db.get_value(SETTINGS_DOCTYPE, settings, "company")
    if not (frappe.db.get_value("Company", company, "tax_id") or "").strip():
        frappe.throw(_("{0} şirketinin vergi numarası (Tax ID) girilmemiş.").format(company))
    if not user_list_path():
        frappe.throw(_("GİB kullanıcı listesi dosyası yok."), title=_("GİB Listesi"))
    frappe.enqueue(
        "trebelge.aliases.publish_company_details",
        queue="long",
        settings=settings,
        user=frappe.session.user,
        job_id=f"trebelge_company_details::{settings}",
        deduplicate=True,
    )
    return _("GİB listesinde aranıyor; bulununca gösterilir.")


def publish_company_details(settings: str, user: str) -> dict:
    """Worker: find the company and send its entry to ``user``'s open form."""
    from trebelge.api import user_list_path

    company = frappe.db.get_value(SETTINGS_DOCTYPE, settings, "company")
    tax_id = (frappe.db.get_value("Company", company, "tax_id") or "").strip()
    path = user_list_path()
    details = user_details(tax_id, path) if path else None
    result = {
        "settings": settings,
        "company": company,
        "tax_id": tax_id,
        "list_date": frappe.utils.formatdate(datetime.fromtimestamp(os.path.getmtime(path)).date()) if path else None,
        "details": details,
    }
    frappe.publish_realtime("trebelge_company_details", result, user=user)
    return result


def user_details(tax_id: str, path: str) -> dict | None:
    """Everything GİB's list says about one user: title, type, account type, first registration
    and every mailbox with its opening and closing time (closed ones included)."""
    from xml.etree.ElementTree import fromstring
    import zipfile

    if not re.fullmatch(r"\d{10,11}", tax_id or ""):
        return None
    if zipfile.is_zipfile(path):
        user = _zipped_user(tax_id, path)
    else:
        fragment = _user_fragment(path, f"<Identifier>{tax_id}</Identifier>".encode())
        user = fromstring(fragment) if fragment else None
    if user is None:
        return None
    mailboxes = []
    for document in user.iter("Document"):
        kind = GIB_DOCUMENT_TYPES.get(document.get("type"), document.get("type"))
        for alias in document.iter("Alias"):
            closed = alias.findtext("DeletionTime")
            mailboxes.append(
                {
                    "document_type": kind,
                    "alias": alias.findtext("Name"),
                    "creation_time": alias.findtext("CreationTime"),
                    "deletion_time": closed,
                    "active": not closed,
                }
            )
    mailboxes.sort(key=lambda m: (not m["active"], m["document_type"], m["creation_time"] or ""))
    return {
        "identifier": user.findtext("Identifier"),
        "title": user.findtext("Title"),
        "type": user.findtext("Type"),
        "account_type": user.findtext("AccountType"),
        "first_creation_time": user.findtext("FirstCreationTime"),
        "mailboxes": mailboxes,
    }


def _zipped_user(tax_id: str, path: str):
    """One <User> from a zipped list, streamed (the archive cannot be searched by bytes)."""
    import zipfile
    from xml.etree.ElementTree import iterparse

    with zipfile.ZipFile(path) as archive:
        member = next((n for n in archive.namelist() if n.lower().endswith(".xml")), None)
        if not member:
            return None
        with archive.open(member) as source:
            for _event, element in iterparse(source):
                if element.tag.rsplit("}", 1)[-1] != "User":
                    continue
                if (element.findtext("Identifier") or "").strip() == tax_id:
                    return element
                element.clear()
    return None
