"""TASKS-500 item A5, DB-free: the patch that gives COA AMB its two Sales rights rows (Sales Manager, Marketing
Manager; level 0; Read, Write, Submit only), on a site with and without them.

The site is a stand-in that holds the DocPerm, Custom DocPerm and Role tables in lists and answers only the calls the
patch and the framework's own `setup_custom_perms` / `copy_perms` make (`db.get_value`, `db.exists`, `get_all`,
`new_doc`, `get_doc`, `clear_cache`). The framework's copy runs for real. The rule that Custom DocPerm REPLACES the
standard rights is proven against Frappe's real `get_valid_perms`."""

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


def standard_rows():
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

	def __init__(self, site, values=None):
		super().__init__(values or {})
		self._site = site

	def update(self, values):
		super().update(values)

	def insert(self, ignore_permissions=False):
		assert ignore_permissions
		row = {k: v for k, v in self.items() if not k.startswith("_")}
		row.setdefault("name", f"new-{len(self._site.custom) + 1}")
		self["name"] = row["name"]
		self._site.custom.append(row)
		self._site.inserted.append(row)
		return self


def matches(row, filters):
	return all(row.get(k) == v for k, v in filters.items())


class Site:
	def __init__(self, custom_rows=(), roles=ROLES_ON_SITE):
		self.standard = standard_rows()
		self.custom = [dict(r) for r in custom_rows]
		self.roles = set(roles)
		self.inserted, self.cleared = [], []

	def table(self, doctype):
		return {patch.CUSTOM: self.custom, patch.STANDARD: self.standard}[doctype]

	def get_value(self, doctype, filters, fields, as_dict=False):
		found = [r for r in self.table(doctype) if matches(r, filters)]
		return frappe._dict({f: found[0].get(f) for f in fields}) if found else None

	def exists(self, doctype, filters):
		if doctype == "Role":
			return filters if filters in self.roles else None
		return bool([r for r in self.table(doctype) if matches(r, filters)])

	def get_all(self, doctype, filters=None, fields=None, **k):
		found = [r for r in self.table(doctype) if matches(r, filters or {})]
		if fields == "*":
			return [frappe._dict(r) for r in found]
		return [frappe._dict({f: r.get(f) for f in fields}) for r in found]

	def new_doc(self, doctype):
		assert doctype == patch.CUSTOM, doctype
		return Row(self, {"doctype": doctype})

	def get_doc(self, values):
		assert values["doctype"] == patch.CUSTOM
		return Row(self, values)

	def run(self):
		said = []
		db = frappe._dict(get_value=self.get_value, exists=self.exists)
		with (
			mock.patch.object(frappe, "db", db),
			mock.patch.object(frappe, "get_all", self.get_all),
			mock.patch.object(frappe, "new_doc", self.new_doc),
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


class TestASiteWithTheRows(unittest.TestCase):
	def test_nothing_is_added_or_changed(self):
		site = Site(HELD)
		result, said = site.run()
		self.assertEqual(site.custom, HELD)
		self.assertEqual((site.inserted, site.cleared), ([], []))
		self.assertEqual(result, {"added": [], "copied": [], "kept": list(patch.ROLES), "missing_role": []})
		self.assertEqual(len(said), 3)
		self.assertIn(
			"Sales Manager level 0 is already there (c5: read, write, submit, export); left as it is", said[0]
		)
		self.assertIn(
			"total 0 added, 0 standard rows copied first, 2 already there, 0 roles missing", said[-1]
		)


class TestASiteWithOtherCustomRowsOnly(unittest.TestCase):
	def test_the_two_rows_are_added_and_no_other_row_is_touched(self):
		others = [r for r in HELD if r["role"] not in patch.ROLES or r["parent"] != "COA AMB"]
		site = Site(others)
		result, said = site.run()
		self.assertEqual(result["added"], list(patch.ROLES))
		self.assertEqual(result["copied"], [])  # Custom rows were there: no copy
		self.assertEqual(site.custom[: len(others)], others)
		for role in patch.ROLES:
			self.assertEqual(rights_of(site.inserted, role), [(0, 0, {"read", "write", "submit"})])
		# every box is written, Export (default 1 on the field) included
		for row in site.inserted:
			self.assertEqual(row["export"], 0)
			self.assertEqual(set(patch.BOXES) - set(row), set())
		self.assertEqual(site.cleared, ["COA AMB"])
		self.assertEqual(len(said), 4)  # two added, the cache, the total
		self.assertIn(
			"total 2 added, 0 standard rows copied first, 0 already there, 0 roles missing", said[-1]
		)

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


class TestASiteWithNoCustomRowsForTheCertificate(unittest.TestCase):
	def test_the_standard_rows_are_copied_first_then_the_two_added(self):
		site = Site([custom("Sales Manager", "other", parent="COA AMB2", read=1)])
		result, said = site.run()
		mine = [r for r in site.custom if r["parent"] == "COA AMB"]
		self.assertEqual([r["role"] for r in mine], [r["role"] for r in site.standard] + list(patch.ROLES))
		# the copies carry the standard rows' boxes, as the framework's copy_perms makes them
		for std in site.standard:
			self.assertEqual(rights_of(mine, std["role"]), rights_of([std], std["role"]))
		self.assertEqual(result["copied"], [r["role"] for r in site.standard])
		self.assertEqual(len(said), len(site.standard) + 4)
		self.assertIn(
			"COA AMB had no Custom DocPerm; standard row copied first: System Manager level 0", said[0]
		)
		self.assertIn(f"total 2 added, {len(site.standard)} standard rows copied first", said[-1])

	def test_nothing_to_add_copies_nothing(self):
		site = Site([], roles=("System Manager",))
		result, said = site.run()
		self.assertEqual((site.custom, site.cleared), ([], []))
		self.assertEqual(result["missing_role"], list(patch.ROLES))
		self.assertEqual(len(said), 3)
		self.assertIn("role Sales Manager does not exist on this site", said[0])


class TestRunAgain(unittest.TestCase):
	def test_a_second_run_adds_nothing(self):
		for start in ([], [r for r in HELD if r["role"] not in patch.ROLES]):
			site = Site(start)
			site.run()
			after_first = [dict(r) for r in site.custom]
			site.inserted.clear()
			result, said = site.run()
			self.assertEqual(site.custom, after_first)
			self.assertEqual((result["added"], result["copied"], site.inserted), ([], [], []))
			self.assertIn("total 0 added", said[-1])


class TestCustomDocPermReplacesTheStandardRights(unittest.TestCase):
	"""Frappe's real `get_valid_perms`: once a DocType has one Custom DocPerm, its standard rows no longer count.
	This is why the patch never writes the first Custom DocPerm of COA AMB without copying the standard rows."""

	def valid(self, custom_rows):
		standard = [frappe._dict(r) for r in standard_rows()]

		def get_perms_for(roles, perm_doctype="DocPerm"):
			rows = standard if perm_doctype == "DocPerm" else [frappe._dict(r) for r in custom_rows]
			return [r for r in rows if r.role in roles]

		with (
			mock.patch.object(perms, "get_roles", return_value=list(ROLES_ON_SITE)),
			mock.patch.object(perms, "get_perms_for", side_effect=get_perms_for),
			mock.patch.object(
				perms,
				"get_doctypes_with_custom_docperms",
				return_value=sorted({r["parent"] for r in custom_rows}),
			),
		):
			return sorted(p.role for p in perms.get_valid_perms("COA AMB", "user.u"))

	def test_without_custom_rows_the_standard_rows_hold(self):
		self.assertEqual(self.valid([]), ["Quality Inspector", "Quality Manager", "System Manager"])

	def test_one_custom_row_alone_replaces_them_all(self):
		self.assertEqual(
			self.valid([custom("Sales Manager", "x", read=1, write=1, submit=1)]), ["Sales Manager"]
		)


class TestShipping(unittest.TestCase):
	def test_the_patch_runs_after_the_model_sync_once(self):
		with open(os.path.join(PKG, "patches.txt"), encoding="utf8") as f:
			lines = [line.strip() for line in f]
		self.assertEqual(lines.count(PATCH_LINE), 1)
		self.assertGreater(lines.index(PATCH_LINE), lines.index("[post_model_sync]"))

	def test_no_fixture_ships_a_coa_amb_rights_row(self):
		with open(os.path.join(PKG, "fixtures", "custom_docperm.json"), encoding="utf8") as f:
			self.assertEqual([r for r in json.load(f) if r["parent"] == "COA AMB"], [])


if __name__ == "__main__":
	unittest.main()
