"""TASKS-500 item A5, DB-free: COA AMB gives Sales Manager and Marketing Manager level 0 Read, Write and Submit only.

- The model: the two rows are standard rows of `coa_amb.json`. Frappe's REAL `get_valid_perms` shows that a site
  with no Custom DocPerm for COA AMB gets them from the model, and that a TEST-like site (Custom DocPerm rows that
  already hold them) gets exactly what it had.
- The patch: on a site with Custom DocPerm for COA AMB it adds the two rows where they are missing and touches no
  other row; with no Custom DocPerm for COA AMB it writes nothing. The site is a stand-in that holds the Custom
  DocPerm and Role tables in lists and answers only the calls the patch makes (`db.get_value`, `db.exists`,
  `get_doc`, `clear_cache`)."""

import json
import os
import unittest
from unittest import mock

import frappe
import frappe.permissions as perms

from amb_w_tds.patches import t500_coa_amb_sales_rights as patch

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PATCH_LINE = "amb_w_tds.patches.t500_coa_amb_sales_rights"
ROLES_ON_SITE = ("System Manager", "Quality Manager", "Quality Inspector", "Quality User", *patch.ROLES)


def model_rows():
	"""The standard rights of COA AMB as the app ships them (its DocType JSON)."""
	with open(os.path.join(PKG, "amb_w_tds", "doctype", "coa_amb", "coa_amb.json"), encoding="utf8") as f:
		rows = json.load(f)["permissions"]
	return [
		dict(
			{b: r.get(b, 0) for b in patch.BOXES},
			name=f"std-{i}",
			parent="COA AMB",
			role=r["role"],
			permlevel=r.get("permlevel", 0),
			if_owner=r.get("if_owner", 0),
		)
		for i, r in enumerate(rows)
	]


def custom(role, name, permlevel=0, if_owner=0, parent="COA AMB", **boxes):
	row = {b: 0 for b in patch.BOXES}
	row.update(boxes)
	row.update(name=name, parent=parent, role=role, permlevel=permlevel, if_owner=if_owner)
	return row


class Row(frappe._dict):
	"""A Custom DocPerm being inserted."""

	def __init__(self, site, values):
		super().__init__(values)
		self._site = site

	def insert(self, ignore_permissions=False):
		assert ignore_permissions
		row = {k: v for k, v in self.items() if not k.startswith("_")}
		row["name"] = f"new-{len(self._site.custom) + 1}"
		self["name"] = row["name"]
		self._site.custom.append(row)
		self._site.inserted.append(row)
		return self


def matches(row, filters):
	return all(row.get(k) == v for k, v in filters.items())


class Site:
	def __init__(self, custom_rows=(), roles=ROLES_ON_SITE):
		self.custom = [dict(r) for r in custom_rows]
		self.roles = set(roles)
		self.inserted, self.cleared = [], []

	def get_value(self, doctype, filters, fields, as_dict=False):
		assert doctype == patch.CUSTOM, doctype
		found = [r for r in self.custom if matches(r, filters)]
		return frappe._dict({f: found[0].get(f) for f in fields}) if found else None

	def exists(self, doctype, filters):
		if doctype == "Role":
			return filters if filters in self.roles else None
		assert doctype == patch.CUSTOM, doctype
		return bool([r for r in self.custom if matches(r, filters)])

	def get_doc(self, values):
		assert values["doctype"] == patch.CUSTOM
		return Row(self, values)

	def run(self):
		said = []
		db = frappe._dict(get_value=self.get_value, exists=self.exists)
		with (
			mock.patch.object(frappe, "db", db),
			mock.patch.object(frappe, "get_doc", self.get_doc),
			mock.patch.object(frappe, "clear_cache", lambda doctype=None: self.cleared.append(doctype)),
			mock.patch("builtins.print", lambda *a: said.append(" ".join(map(str, a)))),
		):
			result = patch.execute()
		return result, said


def rights_of(rows, role):
	return [
		(r["permlevel"], r["if_owner"], {b for b in patch.BOXES if r.get(b)})
		for r in rows
		if r["role"] == role
	]


