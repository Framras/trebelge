"""Received e-İrsaliye and İrsaliye Yanıtı (trebelge.received), through a fake integrator."""

from __future__ import annotations

import uuid as uuidlib
from unittest.mock import patch

import frappe
from frappe.utils import now_datetime

from trebelge import received
from trebelge.gib_validation import GIB_DIR
from trebelge.tests.test_received import SAMPLE_UUID, SENDER, ReceivedCase

DESPATCH = (GIB_DIR / "samples" / "ubltr" / "Irsaliye-Ornek1.xml").read_bytes()
DESPATCH_ID = "GIB2016000000011"


class DespatchCase(ReceivedCase):
    def _despatch(self, content: bytes = DESPATCH):
        uuid = str(uuidlib.uuid4()).upper()
        listed = {
            "uuid": uuid,
            "number": DESPATCH_ID,
            "issue_date": "2016-01-05",
            "despatch_date": "2016-01-05",
            "sender": SENDER,
            "profile_id": "TEMELIRSALIYE",
            "received_on": now_datetime(),
        }
        return received.store_despatch(self.company, "fake", content.replace(SAMPLE_UUID, uuid.encode()), listed)


class TestStoreDespatch(DespatchCase):
    def test_despatch_is_kept_under_its_ettn_with_lines_preset_as_received(self):
        doc = self._despatch()

        self.assertEqual(doc.name, doc.uuid)
        self.assertEqual((doc.document_type, doc.status, doc.integrator, doc.invoice_number), ("e-İrsaliye", "Alındı", "fake", DESPATCH_ID))
        self.assertEqual(doc.ubl_despatch, doc.uuid)
        self.assertTrue(doc.despatch_lines)
        self.assertTrue(all(line.received_qty == line.delivered_qty for line in doc.despatch_lines))
        self.assertTrue(
            frappe.db.exists("File", {"attached_to_doctype": received.DOCTYPE, "attached_to_name": doc.name, "file_name": f"{DESPATCH_ID}.xml"})
        )
        self.assertTrue(received.is_stored(doc.uuid))

    def test_unreadable_despatch_is_kept_with_its_xml(self):
        doc = self._despatch(DESPATCH.replace(b"<cbc:ProfileID>", b"<cbc:Broken>", 1))
        self.assertEqual(doc.status, "Okunamadı")
        self.assertTrue(doc.error)
        self.assertFalse(doc.despatch_lines)

    def test_rejection_needs_a_reason(self):
        doc = self._despatch()
        doc.despatch_lines[0].rejected_qty = 1
        with self.assertRaises(frappe.ValidationError):
            doc.save()


