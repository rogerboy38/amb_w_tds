"""TASKS-422 item A (tds), DB-free: the amendment of a cancelled certificate can be saved.

- The form's Amend copies every field of the cancelled original, the ones marked "no copy" included. The amendment
  takes its own number from its own name (`certificate_rules.set_number`, called by `set_coa_number` of both
  controllers in `before_save`); the original's number is never reused.
- It starts without the original's signature, approver, approval date and signer, and in no workflow state (the
  framework then writes the workflow's first state; the copied "Cancelled" is refused by the framework's own check,
  run here as shipped).
- The fillers list stays as ruled (decision 349): whoever filled the original cannot approve the amendment.

A save is run as the framework runs it before the write: `before_validate`, `validate`, `before_save`, on documents
built without a database, as in `test_amend_keeps_fillers_and_variant_sales_397`."""

import os
import unittest
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2 as amb2
from amb_w_tds.tests.test_amend_keeps_fillers_and_variant_sales_397 import (
	originals_site,
	stored_after_insert,
	to_review_and_ask,
)
from amb_w_tds.tests.test_certificate_rules_b1 import _throw, cert, row, stored
from amb_w_tds.tests.test_filler_list_and_share_391 import IN_THE_LIST
from amb_w_tds.tests.test_identity_share_freeze_387 import WORKFLOW_OF, _workflows, as_sent

BOTH = ("COA AMB", "COA AMB2")
A, B, C, D = "first.a", "second.b", "third.c", "amender.d"
ORIGINAL, AMENDMENT = "COA-26-0007", "COA-26-0007-1"
ORIGINALS = {ORIGINAL: {"filled_by": B, rules.FILLERS_FIELD: f"{A}\n{B}"}}
FRAPPE_JS = os.path.join(os.path.dirname(frappe.__file__), "public", "js", "frappe", "model", "create_new.js")


def amendment(doctype, **kw):
	"""What the form's Amend sends for a cancelled, shared certificate: a new draft that names its original and carries
	everything the original had, its number, signature, signer, approver, approval date and state included."""
	values = dict(
		name=AMENDMENT,
		amended_from=ORIGINAL,
		coa_number=ORIGINAL,
		rows=[row("r1", "5"), row("r2", "6")],
		batch_reference="LOT-1",
		autorizacion="signature of the original's approver",
		approved_by=C,
		approval_date="2026-11-20",
		state="Cancelled",
	)
	if doctype in rules.SIGNED_CERTIFICATES:
		values["signed_by"] = C
	values.update(kw)
	return cert(doctype, new=True, **values)


def insert(doc, user=D, originals=None, validate=True):
	"""The insert of a new certificate as `user`: `before_validate`, `validate`, `before_save`. With
	`validate=False`, as under `flags.ignore_validate`: `before_validate` only. Returns the refusal, or None."""
	with originals_site(user, ORIGINALS if originals is None else originals):
		try:
			with mock.patch.object(amb2, "refuse_taking_rows_of_approved", lambda d: None):
				doc.before_validate()
			if validate:
				doc.validate()
				doc.before_save()
		except frappe.ValidationError as e:
			return str(e)
	return None


