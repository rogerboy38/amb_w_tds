"""TASKS-427 site defect 2 (item B.5), DB-free: the Item's four last-certificate entries arrive by a fixture file of
their own.

Frappe imports a fixture file entry by entry and gives up on the WHOLE file at the first entry whose DocType the
site lacks (`frappe.utils.fixtures.import_fixtures`: "Skipping fixture syncing from the file ..."; the entries
after it are not created, and nothing fails). `fixtures/custom_field.json` names many DocTypes of other apps, and
the four Item entries are its last ones: on a site that lacks any of those DocTypes they were silently not created
and item B.5 silently did nothing.

They are shipped ALSO in `fixtures/custom_field_item_last_coa.json`, which names nothing a site with ERPNext and
this app can lack. Pinned here: the two copies are the same field for field; the small file names no other DocType;
the framework imports it, right after `custom_field.json` and also when that file is given up; `export-fixtures`
with this app's hook never writes it; an entry imported twice is one record."""

import ast
import importlib
import json
import os
import unittest
from unittest import mock

import frappe

from amb_w_tds import item_last_certificate as last

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FIXTURES = os.path.join(PKG, "fixtures")
BIG, SMALL = "custom_field.json", "custom_field_item_last_coa.json"
NAMES = ["Item-last_coa_section", "Item-last_coa_date", "Item-last_coa_result", "Item-last_coa_reference"]
ALLOWED_DOCTYPES = {"Custom Field", "Item", "COA AMB"}
# the fields of a Custom Field whose value names a DocType when the fieldtype says so
OPTIONS_NAME_A_DOCTYPE = ("Link", "Table", "Table MultiSelect")
FRAPPE = os.path.dirname(os.path.abspath(frappe.__file__))
FIXTURES_PY = os.path.join("utils", "fixtures.py")
IMPORT_FILE_PY = os.path.join("modules", "import_file.py")
ERPNEXT_ITEM = "/home/frappe/frappe-bench/apps/erpnext/erpnext/stock/doctype/item/item.json"


def _json(name):
	with open(os.path.join(FIXTURES, name), encoding="utf8") as f:
		return json.load(f)


def framework_function(relative, name):
	"""-> the source text of one top-level function of the installed Frappe, read from its file. The module is not
	imported: `frappe.utils.fixtures` imports the data import, whose own imports open a log file of the bench at
	import time, and a test has no bench."""
	with open(os.path.join(FRAPPE, relative), encoding="utf8") as f:
		source = f.read()
	for node in ast.parse(source).body:
		if isinstance(node, ast.FunctionDef) and node.name == name:
			return ast.get_source_segment(source, node)
	raise AssertionError(f"{relative} has no function {name}")


def run_framework_function(relative, name, namespace):
	"""Compile the framework's own function from its file and return it, bound to `namespace` in place of its
	module's names (the real `frappe` and `os`, and a stand-in for what it imports from the data import)."""
	scope = {"frappe": frappe, "os": os, **namespace}
	exec(compile(framework_function(relative, name), os.path.join(FRAPPE, relative), "exec"), scope)
	return scope[name]


def doctypes_named(entries):
	"""Every DocType a list of Custom Field entries needs on the site: the entry's own, the one it is a field of,
	and the one a Link or Table field points to."""
	named = set()
	for row in entries:
		named.add(row.get("doctype"))
		named.add(row.get("dt"))
		if row.get("fieldtype") in OPTIONS_NAME_A_DOCTYPE:
			named.add(row.get("options"))
	return named


