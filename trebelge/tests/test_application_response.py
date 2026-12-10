# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase
from lxml import etree

from trebelge import received, sending, sent_answers
from trebelge.gib_validation import GIB_DIR
from trebelge.integrators import Integrator, Status
from trebelge.outgoing.application_response import application_response_xml
from trebelge.outgoing.invoice_xml import validate_unsigned

INVOICE = (GIB_DIR / "samples" / "TicariFaturaOrnegi.xml").read_bytes()
NS = {"a": "urn:oasis:names:specification:ubl:schema:xsd:ApplicationResponse-2",
      "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
      "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"}


def _records(answer: str, description: str | None) -> dict:
    """An answer as its UBL TR records, in memory."""
    doc = lambda doctype, **values: frappe.get_doc({"doctype": doctype, **values})  # noqa: E731
    return {
        ("UBL TR Application Response", "ETTN-1"): doc(
            "UBL TR Application Response", ublversionid="2.1", customizationid="TR1.2", profileid="TICARIFATURA",
            id="UYG2026000000001", uuid="9A8B7C6D-1111-4222-8333-444455556666", issuedate="2026-12-10",
            issuetime="10:00:00", senderparty="P1", documentresponse="DR1",
        ),
        ("UBL TR Party", "P1"): doc(
            "UBL TR Party", partyname="Alıcı A.Ş.", postaladdress="A1", taxschemename="Bornova",
            partyidentification=[{"id": "1234567890", "schemeid": "VKN"}],
        ),
        ("UBL TR Address", "A1"): doc("UBL TR Address", citysubdivisionname="Bornova", cityname="İzmir", country="TR"),
        ("UBL TR Country", "TR"): doc("UBL TR Country", identificationcode="TR", countryname="Türkiye"),
        ("UBL TR DocumentResponse", "DR1"): doc("UBL TR DocumentResponse", response="R1", documentreference="REF1"),
        ("UBL TR Response", "R1"): doc(
            "UBL TR Response", referenceid="9A8B7C6D-1111-4222-8333-444455556666", responsecode=answer,
            description=[{"note": description}] if description else [],
        ),
        ("UBL TR DocumentReference", "REF1"): doc(
            "UBL TR DocumentReference", id="F47AC10B-58CC-4372-A567-0E02B2C3D479", issuedate="2009-01-05",
            documenttypecode="FATURA", documenttype="FATURA",
        ),
    }


class TestApplicationResponseXml(UnitTestCase):
    """Our KABUL / RED passes GİB's XSD and schematron (the signature is the integrator's)."""

    def _xml(self, answer: str, description: str | None = None) -> bytes:
        records = _records(answer, description)
        get_doc = frappe.get_doc

        def get(doctype, name=None, *args, **kwargs):
            return records.get((doctype, name)) or get_doc(doctype, name, *args, **kwargs)

        with patch("frappe.get_doc", side_effect=get):
            return application_response_xml("ETTN-1", INVOICE, get=get)

    def test_valid_for_gib(self):
        for answer, description in (("KABUL", None), ("RED", "Fiyat farkı")):
            with self.subTest(answer):
                errors, expected = validate_unsigned(self._xml(answer, description), "TICARIFATURA")
                self.assertEqual([e.message for e in errors], [])
                self.assertTrue(all("ExtensionContent" in e.message for e in expected))  # the signature's place

    def test_content(self):
        root = etree.fromstring(self._xml("RED", "Fiyat farkı"))
        text = lambda path: root.findtext(path, namespaces=NS)  # noqa: E731
        self.assertEqual(text("cac:DocumentResponse/cac:Response/cbc:ResponseCode"), "RED")
        self.assertEqual(text("cac:DocumentResponse/cac:Response/cbc:Description"), "Fiyat farkı")
        self.assertEqual(text("cac:DocumentResponse/cac:DocumentReference/cbc:ID"), "F47AC10B-58CC-4372-A567-0E02B2C3D479")
        self.assertEqual(text("cac:SenderParty/cac:PartyIdentification/cbc:ID"), "1234567890")
        seller = etree.fromstring(INVOICE).findtext(
            "cac:AccountingSupplierParty/cac:Party/cac:PartyIdentification/cbc:ID", namespaces=NS
        )
        self.assertEqual(text("cac:ReceiverParty/cac:PartyIdentification/cbc:ID"), seller)  # copied from the invoice


class Builds(Integrator):
    def send_application_response(self, outgoing):
        return "UYG2026000000001"

    def answer_status(self, document_type, ettn):
        return Status(status="Tamamlandı", code="1300")


class Forwards(Integrator):
    def answer_invoice(self, ettn, answer, description):
        pass


class TestSendingAnswers(UnitTestCase):
    """The integrator decides the path: our own answer when it can send one, else its own."""

    def _send(self, integrator):
        doc = MagicMock(status="Yanıt Kuyrukta", answer="KABUL", answer_description=None, uuid="INV-ETTN", ubl_invoice="INV")
        get_doc = frappe.get_doc
        with (
            patch("frappe.get_doc", side_effect=lambda doctype, *a, **k: doc if doctype == received.DOCTYPE else get_doc(doctype, *a, **k)),
            patch("trebelge.integrators.integrator_by_id", return_value=integrator),
            patch.object(received, "_send_application_response") as own,
            patch.object(type(integrator), "answer_invoice", create=True) as forwarded,
        ):
            received.send_answer("R-1")
        return doc, own, forwarded

    def test_own_answer_when_the_integrator_sends_one(self):
        doc, own, forwarded = self._send(Builds("C"))
        own.assert_called_once()
        forwarded.assert_not_called()
        self.assertEqual(doc.update.call_args.args[0]["status"], "Kabul Edildi")

    def test_integrators_answer_otherwise(self):
        _doc, own, forwarded = self._send(Forwards("C"))
        own.assert_not_called()
        forwarded.assert_called_once_with("INV-ETTN", "KABUL", None)

    def test_status_of_a_sent_answer(self):
        doc = MagicMock(document_type="Uygulama Yanıtı", ettn="ETTN-1")
        sent_answers.refresh(doc, Builds("C"))
        self.assertEqual(doc.update.call_args.args[0]["status"], "Tamamlandı")
        doc = MagicMock(document_type="Uygulama Yanıtı", ettn="ETTN-1")
        sent_answers.refresh(doc, Forwards("C"))  # no answer_status: only the time it was asked
        doc.update.assert_not_called()
        doc.db_set.assert_called_once()

    def test_refresh_routes_answers(self):
        doc = MagicMock(document_type="İrsaliye Yanıtı", integrator="x", company="C", status="Gönderildi")
        get_doc = frappe.get_doc
        with (
            patch("frappe.get_doc", side_effect=lambda doctype, *a, **k: doc if doctype == sending.RECORD else get_doc(doctype, *a, **k)),
            patch.object(sending, "_load", return_value=Builds("C")),
            patch.object(sent_answers, "refresh") as refresh,
            patch.object(sending, "_attach_pdf") as attach_pdf,
        ):
            sending.refresh("ETTN-1")
        refresh.assert_called_once()
        attach_pdf.assert_not_called()
