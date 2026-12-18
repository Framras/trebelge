# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

import os
import tempfile
import zipfile
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from trebelge import api, tasks
from trebelge.tests.site_fields import ignore_other_apps_mandatory_fields


def _user(tax_id: str, *documents: tuple[str, list[bool]]) -> str:
    """A user in GİB's layout; each document lists its labels, True when deleted."""
    docs = "".join(
        f'<Document type="{kind}">'
        + "".join(
            "<Alias><Name>urn:mail:pk@x</Name><CreationTime>2020-01-01T00:00:00</CreationTime>"
            + ("<DeletionTime>2024-01-01T00:00:00</DeletionTime>" if deleted else "")
            + "</Alias>"
            for deleted in labels
        )
        + "</Document>"
        for kind, labels in documents
    )
    return f"<User><Identifier>{tax_id}</Identifier><Title>Firma {tax_id}</Title><Documents>{docs}</Documents></User>"


USERS = (
    _user("4440000004", ("Invoice", [False]), ("DespatchAdvice", [False])),
    _user("4440000012", ("Invoice", [True])),  # label deleted
    _user("4440000020", ("Invoice", [True, False])),  # one deleted, one live
    _user("4440000038", ("DespatchAdvice", [False])),
)


def _write(directory: str, root: str = "<UserList>", zipped: bool = False) -> str:
    xml = ('<?xml version="1.0" encoding="UTF-8"?>' + root + "".join(USERS) + "</UserList>").encode()
    path = os.path.join(directory, "newUserPkList.xml")
    with open(path, "wb") as handle:
        handle.write(xml)
    if not zipped:
        return path
    archive = os.path.join(directory, "newUserPkList.zip")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as handle:
        handle.write(path, "newUserPkList.xml")
    os.remove(path)
    return archive


LIVE = "2020-01-01T00:00:00"
EXPECTED = {
    "4440000004": {
        "is_efatura_user": True,
        "is_eirsaliye_user": True,
        "aliases": [("e-Fatura", "urn:mail:pk@x", LIVE), ("e-İrsaliye", "urn:mail:pk@x", LIVE)],
    },
    "4440000012": {"is_efatura_user": False, "is_eirsaliye_user": False, "aliases": []},
    "4440000020": {"is_efatura_user": True, "is_eirsaliye_user": False, "aliases": [("e-Fatura", "urn:mail:pk@x", LIVE)]},
    "4440000038": {"is_efatura_user": False, "is_eirsaliye_user": True, "aliases": [("e-İrsaliye", "urn:mail:pk@x", LIVE)]},
}


class TestUserListReader(UnitTestCase):
    def test_plain_namespaced_and_zipped_lists(self):
        for variant in ({}, {"root": '<UserList xmlns="http://www.gib.gov.tr/x">'}, {"zipped": True}):
            with self.subTest(variant), tempfile.TemporaryDirectory() as directory:
                self.assertEqual(api.get_ebelge_users(path=_write(directory, **variant)), EXPECTED)

    def test_only_wanted_tax_ids_are_kept(self):
        with tempfile.TemporaryDirectory() as directory:
            users = api.get_ebelge_users({"4440000020", "9999999999"}, path=_write(directory))
        self.assertEqual(users, {"4440000020": EXPECTED["4440000020"]})


class TestUpdateFromUserList(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ignore_other_apps_mandatory_fields(cls)

    def setUp(self):
        group = frappe.db.get_value("Customer Group", {"is_group": 0})
        territory = frappe.db.get_value("Territory", {"is_group": 0})
        self.customers = {
            tax_id: frappe.get_doc(
                {
                    "doctype": "Customer",
                    "customer_name": f"_Test eBelge Liste {tax_id}",
                    "customer_group": group,
                    "territory": territory,
                    "tax_id": tax_id,
                    "is_efatura_user": flag,
                }
            ).insert().name
            for tax_id, flag in (("4440000012", 1), ("4440000020", 0), ("4449999993", 1))
        }
        company = frappe.db.get_value("Company", {}, "name")
        self.settings = frappe.db.get_value(api.SETTINGS_DOCTYPE, {"company": company}) or frappe.get_doc(
            {"doctype": api.SETTINGS_DOCTYPE, "company": company}
        ).insert().name

    def _flags(self, tax_id):
        return frappe.db.get_value("Customer", self.customers[tax_id], ["is_efatura_user", "is_eirsaliye_user"])

    def test_flags_follow_the_file(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            api, "user_list_path", return_value=_write(directory)
        ):
            api.update_parties_from_user_list(self.settings)
        self.assertEqual(self._flags("4440000012"), (0, 0))  # label deleted
        self.assertEqual(self._flags("4440000020"), (1, 0))  # live label
        self.assertEqual(self._flags("4449999993"), (0, 0))  # not in the list
        self.assertTrue(frappe.db.get_value(api.SETTINGS_DOCTYPE, self.settings, "last_run"))

    def test_without_a_file(self):
        with patch.object(api, "user_list_path", return_value=None):
            with self.assertRaisesRegex(frappe.ValidationError, "KullaniciListesiXml"):
                api.check_all_ebelge_parties(self.settings)
            with patch.object(api, "update_parties_from_user_list") as update:
                tasks.every_day_at_02_38()  # nightly: nothing to do, no error
            update.assert_not_called()
        self.assertEqual(self._flags("4440000012"), (1, 0))

    def test_manual_start_runs_on_a_worker(self):
        with patch.object(api, "user_list_path", return_value="/x/newUserPkList.xml"), patch.object(
            api.frappe, "enqueue"
        ) as enqueue:
            api.check_all_ebelge_parties(self.settings)
        self.assertEqual(enqueue.call_args.args[0], "trebelge.api.update_parties_from_user_list")
        self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
