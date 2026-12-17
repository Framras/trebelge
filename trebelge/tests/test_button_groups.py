"""The e-Belge actions of a document sit in one button group, "e-Belge", whatever the UBL-TR form
(user, 17 December 2026: a delivery note showed them under "e-İrsaliye" and "e-Belge")."""

import re
from pathlib import Path

from frappe.tests import UnitTestCase

JS_DIR = Path(__file__).parent.parent / "public" / "js"
GROUP = "e-Belge"


def button_groups(source: str) -> list[str]:
	"""The group (last argument, a ``__("...")``) of every ``add_custom_button`` call that has one."""
	groups = []
	for start in (m.end() for m in re.finditer(r"add_custom_button\(", source)):
		depth, position = 1, start
		while depth and position < len(source):
			depth += {"(": 1, ")": -1}.get(source[position], 0)
			position += 1
		call = source[start : position - 1]
		top_level, depth = [], 0
		for character in call:  # the call's text with nested brackets blanked out
			depth += character in "([{"
			depth -= character in ")]}"
			top_level.append(character if depth == 0 else " ")
		arguments = "".join(top_level).split(",")
		if len(arguments) >= 3:
			last = call[len(",".join(arguments[:-1])) + 1 :].strip()
			found = re.fullmatch(r'__\("([^"]+)"\)', last)
			groups.append(found.group(1) if found else last)
	return groups


class TestButtonGroups(UnitTestCase):
	def test_every_grouped_button_is_in_the_ebelge_group(self):
		for path in sorted(JS_DIR.glob("*.js")):
			with self.subTest(file=path.name):
				self.assertEqual({group for group in button_groups(path.read_text(encoding="utf-8"))} - {GROUP}, set())

	def test_the_reader_finds_a_group(self):
		source = 'frm.add_custom_button(__("XML"), () => go(a, (b)), __("e-İrsaliye"));'
		self.assertEqual(button_groups(source), ["e-İrsaliye"])
