"""A received e-Fatura whose Purchase Invoice was cancelled and amended stayed linked to the cancelled
one and İşlenmedi; return invoices (IADE) booked as Purchase Invoices and records with no supplier
were never linked. Link them again by number and the supplier's tax number (see
trebelge.received.link_all_by_number). Only links to nothing or to cancelled documents are replaced;
no ERPNext document changes. Runs again safely."""


def execute():
    from trebelge.received import link_all_by_number

    link_all_by_number()
