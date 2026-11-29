# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

from frappe.tests import UnitTestCase

from trebelge.outgoing.invoice_xml import check_xslt, gib_default_xslt


class TestGibDefaultXslt(UnitTestCase):
    def test_templates_are_usable_and_match_their_document(self):
        for document, root in (("invoice", b"n1:Invoice"), ("despatch", b"n1:DespatchAdvice")):
            with self.subTest(document=document):
                xslt = gib_default_xslt(document)
                self.assertEqual(check_xslt(xslt), [])
                self.assertIn(root, xslt)
