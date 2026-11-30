import frappe
from frappe.tests import IntegrationTestCase
from frappe.translate import print_language
from frappe.utils import money_in_words

from trebelge.outgoing.sales_invoice import turkish_amount_in_words


class TestAmountInWords(IntegrationTestCase):
    def test_turkish_amount_in_words_starts_with_yalniz(self):
        # Turkish legal documents write money as "Yalnız ...", never "Sadece ...".
        frappe.translate.clear_cache()
        with print_language("tr"):
            words = money_in_words(1292.40, "EUR")
        self.assertTrue(words.startswith("Yalnız "), words)
        self.assertNotIn("Sadece", words)

    def test_e_document_amount_in_words_turkish_form(self):
        for amount, currency, expected in (
            (43425.80, "TRY", "Yalnız Kırküçbindörtyüzyirmibeş TL Seksen Kuruş"),
            (253.99, "TRY", "Yalnız İkiyüzelliüç TL Doksandokuz Kuruş"),
            (0.22, "TRY", "Yalnız Yirmiiki Kuruş"),
            (1000, "TRY", "Yalnız Bin TL"),
            (0, "TRY", "Yalnız Sıfır TL"),
            (1292.40, "EUR", "Yalnız Binikiyüzdoksaniki EUR Kırk Cent"),
        ):
            with self.subTest(amount=amount, currency=currency):
                self.assertEqual(turkish_amount_in_words(amount, currency), expected)
