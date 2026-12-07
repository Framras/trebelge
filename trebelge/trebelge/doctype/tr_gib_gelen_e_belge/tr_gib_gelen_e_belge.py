# Copyright (c) 2026, Framras AS-Izmir and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class TRGIBGeleneBelge(Document):
	"""A received e-Belge; what is done with it is in trebelge.received."""

	def onload(self) -> None:
		# Records received before the Ürün Vergisi column have none: show the suggested ones.
		if self.document_type == "e-Fatura" and self.ubl_invoice and not self.purchase_invoice and self.lines:
			from trebelge.received import suggest_templates

			suggest_templates(self)
