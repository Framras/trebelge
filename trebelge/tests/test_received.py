# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The received e-Fatura record (trebelge.received), with GİB's sample invoice and a fake integrator."""

import uuid as uuidlib
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, now_datetime

from trebelge import received
from trebelge.integrators import Integrator
from trebelge.codelists import sync_gib_code_lists
from trebelge.gib_validation import GIB_DIR
from trebelge.tests.site_fields import ignore_other_apps_mandatory_fields

SAMPLE = (GIB_DIR / "samples" / "TicariFaturaOrnegi.xml").read_bytes()
SAMPLE_UUID = b"F47AC10B-58CC-4372-A567-0E02B2C3D479"
SENDER = "1111111111"  # a tax number no supplier has


def _pdf() -> bytes:
    """A real one-page PDF: Frappe reads a PDF before it keeps it."""
    from io import BytesIO

    from pypdf import PdfWriter

    writer, out = PdfWriter(), BytesIO()
    writer.add_blank_page(width=200, height=200)
    writer.write(out)
    return out.getvalue()


def _listed(content: bytes = SAMPLE, **values) -> tuple[bytes, dict]:
    """GİB's sample with a fresh UUID, and what an integrator lists about it."""
    uuid = str(uuidlib.uuid4()).upper()
    listed = {
        "uuid": uuid,
        "number": "GIB2009000000011",
        "issue_date": "2009-01-05+02:00",
        "sender": SENDER,
        "sender_name": "AAA Anonim Şirketi",
        "profile_id": "TICARIFATURA",
        "invoice_type_code": "SATIS",
        "payable_amount": "29755.47",
        "currency": "TRY",
        "received_on": now_datetime(),
        **values,
    }
    return content.replace(SAMPLE_UUID, uuid.encode()), listed


class FakeIntegrator(MagicMock):
    """One that builds the answer itself (trebelge.sent_answers.offers: the base class's method is kept)."""

    send_application_response = Integrator.send_application_response


