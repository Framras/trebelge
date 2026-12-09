"""UBL records stored by the older reader are read again from their received record's XML, so they
get what it skipped (shipments without an ID, transport handling units with only aggregates, both
trailer plates, contacts, item properties, EndpointID, outstanding reasons, declared values) and lose
what shared records mixed in from other documents. Each record is updated in place under its ETTN:
links stay, values the reader does not find are kept, nothing is deleted.

The migration only queues the work: it runs on a worker (long queue), one record per commit, so
migrate finishes at once and users go on working. Running it again changes nothing."""

import frappe


def execute():
    frappe.enqueue(
        "trebelge.reread.reread_all_received",
        queue="long",
        timeout=6 * 60 * 60,
        job_id="trebelge_reread_received",
        deduplicate=True,
        enqueue_after_commit=True,
        commit_every=1,
    )
