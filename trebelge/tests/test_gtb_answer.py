"""S2 rest: GTB's Uygulama Yanıtı to an export invoice (Gümrük İşlemleri Kılavuzu 3.2.2) is read into
the sending record, and its customs declaration follows to the Sales Invoice."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import ebelge_status, sending
from trebelge.integrators import Status
from trebelge.outgoing import export


def _answer(code="KABUL", profile="IHRACAT", ids=(("GTB_REFNO", "16545419880849000000392"),
            ("GTB_GCB_TESCILNO", "00060200EX000293"), ("GTB_FIILI_IHRACAT_TARIHI", "2015-08-03")),
            note="Belge GTB tarafından onaylanmıştır."):
    parties = "".join(f'<cac:PartyIdentification><cbc:ID schemeID="{s}">{v}</cbc:ID></cac:PartyIdentification>' for s, v in ids)
    return f"""<ApplicationResponse xmlns="urn:oasis:names:specification:ubl:schema:xsd:ApplicationResponse-2"
 xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
 xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
 <cbc:ProfileID>{profile}</cbc:ProfileID><cbc:Note>{note}</cbc:Note>
 <cac:SenderParty>{parties}</cac:SenderParty>
 <cac:DocumentResponse><cac:Response><cbc:ResponseCode>{code}</cbc:ResponseCode></cac:Response></cac:DocumentResponse>
</ApplicationResponse>""".encode()


class TestAnswer(UnitTestCase):
    def test_kabul(self):
        self.assertEqual(export.answer_details(_answer()), {
            "gtb_refno": "16545419880849000000392", "gcb_tescil_no": "00060200EX000293",
            "fiili_ihracat_tarihi": "2015-08-03", "answer": "KABUL", "note": "Belge GTB tarafından onaylanmıştır."})

    def test_red_and_other_documents(self):
        red = export.answer_details(_answer("RED", ids=(("VKN", "1460415308"),), note="GTİP hatalı"))
        self.assertEqual(red, {"answer": "RED", "note": "GTİP hatalı"})
        self.assertEqual(export.answer_details(_answer(profile="TICARIFATURA")), {})
        self.assertEqual(export.answer_details(b"not xml"), {})
        self.assertEqual(export.answer_details(None), {})

    def test_export_date(self):
        self.assertEqual(export.export_date("2015-8-3"), "2015-08-03")
        self.assertEqual(export.export_date("03.08.2015"), "2015-08-03")
        self.assertEqual(export.export_date("2015-08-03T00:00:00"), "2015-08-03")
        self.assertEqual(export.export_date("2015-02-30"), "2015-02-30")  # not a date: kept as given
        self.assertIsNone(export.export_date(""))


class TestDetails(UnitTestCase):
    def test_from_the_xml_and_the_integrator(self):
        doc = frappe._dict(profile_id="IHRACAT")
        status = Status("Kabul Edildi", details={"gtb_refno": "R1", "fiili_ihracat_tarihi": "04.08.2015"}, response_xml=_answer())
        self.assertEqual(sending._details(doc, status), {
            "gtb_refno": "R1", "gcb_tescil_no": "00060200EX000293", "fiili_ihracat_tarihi": "2015-08-04"})

    def test_red_reason(self):
        doc = frappe._dict(profile_id="IHRACAT")
        status = Status("Reddedildi", response_xml=_answer("RED", ids=(), note="GTİP hatalı"))
        self.assertEqual(sending._details(doc, status), {"status_description": "GTİP hatalı"})
        status.description = "integrator text"
        self.assertEqual(sending._details(doc, status), {})

    def test_not_an_export_invoice(self):
        status = Status("Kabul Edildi", response_xml=_answer())
        self.assertEqual(sending._details(frappe._dict(profile_id="TICARIFATURA"), status), {})


class TestOnTheInvoice(UnitTestCase):
    def test_follows_without_clearing(self):
        meta = frappe.get_meta("Sales Invoice")
        self.assertEqual(meta.get_field("fiili_ihracat_tarihi").fieldtype, "Date")
        record = frappe._dict(gcb_tescil_no="00060200EX000293", fiili_ihracat_tarihi="2015-08-03",
                              meta=frappe._dict(has_field=lambda field: True))
        with patch.object(frappe.db, "get_value", return_value=frappe._dict()), patch.object(frappe.db, "set_value") as set_value:
            ebelge_status.set_customs("Sales Invoice", "SI-1", record)
        values = set_value.call_args.args[2]
        self.assertEqual((values["gcb_tescil_no"], str(values["fiili_ihracat_tarihi"])), ("00060200EX000293", "2015-08-03"))
        record.update(gcb_tescil_no=None, fiili_ihracat_tarihi="2015-02-30")  # nothing to clear, not a date
        with patch.object(frappe.db, "set_value") as set_value:
            ebelge_status.set_customs("Sales Invoice", "SI-1", record)
        set_value.assert_not_called()


class TestPolling(UnitTestCase):
    def test_export_invoice_asked_until_gtb_answers(self):
        rows = [frappe._dict(name=n, status="Tamamlandı", profile_id=p, document_type="e-Fatura")
                for n, p in (("E", "IHRACAT"), ("T", "TICARIFATURA"), ("B", "TEMELFATURA"))]
        # The second list, by name only: answered invoices whose Uygulama Yanıtı is not kept yet.
        records = lambda _doctype, **kwargs: [] if kwargs.get("pluck") else rows  # noqa: E731
        with patch.object(frappe, "get_all", side_effect=records), patch.object(sending, "refresh") as refresh:
            sending.check_open()
        self.assertEqual([c.args[0] for c in refresh.call_args_list], ["E", "T"])


class TestBuyerResponse(UnitTestCase):
    """Any profile: the buyer's reason of a RED comes from their Uygulama Yanıtı."""

    def test_reason_of_a_commercial_red(self):
        xml = _answer("RED", profile="TICARIFATURA", ids=(), note="Fiyat hatalı")
        self.assertEqual(sending.buyer_reason(xml), "Fiyat hatalı")
        self.assertIsNone(sending.buyer_reason(b"not xml"))
        doc = frappe._dict(profile_id="TICARIFATURA")
        details = sending._details(doc, Status("Reddedildi", description="Alıcı reddetti", response_xml=xml))
        self.assertIn("Fiyat hatalı", details["status_description"])
        self.assertIn("Alıcı reddetti", details["status_description"])
        # already in the integrator's text: not repeated
        self.assertNotIn("status_description", sending._details(doc, Status("Reddedildi", description="Fiyat hatalı", response_xml=xml)))
