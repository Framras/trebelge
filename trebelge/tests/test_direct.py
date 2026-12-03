# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import patch

import frappe

from trebelge import direct, integrators, series
from trebelge.tests.test_outgoing_sales_invoice import SalesInvoiceCase

MAILBOX = "urn:mail:defaultpk@gib.gov.tr"


class DirectCase(SalesInvoiceCase):
    """A company with its e-Fatura settings, for tests of every way of sending; no tests of its own."""

    def setUp(self):
        super().setUp()
        frappe.db.set_value("Customer", self.customer.name, "is_efatura_user", 1)
        self.settings = self._settings()

    def _settings(self, integrator=None, series_rows=None, **extra):
        name = frappe.db.get_value(series.SETTINGS, {"company": self.company})
        settings = frappe.get_doc(series.SETTINGS, name) if name else frappe.new_doc(series.SETTINGS)
        settings.update(
            {
                "company": self.company,
                "integrator": integrator,
                "efatura_sender_alias": "urn:mail:defaultgb@gib.gov.tr",
                "server_signing": 1,
                "pkcs11_library": "/usr/lib/libdeneme.so",
                **extra,
            }
        )
        settings.set("series", series_rows or [{"document_type": "e-Fatura", "prefix": "DGR", "is_default": 1, "start_counter": 1}])
        settings.save()
        return settings

    def _efatura(self):
        si = self._invoice(efatura_alias=MAILBOX)
        si.submit()
        return si


def efatura_goes_direct(company: str, document_type: str, doctype: str) -> bool:
    """Test hook for ``trebelge_sends_directly``."""
    return (document_type, doctype) == ("e-Fatura", "Sales Invoice")


class TestDirectRoute(DirectCase):
    def test_an_integrator_may_not_send_what_goes_directly(self):
        self._settings(integrator="gib_portal")
        with patch.object(direct.frappe, "get_hooks", return_value=[f"{__name__}.efatura_goes_direct"]):
            self.assertTrue(direct.sends_directly(self.company, "e-Fatura"))
            self.assertFalse(direct.sends_directly(self.company, "e-Arşiv"))
        for goes_direct in (True, False):
            with patch("trebelge.direct.sends_directly", return_value=goes_direct):
                self.assertEqual(
                    integrators.may_send(self.company, "e-Fatura", "gib_portal", "Sales Invoice"), not goes_direct
                )