class TestTheSmallFile(unittest.TestCase):
	def setUp(self):
		self.small = _json(SMALL)
		self.big = {row["name"]: row for row in _json(BIG)}

	def test_it_carries_the_four_entries_in_dependency_order(self):
		self.assertEqual([row["name"] for row in self.small], NAMES)
		self.assertEqual([row["fieldname"] for row in self.small[1:]], list(last.FIELDS))
		# an entry is inserted after a field that exists when it is imported: an earlier entry of this file, or
		# (the section) a field of ERPNext's Item. Frappe refuses an unknown `insert_after` with DoesNotExistError,
		# which would give up this file too.
		earlier = []
		for row in self.small[1:]:
			earlier.append(self.small[len(earlier)]["fieldname"])
			self.assertIn(row["insert_after"], earlier, row["name"])
		if os.path.exists(ERPNEXT_ITEM):
			with open(ERPNEXT_ITEM, encoding="utf8") as f:
				self.assertIn(self.small[0]["insert_after"], json.load(f)["field_order"])

	def test_the_two_copies_are_identical_field_for_field(self):
		for row in self.small:
			other = self.big.get(row["name"])
			self.assertIsNotNone(other, f"{row['name']} is not in {BIG}")
			differ = sorted(
				k for k in set(row) | set(other) if row.get(k, "<absent>") != other.get(k, "<absent>")
			)
			self.assertEqual(differ, [], f"{row['name']}: {SMALL} and {BIG} differ; copy the entry of {BIG}")
			self.assertEqual(row, other)

	def test_no_other_last_certificate_entry_is_left_out(self):
		in_big = sorted(
			name
			for name, row in self.big.items()
			if row["dt"] == "Item" and row["fieldname"].startswith("last_coa")
		)
		self.assertEqual(in_big, sorted(NAMES))

	def test_it_names_no_doctype_a_site_can_lack(self):
		self.assertEqual(doctypes_named(self.small), ALLOWED_DOCTYPES)
		for row in self.small:
			self.assertEqual((row["doctype"], row["dt"]), ("Custom Field", "Item"), row["name"])
			self.assertEqual(row["name"], f"{row['dt']}-{row['fieldname']}")  # Custom Field's own naming

	def test_instrument_the_big_file_names_doctypes_of_other_apps(self):
		"""The reason for the small file, and the detector's positive: the big file names DocTypes of apps a site
		need not have, in entries that come before the four."""
		entries = _json(BIG)
		first = min(i for i, row in enumerate(entries) if row["name"] in NAMES)
		before = doctypes_named(entries[:first]) - ALLOWED_DOCTYPES
		self.assertGreater(len(before), 10)
		self.assertIn("Payroll Entry", before)

	def test_it_is_written_as_an_export_writes(self):
		"""The same text form as `custom_field.json` (`frappe.as_json`: one space, sorted keys), so a copy of an
		entry is a copy of its lines."""
		with open(os.path.join(FIXTURES, SMALL), encoding="utf8") as f:
			raw = f.read()
		self.assertEqual(raw, json.dumps(self.small, indent=1, sort_keys=True, ensure_ascii=False) + "\n")


class TestTheFrameworkImportsIt(unittest.TestCase):
	"""`frappe.utils.fixtures.import_fixtures` itself is run, on this app's real fixtures folder, with the import of
	one file stood in for."""

	def run_import(self, importer):
		import_fixtures = run_framework_function(FIXTURES_PY, "import_fixtures", {"import_doc": importer})
		with (
			mock.patch.object(frappe, "get_app_path", lambda app, *parts: os.path.join(PKG, *parts)),
			mock.patch("builtins.print") as printed,
		):
			import_fixtures("amb_w_tds")
		return [call.args[0] for call in printed.call_args_list]

	def test_it_is_imported_right_after_the_big_file(self):
		seen = []
		self.run_import(lambda path, sort=False: seen.append(os.path.basename(path)))
		self.assertIn(SMALL, seen)
		self.assertEqual(seen.index(SMALL), seen.index(BIG) + 1)
		self.assertEqual(seen, sorted(seen))

	def test_it_is_imported_when_the_big_file_is_given_up(self):
		"""The site run's case: `custom_field.json` stops at an entry whose DocType the site lacks."""
		seen = []

		def importer(path, sort=False):
			name = os.path.basename(path)
			if name == BIG:
				raise frappe.DoesNotExistError("DocType ZZ Absent Doctype not found")
			seen.append(name)

		printed = self.run_import(importer)
		self.assertIn(SMALL, seen)
		self.assertNotIn(BIG, seen)
		self.assertEqual(
			printed,
			[f"Skipping fixture syncing from the file {BIG}. Reason: DocType ZZ Absent Doctype not found"],
		)

	def test_a_file_is_given_up_whole_at_its_first_failing_entry(self):
		"""Frappe, as read: one `try` around the import of a FILE, and the importer walks the file's entries in
		order with no `try` of its own, so the entries after the failing one are not created."""
		source = framework_function(FIXTURES_PY, "import_fixtures")
		self.assertIn("fixture_files = sorted(os.listdir(fixtures_path))", source)
		self.assertIn("except (ImportError, frappe.DoesNotExistError) as e:", source)
		by_path = framework_function(IMPORT_FILE_PY, "import_file_by_path")
		self.assertIn("for doc in docs:", by_path)
		self.assertEqual(
			by_path.count("except"), 2
		)  # reading the file; a DocType's stored hash: not the import


