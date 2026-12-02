"""Review of TASKS-433, findings 1 (last point) and 2 (item C.8), DB-free: NOBODY writes a row of a shared or
cancelled certificate by itself, on COA AMB and COA AMB2.

- The events only a submitted or cancelled row runs, or a row becoming one (submit, save after submit, cancel,
  Discard), are refused for a row of a certificate whatever its state: the move of a submitted row to another
  certificate, its re-ordering, its rewrite by a cancel, the Discard of a draft row.
- At insert, save, delete and rename: a row that carries docstatus 1 or 2, sent or stored, and a row whose
  certificate, sent or stored, is submitted or cancelled.
- A draft row of a draft certificate is not judged here (it still reaches the Approved lock); a row of any other
  parent neither.
- A `COA Filler` row is refused every one of these events in any state.
- No role, user or flag exempts. The certificate's own share and cancel run no event of a row."""

import csv
import importlib
import inspect
import os
import types
import unittest
from unittest import mock

import frappe
from frappe.model.base_document import BaseDocument
from frappe.model.document import Document

from amb_w_tds import certificate_rows as rows
from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2
from amb_w_tds.amb_w_tds.doctype.coa_filler import coa_filler
from amb_w_tds.tests import test_row_alone_sales_only_433 as finding_1
from amb_w_tds.tests import test_withdrawal_reason_425 as item_d
from amb_w_tds.tests.test_row_alone_sales_only_433 import HOOKED, row

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SENTENCE = "A row of a shared or cancelled certificate cannot be changed by itself; nothing was changed."
RULE = "amb_w_tds.certificate_rows.refuse_once_settled"
ALWAYS = (
	"before_submit",
	"before_update_after_submit",
	"on_update_after_submit",
	"before_cancel",
	"on_cancel",
	"before_discard",
)
BY_STATE = ("before_insert", "before_validate", "on_trash", "before_rename")
CERTIFICATES = ("COA AMB", "COA AMB2")


class Site:
	"""The database as the rule reads it: the stored row by its name, a certificate's docstatus by its name."""

	def __init__(self, stored_rows=None, certificates=None):
		self.stored_rows = stored_rows or {}
		self.certificates = certificates or {}
		self.reads = []

	def get_value(self, doctype, name, fields, as_dict=False):
		self.reads.append((doctype, name))
		if fields == "docstatus":
			assert doctype in CERTIFICATES, doctype
			return self.certificates.get((doctype, name))
		assert fields == ["parenttype", "parent", "docstatus"] and as_dict, fields
		found = self.stored_rows.get(name)
		return frappe._dict(found) if found else None

	def __enter__(self):
		fake = types.SimpleNamespace(
			db=types.SimpleNamespace(get_value=self.get_value), throw=item_d._throw, _dict=frappe._dict
		)
		self.patches = [mock.patch.object(rows, "frappe", fake), mock.patch.object(rows, "_", lambda s: s)]
		for p in self.patches:
			p.start()
		return self

	def __exit__(self, *exc):
		for p in reversed(self.patches):
			p.stop()

	def run(self, doctype, event, doc, *args):
		"""The rule as hooks.py registers it for `event` of the row DocType -> the refusal, or None."""
		hooks = importlib.import_module("amb_w_tds.hooks")
		assert RULE in hooks.doc_events[doctype][event], (doctype, event)
		try:
			rows.refuse_once_settled(doc, event, *args)
		except frappe.ValidationError as e:
			assert not isinstance(e, frappe.PermissionError)
			return str(e)
		return None


def at(parenttype="COA AMB", parent="COA-1", docstatus=0):
	return {"ROW-1": {"parenttype": parenttype, "parent": parent, "docstatus": docstatus}}


