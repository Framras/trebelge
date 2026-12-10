# Copyright (c) 2026, Framras AS-Izmir and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

# Our answer to a received e-İrsaliye: what the user fills in on its lines.
ANSWER_FIELDS = ("received_qty", "short_qty", "rejected_qty", "oversupply_qty", "reject_reason")


class TRGIBGeleneBelge(Document):
	"""A received e-Belge, named by its ETTN (unique for every UBL TR document, as its UBL TR
	record); what is done with it is in trebelge.received. It is kept: nobody deletes it."""

	def validate(self) -> None:
		for line in self.despatch_lines:
			if flt(line.rejected_qty) and not (line.reject_reason or "").strip():
				frappe.throw(_("Satır {0}: reddedilen miktar için gerekçe yazın.").format(line.line_id))
		before = self.get_doc_before_save()
		# Answered lines are fixed; a record that could not be read has none: reading it again fills them.
		if before and before.status not in ("Alındı", "Okunamadı") and _answers(before) != _answers(self):
			frappe.throw(_("{0} durumundaki irsaliyenin satırları değiştirilemez.").format(before.status))
		from trebelge.answers import fill
		from trebelge.earlier_documents import keep_links

		keep_links(self)
		fill(self)

	def on_trash(self) -> None:
		# trebelge keeps every received e-Belge with its files and state; deleting the ERPNext
		# document made from it unlinks it instead (trebelge.received.on_trash).
		frappe.throw(_("{0} e-belge kaydı saklanır; silinemez.").format(self.name), title=_("e-Belge"))

	def onload(self) -> None:
		# Records received before the Ürün Vergisi column have none: show the suggested ones.
		if self.document_type == "e-Fatura" and self.ubl_invoice and not self.purchase_invoice and self.lines:
			from trebelge.received import suggest_templates

			suggest_templates(self)


def _answers(doc) -> list[tuple]:
	return [tuple(line.get(field) for field in ("line_id", *ANSWER_FIELDS)) for line in doc.despatch_lines]