# a site whose rights were set in the Role Permission Manager and that already holds the two rows (TEST's case),
# with a duplicated role as TEST has
HELD = [
	custom("System Manager", "c1", read=1, write=1, create=1, submit=1, cancel=1, amend=1, delete=1),
	custom("Quality Manager", "c2", read=1, write=1, create=1, submit=1, cancel=1, amend=1),
	custom("Quality Manager", "c3", read=1, write=1),
	custom("Quality User", "c4", read=1, write=1, create=1),
	custom("Sales Manager", "c5", read=1, write=1, submit=1, export=1),
	custom("Marketing Manager", "c6", read=1, write=1, submit=1),
	custom("Sales Manager", "other", parent="COA AMB2", read=1),
]
WITHOUT_THE_TWO = [r for r in HELD if r["role"] not in patch.ROLES or r["parent"] != "COA AMB"]


class TestTheModel(unittest.TestCase):
	def test_the_two_rows_are_standard_rows_with_read_write_submit_only(self):
		rows = model_rows()
		for role in patch.ROLES:
			self.assertEqual(rights_of(rows, role), [(0, 0, {"read", "write", "submit"})])
		# the three rows that were there are unchanged
		self.assertEqual(
			[r["role"] for r in rows[:3]], ["System Manager", "Quality Manager", "Quality Inspector"]
		)


class RealValidPerms:
	"""Frappe's real `get_valid_perms` over the model's rows (DocPerm) and a site's Custom DocPerm rows."""

	@staticmethod
	def valid(custom_rows, role):
		standard = [frappe._dict(r) for r in model_rows()]

		def get_perms_for(roles, perm_doctype="DocPerm"):
			rows = standard if perm_doctype == "DocPerm" else [frappe._dict(r) for r in custom_rows]
			return [r for r in rows if r.role in roles]

		with (
			mock.patch.object(perms, "get_roles", return_value=[role]),
			mock.patch.object(perms, "get_perms_for", side_effect=get_perms_for),
			mock.patch.object(
				perms,
				"get_doctypes_with_custom_docperms",
				return_value=sorted({r["parent"] for r in custom_rows}),
			),
		):
			return [
				(p.permlevel or 0, {b for b in patch.BOXES if p.get(b)})
				for p in perms.get_valid_perms("COA AMB", "user.u")
			]


class TestRealValidPerms(unittest.TestCase):
	def test_a_site_with_no_custom_docperm_gets_the_rows_from_the_model(self):
		for role in patch.ROLES:
			self.assertEqual(RealValidPerms.valid([], role), [(0, {"read", "write", "submit"})], role)

	def test_a_test_like_site_is_unchanged_by_the_model_and_by_the_patch(self):
		site = Site(HELD)
		before = {role: RealValidPerms.valid(site.custom, role) for role in ROLES_ON_SITE}
		site.run()
		after = {role: RealValidPerms.valid(site.custom, role) for role in ROLES_ON_SITE}
		self.assertEqual(after, before)
		# what it had: its Custom rows, the model's standard rows ignored
		self.assertEqual(before["Sales Manager"], [(0, {"read", "write", "submit", "export"})])
		self.assertEqual(before["Quality Inspector"], [])

	def test_one_custom_row_alone_replaces_the_model_rows(self):
		lone = [custom("Quality Manager", "x", read=1)]
		self.assertEqual(RealValidPerms.valid(lone, "Sales Manager"), [])

	def test_a_site_with_custom_rows_without_the_two_gets_them_from_the_patch(self):
		site = Site(WITHOUT_THE_TWO)
		self.assertEqual(RealValidPerms.valid(site.custom, "Sales Manager"), [])
		site.run()
		for role in patch.ROLES:
			self.assertEqual(
				RealValidPerms.valid(site.custom, role), [(0, {"read", "write", "submit"})], role
			)


class TestASiteWithTheRows(unittest.TestCase):
	def test_nothing_is_added_or_changed(self):
		site = Site(HELD)
		result, said = site.run()
		self.assertEqual(site.custom, HELD)
		self.assertEqual((site.inserted, site.cleared), ([], []))
		self.assertEqual(result, {"added": [], "kept": list(patch.ROLES), "missing_role": [], "custom": True})
		self.assertEqual(len(said), 3)
		self.assertIn(
			"Sales Manager level 0 is already there (c5: read, write, submit, export); left as it is", said[0]
		)
		self.assertIn("total 0 added, 2 already there, 0 roles missing", said[-1])


