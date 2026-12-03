"""Review of TASKS-428, finding 3, DB-free: a specification that certificates use keeps its type.

Every reader of the type reads it from the specification when it is needed, so a change of the type would change,
after the fact, what an approved certificate is: an Analysis certificate turned Receipt drops out of
`standing_certificates` and its Reject skips the lot app (the lot stays Passed, `released_by` naming a certificate
no longer Approved); a Receipt certificate turned Analysis would count as in force. So while any certificate
(COA AMB or COA AMB2, any docstatus) names the specification in `linked_tds`, its type does not change:

- `receipt.refuse_type_change_while_used`, at `before_validate` (every `save()`: desk, submit, insert,
  `frappe.client.set_value`; it runs even under `flags.ignore_validate`), `before_update_after_submit` and
  `before_cancel`;
- `receipt.refuse_merge_into_another_type`, at `before_rename`: a merge would point the certificates at a
  specification of the other type.

An amendment is a new name: the certificates keep naming the cancelled original, so the amendment is free."""

import importlib
import inspect
import os
import types
import unittest
from contextlib import contextmanager
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds import receipt

SPEC = "SPEC-1"
ANALYSIS, RECEIPT = "Analysis", "Receipt"
FRAPPE = os.path.dirname(os.path.abspath(frappe.__file__))


def _throw(msg, *a, **k):
	raise frappe.ValidationError(msg)


@contextmanager
def site(stored=None, certificates=None, has_field=True):
	"""`stored`: {specification name: its stored type}, a name not in it is not stored; `certificates`:
	{DocType: [(name, creation, linked_tds)]}."""
	stored = stored or {}
	certificates = certificates or {}
	reads = []

	def get_all(doctype, filters=None, fields=None, order_by=None, **kw):
		reads.append((doctype, filters, fields))
		if doctype == rules.SPECIFICATION_DOCTYPE:
			asked = {rules.folded(n) for n in filters["name"][1]}
			return [
				frappe._dict(name=name, custom_specification_type=kind)
				for name, kind in stored.items()
				if rules.folded(name) in asked
			]
		return [
			frappe._dict(name=name, creation=created)
			for name, created, spec in certificates.get(doctype, [])
			if rules.folded(spec) == rules.folded(filters["linked_tds"])
		]

	fake = types.SimpleNamespace(
		get_meta=lambda dt: types.SimpleNamespace(
			has_field=lambda f: has_field
			and dt == rules.SPECIFICATION_DOCTYPE
			and f == rules.SPECIFICATION_TYPE_FIELD
		),
		get_all=get_all,
		throw=_throw,
		reads=reads,
	)
	with (
		mock.patch.object(rules, "frappe", fake),
		mock.patch.object(receipt, "frappe", fake),
		mock.patch.object(receipt, "_", lambda s: s),
	):
		yield fake


def spec(kind, name=SPEC, **kw):
	return frappe._dict(name=name, custom_specification_type=kind, **kw)


def certificate_reads(fake):
	return [r for r in fake.reads if r[0] != rules.SPECIFICATION_DOCTYPE]


ONE_AMB2 = {"COA AMB2": [("COA-AMB2-0001", "2026-12-01 10:00:00", SPEC)]}