class TestTheAmendmentTakesItsOwnNumber(unittest.TestCase):
	def test_the_amendment_of_a_cancelled_certificate_saves_with_its_own_number(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				d = amendment(doctype)
				self.assertIsNone(insert(d))
				self.assertEqual(d.coa_number, AMENDMENT)
				self.assertNotEqual(d.coa_number, ORIGINAL)

	def test_an_amendment_that_carries_no_number_takes_its_name_too(self):
		"""Before, an amendment with an empty number got none (`not self.amended_from`)."""
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				d = amendment(doctype, coa_number=None)
				self.assertIsNone(insert(d))
				self.assertEqual(d.coa_number, AMENDMENT)

	def test_both_controllers_take_the_number_from_the_shared_rule(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				d = amendment(doctype)
				with mock.patch.object(rules, "set_number") as shared:
					d.set_coa_number()
				shared.assert_called_once_with(d)

	def test_every_other_certificate_keeps_its_number_as_before(self):
		"""An empty number takes the name; a number that is there stays: on a new certificate that is no amendment
		(a number sent by an import), on a stored certificate, and on a stored amendment."""
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				new = cert(doctype, new=True, name="COA-9", coa_number=None)
				new.set_coa_number()
				self.assertEqual(new.coa_number, "COA-9")
				sent = cert(doctype, new=True, name="COA-9", coa_number="LEGACY-1")
				sent.set_coa_number()
				self.assertEqual(sent.coa_number, "LEGACY-1")
				kept = cert(doctype, name="COA-9", coa_number="LEGACY-1")
				kept.set_coa_number()
				self.assertEqual(kept.coa_number, "LEGACY-1")
				stored_amendment = cert(doctype, name=AMENDMENT, coa_number="LEGACY-1", amended_from=ORIGINAL)
				stored_amendment.set_coa_number()
				self.assertEqual(stored_amendment.coa_number, "LEGACY-1")


class TestTheAmendmentStartsUnapproved(unittest.TestCase):
	def test_signature_approver_and_approval_date_start_empty(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				d = amendment(doctype)
				self.assertIsNone(insert(d))
				self.assertEqual((d.autorizacion, d.approved_by, d.approval_date), (None, None, None))
				if doctype in rules.SIGNED_CERTIFICATES:
					self.assertIsNone(d.signed_by)

	def test_they_are_emptied_also_when_validate_is_skipped(self):
		"""`before_validate` runs for every insert, also under `flags.ignore_validate`."""
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				d = amendment(doctype)
				self.assertIsNone(insert(d, validate=False))
				self.assertEqual((d.autorizacion, d.approved_by, d.approval_date), (None, None, None))
				if doctype in rules.SIGNED_CERTIFICATES:
					self.assertIsNone(d.signed_by)
				self.assertIsNone(d.get(rules.STATE_FIELD[doctype]))
				# review finding 7: the number too, although `before_save` (the controllers' `set_coa_number`) is
				# skipped under that flag: the amendment never keeps the original's number
				self.assertEqual(d.coa_number, AMENDMENT)

	def test_the_copied_state_is_emptied_so_the_framework_gives_the_first_state(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				d = amendment(doctype)
				self.assertIsNone(insert(d))
				self.assertIsNone(d.get(rules.STATE_FIELD[doctype]))

	def test_the_frameworks_workflow_check_refuses_the_copied_state_and_accepts_the_emptied_one(self):
		"""Frappe's `validate_workflow`, as shipped, on each certificate's workflow fixture: a new document in the
		state "Cancelled" is refused; one without a state gets the first state, Draft."""
		from frappe.model import workflow as frappe_workflow

		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				fixture = _workflows()[WORKFLOW_OF[doctype]]
				description = frappe._dict(
					workflow_state_field=fixture["workflow_state_field"],
					states=[frappe._dict(s) for s in fixture["states"]],
				)
				self.assertEqual(description.workflow_state_field, rules.STATE_FIELD[doctype])
				with mock.patch.object(frappe_workflow, "get_workflow", lambda dt: description):
					copied = amendment(doctype)
					copied.set = lambda field, value: copied.__dict__.__setitem__(field, value)
					with self.assertRaises(frappe.ValidationError) as refused:
						with (
							mock.patch.object(frappe_workflow, "_", lambda s: s),
							mock.patch.object(frappe, "throw", _throw),
						):
							frappe_workflow.validate_workflow(copied)
					self.assertIn("transition not allowed", str(refused.exception))
					emptied = amendment(doctype)
					emptied.set = lambda field, value: emptied.__dict__.__setitem__(field, value)
					self.assertIsNone(insert(emptied))
					frappe_workflow.validate_workflow(emptied)
					self.assertEqual(emptied.get(rules.STATE_FIELD[doctype]), "Draft")

	def test_a_new_certificate_that_is_no_amendment_keeps_its_signature_and_state(self):
		"""Only an amendment is emptied: a new certificate keeps the signature it carries (it has no signer, so the
		signature serves no approval: `set_signed_by`) and the state it was sent with."""
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				d = cert(doctype, new=True, autorizacion="drawn", state="Draft")
				self.assertIsNone(insert(d))
				self.assertEqual((d.autorizacion, d.get(rules.STATE_FIELD[doctype])), ("drawn", "Draft"))

	def test_a_stored_amendment_keeps_its_own_signature_approval_and_state(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				s = stored(
					doctype, "Pending Supervisor", [row("r1", "5")], filled_by=D, amended_from=ORIGINAL
				)
				s.update(autorizacion="drawn by c", signed_by=C, coa_number=AMENDMENT)
				d = as_sent(doctype, s)
				self.assertIsNone(insert(d, user=A))
				self.assertEqual(
					(d.autorizacion, d.get(rules.STATE_FIELD[doctype]), d.coa_number),
					("drawn by c", "Pending Supervisor", AMENDMENT),
				)

	@unittest.skipUnless(os.path.exists(FRAPPE_JS), "the framework's client code is not on this machine")
	def test_the_frameworks_amend_ignores_no_copy(self):
		"""Why the mark on the field changes nothing: the client's copy skips "no copy" fields only when it is not
		an amend."""
		with open(FRAPPE_JS, encoding="utf8") as f:
			source = f.read()
		self.assertIn("const is_no_copy = !from_amend && df && cint(df.no_copy) == 1;", source)


class TestTheFillersOfTheOriginalStayBarred(unittest.TestCase):
	def test_a_filler_of_the_original_cannot_give_the_final_approval_of_the_amendment(self):
		"""The original was filled by A then B. D amends it. A and B are refused at the final approval; C, who filled
		nothing, signs the amendment himself (the original's signature is gone) and approves it."""
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				d = amendment(doctype)
				self.assertIsNone(insert(d))
				self.assertEqual((d.filled_by, d.fillers_since_draft), (D, f"{A}\n{B}\n{D}"))
				s = stored_after_insert(doctype, d)
				s.update(autorizacion=d.autorizacion, coa_number=d.coa_number, name=AMENDMENT)
				for filler in (A, B):
					self.assertIn(IN_THE_LIST, to_review_and_ask(doctype, s, filler, by=D) or "", filler)
				self.assertIsNone(to_review_and_ask(doctype, s, C, by=D))

	def test_the_copied_signature_serves_no_approval(self):
		"""COA AMB: the approver of the amendment has not signed it; the original's signature is not there to use."""
		d = amendment("COA AMB")
		self.assertIsNone(insert(d))
		s = stored_after_insert("COA AMB", d)
		s.update(autorizacion=d.autorizacion, name=AMENDMENT)
		with originals_site(D, ORIGINALS):
			sent = as_sent("COA AMB", s, state="Pending Supervisor")
			with mock.patch.object(amb2, "refuse_taking_rows_of_approved", lambda doc: None):
				sent.before_validate()
			sent.validate()
		s[rules.STATE_FIELD["COA AMB"]] = "Pending Supervisor"
		approve = as_sent("COA AMB", s, state="Approved")
		with originals_site(C, ORIGINALS):
			with self.assertRaises(frappe.ValidationError) as refused:
				with mock.patch.object(amb2, "refuse_taking_rows_of_approved", lambda doc: None):
					approve.before_validate()
				approve.validate()
		self.assertIn("it is not signed", str(refused.exception))


if __name__ == "__main__":
	unittest.main()
