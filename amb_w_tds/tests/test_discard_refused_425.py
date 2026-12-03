"""Review of TASKS-425 item D, DB-free: the framework's Discard does not take a release or an approval away.

Frappe's `Document.discard` (also the whitelisted `frappe.desk.form.save.discard`) sets docstatus 2 by `db_set` on a
docstatus-0 document. It runs `before_discard` and `on_discard` and nothing else: no `before_validate`, no
`validate`, no `on_update`, no cancel hook. An Approved certificate is at docstatus 0 on both types, so the Approved
lock, the mandatory reason and the withdrawal of the lot's release were all passed by.

The rule (`certificate_rules.refuse_discard`, called by `ApprovedLock.before_discard` of both certificates), judged on
the STORED state. TASKS-438 item E.5 (decision 528) narrowed it: a Discard is refused unless the stored state is
Draft, with one sentence (before: refused in Approved and in the two states of the approval chain only; "Saved",
"Auto Approved" and no state were discarded). The tests of the old texts are changed to the new sentence."""

import csv
import inspect
import os
import re
import unittest
from unittest import mock

import frappe
from frappe.model import document as framework
from frappe.model.document import Document

from amb_w_tds import certificate_rules as rules
from amb_w_tds.amb_w_tds.doctype.coa_amb import coa_amb as amb
from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2 as amb2

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLASSES = {"COA AMB": amb.COAAMB, "COA AMB2": amb2.COAAMB2}
REFUSED_CHAIN = ("Validated", "Pending Supervisor")
DISCARDED_AS_BEFORE = ("Draft",)
# TASKS-438 item E.5 (decision 528): every other stored state at docstatus 0 is refused too
REFUSED_NOW = ("Saved", "Auto Approved", "Certificate Shared", "Cancelled", None, "")


def sentence(doctype, state):
	return (
		f"{doctype} COA-1 cannot be discarded: its stored state is {state or 'empty'}, and only a certificate in "
		"Draft can be discarded."
	)


def _throw(msg, *args, **kwargs):
	raise frappe.ValidationError(msg)


def discard(doctype, stored_state, sent_state="Draft", stored_docstatus=0, stored=True):
	"""The framework's own `Document.discard` on a certificate of `doctype` whose stored row is in `stored_state`
	(the document in memory says `sent_state`). Only what needs a site is replaced: the lock, the timestamp, the
	permission and the write. -> (the refusal or None, the writes made by `db_set`)."""
	cls = CLASSES[doctype]
	field = rules.STATE_FIELD[doctype]
	d = object.__new__(cls)
	writes = []
	d.__dict__.update(
		doctype=doctype,
		name="COA-1",
		docstatus=0,
		check_if_locked=lambda: None,
		set_user_and_timestamp=lambda: None,
		check_if_latest=lambda: None,
		check_permission=lambda *a, **k: None,
		db_set=lambda *a, **k: writes.append(a),
	)
	d.__dict__[field] = sent_state
	db = mock.Mock()
	db.get_value.return_value = (
		frappe._dict({field: stored_state, "docstatus": stored_docstatus}) if stored else None
	)
	with (
		mock.patch.object(frappe, "db", db),
		mock.patch.object(frappe, "throw", _throw),
		mock.patch.object(frappe, "get_doc_hooks", lambda: {}),
		mock.patch.object(rules, "_", lambda s: s),
		mock.patch.object(Document, "run_notifications", lambda self, method: None),
		mock.patch.object(framework, "run_webhooks", lambda doc, method: None),
		mock.patch.object(framework, "run_server_script_for_doc_event", lambda doc, method: None),
	):
		try:
			Document.discard(d)
		except frappe.ValidationError as e:
			return str(e), writes, db
	return None, writes, db


