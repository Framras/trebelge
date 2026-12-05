# Copyright (c) 2026, Framras AS-Izmir and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class TRGIBGideneBelge(Document):
    """One document sent as an e-document: a Sales Invoice sent as e-Fatura or e-Arşiv through the
    company's Entegratör (trebelge.sending); a GİB Portal package (trebelge.portal); or a Sales
    Invoice / Delivery Note sent from another system and matched by "Eşleştir" (trebelge.assign_sent).
    Its archive copies hold the XML and PDF (trebelge.archive), and so does the UBL record."""
