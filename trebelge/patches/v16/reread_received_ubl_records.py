"""UBL records stored by the older reader are read again from their received record's XML, so they
get what it skipped: shipments without an ID, transport handling units with only aggregates, both
trailer plates, contacts, item properties, EndpointID, long notes and addresses. Each record is
updated in place under its ETTN: links stay, values the reader does not find are kept, nothing is
deleted. A record that cannot be re-read is logged and left as it was. Runs again safely."""

import frappe


def execute():
    from trebelge.reread import reread_all_received

    counts = reread_all_received()
    print(f"trebelge re-read: {counts}")
    frappe.db.commit()