class ReceivedCase(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ignore_other_apps_mandatory_fields(cls)
        sync_gib_code_lists()  # the sample uses unit codes from GİB's full list
        cls.company = frappe.get_all("Company", pluck="name", limit=1)[0]

    def setUp(self):
        self.integrator = FakeIntegrator(incoming_types=("e-Fatura",))
        self.integrator.document_pdf.return_value = _pdf()
        for target in ("integrator_by_id", "get_integrator"):
            patcher = patch(f"trebelge.integrators.{target}", return_value=self.integrator)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _store(self, content: bytes = SAMPLE, **values):
        xml, listed = _listed(content, **values)
        return received.store_invoice(self.company, "fake", xml, listed)


class TestStore(ReceivedCase):
    def test_a_record_that_could_not_be_read_is_read_again_from_its_xml(self):
        with patch("trebelge.incoming.read_invoice", side_effect=ValueError("okunamadı")):
            doc = self._store()
        self.assertEqual((doc.status, doc.ubl_invoice, doc.error), ("Okunamadı", None, "okunamadı"))

        self.assertTrue(received.read_again(doc.name))

        doc.reload()
        self.assertEqual((doc.status, doc.ubl_invoice, doc.error), ("Alındı", doc.uuid, None))
        self.assertTrue(doc.lines)
        self.assertFalse(received.read_again(doc.name))  # a record that was read is left alone

    def test_invoice_is_kept_read_and_its_lines_listed(self):
        doc = self._store()

        self.assertEqual((doc.status, doc.document_type, doc.integrator), ("Alındı", "e-Fatura", "fake"))
        self.assertEqual((doc.invoice_number, str(doc.issue_date), doc.payable_amount), ("GIB2009000000011", "2009-01-05", 29755.47))
        self.assertEqual(doc.ubl_invoice, doc.uuid)
        self.assertTrue(doc.lines)
        self.assertTrue(all(line.item_name and line.ubl_line for line in doc.lines))
        files = frappe.get_all("File", filters={"attached_to_doctype": received.DOCTYPE, "attached_to_name": doc.name}, pluck="file_name")
        self.assertEqual(sorted(files), ["GIB2009000000011.pdf", "GIB2009000000011.xml"])  # the integrator's PDF
        self.integrator.document_pdf.assert_called_once_with("e-Fatura", doc.uuid, "IN")
        self.assertTrue(received.is_stored(doc.uuid))

    def test_read_without_a_drawing_the_pdf_is_kept_once(self):
        import inspect

        self.assertIn("read_invoice(xml, draw_pdf=False)", inspect.getsource(received._read_invoice))
        self.assertIn("keep_pdf(doc,", inspect.getsource(received.store_invoice))

    def test_unreadable_invoice_is_kept_with_its_xml(self):
        doc = self._store(SAMPLE.replace(b"<cbc:ProfileID>", b"<cbc:Broken>", 1))

        self.assertEqual(doc.status, "Okunamadı")
        self.assertTrue(doc.error)
        self.assertFalse(doc.ubl_invoice)
        self.assertTrue(
            frappe.db.exists("File", {"attached_to_doctype": received.DOCTYPE, "attached_to_name": doc.name, "file_name": "GIB2009000000011.xml"})
        )

    def test_return_invoice_has_no_lines_to_match(self):
        doc = self._store(invoice_type_code="IADE")
        self.assertFalse(doc.lines)


class TestTemplates(ReceivedCase):
    def test_lines_get_the_template_of_their_kdv_rate_and_the_choice_stays(self):
        doc = self._store()
        with patch("trebelge.incoming_purchase.templates_for_invoice", side_effect=lambda company, lines, **_kwargs: dict.fromkeys(lines, "T-20")):
            doc.lines[0].item_tax_template = "Seçilen"
            received.suggest_templates(doc)
        self.assertEqual(doc.lines[0].item_tax_template, "Seçilen")
        self.assertTrue(all(line.item_tax_template == "T-20" for line in doc.lines[1:]))


class TestSupplier(ReceivedCase):
    def test_new_supplier_values_and_connection_by_tax_number(self):
        doc = self._store()
        self.assertFalse(doc.supplier)
        values = received.new_supplier_values(doc.name)
        self.assertEqual(values["tax_id"], SENDER)
        self.assertTrue(values["supplier_name"])
        # they would make a Contact, or be lost when the form is refreshed; create_address writes them
        self.assertFalse({"mobile_no", "email_id", "address_line1", "city"} & set(values))

        supplier = frappe.get_all("Supplier", pluck="name", limit=1)[0]
        saved = frappe._dict(name=supplier, tax_id=SENDER, disabled=0, flags=frappe._dict(in_insert=True))
        received.connect_supplier(saved)

        self.assertEqual(frappe.db.get_value(received.DOCTYPE, doc.name, "supplier"), supplier)


class TestAnswer(ReceivedCase):
    def setUp(self):
        super().setUp()
        patcher = patch.object(received.frappe, "enqueue")
        self.enqueue = patcher.start()
        self.addCleanup(patcher.stop)

    def _answer(self, name, answer, description=None, error=None):
        received.answer_invoice(name, answer, description)
        self.enqueue.assert_called()
        self.integrator.answer_invoice.reset_mock(side_effect=True)
        self.integrator.answer_invoice.side_effect = error
        received.send_answer(name)
        return frappe.get_doc(received.DOCTYPE, name)

    def test_accept_through_the_integrator_it_came_by(self):
        name = self._store().name
        doc = self._answer(name, "KABUL")
        self.integrator.answer_invoice.assert_called_once_with(doc.uuid, "KABUL", None)
        self.assertEqual((doc.status, doc.answer), ("Kabul Edildi", "KABUL"))
        self.assertTrue(doc.answered_on)

    def test_reject_needs_a_reason(self):
        name = self._store().name
        with self.assertRaises(frappe.ValidationError):
            received.answer_invoice(name, "RED", "  ")
        doc = self._answer(name, "RED", "Fiyat hatalı")
        self.integrator.answer_invoice.assert_called_once_with(doc.uuid, "RED", "Fiyat hatalı")
        self.assertEqual((doc.status, doc.answer_description), ("Reddedildi", "Fiyat hatalı"))

    def test_failed_answer_can_be_repeated(self):
        name = self._store().name
        doc = self._answer(name, "KABUL", error=frappe.ValidationError("Entegratör hatası (10002)"))
        self.assertEqual((doc.status, doc.answer), ("Alındı", None))
        self.assertIn("10002", doc.answer_error)
        self.assertEqual(self._answer(name, "KABUL").status, "Kabul Edildi")

    def test_answered_invoice_is_not_answered_again(self):
        name = self._store().name
        self._answer(name, "KABUL")
        with self.assertRaises(frappe.ValidationError):
            received.answer_invoice(name, "RED", "Geç fark edildi")

    def test_only_commercial_invoice_within_eight_days(self):
        basic = self._store(profile_id="TEMELFATURA").name
        with self.assertRaises(frappe.ValidationError):
            received.answer_invoice(basic, "KABUL")
        late = self._store(received_on=add_days(now_datetime(), -9)).name
        with self.assertRaises(frappe.ValidationError):
            received.answer_invoice(late, "KABUL")
        self.enqueue.assert_not_called()


class TestErpnextDocuments(ReceivedCase):
    def test_purchase_invoice_is_made_once_linked_and_followed(self):
        doc = self._store(profile_id="TEMELFATURA")  # answers nothing, so nothing waits (trebelge.rejections)
        frappe.db.set_value(received.DOCTYPE, doc.name, "supplier", frappe.get_all("Supplier", pluck="name", limit=1)[0])
        with patch("trebelge.incoming_purchase.purchase_invoice_from_ubl", return_value=frappe._dict(name="ACC-PINV-TEST-1")) as make:
            self.assertEqual(received.make_purchase_invoice(doc.name), "ACC-PINV-TEST-1")
        make.assert_called_once()
        chosen = {line.ubl_line: line.item_tax_template for line in frappe.get_doc(received.DOCTYPE, doc.name).lines}
        self.assertEqual(make.call_args.kwargs["templates"], chosen)  # the user's choice per line goes to the PI
        self.assertEqual(frappe.db.get_value(received.DOCTYPE, doc.name, ["purchase_invoice", "erp_status"]), ("ACC-PINV-TEST-1", "Taslak"))

        pi = frappe._dict(doctype="Purchase Invoice", name="ACC-PINV-TEST-1")
        received.on_submit(pi)
        self.assertEqual(frappe.db.get_value(received.DOCTYPE, doc.name, "erp_status"), "İşlendi")
        received.on_cancel(pi)
        self.assertEqual(frappe.db.get_value(received.DOCTYPE, doc.name, "erp_status"), "İşlenmedi")
        received.on_trash(pi)
        self.assertEqual(frappe.db.get_value(received.DOCTYPE, doc.name, ["purchase_invoice", "erp_status"]), (None, "İşlenmedi"))

    def test_unmatched_sender_is_explained(self):
        doc = self._store(profile_id="TEMELFATURA")
        with self.assertRaisesRegex(frappe.ValidationError, SENDER):
            received.make_purchase_invoice(doc.name)

    def test_nothing_is_made_while_our_answer_is_awaited(self):
        doc = self._store()  # TICARIFATURA, just received
        with self.assertRaisesRegex(frappe.ValidationError, "yanıt bekliyor"):
            received.make_purchase_invoice(doc.name)

    def test_return_is_not_a_purchase(self):
        doc = self._store(invoice_type_code="IADE")
        with self.assertRaises(frappe.ValidationError):
            received.make_purchase_invoice(doc.name)


class TestFetch(ReceivedCase):
    def test_fetch_asks_the_companys_integrator_for_every_type(self):
        received.fetch_now(self.company)
        self.assertEqual(
            [c.args for c in self.integrator.fetch_incoming.call_args_list], [("e-Fatura",), ("e-İrsaliye",), ("İrsaliye Yanıtı",)]
        )

    def test_fetch_needs_read_permission(self):
        frappe.set_user("Guest")
        self.addCleanup(frappe.set_user, "Administrator")
        with self.assertRaises(frappe.PermissionError):
            received.fetch_now(self.company)


def _only(name: str):
    """frappe.get_all that lists only ``name`` of the received records (everything else as it is)."""
    get_all = frappe.get_all

    def found(doctype, *args, **kwargs):
        return [name] if doctype == received.DOCTYPE else get_all(doctype, *args, **kwargs)

    return found


class TestReread(ReceivedCase):
    """A UBL record stored by an older reader is read again from its received record's XML, in place."""

    def test_what_an_older_reader_missed_is_filled_and_nothing_is_lost(self):
        from trebelge.reread import reread_received

        doc = self._store()
        invoice = frappe.get_doc("UBL TR Invoice", doc.ubl_invoice)
        line_names = [row.invoiceline for row in invoice.invoicelinesummary]
        first_line = line_names[0]
        # What an older reader left out, and a legacy value the current reader never writes.
        self.assertTrue(invoice.despatchdocumentreference)
        frappe.db.delete(
            invoice.meta.get_field("despatchdocumentreference").options,
            {"parenttype": "UBL TR Invoice", "parent": invoice.name, "parentfield": "despatchdocumentreference"},
        )
        frappe.db.set_value("UBL TR Invoice", invoice.name, {"lineextensionamount": 0, "accountingcost": "eski değer"})
        frappe.db.set_value("UBL TR InvoiceLine", first_line, "invoicedquantity", 0)
        lines_before = frappe.db.count("UBL TR InvoiceLine")

        changed = reread_received(doc.name)

        invoice.reload()
        self.assertIn("despatchdocumentreference", changed["UBL TR Invoice"])
        self.assertIn("lineextensionamount", changed["UBL TR Invoice"])
        self.assertTrue(any(field.endswith(".invoicedquantity") for field in changed["UBL TR Invoice"]))
        self.assertEqual(len(invoice.despatchdocumentreference), 1)
        self.assertEqual(sorted(changed["UBL TR Invoice"]), sorted(["despatchdocumentreference", "lineextensionamount", "invoicelinesummary[1].invoicedquantity"]))
        self.assertTrue(invoice.lineextensionamount)
        self.assertEqual(invoice.accountingcost, "eski değer")  # kept: the reader does not write it
        self.assertEqual([row.invoiceline for row in invoice.invoicelinesummary], line_names)  # same line records
        self.assertTrue(frappe.db.get_value("UBL TR InvoiceLine", first_line, "invoicedquantity"))
        self.assertEqual(frappe.db.get_value(received.DOCTYPE, doc.name, "ubl_invoice"), invoice.name)

        lines_now = frappe.db.count("UBL TR InvoiceLine")
        self.assertEqual(reread_received(doc.name), {"UBL TR Invoice": []})  # read again: nothing new
        self.assertEqual(frappe.db.count("UBL TR InvoiceLine"), lines_now)  # and nothing left behind
        self.assertGreaterEqual(lines_now, lines_before)

    def test_a_record_that_cannot_be_read_again_is_logged_and_left(self):
        from trebelge.reread import reread_all_received

        doc = self._store()
        # Only this record (not every received record on the site), and nothing committed.
        with (
            patch("trebelge.reread.build_in_memory", side_effect=ValueError("bozuk")),
            patch("trebelge.reread.frappe.get_all", side_effect=_only(doc.name)),
            patch("trebelge.reread.frappe.db.commit"),
        ):
            counts = reread_all_received()
        self.assertEqual(counts["records"], 1)
        self.assertGreaterEqual(counts["failed"], 1)
        self.assertEqual(frappe.db.get_value(received.DOCTYPE, doc.name, "ubl_invoice"), doc.ubl_invoice)

