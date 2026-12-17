# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Match uploaded e-Belge files of every kind ("UBL TR Process Files" → "Eşleştir").

The user uploads e-Fatura, e-Arşiv, e-İrsaliye and İrsaliye Yanıtı XML files, one XML or a ZIP of
many, sent or received, from another system or an integrator's portal.

1. **Upload** (``extract``, a worker): each XML is hashed in memory (Frappe's MD5 content hash) and
   all hashes are looked up in one query on ``File.content_hash`` (indexed by trebelge):
   - a hash on a File of an e-Belge record: "zaten var", nothing extracted or read;
   - a hash on a File of an earlier upload: that file is tried again, not extracted again;
   - otherwise the XML becomes a private File in ``Home/e-Belge Yüklemeleri/<upload>``, attached
     to a "TR GIB e-Belge Dosyasi" row, status "Bekliyor".
   The uploaded file itself is then deleted.
2. **Each file** (``process``, ``trebelge.background`` work "match_files": one file per commit, at
   most 30 s a run). The direction comes from the parties' tax ids: the sender is one of our
   companies → sent; the receiver is → received; neither → skipped. The ETTN says whether the
   e-Belge is already kept ("Zaten Var"); a sent one kept whose document was deleted is matched
   again, and its record linked to the document found (trebelge.deleting.relink).
   - Sent e-Fatura / e-Arşiv / e-İrsaliye: matched by number and party tax id (trebelge.assign_sent);
     exactly one document → "Eşleştirildi"; none or several → "Eşleşmedi" with its reason and the
     candidate documents of the same party (number, date, amount); the user picks one
     (``choose``, logged as a comment, the ETTN written to the document) or leaves it.
   - Received e-Fatura / e-İrsaliye / İrsaliye Yanıtı: kept like one an integrator brought, with
     the pseudo-integrator "dosya" (trebelge.integrators.FILE) → "Saklandı"; purchase documents
     are linked to it by number at the end (``received.link_all_by_number``).
   - Uygulama Yanıtı and our own answers: not handled yet → "Atlandı".
   A matched or kept file is moved: its e-Belge record keeps the same file on disk (Frappe shares
   files of the same content), and the upload's File is deleted. Nothing else is guessed or deleted.
3. **End**: a summary and one line a file in "Son eşleştirme"; the uploader is told.
"""

from __future__ import annotations

import io
import json
import zipfile

import frappe
from frappe import _
from frappe.core.doctype.file.utils import get_content_hash
from frappe.utils import escape_html, now_datetime

from trebelge import assign_sent
from trebelge.incoming import APPLICATION_RESPONSE_TAG, DESPATCH_TAG, INVOICE_TAG, RECEIPT_TAG

SETTINGS = "UBL TR Process Files"
ROW = "TR GIB e-Belge Dosyasi"
FOLDER = "e-Belge Yüklemeleri"
WORK = "match_files"
SAVEPOINT = "trebelge_ebelge_file"
MAX_XML_BYTES = 20 * 1024 * 1024
MAX_FILES = 20000
COMMIT_EVERY = 200
WAITING, MATCHED, KEPT, ALREADY, UNMATCHED, SKIPPED, FAILED = (
    "Bekliyor", "Eşleştirildi", "Saklandı", "Zaten Var", "Eşleşmedi", "Atlandı", "Hata"
)
SENT, RECEIVED = "Giden", "Gelen"
# Records that keep an e-Belge's own files.
EBELGE_DOCTYPES = (
    "TR GIB Gelen e-Belge",
    "TR GIB Giden e-Belge",
    "TR GIB e-Belge Arsivi",
    "UBL TR Invoice",
    "UBL TR Despatch Advice",
    "UBL TR Receipt Advice",
    "UBL TR Application Response",
)
DOCUMENT_TYPES = {INVOICE_TAG: "e-Fatura", DESPATCH_TAG: "e-İrsaliye", RECEIPT_TAG: "İrsaliye Yanıtı", APPLICATION_RESPONSE_TAG: "Uygulama Yanıtı"}


# Upload ------------------------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def upload() -> str:
    """The "Eşleştir" button: take the uploaded file apart on a worker."""
    frappe.has_permission(SETTINGS, "write", throw=True)
    file_url = frappe.db.get_single_value(SETTINGS, "sent_files")
    if not file_url:
        frappe.throw(_("Önce XML ya da ZIP dosyasını yükleyin."), title=_("e-Belge"))
    frappe.enqueue(
        "trebelge.ebelge_files.extract", queue="long", timeout=3600, file_url=file_url, user=frappe.session.user, enqueue_after_commit=True
    )
    return _("Dosya arka planda açılıyor; her dosya sırayla işlenir, bitince bildirilir ve sonuç bu ekrana yazılır.")


def extract(file_url: str, user: str) -> None:
    """Worker: hash, look up and extract the uploaded XML files, then queue them (see the module)."""
    frappe.set_user(user)
    upload_id = now_datetime().strftime("%Y-%m-%d %H%M%S")
    try:
        lines = extract_files(_xml_files(file_url), upload_id)
        _delete_upload(file_url)
    except Exception as e:
        frappe.db.rollback()
        frappe.log_error(title=_("e-Belge dosyaları açılamadı"))
        lines = [_("Dosya okunamadı: {0}").format(str(e) or type(e).__name__)]
    frappe.db.set_single_value(
        SETTINGS, {"assign_result": "\n".join(lines), "last_upload": upload_id, "last_upload_by": user, "last_run": now_datetime()}
    )
    if frappe.db.exists(ROW, {"status": WAITING}):
        from trebelge import background

        background.add(WORK)
    frappe.db.commit()  # background job
    _tell(user, lines[0])


def extract_files(files: list[tuple[str, bytes]], upload_id: str, integrator: str | None = None) -> list[str]:
    """Queue each (file name, XML) not already kept; returns a summary line, then one line a file.
    ``integrator``: the id of the integrator the files came from (trebelge.sent_fetch), kept on the
    row: a matched sent file's record names it, so it is followed like one trebelge sent."""
    hashes = [get_content_hash(content) for _name, content in files]
    known = _known_hashes(set(hashes))
    folder = _folder(upload_id)
    seen: set[str] = set()
    counts = {"new": 0, "kept": 0, "retried": 0, "twice": 0}
    lines = []
    for index, ((name, content), content_hash) in enumerate(zip(files, hashes, strict=True)):
        if content_hash in seen:
            counts["twice"] += 1
            lines.append(_("{0}: aynı dosya bu yüklemede bir kez daha var.").format(name))
            continue
        seen.add(content_hash)
        hit = known.get(content_hash)
        if hit and hit.attached_to_doctype == ROW:
            frappe.db.set_value(
                ROW, hit.attached_to_name, {"status": WAITING, "reason": None, "upload": upload_id, "integrator": integrator}
            )
            counts["retried"] += 1
            lines.append(_("{0}: önceki yüklemedeki dosya yeniden denenecek ({1}).").format(name, hit.attached_to_name))
        elif hit:
            counts["kept"] += 1
            lines.append(_("{0}: zaten var ({1} {2}).").format(name, _(hit.attached_to_doctype), hit.attached_to_name))
        else:
            _queue(name, content, folder, upload_id, integrator)
            counts["new"] += 1
        if index and index % COMMIT_EVERY == 0 and not frappe.in_test:
            frappe.db.commit()  # a large upload is not one transaction
    summary = _("{0} dosya: {1} işlenecek, {2} yeniden denenecek, {3} zaten var, {4} tekrar.").format(
        len(files), counts["new"], counts["retried"], counts["kept"], counts["twice"]
    )
    return [summary, *lines]


def _known_hashes(hashes: set[str]) -> dict[str, frappe._dict]:
    """Content hash -> the File holding it on an e-Belge record, else on an upload row."""
    if not hashes:
        return {}
    rows = frappe.get_all(
        "File",
        filters={"content_hash": ["in", sorted(hashes)], "attached_to_doctype": ["in", [*EBELGE_DOCTYPES, ROW]]},
        fields=["content_hash", "attached_to_doctype", "attached_to_name"],
        order_by=None,
    )
    known: dict[str, frappe._dict] = {}
    for row in rows:
        if row.content_hash not in known or known[row.content_hash].attached_to_doctype == ROW:
            known[row.content_hash] = row
    return known


def _folder(upload_id: str) -> str:
    """``Home/e-Belge Yüklemeleri/<upload>``, made when missing."""
    parent = "Home"
    for name in (FOLDER, upload_id):
        path = f"{parent}/{name}"
        if not frappe.db.exists("File", path):
            frappe.get_doc({"doctype": "File", "file_name": name, "is_folder": 1, "folder": parent}).insert(ignore_permissions=True)
        parent = path
    return parent


def _queue(name: str, content: bytes, folder: str, upload_id: str, integrator: str | None = None) -> None:
    row = frappe.get_doc(
        {"doctype": ROW, "status": WAITING, "file_name": name.rsplit("/", 1)[-1], "upload": upload_id, "integrator": integrator}
    ).insert(ignore_permissions=True)
    file = frappe.get_doc(
        {
            "doctype": "File",
            "file_name": row.file_name,
            "folder": folder,
            "attached_to_doctype": ROW,
            "attached_to_name": row.name,
            "is_private": 1,
            "content": content,
        }
    ).insert(ignore_permissions=True)
    row.db_set("file", file.name, update_modified=False)


def _xml_files(file_url: str) -> list[tuple[str, bytes]]:
    """(name, XML) of the uploaded file: itself, or the XML files in the ZIP."""
    file = frappe.get_doc("File", {"file_url": file_url})
    content = file.get_content()
    content = content.encode() if isinstance(content, str) else content
    if not zipfile.is_zipfile(io.BytesIO(content)):
        return [(file.file_name, content)]
    files = []
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        members = [m for m in archive.infolist() if not m.is_dir() and m.filename.lower().endswith(".xml")]
        if len(members) > MAX_FILES:
            frappe.throw(_("ZIP içinde {0} XML var; en çok {1}.").format(len(members), MAX_FILES))
        for member in members:
            if member.file_size > MAX_XML_BYTES:
                frappe.throw(_("{0} çok büyük.").format(member.filename))
            files.append((member.filename, archive.read(member)))
    if not files:
        frappe.throw(_("{0} içinde XML dosyası yok.").format(file.file_name))
    return files


def _delete_upload(file_url: str) -> None:
    """The uploaded XML or ZIP is taken apart: its File goes, the field is emptied."""
    for name in frappe.get_all("File", filters={"file_url": file_url, "attached_to_doctype": SETTINGS}, pluck="name"):
        frappe.delete_doc("File", name, ignore_permissions=True)
    frappe.db.set_single_value(SETTINGS, "sent_files", None)


# Each file ---------------------------------------------------------------------------------------


def next_waiting() -> str | None:
    names = frappe.get_all(ROW, filters={"status": WAITING}, order_by="creation asc", limit=1, pluck="name")
    return names[0] if names else None


def process_next() -> str | None:
    """Background step: the next waiting file; at the end the summary. Returns the file, or None
    when none is left."""
    name = next_waiting()
    if not name:
        finish()
        return None
    frappe.db.savepoint(SAVEPOINT)
    try:
        process(name)
    except Exception as e:
        frappe.db.rollback(save_point=SAVEPOINT)
        frappe.clear_last_message()
        frappe.log_error(title=_("e-Belge dosyası işlenemedi: {0}").format(name))
        frappe.db.set_value(ROW, name, {"status": FAILED, "reason": frappe.utils.strip_html(str(e)) or type(e).__name__})
    return name


def process(name: str) -> None:
    """Read one uploaded file and match, keep or leave it (see the module)."""
    row = frappe.get_doc(ROW, name)
    xml = _content(row)
    read = assign_sent._read(xml)
    if isinstance(read, str):
        _set(row, SKIPPED, read)
        return
    companies = _companies()
    sender = next((companies[t] for t in sorted(read["sender"]) if t in companies), None)
    receiver = next((companies[t] for t in sorted(read["customer"]) if t in companies), None)
    direction = SENT if sender else RECEIVED if receiver else None
    row.update(
        {
            "direction": direction,
            "document_type": _document_type(read),
            "company": sender or receiver,
            "number": read["number"],
            "ettn": read["ettn"],
            "issue_date": read["issue_date"],
            "party_tax_id": ", ".join(sorted(read["customer"] if sender else read["sender"])),
            "party_name": read["customer_name"] if sender else read["sender_name"],
            "amount": read["amount"],
            "currency": read["currency"],
        }
    )
    if not direction:
        _set(row, SKIPPED, _("Gönderen de alıcı da bu sistemdeki bir şirket değil."))
        return
    from trebelge.deleting import unlinked_record

    kept = _kept(read["ettn"])
    # Kept, but its document was deleted: matched again, to the document that holds it now.
    if kept and not (direction == SENT and unlinked_record(read["ettn"])):
        _set(row, ALREADY, _("Bu ETTN ile e-Belge zaten kayıtlı."), kept)
        return
    if direction == SENT:
        _sent(row, read, xml)
    else:
        _received(row, read, xml, receiver)


def _sent(row, read: dict, xml: bytes) -> None:
    if read["tag"] not in assign_sent.SENT_KINDS:
        _set(row, SKIPPED, _("Gönderdiğimiz yanıtlar dosyadan henüz eşleştirilmiyor."))
        return
    outcome, doc, why = assign_sent.match(read)
    if outcome == "already":
        _set(row, ALREADY, why, (doc.doctype, doc.name))
    elif outcome == "found":
        assign_sent.assign(read, xml, doc.doctype, doc.name, integrator=row.get("integrator"))
        _set(row, MATCHED, _("{0} ile eşleştirildi.").format(doc.name), (doc.doctype, doc.name))
        _move(row)
    else:
        row.candidates = json.dumps(assign_sent.candidates(read, row.company), ensure_ascii=False, default=str)
        _set(row, UNMATCHED, why)


def _received(row, read: dict, xml: bytes, company: str) -> None:
    from trebelge import received
    from trebelge.integrators import FILE

    listed = {
        "uuid": read["ettn"],
        "number": read["number"],
        "issue_date": read["issue_date"],
        "sender": next(iter(sorted(read["sender"])), None),
        "sender_name": read["sender_name"],
        "profile_id": read["profile"],
        "invoice_type_code": read["invoice_type_code"],
        "payable_amount": read["amount"],
        "currency": read["currency"],
        "despatch_number": read["despatch_number"],
    }
    store = {INVOICE_TAG: received.store_invoice, DESPATCH_TAG: received.store_despatch, RECEIPT_TAG: received.store_receipt}.get(read["tag"])
    if not store:
        _set(row, SKIPPED, _("Gelen Uygulama Yanıtı dosyadan henüz işlenmiyor."))
        return
    doc = store(company, FILE, xml, listed)
    _set(row, KEPT, _("Gelen e-Belge olarak saklandı."), (doc.doctype, doc.name))
    _move(row)


def _document_type(read: dict) -> str:
    if read["tag"] == INVOICE_TAG and read["profile"] == "EARSIVFATURA":
        return "e-Arşiv"
    return DOCUMENT_TYPES.get(read["tag"], "")


def _companies() -> dict[str, str]:
    return {
        (c.tax_id or "").strip(): c.name
        for c in frappe.get_all("Company", filters={"tax_id": ["is", "set"]}, fields=["name", "tax_id"])
    }


def _kept(ettn: str) -> tuple[str, str] | None:
    """The record already keeping the e-Belge of ``ettn``."""
    from trebelge.received import DOCTYPE as RECEIVED_RECORD
    from trebelge.sending import RECORD as SENT_RECORD

    for doctype, field in ((SENT_RECORD, "ettn"), (RECEIVED_RECORD, "uuid")):
        name = frappe.db.get_value(doctype, {field: ettn}, "name")
        if name:
            return doctype, name
    return None


def _content(row) -> bytes:
    if not row.file:
        frappe.throw(_("{0}: dosyası yok.").format(row.name))
    content = frappe.get_doc("File", row.file).get_content()
    return content.encode() if isinstance(content, str) else content


def _set(row, status: str, reason: str, result: tuple[str, str] | None = None) -> None:
    row.status = status
    row.reason = reason
    if result:
        row.result_doctype, row.result_name = result
    if status != UNMATCHED:
        row.candidates = None
    row.save(ignore_permissions=True)


def _move(row) -> None:
    """The e-Belge record now holds the same file (same content, one file on disk): the upload's
    File goes. Kept when no e-Belge record holds that content (it would be lost)."""
    if not row.file:
        return
    content_hash = frappe.db.get_value("File", row.file, "content_hash")
    if content_hash and frappe.db.exists(
        "File", {"content_hash": content_hash, "attached_to_doctype": ["in", list(EBELGE_DOCTYPES)]}
    ):
        name = row.file
        # The row links the File: the link goes first, or Frappe refuses to delete it.
        row.db_set("file", None, update_modified=False)
        frappe.delete_doc("File", name, ignore_permissions=True)


# The user's choice -------------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def choose(name: str, doctype: str, docname: str) -> str:
    """Match an unmatched sent file to the document the user picked among its candidates."""
    frappe.has_permission(ROW, "write", throw=True)
    row = frappe.get_doc(ROW, name)
    if row.status != UNMATCHED:
        frappe.throw(_("{0} eşleşmeyen bir dosya değil.").format(name), title=_("e-Belge"))
    if not any(c.get("doctype") == doctype and c.get("name") == docname for c in json.loads(row.candidates or "[]")):
        frappe.throw(_("{0} bu dosyanın adaylarından değil.").format(docname), title=_("e-Belge"))
    xml = _content(row)
    read = assign_sent._read(xml)
    if isinstance(read, str):
        frappe.throw(read, title=_("e-Belge"))
    assign_sent.assign(read, xml, doctype, docname, integrator=row.get("integrator"))
    _set(row, MATCHED, _("{0} kullanıcı seçimiyle eşleştirildi.").format(docname), (doctype, docname))
    row.add_comment("Info", _("{0}, {1} belgesini seçti.").format(frappe.session.user, docname))
    _move(row)
    return _("{0} ile eşleştirildi.").format(docname)


@frappe.whitelist(methods=["POST"])
def retry(name: str) -> str:
    """Try an unmatched, skipped or failed file again (after a document was entered or fixed)."""
    from trebelge import background

    frappe.has_permission(ROW, "write", throw=True)
    row = frappe.get_doc(ROW, name)
    if row.status not in (UNMATCHED, SKIPPED, FAILED):
        frappe.throw(_("{0} yeniden denenecek bir dosya değil.").format(name), title=_("e-Belge"))
    row.db_set({"status": WAITING, "reason": None})
    background.add(WORK)
    return _("Dosya sıraya alındı; bir dakika içinde yeniden denenir.")


# End ---------------------------------------------------------------------------------------------


def finish() -> None:
    """No file is waiting: link purchase documents to the received ones, write the summary of the
    last upload, tell its uploader."""
    from trebelge.received import link_all_by_number

    link_all_by_number()
    upload_id = frappe.db.get_single_value(SETTINGS, "last_upload")
    if not upload_id:
        return
    rows = frappe.get_all(ROW, filters={"upload": upload_id}, fields=["name", "file_name", "status", "reason"], order_by="creation asc")
    counts: dict[str, int] = {}
    for row in rows:
        counts[row.status] = counts.get(row.status, 0) + 1
    summary = _("{0} dosya işlendi: {1}.").format(
        len(rows), ", ".join(f"{count} {_(status)}" for status, count in counts.items()) or "-"
    )
    lines = [summary, *(f"{r.file_name}: {_(r.status)} – {r.reason or ''}" for r in rows)]
    frappe.db.set_single_value(SETTINGS, {"assign_result": "\n".join(lines), "last_run": now_datetime()})
    user = frappe.db.get_single_value(SETTINGS, "last_upload_by")
    if user:
        _tell(user, summary)


def _tell(user: str, message: str) -> None:
    frappe.publish_realtime("msgprint", {"title": _("e-Belge"), "message": escape_html(message)}, user=user)
