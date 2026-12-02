"""Review of TASKS-433 (second read), finding 2, DB-free: a row's `parenttype` is a certificate AS THE DATABASE
COMPARES IT.

MariaDB (`utf8mb4_unicode_ci`, PAD SPACE) finds the rows of "COA AMB" also when they were written as "coa amb",
"COA AMB " or with an accent, so a certificate loads such a row as its own. Every rule that asks "is this row's
parenttype a certificate" asks `certificate_rules.certificate_type`:

- a row sent BY ITSELF with such a spelling is refused first, at every event of every row DocType of the
  certificates (`certificate_rows.refuse_misspelled_parenttype`);
- a STORED row with such a spelling is judged as a row of that certificate: both rules of `certificate_rows`, the
  Approved lock of the base (`coa_amb2._is_approved_certificate`, `refuse_taking_rows_of_approved`), the filler
  rules (`note_filler_of_row`, `note_customer_row`) and the parameter rule of a result row."""

import csv
import importlib
import os
import types
import unittest
from unittest import mock

import frappe

from amb_w_tds import certificate_rows as rows
from amb_w_tds import certificate_rules as rules
from amb_w_tds import result_rows
from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2
from amb_w_tds.amb_w_tds.doctype.coa_filler import coa_filler
from amb_w_tds.tests import test_withdrawal_reason_425 as item_d
from amb_w_tds.tests.test_row_alone_once_settled_433 import ALWAYS, BY_STATE, Site
from amb_w_tds.tests.test_row_alone_sales_only_433 import HOOKED, MARKETING, SALES, RowSite, row

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SENTENCE = "The parent type of a row of {0} must be written exactly as {0}; nothing was saved."
SPELLINGS = {
	"coa amb": "COA AMB",
	"COA AMB ": "COA AMB",
	"COA AMB   ": "COA AMB",
	" COA AMB": "COA AMB",
	"Coa Amb2": "COA AMB2",
	"CÓA AMB2": "COA AMB2",
	"COA AMB2\t": "COA AMB2",
	"\uff43\uff4f\uff41 \uff41\uff4d\uff42": "COA AMB",  # full-width letters (NFKD)
}
NOT_CERTIFICATES = (None, "", "COA AMB3", "COA", "COA-AMB", "Batch AMB", "Item", "COAAMB")


class TestTheComparison(unittest.TestCase):
	def test_the_spellings_the_database_files_under_a_certificate(self):
		for spelling, certificate in SPELLINGS.items():
			self.assertEqual(rules.certificate_type(spelling), certificate, repr(spelling))
		for exact in ("COA AMB", "COA AMB2"):
			self.assertEqual(rules.certificate_type(exact), exact)

	def test_other_names_are_no_certificate(self):
		for value in NOT_CERTIFICATES:
			self.assertIsNone(rules.certificate_type(value), repr(value))

	def test_folded(self):
		self.assertEqual(rules.folded(" CÓA Amb "), "coa amb")
		self.assertEqual(rules.folded(None), "")
		self.assertEqual(rules.folded("ROW-1"), rules.folded("row-1 "))


