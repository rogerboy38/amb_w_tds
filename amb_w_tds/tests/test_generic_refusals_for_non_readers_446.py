"""TASKS-446 item B.6 (decision 572), DB-free but with the REAL framework (pattern:
`test_permission_messages_taken_back_444`): Frappe's own `frappe.has_permission`,
`frappe.permissions.has_permission` and its printing decorator, `frappe.throw`, `frappe.msgprint` and the response's
message log. Only the database reads are stubbed (the documents, the meta, the role and document permissions, the
shares, and the lot record's Batches).

For a user who may not read the lot record (or a lot record that does not exist), the approval's no-Batch refusal
(the approval itself, `approvable_lot_batches`, and `approval_refused_for`, also through the preview the desk asks
over REST) says only "{doctype} {name} cannot be approved for a reason on lot record {lot}, which your user may not
read.", and the withdrawal's refusal without a reason only "{doctype} {name} cannot be withdrawn without a reason. A
reason is required, and the lot record {lot} cannot be shown to your user." (TASKS-448 item C.5, decision 582 a),
with no lot fact and no framework message beside it, both certificate types. A reader gets the full sentence."""

import unittest
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds.api import release_preview as api
from amb_w_tds.tests.test_permission_messages_taken_back_444 import (
	BOTH,
	LOT,
	RealFramework,
	certificate,
	outcome,
)

# `RealFramework` stands `approval_refused_for` in; item B.6 judges the real one
APPROVAL_REFUSED_FOR = rules.approval_refused_for
NO_BATCH = "no stock Batch is linked to lot record LOT-1 or below it: the inspection and non-conformance checks cannot be run."
EFFECT = "it takes the release away from lot record LOT-1"


def generic(doctype, verb):
	if verb == "withdrawn":  # TASKS-448 item C.5 (decision 582 a): the sentence says a reason is needed
		return (
			f"{doctype} COA-1 cannot be withdrawn without a reason. A reason is required, and the lot record LOT-1"
			" cannot be shown to your user."
		)
	return f"{doctype} COA-1 cannot be {verb} for a reason on lot record LOT-1, which your user may not read."


def full_approval(doctype):
	return f"{doctype} COA-1 cannot be approved: {NO_BATCH}"


def approving(doctype):
	doc = certificate(doctype)
	doc.filled_by = "filler.f"
	return doc


# ── item B.6 ───────────────────────────────────────────────────────────────────


class Approval(RealFramework):
	"""The real `approval_refused_for`, with the lot record's Batches read as none (`lot_batches_or_reason`)."""

	def __enter__(self):
		super().__enter__()
		self.more = [
			mock.patch.object(rules, "approval_refused_for", APPROVAL_REFUSED_FOR),
			mock.patch.object(rules, "lot_batches_or_reason", return_value=([], NO_BATCH)),
		]
		for p in self.more:
			p.start()
		return self

	def __exit__(self, *exc):
		for p in reversed(self.more):
			p.stop()
		return super().__exit__(*exc)


class TestNoBatchRefusalForANonReader(unittest.TestCase):
	"""Item B.6, the approval's no-Batch refusal: the approval itself (`approvable_lot_batches`, what the save runs)
	and `approval_refused_for` (the preview), both types."""

	def test_non_reader_gets_the_generic_sentence_only(self):
		for doctype in BOTH:
			for stored in (
				{"LOT-1": LOT},
				{},
			):  # a lot record the user may not read, and one that does not exist
				with self.subTest(doctype=doctype, lot_exists=bool(stored)):
					with Approval({doctype: 1}, dict(stored)):
						refused = outcome(lambda: rules.approvable_lot_batches(approving(doctype)))
					sentence = generic(doctype, "approved")
					self.assertEqual(refused, (frappe.ValidationError, sentence, [sentence]))
					self.assertNotIn("stock Batch", refused[1])
					with Approval({doctype: 1}, dict(stored)):
						self.assertEqual(rules.approval_refused_for(approving(doctype)), sentence)
						self.assertEqual(frappe.local.message_log, [])

	def test_a_reader_gets_the_full_sentence(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				read = {doctype: 1, rules.LOT_DOCTYPE: 1}
				with Approval(read, {"LOT-1": LOT}):
					refused = outcome(lambda: rules.approvable_lot_batches(approving(doctype)))
				self.assertEqual(
					refused, (frappe.ValidationError, full_approval(doctype), [full_approval(doctype)])
				)
				with Approval(read, {"LOT-1": LOT}):
					self.assertEqual(rules.approval_refused_for(approving(doctype)), full_approval(doctype))
					self.assertEqual(frappe.local.message_log, [])

	def test_the_preview_answers_the_generic_sentence_with_no_message(self):
		"""What the desk asks (`release_preview.approval`, over REST): `refused` is the generic sentence."""
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				stored = {"COA-1": approving(doctype), "LOT-1": LOT}
				with Approval({doctype: 1}, stored):
					answer = api.approval(doctype, "COA-1")
					self.assertEqual(answer["refused"], generic(doctype, "approved"))
					self.assertEqual(answer["refused_by"], api.REFUSED_BY_CERTIFICATE)
					self.assertEqual(frappe.local.message_log, [])
				with (
					Approval({doctype: 1, rules.LOT_DOCTYPE: 1}, stored),
					mock.patch.object(rules, "lot_items", return_value=["ITEM-1"]),
				):
					self.assertEqual(api.approval(doctype, "COA-1")["refused"], full_approval(doctype))

	def test_no_filler_refusal_is_unchanged_and_asked_first(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype), Approval({doctype: 1}, {"LOT-1": LOT}):
				doc = certificate(doctype)  # no filler recorded
				self.assertEqual(
					rules.approval_refused_for(doc), rules.refusal(doc, rules.no_filler_reason(doc))
				)


class TestWithdrawalWithoutAReasonForANonReader(unittest.TestCase):
	"""Item B.6, the withdrawal's refusal without a reason (`refuse_withdrawal_without_reason`: the save of a Reject
	and the cancel, on every path), both types."""

	def refuse(self, doctype, read, stored, reason=None):
		effect = mock.Mock(return_value=EFFECT)
		with (
			RealFramework(read, stored),
			mock.patch.object(rules, "withdrawal_effect", effect),
			rules.withdrawal_reason_given(doctype, "COA-1", reason),
		):
			return outcome(
				lambda: rules.refuse_withdrawal_without_reason(certificate(doctype), "LOT-1")
			), effect

	def test_non_reader_gets_the_generic_sentence_only(self):
		for doctype in BOTH:
			for stored in ({"LOT-1": LOT}, {}):
				with self.subTest(doctype=doctype, lot_exists=bool(stored)):
					refused, effect = self.refuse(doctype, {doctype: 1}, stored)
					sentence = generic(doctype, "withdrawn")
					self.assertEqual(refused, (frappe.ValidationError, sentence, [sentence]))
					effect.assert_not_called()  # no fact of the lot record is read for the message

	def test_a_reader_gets_the_full_sentence(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				refused, effect = self.refuse(doctype, {doctype: 1, rules.LOT_DOCTYPE: 1}, {"LOT-1": LOT})
				self.assertIs(refused[0], frappe.ValidationError)
				self.assertIn(
					f"{doctype} COA-1: this action needs a reason, and none was given: {EFFECT}.", refused[1]
				)
				self.assertEqual(refused[2], [refused[1]])
				effect.assert_called_once()

	def test_with_a_reason_nothing_is_asked_or_said(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				answer, _effect = self.refuse(doctype, {doctype: 1}, {"LOT-1": LOT}, reason="a reason")
				self.assertEqual(answer, (None, None, []))
