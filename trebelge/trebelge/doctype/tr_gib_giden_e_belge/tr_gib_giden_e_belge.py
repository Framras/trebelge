# Copyright (c) 2026, Framras AS-Izmir and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class TRGIBGideneBelge(Document):
    """One document sent as an e-document, named by its ETTN: a Sales Invoice (e-Fatura, e-Arşiv),
    a Purchase Invoice return, a Delivery Note or Stock Entry (e-İrsaliye) sent through the
    company's Entegratör (trebelge.sending); a GİB Portal package (trebelge.portal); or a document
    sent from another system and matched by "Eşleştir" (trebelge.assign_sent). Its archive copies
    hold the XML and PDF (trebelge.archive), and so does the UBL record.

    trebelge keeps it, with its state and its link to the ERPNext document: nobody deletes it (an
    ERPNext document it links to cannot be deleted either)."""

    def on_trash(self):
        frappe.throw(_("{0} e-belge kaydı saklanır; silinemez.").format(self.name), title=_("e-Belge"))
