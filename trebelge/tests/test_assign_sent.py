# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import io
import json
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import assign_sent, sent

CUSTOM_DIR = Path(__file__).resolve().parents[1] / "trebelge" / "custom"
NS = (
    'xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" '
    'xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"'
)
OURS, CUSTOMER = "1234567890", "9876543210"


def party(tax_id: str, scheme: str = "VKN") -> str:
    return f'<cac:Party><cac:PartyIdentification><cbc:ID schemeID="{scheme}">{tax_id}</cbc:ID></cac:PartyIdentification></cac:Party>'


def invoice(number="ABC2025000000001", ettn="aaaa-1", sender=OURS, customer=CUSTOMER, profile="TICARIFATURA") -> bytes:
    return (
        f'<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2" {NS}>'
        f"<cbc:ProfileID>{profile}</cbc:ProfileID><cbc:ID>{number}</cbc:ID><cbc:UUID>{ettn}</cbc:UUID>"
        f"<cac:AccountingSupplierParty>{party(sender)}</cac:AccountingSupplierParty>"
        f"<cac:AccountingCustomerParty>{party(customer, 'TCKN' if len(customer) == 11 else 'VKN')}</cac:AccountingCustomerParty>"
        "</Invoice>"
    ).encode()


def despatch(number="IRS2025000000001", ettn="bbbb-1") -> bytes:
    return (
        f'<DespatchAdvice xmlns="urn:oasis:names:specification:ubl:schema:xsd:DespatchAdvice-2" {NS}>'
        f"<cbc:ProfileID>TEMELIRSALIYE</cbc:ProfileID><cbc:ID>{number}</cbc:ID><cbc:UUID>{ettn}</cbc:UUID>"
        f"<cac:DespatchSupplierParty>{party(OURS)}</cac:DespatchSupplierParty>"
        f"<cac:DeliveryCustomerParty>{party(CUSTOMER)}</cac:DeliveryCustomerParty>"
        "</DespatchAdvice>"
    ).encode()


def row(name="ACC-SINV-1", docstatus=1, customer_tax_id=CUSTOMER, company_tax_id=OURS, ettn=None):
    return frappe._dict(name=name, docstatus=docstatus, customer_tax_id=customer_tax_id, company="Şirket", company_tax_id=company_tax_id, ebelge_ettn=ettn)


class FakeDoc:
    def __init__(self, **values):
        self.__dict__.update(values)
        self.saved = False

    def get(self, field, default=None):
        return self.__dict__.get(field, default)

    def set(self, field, value):
        self.__dict__[field] = value

    def check_permission(self, ptype=None):
        pass

    def save(self):
        self.saved = True

    def add_comment(self, *args):
        pass


