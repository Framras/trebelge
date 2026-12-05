"""C3d: currencies and countries are read through the code lists' bindings.

Until now an outgoing document wrote the ERPNext currency's name as its code and the ERPNext
country's own code ("Türkiye" -> TR). ``bindings.sync_one_to_one`` (after every migrate) binds
unbound codes the same way, so the XML does not change.

Once: an ERPNext country bound to several codes keeps only its own code. The others had been
bound to it by mistake (on fia.local AN, XZ, ZZ and CTR were all bound to Türkiye); reading a
received address with such a code put it in that country, and ``code_for`` refuses a country
bound to several codes. Unique bindings are left as they are.
"""

from collections import defaultdict

import frappe

from trebelge.bindings import sync_one_to_one

COUNTRY = "UBL TR Country"


def execute() -> None:
    own_code = {c.name: c.code.upper() for c in frappe.get_all("Country", fields=["name", "code"]) if c.code}
    codes_of = defaultdict(list)
    for code, country in frappe.get_all(COUNTRY, fields=["name", "country"], as_list=True):
        if country:
            codes_of[country].append(code)
    for country, codes in sorted(codes_of.items()):
        if len(codes) > 1 and own_code.get(country) in codes:
            for code in sorted(codes):
                if code != own_code[country]:
                    frappe.db.set_value(COUNTRY, code, "country", None, update_modified=False)
                    frappe.logger("trebelge").info(
                        "UBL TR Country %s: binding to %s removed (its own code is %s)", code, country, own_code[country]
                    )
    sync_one_to_one()
