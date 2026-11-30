"""TASKS-422 item D1 (tds), DB-free: a save that changes nothing writes no version line for "TDS Sequence number".

`tds_sequence` of both certificates is a Data field fetched from the specification's `tds_sequence`, an Int. On every
save of a draft the framework fetches it again and puts the integer over the stored text; the framework's version
comparison (`get_diff`, run here as shipped) then finds "1" != 1 and records "from 1 to 1". The certificate's
`validate` now turns a number in a fetched text field into its text (`certificate_rules.keep_fetched_text_as_text`)."""

import json
import os
import types
import unittest
from unittest import mock

import frappe
from frappe.core.doctype.version import version as frappe_version

from amb_w_tds import certificate_rules as rules
from amb_w_tds.tests.test_certificate_rules_b1 import cert, row, save, site, stored

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BOTH = ("COA AMB", "COA AMB2")
FIELD = "tds_sequence"


def _doctype(folder):
	with open(os.path.join(PKG, "amb_w_tds", "doctype", folder, f"{folder}.json"), encoding="utf8") as f:
		return json.load(f)


class Versioned:
	"""What the framework's `get_diff` reads of a document: its fields' description, its values, its flags."""

	def __init__(self, doctype, values, fieldtype="Data"):
		self.doctype, self.name, self.values = doctype, "COA-1", values
		self.docstatus = 0  # compared too; the same before and after
		self.flags = frappe._dict()
		self.meta = types.SimpleNamespace(
			fields=[frappe._dict(fieldname=f, fieldtype=fieldtype) for f in values]
		)

	def get(self, fieldname):
		return self.values.get(fieldname)

	def get_formatted(self, fieldname):
		return self.values.get(fieldname)  # a Data value is shown as it is


def version_lines(doctype, before, after):
	"""The "changed" lines the framework would write for a save that took `before` to `after` (none: no version)."""
	no_link = types.SimpleNamespace(get_field=lambda fieldname: None)
	with mock.patch.object(frappe_version.frappe, "get_meta", lambda dt: no_link):
		diff = frappe_version.get_diff(Versioned(doctype, before), Versioned(doctype, after))
	return list(diff.changed) if diff else []  # no difference at all: the framework writes no version


def saved_unchanged(doctype, fetched=1, stored_value="1"):
	"""A stored draft whose sequence is the text `stored_value`, saved again with nothing changed: the framework's
	fetch has put the specification's number `fetched` on the document before `validate` runs."""
	before = stored(doctype, "Draft", [row("r1", "5")], **{FIELD: stored_value})
	d = cert(doctype, before=before, **{FIELD: fetched})
	refusal = save(d, user="someone")
	assert refusal is None, refusal
	return before, d


class TestNoVersionLineWithoutAChange(unittest.TestCase):
	def test_the_framework_records_a_change_when_the_number_is_left_on_the_document(self):
		"""The cause, in the framework's own comparison: the text "1" and the integer 1 are a change "from 1 to 1"."""
		for doctype in BOTH:
			self.assertEqual(version_lines(doctype, {FIELD: "1"}, {FIELD: 1}), [(FIELD, "1", 1)])

	def test_a_save_with_no_change_writes_no_version_line_for_the_sequence(self):
		for doctype in BOTH:
			for fetched, stored_value in ((1, "1"), (12, "12"), (0, "0")):
				with self.subTest(doctype=doctype, fetched=fetched):
					before, d = saved_unchanged(doctype, fetched, stored_value)
					self.assertEqual(d.tds_sequence, stored_value)
					self.assertIsInstance(d.tds_sequence, str)
					self.assertEqual(
						version_lines(doctype, {FIELD: before[FIELD]}, {FIELD: d.tds_sequence}), []
					)

	def test_a_real_change_of_the_sequence_is_still_recorded(self):
		for doctype in BOTH:
			before, d = saved_unchanged(doctype, 2, "1")
			self.assertEqual(
				version_lines(doctype, {FIELD: before[FIELD]}, {FIELD: d.tds_sequence}), [(FIELD, "1", "2")]
			)

	def test_text_an_empty_value_and_a_check_are_left_as_they_are(self):
		for doctype in BOTH:
			for value in ("1", "", None, True, "A-1"):
				with self.subTest(doctype=doctype, value=value):
					d = cert(doctype, **{FIELD: value})
					with site():
						rules.keep_fetched_text_as_text(d)
					self.assertIs(d.tds_sequence, value)

	def test_only_fetched_text_fields_are_touched(self):
		"""A number in a field that is not fetched, or in a fetched field that is not a text field, stays a number."""
		for doctype in BOTH:
			d = cert(doctype, pass_percentage=50, tds_version=3, item_code=7.5)
			number = frappe._dict(
				fieldname="tds_version", fieldtype="Int", fetch_from="linked_tds.tds_version"
			)
			text = frappe._dict(fieldname="item_code", fieldtype="Data", fetch_from="linked_tds.item_code")
			with site() as fake:
				fake.get_meta = lambda dt: types.SimpleNamespace(
					get=lambda key: [number, text], has_field=lambda f: True
				)
				rules.keep_fetched_text_as_text(d)
			self.assertEqual((d.pass_percentage, d.tds_version, d.item_code), (50, 3, "7.5"))

	def test_it_runs_in_the_validate_of_both_certificates(self):
		for doctype in BOTH:
			d = cert(doctype)
			with mock.patch.object(rules, "keep_fetched_text_as_text") as kept:
				self.assertIsNone(save(d, user="someone"))
			kept.assert_called_once_with(d)


class TestTheShippedFields(unittest.TestCase):
	def test_the_sequence_is_text_on_the_certificates_and_a_number_on_the_specification(self):
		source = {f["fieldname"]: f for f in _doctype("tds_product_specification")["fields"]}
		self.assertEqual(source[FIELD]["fieldtype"], "Int")
		for folder in ("coa_amb", "coa_amb2"):
			field = next(f for f in _doctype(folder)["fields"] if f["fieldname"] == FIELD)
			self.assertEqual((field["fieldtype"], field["fetch_from"]), ("Data", f"linked_tds.{FIELD}"))

	def test_every_fetched_field_of_the_certificates_is_named_in_the_rules(self):
		"""So a document built without the database is judged as on a site (`_fetch_fields`)."""
		named = set(rules.REFETCHED_CERTIFICATE_FIELDS) | set(rules.FETCHED_IF_EMPTY_CERTIFICATE_FIELDS)
		for folder in ("coa_amb", "coa_amb2"):
			fetched = {f["fieldname"] for f in _doctype(folder)["fields"] if f.get("fetch_from")}
			self.assertEqual(fetched - named, set(), folder)


if __name__ == "__main__":
	unittest.main()
