"""TASKS-427 item B.1 (decisions 467 and 478), DB-free: who shares an approved customer certificate.

- The share (COA AMB: stored Approved at docstatus 0 -> docstatus 1, Certificate Shared) is refused to every user who
  is a filler of the certificate (its stored `filled_by`, or on its stored list "Filled By (all)"), on every path
  that submits it, and the refusal names the share, not the approval.
- The share asks nothing about the signature: a person who did not draw it shares; the signer is still asked at
  Quality's final approval.
- Nobody is exempt, the built-in Administrator included.
- How the stored list is read. TASKS-433 item C.8 (decision 498): the list is the table of filler rows; `approved`
  below names a certificate's fillers one id per line and stores them as its ROWS. The old text field is still
  read (`TestHowTheListIsRead`): one id per line, and every other separator, without regard to case. Two ids run
  together are no longer read as both, and a word that only contains a user's id names nobody (decision 498).

The stand-in site and the certificates are those of `test_identity_share_freeze_387` (the share as the form's
workflow action sends it and as a direct submit sends it). WHICH ROLES are offered the action is the workflow
fixture's business and is tested with it (`test_workflow_fixtures_427`)."""

import csv
import inspect
import os
import unittest
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2 as amb2
from amb_w_tds.tests.test_certificate_rules_b1 import filler_row, row, rows_from_text, stored
from amb_w_tds.tests.test_identity_share_freeze_387 import (
	APPROVER,
	FILLER,
	THIRD,
	approved_doc,
	as_sent,
	share,
	site387,
)

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SALES, DIRECTOR, QUALITY_MANAGER, INSPECTOR = "sales.e", "director.f", "quality.manager.g", "inspector.h"
REFUSED = "cannot be shared by you"
SAVE = ("before_validate", "validate")


def attempt(doc, user, users=(), steps=SAVE):
	"""One submit of `doc` by `user` on a site whose users are `users`. -> (the refusal or None, what was asked
	about users: nothing, since TASKS-433 item C.8; before, a word of the filler list that contained the user's id
	without being it was looked up)."""
	asked = []
	with site387(user=user) as fake:
		plain = fake.db.exists

		def exists(doctype, name=None):
			if doctype == "User":
				asked.append(name)
				return name in users
			return plain(doctype, name)

		fake.db.exists = exists
		try:
			with mock.patch.object(amb2, "refuse_taking_rows_of_approved", lambda d: None):
				for step in steps:
					getattr(doc, step)()
		except frappe.ValidationError as e:
			return str(e), asked
	return None, asked


def approved(fillers=None, filled_by=FILLER, **kw):
	"""A stored Approved COA AMB, filled by `filled_by`, signed by the approver, whose fillers are `fillers` (one
	id per line): they are its stored ROWS (TASKS-433 item C.8), and its old text field is empty unless `kw` says
	otherwise."""
	kw.setdefault("fillers_since_draft", None)
	return approved_doc(filled_by=filled_by, fillers=rows_from_text(fillers), **kw)


def by_the_form(before):
	"""The workflow's action (`apply_workflow`): the stored certificate, the state set, then `submit()`."""
	d = as_sent("COA AMB", before, state="Certificate Shared", docstatus=1)
	d.__dict__["_action"] = "submit"
	return d


