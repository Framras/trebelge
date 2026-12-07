"""Sending records ("TR GIB Giden e-Belge") are named by their ETTN (unique for every UBL TR
document). Records named otherwise before take their ETTN as name; the links to them and everything
that points at them (archive copies, files, comments, versions, ...) follow. A job queued under the
old name is queued again. Runs again without harm."""

import frappe

from trebelge.migration import name_by

DOCTYPE = "TR GIB Giden e-Belge"


def execute():
    if not frappe.db.table_exists(DOCTYPE):
        return
    # A record that never got an ETTN (none is expected: it is set when the record is made) gets one.
    import uuid

    for name in frappe.get_all(DOCTYPE, filters={"ettn": ["is", "not set"]}, pluck="name"):
        frappe.db.set_value(DOCTYPE, name, "ettn", str(uuid.uuid4()).upper(), update_modified=False)
    renamed = name_by(DOCTYPE, "ettn")
    requeue(renamed)


def requeue(names: list[str]) -> None:
    """A document waiting to be sent: its job names the record as it was."""
    for name in frappe.get_all(DOCTYPE, filters={"name": ["in", names or [""]], "status": "Kuyrukta"}, pluck="name"):
        frappe.enqueue("trebelge.sending.process", queue="long", record=name, enqueue_after_commit=True)
