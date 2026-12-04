"""TASKS-425 item D (decisions 442 and 446), DB-free: a release is taken away from a lot only with a reason.

- The server refuses, on every path, the save that takes an Approved certificate back (both certificates: the
  workflow's Reject through the form or through the API, a plain save, a save that skips `validate`) and the cancel
  of a COA AMB, when no reason was given; with or without a lot.
- With a reason the action is carried out, the reason is kept on the certificate (an Info Comment) and passed to
  the lot app as `reason=`.
- `amb_w_tds.api.release_preview`: which workflow actions are withdrawals (read from the two workflow fixtures),
  what the dialog is told (the lot app's preview, late-bound; a stand-in with exactly the contract's shape), and
  `withdraw`, the one call that carries the reason.
- The two forms' dialog, run under node (skipped without node): its list is the preview's, the reason is mandatory.
- The two apps together (skipped without amb_w_spc on the path): with a lot app that has the preview, what the
  dialog lists is what the withdrawal then writes, and the reason is in the lot's history; with an older lot app
  the withdrawal is carried out and the user is told that the lot's history does not carry the reason."""

import csv
import inspect
import json
import os
import re
import shutil
import subprocess
import types
import unittest
from contextlib import contextmanager, nullcontext
from unittest import mock

import frappe

from amb_w_tds import cancel_role
from amb_w_tds import certificate_rules as rules
from amb_w_tds.amb_w_tds.doctype.coa_amb import coa_amb as amb
from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2 as amb2
from amb_w_tds.api import release_preview as api
from amb_w_tds.tests import test_lot_release_with_spc as both_apps
from amb_w_tds.tests.test_certificate_rules_b1 import GIVEN_REASON
from amb_w_tds.tests.test_release_at_approved_b3 import WITHDRAWN_PATH, cert, site

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOTH = ("COA AMB", "COA AMB2")
REASON = "the wrong lot was chosen"
NEEDS = "this action needs a reason, and none was given"


def _throw(msg, *a, **k):
	# as `frappe.throw`: the exception class may be given (TASKS-426 item F: a missing right is a PermissionError)
	exc = a[0] if a else k.get("exc")
	raise (exc if isinstance(exc, type) and issubclass(exc, Exception) else frappe.ValidationError)(msg)


@contextmanager
def a_lot_reader(*lots, asked=None):
	"""TASKS-453 item F.6 (602, N1): the user may read the lot record, asked without a site.

	Since TASKS-444 item A1 and TASKS-446 item B.6 the refusal without a reason (`lot_hidden`) and the withdrawal
	preview (`api.withdrawal`) first ask, through `release_preview.lot_not_readable`, whether the user may read the
	lot record: `frappe.has_permission(LOT_DOCTYPE, "read", lot)` inside `messages_taken_back`, which notes the
	length of `frappe.message_log` (the response's log, kept on `frappe.local`). Without a site `frappe.local` holds
	no log and the real permission question needs the database. So, for the time of the block:
	- `frappe.has_permission` answers True, and only the question `lot_not_readable` asks (the lot doctype, read,
	  the session's user, no throw) about one of `lots`, the certificate's own lot record (second read of
	  TASKS-453, finding 6: a question about no lot or about another lot fails the test too): these tests are
	  about a user who may read the lot record, the one who gets the full sentence with the record's facts, as
	  every user did at 147aee2c before the lot was asked about. The user who may not read it has its own tests with Frappe's real permission
	  code (`test_generic_refusals_for_non_readers_446`, `test_withdrawal_sentence_says_reason_448`).
	- `frappe.local.message_log` is a new, empty log (the log of a response that has printed nothing yet).
	Every lot asked is added to `asked`. The real `lot_hidden`, `lot_not_readable` and `messages_taken_back` run."""
	asked = [] if asked is None else asked

	def has_permission(doctype=None, ptype="read", doc=None, user=None, throw=False, **kw):
		assert (doctype, ptype, user, throw, kw) == (rules.LOT_DOCTYPE, "read", None, False, {}), (
			doctype,
			ptype,
			user,
			throw,
			kw,
		)
		assert doc in lots, (doc, lots)
		asked.append(doc)
		return True

	with (
		mock.patch.object(frappe, "has_permission", has_permission),
		mock.patch.object(frappe.local, "message_log", [], create=True),
	):
		yield asked


def run(doc, steps, reason=None, **kw):
	"""Run `steps` (method names) of `doc` in the stand-in site of `test_release_at_approved_b3`, WITHOUT the reason
	that site gives older tests; `reason`, when given, is given the way the endpoint gives it. The user may read the
	lot record (`a_lot_reader`, TASKS-453 item F.6), and only the certificate's lot record is asked about: the lot it
	names, or the one it named before this save. -> (the refusal or None, the site)."""
	doc.add_comment = mock.Mock()
	given = (
		rules.withdrawal_reason_given(doc.doctype, doc.name, reason) if reason is not None else nullcontext()
	)
	# TASKS-438 item E.5: unless a test says otherwise, this certificate released its lot record
	kw.setdefault("lot_record", released_by(doc))
	with site(given_reason=False, **kw) as fake:
		fake.utils = types.SimpleNamespace(escape_html=frappe.utils.escape_html)
		try:
			with (
				given,
				a_lot_reader(*the_certificates_lots(doc)),
				mock.patch.object(amb2, "refuse_taking_rows_of_approved", lambda d: None),
				mock.patch.object(amb.frappe, "msgprint", mock.Mock()),
			):
				for step in steps:
					getattr(doc, step)()
		except frappe.ValidationError as e:
			return str(e), fake
	return None, fake


def the_certificates_lots(doc):
	"""The lot records certificate `doc` names: as sent and as stored (`_doc_before_save`); no empty one."""
	before = getattr(doc, "_doc_before_save", None) or {}
	return tuple(
		dict.fromkeys(lot for lot in (doc.get("batch_reference"), before.get("batch_reference")) if lot)
	)


def released_by(doc):
	"""The lot record's release fields when certificate `doc` released it (TASKS-438 item E.5)."""
	return {
		"status_source": "Own certificate",
		"released_by_doctype": doc.doctype,
		"released_by": doc.name,
		"certificate_status": "Passed",
	}


SAVE = ("before_validate", "validate", "on_update")
CANCEL = ("before_cancel", "on_cancel")


def rejected(doctype, **kw):
	"""The save the workflow's Reject makes (`apply_workflow` reloads the certificate and sets the state): an
	Approved certificate sent back as Draft, nothing else changed."""
	return cert(doctype, "Draft", "Approved", **kw)


def cancelled(**kw):
	return cert("COA AMB", "Cancelled", "Certificate Shared", docstatus=2, before_docstatus=1, **kw)


