# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""The buyer's Uygulama Yanıtı to our sent document stays as a received e-Belge of its own, linked both
ways with the sending record (user, 18 December 2026)."""

import uuid
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from trebelge import received, sending


def _response(code: str, answer_uuid: str, note: str = "Fiyat hatalı") -> bytes:
    return f"""<ApplicationResponse xmlns="urn:oasis:names:specification:ubl:schema:xsd:ApplicationResponse-2"
 xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
 xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
 <cbc:ProfileID>TEMELFATURA</cbc:ProfileID><cbc:ID>UYR2026000000001</cbc:ID><cbc:UUID>{answer_uuid}</cbc:UUID>
 <cbc:IssueDate>2026-12-17</cbc:IssueDate><cbc:Note>{note}</cbc:Note>
 <cac:SenderParty><cac:PartyIdentification><cbc:ID schemeID="VKN">1111111114</cbc:ID></cac:PartyIdentification></cac:SenderParty>
 <cac:DocumentResponse><cac:Response><cbc:ResponseCode>{code}</cbc:ResponseCode></cac:Response></cac:DocumentResponse>
</ApplicationResponse>""".encode()


class TestBuyerResponse(IntegrationTestCase):
    def _record(self, status: str):
        record = frappe.get_doc(
            {
                "doctype": sending.RECORD,
                "company": frappe.db.get_value("Company", {}),
                "integrator": "deneme",
                "document_type": "e-Fatura",
                "profile_id": "TICARIFATURA",
                "status": status,
                "invoice_number": "DGR2026000000098",
                "ettn": str(uuid.uuid4()).upper(),
                "sent_at": frappe.utils.now_datetime(),
            }
        )
        record.name = record.ettn
        record.db_insert()
        return record

    def test_a_rejection_stays_as_a_received_ebelge(self):
        record = self._record("Reddedildi")
        answer = str(uuid.uuid4()).upper()
        sending._keep_buyer_response(record, _response("RED", answer))
        sending._keep_buyer_response(record, _response("RED", answer))  # once

        kept = frappe.get_doc(received.DOCTYPE, answer)
        self.assertEqual((kept.document_type, kept.result, kept.sent_record), ("Uygulama Yanıtı", "Red", record.name))
        self.assertEqual((kept.referenced_ettn, kept.invoice_number), (record.ettn, "UYR2026000000001"))
        self.assertIsNone(kept.answer_state)  # nothing for us to answer
        self.assertEqual(frappe.db.get_value(sending.RECORD, record.name, "buyer_response"), answer)
        files = frappe.get_all("File", filters={"attached_to_doctype": received.DOCTYPE, "attached_to_name": answer}, pluck="file_name")
        self.assertEqual(files, ["UYR2026000000001.xml"])
        self.assertEqual(frappe.db.count(received.DOCTYPE, {"sent_record": record.name}), 1)

    def test_not_before_an_answer(self):
        record = self._record("Tamamlandı")
        answer = str(uuid.uuid4()).upper()
        sending._keep_buyer_response(record, _response("KABUL", answer))
        self.assertFalse(frappe.db.exists(received.DOCTYPE, answer))

    def test_the_status_check_fetches_a_missing_answer_again(self):
        # Live, 18.12.2026: the first fetches failed after the record turned "Reddedildi", which the
        # status check no longer asks about; the answer is asked for again until it is kept.
        record = self._record("Reddedildi")
        answer = str(uuid.uuid4()).upper()
        integrator = MagicMock()
        integrator.invoice_status.return_value = MagicMock(response_xml=_response("RED", answer))
        with patch.object(sending, "_load", return_value=integrator):
            sending.check_open()
            self.assertEqual(frappe.db.get_value(sending.RECORD, record.name, "buyer_response"), answer)
            self.assertEqual(frappe.db.get_value(sending.RECORD, record.name, "status"), "Reddedildi")
            frappe.db.set_value(sending.RECORD, record.name, "checked_at", None)
            sending.check_open()  # kept: not asked again
        mine = [c for c in integrator.invoice_status.call_args_list if record.ettn in c.args]
        self.assertEqual(len(mine), 1)
