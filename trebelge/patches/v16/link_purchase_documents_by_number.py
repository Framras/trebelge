"""Received e-Faturas and e-İrsaliyes whose Purchase Invoice or Purchase Receipt was entered by hand
were never linked to it, so their "ERPNext İşlemi" stayed İşlenmedi. Link each to the purchase
document of its company and supplier that carries its number (bill_no, supplier_delivery_note).
Only empty links are filled; no ERPNext document changes. Runs again safely."""


def execute():
    from trebelge.received import link_all_by_number

    link_all_by_number()
