import frappe
from frappe.tests import IntegrationTestCase
from frappe.translate import print_language
from frappe.utils import money_in_words


class TestAmountInWords(IntegrationTestCase):
    def test_turkish_amount_in_words_starts_with_yalniz(self):
        # Turkish legal documents write money as "Yalnız ...", never "Sadece ...".
        frappe.translate.clear_cache()
        with print_language("tr"):
            words = money_in_words(1292.40, "EUR")
        self.assertTrue(words.startswith("Yalnız "), words)
        self.assertNotIn("Sadece", words)
