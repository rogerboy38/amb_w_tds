"""TASKS-427 item B.4 (decision 468), DB-free: a save with a result row that has no parameter is refused, on both
certificates, with one sentence that names the rows by their number.

The rule is a `before_validate` doc event (hooks.py), so it is run here as the framework runs it: the function with
the document. The documents are the house stand-ins of `test_certificate_rules_b1`."""

import csv
import importlib
import os
import unittest
from contextlib import contextmanager
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds import result_rows
from amb_w_tds.tests.test_certificate_rules_b1 import cert, row, stored

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BOTH = ("COA AMB", "COA AMB2")
SENTENCE = "{0} {1} cannot be saved: result row(s) {2} have no parameter; choose a parameter for each, or delete the row."


class Refused(Exception):
	def __init__(self, message, title=None):
		super().__init__(message)
		self.title = title


def _throw(message, exc=None, title=None, **kw):
	raise Refused(message, title)


@contextmanager
def running():
	with (
		mock.patch.object(result_rows.frappe, "throw", _throw),
		mock.patch.object(result_rows, "_", lambda s: s),
	):
		yield


def numbered(*parameters, **kw):
	"""Result rows numbered from 1 as the framework numbers them; `None`, "" or spaces: a row with no parameter."""
	rows = []
	for idx, parameter in enumerate(parameters, 1):
		r = row(f"row-{idx}", "5", **kw)
		r.update(idx=idx, parameter_name=parameter)
		rows.append(r)
	return rows


def refusal(doc, function=result_rows.refuse_rows_without_parameter):
	with running():
		try:
			function(doc, "before_validate")
		except Refused as e:
			return e
	return None


class TestASaveWithARowWithoutParameterIsRefused(unittest.TestCase):
	def test_two_empty_rows_are_refused_and_both_numbers_are_named(self):
		for doctype in BOTH:
			d = cert(doctype, rows=numbered("pH", None, "Ash", None))
			e = refusal(d)
			self.assertIsNotNone(e, doctype)
			self.assertEqual(str(e), SENTENCE.format(doctype, "COA-1", "2, 4"))
			self.assertEqual(e.title, "Parameter missing")

	def test_it_is_one_sentence(self):
		e = refusal(cert(rows=numbered(None)))
		self.assertEqual(str(e).count("."), 1)
		self.assertTrue(str(e).endswith("."))
		self.assertNotIn("\n", str(e))

	def test_only_spaces_count_as_empty(self):
		for doctype in BOTH:
			for empty in ("", " ", "\t", " \n "):
				with self.subTest(doctype=doctype, empty=empty):
					e = refusal(cert(doctype, rows=numbered("pH", empty)))
					self.assertEqual(str(e), SENTENCE.format(doctype, "COA-1", "2"))

	def test_rows_that_all_have_a_parameter_are_saved(self):
		for doctype in BOTH:
			self.assertIsNone(refusal(cert(doctype, rows=numbered("pH", "Ash"))))

	def test_a_table_with_no_rows_is_not_refused(self):
		for doctype in BOTH:
			for rows in ([], None):
				d = cert(doctype, rows=[])
				d.coa_quality_test_parameter = rows
				self.assertIsNone(refusal(d))

	def test_a_title_row_is_not_a_result_row(self):
		"""Marked as a title, or the "Specification" placeholder of an untagged divider: never a test."""
		marked = numbered("pH", None)
		marked[1].custom_is_title_row = 1
		placeholder = numbered("pH", None, spec="Specification")
		placeholder[0].specification = "1 - 10"
		for rows in (marked, placeholder):
			self.assertIsNone(refusal(cert(rows=rows)))
		# and a row that is no title row is still refused beside them
		rows = numbered("pH", None, None)
		rows[1].custom_is_title_row = 1
		self.assertEqual(str(refusal(cert(rows=rows))), SENTENCE.format("COA AMB", "COA-1", "3"))

	def test_a_row_without_a_number_is_named_by_its_place(self):
		rows = numbered("pH", None)
		for r in rows:
			r.pop("idx")
		self.assertEqual(str(refusal(cert(rows=rows))), SENTENCE.format("COA AMB", "COA-1", "2"))

	def test_a_new_certificate_is_judged_too(self):
		for doctype in BOTH:
			d = cert(doctype, rows=numbered(None), new=True)
			d.name = None
			self.assertEqual(str(refusal(d)), SENTENCE.format(doctype, "", "1"))

	def test_every_draft_state_is_judged(self):
		for doctype in BOTH:
			for state in ("Draft", "Validated", "Pending Supervisor"):
				with self.subTest(doctype=doctype, state=state):
					rows = numbered(None)
					d = cert(doctype, state=state, rows=rows, before=stored(doctype, state, rows))
					self.assertIsNotNone(refusal(d))

	def test_the_share_and_the_reject_of_an_approved_certificate_are_not_judged(self):
		"""Both change nothing but the state, and the rows of an Approved certificate are locked: a certificate
		stored with such a row before this rule must still be shared, or taken back to Draft to be corrected."""
		rows = numbered("pH", None)
		for doctype in BOTH:
			approved = stored(doctype, "Approved", rows)
			reject = cert(doctype, state="Draft", rows=rows, before=approved)
			self.assertIsNone(refusal(reject), doctype)
		share = cert(
			"COA AMB",
			state="Certificate Shared",
			rows=rows,
			before=stored("COA AMB", "Approved", rows),
			docstatus=1,
		)
		self.assertIsNone(refusal(share))
		# a save of a shared (submitted) certificate, whose stored state is not Approved, is not judged either
		shared = stored("COA AMB", "Certificate Shared", rows, docstatus=1)
		after = cert("COA AMB", state="Certificate Shared", rows=rows, before=shared, docstatus=1)
		self.assertIsNone(refusal(after))
		# the save AFTER the Reject (a Draft again) is judged
		draft = cert("COA AMB", state="Draft", rows=rows, before=stored("COA AMB", "Draft", rows))
		self.assertIsNotNone(refusal(draft))

	def test_the_approval_itself_is_judged(self):
		rows = numbered("pH", None)
		for doctype in BOTH:
			d = cert(doctype, state="Approved", rows=rows, before=stored(doctype, "Pending Supervisor", rows))
			self.assertIsNotNone(refusal(d))

	def test_another_document_type_is_not_judged(self):
		other = frappe._dict(
			doctype="Batch AMB", name="X", docstatus=0, coa_quality_test_parameter=numbered(None)
		)
		self.assertIsNone(refusal(other))