class TestASiteWithOtherCustomRowsOnly(unittest.TestCase):
	def test_the_two_rows_are_added_and_no_other_row_is_touched(self):
		site = Site(WITHOUT_THE_TWO)
		result, said = site.run()
		self.assertEqual(result["added"], list(patch.ROLES))
		self.assertEqual(site.custom[: len(WITHOUT_THE_TWO)], WITHOUT_THE_TWO)
		for role in patch.ROLES:
			self.assertEqual(rights_of(site.inserted, role), [(0, 0, {"read", "write", "submit"})])
		for row in site.inserted:
			self.assertEqual(row["export"], 0)
			self.assertEqual(set(patch.BOXES) - set(row), set())
		self.assertEqual(site.cleared, ["COA AMB"])
		self.assertEqual(len(said), 4)  # two added, the cache, the total
		self.assertIn("total 2 added, 0 already there, 0 roles missing", said[-1])

	def test_one_there_one_missing_adds_one(self):
		site = Site([r for r in HELD if r["name"] != "c6"])
		result, _said = site.run()
		self.assertEqual((result["added"], result["kept"]), (["Marketing Manager"], ["Sales Manager"]))
		self.assertEqual(len(site.inserted), 1)

	def test_an_only_if_creator_row_or_another_level_is_not_the_row(self):
		rows = [
			custom("Quality Manager", "c2", read=1, write=1),
			custom("Sales Manager", "c7", if_owner=1, read=1),
			custom("Marketing Manager", "c8", permlevel=1, read=1),
		]
		site = Site(rows)
		result, _said = site.run()
		self.assertEqual(result["added"], list(patch.ROLES))
		self.assertEqual(site.custom[:3], rows)

	def test_custom_rows_only_at_level_1_still_govern_the_certificate(self):
		# Custom DocPerm at ANY level replaces the standard rows (get_valid_perms asks only "is there one")
		rows = [custom("Quality Manager", "c9", permlevel=1, read=1)]
		site = Site(rows)
		result, _said = site.run()
		self.assertEqual((result["custom"], result["added"]), (True, list(patch.ROLES)))
		self.assertEqual(RealValidPerms.valid(rows, "Sales Manager"), [])

	def test_a_missing_role_in_a_direct_execute_is_said_and_not_added(self):
		# a guard only: in a migrate the model sync creates the Role before the patch runs
		site = Site(WITHOUT_THE_TWO, roles=("System Manager", "Sales Manager"))
		result, said = site.run()
		self.assertEqual(
			(result["added"], result["missing_role"]), (["Sales Manager"], ["Marketing Manager"])
		)
		self.assertTrue(any("role Marketing Manager does not exist on this site" in line for line in said))


class TestASiteWithNoCustomRowsForTheCertificate(unittest.TestCase):
	def test_nothing_is_written_and_it_says_the_model_rows_apply(self):
		other = [custom("Sales Manager", "other", parent="COA AMB2", read=1)]
		site = Site(other)
		result, said = site.run()
		self.assertEqual((site.custom, site.inserted, site.cleared), (other, [], []))
		self.assertEqual(result, {"added": [], "kept": [], "missing_role": [], "custom": False})
		self.assertEqual(
			said,
			[
				"t500_coa_amb_sales_rights: COA AMB has no Custom DocPerm; its standard rows apply, the model gives "
				"Sales Manager, Marketing Manager level 0 read, write, submit; nothing written",
				"t500_coa_amb_sales_rights: total 0 added, 0 already there, 0 roles missing",
			],
		)


class TestRunAgain(unittest.TestCase):
	def test_a_second_run_adds_nothing(self):
		for start in ([], WITHOUT_THE_TWO):
			site = Site(start)
			site.run()
			after_first = [dict(r) for r in site.custom]
			site.inserted.clear()
			result, said = site.run()
			self.assertEqual(site.custom, after_first)
			self.assertEqual((result["added"], site.inserted), ([], []))
			self.assertIn("total 0 added", said[-1])


class TestShipping(unittest.TestCase):
	def test_the_patch_runs_after_the_model_sync_once(self):
		with open(os.path.join(PKG, "patches.txt"), encoding="utf8") as f:
			lines = [line.strip() for line in f]
		self.assertEqual(lines.count(PATCH_LINE), 1)
		self.assertGreater(lines.index(PATCH_LINE), lines.index("[post_model_sync]"))

	def test_no_fixture_ships_a_coa_amb_rights_row(self):
		with open(os.path.join(PKG, "fixtures", "custom_docperm.json"), encoding="utf8") as f:
			self.assertEqual([r for r in json.load(f) if r["parent"] == "COA AMB"], [])

	def test_the_patch_has_no_copy_branch(self):
		import inspect

		source = inspect.getsource(patch)
		self.assertNotIn("setup_custom_perms(", source)
		self.assertNotIn("copy_perms(", source)


if __name__ == "__main__":
	unittest.main()
