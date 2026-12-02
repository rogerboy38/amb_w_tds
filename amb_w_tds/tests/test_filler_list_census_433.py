"""TASKS-433 item C.8 (decision 498), DB-free: every reader and writer of the list of fillers, counted.

The letter asks for every other reader or writer of `fillers_since_draft` (form scripts, list views, print formats,
reports, the shipped Client and Server Scripts, the web pages, the lot app) to be moved to the table. The count at
this commit: there is NONE outside the certificate's rules, the two DocTypes and the two patches. This file pins
that count, so that a reader or writer added later is noticed:

- the old text field is named in five shipped files and nowhere else in the app (code, form scripts, fixtures,
  print formats, reports, pages, templates);
- the table and its row DocType are named only by the rules, the row's own files, the two DocTypes and the patch
  (and, in their text only, by hooks.py and the module of the rows written by themselves);
- the lot app names neither (it reads `filled_by` only, which did not change)."""

import importlib.util
import os
import re
import unittest

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SHIPPED = (".py", ".js", ".json", ".html", ".css", ".csv", ".txt", ".md", ".jinja", ".vue", ".ts", ".hold")
OLD_FIELD_FILES = [
	"amb_w_tds/doctype/coa_amb/coa_amb.json",
	"amb_w_tds/doctype/coa_amb2/coa_amb2.json",
	"certificate_rules.py",
	"patches/t427_fillers_one_per_line.py",
	"patches/t433_fillers_to_rows.py",
]


def files_naming(root, pattern, skip=("tests",)):
	found = []
	for folder, dirs, files in os.walk(root):
		dirs[:] = [d for d in dirs if d not in skip and d not in ("node_modules", "__pycache__", ".git")]
		for name in files:
			if not name.endswith(SHIPPED):
				continue
			with open(os.path.join(folder, name), encoding="utf8", errors="replace") as f:
				if re.search(pattern, f.read()):
					found.append(os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/"))
	return sorted(found)


class TestWhoNamesTheListOfFillers(unittest.TestCase):
	def test_the_old_text_field_is_named_in_five_shipped_files(self):
		self.assertEqual(files_naming(PKG, r"fillers_since_draft|FILLERS_FIELD"), OLD_FIELD_FILES)

	def test_no_form_script_fixture_print_format_report_or_page_names_it(self):
		for folder in ("public", "fixtures", "www", "templates", "api", "config", "workspace"):
			if os.path.isdir(os.path.join(PKG, folder)):
				self.assertEqual(files_naming(os.path.join(PKG, folder), r"fillers_since_draft"), [], folder)
		for form_script in ("coa_amb/coa_amb.js", "coa_amb2/coa_amb2.js"):
			path = os.path.join(PKG, "amb_w_tds", "doctype", *form_script.split("/"))
			if os.path.exists(path):
				with open(path, encoding="utf8") as f:
					self.assertNotRegex(f.read(), r"fillers|filled_by", form_script)

	def test_the_table_is_named_by_the_rules_the_doctypes_and_the_patch_only(self):
		pattern = r"COA Filler|FILLERS_TABLE|FILLER_ROW_DOCTYPE|[\"'`]fillers[\"'`]"
		self.assertEqual(
			files_naming(PKG, pattern),
			[
				"amb_w_tds/doctype/coa_amb/coa_amb.json",
				"amb_w_tds/doctype/coa_amb2/coa_amb2.json",
				"amb_w_tds/doctype/coa_filler/coa_filler.json",
				"amb_w_tds/doctype/coa_filler/coa_filler.py",
				# review of TASKS-433, findings 1 and 2: the two files that say, in their text only, that the row's
				# controller refuses a row written by itself (neither reads nor writes the table)
				"certificate_rows.py",
				"certificate_rules.py",
				# TASKS-437 item D.2: reads the row DocType's META only (the length of `role`), never a row
				"filler_role.py",
				"hooks.py",
				"patches/t433_fillers_to_rows.py",
				# review of TASKS-433, finding 13: the Spanish of the row's two plain labels, for that DocType only
				"translations/es.csv",
			],
		)

	def test_the_lot_app_names_neither(self):
		spec = importlib.util.find_spec("amb_w_spc")
		if spec is None or not spec.submodule_search_locations:
			self.skipTest("the lot app is not on the path")
		root = next(iter(spec.submodule_search_locations))
		self.assertEqual(files_naming(root, r"fillers_since_draft|COA Filler|[\"'`]fillers[\"'`]"), [])
		# what it does read is the last filler, which this item did not change
		self.assertIn("sfc_manufacturing/lot_quality.py", files_naming(root, r"[\"'`]filled_by[\"'`]"))


if __name__ == "__main__":
	unittest.main()
