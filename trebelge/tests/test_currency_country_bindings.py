"""C3d: currency and country codes through the code lists' one-to-one bindings."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from trebelge import bindings, incoming_supplier
from trebelge.outgoing import sales_invoice
from trebelge.patches.v16 import bind_currencies_and_countries as patch_module


class TestCurrency(UnitTestCase):
    def test_the_bound_code_is_written_and_checked(self):
        with (
            patch.object(sales_invoice, "code_for", return_value="TRY") as code_for,
            patch.object(sales_invoice, "validate_for_production") as validate,
        ):
            self.assertEqual(sales_invoice._currency_code("TRY"), "TRY")
        code_for.assert_called_once_with("UBL TR CurrencyCode", "Currency", "TRY")
        validate.assert_called_once_with("CurrencyCode", "TRY")

    def test_an_unbound_currency_is_refused(self):
        with patch.object(sales_invoice, "code_for", return_value=None):
            with self.assertRaisesRegex(frappe.ValidationError, "XYZ para birimi"):
                sales_invoice._currency_code("XYZ")


class TestCountry(UnitTestCase):
    def values(self, bound):
        address = frappe._dict(address_line1="Atatürk Cd.", address_line2=None, county="Konak", city="İzmir", pincode="35000", country="Türkiye")
        with (
            patch.object(sales_invoice.frappe, "get_cached_doc", return_value=address),
            patch.object(sales_invoice, "code_for", return_value=bound) as code_for,
            patch.object(sales_invoice.frappe, "get_hooks", return_value=[]),
        ):
            values = sales_invoice._address_values("A1")
        code_for.assert_called_once_with("UBL TR Country", "Country", "Türkiye")
        return values

    def test_the_bound_code_is_the_address_country(self):
        self.assertEqual(self.values("TR")["country"], "TR")

    def test_an_unbound_country_is_named(self):
        values = self.values(None)
        with patch.object(sales_invoice.frappe, "get_cached_value", return_value="Türkiye"):
            problem = sales_invoice._address_problem("A1", "Alıcı", values)
        self.assertIn("Türkiye ülkesi bir GİB ülke koduna bağlı değil", problem)

    def test_a_closed_country_code(self):
        values = self.values("TR")
        with (
            patch.object(sales_invoice.frappe, "get_cached_value", return_value="Türkiye"),
            patch.object(sales_invoice.frappe.db, "exists", return_value=True),
            patch.object(sales_invoice, "is_usable", return_value=False),
        ):
            self.assertIn("devre dışı", sales_invoice._address_problem("A1", "Alıcı", values))

    def test_a_received_address_reads_its_bound_country(self):
        with patch.object(incoming_supplier, "record_for", return_value="Türkiye") as record_for:
            address = frappe._dict(streetname="Atatürk Cd.", buildingname=None, buildingnumber=[], citysubdivisionname="Konak", cityname="İzmir", country="TR", postalzone=None)
            with patch.object(incoming_supplier.frappe, "get_doc", return_value=address):
                result = incoming_supplier._address("X")
        record_for.assert_called_once_with("UBL TR Country", "TR")
        self.assertEqual(result.get("country"), "Türkiye")


class TestSyncAndPatch(UnitTestCase):
    def call(self, func, currencies, erpnext_currencies, countries, codes):
        def get_all(doctype, fields=None, pluck=None, as_list=False, **kwargs):
            if doctype == "UBL TR CurrencyCode":
                return list(currencies)
            if doctype == "Currency":
                return erpnext_currencies
            if doctype == "Country":
                return [frappe._dict(name=n, code=c) for n, c in countries]
            return list(codes)

        sets = []
        with (
            patch.object(bindings.frappe, "get_all", side_effect=get_all),
            patch.object(bindings.frappe.db, "set_value", side_effect=lambda dt, n, f, v, **k: sets.append((dt, n, v))),
        ):
            func()
        return sets

    def test_currencies_bind_by_name_and_keep_users_bindings(self):
        sets = self.call(bindings.sync_one_to_one, [("TRY", None), ("EUR", None), ("USD", "Dolar"), ("XAU", None)], ["TRY", "EUR", "Dolar"], [], [])
        self.assertEqual(sets, [("UBL TR CurrencyCode", "EUR", "EUR"), ("UBL TR CurrencyCode", "TRY", "TRY")])

    def test_countries_bind_by_their_own_code(self):
        codes = [("TR", "Türkiye"), ("DE", None), ("XK", "Kosova"), ("ZZ", None)]
        sets = self.call(bindings.sync_one_to_one, [], [], [("Türkiye", "tr"), ("Germany", "de"), ("Kosova", "xk")], codes)
        self.assertEqual(sets, [("UBL TR Country", "DE", "Germany")])

    def test_the_patch_keeps_only_a_countrys_own_code(self):
        codes = [("TR", "Türkiye"), ("AN", "Türkiye"), ("CTR", "Türkiye"), ("XK", "Kosova")]
        with patch.object(patch_module, "sync_one_to_one") as sync:
            sets = self.call(patch_module.execute, [], [], [("Türkiye", "tr"), ("Kosova", "xk")], codes)
        self.assertEqual(sets, [("UBL TR Country", "AN", None), ("UBL TR Country", "CTR", None)])
        sync.assert_called_once()

    def test_a_second_run_changes_nothing(self):
        codes = [("TR", "Türkiye"), ("DE", "Germany")]
        countries = [("Türkiye", "tr"), ("Germany", "de")]
        self.assertEqual(self.call(bindings.sync_one_to_one, [("TRY", "TRY")], ["TRY"], countries, codes), [])
        with patch.object(patch_module, "sync_one_to_one"):
            self.assertEqual(self.call(patch_module.execute, [], [], countries, codes), [])

    def test_runs_after_every_migrate(self):
        from trebelge import hooks

        self.assertIn("trebelge.bindings.sync_one_to_one", hooks.after_migrate)
        self.assertIn("trebelge.bindings.sync_one_to_one", hooks.after_install)
