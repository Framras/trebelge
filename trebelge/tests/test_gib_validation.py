# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from frappe.tests import UnitTestCase

from trebelge.gib_validation import GIB_DIR, validate_schematron, validate_xsd

SAMPLES = GIB_DIR / "samples"


def _sample(name: str) -> bytes:
    return (SAMPLES / name).read_bytes()


class TestXsd(UnitTestCase):
    def test_gib_samples_are_valid(self):
        for name in ("TemelFaturaOrnegi.xml", "TicariFaturaOrnegi.xml"):
            with self.subTest(name):
                self.assertEqual(validate_xsd(_sample(name)), [])

    def test_missing_mandatory_element_is_reported(self):
        xml = _sample("TicariFaturaOrnegi.xml")
        start = xml.index(b"<cbc:IssueDate>")
        end = xml.index(b"</cbc:IssueDate>") + len(b"</cbc:IssueDate>")
        findings = validate_xsd(xml[:start] + xml[end:])
        self.assertTrue(findings)
        self.assertIn("IssueDate", findings[0].message)

    def test_unsupported_document_is_reported(self):
        self.assertTrue(validate_xsd(b"<Order/>"))


class TestSchematron(UnitTestCase):
    def test_current_gib_sample_passes(self):
        self.assertEqual(validate_schematron(_sample("TicariFaturaOrnegi.xml")), [])

    def test_gib_rule_failure_is_reported(self):
        # GİB's older sample breaks the current invoice-number format rule.
        messages = [f.message for f in validate_schematron(_sample("TemelFaturaOrnegi.xml"))]
        self.assertTrue(any("cbc:ID" in m and "ABC2009123456789" in m for m in messages), messages)

    def test_earchive_parameter_applies_earchive_profile_rule(self):
        findings = validate_schematron(_sample("TicariFaturaOrnegi.xml"), earchive=True)
        self.assertTrue(any("ProfileID" in f.message for f in findings), findings)