def lone_row(parenttype="COA AMB", parentfield=rules.RESULT_TABLE, parameter=None, idx=3, **kw):
	r = row("row-x", "5", **kw)
	r.update(doctype=rules.RESULT_ROW_DOCTYPE, parenttype=parenttype, parent="COA-1", parentfield=parentfield)
	r.update(idx=idx, parameter_name=parameter)
	return r


class TestARowSavedByItself(unittest.TestCase):
	def test_it_is_refused_without_a_parameter_and_names_its_number(self):
		for doctype in BOTH:
			for empty in (None, "", "  "):
				e = refusal(lone_row(doctype, parameter=empty), result_rows.refuse_row_without_parameter)
				self.assertEqual(str(e), SENTENCE.format(doctype, "COA-1", "3"))

	def test_a_row_with_a_parameter_and_a_title_row_pass(self):
		self.assertIsNone(refusal(lone_row(parameter="pH"), result_rows.refuse_row_without_parameter))
		self.assertIsNone(refusal(lone_row(title=1), result_rows.refuse_row_without_parameter))

	def test_rows_of_another_parent_or_table_are_not_judged(self):
		for r in (
			lone_row(parenttype="Batch AMB"),
			lone_row(parentfield="another_table"),
			lone_row(parenttype=None),
		):
			self.assertIsNone(refusal(r, result_rows.refuse_row_without_parameter))


class TestItIsWired(unittest.TestCase):
	def test_both_certificates_and_the_row_carry_the_rule_at_before_validate(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		for doctype in BOTH:
			self.assertIn(
				"amb_w_tds.result_rows.refuse_rows_without_parameter",
				hooks.doc_events[doctype]["before_validate"],
				doctype,
			)
		self.assertIn(
			"amb_w_tds.result_rows.refuse_row_without_parameter",
			hooks.doc_events[rules.RESULT_ROW_DOCTYPE]["before_validate"],
		)
		self.assertNotIn(
			"amb_w_tds.result_rows.refuse_row_without_parameter",
			hooks.doc_events[rules.RESULT_ROW_DOCTYPE]["on_trash"],
		)

	def test_the_parameter_is_the_row_field_labelled_parameter(self):
		import json

		path = os.path.join(
			PKG, "amb_w_tds", "doctype", "coa_quality_test_parameter", "coa_quality_test_parameter.json"
		)
		with open(path, encoding="utf8") as f:
			fields = {df["fieldname"]: df for df in json.load(f)["fields"]}
		self.assertEqual(fields[result_rows.PARAMETER_FIELD]["label"], "Parameter")

	def test_the_sentence_and_its_title_are_in_spanish(self):
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf8", newline="") as f:
			spanish = {line[0]: line[1] for line in csv.reader(f) if len(line) > 1}
		for text in (SENTENCE, "Parameter missing"):
			self.assertTrue(spanish.get(text), text)
		self.assertEqual(spanish[SENTENCE].count("{"), 3)
		self.assertEqual(spanish[SENTENCE].count("."), 1)


if __name__ == "__main__":
	unittest.main()
