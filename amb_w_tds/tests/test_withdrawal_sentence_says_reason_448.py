"""TASKS-448 item C.5 (decision 582 a), DB-free but with the REAL framework (pattern:
`test_generic_refusals_for_non_readers_446`): Frappe's own `frappe.has_permission`, `frappe.permissions.has_permission`
and its printing decorator, `frappe.throw`, `frappe.msgprint` and the response's message log. Only the database reads
are stubbed.

The withdrawal refused for want of a reason, for a user who may not read the lot record (or a lot record that does
not exist), now also says that a reason is needed: "{doctype} {name} cannot be withdrawn without a reason. A reason
is required, and the lot record {lot} cannot be shown to your user." It is the only message (no framework message
beside it), its title stays "Reason required", and no fact of the lot record is read for it. A reader's sentence is
unchanged. The sentence has its Spanish row."""

import csv
import inspect
import os
import re
import unittest
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds.tests.test_permission_messages_taken_back_444 import (
	BOTH,
	LOT,
	RealFramework,
	certificate,
	outcome,
)

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EFFECT = "it takes the release away from lot record LOT-1"
SENTENCE = (
	"{0} {1} cannot be withdrawn without a reason. A reason is required, and the lot record {2} cannot be shown"
	" to your user."
)
OLD_SENTENCE = "{0} {1} cannot be withdrawn for a reason on lot record {2}, which your user may not read."


def generic(doctype):
	return SENTENCE.format(doctype, "COA-1", "LOT-1")


def spanish_rows():
	with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf8", newline="") as f:
		return {r[0]: r[1] for r in csv.reader(f) if r}


class Withdrawal(unittest.TestCase):
	def refuse(self, call, doctype, read, stored, reason=None):
		"""(outcome, the message log's titles, the `withdrawal_effect` stand-in) of `call(doc)`."""
		effect = mock.Mock(return_value=EFFECT)
		with (
			RealFramework(read, stored),
			mock.patch.object(rules, "withdrawal_effect", effect),
			rules.withdrawal_reason_given(doctype, "COA-1", reason),
		):
			answer = outcome(lambda: call(certificate(doctype)))
			titles = [m.get("title") for m in frappe.local.message_log]
		return answer, titles, effect


class TestTheNonReaderIsToldAReasonIsNeeded(Withdrawal):
	"""Item C.5: `refuse_withdrawal_without_reason` (the save of a Reject and the cancel, on every path), both
	types, for a lot record the user may not read and for one that does not exist."""

	def test_the_sentence_says_a_reason_is_required_and_nothing_else(self):
		for doctype in BOTH:
			for stored in ({"LOT-1": LOT}, {}):
				with self.subTest(doctype=doctype, lot_exists=bool(stored)):
					refused, titles, effect = self.refuse(
						lambda doc: rules.refuse_withdrawal_without_reason(doc, "LOT-1"),
						doctype,
						{doctype: 1},
						stored,
					)
					sentence = generic(doctype)
					self.assertEqual(refused, (frappe.ValidationError, sentence, [sentence]))
					self.assertIn("without a reason", sentence)
					self.assertIn("A reason is required", sentence)
					self.assertEqual(titles, ["Reason required"])
					effect.assert_not_called()  # no fact of the lot record is read for the message

	def test_the_save_that_leaves_approved_gives_the_same_sentence(self):
		"""The workflow's Reject of an Approved certificate (`refuse_leaving_approved_without_reason`): the lot is
		the stored one."""
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				with (
					mock.patch.object(rules, "leaves_approved", return_value=True),
					mock.patch.object(rules, "_before", return_value=certificate(doctype)),
				):
					refused, titles, effect = self.refuse(
						rules.refuse_leaving_approved_without_reason, doctype, {doctype: 1}, {"LOT-1": LOT}
					)
				self.assertEqual(refused, (frappe.ValidationError, generic(doctype), [generic(doctype)]))
				self.assertEqual(titles, ["Reason required"])
				effect.assert_not_called()


class TestTheReaderIsUnchanged(Withdrawal):
	def test_a_reader_gets_the_full_sentence(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				refused, titles, effect = self.refuse(
					lambda doc: rules.refuse_withdrawal_without_reason(doc, "LOT-1"),
					doctype,
					{doctype: 1, rules.LOT_DOCTYPE: 1},
					{"LOT-1": LOT},
				)
				full = (
					f"{doctype} COA-1: this action needs a reason, and none was given: {EFFECT}. Nothing was changed."
					f" Use the action on the certificate's form, which asks for the reason; from code or the API"
					f" call {rules.WITHDRAW_ENDPOINT} with a reason."
				)
				self.assertEqual(refused, (frappe.ValidationError, full, [full]))
				self.assertEqual(titles, ["Reason required"])
				effect.assert_called_once()

	def test_with_a_reason_nothing_is_asked_or_said(self):
		for doctype in BOTH:
			for read in ({doctype: 1}, {doctype: 1, rules.LOT_DOCTYPE: 1}):
				with self.subTest(doctype=doctype, lot_read=len(read) == 2):
					answer, _titles, effect = self.refuse(
						lambda doc: rules.refuse_withdrawal_without_reason(doc, "LOT-1"),
						doctype,
						read,
						{"LOT-1": LOT},
						reason="a reason",
					)
					self.assertEqual(answer, (None, None, []))
					effect.assert_not_called()


class TestSpanishRow(unittest.TestCase):
	def test_the_sentence_has_its_spanish_row_and_the_old_one_is_gone(self):
		texts = re.findall(
			r'_\(\s*"((?:[^"\\]|\\.)*)"\s*\)', inspect.getsource(rules.refuse_withdrawal_without_reason)
		)
		self.assertIn(SENTENCE, texts)
		self.assertNotIn(OLD_SENTENCE, texts)
		spanish = spanish_rows()
		self.assertEqual(
			spanish.get(SENTENCE),
			"{0} {1} no se puede retirar sin un motivo. Se requiere un motivo, y el registro de lote {2} no se"
			" puede mostrar a su usuario.",
		)
		self.assertNotIn(OLD_SENTENCE, spanish)
		for text in texts:
			self.assertTrue(spanish.get(text), text)
