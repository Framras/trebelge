# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The integrator facade: what trebelge asks of an e-document integrator (özel entegratör).

trebelge is integrator-neutral. An integrator app subclasses ``Integrator`` and registers it in
its hooks.py, under the name the user picks on "TR GIB eBelge Company Settings" → Entegratör::

    trebelge_integrators = {"Name": "my_app.integrator.MyIntegrator"}

A company without an integrator works from GİB's files alone.
"""

from __future__ import annotations

import frappe
from frappe import _

HOOK = "trebelge_integrators"
SETTINGS_DOCTYPE = "TR GIB eBelge Company Settings"


class Integrator:
    """One company's connection to its integrator."""

    def __init__(self, company: str):
        self.company = company

    def sender_aliases(self) -> dict[str, list[str]]:
        """The company's active sender mailboxes (GB) at the integrator, newest first, per
        document type ("e-Fatura", "e-İrsaliye"). A type the integrator does not know is left out."""
        raise NotImplementedError


def integrators() -> dict[str, str]:
    """Registered integrators: name -> dotted path of the class (the last app's wins)."""
    return {name: paths[-1] for name, paths in (frappe.get_hooks(HOOK) or {}).items() if paths}


@frappe.whitelist()
def integrator_names() -> list[str]:
    return sorted(integrators())


def validate_integrator(settings) -> None:
    """The chosen integrator must be one an installed app registers."""
    name = settings.get("integrator")
    if name and name not in integrators():
        frappe.throw(
            _("{0} entegratörü kurulu değil; kurulu entegratörler: {1}").format(
                name, ", ".join(sorted(integrators())) or _("yok")
            ),
            title=_("Entegratör"),
        )


def get_integrator(company: str) -> Integrator | None:
    """The company's integrator, or None when none is chosen."""
    name = frappe.db.get_value(SETTINGS_DOCTYPE, {"company": company}, "integrator")
    if not name:
        return None
    path = integrators().get(name)
    if not path:
        frappe.throw(_("{0} entegratörü kurulu değil.").format(name), title=_("Entegratör"))
    return frappe.get_attr(path)(company)