class TestWhereTheRuleStands(unittest.TestCase):
	def test_it_is_registered_at_every_event_of_every_row_doctype_after_the_first_rule(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		self.assertEqual(set(rows.SETTLING_EVENTS), set(ALWAYS))
		for doctype in HOOKED:
			events = hooks.doc_events[doctype]
			self.assertEqual(
				{e for e, paths in events.items() if RULE in paths}, {*ALWAYS, *BY_STATE}, doctype
			)
			for event in (*ALWAYS, *BY_STATE):
				expected = [RULE] if event == "before_submit" else [finding_1.FIRST, RULE]
				self.assertEqual(events[event][: len(expected)], expected, (doctype, event))
		# the row DocTypes are the tables of BOTH certificates
		self.assertEqual(
			finding_1.tables_of("COA AMB2") - {finding_1.FILLER_ROW}, set(HOOKED) - {"Customer Item"}
		)
		self.assertEqual(set(rows.CERTIFICATES), set(CERTIFICATES))

	def test_it_is_registered_at_no_event_of_a_certificate(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		for doctype in CERTIFICATES:
			for event, paths in hooks.doc_events[doctype].items():
				self.assertNotIn(RULE, [paths] if isinstance(paths, str) else paths, (doctype, event))


class TestASubmittedOrCancelledRow(unittest.TestCase):
	def test_the_move_of_a_shared_row_to_another_certificate_is_refused(self):
		"""Finding 1, last point, and 2 (a): `frappe.client.save` of a stored docstatus 1 row with docstatus 1 and
		another parent: the framework runs it as a save after submit."""
		for doctype in HOOKED:
			for event in ("before_update_after_submit", "on_update_after_submit"):
				moved = row(doctype, parent="COA-2")
				moved.docstatus = 1
				certificates = {("COA AMB", "COA-1"): 1, ("COA AMB", "COA-2"): 0}
				with self.subTest(doctype=doctype, event=event), Site(at(docstatus=1), certificates) as site:
					self.assertEqual(site.run(doctype, event, moved), SENTENCE)

	def test_the_reordering_of_a_shared_row_is_refused(self):
		reordered = row(idx=7)
		reordered.docstatus = 1
		with Site(at(docstatus=1), {("COA AMB", "COA-1"): 1}) as site:
			self.assertEqual(
				site.run("COA Quality Test Parameter", "before_update_after_submit", reordered), SENTENCE
			)

	def test_these_events_are_refused_whatever_the_state(self):
		"""A submit, a save after submit, a cancel and a Discard of a row of a certificate, on both certificates,
		even a draft row of a draft certificate (the Discard of finding 2 c, the submit of a row by itself)."""
		for doctype, others in HOOKED.items():
			for parenttype in ("COA AMB", *(o for o in others if o == "COA AMB2")):
				for event in ALWAYS:
					with self.subTest(doctype=doctype, parent=parenttype, event=event):
						with Site(at(parenttype), {(parenttype, "COA-1"): 0}) as site:
							self.assertEqual(
								site.run(doctype, event, row(doctype, parenttype=parenttype)), SENTENCE
							)
							# decided without reading the certificate
							self.assertEqual(site.reads, [(doctype, "ROW-1")])

	def test_a_cancel_that_rewrites_a_row_is_refused(self):
		"""Finding 2 (b): a save of a submitted row that carries docstatus 2 and other values."""
		rewritten = row("COA Preservative", compound="another")
		rewritten.docstatus = 2
		for event in ("before_cancel", "on_cancel"):
			with Site(at(docstatus=1), {("COA AMB", "COA-1"): 1}) as site:
				self.assertEqual(site.run("COA Preservative", event, rewritten), SENTENCE)

	def test_a_row_that_carries_docstatus_1_or_2_is_refused_at_the_other_events(self):
		for doctype in HOOKED:
			for event in BY_STATE:
				for sent, stored in ((1, 0), (2, 0), (0, 1), (0, 2), (1, 1), (2, 2)):
					doc = row(doctype)
					doc.docstatus = sent
					with self.subTest(doctype=doctype, event=event, sent=sent, stored=stored):
						with Site(at(docstatus=stored), {("COA AMB", "COA-1"): 0}) as site:
							self.assertEqual(site.run(doctype, event, doc), SENTENCE)

	def test_a_draft_row_under_a_shared_or_cancelled_certificate_is_refused(self):
		"""A new row inserted by itself into a shared certificate; a draft row found under one (a filler row
		written directly is stored so until the certificate's next save) saved, deleted or renamed."""
		for parenttype in CERTIFICATES:
			for docstatus in (1, 2):
				for event in BY_STATE:
					with self.subTest(parent=parenttype, docstatus=docstatus, event=event):
						with Site(at(parenttype), {(parenttype, "COA-1"): docstatus}) as site:
							doc = row(parenttype=parenttype)
							self.assertEqual(site.run("COA Quality Test Parameter", event, doc), SENTENCE)
		with Site({}, {("COA AMB", "COA-1"): 1}) as site:
			self.assertEqual(
				site.run("Customer Item", "before_insert", row("Customer Item", name=None)), SENTENCE
			)

	def test_the_stored_certificate_decides_too(self):
		"""A draft row stored under a shared certificate, sent with a draft certificate (or another document) as
		its parent: judged by where it is stored. And a draft row sent INTO a shared certificate."""
		certificates = {("COA AMB", "COA-1"): 1, ("COA AMB", "COA-2"): 0, ("COA AMB2", "COA2-1"): 0}
		for parenttype, parent in (("COA AMB", "COA-2"), ("COA AMB2", "COA2-1"), ("Batch AMB", "LOT-1")):
			with self.subTest(sent=parenttype), Site(at(), certificates) as site:
				sent = row("SPC Batch Parameter", parenttype=parenttype, parent=parent)
				self.assertEqual(site.run("SPC Batch Parameter", "before_validate", sent), SENTENCE)
		with Site(at(parent="COA-2"), certificates) as site:
			self.assertEqual(
				site.run("SPC Batch Parameter", "before_validate", row("SPC Batch Parameter")), SENTENCE
			)


class TestWhatIsNotJudged(unittest.TestCase):
	def test_a_draft_row_of_a_draft_certificate_passes_this_rule(self):
		"""Also an Approved, not shared certificate (docstatus 0): its rows are the Approved lock's, which stands
		after this rule at `before_validate` and `on_trash` and is not weakened."""
		hooks = importlib.import_module("amb_w_tds.hooks")
		lock = "amb_w_tds.amb_w_tds.doctype.coa_amb2.coa_amb2.refuse_row_of_approved"
		for doctype in HOOKED:
			for parenttype in ("COA AMB", *(o for o in HOOKED[doctype] if o == "COA AMB2")):
				for event in BY_STATE:
					with self.subTest(doctype=doctype, parent=parenttype, event=event):
						with Site(at(parenttype), {(parenttype, "COA-1"): 0}) as site:
							self.assertIsNone(site.run(doctype, event, row(doctype, parenttype=parenttype)))
		for doctype in coa_amb2.LOCKED_CHILD_DOCTYPES:
			for event in ("before_validate", "on_trash"):
				paths = hooks.doc_events[doctype][event]
				self.assertGreater(paths.index(lock), paths.index(RULE), (doctype, event))
		self.assertEqual(
			coa_amb2.LOCKED_CHILD_DOCTYPES, ("COA Quality Test Parameter", "SPC Batch Parameter")
		)

	def test_a_row_of_any_other_parent_is_not_judged_at_any_event(self):
		for doctype, others in HOOKED.items():
			for parenttype in (o for o in others if o != "COA AMB2"):
				for event in (*ALWAYS, *BY_STATE):
					for docstatus in (0, 1, 2):
						doc = row(doctype, parenttype=parenttype, parent="X-1")
						doc.docstatus = docstatus
						with self.subTest(
							doctype=doctype, parent=parenttype, event=event, docstatus=docstatus
						):
							with Site(at(parenttype, "X-1", docstatus)) as site:
								self.assertIsNone(site.run(doctype, event, doc))
								self.assertEqual(site.reads, [(doctype, "ROW-1")])

	def test_no_role_user_or_flag_is_read(self):
		src = inspect.getsource(rows.refuse_once_settled) + inspect.getsource(rows.is_settled)
		for word in (
			"session",
			"get_roles",
			"flags",
			"ignore",
			"has_permission",
			"Administrator",
			"sales_only",
		):
			self.assertNotIn(word, src)

	def test_the_sentence_and_its_spanish(self):
		self.assertEqual(rows.SETTLED_SENTENCE, SENTENCE)
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf-8", newline="") as f:
			spanish = {r[0]: r[1] for r in csv.reader(f) if r}
		self.assertTrue(spanish.get(SENTENCE, "").strip())
		self.assertNotEqual(spanish[SENTENCE], SENTENCE)


class TestTheFillerRowInAnyState(unittest.TestCase):
	"""Finding 2: a `COA Filler` row is never written by itself, whatever its state and its certificate's."""

	EVERY = (*BY_STATE, *ALWAYS)

	def test_every_event_of_a_row_written_by_itself_is_its_refusal(self):
		for event in self.EVERY:
			self.assertIs(
				getattr(coa_filler.COAFiller, event), coa_filler.COAFiller.refuse_written_alone, event
			)
		hooks = importlib.import_module("amb_w_tds.hooks")
		self.assertNotIn("COA Filler", hooks.doc_events)

	def test_each_is_refused_in_every_state(self):
		for event in self.EVERY:
			for docstatus in (0, 1, 2):
				for parenttype in CERTIFICATES:
					filler = object.__new__(coa_filler.COAFiller)
					filler.__dict__.update(
						doctype="COA Filler",
						name="ROW-1",
						parenttype=parenttype,
						parent="COA-1",
						docstatus=docstatus,
					)
					args = ("ROW-1", "ROW-9", False) if event == "before_rename" else ()
					with (
						self.subTest(event=event, docstatus=docstatus, parent=parenttype),
						finding_1.RowSite(("Quality Manager",), at(parenttype, docstatus=docstatus)),
						mock.patch.object(coa_filler, "_", lambda s: s),
						mock.patch.object(coa_filler.frappe, "throw", item_d._throw),
						self.assertRaises(frappe.ValidationError) as refused,
					):
						getattr(filler, event)(*args)
					self.assertIn("written by the certificate's own save only", str(refused.exception))


class TestTheCertificatesOwnShareAndCancel(unittest.TestCase):
	"""The share (a submit) and the cancel of a certificate write its rows: with the row's docstatus set as a
	value and a plain write, never through an event of the row. So the refusals above cannot fire there, and
	"by itself" needs no flag to be told apart: an event of a row IS the row written by itself."""

	def test_the_framework_sets_a_rows_docstatus_as_a_value(self):
		written = [mock.Mock(), mock.Mock()]
		parent = mock.Mock(docstatus=1)
		parent.get_all_children.return_value = written
		Document.set_docstatus(parent)
		for one in written:
			self.assertEqual(one.mock_calls, [mock.call.set("docstatus", 1)])

	def test_the_frameworks_write_of_a_row_runs_no_event(self):
		for write in (BaseDocument.db_update, BaseDocument.db_insert):
			src = inspect.getsource(write)
			for word in ("run_method", "run_trigger", "run_before_save_methods", "run_post_save_methods"):
				self.assertNotIn(word, src, write.__name__)
		# the save, the submit, the cancel and the save after submit of a parent all write the rows here
		self.assertIn("self.update_children()", inspect.getsource(Document._save))
		for wrapper in (Document._submit, Document._cancel):
			self.assertIn("return self.save()", inspect.getsource(wrapper))

	def test_the_share_and_the_cancel_of_a_certificate_ask_this_rule_nowhere(self):
		"""Every function hooks.py registers for an event of a submit or a cancel of either certificate: none is
		this module's but the parent's own rule (second read, finding 1: no row of ANOTHER certificate taken,
		which judges rows the certificate does not own); and the framework test of finding 1 pins that the rows get
		no event of their own."""
		hooks = importlib.import_module("amb_w_tds.hooks")
		asked = []
		for doctype in CERTIFICATES:
			for event in (
				"before_validate",
				"validate",
				"before_submit",
				"on_update",
				"on_submit",
				"before_cancel",
				"on_cancel",
				"before_update_after_submit",
				"on_update_after_submit",
				"on_change",
			):
				paths = hooks.doc_events[doctype].get(event, [])
				asked += [
					p
					for p in ([paths] if isinstance(paths, str) else paths)
					if "certificate_rows" in p and p != "amb_w_tds.certificate_rows.refuse_taking_rows"
				]
		self.assertEqual(asked, [])
		finding_1.TestACertificatesOwnSaveRunsNoRowEvent(
			"test_the_framework_runs_events_on_the_saved_document_only"
		).test_the_framework_runs_events_on_the_saved_document_only()


if __name__ == "__main__":
	unittest.main()
