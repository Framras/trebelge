# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import assign_sent, sent
from trebelge.incoming import DESPATCH_TAG, INVOICE_TAG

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
    return frappe._dict(
        name=name, doctype="Sales Invoice", docstatus=docstatus, party_tax_id=customer_tax_id, company="Şirket", company_tax_id=company_tax_id, ebelge_ettn=ettn
    )


class FakeDoc:
    def __init__(self, **values):
        self.__dict__.update(values)
        self.saved = False
        self.meta = MagicMock(has_field=lambda field: True)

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
            (read["tag"], read["number"], read["ettn"], read["profile"]),
            (INVOICE_TAG, "ABC2025000000001", "AAAA-1", "TICARIFATURA"),
        )
        self.assertEqual((read["sender"], read["customer"]), ({OURS}, {"12345678901"}))
        read = assign_sent._read(despatch())
        self.assertEqual((read["tag"], read["customer"]), (DESPATCH_TAG, {CUSTOMER}))
        self.assertIsInstance(assign_sent._read(b"<Order/>"), str)
        self.assertIsInstance(assign_sent._read(b"<Invoice"), str)

    def match(self, rows):
        """match() over ``rows`` (Sales Invoices with their tax ids already known)."""
        get_all = frappe.get_all
        with (
            patch.object(assign_sent, "_kinds", return_value=assign_sent.SENT_KINDS[INVOICE_TAG][:1]),
            patch.object(assign_sent.frappe, "get_all", side_effect=lambda doctype, *a, **k: rows if doctype == "Sales Invoice" else get_all(doctype, *a, **k)),
            patch.object(assign_sent, "_with_tax_ids", side_effect=lambda kind, found: found),
        ):
            return assign_sent.match(assign_sent._read(invoice("N1", "e1")))

    def test_matched_only_to_one_document_whose_number_and_tax_ids_agree(self):
        outcome, doc, _why = self.match([row("SI-1")])
        self.assertEqual((outcome, doc.name), ("found", "SI-1"))
        for rows, expected in (
            ([], "N1 numaralı belge yok"),
            ([row("SI-2", customer_tax_id="1111111111")], "SI-2 karşı tarafının vergi numarası"),
            ([row("SI-3", company_tax_id="2222222222")], "Gönderen"),
            ([row("SI-4", docstatus=0)], "SI-4 onaylanmış değil"),
            ([row("SI-6", ettn="OTHER")], "SI-6 başka bir ETTN"),
            ([row("SI-7"), row("SI-8")], "birden çok belge var: SI-7, SI-8"),
        ):
            with self.subTest(expected):
                outcome, doc, why = self.match(rows)
                self.assertEqual((outcome, doc), ("none", None))
                self.assertIn(expected, why)
        outcome, doc, why = self.match([row("SI-5", ettn="e1"), row("SI-9")])
        self.assertEqual((outcome, doc.name), ("already", "SI-5"))

    def test_sent_documents_are_invoices_returns_despatches_and_transfers(self):
        kinds = {tag: [(k.doctype, k.number_field, k.filters) for k in kinds] for tag, kinds in assign_sent.SENT_KINDS.items()}
        self.assertEqual(
            kinds,
            {
                INVOICE_TAG: [("Sales Invoice", "fatura_no", {}), ("Purchase Invoice", "ebelge_number", {"is_return": 1})],
                DESPATCH_TAG: [("Delivery Note", "custom_irsaliye_no", {}), ("Stock Entry", "ebelge_number", {})],
            },
        )

    def test_a_transfer_names_the_company_as_its_party(self):
        rows = [frappe._dict(name="STE-1", company="Şirket")]
        with patch.object(assign_sent.frappe, "get_all", return_value=[["Şirket", OURS]]):
            found = assign_sent._with_tax_ids(assign_sent.SENT_KINDS[DESPATCH_TAG][1], rows)
        self.assertEqual((found[0].doctype, found[0].party_tax_id, found[0].company_tax_id), ("Stock Entry", OURS, OURS))

    def test_candidates_are_the_partys_unmatched_documents_nearest_in_date(self):
        rows = [
            frappe._dict(name="SI-FAR", posting_date="2025-01-01", fatura_no="", grand_total=10, customer="C"),
            frappe._dict(name="SI-NEAR", posting_date="2025-03-02", fatura_no="X1", grand_total=20, customer="C"),
        ]

        def get_all(doctype, filters=None, **kwargs):
            if doctype == "Customer":
                self.assertEqual(filters, {"tax_id": ["in", [CUSTOMER]]})
                return ["C"]
            self.assertEqual((filters["customer"], filters["docstatus"], filters["ebelge_ettn"]), (["in", ["C"]], 1, ["is", "not set"]))
            return rows

        read = assign_sent._read(invoice())
        read["issue_date"] = "2025-03-01"
        with (
            patch.object(assign_sent, "_kinds", return_value=assign_sent.SENT_KINDS[INVOICE_TAG][:1]),
            patch.object(assign_sent.frappe, "get_all", side_effect=get_all),
            patch.object(assign_sent.frappe, "get_cached_value", return_value=OURS),
            patch.object(assign_sent.frappe, "get_meta", return_value=MagicMock(has_field=lambda f: True)),
        ):
            found = assign_sent.candidates(read, "Şirket")
        self.assertEqual([(c["name"], c["amount"]) for c in found], [("SI-NEAR", 20.0), ("SI-FAR", 10.0)])

    def test_write_marks_sent_closed_scenario_and_keeps_the_ebelge(self):
        doc = FakeDoc(doctype="Sales Invoice", name="SI-1", is_return=0)
        read = assign_sent._read(invoice(profile="TEMELFATURA"))
        with (
            patch.object(assign_sent.frappe, "get_doc", side_effect=lambda *a: doc if a[0] == "Sales Invoice" else MagicMock()),
            patch("trebelge.sent.is_sent", return_value=False),
            patch.object(assign_sent, "_keep_ebelge") as keep,
        ):
            assign_sent._write("Sales Invoice", "SI-1", read, b"<xml/>")
        self.assertEqual((doc.ebelge_ettn, doc.ebelge_closed, doc.efatura_scenario, doc.saved), ("AAAA-1", 1, "TEMELFATURA", True))
        self.assertEqual(doc.fatura_no, "ABC2025000000001")  # an empty number field gets the XML's
        keep.assert_called_once_with(doc, read, b"<xml/>", None)

    def test_the_ebelge_is_ubl_record_sending_record_and_archive_and_the_document_gets_only_the_pdf(self):
        from trebelge import archive, sending

        for doctype, profile, kind, reader, tag in (
            ("Sales Invoice", "TICARIFATURA", "e-Fatura", "read_invoice", INVOICE_TAG),
            ("Sales Invoice", "EARSIVFATURA", "e-Arşiv", "read_invoice", INVOICE_TAG),
            ("Purchase Invoice", "TEMELFATURA", "e-Fatura", "read_invoice", INVOICE_TAG),
            ("Delivery Note", "TEMELIRSALIYE", "e-İrsaliye", "read_despatch", DESPATCH_TAG),
            ("Stock Entry", "TEMELIRSALIYE", "e-İrsaliye", "read_despatch", DESPATCH_TAG),
        ):
            with self.subTest(doctype=doctype, kind=kind):
                doc = FakeDoc(doctype=doctype, name="D-1")
                read = {"tag": tag, "number": "ABC2025000000001", "ettn": "AAAA-1", "profile": profile}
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
                assign_sent._write("Sales Invoice", "SI-1", read, b"<xml/>")
            self.assertIsNone(doc.get("efatura_scenario"))
            with patch("trebelge.sent.is_sent", return_value=True), self.assertRaises(frappe.ValidationError):
                assign_sent._write("Sales Invoice", "SI-1", read, b"<xml/>")

    def test_assigned_ettn_counts_as_sent(self):
        self.assertTrue(sent.is_sent(FakeDoc(doctype="Sales Invoice", name="SI-1", ebelge_ettn="AAAA-1")))

    def test_ettn_field_is_read_only_and_kept_after_submit(self):
        for file in ("sales_invoice", "delivery_note", "purchase_invoice", "stock_entry"):
            fields = json.loads((CUSTOM_DIR / f"{file}.json").read_text())["custom_fields"]
            field = next(f for f in fields if f["fieldname"] == assign_sent.ETTN)
            self.assertEqual((field["read_only"], field["allow_on_submit"], field["no_copy"]), (1, 1, 1), file)

    def test_returns_and_transfers_keep_their_ebelge_number(self):
        for file in ("purchase_invoice", "stock_entry"):
            fields = json.loads((CUSTOM_DIR / f"{file}.json").read_text())["custom_fields"]
            field = next(f for f in fields if f["fieldname"] == assign_sent.NUMBER)
            self.assertEqual((field["allow_on_submit"], field["no_copy"], field["search_index"]), (1, 1, 1), file)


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
                FakeDoc(doctype="Delivery Note", name="DN-1", company="ABC Ltd.", customer="C"), sending.MATCHED, "e-İrsaliye", "Tamamlandı", "N1", "E1", "TEMELIRSALIYE"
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
