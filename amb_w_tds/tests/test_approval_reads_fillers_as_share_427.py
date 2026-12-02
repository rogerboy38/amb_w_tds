"""Review of TASKS-427, finding 2, DB-free: the final approval reads the filler list as the share reads it.

Before, the approval asked `user in fillers_of(list)` (exact, the case as written, "|" no separator, two ids run
together read as one word) while the share asked `is_filler_of`. A stored list that refused the share to a filler
then let that same filler approve. Both now ask `certificate_rules.is_filler_of`; the approval keeps its own
refusal text.

TASKS-433 item C.8 (decision 498): the list is the table of filler rows now (tested in `test_filler_table_433`).
What this file calls "the stored list" is the OLD TEXT FIELD, which both rules still read, through the same one
reader: a word of it that is a user's id, in any case and behind any separator, names that user. Two ids run
together, and a word that only contains an id, name nobody any more (the ruling removed that branch and its doubt).

The certificates and the stand-in site are those of `test_quality_chain_390` and `test_who_shares_427`: one save as
the framework runs it before the write (`before_validate`, then `validate`), on a site whose users are named."""

import unittest

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds.tests.test_identity_share_freeze_387 import as_sent, site387
from amb_w_tds.tests.test_quality_chain_390 import in_review
from amb_w_tds.tests.test_who_shares_427 import REFUSED as SHARE_REFUSED
from amb_w_tds.tests.test_who_shares_427 import approved, attempt, by_the_form

BOTH = ("COA AMB", "COA AMB2")
A, B, C, GONE = "first.a", "second.b", "third.c", "gone.d"
USERS = (A, B, C)
IN_THE_LIST = (
	"you changed its results, customers list, lot, product or specification; "
	"a person who changed none of them must approve it."
)
LAST_FILLER = "you entered or changed its results last"
# stored old texts that name A otherwise than as a line of its own (B is the last filler in each)
NOT_ONE_PER_LINE = {
	"another case": f"{A.upper()}\n{B}",
	"a vertical bar between two ids": f"{A}|{B}",
	"a vertical bar and spaces": f"{B} | {A.title()}",
}
# TASKS-433 item C.8 (decision 498): these named A before (the "ids run together" branch); now they name nobody
RUN_TOGETHER = {
	"two ids run together": A + B,
	"run together, the other way": f"{B}{A}",
	"three run together, in the middle": f"{B}{A}{GONE}",
}


def approve(doctype, user, fillers, filled_by=B, users=USERS):
	"""`user` signs and approves a certificate in review whose stored OLD TEXT list is `fillers` (it has no filler
	rows). -> (the refusal or None, what was asked about users, the document)."""
	before = in_review(doctype, filled_by=filled_by, signed_by=user, **{rules.FILLERS_FIELD: fillers})
	d = as_sent(doctype, before, state="Approved")
	refusal, asked = attempt(d, user, users=users)
	return refusal, asked, d