class TestReceiptAdvice(DespatchCase):
    """Our answer (İrsaliye Yanıtı) to a received e-İrsaliye, sent through the integrator."""

    def setUp(self):
        super().setUp()
        enqueue = patch("trebelge.received.frappe.enqueue")
        enqueue.start()
        self.addCleanup(enqueue.stop)
        for target, value in (
            ("trebelge.series.get_series", frappe._dict(prefix="IRY")),
            ("trebelge.series.placeholder", "IRY2026000000000"),
            ("trebelge.integrators.may_send", True),
            # The writer and GİB's validation have their own tests (test_outgoing_receipt_advice).
            ("trebelge.outgoing.receipt_advice.make_ubl_receipt", "RECEIPT-ETTN"),
            ("trebelge.outgoing.receipt_xml.receipt_xml", "<ReceiptAdvice>Ambalaj hasarlı</ReceiptAdvice>".encode()),
            ("trebelge.outgoing.invoice_xml.validate_unsigned", ([], None)),
        ):
            patcher = patch(target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        settings = patch(
            "trebelge.received.frappe.db.get_value",
            side_effect=self._settings_value,
        )
        self._get_value = frappe.db.get_value
        settings.start()
        self.addCleanup(settings.stop)
        self.integrator.send_receipt_advice.return_value = "IRY2026000000003"

    def _settings_value(self, doctype, *args, **kwargs):
        if doctype == "TR GIB eBelge Company Settings":
            return frappe._dict(integrator="fake", eirsaliye_sender_alias="urn:mail:irsaliyegb@test")
        return self._get_value(doctype, *args, **kwargs)

    def test_answer_with_a_rejected_line_goes_through_the_integrator(self):
        doc = self._despatch()
        line = doc.despatch_lines[0]
        line.update({"received_qty": line.delivered_qty - 1, "rejected_qty": 1, "reject_reason": "Ambalaj hasarlı"})
        doc.save()

        self.assertEqual(received.send_receipt_advice(doc.name), "Yanıt Kuyrukta")
        received.process_receipt_advice(doc.name)

        doc.reload()
        self.assertEqual((doc.status, doc.receipt_number, doc.answer_error), ("Yanıtlandı", "IRY2026000000003", None))
        outgoing = self.integrator.send_receipt_advice.call_args.args[0]
        self.assertEqual((outgoing.document_type, outgoing.prefix, outgoing.receiver_tax_id), ("İrsaliye Yanıtı", "IRY", SENDER))
        self.assertEqual(outgoing.sender_alias, "urn:mail:irsaliyegb@test")
        self.assertEqual((outgoing.ettn, doc.receipt_uuid), ("RECEIPT-ETTN", "RECEIPT-ETTN"))
        self.assertTrue(frappe.db.exists("File", {"attached_to_doctype": received.DOCTYPE, "attached_to_name": doc.name, "file_name": "IRY2026000000003.xml"}))

    def test_failed_answer_can_be_repeated_and_lines_lock_after_answer(self):
        doc = self._despatch()
        self.integrator.send_receipt_advice.side_effect = frappe.ValidationError("entegratör hatası 10002")
        received.send_receipt_advice(doc.name)
        received.process_receipt_advice(doc.name)
        doc.reload()
        self.assertEqual(doc.status, "Alındı")
        self.assertIn("10002", doc.answer_error)

        self.integrator.send_receipt_advice.side_effect = None
        received.send_receipt_advice(doc.name)
        received.process_receipt_advice(doc.name)
        doc.reload()
        self.assertEqual(doc.status, "Yanıtlandı")
        doc.despatch_lines[0].short_qty = 1
        with self.assertRaises(frappe.ValidationError):
            doc.save()
        with self.assertRaises(frappe.ValidationError):
            received.send_receipt_advice(doc.name)

    def test_only_a_received_despatch_is_answered(self):
        doc = self._store()
        with self.assertRaises(frappe.ValidationError):
            received.send_receipt_advice(doc.name)


class TestPurchaseReceipt(DespatchCase):
    def test_purchase_receipt_is_made_once_linked_and_followed(self):
        doc = self._despatch()
        # Answered: nothing is made before our İrsaliye Yanıtı (trebelge.rejections).
        frappe.db.set_value(received.DOCTYPE, doc.name, {"supplier": frappe.get_all("Supplier", pluck="name", limit=1)[0], "status": "Yanıtlandı"})
        with patch("trebelge.incoming_purchase.purchase_receipt_from_ubl", return_value=frappe._dict(name="MAT-PRE-TEST-1")) as make:
            self.assertEqual(received.make_purchase_receipt(doc.name), "MAT-PRE-TEST-1")
        rows = make.call_args.args[3]
        self.assertEqual(len(rows), len(doc.despatch_lines))
        self.assertEqual(frappe.db.get_value(received.DOCTYPE, doc.name, ["purchase_receipt", "erp_status"]), ("MAT-PRE-TEST-1", "Taslak"))

        pr = frappe._dict(doctype="Purchase Receipt", name="MAT-PRE-TEST-1")
        received.on_submit(pr)
        self.assertEqual(frappe.db.get_value(received.DOCTYPE, doc.name, "erp_status"), "İşlendi")
        received.on_trash(pr)
        self.assertEqual(frappe.db.get_value(received.DOCTYPE, doc.name, ["purchase_receipt", "erp_status"]), (None, "İşlenmedi"))

    def test_rejected_quantity_needs_a_warehouse(self):
        doc = self._despatch()
        frappe.db.set_value(received.DOCTYPE, doc.name, "supplier", frappe.get_all("Supplier", pluck="name", limit=1)[0])
        doc.reload()
        doc.despatch_lines[0].update({"rejected_qty": 1, "reject_reason": "kırık"})
        doc.save()
        frappe.db.set_value(received.DOCTYPE, doc.name, "status", "Yanıtlandı")
        with self.assertRaisesRegex(frappe.ValidationError, "red deposu"):
            received.make_purchase_receipt(doc.name)

    def test_nothing_is_made_before_our_answer(self):
        doc = self._despatch()
        with self.assertRaisesRegex(frappe.ValidationError, "yanıt bekliyor"):
            received.make_purchase_receipt(doc.name)


class TestReceivedReceiptAdvice(DespatchCase):
    """A receiver's answer to an e-İrsaliye we sent: kept, and shown on our sending record."""

    def _answer(self, first: dict, despatch_uuid: str | None = None):
        """The answer to a despatch: ``first`` for its first line, the others fully received."""
        from trebelge.outgoing.receipt_advice import make_ubl_receipt
        from trebelge.outgoing.receipt_xml import receipt_xml

        despatch = self._despatch()  # trebelge's writer answers a despatch it holds
        lines = [first] + [{"line_id": line.line_id, "received": line.delivered_qty} for line in despatch.despatch_lines[1:]]
        # The answering party (here the despatch's customer, not the test company and its address).
        customer = frappe.db.get_value("UBL TR Despatch Advice", despatch.ubl_despatch, "deliverycustomerparty")
        # GİB's sample names the country without its code.
        for field in ("deliverycustomerparty", "despatchsupplierparty"):
            party = frappe.db.get_value("UBL TR Despatch Advice", despatch.ubl_despatch, field)
            frappe.db.set_value("UBL TR Address", frappe.db.get_value("UBL TR Party", party, "postaladdress"), "country", "TR")
        party = patch("trebelge.outgoing.receipt_advice._supplier_party", return_value=customer)
        party.start()
        self.addCleanup(party.stop)
        sent = frappe.get_doc(
            {
                "doctype": received.SENT,
                "company": self.company,
                "document_type": "e-İrsaliye",
                "status": "Gönderildi",
                "ettn": despatch.uuid,
                "invoice_number": DESPATCH_ID,
            }
        ).insert(ignore_permissions=True)
        name = make_ubl_receipt(despatch.ubl_despatch, "IRY2026000000007", self.company, lines)
        uuid = str(uuidlib.uuid4()).upper()
        xml = receipt_xml(name).replace(name.encode(), uuid.encode())
        doc = received.store_receipt(
            self.company,
            "fake",
            xml,
            {
                "uuid": uuid,
                "number": "IRY2026000000007",
                "sender": "9876543210",
                "despatch_uuid": despatch_uuid if despatch_uuid is not None else despatch.uuid,
                "despatch_number": DESPATCH_ID,
            },
        )
        return doc, sent

    def test_partial_answer_is_kept_and_shown_on_the_sending_record(self):
        doc, sent = self._answer({"line_id": "1", "received": 1, "rejected": 1, "reject_reason": "Ambalaj hasarlı"})

        self.assertEqual(doc.name, doc.uuid)
        self.assertEqual((doc.document_type, doc.result, doc.sent_record), ("İrsaliye Yanıtı", "Kısmi Kabul", sent.name), doc.error)
        self.assertEqual(doc.receipt_lines[0].reject_reason, "Ambalaj hasarlı")
        self.assertEqual(frappe.db.get_value(received.SENT, sent.name, ["receipt", "receipt_result"]), (doc.name, "Kısmi Kabul"))

    def test_matched_by_number_without_uuid(self):
        doc, sent = self._answer({"line_id": "1", "received": 1}, despatch_uuid="")
        self.assertEqual(doc.sent_record, sent.name)

    def test_result(self):
        self.assertEqual(received.receipt_result([{"received_qty": 0}]), "Red")
        self.assertEqual(received.receipt_result([{"received_qty": 1, "short_qty": 1}]), "Kısmi Kabul")
        self.assertEqual(received.receipt_result([{"received_qty": 1}]), "Tam Kabul")