class TestRefusedWithoutAReason(unittest.TestCase):
	def test_the_reject_of_an_approved_certificate_by_the_form_or_the_api(self):
		"""The form's action and `frappe.model.workflow.apply_workflow` over the API make the same save."""
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				refusal, fake = run(rejected(doctype), SAVE)
				self.assertIn(NEEDS, refusal or "")
				self.assertIn("it takes the release away from lot record LOTE-1", refusal)
				self.assertIn("amb_w_tds.api.release_preview.withdraw", refusal)
				fake.withdrawn.assert_not_called()

	def test_it_is_refused_before_validate_so_also_when_validate_is_skipped(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				refusal, fake = run(rejected(doctype), ("before_validate",))
				self.assertIn(NEEDS, refusal or "")

	def test_a_plain_save_that_sends_another_state(self):
		for doctype in BOTH:
			for state in ("Validated", "Pending Supervisor", "Saved"):
				with self.subTest(doctype=doctype, state=state):
					refusal, fake = run(cert(doctype, state, "Approved"), SAVE)
					self.assertIn(NEEDS, refusal or "")
					fake.withdrawn.assert_not_called()

	def test_a_path_that_reaches_the_lot_write_without_the_first_check_is_refused_there(self):
		"""`write_lot` judges again: nothing is written to a lot without a reason."""
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				refusal, fake = run(rejected(doctype), ("validate", "on_update"))
				self.assertIn(NEEDS, refusal or "")
				fake.withdrawn.assert_not_called()

	def test_a_certificate_without_a_lot_still_needs_one_and_the_text_says_so(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				refusal, fake = run(rejected(doctype, lot=None, before_lot=None), SAVE)
				self.assertIn(NEEDS, refusal or "")
				self.assertIn("names no lot record (no lot record changes)", refusal)
		refusal, fake = run(cancelled(lot=None, before_lot=None), CANCEL)
		self.assertIn("names no lot record (no lot record changes)", refusal or "")

	def test_the_cancel_of_a_shared_customer_certificate(self):
		d = cancelled()
		refusal, fake = run(d, CANCEL)
		self.assertIn(NEEDS, refusal or "")
		self.assertIn("it takes the release away from lot record LOTE-1", refusal)
		fake.withdrawn.assert_not_called()
		d.add_comment.assert_not_called()

	def test_the_cancel_is_refused_before_anything_is_written(self):
		"""`before_cancel` alone refuses (the framework runs it before the write of the cancel)."""
		refusal, fake = run(cancelled(), ("before_cancel",))
		self.assertIn(NEEDS, refusal or "")
		self.assertIsNone(run(cancelled(), ("before_cancel",), reason=REASON)[0])

	def test_the_cancel_is_refused_in_on_cancel_too(self):
		"""The framework skips `before_cancel` when the caller skips validation."""
		refusal, fake = run(cancelled(), ("on_cancel",))
		self.assertIn(NEEDS, refusal or "")
		fake.withdrawn.assert_not_called()

	def test_a_reason_of_spaces_and_a_reason_given_for_another_certificate_are_no_reason(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				self.assertIn(NEEDS, run(rejected(doctype), SAVE, reason="  \n\t ")[0] or "")
				with rules.withdrawal_reason_given(doctype, "COA-OTHER", REASON):
					self.assertIn(NEEDS, run(rejected(doctype), SAVE)[0] or "")

	def test_the_reason_is_gone_when_the_call_that_gave_it_ends(self):
		d = rejected("COA AMB")
		with rules.withdrawal_reason_given("COA AMB", "COA-1", REASON):
			self.assertEqual(rules.withdrawal_reason(d), REASON)
		self.assertEqual(rules.withdrawal_reason(d), "")
		with self.assertRaises(RuntimeError):
			with rules.withdrawal_reason_given("COA AMB", "COA-1", REASON):
				raise RuntimeError("the action failed")
		self.assertEqual(rules.withdrawal_reason(d), "")
		self.assertIn(NEEDS, run(d, SAVE)[0] or "")

	def test_a_reason_that_is_too_long_is_refused_not_cut(self):
		long = "x" * (rules.WITHDRAWAL_REASON_MAX + 1)
		refusal, fake = run(rejected("COA AMB2"), SAVE, reason=long)
		self.assertIn(
			f"the reason has {len(long)} characters; at most {rules.WITHDRAWAL_REASON_MAX} fit", refusal
		)
		fake.withdrawn.assert_not_called()
		self.assertIsNone(run(rejected("COA AMB2"), SAVE, reason="x" * rules.WITHDRAWAL_REASON_MAX)[0])

	def test_no_role_and_no_user_is_exempt(self):
		for fn in (rules.refuse_withdrawal_without_reason, rules.withdrawal_reason, rules.write_lot):
			source = inspect.getsource(fn)
			for word in ("session", "get_roles", "Administrator", "ignore_"):
				self.assertNotIn(word, source, (fn.__name__, word))


class TestWhatNeedsNoReason(unittest.TestCase):
	def test_every_other_move_of_the_two_workflows(self):
		for doctype in BOTH:
			for before, after in (
				("Draft", "Validated"),
				("Validated", "Pending Supervisor"),
				(
					"Pending Supervisor",
					"Draft",
				),  # Reject and Return for correction from review: no release yet
				("Auto Approved", "Draft"),
				("Draft", "Draft"),
			):
				with self.subTest(doctype=doctype, before=before, after=after):
					refusal, fake = run(cert(doctype, after, before), SAVE)
					self.assertIsNone(refusal)
					fake.withdrawn.assert_not_called()

	def test_the_approval_and_the_share(self):
		for doctype in BOTH:
			refusal, fake = run(cert(doctype, "Approved", "Pending Supervisor"), ("validate", "on_update"))
			self.assertIsNone(refusal, doctype)
			self.assertEqual(fake.approved.call_count, 1)
		share = cert("COA AMB", "Certificate Shared", "Approved", docstatus=1)
		self.assertNotIn(NEEDS, run(share, ("before_validate",))[0] or "")
		self.assertFalse(rules.leaves_approved(share))

	def test_the_cancel_of_an_old_submitted_internal_certificate(self):
		"""It never released a lot (TASKS-384 B3) and its cancel touches none: no reason."""
		d = cert("COA AMB2", "Approved", "Approved", docstatus=2, before_docstatus=1)
		d.revert_product_quality_status = mock.Mock()
		# TASKS-433 item C.8 (decision 498): it has a `before_cancel` now, the lock's, which only puts the stored
		# filler rows back; it asks no reason and no role (before: the class had no `before_cancel` at all)
		self.assertIs(amb2.COAAMB2.before_cancel, amb2.ApprovedLock.before_cancel)
		self.assertEqual(
			inspect.getsource(amb2.ApprovedLock.before_cancel).split('"""')[-1].strip(),
			"certificate_rules.keep_stored_fillers(self)",
		)
		with mock.patch.object(amb2.frappe, "msgprint", mock.Mock()):
			refusal, fake = run(d, ("on_cancel",))
		self.assertIsNone(refusal)
		fake.withdrawn.assert_not_called()


class TestAcceptedWithAReason(unittest.TestCase):
	def test_the_reject_is_carried_out_and_the_reason_is_passed_on_and_kept(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				d = rejected(doctype)
				refusal, fake = run(d, SAVE, reason=REASON)
				self.assertIsNone(refusal)
				fake.withdrawn.assert_called_once_with(doctype, "COA-1", "LOTE-1", standing=[], reason=REASON)
				d.add_comment.assert_called_once_with(
					"Info",
					f"{doctype} COA-1: the release was taken away from lot record LOTE-1. Reason: {REASON}",
				)
				self.assertEqual((d.approved_by, d.approval_date), (None, None))

	def test_the_cancel_is_carried_out_and_the_reason_is_passed_on_and_kept(self):
		d = cancelled()
		refusal, fake = run(d, CANCEL, reason=REASON)
		self.assertIsNone(refusal)
		fake.withdrawn.assert_called_once_with("COA AMB", "COA-1", "LOTE-1", standing=[], reason=REASON)
		d.add_comment.assert_called_once_with(
			"Info", f"COA AMB COA-1: the release was taken away from lot record LOTE-1. Reason: {REASON}"
		)

	def test_the_reason_speaks_of_the_lot_the_certificate_was_approved_for(self):
		d = rejected("COA AMB2", before_lot="LOTE-0")
		d.batch_reference = "LOTE-0"  # the Reject changes nothing but the state
		refusal, fake = run(d, SAVE, reason=REASON)
		self.assertIsNone(refusal)
		self.assertEqual(fake.withdrawn.call_args.args[2], "LOTE-0")

	def test_without_a_lot_the_reason_is_kept_and_no_lot_is_written(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				d = rejected(doctype, lot=None, before_lot=None)
				refusal, fake = run(d, SAVE, reason=REASON)
				self.assertIsNone(refusal)
				fake.withdrawn.assert_not_called()
				(kept,) = d.add_comment.call_args_list
				self.assertIn("the certificate names no lot record, so no lot record changed", kept.args[1])
				self.assertIn(f"Reason: {REASON}", kept.args[1])
		d = cancelled(lot=None, before_lot=None)
		refusal, fake = run(d, CANCEL, reason=REASON, installed=("frappe", "amb_w_tds"), spc={})
		self.assertIsNone(refusal)
		self.assertIn(f"Reason: {REASON}", d.add_comment.call_args.args[1])

	def test_the_reason_is_kept_as_one_line_and_escaped_in_the_comment(self):
		d = rejected("COA AMB")
		refusal, fake = run(d, SAVE, reason="  two\n lines\t<b>bold</b>  ")
		self.assertIsNone(refusal)
		self.assertEqual(fake.withdrawn.call_args.kwargs["reason"], "two lines <b>bold</b>")
		self.assertIn("Reason: two lines &lt;b&gt;bold&lt;/b&gt;", d.add_comment.call_args.args[1])

	def test_the_standing_certificates_still_go_with_it(self):
		standing = [
			dict(
				doctype="COA AMB2",
				name="COA2-9",
				state="Approved",
				docstatus=0,
				lot="LOTE-1",
				overall_result="Fail",
				approval_date="2026-11-20",
				modified="x",
				approved_by="approver.b",
				filled_by="filler.a",
			)
		]
		refusal, fake = run(rejected("COA AMB"), SAVE, reason=REASON, standing=standing)
		self.assertIsNone(refusal)
		self.assertEqual(
			fake.withdrawn.call_args.kwargs,
			{"standing": [{"doctype": "COA AMB2", "name": "COA2-9", "result": "Fail"}], "reason": REASON},
		)


class TestAnOlderLotApp(unittest.TestCase):
	"""A lot app from before TASKS-425: `certificate_withdrawn` takes no `reason`. It must not stop a certificate."""

	def old_site(self):
		calls = []

		def old_withdrawn(certificate_doctype, certificate, lot, standing=None):
			calls.append((certificate_doctype, certificate, lot, standing))

		return calls, {WITHDRAWN_PATH: old_withdrawn}

	def test_the_withdrawal_is_carried_out_without_it_and_the_user_is_told(self):
		for make, steps in ((lambda: rejected("COA AMB2"), SAVE), (cancelled, CANCEL)):
			calls, spc = self.old_site()
			d = make()
			refusal, fake = run(d, steps, reason=REASON, spc=spc)
			self.assertIsNone(refusal)
			self.assertEqual(calls, [(d.doctype, "COA-1", "LOTE-1", [])])
			self.assertIn(f"Reason: {REASON}", d.add_comment.call_args.args[1])  # kept on the certificate
			(told,) = [
				c for c in fake.msgprint.call_args_list if rules.REASON_NOT_IN_LOT_HISTORY in c.args[0]
			]
			self.assertEqual(told.kwargs.get("indicator"), "orange")
			self.assertIn("it was not written into the lot's history", told.args[0])

	def test_it_is_still_refused_without_a_reason(self):
		calls, spc = self.old_site()
		refusal, _fake = run(rejected("COA AMB2"), SAVE, spc=spc)
		self.assertIn(NEEDS, refusal or "")
		self.assertEqual(calls, [])

	def test_a_lot_app_that_takes_the_reason_gets_no_notice(self):
		refusal, fake = run(rejected("COA AMB2"), SAVE, reason=REASON)
		self.assertIsNone(refusal)
		self.assertEqual(
			[c for c in fake.msgprint.call_args_list if rules.REASON_NOT_IN_LOT_HISTORY in c.args[0]], []
		)


# ---------------------------------------------------------------------------------------------------------------
# the endpoint
# ---------------------------------------------------------------------------------------------------------------
def workflows():
	with open(os.path.join(PKG, "fixtures", "workflow.json"), encoding="utf-8") as f:
		return {w["document_type"]: w for w in json.load(f) if w["document_type"] in BOTH}


def framework_has_permission(doctype, ptype="read", doc=None, user=None, *, print_logs=True, **kw):
	"""`frappe.permissions.has_permission` of Frappe 16.17.5 for a stand-in certificate (`stored`), as far as these
	endpoints use it. A user who is refused: with `print_logs` (the default, and what `Document.has_permission`
	always asks) the framework's decorator `print_has_permission_check_logs` adds ONE message to the response's
	message log, and for a document its text is empty (the inner question about the type, printing too, removes the
	log list before the outer one joins it); without `print_logs` nothing is added. The answer is the same."""
	assert doc is not None and doc.doctype == doctype, (doctype, doc)
	held = ptype in doc.permissions
	if not held and print_logs:
		doc.messages.append({"message": "", "title": "Message"})
	return held


# TASKS-444 item A1: a lot record that does not exist (`Endpoint.lot_read`)
MISSING = object()


def stored(doctype, state, docstatus=0, lot="LOT-1", name="COA-1"):
	d = types.SimpleNamespace(doctype=doctype, name=name, docstatus=docstatus, batch_reference=lot)
	setattr(d, rules.STATE_FIELD[doctype], state)
	d.get = lambda field: getattr(d, field, None)
	d.check_permission = mock.Mock()
	# TASKS-426 item F: the permissions of the certificate type the user holds (all of them, unless a test says less)
	d.permissions = {"read", "write", "submit", "cancel", "amend"}
	# Site run of TASKS-426 (item F.3): the framework's permission question as Frappe 16.17.5 answers it.
	# `d.messages` is the message log of the response; `Document.has_permission` cannot ask without printing (it
	# takes `permtype`, `debug` and `user` only), `frappe.permissions.has_permission` can (`framework_has_permission`).
	d.messages = []
	d.flags = frappe._dict()
	d.has_permission = lambda permtype="read", *, debug=False, user=None: (
		True if d.flags.ignore_permissions else framework_has_permission(d.doctype, permtype, d)
	)
	d.as_dict = lambda: {"doctype": doctype, "name": name}
	d.cancel = mock.Mock()
	# Review of TASKS-426 (R3): what a plain cancel uses of the document: `set` (recorded in `d.sets`), the meta's
	# `has_field` (the fields of `d.fields`), the timeline comment; `db_set` must not be used
	d.sets, d.fields = [], {rules.STATE_FIELD[doctype]}
	d.set = lambda field, value: (d.sets.append((field, value)), setattr(d, field, value))[0]
	d.meta = types.SimpleNamespace(has_field=lambda field: field in d.fields)
	d.add_comment = mock.Mock()
	d.db_set = mock.Mock(side_effect=AssertionError("nothing is written past the cancel"))
	return d


# what the lot app's preview answers, in exactly the shape of the contract
PREVIEW = {
	"lot": "LOT-1",
	"becomes": "Pending",
	"outcome": "lot record LOT-1 is taken back to Pending",
	"records": [
		{"record": "LOT-1", "level": "1", "from": "Passed", "to": "Pending", "source_to": ""},
		{"record": "SUB-1", "level": "2", "from": "Passed", "to": "Pending", "source_to": ""},
		{"record": "SUB-2", "level": "2", "from": "Failed", "to": "Failed", "source_to": "Own certificate"},
	],
}
STANDING = [{"doctype": "COA AMB2", "name": "COA2-9", "result": "Fail"}]


class Endpoint:
	"""`release_preview` over one stored certificate, the two workflow fixtures and a stand-in lot app."""

	# TASKS-426 item F: the roles of the user who asks (the roles the two workflow fixtures give their actions to)
	ROLES = ("Quality User", "Quality Manager")

	def __init__(self, doc, preview=PREVIEW, lot_app=True, standing=(), roles=ROLES, user="quality.g"):
		self.doc, self.asked, self.applied, self.roles = doc, [], [], list(roles)
		# TASKS-427 item B.3 (decision 463): the session user (the built-in Administrator is the one exemption of
		# `amb_w_tds.cancel_role`, by user id)
		self.user = user
		# TASKS-426 item H.1: the Items of the site, code -> name (none, unless a test stores one)
		self.items = {}
		self.preview, self.lot_app, self.standing = preview, lot_app, list(standing)
		self.gave = (rules.RELEASED, "Passed")
		# TASKS-444 item A1 (decision 558): may the user read the lot record? True, False, or MISSING (the lot record
		# does not exist: the framework raises, after its "not found" message); every lot asked is recorded
		self.lot_read, self.lots_asked = True, []

	def has_permission(self, doctype=None, ptype="read", doc=None, user=None, throw=False, **kw):
		"""`frappe.has_permission` as `release_preview` asks it of the lot record (TASKS-444 item A1)."""
		assert (doctype, ptype, user, throw) == (rules.LOT_DOCTYPE, "read", None, False), (
			doctype,
			ptype,
			throw,
		)
		self.lots_asked.append(doc)
		if self.lot_read is MISSING:
			self.doc.messages.append({"message": f"Batch AMB {doc} not found"})
			raise frappe.DoesNotExistError
		return self.lot_read

	def clear_last_message(self):
		if self.doc.messages:
			self.doc.messages.pop()

	def preview_withdrawal(self, certificate_doctype, certificate, lot, standing=None):
		self.asked.append((certificate_doctype, certificate, lot, standing))
		if isinstance(self.preview, Exception):
			raise self.preview
		return self.preview

	def find(self, function):
		if not self.lot_app:
			return None, "not there", True
		return getattr(self, function), None, None

	def apply_workflow(self, doc, action):
		self.applied.append((doc, action, rules.withdrawal_reason(self.doc)))
		return "applied"

	def __enter__(self):
		flows = workflows()
		self.fake = types.SimpleNamespace(
			get_doc=mock.Mock(return_value=self.doc),
			db=types.SimpleNamespace(
				get_value=lambda dt, filters, field: (
					self.items.get(filters) if dt == "Item" else filters["document_type"]
				)
			),
			get_cached_doc=lambda dt, name: frappe._dict(
				states=[frappe._dict(s) for s in flows[name]["states"]],
				transitions=[frappe._dict(t) for t in flows[name]["transitions"]],
			),
			throw=_throw,
			ValidationError=frappe.ValidationError,
			PermissionError=frappe.PermissionError,
			get_roles=lambda *a: list(self.roles),
			session=types.SimpleNamespace(user=self.user),
			# site run of TASKS-426 (item F.3): the framework's own permission function, and the message log
			permissions=types.SimpleNamespace(has_permission=framework_has_permission),
			message_log=self.doc.messages,
			clear_last_message=mock.Mock(side_effect=self.clear_last_message),
			# TASKS-444 items A1 and N5 (decision 558, 560)
			has_permission=self.has_permission,
			DoesNotExistError=frappe.DoesNotExistError,
			log_error=mock.Mock(),
			get_traceback=lambda: "the traceback",
			whitelist=frappe.whitelist,
		)
		self.patches = [
			mock.patch.object(api, "frappe", self.fake),
			mock.patch.object(api, "_", lambda s: s),
			mock.patch.object(cancel_role, "frappe", self.fake),
			mock.patch.object(cancel_role, "_", lambda s: s),
			mock.patch.object(rules, "_find_spc", self.find),
			mock.patch.object(rules, "standing_certificates", lambda lot, dt, name: list(self.standing)),
			mock.patch("frappe.model.workflow.apply_workflow", self.apply_workflow),
		]
		# TASKS-438 item E.5: what the lot record says of this certificate (`what_it_gave`), unless a test says other
		self.patches.append(
			mock.patch.object(rules, "what_it_gave", lambda doc, lot: self.gave if lot else (None, None))
		)
		self.patches.append(mock.patch.object(rules, "_", lambda s: s))
		for p in self.patches:
			p.start()
		return self

	def __exit__(self, *exc):
		for p in reversed(self.patches):
			p.stop()


class TestWhichActionsAreWithdrawals(unittest.TestCase):
	"""Decision 442: every workflow action, in both certificate types, that takes a release away from a lot."""

	def test_exactly_these_three_of_the_two_workflow_fixtures(self):
		found = []
		for doctype, flow in workflows().items():
			docstatus_of = {s["state"]: int(s["doc_status"]) for s in flow["states"]}
			for state, action in sorted({(t["state"], t["action"]) for t in flow["transitions"]}):
				with Endpoint(stored(doctype, state, docstatus=docstatus_of[state])):
					if api.withdraws(api._certificate(doctype, "COA-1"), action):
						found.append((doctype, state, action))
		self.assertEqual(
			found,
			[
				("COA AMB2", "Approved", "Reject"),
				("COA AMB", "Approved", "Reject"),
				("COA AMB", "Certificate Shared", "Cancel"),
			],
		)

	def test_the_share_and_an_action_the_state_does_not_have_are_none(self):
		with Endpoint(stored("COA AMB", "Approved")) as site_:
			self.assertFalse(api.withdraws(site_.doc, "Submit for Sales Approval"))
			self.assertFalse(api.withdraws(site_.doc, "Cancel"))
			self.assertFalse(api.withdraws(site_.doc, None))
		with Endpoint(stored("COA AMB", "Certificate Shared", docstatus=1)) as site_:
			self.assertTrue(api.withdraws(site_.doc, None))  # a plain cancel
		with Endpoint(stored("COA AMB2", "Approved", docstatus=1)) as site_:
			self.assertFalse(api.withdraws(site_.doc, None))  # an old submitted internal certificate

	def test_the_rules_agree_with_the_endpoint_about_the_reject(self):
		"""What the endpoint calls a withdrawal is what the server refuses without a reason."""
		for doctype in BOTH:
			self.assertTrue(rules.leaves_approved(rejected(doctype)))


class TestWhatTheDialogIsTold(unittest.TestCase):
	def test_the_lot_apps_preview_as_it_came_with_the_standing_certificates_passed(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype), Endpoint(stored(doctype, "Approved"), standing=STANDING) as e:
				answer = api.for_action(doctype, "COA-1", "Reject")
				self.assertEqual(e.asked, [(doctype, "COA-1", "LOT-1", STANDING)])
				self.assertEqual(answer["kind"], "withdrawal")
				self.assertEqual(answer["records"], PREVIEW["records"])  # the same rows, in the same order
				self.assertEqual(
					(
						answer["lot"],
						answer["becomes"],
						answer["outcome"],
						answer["available"],
						answer["refused"],
					),
					("LOT-1", "Pending", PREVIEW["outcome"], True, None),
				)
				# TASKS-444 item N5: read is asked of the certificate without the framework's message
				self.assertEqual(e.doc.messages, [])
				self.assertEqual(e.lots_asked, ["LOT-1"])  # TASKS-444 item A1: and of its lot

	def test_a_certificate_without_a_lot_asks_the_lot_app_nothing(self):
		with Endpoint(stored("COA AMB2", "Approved", lot=None)) as e:
			answer = api.for_action("COA AMB2", "COA-1", "Reject")
		self.assertEqual(e.asked, [])
		self.assertEqual(
			(answer["kind"], answer["lot"], answer["records"], answer["available"]),
			("withdrawal", None, [], True),
		)

	def test_a_lot_app_without_the_preview_is_said(self):
		with Endpoint(stored("COA AMB2", "Approved"), lot_app=False):
			answer = api.for_action("COA AMB2", "COA-1", "Reject")
		self.assertEqual(
			(answer["kind"], answer["available"], answer["records"], answer["lot"]),
			("withdrawal", False, [], "LOT-1"),
		)

	def test_a_refusal_of_the_lot_app_is_told_not_raised(self):
		refusal = frappe.ValidationError("Lot record LOT-1 does not exist")
		with Endpoint(stored("COA AMB2", "Approved"), preview=refusal) as e:
			answer = api.for_action("COA AMB2", "COA-1", "Reject")
			e.fake.clear_last_message.assert_called_once_with()
		self.assertEqual(
			(answer["refused"], answer["available"], answer["records"]),
			("Lot record LOT-1 does not exist", True, []),
		)

	def test_any_other_fault_of_the_lot_apps_preview_is_logged_and_answered_as_no_preview(self):
		"""Review of items D and E: only a ValidationError was caught, so any other fault of the preview stopped
		every Reject from the form. The dialog is now told that there is no preview; it still asks the reason."""
		for fault in (
			KeyError("level"),
			TypeError("unsupported operand"),
			AttributeError("no such attribute"),
			frappe.PermissionError("no read"),
			RuntimeError("a fault"),
		):
			for doctype in BOTH:
				with (
					self.subTest(fault=type(fault).__name__, doctype=doctype),
					Endpoint(stored(doctype, "Approved"), preview=fault) as e,
				):
					answer = api.for_action(doctype, "COA-1", "Reject")
					self.assertEqual(
						(
							answer["kind"],
							answer["available"],
							answer["refused"],
							answer["records"],
							answer["lot"],
						),
						("withdrawal", False, None, [], "LOT-1"),
					)
					e.fake.log_error.assert_called_once()
					logged = e.fake.log_error.call_args.kwargs
					self.assertEqual(logged["title"], "Certificate release preview failed")
					self.assertIn("preview_withdrawal", logged["message"])
					self.assertIn("COA-1", logged["message"])
					self.assertIn("the traceback", logged["message"])
					e.fake.clear_last_message.assert_not_called()
		self.assertEqual(api.PREVIEW_FAULT_TITLE, "Certificate release preview failed")

	def test_a_refusal_and_a_good_preview_write_no_error_log(self):
		with Endpoint(stored("COA AMB2", "Approved"), preview=frappe.ValidationError("refused")) as e:
			api.for_action("COA AMB2", "COA-1", "Reject")
			e.fake.log_error.assert_not_called()
		with Endpoint(stored("COA AMB2", "Approved")) as e:
			api.for_action("COA AMB2", "COA-1", "Reject")
			e.fake.log_error.assert_not_called()

	def test_a_fault_of_the_preview_does_not_weaken_the_servers_refusal(self):
		"""The preview is a read for the prompt. The call that carries the action out still refuses without a
		reason, and the rule that refuses is not reached through the preview at all."""
		with Endpoint(stored("COA AMB2", "Approved"), preview=KeyError("level")) as e:
			for reason in (None, "", "   "):
				with self.assertRaises(frappe.ValidationError) as refused:
					api.withdraw("COA AMB2", "COA-1", "Reject", reason)
				self.assertIn("A reason is required", str(refused.exception))
			self.assertEqual(e.applied, [])
		for fn in (rules.refuse_withdrawal_without_reason, rules.refuse_leaving_approved_without_reason):
			source = inspect.getsource(fn)
			self.assertNotIn("preview", source)
			self.assertNotIn("except", source)
		self.assertNotIn("_lot_preview", inspect.getsource(api.withdraw))

	def test_an_action_that_is_no_withdrawal_asks_nothing(self):
		with Endpoint(stored("COA AMB2", "Pending Supervisor")) as e:
			for action in ("Reject", "Return for correction"):
				self.assertEqual(
					api.for_action("COA AMB2", "COA-1", action).get("kind") == "withdrawal", False, action
				)
		self.assertEqual(e.asked, [])

	def test_only_a_certificate_the_user_may_read(self):
		with Endpoint(stored("COA AMB2", "Approved")) as e:
			e.doc.permissions = (
				set()
			)  # TASKS-444 item N5: read is judged by the framework's permission question
			for call in (
				lambda: api.for_action("COA AMB2", "COA-1", "Reject"),
				lambda: api.withdrawal("COA AMB2", "COA-1"),
				lambda: api.withdraw("COA AMB2", "COA-1", "Reject", REASON),
			):
				with self.assertRaises(frappe.PermissionError):
					call()
			with self.assertRaises(frappe.ValidationError):
				api.withdrawal("Batch AMB", "LOT-1")
		self.assertEqual((e.asked, e.applied), ([], []))


class TestTheCallThatCarriesTheReason(unittest.TestCase):
	def test_it_runs_the_frameworks_workflow_action_with_the_reason_given(self):
		for doctype, state, docstatus, action in (
			("COA AMB2", "Approved", 0, "Reject"),
			("COA AMB", "Approved", 0, "Reject"),
			("COA AMB", "Certificate Shared", 1, "Cancel"),
		):
			with self.subTest(doctype=doctype, action=action):
				with Endpoint(stored(doctype, state, docstatus=docstatus)) as e:
					self.assertEqual(api.withdraw(doctype, "COA-1", action, f"  {REASON} \n"), "applied")
					self.assertEqual(e.applied, [({"doctype": doctype, "name": "COA-1"}, action, REASON)])
					self.assertEqual(rules.withdrawal_reason(e.doc), "")  # given for that call only

	def test_without_a_reason_nothing_is_run(self):
		for reason in (None, "", "   \n"):
			with self.subTest(reason=reason), Endpoint(stored("COA AMB2", "Approved")) as e:
				with self.assertRaises(frappe.ValidationError) as refused:
					api.withdraw("COA AMB2", "COA-1", "Reject", reason)
				self.assertIn("A reason is required", str(refused.exception))
				self.assertEqual(e.applied, [])

	def test_an_action_that_is_no_withdrawal_is_not_run_here(self):
		with Endpoint(stored("COA AMB2", "Pending Supervisor")) as e:
			for action in ("Approve", "Reject", None):
				with self.assertRaises(frappe.ValidationError) as refused:
					api.withdraw("COA AMB2", "COA-1", action, REASON)
				self.assertIn("takes no release away", str(refused.exception))
		self.assertEqual(e.applied, [])
		e.doc.cancel.assert_not_called()

	def plain_cancel(self, doc, flow=None, refuse=None):
		"""`withdraw` without an action. -> what happened to the document, in order."""
		log = []

		def cancel():
			log.append(("cancel", doc.workflow_state_1, rules.withdrawal_reason(doc)))
			if refuse:
				raise refuse

		doc.cancel.side_effect = cancel
		doc.add_comment.side_effect = lambda *a: log.append(("comment", *a))
		real_set = doc.set
		doc.set = lambda field, value: (log.append(("set", field, value)), real_set(field, value))[0]
		with Endpoint(doc) as e:
			with mock.patch.object(api, "_workflow", (lambda doctype: flow) if flow else api._workflow):
				if refuse:
					with self.assertRaises(type(refuse)):
						api.withdraw("COA AMB", "COA-1", None, REASON)
				else:
					self.assertIs(api.withdraw("COA AMB", "COA-1", None, REASON), doc)
		self.assertEqual(e.applied, [])
		doc.db_set.assert_not_called()
		return log

	def test_a_plain_cancel_of_a_shared_customer_certificate_with_its_reason(self):
		"""Review of TASKS-426 (R3): the workflow's cancelled state is set BEFORE the cancel, so the cancel's own
		update writes it (and its Version shows it); then the "Workflow" comment, as after the workflow's own Cancel.
		Nothing is written past the cancel."""
		doc = stored("COA AMB", "Certificate Shared", docstatus=1)
		self.assertEqual(
			self.plain_cancel(doc),
			[
				("set", "workflow_state_1", "Cancelled"),
				# the cancelled certificate reads Cancelled, not "Certificate Shared", when the cancel writes it
				("cancel", "Cancelled", REASON),
				("comment", "Workflow", "Cancelled"),
			],
		)

	def test_a_state_that_is_already_right_is_not_set_again(self):
		doc = stored("COA AMB", "Cancelled", docstatus=1)
		self.assertEqual(self.plain_cancel(doc), [("cancel", "Cancelled", REASON)])

	def test_a_workflow_with_several_cancelled_states_or_none_leaves_the_state_alone(self):
		def flow(*states):
			return frappe._dict(
				states=[frappe._dict(state=state, doc_status=status) for state, status in states],
				transitions=[],
			)

		two = flow(("Certificate Shared", "1"), ("Cancelled", "2"), ("Voided", "2"))
		none = flow(("Certificate Shared", "1"))
		twice = flow(("Certificate Shared", "1"), ("Cancelled", "2"), ("Cancelled", 2))
		for workflow, expected in ((two, None), (none, None), (twice, "Cancelled")):
			with mock.patch.object(api, "_workflow", lambda doctype: workflow):
				self.assertEqual(api.cancelled_state("COA AMB"), expected)
		with mock.patch.object(api, "_workflow", lambda doctype: None):
			self.assertIsNone(api.cancelled_state("COA AMB"))
		for workflow in (two, none):
			doc = stored("COA AMB", "Certificate Shared", docstatus=1)
			self.assertEqual(
				self.plain_cancel(doc, flow=workflow), [("cancel", "Certificate Shared", REASON)]
			)

	def test_a_certificate_type_without_the_state_field_is_cancelled_and_nothing_is_set(self):
		"""Review of TASKS-426 (R10): the state field of COA AMB is a Custom Field of the fixture; where it is
		absent the cancel is carried out and no state and no comment is written."""
		doc = stored("COA AMB", "Certificate Shared", docstatus=1)
		doc.fields = set()
		self.assertEqual(self.plain_cancel(doc), [("cancel", "Certificate Shared", REASON)])

	def test_a_cancel_that_is_refused_leaves_no_comment(self):
		doc = stored("COA AMB", "Certificate Shared", docstatus=1)
		log = self.plain_cancel(doc, refuse=frappe.ValidationError("refused by a rule of the cancel"))
		self.assertEqual([step[0] for step in log], ["set", "cancel"])
		self.assertEqual(rules.withdrawal_reason(doc), "")

	def test_the_cancelled_state_is_the_workflows_one_state_at_docstatus_2(self):
		with Endpoint(stored("COA AMB", "Certificate Shared", docstatus=1)):
			self.assertEqual(api.cancelled_state("COA AMB"), "Cancelled")
			self.assertIsNone(api.cancelled_state("COA AMB2"))  # its workflow has no cancelled state

	def test_the_reason_is_taken_away_when_the_action_fails(self):
		with Endpoint(stored("COA AMB2", "Approved")) as e:
			with mock.patch("frappe.model.workflow.apply_workflow", side_effect=frappe.ValidationError("no")):
				with self.assertRaises(frappe.ValidationError):
					api.withdraw("COA AMB2", "COA-1", "Reject", REASON)
			self.assertEqual(rules.withdrawal_reason(e.doc), "")

	def test_the_two_reads_and_the_write_are_whitelisted_and_the_write_is_post_only(self):
		source = inspect.getsource(api)
		for name in ("withdrawal", "for_action"):
			self.assertIn(f"@frappe.whitelist()\ndef {name}(", source)
		self.assertIn('@frappe.whitelist(methods=["POST"])\ndef withdraw(', source)


# ---------------------------------------------------------------------------------------------------------------
# the two forms, under node
# ---------------------------------------------------------------------------------------------------------------
# The form script in a vm context. `frappe.call` answers `for_action` with `cfg.preview` (or fails), and records every
# call; a Dialog is recorded with its fields, and the test presses its primary action with `cfg.typed`.
RUNNER = r"""
const fs = require("fs"), vm = require("vm");
const cfg = JSON.parse(process.argv[1]);
const out = { calls: [], dialogs: [], resolved: false, unfreeze: 0, freeze: 0, reloads: 0, messages: [], errors: [], selected: "unset", primary: [], order: [], box: [] };
const handlers = {};
const loose = () => new Proxy(function () {}, { get: (t, k) => (k === Symbol.toPrimitive ? () => "" : loose()), apply: () => loose() });
const escape_html = (txt) => (!txt ? "" : String(txt).replace(/[&<>"'`=]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;", "`": "&#x60;", "=": "&#x3D;" }[c])));
class Dialog {
  constructor(opts) { this.opts = opts; this.shown = false; this.hidden = false; out.dialogs.push({ title: opts.title, fields: opts.fields, primary: opts.primary_action_label, secondary: opts.secondary_action_label }); Dialog.last = this; }
  show() { this.shown = true; }
  hide() { this.hidden = true; }
  disable_primary_action() { out.primary.push("disabled"); }
  enable_primary_action() { out.primary.push("enabled"); }
}
const frappe = {
  ui: { form: { on(doctype, h) { handlers[doctype] = Object.assign(handlers[doctype] || {}, h); } }, Dialog },
  call(opts) {
    out.calls.push({ method: opts.method, args: opts.args, freeze: opts.freeze === true });
    if (opts.method.endsWith(".for_action")) {
      if (cfg.fail) { opts.error && opts.error(); return; }
      opts.callback({ message: cfg.preview });
      // as the framework's request (request.js, `cleanup`, which runs AFTER the call's own callback): the messages
      // the server sent with a successful answer are shown, and the message box is emptied and hidden first
      if (cfg.server_messages) { frappe.hide_msgprint(); frappe.msgprint(cfg.server_messages); }
      return;
    }
    if (opts.method.endsWith(".withdraw")) {
      // as the framework's request: the call's own freeze is set, then lifted whatever the answer
      if (opts.freeze) frappe.dom.freeze();
      if (cfg.refuse) { opts.error && opts.error({ exc_type: "ValidationError" }); } else { opts.callback && opts.callback({ message: {} }); }
      if (opts.freeze) frappe.dom.unfreeze();
      return;
    }
  },
  dom: { unfreeze() { out.unfreeze += 1; }, freeze() { out.freeze += 1; } },
  // `out.messages`: every message call of the form's own script. `out.box`: what the one message box of the desk
  // shows at the end (ui/messages.js: nothing for an empty argument; a list is shown message by message, each a
  // JSON text as the server sends it; `hide_msgprint` empties the box)
  msgprint(m) {
    if (!m) return;
    if (Array.isArray(m)) { m.forEach((one) => frappe.msgprint(one)); return; }
    if (typeof m === "string" && m.startsWith("{")) { const sent = JSON.parse(m); out.box.push({ title: sent.title || "Message", message: sent.message == null ? "" : sent.message, from: "server" }); return; }
    out.messages.push(m);
    const shown = typeof m === "string" ? { message: m } : m;
    out.box.push({ title: shown.title || "Message", message: shown.message == null ? "" : shown.message, from: "form" });
  },
  hide_msgprint() { out.box = []; },
  utils: { escape_html },
  db: loose(), model: loose(), provide() {}, require() {}, realtime: loose(), listview_settings: {},
};
const ctx = { frappe, __: (s, a) => (a ? s.replace(/\{(\d)\}/g, (m, i) => a[i]) : s), console: { log() {}, warn() {}, error() {} },
              $: loose(), cur_frm: null, setTimeout() {}, setInterval() {}, window: {}, document: loose(), flt: Number, cint: Number, Promise };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), ctx);
const frm = { doctype: cfg.doctype, doc: { name: cfg.name }, selected_workflow_action: cfg.action, reload_doc() { out.reloads += 1; out.order.push("reload:" + (Dialog.last && Dialog.last.hidden ? "hidden" : "open")); } };
(async () => {
  try {
    const p = handlers[cfg.doctype].before_workflow_action(frm);
    p.then(() => { out.resolved = true; });
    await new Promise((r) => setImmediate(r));
    if (Dialog.last && cfg.press) {
      if (cfg.press === "primary") Dialog.last.opts.primary_action({ reason: cfg.typed });
      if (cfg.press === "secondary") Dialog.last.opts.secondary_action();
      out.hidden = Dialog.last.hidden;
    }
    out.shown = !!(Dialog.last && Dialog.last.shown);
    if (cfg.lines) out.lines = ctx.withdrawal_lines(cfg.doctype, cfg.name, cfg.action, cfg.preview);
    await new Promise((r) => setImmediate(r));
  } catch (e) { out.errors.push(String(e)); }
  out.selected = frm.selected_workflow_action;
  console.log(JSON.stringify(out));
})();
"""

LAST_LINE = "Give the reason. It is kept on the certificate and written into the history of each lot record that changes."


class FormBase:
	FOLDER = DOCTYPE = None

	def form(self, preview, action="Reject", **cfg):
		path = os.path.join(PKG, "amb_w_tds", "doctype", self.FOLDER, self.FOLDER + ".js")
		cfg = dict(cfg, preview=preview, action=action, doctype=self.DOCTYPE, name="COA-1")
		p = subprocess.run(
			["node", "-e", RUNNER, json.dumps(cfg), path], capture_output=True, text=True, timeout=60
		)
		self.assertEqual(p.returncode, 0, p.stderr)
		out = json.loads(p.stdout.strip().splitlines()[-1])
		self.assertEqual(out["errors"], [])
		return out

	def withdrawal(self, **kw):
		# TASKS-438 item E.5: the server's words for what the action does to the lot record (`withdrawal_effect`)
		effect = {"effect": "it takes the release away from lot record LOT-1", "released": True}
		return {"kind": "withdrawal", "available": True, "refused": None, **PREVIEW, **effect, **kw}

	def test_it_asks_the_server_what_the_chosen_action_does(self):
		out = self.form({"kind": None})
		self.assertEqual(
			out["calls"],
			[
				{
					"method": "amb_w_tds.api.release_preview.for_action",
					"args": {"doctype": self.DOCTYPE, "name": "COA-1", "action": "Reject"},
					"freeze": False,
				}
			],
		)

	def test_an_action_that_withdraws_nothing_goes_on_as_before(self):
		out = self.form({"kind": None})
		self.assertEqual((out["resolved"], out["dialogs"], out["unfreeze"]), (True, [], 0))
		self.assertEqual(out["selected"], "Reject")

	def test_a_withdrawal_opens_the_dialog_and_the_frameworks_own_call_is_not_made(self):
		out = self.form(self.withdrawal())
		self.assertEqual((out["resolved"], out["shown"], out["unfreeze"]), (False, True, 1))
		(dialog,) = out["dialogs"]
		self.assertEqual((dialog["title"], dialog["primary"]), ("Withdraw the approval", "Reject"))
		reason = dialog["fields"][1]
		self.assertEqual(
			(reason["fieldname"], reason["reqd"], reason["fieldtype"]), ("reason", 1, "Small Text")
		)
		self.assertEqual(len(out["calls"]), 1)  # nothing is run before the reason is given

	def test_the_dialogs_list_is_the_previews_rows_in_their_order(self):
		out = self.form(self.withdrawal(), lines=True)
		self.assertEqual(
			out["lines"],
			[
				f'"Reject" on {self.DOCTYPE} COA-1: it takes the release away from lot record LOT-1.',
				"Lot records that will change:",
				"Lot record LOT-1 (level 1): Passed becomes Pending.",
				"Lot record SUB-1 (level 2): Passed becomes Pending.",
				"Lot record SUB-2 (level 2): stays Failed (Own certificate); only what it records about this certificate is written.",
				"For the lot of this certificate: lot record LOT-1 is taken back to Pending.",
				LAST_LINE,
			],
		)
		html = out["dialogs"][0]["fields"][0]["options"]
		self.assertEqual(html, "".join(f"<p>{line}</p>" for line in out["lines"]))
		# one line per record of the preview, each naming its record, in the preview's order
		listed = [line for line in out["lines"] if line.startswith("Lot record ")]
		self.assertEqual(
			[line.split(" ")[2] for line in listed], [row["record"] for row in PREVIEW["records"]]
		)

	def test_a_status_with_its_source_and_a_hand_hold(self):
		records = [
			{
				"record": "LOT-1",
				"level": "1",
				"from": "Passed",
				"to": "Failed",
				"source_to": "Own certificate",
			},
			{"record": "SUB-1", "level": "2", "from": "Passed", "to": "Failed", "source_to": "Inherited"},
			{"record": "SUB-2", "level": "2", "from": "Hold", "to": "Hold", "source_to": "Hold action"},
		]
		out = self.form(self.withdrawal(records=records, outcome="lot record LOT-1 is Failed"), lines=True)
		self.assertEqual(
			out["lines"][2:5],
			[
				"Lot record LOT-1 (level 1): Passed becomes Failed (Own certificate).",
				"Lot record SUB-1 (level 2): Passed becomes Failed (Inherited).",
				"Lot record SUB-2 (level 2): stays Hold (Hold action); only what it records about this certificate is written.",
			],
		)

	def test_a_preview_that_writes_no_record_says_so_with_the_lots_outcome(self):
		out = self.form(
			self.withdrawal(records=[], outcome="lot record LOT-1 is unchanged", becomes="Passed"), lines=True
		)
		self.assertEqual(
			out["lines"][1:],
			[
				"No lot record changes.",
				"For the lot of this certificate: lot record LOT-1 is unchanged.",
				LAST_LINE,
			],
		)

	def test_a_certificate_without_a_lot_still_asks_the_reason_and_says_so(self):
		preview = {"kind": "withdrawal", "available": True, "refused": None, "lot": None, "records": []}
		out = self.form(preview, lines=True)
		self.assertEqual(
			out["lines"][1:],
			[
				"This certificate names no lot record: no lot record changes. A reason is still required.",
				LAST_LINE,
			],
		)
		self.assertEqual(out["dialogs"][0]["fields"][1]["reqd"], 1)

	def test_a_lot_app_without_the_preview_and_a_refusal_of_the_lot_app(self):
		old = {"kind": "withdrawal", "available": False, "refused": None, "lot": "LOT-1", "records": []}
		out = self.form(old, lines=True)
		self.assertIn("the lot app on this site does not provide the preview", out["lines"][1])
		self.assertIn("Lot record LOT-1", out["lines"][1])
		self.assertEqual(out["dialogs"][0]["fields"][1]["reqd"], 1)
		refused = dict(old, available=True, refused="Lot record LOT-1 does not exist")
		out = self.form(refused, lines=True)
		self.assertEqual(
			out["lines"][1],
			"The lot app refuses this action for lot record LOT-1: Lot record LOT-1 does not exist",
		)

	def test_names_arrive_escaped(self):
		records = [{"record": "<b>L</b>", "level": "1", "from": "Passed", "to": "Pending", "source_to": ""}]
		out = self.form(self.withdrawal(records=records, lot="<b>L</b>", outcome="<i>o</i>"), lines=True)
		text = " ".join(out["lines"])
		self.assertIn("&lt;b&gt;L&lt;/b&gt;", text)
		self.assertNotIn("<b>", text)
		self.assertNotIn("<i>", text)

	def test_without_a_reason_nothing_is_sent(self):
		for typed in (None, "", "   "):
			with self.subTest(typed=typed):
				out = self.form(self.withdrawal(), press="primary", typed=typed)
				self.assertEqual(len(out["calls"]), 1)
				self.assertEqual(out["messages"], ["A reason is required."])
				self.assertEqual((out["hidden"], out["reloads"]), (False, 0))

	def test_with_a_reason_the_action_is_run_by_the_call_that_carries_it(self):
		for action in ("Reject", "Cancel"):
			with self.subTest(action=action):
				out = self.form(self.withdrawal(), action=action, press="primary", typed=f"  {REASON} ")
				self.assertEqual(
					out["calls"][1],
					{
						"method": "amb_w_tds.api.release_preview.withdraw",
						"args": {
							"doctype": self.DOCTYPE,
							"name": "COA-1",
							"action": action,
							"reason": REASON,
						},
						"freeze": True,
					},
				)
				self.assertEqual((out["hidden"], out["reloads"], out["resolved"]), (True, 1, False))
				# closed on the server's answer, before the form is read again; the button is not pressed twice
				self.assertEqual((out["order"], out["primary"]), (["reload:hidden"], ["disabled"]))
				# the page's freeze: the one the form lifted when the dialog opened, and the call's own pair
				self.assertEqual((out["freeze"], out["unfreeze"]), (1, 2))
				self.assertNotIn("frappe.model.workflow.apply_workflow", [c["method"] for c in out["calls"]])

	def test_when_the_server_refuses_the_dialog_stays_with_the_reason_as_typed(self):
		"""Review of item D: the dialog was closed before the call, so a refusal lost the typed reason."""
		out = self.form(self.withdrawal(), press="primary", typed=REASON, refuse=True)
		self.assertEqual(out["calls"][1]["method"], "amb_w_tds.api.release_preview.withdraw")
		self.assertEqual((out["hidden"], out["reloads"], out["shown"]), (False, 0, True))
		self.assertEqual(out["primary"], ["disabled", "enabled"])  # the button is given back
		self.assertEqual((out["freeze"], out["unfreeze"]), (1, 2))  # as on success: nothing left frozen
		# the reason is the dialog's own field; nothing of the form script writes to it or clears it
		with open(
			os.path.join(PKG, "amb_w_tds", "doctype", self.FOLDER, self.FOLDER + ".js"), encoding="utf-8"
		) as f:
			text = f.read()
		block = text[text.index("function ask_withdrawal_reason(") :]
		block = block[: block.index("\n}\n")]
		self.assertEqual(block.count("d.hide()"), 2)  # on success, and "Do not withdraw"
		for word in ("set_value", "clear(", "set_values"):
			self.assertNotIn(word, block, word)

	def test_the_reason_field_carries_the_servers_limit_and_a_longer_one_is_not_sent(self):
		out = self.form(self.withdrawal())
		self.assertEqual(out["dialogs"][0]["fields"][1]["length"], rules.WITHDRAWAL_REASON_MAX)
		self.assertEqual(rules.WITHDRAWAL_REASON_MAX, 500)
		out = self.form(self.withdrawal(), press="primary", typed="x" * 501)
		self.assertEqual(len(out["calls"]), 1)
		self.assertEqual(
			out["messages"], ["The reason has 501 characters; at most 500 fit. Shorten the reason."]
		)
		self.assertEqual((out["hidden"], out["primary"]), (False, []))
		# counted as the server keeps it (white space collapsed): 500 characters with runs of spaces are sent
		spaced = "x" * 250 + "     " + "y" * 249
		out = self.form(self.withdrawal(), press="primary", typed=spaced)
		self.assertEqual(len(out["calls"]), 2)
		self.assertEqual(len(rules.clean_reason(spaced)), 500)

	def test_do_not_withdraw_runs_nothing(self):
		out = self.form(self.withdrawal(), press="secondary")
		self.assertEqual(
			(len(out["calls"]), out["hidden"], out["reloads"], out["resolved"]), (1, True, 0, False)
		)
		self.assertIsNone(out["selected"])

	def test_when_the_server_cannot_be_asked_the_action_is_not_run(self):
		out = self.form(None, fail=True)
		self.assertEqual((out["resolved"], out["dialogs"], out["unfreeze"]), (False, [], 1))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmbForm(FormBase, unittest.TestCase):
	FOLDER, DOCTYPE = "coa_amb", "COA AMB"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmb2Form(FormBase, unittest.TestCase):
	FOLDER, DOCTYPE = "coa_amb2", "COA AMB2"


class TestSpanishByTranslation(unittest.TestCase):
	def translated(self):
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf8", newline="") as f:
			return {row[0]: row[1] for row in csv.reader(f) if row}

	def test_every_text_of_the_dialog_has_its_spanish(self):
		spanish = self.translated()
		for folder in ("coa_amb", "coa_amb2"):
			with open(
				os.path.join(PKG, "amb_w_tds", "doctype", folder, folder + ".js"), encoding="utf-8"
			) as f:
				text = f.read()
			block = text[text.index("// TASKS-425 item D (decisions 442, 446)") :]
			block = (
				block[: block.index("\n// TASKS-425 item ", 10)]
				if "\n// TASKS-425 item " in block[10:]
				else block
			)
			texts = re.findall(r"__\('((?:[^'\\]|\\.)*)'[,)]", block)
			self.assertGreaterEqual(len(texts), 12, folder)
			for source in texts:
				self.assertTrue(spanish.get(source), (folder, source))
				self.assertNotEqual(spanish[source], source)

	def test_every_text_of_the_server_has_its_spanish(self):
		spanish = self.translated()
		source = inspect.getsource(api)
		for fn in (
			rules.refuse_withdrawal_without_reason,
			rules.keep_withdrawal_reason,
		):
			source += inspect.getsource(fn)
		texts = re.findall(r'_\(\s*"((?:[^"\\]|\\.)*)"\s*\)', source)
		self.assertGreaterEqual(len(texts), 10)
		for text in [*texts, rules.REASON_NOT_IN_LOT_HISTORY]:
			self.assertTrue(spanish.get(text), text)

	def test_placeholders_survive_the_translation(self):
		for source, target in self.translated().items():
			self.assertEqual(
				sorted(re.findall(r"\{\d\}", source)), sorted(re.findall(r"\{\d\}", target)), source
			)


# ---------------------------------------------------------------------------------------------------------------
# the two apps together
# ---------------------------------------------------------------------------------------------------------------
lq = both_apps.lq
HAS_PREVIEW = bool(lq is not None and callable(getattr(lq, "preview_withdrawal", None)))
TAKES_REASON = bool(lq is not None and "reason" in inspect.signature(lq.certificate_withdrawn).parameters)


class NotedTable(both_apps.Table if lq is not None else object):
	"""The lot table of `test_lot_release_with_spc`, which also keeps what each history row says."""

	def __init__(self):
		super().__init__()
		self.notes = []

	def save(self, name, values, reason=None, note=None, always=False):
		written = super().save(name, values, reason=reason, note=note, always=always)
		if written:
			self.notes.append((name, f"{reason or ''} | {note or ''}"))
		return written


def released_tree():
	"""LOT (level 1) with SUB (level 2) with CONT (level 3), released by an approved COA AMB2 of the lot."""
	table = NotedTable().add("LOT", "1").add("SUB", "2", "LOT").add("CONT", "3", "SUB")
	live = both_apps.Site(table)
	live.approve("COA AMB2", "COA2-1", "LOT")
	return table, live


@unittest.skipUnless(both_apps.SPC_OF_390, both_apps.SKIP_REASON)
class TestTheRejectThroughBothApps(unittest.TestCase):
	def test_the_reject_takes_all_three_back_whatever_the_lot_apps_age(self):
		table, live = released_tree()
		self.assertEqual(table.state("LOT")[0], "Passed")
		live.reject("COA AMB2", "COA2-1", "LOT")
		self.assertEqual([table.state(n)[0] for n in ("LOT", "SUB", "CONT")], ["Pending"] * 3)

	@unittest.skipIf(TAKES_REASON, "the lot app on the path takes `reason`: see the next test")
	def test_an_older_lot_app_withdraws_and_the_user_is_told_the_history_lacks_the_reason(self):
		table, live = released_tree()
		live.reject("COA AMB2", "COA2-1", "LOT")
		told = [c.args[0] for c in live.tds.msgprint.call_args_list]
		self.assertEqual(len([t for t in told if rules.REASON_NOT_IN_LOT_HISTORY in t]), 1)
		self.assertFalse(HAS_PREVIEW)

	@unittest.skipUnless(TAKES_REASON, "the lot app on the path is older than TASKS-425 (no `reason`)")
	def test_the_reason_is_in_the_history_row_of_each_record_the_withdrawal_writes(self):
		table, live = released_tree()
		before = len(table.notes)
		live.reject("COA AMB2", "COA2-1", "LOT")
		rows = table.notes[before:]
		self.assertTrue(rows)
		for name, text in rows:
			self.assertIn(
				f"withdrawal reason: {GIVEN_REASON}",
				text,
				name,
			)
		told = [c.args[0] for c in live.tds.msgprint.call_args_list]
		self.assertEqual([t for t in told if rules.REASON_NOT_IN_LOT_HISTORY in t], [])

	@unittest.skipUnless(
		HAS_PREVIEW, "the lot app on the path is older than TASKS-425 (no `preview_withdrawal`)"
	)
	def test_what_the_dialog_lists_is_what_the_withdrawal_then_writes(self):
		for standing_result in (None, "Fail"):
			with self.subTest(standing=standing_result):
				table, live = released_tree()
				if standing_result:
					live.approve("COA AMB", "COA-9", "LOT", result=standing_result)
				certificate = stored("COA AMB2", "Approved", lot="LOT", name="COA2-1")
				with (
					live.running(both_apps.APPROVER),
					mock.patch.object(api, "_certificate", lambda dt, n: certificate),
					# TASKS-453 item F.6: the approver may read the lot record, and only "LOT" is asked about
					a_lot_reader("LOT") as lots_asked,
				):
					answer = api.withdrawal("COA AMB2", "COA2-1")
				self.assertEqual(lots_asked, ["LOT"])
				before = {name: table.state(name) for name in table.rows}
				self.assertEqual(answer["available"], True)
				self.assertEqual(
					[(r["record"], r["from"]) for r in answer["records"]],
					[(r["record"], before[r["record"]][0]) for r in answer["records"]],
				)
				live.reject("COA AMB2", "COA2-1", "LOT")
				after = {name: table.state(name) for name in table.rows}
				for row in answer["records"]:
					self.assertEqual(
						(after[row["record"]][0], after[row["record"]][1]), (row["to"], row["source_to"]), row
					)
				changed = sorted(name for name in table.rows if before[name] != after[name])
				self.assertEqual(sorted(set(changed) - {r["record"] for r in answer["records"]}), [])
				self.assertEqual(answer["becomes"], after["LOT"][0])


if __name__ == "__main__":
	unittest.main()
