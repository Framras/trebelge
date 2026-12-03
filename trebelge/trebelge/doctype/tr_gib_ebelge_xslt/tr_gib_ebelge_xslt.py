# Copyright (c) 2026, Framras AS and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class TRGIBeBelgeXSLT(Document):
    """A visual template (XSLT) for one e-document type; once submitted, a series may use it."""

    def validate(self) -> None:
        from trebelge.outgoing.invoice_xml import check_xslt
        from trebelge.series import file_content

        problems = check_xslt(file_content(self.xslt_file))
        if problems:
            frappe.throw("<br>".join(problems), title=_("Şablon kullanılamaz"))

    def before_cancel(self) -> None:
        # The company settings are not submittable, so Frappe's own link check lets this through.
        from trebelge.series import CHILD

        prefixes = frappe.get_all(CHILD, filters={"template": self.name}, pluck="prefix")
        if prefixes:
            frappe.throw(
                _("{0} şablonunu kullanan seriler var ({1}); önce o serilerde başka bir şablon seçin.").format(
                    self.name, ", ".join(prefixes)
                )
            )
