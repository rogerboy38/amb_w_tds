"""TASKS-428 item F.1 (decisions 474 and 476), DB-free: the type of a specification.

- the Custom Field `TDS Product Specification.custom_specification_type` (Select Analysis / Receipt, default
  Analysis, required, in the list view and the standard filter), shipped in `fixtures/custom_field.json` and ALSO in a
  file of its own, `fixtures/custom_field_specification_type.json`, which names nothing a site with this app can lack
  (the reason: TASKS-427's site run, see `test_item_fields_own_fixture_427`);
- the reader `certificate_rules.specification_types` / `amb_w_tds.receipt.specification_type`: "Receipt" only for the
  exact word, "Analysis" for everything else, one read, no read at all where the field is absent;
- the `validate` rule of the specification: a Receipt specification has rows, and every row is a grade row;
- the Spanish of every new text."""

import json
import os
import types
import unittest
from contextlib import ExitStack, contextmanager
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds import receipt
from amb_w_tds.tests.test_item_fields_own_fixture_427 import (
	FIXTURES_PY,
	PKG,
	doctypes_named,
	run_framework_function,
)
from amb_w_tds.tests.test_spanish_of_the_round_433 import spanish, translated_texts

BIG, OWN = "custom_field.json", "custom_field_specification_type.json"
# A DocType's name is not translated by this app's file. The three texts of `receipt.receipt_line` get their Spanish
# with item F.6.
NOT_HERE = {"COA AMB2", "Receipt: pending", "Receipt: OK ({0})", "Receipt: rejected ({0})"}
NAME = "TDS Product Specification-custom_specification_type"
SPEC_JSON = os.path.join(
	PKG, "amb_w_tds", "doctype", "tds_product_specification", "tds_product_specification.json"
)


def _json(name):
	with open(os.path.join(PKG, "fixtures", name), encoding="utf8") as f:
		return json.load(f)


def _throw(msg, *a, **k):
	raise frappe.ValidationError(msg)


class TestTheField(unittest.TestCase):
	def setUp(self):
		self.entry = {row["name"]: row for row in _json(BIG)}[NAME]

	def test_the_field_as_the_letter_and_the_brief_say(self):
		e = self.entry
		self.assertEqual(
			(e["dt"], e["fieldname"], e["fieldtype"], e["options"], e["default"]),
			(
				"TDS Product Specification",
				"custom_specification_type",
				"Select",
				"Analysis\nReceipt",
				"Analysis",
			),
		)
		self.assertEqual((e["reqd"], e["in_list_view"], e["in_standard_filter"]), (1, 1, 1))
		self.assertEqual((e["allow_on_submit"], e["hidden"], e["read_only"]), (0, 0, 0))
		self.assertEqual(e["fieldname"], rules.SPECIFICATION_TYPE_FIELD)
		self.assertEqual(
			e["options"].split("\n"), [rules.ANALYSIS_SPECIFICATION, rules.RECEIPT_SPECIFICATION]
		)

	def test_it_is_inserted_after_a_field_the_specification_has(self):
		"""Frappe refuses an unknown `insert_after` (DoesNotExistError), which would give up the whole file."""
		with open(SPEC_JSON, encoding="utf8") as f:
			fields = [df["fieldname"] for df in json.load(f)["fields"]]
		self.assertIn(self.entry["insert_after"], fields)
		self.assertEqual(self.entry["insert_after"], "product_item")

	def test_the_own_file_is_the_same_entry_and_names_nothing_a_site_can_lack(self):
		own = _json(OWN)
		self.assertEqual(own, [self.entry])
		self.assertEqual(doctypes_named(own), {"Custom Field", "TDS Product Specification"})
		self.assertEqual(self.entry["name"], f"{self.entry['dt']}-{self.entry['fieldname']}")

	def test_the_own_file_is_written_as_an_export_writes(self):
		with open(os.path.join(PKG, "fixtures", OWN), encoding="utf-8") as f:
			raw = f.read()
		self.assertEqual(raw, json.dumps(_json(OWN), indent=1, sort_keys=True, ensure_ascii=False) + "\n")

	def test_the_framework_imports_the_own_file_also_when_the_big_file_is_given_up(self):
		seen = []

		def importer(path, sort=False):
			name = os.path.basename(path)
			if name == BIG:
				raise frappe.DoesNotExistError("DocType ZZ Absent Doctype not found")
			seen.append(name)

		import_fixtures = run_framework_function(FIXTURES_PY, "import_fixtures", {"import_doc": importer})
		with (
			mock.patch.object(frappe, "get_app_path", lambda app, *parts: os.path.join(PKG, *parts)),
			mock.patch("builtins.print"),
		):
			import_fixtures("amb_w_tds")
		self.assertIn(OWN, seen)
		self.assertNotIn(BIG, seen)

	def test_the_hook_exports_it_into_the_big_file_only(self):
		import importlib

		hooks = importlib.import_module("amb_w_tds.hooks")
		self.assertIn("TDS Product Specification", hooks._AMB_W_TDS_DOCTYPES)
		self.assertFalse(
			[f for f in hooks.fixtures if isinstance(f, dict) and f.get("prefix")],
			"no fixture entry writes a second Custom Field file",
		)