class TestWhoShares(unittest.TestCase):
	def test_a_person_who_filled_nothing_shares(self):
		"""Sales, the Director, a Quality Manager who is not a filler: the rule reads no role, only the list."""
		for user in (SALES, DIRECTOR, QUALITY_MANAGER, THIRD):
			for make in (by_the_form, lambda before: share(before)):
				with self.subTest(user=user):
					refusal, asked = attempt(make(approved(fillers=f"{FILLER}\n{INSPECTOR}")), user)
					self.assertIsNone(refusal)
					self.assertEqual(
						asked, []
					)  # no word of the list contains this user's id: nothing is read

	def test_the_inspector_who_filled_it_is_refused(self):
		for make in (by_the_form, lambda before: share(before)):
			refusal, _asked = attempt(make(approved(fillers=f"{INSPECTOR}\n{FILLER}")), INSPECTOR)
			self.assertIn(f"COA AMB COA-1 {REFUSED}", refusal or "")
			self.assertIn("so your user is on its list of fillers", refusal)
			self.assertIn("A person who changed none of them shares it. Nothing was shared.", refusal)

	def test_the_last_filler_is_refused_also_when_the_list_is_empty(self):
		"""A certificate stored before the list existed carries only `filled_by`."""
		refusal, _asked = attempt(by_the_form(approved(fillers=None)), FILLER)
		self.assertIn(REFUSED, refusal or "")

	def test_a_quality_manager_who_filled_it_is_refused_like_anyone(self):
		refusal, _asked = attempt(
			by_the_form(approved(fillers=f"{QUALITY_MANAGER}\n{FILLER}")), QUALITY_MANAGER
		)
		self.assertIn(REFUSED, refusal or "")

	def test_the_refusal_names_the_share_not_the_approval(self):
		refusal, _asked = attempt(by_the_form(approved()), FILLER)
		self.assertNotIn("approved", refusal.replace("Approved", ""))
		self.assertNotIn("approve", refusal.lower().replace("approved", ""))
		self.assertNotIn("sign", refusal.lower())
		src = inspect.getsource(rules.refuse_share_by_filler)
		self.assertIn('title=_("Share refused")', src)

	def test_the_built_in_administrator_is_not_exempt(self):
		refusal, _asked = attempt(by_the_form(approved(fillers=f"Administrator\n{FILLER}")), "Administrator")
		self.assertIn(REFUSED, refusal or "")
		self.assertIsNone(attempt(by_the_form(approved(fillers=FILLER)), "Administrator")[0])
		for fn in (rules.refuse_share_by_filler, rules.is_filler_of, rules.filler_words):
			src = inspect.getsource(fn)
			for word in ("Administrator", "get_roles", "has_permission", "ignore_permissions", "flags"):
				self.assertNotIn(word, src, fn.__name__)


class TestTheShareAsksNoSigner(unittest.TestCase):
	def test_a_person_who_did_not_draw_the_signature_shares(self):
		before = approved(fillers=FILLER)
		self.assertEqual(before.signed_by, APPROVER)
		self.assertIsNone(attempt(by_the_form(before), SALES)[0])

	def test_a_certificate_with_no_recorded_signer_is_shared(self):
		"""Approved before the signer was recorded: the share does not ask who drew the signature."""
		self.assertIsNone(attempt(by_the_form(approved(fillers=FILLER, signed_by=None)), SALES)[0])

	def test_the_share_rule_reads_neither_signature_nor_signer(self):
		for fn in (rules.refuse_share_by_filler, rules.is_filler_of):
			src = inspect.getsource(fn)
			for word in ("SIGNER_FIELD", "SIGNATURE_FIELD", "signed_by", "autorizacion"):
				self.assertNotIn(word, src, fn.__name__)

	def test_the_final_approval_still_asks_the_signer(self):
		before = stored(
			"COA AMB", "Pending Supervisor", [row("r1", "5")], filled_by=FILLER, batch_reference=None
		)
		before.update(signed_by=THIRD)
		d = as_sent("COA AMB", before, state="Approved")
		refusal, _asked = attempt(d, APPROVER)
		self.assertIn("cannot be approved: its signature was not drawn by you", refusal or "")
		self.assertIn("SIGNER_FIELD", inspect.getsource(rules.refuse_unless_approvable))


