"""Data work after an update runs on a worker, never in a migration.

A patch only records the work as pending (instant). The scheduler, every minute and only with the new
code running (it is paused while migrate runs), queues one job on the long queue. The job works for
at most BUDGET_SECONDS, one record per commit, and remembers where it stopped; the next minute's job
goes on from there. So migrate never waits, a worker restart waits at most BUDGET_SECONDS, and new
documents are read in between (the read lock is held one record at a time). A record that fails is
logged and skipped. All work here can run again safely.

Another app (an integrator app) adds its own work through the hook ``trebelge_background_works``:
``{"<work>": "<dotted path of its step>"}``; a step takes the cursor and returns the next one, or None
when it is done. trebelge's own work runs first.
"""

from __future__ import annotations

import json
import time

import frappe

KEY = "trebelge_background_work"
JOB_ID = "trebelge_background_work"
BUDGET_SECONDS = 30
SAVEPOINT = "trebelge_background_record"


def add(work: str) -> None:
    """Record work as pending; it starts on a worker within a minute of the update ending."""
    if work not in works():
        frappe.throw(f"Unknown trebelge background work: {work}")
    pending = pending_work()
    pending.setdefault(work, "")
    _save(pending)


def pending_work() -> dict:
    return json.loads(frappe.db.get_global(KEY) or "{}")


def _save(pending: dict) -> None:
    frappe.db.set_global(KEY, json.dumps(pending))


def enqueue_pending() -> None:
    """Scheduler, every minute: queue the job when work is pending (once: deduplicated)."""
    if pending_work():
        frappe.enqueue("trebelge.background.run", queue="long", job_id=JOB_ID, deduplicate=True, timeout=10 * 60)


def _clock() -> float:
    return time.monotonic()


def run() -> None:
    """Work through the pending work in order for at most BUDGET_SECONDS."""
    deadline = _clock() + BUDGET_SECONDS
    for work, step in works().items():
        while work in (pending := pending_work()):
            if _clock() >= deadline:
                return
            cursor = step(pending[work])
            pending = pending_work()
            if cursor is None:
                pending.pop(work, None)
                frappe.logger("trebelge").info("trebelge background work done: %s", work)
            else:
                pending[work] = cursor
            _save(pending)
            frappe.db.commit()  # one record per commit: lets go of the read lock


def _next_received(cursor: str, filters: dict | None = None, or_filters: dict | None = None) -> str | None:
    from trebelge.received import DOCTYPE

    names = frappe.get_all(
        DOCTYPE,
        filters={**(filters or {}), "name": [">", cursor]},
        or_filters=or_filters,
        order_by="name asc",
        limit=1,
        pluck="name",
    )
    return names[0] if names else None


def _guarded(name: str, title: str, action) -> str:
    frappe.db.savepoint(SAVEPOINT)
    try:
        action(name)
    except Exception:
        frappe.db.rollback(save_point=SAVEPOINT)
        frappe.log_error(title=title.format(name))
    return name


def _read_unread(cursor: str) -> str | None:
    """Read again, from its own XML, the next record that could not be read."""
    from trebelge.received import read_again

    name = _next_received(cursor, {"status": "Okunamadı"})
    return name and _guarded(name, "Gelen e-Belge yeniden okunamadı: {0}", read_again)


def _reread(cursor: str) -> str | None:
    """Rebuild the next read record's UBL record from its XML, in place (trebelge.reread)."""
    from trebelge.reread import LINKS, reread_received

    name = _next_received(cursor, or_filters={field: ["is", "set"] for field in LINKS})
    return name and _guarded(name, "Gelen e-Belge yeniden okunamadı: {0}", reread_received)


def _relink(cursor: str) -> None:
    """Link purchase documents to received records by number (quick: in one go)."""
    from trebelge.received import link_all_by_number

    link_all_by_number()
    return None


def _answer_states(cursor: str) -> None:
    """Deadline and answer state of the received records kept before them (quick: in one go)."""
    from trebelge.answers import fill_all

    return fill_all(cursor)


def _earlier_answers(cursor: str) -> str | None:
    """The next İrsaliye Yanıtı sent before answers were kept as outgoing e-Belge gets its record."""
    from trebelge.received import EIRSALIYE
    from trebelge.sent_answers import keep_earlier

    filters = {"document_type": EIRSALIYE, "receipt_uuid": ["is", "set"], "answer_record": ["is", "not set"]}
    name = _next_received(cursor, filters)
    return name and _guarded(name, "Gönderilmiş irsaliye yanıtının kaydı oluşturulamadı: {0}", keep_earlier)


def _check_answers(cursor: str) -> str | None:
    """Ask the integrator about the next received record still waiting for an answer."""
    from trebelge.answer_check import check_one, waiting_filters

    name = _next_received(cursor, waiting_filters())
    return name and _guarded(name, "Gelen e-Belge yanıtı entegratörden sorgulanamadı: {0}", check_one)


# In this order.
def _exemption_categories(cursor: str) -> None:
    """Exemption codes bound to Item Tax Templates move to the Tax Category (quick: in one go)."""
    from trebelge.bindings import move_exemptions_to_categories

    move_exemptions_to_categories()


def _scenario_values(cursor: str) -> None:
    """The former e-Fatura Senaryosu values (Ticari / Temel) become GİB codes (quick: in one go)."""
    from trebelge.scenarios import convert_legacy_values

    convert_legacy_values()


def _purchase_marks(cursor: str) -> None:
    """The former "GİB Alış Şablonu" marks become the side of tax categories (quick: in one go)."""
    from trebelge.tax_direction import convert_purchase_marks

    convert_purchase_marks()


def _export_customs(cursor: str) -> None:
    """Customs declarations reported before the Sales Invoice showed them (quick: in one go)."""
    from trebelge.ebelge_status import copy_reported_customs

    copy_reported_customs()


def _unit_bindings(cursor: str) -> None:
    """After an install: ERPNext's units are bound to the GİB code in their Common Code (quick: in one go)."""
    from trebelge.bindings import bind_units_by_common_code

    bind_units_by_common_code()


def _match_files(cursor: str) -> str | None:
    """The next uploaded e-Belge file (trebelge.ebelge_files); the summary when none is left."""
    from trebelge.ebelge_files import process_next

    return process_next()


WORKS = {
    "exemption_categories": _exemption_categories,  # before scenario_values, which reads them
    "read_unread": _read_unread,
    "reread": _reread,
    "relink": _relink,
    "answer_states": _answer_states,
    "earlier_answers": _earlier_answers,
    "check_answers": _check_answers,
    "scenario_values": _scenario_values,
    "purchase_marks": _purchase_marks,
    "export_customs": _export_customs,
    "unit_bindings": _unit_bindings,
    "match_files": _match_files,
}


def works() -> dict:
    """trebelge's work, then the work other apps add (hook ``trebelge_background_works``)."""
    found = dict(WORKS)
    for work, paths in frappe.get_hooks("trebelge_background_works", {}).items():
        path = paths[-1] if isinstance(paths, list) else paths
        found.setdefault(work, frappe.get_attr(path))
    return found
