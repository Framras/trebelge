# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class TRGIBeBelgeArsivi(Document):
    """An e-document exactly as it was sent; trebelge.archive keeps it."""

    def before_cancel(self) -> None:
        frappe.throw(_("e-Belge arşivi iptal edilemez."), title=_("e-Belge Arşivi"))