class TestEveryPathToTheSharedState(unittest.TestCase):
	def test_it_is_refused_before_validate_so_also_when_validate_is_skipped(self):
		d = by_the_form(approved())
		d.validate = mock.Mock(side_effect=AssertionError("validate is not reached"))
		refusal, _asked = attempt(d, FILLER, steps=("before_validate",))
		self.assertIn(REFUSED, refusal or "")

	def test_what_the_caller_sends_for_the_two_fields_is_not_read(self):
		"""A direct submit that empties the list and names another filler: the STORED certificate is judged.
		TASKS-433 item C.8: "the list" is the rows (sent emptied, or with a row added) and the old text field."""
		d = share(
			approved(fillers=f"{INSPECTOR}\n{FILLER}"), fillers=[], fillers_since_draft=None, filled_by=THIRD
		)
		self.assertIn(REFUSED, attempt(d, INSPECTOR)[0] or "")
		before = approved(fillers=FILLER)
		d = share(
			before, fillers=[*before.fillers, filler_row(SALES)], fillers_since_draft=SALES, filled_by=SALES
		)
		self.assertIsNone(attempt(d, SALES)[0])  # and a sent list makes nobody a filler

	def test_who_shares_is_judged_before_what_is_shared(self):
		"""A filler who also changes a field gets the refusal of the share, not the comparison's."""
		d = share(approved(), custom_coa_footnote="another")
		refusal, _asked = attempt(d, FILLER)
		self.assertIn(REFUSED, refusal or "")
		self.assertNotIn("it is shared exactly as it was approved", refusal)
		self.assertIn("it is shared exactly as it was approved", attempt(d, SALES)[0] or "")

	def test_a_save_into_the_shared_state_without_a_submit_never_gets_there(self):
		"""The state field sent at docstatus 0 (a plain save, `set_value`): refused for everybody, as before."""
		for user in (SALES, FILLER):
			d = as_sent("COA AMB", approved(), state="Certificate Shared")
			self.assertIn(
				"cannot be saved as Certificate Shared without being submitted", attempt(d, user)[0] or ""
			)

	def test_a_submit_from_another_state_never_gets_there(self):
		for state in ("Draft", "Validated", "Pending Supervisor"):
			before = stored("COA AMB", state, [row("r1", "5")], filled_by=FILLER)
			d = as_sent("COA AMB", before, state="Certificate Shared", docstatus=1)
			self.assertIn("cannot be submitted", attempt(d, SALES)[0] or "")

	def test_the_rule_runs_inside_the_share_check_of_before_validate(self):
		self.assertIn("refuse_share_by_filler(doc)", inspect.getsource(rules.refuse_changes_at_share))
		self.assertIn("refuse_changes_at_share(doc)", inspect.getsource(rules.before_validate))

	def test_a_save_that_is_no_share_is_not_judged(self):
		with mock.patch.object(rules, "is_filler_of", side_effect=AssertionError("not asked")):
			draft = as_sent("COA AMB", stored("COA AMB", "Draft", [row("r1", "5")], filled_by=FILLER))
			self.assertIsNone(attempt(draft, FILLER)[0])
			shared = approved(workflow_state_1="Certificate Shared", docstatus=1)
			with site387(user=FILLER):
				rules.refuse_share_by_filler(as_sent("COA AMB", shared))  # already shared: no share
				other = stored("COA AMB2", "Approved", [row("r1", "5")], filled_by=FILLER)
				rules.refuse_share_by_filler(
					as_sent("COA AMB2", other, docstatus=1)
				)  # not a customer certificate