class TestTheTypeDoesNotChangeWhileUsed(unittest.TestCase):
	def refused(self, doc, **site_kw):
		with site(**site_kw), self.assertRaises(frappe.ValidationError) as caught:
			receipt.refuse_type_change_while_used(doc, "before_validate")
		return str(caught.exception)

	def test_analysis_to_receipt_is_refused_with_how_many_and_one_of_them(self):
		text = self.refused(spec(RECEIPT), stored={SPEC: ANALYSIS}, certificates=ONE_AMB2)
		self.assertEqual(
			text,
			"Specification SPEC-1 cannot change from type Analysis to type Receipt: certificates use it (1 in all, "
			"among them COA AMB2 COA-AMB2-0001), and each would change what it certifies. Make a new specification "
			"of type Receipt instead.",
		)

	def test_receipt_to_analysis_is_refused_and_a_coa_amb_counts_too(self):
		text = self.refused(
			spec(ANALYSIS),
			stored={SPEC: RECEIPT},
			certificates={"COA AMB": [("COA-0009", "2026-11-01 10:00:00", SPEC)]},
		)
		self.assertIn("cannot change from type Receipt to type Analysis", text)
		self.assertIn("(1 in all, among them COA AMB COA-0009)", text)
		self.assertIn("Make a new specification of type Analysis instead.", text)

	def test_both_certificate_doctypes_are_counted_and_the_newest_is_named(self):
		certificates = {
			"COA AMB": [("COA-0001", "2026-10-01 10:00:00", SPEC), ("COA-0002", "2026-12-02 09:00:00", SPEC)],
			"COA AMB2": [
				("COA-AMB2-0001", "2026-12-01 10:00:00", SPEC),
				("COA-AMB2-0002", "2026-12-01 11:00:00", "SPEC-OTHER"),
			],
		}
		text = self.refused(spec(RECEIPT), stored={SPEC: ANALYSIS}, certificates=certificates)
		self.assertIn("(3 in all, among them COA AMB COA-0002)", text)

	def test_a_certificate_naming_it_in_another_spelling_counts(self):
		text = self.refused(
			spec(RECEIPT),
			stored={SPEC: ANALYSIS},
			certificates={"COA AMB2": [("COA-AMB2-0001", "2026-12-01", "spec-1 ")]},
		)
		self.assertIn("(1 in all", text)

	def test_every_docstatus_of_both_certificate_doctypes_is_asked(self):
		with (
			site(stored={SPEC: ANALYSIS}, certificates=ONE_AMB2) as fake,
			self.assertRaises(frappe.ValidationError),
		):
			receipt.refuse_type_change_while_used(spec(RECEIPT), "before_validate")
		self.assertEqual(
			certificate_reads(fake),
			[
				("COA AMB", {"linked_tds": SPEC}, ["name", "creation"]),
				("COA AMB2", {"linked_tds": SPEC}, ["name", "creation"]),
			],
		)

	def test_without_certificates_the_type_may_change(self):
		for before, after in ((ANALYSIS, RECEIPT), (RECEIPT, ANALYSIS)):
			with site(
				stored={SPEC: before}, certificates={"COA AMB2": [("X", "2026", "SPEC-OTHER")]}
			) as fake:
				receipt.refuse_type_change_while_used(spec(after), "before_validate")
			self.assertEqual(
				[r[0] for r in certificate_reads(fake)], ["COA AMB", "COA AMB2"], "both DocTypes asked"
			)

	def test_the_same_type_reads_no_certificate(self):
		for stored, sent in (
			(ANALYSIS, ANALYSIS),
			(RECEIPT, RECEIPT),
			("", ANALYSIS),
			(None, ""),
			(ANALYSIS, "receipt"),  # read as every reader reads it: not exactly "Receipt" is Analysis
			("Receipt ", ANALYSIS),
		):
			with site(stored={SPEC: stored}, certificates=ONE_AMB2) as fake:
				receipt.refuse_type_change_while_used(spec(sent), "before_validate")
			self.assertEqual(certificate_reads(fake), [], (stored, sent))

	def test_an_empty_stored_type_is_analysis(self):
		text = self.refused(spec(RECEIPT), stored={SPEC: None}, certificates=ONE_AMB2)
		self.assertIn("from type Analysis to type Receipt", text)

	def test_a_new_receipt_specification_under_a_name_certificates_already_name_is_refused(self):
		"""A name not stored reads as Analysis, so the certificates that name it read Analysis until it is
		inserted (a specification deleted while only cancelled certificates named it)."""
		text = self.refused(spec(RECEIPT), stored={}, certificates=ONE_AMB2)
		self.assertIn("from type Analysis to type Receipt", text)
		with site(stored={}, certificates={}):
			receipt.refuse_type_change_while_used(spec(RECEIPT), "before_validate")

	def test_an_amendment_is_a_new_name_and_the_certificates_of_its_original_do_not_follow_it(self):
		amendment = spec(RECEIPT, name="SPEC-1-1", amended_from=SPEC)
		with site(stored={SPEC: ANALYSIS}, certificates=ONE_AMB2) as fake:
			receipt.refuse_type_change_while_used(amendment, "before_validate")
		self.assertEqual(
			[r[1] for r in certificate_reads(fake)], [{"linked_tds": "SPEC-1-1"}, {"linked_tds": "SPEC-1-1"}]
		)

	def test_no_name_no_read(self):
		with site(stored={SPEC: ANALYSIS}, certificates=ONE_AMB2) as fake:
			receipt.refuse_type_change_while_used(spec(RECEIPT, name=None), "before_validate")
		self.assertEqual(fake.reads, [])

	def test_a_site_without_the_field_reads_nothing(self):
		with site(stored={SPEC: ANALYSIS}, certificates=ONE_AMB2, has_field=False) as fake:
			receipt.refuse_type_change_while_used(spec(RECEIPT), "before_validate")
		self.assertEqual(fake.reads, [])

	def test_the_same_rule_at_update_after_submit_and_cancel(self):
		for event in ("before_update_after_submit", "before_cancel"):
			with (
				site(stored={SPEC: ANALYSIS}, certificates=ONE_AMB2),
				self.assertRaises(frappe.ValidationError),
			):
				receipt.refuse_type_change_while_used(spec(RECEIPT), event)