class TestAStoredListThatIsNotOnePerLine(unittest.TestCase):
	def test_a_filler_named_in_it_cannot_approve(self):
		for doctype in BOTH:
			for how, fillers in NOT_ONE_PER_LINE.items():
				with self.subTest(doctype=doctype, how=how):
					refusal, _asked, _d = approve(doctype, A, fillers)
					self.assertIn(IN_THE_LIST, refusal or "")
					self.assertNotIn(LAST_FILLER, refusal)

	def test_ids_run_together_name_nobody_any_more(self):
		"""Decision 498: before, A was refused by each of these values; the branch that read them is gone."""
		for doctype in BOTH:
			for how, fillers in RUN_TOGETHER.items():
				with self.subTest(doctype=doctype, how=how):
					refusal, asked, d = approve(doctype, A, fillers)
					self.assertEqual((refusal, asked, d.approved_by), (None, [], A))

	def test_a_person_who_filled_nothing_still_approves(self):
		for doctype in BOTH:
			for how, fillers in {**NOT_ONE_PER_LINE, **RUN_TOGETHER}.items():
				with self.subTest(doctype=doctype, how=how):
					refusal, asked, d = approve(doctype, C, fillers)
					self.assertIsNone(refusal)
					self.assertEqual(d.approved_by, C)
					self.assertEqual(
						asked, []
					)  # no word of the list contains this user's id: nothing is read

	def test_the_same_value_refuses_the_share_and_the_approval_to_the_same_user(self):
		"""The meeting point: for every stored value and every user, the two rules give one answer."""
		values = [*NOT_ONE_PER_LINE.values(), *RUN_TOGETHER.values()]
		values += [f"{A}\n{B}", B, f"x{A}", f"{GONE}\n{B}", None]
		for fillers in values:
			for user in (A, C):
				with self.subTest(fillers=fillers, user=user):
					shared, _asked = attempt(
						by_the_form(approved(filled_by=B, fillers_since_draft=fillers)), user, USERS
					)
					refused, _asked, _d = approve("COA AMB", user, fillers)
					self.assertEqual(SHARE_REFUSED in (shared or ""), IN_THE_LIST in (refused or ""))
					self.assertEqual(shared is None, refused is None)

	def test_the_refusal_is_the_approvals_own_text(self):
		refusal, _asked, _d = approve("COA AMB", A, f"{A}|{B}")
		self.assertIn("COA AMB COA-1 cannot be approved: " + IN_THE_LIST, refusal)
		self.assertNotIn("shared", refusal)

	def test_the_last_filler_in_another_case_cannot_approve(self):
		for doctype in BOTH:
			refusal, _asked, _d = approve(doctype, A, None, filled_by=A.upper())
			self.assertIn(IN_THE_LIST, refusal or "")

	def test_the_rule_reads_the_last_filler_as_the_share_does_also_without_a_list(self):
		"""A save always puts the last filler on the list first (`set_filled_by`), so the test above is answered by
		the list. Here the rule is asked by itself, on a document whose list is empty: `filled_by` in another case
		is still the approver."""
		for doctype in BOTH:
			before = in_review(doctype, filled_by=A.upper(), fillers=None, signed_by=A, overall_result="Pass")
			d = as_sent(doctype, before, state="Approved")
			with site387(user=A), self.assertRaises(frappe.ValidationError) as refused:
				rules.refuse_unless_approvable(d)
			self.assertIn(IN_THE_LIST, str(refused.exception))


class TestWhatDidNotChange(unittest.TestCase):
	def test_one_id_per_line_reads_as_before(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				self.assertIn(IN_THE_LIST, approve(doctype, A, f"{A}\n{B}")[0] or "")
				self.assertIn(LAST_FILLER, approve(doctype, B, f"{A}\n{B}")[0] or "")
				refusal, asked, _d = approve(doctype, C, f"{A}\n{B}")
				self.assertEqual((refusal, asked), (None, []))

	def test_a_user_whose_id_is_inside_another_users_id_approves(self):
		"""A word of the list that is a user's own id is that user only."""
		long = f"x{A}"
		for doctype in BOTH:
			refusal, asked, _d = approve(doctype, A, f"{long}\n{B}", users=(*USERS, long))
			self.assertEqual(
				(refusal, asked), (None, [])
			)  # TASKS-433 item C.8: no user is looked up any more
			self.assertIn(IN_THE_LIST, approve(doctype, long, f"{long}\n{B}", users=(*USERS, long))[0] or "")

	def test_a_word_that_only_contains_the_approvers_id_names_nobody(self):
		"""TASKS-433 item C.8 (decision 498; review of TASKS-427, finding 3). Before: "the doubt goes against the
		approval as against the share", a word that was no user of the site and contained the approver's id refused
		the approval. Now such a word is not that user: the approval passes, and no user is looked up."""
		refusal, asked, d = approve("COA AMB", A, f"x{A}\n{B}")
		self.assertEqual((refusal, asked, d.approved_by), (None, [], A))

	def test_the_old_text_has_one_reader_and_no_writer(self):
		"""Before: the writers (`fillers_of`, `with_filler`) read the text line by line while the question "is this
		user a filler" had its own reader. Now nothing writes the text, and that one reader is all that reads it."""
		self.assertFalse(hasattr(rules, "fillers_of"))
		self.assertFalse(hasattr(rules, "with_filler"))
		stored = frappe._dict(filled_by=None, fillers_since_draft=f"{A}|{B}")
		self.assertTrue(rules.is_filler_of(stored, B))
		self.assertEqual(rules.filler_words(f"{A}|{B}"), [A, B])


if __name__ == "__main__":
	unittest.main()