class TestHowTheListIsRead(unittest.TestCase):
	A, B, C = "user.a", "user.b", "user.c"

	def on_the_list(self, value, user, users=(), filled_by=None):
		with mock.patch.object(rules, "frappe", mock.Mock()) as fake:
			fake.db.exists = lambda doctype, name=None: doctype == "User" and name in users
			return rules.is_filler_of(frappe._dict(filled_by=filled_by, fillers_since_draft=value), user)

	def test_one_id_per_line(self):
		value = f"{self.A}\n{self.B}"
		self.assertTrue(self.on_the_list(value, self.A))
		self.assertTrue(self.on_the_list(value, self.B))
		self.assertFalse(self.on_the_list(value, self.C))

	def test_every_other_separator(self):
		for separator in ("\r\n", " ", "\t", ",", ", ", ";", " ; ", "|", "\n\n", " \n "):
			with self.subTest(separator=separator):
				value = separator.join((self.A, self.B, self.C))
				self.assertEqual(rules.filler_words(value), [self.A, self.B, self.C])
				for user in (self.A, self.B, self.C):
					self.assertTrue(self.on_the_list(f" {value} ", user))
				self.assertFalse(self.on_the_list(value, "user.d"))

	def test_the_case_of_an_id_does_not_hide_a_filler(self):
		# the word is a user of the site as written, so only the comparison without case finds the filler
		self.assertTrue(self.on_the_list(self.A.upper(), self.A, users=(self.A.upper(),)))
		self.assertTrue(self.on_the_list(self.A, f" {self.A.title()} "))
		self.assertTrue(self.on_the_list(None, self.A.upper(), filled_by=self.A))

	def test_two_ids_run_together_name_neither(self):
		"""TASKS-433 item C.8 (decision 498): the "ids run together" branch is gone. Before, a word that was no user
		of the site and contained the id put each of the two on the list; now such a word names nobody (the patch
		`t433_fillers_to_rows` splits what can be split, against the site's users, into one row per id)."""
		users = (self.A, self.B, self.C)
		for value in (self.A + self.B, self.A + self.B + self.C):
			with self.subTest(value=value):
				for user in users:
					self.assertFalse(self.on_the_list(value, user, users))
		value = f"{self.C}\n{self.A}{self.B}"
		self.assertTrue(self.on_the_list(value, self.C, users))  # the word that is an id still names its user
		self.assertFalse(self.on_the_list(value, self.A, users))
		self.assertFalse(self.on_the_list(value, self.B, users))

	def test_an_id_that_contains_another_users_id_is_that_user_only(self):
		long, short = "xuser.a", "user.a"
		self.assertFalse(self.on_the_list(long, short, users=(long, short)))
		self.assertTrue(self.on_the_list(long, long, users=(long, short)))
		# TASKS-433 item C.8 (decision 498; review of TASKS-427, finding 3): the old doubt is gone. Before, a word
		# that was no user of the site and contained the id refused that user; now it names nobody but itself.
		self.assertFalse(self.on_the_list(long, short, users=(short,)))

	def test_no_user_of_the_site_is_looked_up(self):
		with mock.patch.object(rules, "frappe", mock.Mock()) as fake:
			fake.db.exists.side_effect = AssertionError("not asked")
			fake.db.get_value.side_effect = AssertionError("not asked")
			for value in ("xuser.a", "user.auser.b", "user.a|user.b"):
				rules.is_filler_of(frappe._dict(filled_by=None, fillers_since_draft=value), "user.a")
		self.assertNotIn("exists", inspect.getsource(rules.is_filler_of))

	def test_nothing_is_read_from_the_site_when_no_word_contains_the_id(self):
		with mock.patch.object(rules, "frappe", mock.Mock()) as fake:
			fake.db.exists.side_effect = AssertionError("not asked")
			stored_doc = frappe._dict(filled_by=self.B, fillers_since_draft=f"{self.A}\n{self.B}")
			self.assertFalse(rules.is_filler_of(stored_doc, self.C))
			self.assertTrue(rules.is_filler_of(stored_doc, self.A))  # an exact word needs no read either
			self.assertTrue(rules.is_filler_of(stored_doc, self.B))

	def test_nobody_and_nothing(self):
		for user in (None, "", "  "):
			self.assertFalse(self.on_the_list(f"{self.A}\n\n", user, filled_by=self.A))
		self.assertFalse(self.on_the_list(None, self.A))
		self.assertFalse(self.on_the_list("", self.A))
		with mock.patch.object(rules, "frappe", mock.Mock()):
			self.assertFalse(rules.is_filler_of(None, self.A))


class TestTheTextsAreTranslated(unittest.TestCase):
	def test_the_refusal_and_its_title_have_their_spanish(self):
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf-8", newline="") as f:
			spanish = {r[0]: r[1] for r in csv.reader(f) if r}
		src = inspect.getsource(rules.refuse_share_by_filler)
		sentence = src.split('_(\n\t\t\t\t"')[1].split('"\n')[0]
		self.assertIn("cannot be shared by you", sentence)
		for text in (sentence, "Share refused"):
			self.assertIn(text, spanish, text)
			self.assertTrue(spanish[text].strip())
			self.assertEqual(sorted(set(_placeholders(text))), sorted(set(_placeholders(spanish[text]))))
		self.assertIn("compartir", spanish[sentence])


def _placeholders(text):
	return [text[i : i + 3] for i in range(len(text) - 2) if text[i] == "{" and text[i + 2] == "}"]


if __name__ == "__main__":
	unittest.main()
