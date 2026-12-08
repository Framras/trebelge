"""Received records moved from the integrator apps before trebelge kept received documents came with
their XML only. Their PDFs are fetched as on receipt (the integrator's; drawn locally only when it
gives none) by a background job, so migrate does not wait for the integrator."""

import frappe


def execute():
    frappe.enqueue(
        "trebelge.received.fetch_missing_pdfs",
        queue="long",
        timeout=4 * 3600,
        job_id="trebelge-fetch-missing-pdfs",
        deduplicate=True,
        enqueue_after_commit=True,
    )