class TestAnExportDoesNotWriteIt(unittest.TestCase):
	"""`frappe.utils.fixtures.export_fixtures` itself is run with this app's `fixtures` hook; the writer is stood
	in for."""

	def exported(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		written = []

		def get_hooks(hook=None, default=None, app_name=None):
			return list(getattr(hooks, hook, None) or [])

		export_fixtures = run_framework_function(
			FIXTURES_PY, "export_fixtures", {"export_json": lambda doctype, path, **kw: written.append(path)}
		)
		with (
			mock.patch.object(frappe, "get_hooks", get_hooks),
			mock.patch.object(frappe, "get_app_path", lambda app, *parts: os.path.join(PKG, *parts)),
			mock.patch("builtins.print"),
		):
			export_fixtures("amb_w_tds")
		return [os.path.relpath(path, FIXTURES) for path in written]

	def test_an_export_writes_the_big_file_and_not_the_small_one(self):
		written = self.exported()
		self.assertIn(BIG, written)
		self.assertNotIn(SMALL, written)
		self.assertTrue(all(os.sep not in name for name in written), written)

	def test_the_hook_would_put_the_four_entries_back_in_the_big_file(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		custom_field = [
			f for f in hooks.fixtures if isinstance(f, dict) and f.get("doctype") == "Custom Field"
		]
		self.assertEqual(len(custom_field), 1)
		self.assertIn(["dt", "in", hooks._AMB_W_TDS_DOCTYPES], custom_field[0]["or_filters"])
		self.assertIn("Item", hooks._AMB_W_TDS_DOCTYPES)
		self.assertFalse(custom_field[0].get("prefix"))

	def test_an_export_deletes_no_file(self):
		source = framework_function(FIXTURES_PY, "export_fixtures")
		for word in ("remove", "unlink", "rmtree", "listdir"):
			self.assertNotIn(word, source)


class TestAnEntryImportedTwiceIsOneRecord(unittest.TestCase):
	def test_both_files_give_the_same_four_names(self):
		"""Imported in the framework's order into a store keyed by the record's name (a Custom Field's primary
		key), the two files leave four last-certificate records, each as the small file writes it."""
		store = {}
		for name in sorted([BIG, SMALL]):
			for row in _json(name):
				if row["name"] in NAMES:
					store[row["name"]] = row
		self.assertEqual(sorted(store), sorted(NAMES))
		self.assertEqual([store[name] for name in NAMES], _json(SMALL))

	def test_what_frappe_does_with_a_record_that_exists(self):
		"""Frappe, as read: a fixture is imported with `force=True` at every migrate; a record that exists is
		deleted "for reload" (the row only: `on_trash` is not run, so no Property Setter of the field goes and no
		column is dropped) and inserted again from the file. It is what every migrate already does to every entry
		of every fixture file."""
		data_import = os.path.join("core", "doctype", "data_import", "data_import.py")
		self.assertIn("force=True", framework_function(data_import, "import_doc"))
		source = framework_function(IMPORT_FILE_PY, "import_doc")
		self.assertIn("if frappe.db.exists(doc.doctype, doc.name):", source)
		self.assertIn("delete_old_doc(doc, reset_permissions)", source)
		self.assertIn("doc.insert()", source)
		self.assertIn("for_reload=True", framework_function(IMPORT_FILE_PY, "delete_old_doc"))
		deleting = framework_function(os.path.join("model", "delete_doc.py"), "delete_doc")
		guarded = deleting[deleting.index("if not for_reload:") :]
		self.assertLess(
			guarded.index('doc.run_method("on_trash")'), guarded.index("update_naming_series(doc)")
		)


if __name__ == "__main__":
	unittest.main()