class TestTheFrameworksDiscard(unittest.TestCase):
	def test_an_approved_certificate_is_not_discarded_on_either_type(self):
		for doctype in CLASSES:
			with self.subTest(doctype=doctype):
				refusal, writes, _db = discard(doctype, "Approved")
				self.assertEqual(refusal, sentence(doctype, "Approved"))
				self.assertEqual(writes, [], "nothing is written")

	def test_the_stored_state_is_judged_not_the_one_the_caller_sent(self):
		"""The whitelisted `discard` can be run on a document as the caller sent it (`run_doc_method`)."""
		for doctype in CLASSES:
			with self.subTest(doctype=doctype):
				refusal, writes, db = discard(doctype, "Approved", sent_state="Draft")
				self.assertIn("cannot be discarded", refusal or "")
				self.assertEqual(writes, [])
				self.assertEqual(
					db.get_value.call_args.args,
					(doctype, "COA-1", [rules.STATE_FIELD[doctype], "docstatus"]),
				)
				# and a stored Draft sent as Approved is a Draft
				self.assertIsNone(discard(doctype, "Draft", sent_state="Approved")[0])

	def test_a_certificate_in_the_approval_chain_is_not_discarded(self):
		for doctype in CLASSES:
			for state in REFUSED_CHAIN:
				with self.subTest(doctype=doctype, state=state):
					refusal, writes, _db = discard(doctype, state)
					self.assertEqual(refusal, sentence(doctype, state))
					self.assertEqual(writes, [])

	def test_every_other_state_and_no_state_is_refused_now(self):
		"""TASKS-438 item E.5 (decision 528): before, these were discarded."""
		for doctype in CLASSES:
			for state in REFUSED_NOW:
				with self.subTest(doctype=doctype, state=state):
					refusal, writes, _db = discard(doctype, state)
					self.assertEqual(refusal, sentence(doctype, state))
					self.assertEqual(writes, [])

	def test_a_draft_is_discarded_as_before(self):
		for doctype in CLASSES:
			for state in DISCARDED_AS_BEFORE:
				with self.subTest(doctype=doctype, state=state):
					refusal, writes, _db = discard(doctype, state)
					self.assertIsNone(refusal)
					self.assertEqual(len(writes), 1)
					self.assertEqual(writes[0][0], "docstatus")
					self.assertEqual(int(writes[0][1]), 2)

	def test_a_row_that_is_not_a_stored_draft_is_left_to_the_framework(self):
		for doctype in CLASSES:
			self.assertIsNone(discard(doctype, "Approved", stored=False)[0])
			self.assertIsNone(discard(doctype, "Approved", stored_docstatus=1)[0])

	def test_every_draft_state_of_the_two_workflows_but_draft_is_refused(self):
		"""Every docstatus-0 state of the two certificate workflows, a state added later included: only Draft is
		discarded."""
		import json

		with open(os.path.join(PKG, "fixtures", "workflow.json"), encoding="utf-8") as f:
			workflows = [w for w in json.load(f) if w.get("document_type") in CLASSES]
		self.assertEqual(len(workflows), 2)
		for workflow in workflows:
			doctype = workflow["document_type"]
			for state in {s["state"] for s in workflow["states"]}:
				with self.subTest(doctype=doctype, state=state):
					refusal, writes, _db = discard(doctype, state)
					if state == rules.DRAFT:
						self.assertEqual((refusal, len(writes)), (None, 1))
					else:
						self.assertEqual(refusal, sentence(doctype, state))
						self.assertEqual(writes, [])


class TestHowTheFrameworkCallsIt(unittest.TestCase):
	def test_discard_runs_before_discard_by_run_method_before_its_write_and_nothing_that_validates(self):
		source = inspect.getsource(Document.discard)
		call, write = 'self.run_method("before_discard")', 'self.db_set("docstatus", DocStatus.CANCELLED)'
		self.assertIn(call, source)
		self.assertIn(write, source)
		self.assertLess(source.index(call), source.index(write))
		for absent in ("validate", "on_update", "before_cancel", "on_cancel", "self.save", "_cancel"):
			self.assertNotIn(absent, source, absent)

	def test_the_form_endpoint_calls_the_same_method(self):
		from frappe.desk.form import save

		self.assertIn("doc.discard()", inspect.getsource(save.discard))

	def test_both_certificates_take_the_event_from_the_shared_lock(self):
		for cls in CLASSES.values():
			self.assertIs(cls.before_discard, amb2.ApprovedLock.before_discard)
		self.assertIn(
			"certificate_rules.refuse_discard(self)", inspect.getsource(amb2.ApprovedLock.before_discard)
		)

	def test_no_role_and_no_flag_is_exempt(self):
		source = inspect.getsource(rules.refuse_discard)
		for word in ("session", "get_roles", "Administrator", "flags", "ignore"):
			self.assertNotIn(word, source, word)


class TestSpanishByTranslation(unittest.TestCase):
	def test_every_text_of_the_rule_has_its_spanish(self):
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf8", newline="") as f:
			spanish = {r[0]: r[1] for r in csv.reader(f) if r}
		texts = re.findall(r'_\(\s*"((?:[^"\\]|\\.)*)"\s*\)', inspect.getsource(rules.refuse_discard))
		self.assertEqual(
			texts,
			[
				"{0} {1} cannot be discarded: its stored state is {2}, and only a certificate in Draft can be discarded.",
				"empty",
				"Discard refused",
			],
		)
		for text in texts:
			self.assertTrue(spanish.get(text), text)
			self.assertEqual(
				sorted(re.findall(r"\{\d\}", text)), sorted(re.findall(r"\{\d\}", spanish[text]))
			)


if __name__ == "__main__":
	unittest.main()
