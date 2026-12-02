"""Review of TASKS-433, finding 13, DB-free: every text of this round that a user can see has its Spanish.

- the labels and descriptions of the fields the round added or changed: the three fields of `COA Filler`; the table
  "Filled By (all)" and the old text field on both certificates; the section and the three Raven fields of TDS
  Settings;
- every text the round's Python modules give to the framework's translation function;
- the file itself: three columns in every row, no source twice for the same context, no empty translation.

A row's third column is the framework's context: a field label is asked with its DocType as context first
(`__(df.label, null, df.parent)`), then without. The two labels "User" and "Role" of `COA Filler` have a row for
that DocType only, so that no other text of the site is touched."""

import ast
import csv
import json
import os
import unittest

import frappe.translate

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# DocType folder -> the fields of this round (None: every field of the DocType)
FIELDS = {
	"coa_filler": None,
	"coa_amb": ("fillers", "fillers_since_draft"),
	"coa_amb2": ("fillers", "fillers_since_draft"),
	"tds_settings": (
		"coa_raven_section",
		"coa_raven_bot",
		"coa_quality_raven_channel",
		"coa_share_raven_channel",
	),
}
MODULES = (
	"sales_only_shares.py",
	"certificate_rows.py",
	os.path.join("amb_w_tds", "doctype", "coa_filler", "coa_filler.py"),
)


def spanish_rows():
	with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf-8", newline="") as f:
		return [row for row in csv.reader(f) if row]


def spanish():
	"""(source, context or "") -> translation."""
	return {(row[0], row[2]): row[1] for row in spanish_rows()}


def doctype(folder):
	with open(os.path.join(PKG, "amb_w_tds", "doctype", folder, folder + ".json"), encoding="utf-8") as f:
		return json.load(f)


def translated_texts(path):
	"""Every text a Python file gives to `_`: a string, or a module constant that holds one."""
	with open(path, encoding="utf-8") as f:
		tree = ast.parse(f.read())
	constants = {
		target.id: node.value.value
		for node in ast.walk(tree)
		if isinstance(node, ast.Assign)
		and isinstance(node.value, ast.Constant)
		and isinstance(node.value.value, str)
		for target in node.targets
		if isinstance(target, ast.Name)
	}
	found = []
	for node in ast.walk(tree):
		if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("_", "t"):
			arg = node.args[0] if node.args else None
			if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
				found.append(arg.value)
			elif isinstance(arg, ast.Name) and arg.id in constants:
				found.append(constants[arg.id])
	return found


class TestTheFieldsOfTheRound(unittest.TestCase):
	def test_every_label_and_description_has_its_spanish(self):
		es = spanish()
		checked = 0
		for folder, names in FIELDS.items():
			meta = doctype(folder)
			fields = [f for f in meta["fields"] if names is None or f["fieldname"] in names]
			self.assertEqual(len(fields), len(names or meta["fields"]), folder)
			for field in fields:
				for key in ("label", "description"):
					text = field.get(key)
					self.assertTrue(text, (folder, field["fieldname"], key))
					found = es.get((text, meta["name"])) or es.get((text, ""))
					self.assertTrue((found or "").strip(), (folder, field["fieldname"], key))
					self.assertNotEqual(found, text, (folder, field["fieldname"], key))
					checked += 1
		self.assertEqual(checked, 2 * (3 + 2 + 2 + 4))

	def test_the_two_plain_labels_of_the_row_are_translated_for_that_doctype_only(self):
		es = spanish()
		self.assertEqual((es[("User", "COA Filler")], es[("Role", "COA Filler")]), ("Usuario", "Rol"))
		self.assertNotIn(("User", ""), es)
		self.assertNotIn(("Role", ""), es)
		# the framework keys a row that has a context as "source:context"
		src = __import__("inspect").getsource(frappe.translate.get_translation_dict_from_file)
		self.assertIn('key = item[0] + ":" + item[2]', src)

	def test_both_certificates_say_the_same_about_the_two_fields(self):
		one, two = (
			{
				f["fieldname"]: (f["label"], f["description"])
				for f in doctype(folder)["fields"]
				if f["fieldname"] in FIELDS[folder]
			}
			for folder in ("coa_amb", "coa_amb2")
		)
		self.assertEqual(one, two)


class TestTheTextsOfTheRoundsModules(unittest.TestCase):
	def test_every_text_given_to_the_translation_function_has_its_spanish(self):
		es = spanish()
		seen = []
		for module in MODULES:
			texts = translated_texts(os.path.join(PKG, module))
			self.assertTrue(texts, module)
			for text in texts:
				self.assertTrue(es.get((text, ""), "").strip(), (module, text))
				seen.append(text)
		# instrument: the scan sees the three sentences of the round
		for start in (
			"{0}: your user holds the role {1}",
			"A row of a shared or cancelled",
			"A row of the table",
		):
			self.assertTrue([t for t in seen if t.startswith(start)], start)


class TestTheFile(unittest.TestCase):
	def test_three_columns_no_source_twice_and_no_empty_translation(self):
		rows = spanish_rows()
		self.assertGreaterEqual(len(rows), 114)
		for row in rows:
			self.assertEqual(len(row), 3, row[0][:60])
			self.assertTrue(row[0].strip() and row[1].strip(), row[0][:60])
		self.assertEqual(len({(row[0], row[2]) for row in rows}), len(rows))
		with open(os.path.join(PKG, "translations", "es.csv"), "rb") as f:
			raw = f.read()
		self.assertTrue(raw.endswith(b"\n") and b"\r" not in raw)


if __name__ == "__main__":
	unittest.main()