class TestARowSentWithSuchASpellingIsRefused(unittest.TestCase):
	def test_first_at_every_event_of_every_row_doctype_for_everyone(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		for doctype in HOOKED:
			for event in (*ALWAYS, *BY_STATE):
				first = hooks.doc_events[doctype][event][0]
				self.assertIn(
					first,
					(
						"amb_w_tds.certificate_rows.refuse_restricted",
						"amb_w_tds.certificate_rows.refuse_once_settled",
					),
				)
				for spelling, certificate in SPELLINGS.items():
					with self.subTest(doctype=doctype, event=event, spelling=spelling), Site() as site:
						function = getattr(rows, first.rsplit(".", 1)[1])
						try:
							function(row(doctype, parenttype=spelling), event)
							said = None
						except frappe.ValidationError as e:
							said = str(e)
						self.assertEqual(said, SENTENCE.format(certificate))
						self.assertEqual(site.reads, [])  # refused before anything is read

	def test_the_filler_row_asks_it_first(self):
		with Site():
			for event in ("before_insert", "before_validate", "on_trash", "before_cancel"):
				filler = coa_filler.COAFiller.__new__(coa_filler.COAFiller)
				filler.__dict__.update(row("COA Filler", parenttype="coa amb2").__dict__)
				filler.get = lambda f, _d=filler.__dict__: _d.get(f)
				with self.assertRaises(frappe.ValidationError) as caught:
					getattr(filler, event)()
				self.assertEqual(str(caught.exception), SENTENCE.format("COA AMB2"))

	def test_the_exact_name_and_any_other_parent_pass_this_check(self):
		for value in ("COA AMB", "COA AMB2", *NOT_CERTIFICATES):
			with self.subTest(value=value), Site():
				rows.refuse_misspelled_parenttype(row(parenttype=value))

	def test_the_sentence_has_its_spanish(self):
		self.assertEqual(rows.MISSPELLED_SENTENCE, SENTENCE)
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf-8", newline="") as f:
			spanish = {r[0]: r[1] for r in csv.reader(f) if r}
		self.assertEqual(spanish[SENTENCE].count("{0}"), 2)


class TestAStoredRowWithSuchASpellingIsJudged(unittest.TestCase):
	def test_owners_name_the_certificate_in_its_own_spelling(self):
		stored = frappe._dict(parenttype="coa amb ", parent="COA-1", docstatus=1)
		self.assertEqual(rows.owners(row(parenttype="Item", parent="I-1"), stored), [("COA AMB", "COA-1")])

	def test_the_rule_of_shared_rows_sees_it(self):
		"""The scenario of the finding: a row stored as "coa amb" under a shared certificate, saved by itself."""
		for spelling in SPELLINGS:
			stored = {"ROW-1": {"parenttype": spelling, "parent": "COA-1", "docstatus": 1}}
			certificate = SPELLINGS[spelling]
			with self.subTest(spelling=spelling), Site(stored, {(certificate, "COA-1"): 1}) as site:
				self.assertIsNotNone(
					site.run("COA Quality Test Parameter", "before_validate", row(parent="COA-1"))
				)

	def test_the_rule_of_the_restricted_user_sees_it(self):
		stored = {"ROW-1": {"parenttype": "coa amb ", "parent": "COA-1", "docstatus": 0}}
		for roles in (SALES, MARKETING):
			with RowSite(roles, stored) as site:
				said = site.first(
					"Customer Item", "before_validate", row("Customer Item", parenttype="Item", parent="I-1")
				)
				self.assertIn("COA AMB COA-1", said)

	def test_the_approved_lock_of_the_base_sees_it(self):
		db = types.SimpleNamespace(
			get_value=mock.Mock(return_value=frappe._dict(workflow_state_1="Approved", docstatus=0))
		)
		with mock.patch.object(coa_amb2, "frappe", types.SimpleNamespace(db=db)):
			self.assertTrue(coa_amb2._is_approved_certificate("coa amb ", "COA-1"))
		db.get_value.assert_called_once_with(
			"COA AMB", "COA-1", ["workflow_state_1", "docstatus"], as_dict=True
		)
		self.assertFalse(coa_amb2._is_approved_certificate("COA AMB3", "COA-1"))

	def test_the_base_takes_a_misspelled_own_row_as_its_own(self):
		stored = [frappe._dict(name="row-1", parent="coa-1", parenttype="coa amb ")]
		doc = types.SimpleNamespace(
			doctype="COA AMB",
			name="COA-1",
			meta=types.SimpleNamespace(
				get_table_fields=lambda: [
					frappe._dict(fieldname="spc_parameters", options="SPC Batch Parameter")
				]
			),
			get=lambda f: [frappe._dict(name="row-1")] if f == "spc_parameters" else None,
		)
		fake = types.SimpleNamespace(get_all=mock.Mock(return_value=stored), throw=item_d._throw)
		with (
			mock.patch.object(coa_amb2, "frappe", fake),
			mock.patch.object(coa_amb2, "_is_approved_certificate", return_value=True) as approved,
		):
			coa_amb2.refuse_taking_rows_of_approved(doc)
		approved.assert_not_called()

	def test_the_filler_rules_name_the_certificate_in_its_own_spelling(self):
		stored = frappe._dict(parenttype="coa amb ", parent="COA-1", test_result="1")
		doc = mock.Mock(doctype="COA Quality Test Parameter")
		doc.get = lambda f: {"name": "ROW-1", "parenttype": "Item", "parent": "I-1"}.get(f)
		doc.is_new = lambda: False
		db = types.SimpleNamespace(get_value=mock.Mock(return_value=stored))
		with (
			mock.patch.object(rules, "frappe", types.SimpleNamespace(db=db)),
			mock.patch.object(rules, "_note_filler_on_stored") as noted,
			mock.patch.object(rules, "_clear_stored_signature"),
			mock.patch.object(rules, "_", lambda s: s),
		):
			rules.note_filler_of_row(doc, "on_trash")
		noted.assert_called_once_with("COA AMB", "COA-1")

	def test_the_customers_rule_names_the_certificate_in_its_own_spelling(self):
		stored = frappe._dict(parenttype="coa amb2", parent="COA-1")
		state = frappe._dict(workflow_state="Draft", docstatus=0)
		doc = mock.Mock(doctype="Customer Item")
		doc.get = lambda f: {"name": "ROW-1"}.get(f)
		doc.is_new = lambda: False
		db = types.SimpleNamespace(get_value=mock.Mock(side_effect=[stored, state]))
		with (
			mock.patch.object(rules, "frappe", types.SimpleNamespace(db=db, throw=item_d._throw)),
			mock.patch.object(rules, "_note_filler_on_stored") as noted,
			mock.patch.object(rules, "_clear_stored_signature"),
			mock.patch.object(rules, "_", lambda s: s),
		):
			rules.note_customer_row(doc, "on_trash")
		self.assertEqual(db.get_value.call_args_list[1].args[:2], ("COA AMB2", "COA-1"))
		noted.assert_called_once_with("COA AMB2", "COA-1")

	def test_the_parameter_rule_of_a_result_row_judges_it(self):
		doc = {"parenttype": "COA AMB2", "parent": "COA-1", "parentfield": rules.RESULT_TABLE, "idx": 3}
		with (
			mock.patch.object(result_rows, "_refuse") as refused,
			mock.patch.object(result_rows, "has_no_parameter", return_value=True),
		):
			for spelling in ("coa amb2", "COA AMB2 ", "COA AMB2"):
				refused.reset_mock()
				result_rows.refuse_row_without_parameter(frappe._dict(doc, parenttype=spelling))
				refused.assert_called_once_with("COA AMB2", "COA-1", [3])


if __name__ == "__main__":
	unittest.main()
