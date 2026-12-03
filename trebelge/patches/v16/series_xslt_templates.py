# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Template files attached to series become submitted TR GIB eBelge XSLT records the series link to."""

import frappe

from trebelge.series import CHILD, template_from_file


def execute() -> None:
    if not frappe.db.has_column(CHILD, "xslt"):
        return
    for row in frappe.get_all(
        CHILD,
        filters={"xslt": ["is", "set"], "template": ["is", "not set"]},
        fields=["name", "document_type", "prefix", "xslt"],
    ):
        template = template_from_file(row.document_type, row.xslt, f"{row.document_type} {row.prefix}")
        frappe.db.set_value(CHILD, row.name, "template", template, update_modified=False)