class TestAMerge(unittest.TestCase):
	def test_a_merge_into_the_other_type_is_refused_while_certificates_use_the_old_one(self):
		with site(stored={SPEC: ANALYSIS, "SPEC-R": RECEIPT}, certificates=ONE_AMB2):
			with self.assertRaises(frappe.ValidationError) as caught:
				receipt.refuse_merge_into_another_type(spec(ANALYSIS), "before_rename", SPEC, "SPEC-R", True)
		self.assertEqual(
			str(caught.exception),
			"Specification SPEC-1 cannot be merged into specification SPEC-R, which is of another type: "
			"certificates use SPEC-1 (1 in all, among them COA AMB2 COA-AMB2-0001), and each would change what "
			"it certifies.",
		)

	def test_a_plain_rename_a_merge_of_the_same_type_and_a_merge_without_certificates_pass(self):
		cases = (
			({SPEC: ANALYSIS, "SPEC-R": RECEIPT}, ONE_AMB2, "SPEC-R", False),
			({SPEC: ANALYSIS, "SPEC-A": ANALYSIS}, ONE_AMB2, "SPEC-A", True),
			({SPEC: ANALYSIS, "SPEC-R": RECEIPT}, {}, "SPEC-R", True),
		)
		for stored, certificates, new, merge in cases:
			with site(stored=stored, certificates=certificates):
				receipt.refuse_merge_into_another_type(spec(ANALYSIS), "before_rename", SPEC, new, merge)

	def test_the_frameworks_call_passes_old_new_and_merge_positionally(self):
		with open(os.path.join(FRAPPE, "model", "rename_doc.py"), encoding="utf-8") as f:
			source = f.read()
		self.assertIn('old_doc.run_method("before_rename", old, new, merge)', source)
		params = list(inspect.signature(receipt.refuse_merge_into_another_type).parameters)
		self.assertEqual(params[:5], ["doc", "method", "old", "new", "merge"])


class TestWhereItIsHooked(unittest.TestCase):
	def test_it_is_hooked_on_every_event_that_writes_the_specification(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		events = hooks.doc_events["TDS Product Specification"]
		for event in ("before_validate", "before_update_after_submit", "before_cancel"):
			self.assertIn("amb_w_tds.receipt.refuse_type_change_while_used", events[event], event)
		self.assertNotIn("amb_w_tds.receipt.refuse_type_change_while_used", events.get("validate", []))
		self.assertEqual(events["before_rename"], ["amb_w_tds.receipt.refuse_merge_into_another_type"])

	def test_the_framework_runs_before_validate_even_under_ignore_validate(self):
		from frappe.model.document import Document

		for action in ("save", "submit"):
			doc = mock.Mock()
			doc._action = action
			doc.flags.ignore_validate = True
			Document.run_before_save_methods(doc)
			self.assertEqual(
				[c for c in doc.mock_calls if c[0] == "run_method"], [mock.call.run_method("before_validate")]
			)
		for action, event in (
			("update_after_submit", "before_update_after_submit"),
			("cancel", "before_cancel"),
		):
			doc = mock.Mock()
			doc._action = action
			doc.flags.ignore_validate = False
			Document.run_before_save_methods(doc)
			self.assertEqual(
				[c for c in doc.mock_calls if c[0] == "run_method"], [mock.call.run_method(event)]
			)

	def test_set_value_saves_the_document(self):
		"""`frappe.client.set_value` runs the document's events (it is `doc.save()`, not a `db_set`)."""
		from frappe import client

		source = inspect.getsource(client.set_value)
		self.assertIn("doc.save()", source)
		self.assertNotIn("db_set", source)


class TestTheCertificateSide(unittest.TestCase):
	def test_a_certificates_specification_is_an_identity_field_and_judged_for_the_level(self):
		"""Why no rule is needed at the certificate's save: `linked_tds` is locked in Approved and a change before
		is filling (`IDENTITY_FIELDS`), and the level rule judges the new specification's type."""
		self.assertIn("linked_tds", rules.IDENTITY_FIELDS)
		self.assertIn("linked_tds", rules.LEVEL_JUDGED_FIELDS)


if __name__ == "__main__":
	unittest.main()
