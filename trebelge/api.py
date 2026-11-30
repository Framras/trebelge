"""Customers' and Suppliers' e-Fatura / e-İrsaliye user flags from GİB's user-list file.

GİB publishes every registered e-Fatura / e-İrsaliye user in Turkey (well over a million) as
``newUserPkList.xml``. Put the file, or the zip GİB serves it in, into the site's private files
under ``KullaniciListesiXml`` (``newUserPkList.xml`` or ``newUserPkList.zip``). It updates the
parties' "is_efatura_user" / "is_eirsaliye_user" flags nightly (02:38) or from "TR GIB eBelge
Company Settings" > the update button, and works without any integrator (an integrator's own
user check, such as izibiz_erpnext's, may set the same flags).

The file is read as a stream (``get_ebelge_users``), so memory stays flat however large it
grows, and only the parties' own tax ids are kept (``EbelgeUsers``).
"""

import os
import zipfile
from contextlib import contextmanager

import frappe
from frappe import _
from xml.etree.ElementTree import XMLParser

from trebelge.EbelgeUsers import EbelgeUsers
from trebelge.aliases import sync_parties
from trebelge.XMLFileCoR.InvoiceHandler import InvoiceHandler

USER_LIST_DIR = ("private", "files", "KullaniciListesiXml")
USER_LIST_FILES = ("newUserPkList.xml", "newUserPkList.zip")
SETTINGS_DOCTYPE = "TR GIB eBelge Company Settings"
PARTY_TYPES = ("Customer", "Supplier")
FLAGS = ("is_efatura_user", "is_eirsaliye_user")
CHUNK_SIZE = 1024 * 1024


def user_list_path() -> str | None:
    """The site's GİB user-list file (xml, else zip), or None when there is none."""
    for name in USER_LIST_FILES:
        path = frappe.get_site_path(*USER_LIST_DIR, name)
        if os.path.isfile(path):
            return path
    return None


@frappe.whitelist(methods=["POST"])
def check_all_ebelge_parties(settings: str | None = None) -> str:
    """Start the update from the file on a worker (the file is too large for a web request)."""
    frappe.has_permission(SETTINGS_DOCTYPE, "write", doc=settings, throw=True)
    if not user_list_path():
        frappe.throw(
            _("GİB kullanıcı listesi dosyası yok: {0} klasörüne {1} koyun.").format(
                "/".join(USER_LIST_DIR), _(" ya da ").join(USER_LIST_FILES)
            ),
            title=_("e-Belge Kullanıcıları"),
        )
    frappe.enqueue(
        "trebelge.api.update_parties_from_user_list",
        queue="long",
        timeout=3600,
        settings=settings,
        job_id="trebelge_ebelge_user_list",
        deduplicate=True,
        enqueue_after_commit=True,
    )
    return _("Güncelleme arka planda başladı; bitince Son Çalışma zamanı yazılır.")


def update_parties_from_user_list(settings: str | None = None) -> dict[str, int]:
    """Set every enabled party's flags from the file; returns how many parties changed."""
    path = user_list_path()
    if not path:
        return {"changed": 0}
    parties = {
        party_type: frappe.get_all(
            party_type, filters={"tax_id": ["is", "set"], "disabled": 0}, fields=["name", "tax_id", *FLAGS]
        )
        for party_type in PARTY_TYPES
    }
    users = get_ebelge_users({p.tax_id.strip() for rows in parties.values() for p in rows}, path)
    changed = 0
    for party_type, rows in parties.items():
        # Active mailboxes (posta kutusu) per party; a party missing from the list has none.
        sync_parties(party_type, {p.name: users.get(p.tax_id.strip(), {}).get("aliases", []) for p in rows})
        for party in rows:
            found = users.get(party.tax_id.strip(), {})
            updates = {
                flag: int(bool(found.get(flag)))
                for flag in FLAGS
                if int(party.get(flag) or 0) != int(bool(found.get(flag)))
            }
            if updates:
                frappe.db.set_value(party_type, party.name, updates)
                changed += 1
    names = [settings] if settings else frappe.get_all(SETTINGS_DOCTYPE, pluck="name")
    for name in names:
        frappe.db.set_value(SETTINGS_DOCTYPE, name, "last_run", frappe.utils.now_datetime())
    return {"changed": changed}


def get_ebelge_users(tax_ids=None, path: str | None = None) -> dict[str, dict[str, bool]]:
    """Stream the GİB user list: {tax id: {"is_efatura_user", "is_eirsaliye_user"}}.

    The file is fed in 1 MiB chunks to an expat parser whose target (``EbelgeUsers``) builds no
    tree and keeps only the wanted tax ids, so memory stays flat however large the file grows.

    :param tax_ids: tax ids to keep; None keeps every user (large).
    :param path: the list (xml, or a zip holding it); the site's file by default.
    """
    wanted = set(tax_ids) if tax_ids else None
    path = path or user_list_path()
    if not path:
        frappe.throw(_("GİB kullanıcı listesi dosyası yok."))
    parser = XMLParser(target=EbelgeUsers(wanted=wanted))
    with _open_user_list(path) as source:
        while chunk := source.read(CHUNK_SIZE):
            parser.feed(chunk)
    return parser.close()


@contextmanager
def _open_user_list(path: str):
    if not zipfile.is_zipfile(path):
        with open(path, "rb") as source:
            yield source
        return
    with zipfile.ZipFile(path) as archive:
        members = [n for n in archive.namelist() if n.lower().endswith(".xml")]
        if not members:
            frappe.throw(_("{0} içinde XML dosyası yok.").format(os.path.basename(path)))
        with archive.open(members[0]) as source:
            yield source


@frappe.whitelist()
def check_all_xml_files():
    hXMLFileHandler = InvoiceHandler()
    # for all *.xml files
    for xmlFile in frappe.get_all('File',
                                  filters={"file_name": ["like", "%.xml"], "is_folder": 0},
                                  fields={"file_url"}):
        file_url = xmlFile.get('file_url')
        # Strip leading slash to prevent absolute path resolution issues
        file_path = frappe.get_site_path(file_url.lstrip('/'))
        hXMLFileHandler.handle_xml_file(file_path)

    return frappe.utils.now_datetime()
