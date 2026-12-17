"""The report "Reddedilen Faturaların İrsaliyeleri" could not run: Frappe finds a report's module from
its name, and the Turkish letters gave a module name that is not its folder (live, 18.12.2026). It is
now "Reddedilen Faturalarin Irsaliyeleri" (the menu still shows the Turkish name); the old record goes."""

import frappe


def execute():
	frappe.delete_doc("Report", "Reddedilen Faturaların İrsaliyeleri", ignore_missing=True, force=True)