@contextmanager
def site(stored=None, has_field=True):
	"""`stored`: {specification name: its stored type}; a name not in it does not exist."""
	stored = stored or {}
	reads = []

	def get_all(doctype, filters=None, fields=None, **kw):
		reads.append((doctype, filters, fields))
		asked = {rules.folded(n) for n in filters["name"][1]}
		return [
			frappe._dict(name=name, custom_specification_type=kind)
			for name, kind in stored.items()
			if rules.folded(name) in asked
		]

	fake = types.SimpleNamespace(
		get_meta=lambda dt: types.SimpleNamespace(
			has_field=lambda f: has_field
			and dt == rules.SPECIFICATION_DOCTYPE
			and f == rules.SPECIFICATION_TYPE_FIELD
		),
		get_all=get_all,
		reads=reads,
	)
	with mock.patch.object(rules, "frappe", fake):
		yield fake


class TestTheReader(unittest.TestCase):
	def test_only_the_exact_word_is_receipt(self):
		stored = {
			"S-R": "Receipt",
			"S-A": "Analysis",
			"S-E": "",
			"S-N": None,
			"S-L": "receipt",
			"S-T": "Receipt ",
			"S-X": "Recepción",
		}
		with site(stored):
			got = rules.specification_types([*stored, "S-MISSING"])
		self.assertEqual(got.pop("S-R"), "Receipt")
		self.assertEqual(set(got.values()), {"Analysis"})
		self.assertEqual(len(got), 7)

	def test_one_read_for_many_names_each_asked_once_and_empty_names_not_asked(self):
		with site({"S-R": "Receipt"}) as fake:
			got = rules.specification_types(["S-R", "S-A", "S-R", "", None])
		self.assertEqual(got, {"S-R": "Receipt", "S-A": "Analysis"})
		self.assertEqual(
			fake.reads,
			[
				(
					rules.SPECIFICATION_DOCTYPE,
					{"name": ["in", ["S-R", "S-A"]]},
					["name", rules.SPECIFICATION_TYPE_FIELD],
				)
			],
		)

	def test_a_name_is_matched_as_the_database_compares_it(self):
		with site({"S-R": "Receipt"}):
			self.assertEqual(rules.specification_types(["s-r"]), {"s-r": "Receipt"})

	def test_without_the_field_everything_is_analysis_and_nothing_is_read(self):
		with site({"S-R": "Receipt"}, has_field=False) as fake:
			self.assertEqual(rules.specification_types(["S-R"]), {"S-R": "Analysis"})
			self.assertEqual(rules.specification_type("S-R"), "Analysis")
		self.assertEqual(fake.reads, [])

	def test_no_name_no_read(self):
		with site({"S-R": "Receipt"}) as fake:
			self.assertEqual(rules.specification_types([]), {})
			self.assertEqual(rules.specification_types(None), {})
			self.assertEqual(receipt.specification_type(None), "Analysis")
			self.assertEqual(receipt.specification_type(""), "Analysis")
		self.assertEqual(fake.reads, [])

	def test_one_name_as_text(self):
		with site({"S-R": "Receipt"}):
			self.assertEqual(rules.specification_types("S-R"), {"S-R": "Receipt"})
			self.assertEqual(rules.specification_type("S-R"), "Receipt")
			self.assertEqual(receipt.specification_type("S-R"), "Receipt")
			self.assertEqual(receipt.specification_type("S-A"), "Analysis")


