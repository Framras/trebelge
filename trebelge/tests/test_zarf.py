# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import hashlib
import io
import zipfile
from pathlib import Path

from frappe.tests import IntegrationTestCase

from trebelge import signing, xades, zarf
from trebelge.tests.test_signing import TAX_ID, SoftwareSigner

SAMPLES = Path(zarf.__file__).parent / "gib" / "samples" / "zarf"
GIB_INVOICE_ZARF = SAMPLES / "1_TEMEL_FATURA_ZARF.xml"  # GİB's e-Fatura Paketi
SENDER = zarf.Party("urn:mail:defaultgb@gib.gov.tr", "9999999999", "e-Fatura Deneme A.Ş.")
RECEIVER = zarf.Party("urn:mail:defaultpk@gib.gov.tr", "9999999999")


def _zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


class TestZarf(IntegrationTestCase):
    def _gib_invoice(self) -> bytes:
        return zarf.read(GIB_INVOICE_ZARF.read_bytes()).documents[0]

    def test_gibs_samples_pass_the_envelope_schema_and_are_read(self):
        for sample in SAMPLES.glob("*.xml"):
            with self.subTest(sample=sample.name):
                self.assertEqual(zarf.validate(sample.read_bytes()), [])
        read = zarf.read(GIB_INVOICE_ZARF.read_bytes())
        self.assertEqual(
            (read.instance_id, read.type, read.element_type, len(read.documents)),
            ("e002da78-223f-438c-addb-16badeb047b5", zarf.SENDER, "INVOICE", 1),
        )
        self.assertEqual((read.sender.alias, read.sender.tax_id, read.sender.title), (SENDER.alias, SENDER.tax_id, SENDER.title))
        self.assertEqual(read.receiver.alias, RECEIVER.alias)

    def test_system_responses_give_the_status_of_the_zarf_they_answer(self):
        for sample in ("1_SISTEM_YANITI_MERKEZ.xml", "1_SISTEM_YANITI_POSTA_KUTUSU.xml"):
            with self.subTest(sample=sample):
                read = zarf.read((SAMPLES / sample).read_bytes())
                self.assertEqual(read.type, zarf.SYSTEM)
                self.assertEqual(
                    [(r.envelope_id, r.envelope_type, r.code, r.description) for r in zarf.responses(read)],
                    [("e002da78-223f-438c-addb-16badeb047b5", zarf.SENDER, 1200, "BASARIYLA ISLENDI")],
                )

    def test_built_zarf_is_valid_zipped_under_its_id_and_opens_again(self):
        built = zarf.build([self._gib_invoice()], zarf.SENDER, SENDER, RECEIVER)
        self.assertEqual(zarf.validate(zarf.to_xml(built)), [])
        file_name, data, md5 = zarf.package(built)
        self.assertEqual(file_name, f"{built.instance_id}.zip")
        self.assertEqual((md5, len(md5)), (hashlib.md5(data).hexdigest(), 32))
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertEqual(archive.namelist(), [f"{built.instance_id}.xml"])
        opened = zarf.open_package(file_name, data)
        self.assertEqual(
            (opened.instance_id, opened.type, opened.element_type, opened.created, opened.sender, opened.receiver),
            (built.instance_id, zarf.SENDER, "INVOICE", built.created, SENDER, RECEIVER),
        )

    def test_a_signed_document_still_verifies_after_the_trip_in_a_zarf(self):
        signed = xades.sign(signing.TEST_DOCUMENT.format(tax_id=TAX_ID).encode(), SoftwareSigner())
        built = zarf.build([signed], zarf.SENDER, SENDER, RECEIVER)
        received = zarf.read(zarf.to_xml(built)).documents[0]
        self.assertEqual(xades.verify(received)["tax_id"], TAX_ID)

    def test_documents_keep_their_own_namespaces_and_drop_the_zarfs(self):
        invoice = self._gib_invoice()
        self.assertIn(b"xmlns:udt=", invoice)  # declared by the invoice, though unused
        self.assertNotIn(b"xmlns:sh=", invoice)
        self.assertNotIn(b"xmlns:ef=", invoice)

    def test_one_type_of_document_per_zarf(self):
        response = zarf.read((SAMPLES / "1_SISTEM_YANITI_MERKEZ.xml").read_bytes()).documents[0]
        with self.assertRaises(ValueError):
            zarf.build([self._gib_invoice(), response], zarf.SENDER, SENDER, RECEIVER)
        with self.assertRaises(ValueError):
            zarf.build([], zarf.SENDER, SENDER, RECEIVER)

    def test_a_bad_package_is_refused_with_gibs_status_code(self):
        built = zarf.build([self._gib_invoice()], zarf.SENDER, SENDER, RECEIVER)
        name, xml = built.instance_id, zarf.to_xml(built)
        cases = {
            1110: (f"{name}.zip", b"not a zip"),
            1131: (f"{name}.zip", _zip({f"{name}.xml": xml, "other.xml": xml})),
            1132: (f"{name}.zip", _zip({f"{name}.txt": xml})),
            1133: (f"{name}.zip", _zip({"other.xml": xml})),
            1142: ("other.zip", _zip({f"{name}.xml": xml})),
            1160: (f"{name}.zip", _zip({f"{name}.xml": xml.replace(b"<ElementCount>", b"<Count>").replace(b"</ElementCount>", b"</Count>")})),
            1140: (f"{name}.zip", _zip({f"{name}.xml": b"<broken"})),
        }
        for code, (file_name, data) in cases.items():
            with self.subTest(code=code):
                with self.assertRaises(zarf.ZarfError) as caught:
                    zarf.open_package(file_name, data)
                self.assertEqual(caught.exception.code, code)
