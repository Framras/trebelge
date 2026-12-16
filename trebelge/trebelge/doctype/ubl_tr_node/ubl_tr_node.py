# Copyright (c) 2026, Framras AS-Izmir and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils.nestedset import NestedSet


class UBLTRNode(NestedSet):
    """One XML element of a UBL-TR document, a node in its document's tree.

    A read-only copy of the document. Nodes are written and replaced in bulk by
    ``trebelge.ubl_tree``, which numbers ``lft``/``rgt`` itself: saving, deleting or renaming one
    node would change the document and make NestedSet renumber the whole table.
    """

    nsm_parent_field = "parent_ubl_tr_node"

    def validate(self) -> None:
        self._refuse()

    def on_trash(self, allow_root_deletion: bool = False) -> None:
        self._refuse()

    def before_rename(self, olddn: str, newdn: str, merge: bool = False, group_fname: str = "is_group") -> None:
        self._refuse()

    def _refuse(self) -> None:
        frappe.throw(_("UBL belge ağacı salt okunurdur; düğümler tek tek değiştirilemez ya da silinemez."))