def spec(kind, rows, name="SPEC-1"):
	return frappe._dict(
		name=name,
		custom_specification_type=kind,
		item_quality_inspection_parameter=[frappe._dict(r) for r in rows],
	)


def grade(name, idx):
	return {"specification": name, "idx": idx, "custom_is_grade_row": 1}


def plain(name, idx, **kw):
	return dict({"specification": name, "idx": idx, "custom_is_grade_row": 0}, **kw)


@contextmanager
def judged():
	with ExitStack() as stack:
		stack.enter_context(mock.patch.object(receipt.frappe, "throw", _throw))
		stack.enter_context(mock.patch.object(receipt, "_", lambda s: s))
		yield


class TestTheReceiptSpecificationRule(unittest.TestCase):
	def test_a_receipt_specification_of_grade_rows_only_passes(self):
		with judged():
			receipt.refuse_receipt_rows_that_are_not_grade_rows(
				spec("Receipt", [grade("Raised colour", 1), grade("Pests", 2)])
			)

	def test_a_receipt_specification_without_rows_is_refused(self):
		for rows in ([], None):
			with judged(), self.assertRaises(frappe.ValidationError) as caught:
				receipt.refuse_receipt_rows_that_are_not_grade_rows(spec("Receipt", rows or []))
			self.assertIn("Specification SPEC-1 is of type Receipt and has no rows", str(caught.exception))

	def test_the_rows_that_are_not_grade_rows_are_named(self):
		rows = [
			grade("Raised colour", 1),
			plain("Moisture", 2, numeric=1, min_value=1),
			plain("CHECKS", 3, custom_is_title_row=1),
			plain("", 4),
		]
		with judged(), self.assertRaises(frappe.ValidationError) as caught:
			receipt.refuse_receipt_rows_that_are_not_grade_rows(spec("Receipt", rows))
		text = str(caught.exception)
		self.assertIn("these rows are not grade rows: Moisture, CHECKS, row 4.", text)
		self.assertNotIn("Raised colour", text)

	def test_an_analysis_specification_is_not_judged(self):
		for kind in ("Analysis", "", None, "receipt"):
			with judged():
				receipt.refuse_receipt_rows_that_are_not_grade_rows(spec(kind, [plain("Moisture", 1)]))
				receipt.refuse_receipt_rows_that_are_not_grade_rows(spec(kind, []))

	def test_it_is_hooked_on_the_specifications_validate_after_the_grade_row_limits(self):
		import importlib

		hooks = importlib.import_module("amb_w_tds.hooks")
		validate = hooks.doc_events["TDS Product Specification"]["validate"]
		self.assertIn("amb_w_tds.receipt.refuse_receipt_rows_that_are_not_grade_rows", validate)
		self.assertGreater(
			validate.index("amb_w_tds.receipt.refuse_receipt_rows_that_are_not_grade_rows"),
			validate.index("amb_w_tds.certificate_rules.refuse_limits_on_grade_rows"),
		)


class TestSpanish(unittest.TestCase):
	def test_every_text_of_the_module_has_its_spanish(self):
		es = spanish()
		texts = [t for t in translated_texts(os.path.join(PKG, "receipt.py")) if t not in NOT_HERE]
		self.assertTrue(texts)
		for text in texts:
			self.assertTrue(es.get((text, "")), text)

	def test_the_fields_label_description_and_options_in_the_specifications_context(self):
		es = spanish()
		entry = _json(OWN)[0]
		for text in [entry["label"], entry["description"], *entry["options"].split("\n")]:
			self.assertTrue(es.get((text, "TDS Product Specification")), text)
		# the two options are translated with the DocType as context only: no other "Receipt" of the site changes
		self.assertNotIn(("Receipt", ""), es)
		self.assertNotIn(("Analysis", ""), es)


if __name__ == "__main__":
	unittest.main()