class TestGönderilmişEşleştirme(UnitTestCase):
    def test_reads_number_ettn_profile_and_both_tax_ids(self):
        read = assign_sent._read(invoice(customer="12345678901"))
        self.assertEqual(
            (read["doctype"], read["field"], read["number"], read["ettn"], read["profile"]),
            ("Sales Invoice", "fatura_no", "ABC2025000000001", "AAAA-1", "TICARIFATURA"),
        )
        self.assertEqual((read["sender"], read["customer"]), ({OURS}, {"12345678901"}))
        read = assign_sent._read(despatch())
        self.assertEqual((read["doctype"], read["field"], read["customer"]), ("Delivery Note", "custom_irsaliye_no", {CUSTOMER}))
        self.assertIsInstance(assign_sent._read(b"<Order/>"), str)
        self.assertIsInstance(assign_sent._read(b"<Invoice"), str)

    def assign(self, files, found):
        written = []
        with (
            patch.object(assign_sent, "_documents", return_value=found),
            patch.object(assign_sent, "_write", side_effect=lambda name, read, xml: written.append((name, read["ettn"]))),
            patch.object(assign_sent.frappe.db, "savepoint"),
        ):
            return assign_sent.assign_files(files), written

    def test_assigned_only_when_number_and_tax_ids_agree(self):
        found = {
            ("Sales Invoice", "N1"): row("SI-1"),
            ("Sales Invoice", "N2"): row("SI-2", customer_tax_id="1111111111"),
            ("Sales Invoice", "N3"): row("SI-3", company_tax_id="2222222222"),
            ("Sales Invoice", "N4"): row("SI-4", docstatus=0),
            ("Sales Invoice", "N5"): row("SI-5", ettn="E5"),
            ("Sales Invoice", "N6"): row("SI-6", ettn="OTHER"),
        }
        files = [
            ("1.xml", invoice("N1", "e1")),
            ("2.xml", invoice("N2", "e2")),
            ("3.xml", invoice("N3", "e3")),
            ("4.xml", invoice("N4", "e4")),
            ("5.xml", invoice("N5", "e5")),
            ("6.xml", invoice("N6", "e6")),
            ("7.xml", invoice("N7", "e7")),
            ("1-kopya.xml", invoice("N1", "e1")),
        ]
        lines, written = self.assign(files, found)
        self.assertEqual(written, [("SI-1", "E1")])
        self.assertIn("8 dosya: 1 eşleştirildi, 2 zaten eşleşmişti, 5 eşleştirilmedi.", lines[0])
        text = "\n".join(lines)
        for expected in ("2.xml: SI-2 müşterisinin vergi numarası", "3.xml: Gönderen", "4.xml: SI-4 onaylanmış değil", "5.xml: SI-5 zaten", "6.xml: SI-6 başka bir ETTN", "7.xml: N7 numaralı", "1-kopya.xml: SI-1 zaten"):
            self.assertIn(expected, text)

    def test_write_marks_sent_closed_scenario_and_keeps_the_ebelge(self):
        doc = FakeDoc(doctype="Sales Invoice", name="SI-1", is_return=0)
        read = assign_sent._read(invoice(profile="TEMELFATURA"))
        with (
            patch.object(assign_sent.frappe, "get_doc", side_effect=lambda *a: doc if a[0] == "Sales Invoice" else MagicMock()),
            patch("trebelge.sent.is_sent", return_value=False),
            patch.object(assign_sent, "_keep_ebelge") as keep,
        ):
            assign_sent._write("SI-1", read, b"<xml/>")
        self.assertEqual((doc.ebelge_ettn, doc.ebelge_closed, doc.efatura_scenario, doc.saved), ("AAAA-1", 1, "TEMELFATURA", True))
        keep.assert_called_once_with(doc, read, b"<xml/>")

    def test_the_ebelge_is_ubl_record_sending_record_and_archive_and_the_document_gets_only_the_pdf(self):
        from trebelge import archive, sending

        for doctype, profile, kind, reader in (
            ("Sales Invoice", "TICARIFATURA", "e-Fatura", "read_invoice"),
            ("Sales Invoice", "EARSIVFATURA", "e-Arşiv", "read_invoice"),
            ("Delivery Note", "TEMELIRSALIYE", "e-İrsaliye", "read_despatch"),
        ):
            with self.subTest(kind=kind):
                doc = FakeDoc(doctype=doctype, name="D-1")
                read = {"number": "ABC2025000000001", "ettn": "AAAA-1", "profile": profile}
                files = []
                with (
                    patch(f"trebelge.incoming.{reader}") as read_ubl,
                    patch("trebelge.visual.render_received", return_value="<html/>"),
                    patch("trebelge.visual.pdf", return_value=b"%PDF"),
                    patch.object(sending, "record_without_integrator", return_value="REC") as record,
                    patch.object(archive, "keep_copy") as keep_copy,
                    patch.object(assign_sent.frappe, "get_doc", side_effect=lambda values: files.append(values) or MagicMock()),
                ):
                    assign_sent._keep_ebelge(doc, read, b"<xml/>")
                read_ubl.assert_called_once_with(b"<xml/>")
                record.assert_called_once_with(doc, sending.MATCHED, kind, "Tamamlandı", "ABC2025000000001", "AAAA-1", profile)
                keep_copy.assert_called_once_with("REC", "D-1", kind, "AAAA-1", "ABC2025000000001", b"<xml/>", b"%PDF")
                self.assertEqual([(f["attached_to_name"], f["file_name"]) for f in files], [("D-1", "ABC2025000000001.pdf")])

    def test_write_leaves_scenario_of_returns_and_refuses_documents_sent_here(self):
        doc = FakeDoc(doctype="Sales Invoice", name="SI-1", is_return=1)
        read = assign_sent._read(invoice())
        with patch.object(assign_sent.frappe, "get_doc", side_effect=lambda *a: doc if a[0] == "Sales Invoice" else MagicMock()), patch.object(assign_sent, "_keep_ebelge"):
            with patch("trebelge.sent.is_sent", return_value=False):
                assign_sent._write("SI-1", read, b"<xml/>")
            self.assertIsNone(doc.get("efatura_scenario"))
            with patch("trebelge.sent.is_sent", return_value=True), self.assertRaises(frappe.ValidationError):
                assign_sent._write("SI-1", read, b"<xml/>")

    def test_assigned_ettn_counts_as_sent(self):
        self.assertTrue(sent.is_sent(FakeDoc(doctype="Sales Invoice", name="SI-1", ebelge_ettn="AAAA-1")))

    def test_zip_gives_its_xml_files(self):
        content = io.BytesIO()
        with zipfile.ZipFile(content, "w") as archive:
            archive.writestr("a/1.xml", invoice("N1"))
            archive.writestr("2.XML", despatch())
            archive.writestr("not.txt", "x")
        file = MagicMock(file_name="eski.zip")
        file.get_content.return_value = content.getvalue()
        with patch.object(assign_sent.frappe, "get_doc", return_value=file):
            self.assertEqual([name for name, _xml in assign_sent._xml_files("/private/files/eski.zip")], ["a/1.xml", "2.XML"])
        file.get_content.return_value = invoice()
        with patch.object(assign_sent.frappe, "get_doc", return_value=file):
            self.assertEqual(len(assign_sent._xml_files("/private/files/1.xml")), 1)

    def test_ettn_field_is_read_only_and_kept_after_submit(self):
        for file in ("sales_invoice", "delivery_note"):
            fields = json.loads((CUSTOM_DIR / f"{file}.json").read_text())["custom_fields"]
            field = next(f for f in fields if f["fieldname"] == assign_sent.ETTN)
            self.assertEqual((field["read_only"], field["allow_on_submit"], field["no_copy"]), (1, 1, 1), file)


