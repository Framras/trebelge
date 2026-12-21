# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import io
import zipfile
from unittest.mock import patch

import frappe
from frappe.utils import cint

from trebelge import integrators, portal, series, xades
from trebelge.sent import is_sent
from trebelge.tests.test_outgoing_sales_invoice import SalesInvoiceCase
from trebelge.tests.test_signing import SoftwareSigner


class TestGibPortal(SalesInvoiceCase):
    def setUp(self):
        super().setUp()
        self._settings("FYS", start=4, integrator=portal.NAME)

    def _settings(self, prefix, start=1, integrator=None):
        name = frappe.db.get_value(series.SETTINGS, {"company": self.company})
        settings = frappe.get_doc(series.SETTINGS, name) if name else frappe.new_doc(series.SETTINGS)
        settings.update({"company": self.company, "integrator": integrator})
        settings.set("series", [{"document_type": "e-Fatura", "prefix": prefix, "is_default": 1, "start_counter": start}])
        settings.save()
        return settings

    def _efatura(self, number=None, posting_date=None):
        extra = {"posting_date": posting_date, "due_date": posting_date, "set_posting_time": 1} if posting_date else {}
        si = self._invoice(**extra)
        si.submit()
        if number:
            si.db_set(portal.NUMBER_FIELD, number)
        return si

    def _package(self, si):
        with (
            patch("trebelge.outgoing.preview.invoice_profile", return_value="TEMELFATURA"),
            patch("trebelge.signing.server_signer", return_value=SoftwareSigner()),
        ):
            return portal.portal_package(si.name)

    def test_built_in_and_selectable(self):
        self.assertEqual(integrators.integrators()[portal.NAME], "trebelge.portal.GibPortal")

    def test_numbers_continue_from_fatura_no_and_restart_each_year(self):
        row = series.get_series(self.company, series.EFATURA)
        year = cint(frappe.utils.nowdate()[:4])
        self.assertEqual(portal.next_number(self.company, row, year), f"FYS{year}000000004")  # starting counter
        self._efatura(f" FYS{year}000000007")  # given elsewhere, with a stray space
        self._efatura(f"TSB{year}000000050")  # another prefix, no real invoice has it
        self.assertEqual(portal.next_number(self.company, row, year), f"FYS{year}000000008")
        self.assertEqual(portal.next_number(self.company, row, year + 1), f"FYS{year + 1}000000001")

    def test_package_is_signed_numbered_attached_and_given_again(self):
        si = self._efatura()
        number = portal.next_number(self.company, series.get_series(self.company, series.EFATURA), cint(str(si.posting_date)[:4]))
        result = self._package(si)
        self.assertEqual(result["number"], number)
        self.assertTrue(is_sent(frappe.get_doc("Sales Invoice", si.name)))  # its e-Belge fields are locked
        self.assertEqual(frappe.db.get_value("Sales Invoice", si.name, portal.NUMBER_FIELD), number)
        content = frappe.get_doc("File", {"file_url": result["file_url"]}).get_content()
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            self.assertEqual(archive.namelist(), [f"{number}.xml"])
            signed = archive.read(f"{number}.xml")
        self.assertEqual(xades.verify(signed)["serial_number"], "4242")
        self.assertIn(number.encode(), signed)
        self.assertEqual(self._package(si), result)  # same number, same file
        # The e-Belge: the ZIP on the sending record, XML and PDF on the archive and the UBL record,
        # only the PDF on the invoice.
        from trebelge import sending

        record = frappe.get_doc(sending.RECORD, {"sales_invoice": si.name, "integrator": sending.PORTAL})
        files = lambda dt, name: sorted(frappe.get_all("File", filters={"attached_to_doctype": dt, "attached_to_name": name}, pluck="file_name"))
        self.assertEqual(files(sending.RECORD, record.name), [f"{number}.zip"])
        self.assertEqual(files("Sales Invoice", si.name), [f"{number}.pdf"])
        self.assertEqual(files("UBL TR Invoice", record.ettn), [f"{number}.pdf", f"{number}.xml"])

    def test_refused_without_portal_for_earchive_or_with_a_number(self):
        si = self._efatura()
        with patch("trebelge.outgoing.preview.invoice_profile", return_value="EARSIVFATURA"):
            with self.assertRaisesRegex(frappe.ValidationError, "e-Arşiv"):
                portal.portal_package(si.name)
        other = self._efatura(f"ABC{str(si.posting_date)[:4]}000000001")
        with self.assertRaisesRegex(frappe.ValidationError, "zaten var"):
            self._package(other)
        self._settings("FYS")
        with self.assertRaisesRegex(frappe.ValidationError, "GİB Portal değil"):
            self._package(si)

    def test_other_prefix_is_warned_not_refused(self):
        frappe.clear_messages()
        self._settings("GIB", integrator=portal.NAME)
        self.assertIn("FYS", str(frappe.get_message_log()))
