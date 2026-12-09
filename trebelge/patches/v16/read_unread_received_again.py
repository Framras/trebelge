"""Received e-Belge that could not be read (a picture in a note, a long street name, an EndpointID,
an empty name, a despatch time with a time zone, two workers reading at once) are read again from
their own XML now that the reader keeps all of these. Records that were read are not touched.

The migration only queues the work: it runs on a worker (long queue), one record per commit, so
migrate finishes at once. Running it again changes nothing."""

import frappe


def execute():
    frappe.enqueue(
        "trebelge.received.read_all_again",
        queue="long",
        timeout=2 * 60 * 60,
        job_id="trebelge_read_unread_received_again",
        deduplicate=True,
        enqueue_after_commit=True,
        commit=True,
    )