class TestRecordsWithoutIntegrator(UnitTestCase):
    def test_the_status_job_skips_portal_and_matched_records(self):
        from trebelge import sending

        with patch.object(sending.frappe, "get_all", return_value=[]) as get_all:
            sending.check_open()
        self.assertEqual(get_all.call_args.kwargs["filters"]["integrator"], ["not in", (sending.PORTAL, sending.MATCHED)])

    def test_the_sending_record_links_the_document(self):
        from trebelge import sending

        made, get_doc = [], frappe.get_doc

        def capture(*args, **kwargs):
            # Only the record made here; anything else (e.g. cached System Settings) is the real one.
            if len(args) == 1 and isinstance(args[0], dict):
                made.append(args[0])
                return MagicMock()
            return get_doc(*args, **kwargs)

        with patch.object(sending.frappe, "get_doc", side_effect=capture):
            sending.record_without_integrator(
                FakeDoc(doctype="Delivery Note", name="DN-1", company="FİA", customer="C"), sending.MATCHED, "e-İrsaliye", "Tamamlandı", "N1", "E1", "TEMELIRSALIYE"
            )
        values = made[0]
        self.assertEqual((values["delivery_note"], values["integrator"], values["document_type"], values["status"]), ("DN-1", "eslestir", "e-İrsaliye", "Tamamlandı"))

    def test_a_copy_from_elsewhere_is_signed_when_signed(self):
        from trebelge import archive

        signed = b'<Invoice xmlns:ds="http://www.w3.org/2000/09/xmldsig#"><ds:SignatureValue>x</ds:SignatureValue></Invoice>'
        with patch.object(archive, "keep_signed", return_value="A1") as keep_signed, patch.object(archive, "_keep", return_value="A2") as keep:
            self.assertEqual(archive.keep_copy("REC", "SI-1", "e-Fatura", "E1", "N1", signed, b"%PDF"), "A1")
            self.assertEqual(archive.keep_copy("REC", "SI-1", "e-Fatura", "E1", "N1", b"<Invoice/>", b"%PDF"), "A2")
        keep_signed.assert_called_once()
        self.assertEqual(keep.call_args.args[1]["copy_type"], archive.SENT)
