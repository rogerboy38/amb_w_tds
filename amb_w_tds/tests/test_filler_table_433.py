"""TASKS-433 item C.8 (decision 498), DB-free: the list of fillers is a child table of users, and the rule stays per
person.

- One row per user (`user`, `role`, `filled_on`), written at that user's FIRST fill; a later fill adds no row and
  changes none.
- `role` is every role the user holds at that moment of those the certificate's workflow names, in the order of
  its transition rows, joined by ", " (TASKS-437 item D.2, decision 515; the first one only until 13.12.36: see
  `test_filler_roles_all_437`); empty when none. It is a record: no rule reads it, and it exempts nobody.
- A user who is the `user` of a row, or `filled_by`, or a word of the old text list, may not approve and may not
  share, whatever roles they hold. The match is on the id, without regard to case.
- The table cannot be written by a caller: the rows judged and stored are the STORED rows plus the server's own
  addition in this save, on every path.
- The old text field is never written again; it is still read.
- An amendment starts from its original's rows; a Duplicate starts empty.
- The share and the Reject of an Approved certificate write no row.

A save is run as the framework runs it before the write (`before_validate`, then `validate`), on documents built
without a database, as in `test_quality_chain_390`."""

import inspect
import json
import os
import unittest
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds import filler_role
from amb_w_tds.amb_w_tds.doctype.coa_amb import coa_amb as amb
from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2 as amb2
from amb_w_tds.tests.test_amend_keeps_fillers_and_variant_sales_397 import amendment, insert
from amb_w_tds.tests.test_certificate_rules_b1 import (
	NOW,
	cert,
	filler_row,
	filler_rows_of,
	row,
	site,
	users_of,
)
from amb_w_tds.tests.test_identity_share_freeze_387 import WORKFLOW_OF, as_sent, run, share, site387
from amb_w_tds.tests.test_quality_chain_390 import after, in_review
from amb_w_tds.tests.test_who_shares_427 import REFUSED as SHARE_REFUSED
from amb_w_tds.tests.test_who_shares_427 import approved, attempt, by_the_form

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BOTH = ("COA AMB", "COA AMB2")
A, B, C, D = "first.a", "second.b", "third.c", "fourth.d"
TABLE, TEXT = rules.FILLERS_TABLE, rules.FILLERS_FIELD
IN_THE_LIST = (
	"you changed its results, customers list, lot, product or specification; "
	"a person who changed none of them must approve it."
)
LAST_FILLER = "you entered or changed its results last"
EARLIER = "2026-11-20 08:30:00"


def changed(stored_now, result="7"):
	rows = [frappe._dict(r) for r in stored_now.coa_quality_test_parameter]
	rows[0].result = result
	return rows


def fill(doctype, stored_now, user, role=None, result="7", **values):
	"""A save by `user` that changes a result (so that user fills). -> (the document sent, what is stored after)."""
	d = as_sent(doctype, stored_now, coa_quality_test_parameter=changed(stored_now, result), **values)
	with mock.patch.object(filler_role, "held_now", lambda doctype: role):
		refusal = run(d, user=user)
	if refusal:
		raise AssertionError(refusal)
	return d, after(d, stored_now)


def row_of(source, user):
	return next(r for r in rules.filler_rows(source) if r.get("user") == user)


def workflow_site(roles_held, doctype="COA AMB", active=True):
	"""A site that has the shipped workflow of `doctype` (from the fixture) and a session user holding
	`roles_held`. -> the stand-in for `filler_role.frappe`."""
	with open(os.path.join(PKG, "fixtures", "workflow.json"), encoding="utf8") as f:
		workflows = {w["name"]: w for w in json.load(f)}
	fake = mock.Mock()
	fake.db.get_value.side_effect = lambda dt, filters, field: (
		WORKFLOW_OF[filters["document_type"]]
		if (dt, field, filters.get("is_active"), active) == ("Workflow", "name", 1, True)
		else None
	)
	fake.get_cached_doc.side_effect = lambda dt, name: frappe._dict(
		transitions=[frappe._dict(t) for t in workflows[name]["transitions"]]
	)
	fake.get_roles.side_effect = lambda *a: list(roles_held)
	# TASKS-437 item D.2: the column's length, as the shipped DocType gives it (no `length`: Frappe's default)
	with open(
		os.path.join(PKG, "amb_w_tds", "doctype", "coa_filler", "coa_filler.json"), encoding="utf8"
	) as f:
		fields = {d["fieldname"]: frappe._dict(d) for d in json.load(f)["fields"]}
	fake.get_meta.side_effect = lambda dt: frappe._dict(get_field=fields.get) if dt == "COA Filler" else None
	fake.db.VARCHAR_LEN = 140
	return fake


class TestOneRowPerUserAtTheFirstFill(unittest.TestCase):
	def test_the_first_fill_writes_one_row_with_the_user_the_role_and_the_time(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				s = in_review(doctype, filled_by=None)
				s[rules.STATE_FIELD[doctype]] = "Draft"
				d, s = fill(doctype, s, A, role="Quality User")
				self.assertEqual(
					[(r.get("user"), r.get("role"), r.get("filled_on"), r.get("name")) for r in d.fillers],
					[(A, "Quality User", NOW, None)],  # no name: a new row, inserted by this save
				)
				self.assertEqual(d.filled_by, A)

	def test_a_later_fill_by_the_same_user_adds_no_row_and_changes_none(self):
		"""Later, under another role and at another time: the row is the one of the first fill."""
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				s = in_review(doctype, filled_by=A)
				s[rules.STATE_FIELD[doctype]] = "Draft"
				s[TABLE] = [filler_row(A, "Quality User", EARLIER, name="filler-1", idx=1)]
				d, s = fill(doctype, s, A, role="Quality Manager")
				self.assertEqual(
					[(r.user, r.role, r.filled_on, r.name) for r in d.fillers],
					[(A, "Quality User", EARLIER, "filler-1")],
				)
				d, s = fill(doctype, s, A, role=None, result="8")
				self.assertEqual((len(d.fillers), d.filled_by), (1, A))
				self.assertEqual((d.fillers[0].role, d.fillers[0].filled_on), ("Quality User", EARLIER))

	def test_another_users_first_fill_adds_a_row_after_the_stored_ones(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				s = in_review(doctype, filled_by=A)
				s[rules.STATE_FIELD[doctype]] = "Draft"
				s[TABLE] = [filler_row(A, "Quality User", EARLIER, name="filler-1", idx=1)]
				d, s = fill(doctype, s, B, role="Quality Manager")
				self.assertEqual(
					[(r.user, r.role, r.filled_on) for r in d.fillers],
					[(A, "Quality User", EARLIER), (B, "Quality Manager", NOW)],
				)
				self.assertEqual(d.filled_by, B)
				d, s = fill(
					doctype, s, A, role="Sales Manager", result="8"
				)  # A again: two rows, A's unchanged
				self.assertEqual(
					[(r.user, r.role, r.filled_on) for r in d.fillers],
					[(A, "Quality User", EARLIER), (B, "Quality Manager", NOW)],
				)
				self.assertEqual(d.filled_by, A)

	def test_a_user_is_one_user_in_any_case(self):
		"""The database compares a user's id without regard to case: no second row for the same user."""
		s = in_review("COA AMB", filled_by=A.title())
		s.workflow_state_1 = "Draft"
		s[TABLE] = filler_rows_of(A.title())
		d, _s = fill("COA AMB", s, A)
		self.assertEqual(users_of(d), [A.title()])

	def test_the_stored_last_filler_gets_a_row_when_another_user_replaces_them(self):
		"""TASKS-391 review, finding 1, kept: a certificate that carries only `filled_by` (stored before any list).
		Its role and time were not recorded and stay empty."""
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				s = in_review(doctype, filled_by=A)
				s[rules.STATE_FIELD[doctype]] = "Draft"
				d, _s = fill(doctype, s, B, role="Quality User")
				self.assertEqual(
					[(r.get("user"), r.get("role"), r.get("filled_on")) for r in d.fillers],
					[(A, None, None), (B, "Quality User", NOW)],
				)

	def test_a_save_that_fills_nothing_writes_no_row(self):
		"""Also when the stored last filler has no row: nobody is replaced, so nothing is added."""
		for doctype in BOTH:
			for state in ("Draft", "Pending Supervisor"):
				with self.subTest(doctype=doctype, state=state):
					s = in_review(doctype, filled_by=A)
					s[rules.STATE_FIELD[doctype]] = "Draft"
					d = as_sent(doctype, s, state=state)
					self.assertIsNone(run(d, user=B))
					self.assertEqual((d.fillers, d.filled_by), ([], A))

	def test_a_new_certificate_with_results_names_its_maker(self):
		for doctype in BOTH:
			d = cert(doctype, new=True)
			with mock.patch.object(filler_role, "held_now", lambda doctype: "Quality User"):
				self.assertIsNone(run(d, user=A))
			self.assertEqual(
				[(r.user, r.role, r.filled_on) for r in d.fillers], [(A, "Quality User", NOW)], doctype
			)
			empty = cert(doctype, new=True, rows=[])
			self.assertIsNone(run(empty, user=A))
			self.assertEqual((empty.fillers, empty.filled_by), ([], None), doctype)


class TestTheRoleOfARow(unittest.TestCase):
	def test_the_workflows_roles_in_the_order_of_its_transition_rows(self):
		expected = {
			"COA AMB": ["Quality User", "Quality Manager", "Sales Manager", "Marketing Manager"],
			"COA AMB2": ["Quality User", "Quality Manager"],
		}
		for doctype, roles in expected.items():
			with mock.patch.object(filler_role, "frappe", workflow_site([], doctype)) as fake:
				self.assertEqual(filler_role.workflow_role_names(doctype), roles)
			fake.db.get_value.assert_called_once_with(
				"Workflow", {"document_type": doctype, "is_active": 1}, "name"
			)

	def test_every_one_of_them_that_the_user_holds_in_the_workflows_order(self):
		"""TASKS-437 item D.2 (decision 515): every one, no longer the first only."""
		for held, role in (
			(["Quality Manager", "Quality User", "System Manager"], "Quality User, Quality Manager"),
			(["System Manager", "Sales Manager", "Quality Manager"], "Quality Manager, Sales Manager"),
			(["Marketing Manager", "Sales Manager"], "Sales Manager, Marketing Manager"),
			(["Marketing Manager", "All", "Desk User"], "Marketing Manager"),
		):
			with mock.patch.object(filler_role, "frappe", workflow_site(held)):
				self.assertEqual(filler_role.held_now("COA AMB"), role, held)

	def test_empty_when_the_user_holds_none_of_them(self):
		for held in ([], ["System Manager", "All"], ["Quality Inspector"]):
			with mock.patch.object(filler_role, "frappe", workflow_site(held)):
				self.assertIsNone(filler_role.held_now("COA AMB"), held)
		# the internal certificate's workflow does not name the Sales roles
		with mock.patch.object(filler_role, "frappe", workflow_site(["Sales Manager"], "COA AMB2")):
			self.assertIsNone(filler_role.held_now("COA AMB2"))

	def test_empty_without_an_active_workflow_and_no_role_is_read_then(self):
		with mock.patch.object(filler_role, "frappe", workflow_site(["Quality User"], active=False)) as fake:
			self.assertEqual(filler_role.workflow_role_names("COA AMB"), [])
			self.assertIsNone(filler_role.held_now("COA AMB"))
		fake.get_roles.assert_not_called()
		fake.get_cached_doc.assert_not_called()

	def test_it_is_the_session_users_roles_now(self):
		with mock.patch.object(filler_role, "frappe", workflow_site(["Quality User"])) as fake:
			filler_role.held_now("COA AMB")
		fake.get_roles.assert_called_once_with()

	def test_the_role_is_text_not_a_link(self):
		with open(
			os.path.join(PKG, "amb_w_tds", "doctype", "coa_filler", "coa_filler.json"), encoding="utf8"
		) as f:
			role = {d["fieldname"]: d for d in json.load(f)["fields"]}["role"]
		self.assertEqual((role["fieldtype"], role.get("options")), ("Data", None))

	def test_no_rule_reads_a_role(self):
		"""The rule is per person: neither the roles the user holds now nor the role a row records are read."""
		src = inspect.getsource(rules)
		self.assertNotIn("get_roles", src)
		for fn in (rules.is_filler_of, rules._listed, rules._same_user, rules.refuse_share_by_filler):
			self.assertNotIn("role", inspect.getsource(fn).split('"""')[-1], fn.__name__)
		self.assertEqual(src.count("filler_role.held_now("), 2)  # the two places that WRITE a new row


class TestTheRuleIsPerPerson(unittest.TestCase):
	def test_a_user_of_a_row_cannot_approve_whatever_role_the_row_or_the_user_holds(self):
		for doctype in BOTH:
			for role in (None, "Quality User", "Quality Manager", "System Manager"):
				with self.subTest(doctype=doctype, role=role):
					s = in_review(doctype, filled_by=B, signed_by=A)
					s[TABLE] = [filler_row(A, role, EARLIER, name="f1"), filler_row(B, None, None, name="f2")]
					with mock.patch.object(filler_role, "held_now", lambda doctype: "Quality Manager"):
						refusal = run(as_sent(doctype, s, state="Approved"), user=A)
					self.assertIn(IN_THE_LIST, refusal or "")
					self.assertNotIn(LAST_FILLER, refusal)

	def test_a_user_of_a_row_cannot_share(self):
		for user in (A, "Administrator"):
			before = approved(fillers=f"{user}\n{B}", filled_by=B)
			self.assertIn(SHARE_REFUSED, attempt(by_the_form(before), user)[0] or "", user)
		self.assertIsNone(attempt(by_the_form(approved(fillers=f"{A}\n{B}", filled_by=B)), C)[0])

	def test_the_last_filler_cannot_approve_or_share_without_a_row(self):
		for doctype in BOTH:
			s = in_review(doctype, filled_by=A, signed_by=A)
			self.assertIn(LAST_FILLER, run(as_sent(doctype, s, state="Approved"), user=A) or "", doctype)
		self.assertIn(SHARE_REFUSED, attempt(by_the_form(approved(filled_by=A)), A)[0] or "")

	def test_the_id_is_compared_without_regard_to_case(self):
		for stored_id, user in ((A.upper(), A), (A, A.title()), (f" {A} ", A)):
			with self.subTest(stored=stored_id, user=user):
				doc = frappe._dict({TABLE: [filler_row(stored_id)]})
				self.assertTrue(rules.is_filler_of(doc, user))
				self.assertTrue(rules.is_filler_of(frappe._dict(filled_by=stored_id), user))
				self.assertTrue(rules.is_filler_of(frappe._dict({TEXT: f"{B}\n{stored_id}"}), user))
		s = in_review("COA AMB", filled_by=B, signed_by=A)
		s[TABLE] = filler_rows_of(A.upper(), B)
		self.assertIn(IN_THE_LIST, run(as_sent("COA AMB", s, state="Approved"), user=A) or "")

	def test_a_row_holds_one_id_and_nothing_is_read_into_it(self):
		"""No "two ids run together", no id found inside another, no separator inside a row's user."""
		for stored_id in (A + B, f"x{A}", f"{A}x", f"{A} {B}", f"{A}\n{B}", f"{A},{B}"):
			with self.subTest(stored=stored_id):
				doc = frappe._dict({TABLE: [filler_row(stored_id)]})
				self.assertFalse(rules.is_filler_of(doc, A))
				self.assertTrue(rules.is_filler_of(doc, stored_id))

	def test_the_rows_user_is_compared_never_a_name_shown_with_it(self):
		doc = frappe._dict({TABLE: [filler_row(B, full_name=A, owner=A, modified_by=A, role=A, name=A)]})
		self.assertFalse(rules.is_filler_of(doc, A))
		self.assertTrue(rules.is_filler_of(doc, B))
		self.assertEqual(
			inspect.getsource(rules._listed).split('"""')[-1].strip(),
			'return any(_same_user(row.get("user"), user) for row in rows or [])',
		)

	def test_nobody_and_nothing(self):
		doc = frappe._dict({TABLE: [filler_row(A), filler_row(None), filler_row("")], "filled_by": None})
		for user in (None, "", "  "):
			self.assertFalse(rules.is_filler_of(doc, user))
		self.assertFalse(rules.is_filler_of(None, A))
		self.assertFalse(rules.is_filler_of(frappe._dict(), A))
		self.assertFalse(rules.is_filler_of(frappe._dict({TABLE: None, TEXT: None}), A))

	def test_one_reader_serves_the_approval_and_the_share(self):
		self.assertIn(
			"is_filler_of(doc, frappe.session.user)", inspect.getsource(rules.refuse_unless_approvable)
		)
		self.assertIn(
			"is_filler_of(_before(doc), frappe.session.user)", inspect.getsource(rules.refuse_share_by_filler)
		)


def tampered(stored_now, how):
	"""The filler rows a caller sends in place of the stored ones."""
	rows = [frappe._dict(r) for r in stored_now[TABLE]]
	if how == "every row removed":
		return []
	if how == "my row removed":
		return [r for r in rows if r.user != A]
	if how == "my row altered to another user":
		for r in rows:
			if r.user == A:
				r.user = D
		return rows
	if how == "my row renamed to a new row of another user":
		return [filler_row(D), *[r for r in rows if r.user != A]]
	if how == "a foreign row added":
		return [*rows, filler_row(D, "Quality Manager", EARLIER)]
	if how == "a row of another certificate named":
		return [*rows, filler_row(D, name="filler-of-another-certificate", parent="COA-9")]
	if how == "the rows in another order":
		return list(reversed(rows))
	if how == "role and time altered":
		for r in rows:
			r.update(role="System Manager", filled_on="2001-01-01 00:00:00")
		return rows
	if how == "the table sent as nothing":
		return None
	raise AssertionError(how)


HOW = (
	"every row removed",
	"my row removed",
	"my row altered to another user",
	"my row renamed to a new row of another user",
	"a foreign row added",
	"a row of another certificate named",
	"the rows in another order",
	"role and time altered",
	"the table sent as nothing",
)


def stored_with_rows(doctype, state="Pending Supervisor", **kw):
	"""A stored certificate filled by A then B (B last), signed by A, with their two rows."""
	s = in_review(doctype, filled_by=B, signed_by=A, **kw)
	s[rules.STATE_FIELD[doctype]] = state
	s[TABLE] = [
		filler_row(A, "Quality User", EARLIER, name="filler-1", idx=1),
		filler_row(B, "Quality Manager", EARLIER, name="filler-2", idx=2),
	]
	return s


def as_stored(rows):
	return [(r.get("name"), r.get("user"), r.get("role"), r.get("filled_on")) for r in rows]


STORED_ROWS = [
	("filler-1", A, "Quality User", EARLIER),
	("filler-2", B, "Quality Manager", EARLIER),
]


class TestTheTableCannotBeWrittenByACaller(unittest.TestCase):
	def test_a_save_writes_the_stored_rows_whatever_the_caller_sent(self):
		"""A plain save and `set_value` (the stored document with a value set, then saved)."""
		for doctype in BOTH:
			for how in HOW:
				with self.subTest(doctype=doctype, how=how):
					s = stored_with_rows(doctype, "Draft")
					d = as_sent(doctype, s, **{TABLE: tampered(s, how), TEXT: f"{C}\n{D}"})
					self.assertIsNone(run(d, user=C))
					self.assertEqual(as_stored(d.fillers), STORED_ROWS)
					self.assertIsNone(d.__dict__[TEXT])  # the stored text (none), not what was sent

	def test_a_save_that_fills_writes_the_stored_rows_and_the_servers_own(self):
		for doctype in BOTH:
			for how in HOW:
				with self.subTest(doctype=doctype, how=how):
					s = stored_with_rows(doctype, "Draft")
					d = as_sent(
						doctype, s, coa_quality_test_parameter=changed(s), **{TABLE: tampered(s, how)}
					)
					self.assertIsNone(run(d, user=C))
					self.assertEqual(as_stored(d.fillers), [*STORED_ROWS, (None, C, None, NOW)])

	def test_the_workflow_action_that_approves_judges_the_stored_rows(self):
		"""A filler sends the approval with their own row removed or altered: refused all the same."""
		for doctype in BOTH:
			for how in HOW:
				with self.subTest(doctype=doctype, how=how):
					s = stored_with_rows(doctype)
					d = as_sent(doctype, s, state="Approved", **{TABLE: tampered(s, how)})
					self.assertIn(IN_THE_LIST, run(d, user=A) or "")

	def test_a_row_sent_by_the_caller_makes_nobody_a_filler(self):
		"""D is named in a row the caller added: D approves, and the row is not stored."""
		for doctype in BOTH:
			s = stored_with_rows(doctype)
			s.signed_by = D
			d = as_sent(doctype, s, state="Approved", **{TABLE: tampered(s, "a foreign row added")})
			self.assertIsNone(run(d, user=D), doctype)
			self.assertEqual(as_stored(d.fillers), STORED_ROWS)

	def test_the_share_judges_the_stored_rows_and_writes_them_back(self):
		"""The submit of a COA AMB, as the form's action and as a direct submit that carries the rows."""
		for how in HOW:
			with self.subTest(how=how):
				before = approved(filled_by=B)
				before[TABLE] = stored_with_rows("COA AMB")[TABLE]
				d = share(before, **{TABLE: tampered(before, how)})
				self.assertIn(SHARE_REFUSED, attempt(d, A)[0] or "")
				d = share(before, **{TABLE: tampered(before, how)})
				self.assertIsNone(
					attempt(d, C)[0]
				)  # not "this save changes table fillers": they were put back
				self.assertEqual(as_stored(d.fillers), STORED_ROWS)

	def test_under_ignore_validate_the_stored_rows_are_written(self):
		"""`before_validate` runs also when the caller skips `validate`; nothing else of a save does."""
		for doctype in BOTH:
			for how in HOW:
				with self.subTest(doctype=doctype, how=how):
					s = stored_with_rows(doctype, "Draft")
					d = as_sent(doctype, s, **{TABLE: tampered(s, how), TEXT: C})
					d.validate = mock.Mock(side_effect=AssertionError("validate is skipped"))
					with (
						site387(user=C),
						mock.patch.object(amb2, "refuse_taking_rows_of_approved", lambda d: None),
					):
						d.before_validate()
					self.assertEqual(as_stored(d.fillers), STORED_ROWS)
					self.assertIsNone(d.__dict__[TEXT])

	def test_an_insert_starts_with_no_row_whatever_it_carries(self):
		"""A Duplicate (the server's copy carries the rows), or an insert over the API that names rows."""
		for doctype in BOTH:
			for rows in (
				[filler_row(A), filler_row(B)],
				[filler_row(A, name="filler-of-another-certificate", parent="COA-9")],
			):
				with self.subTest(doctype=doctype, rows=rows):
					d = cert(doctype, new=True, rows=[], **{TABLE: rows, TEXT: f"{A}\n{B}"})
					self.assertIsNone(run(d, user=C))
					self.assertEqual((d.fillers, d.__dict__[TEXT], d.filled_by), ([], None, None))
					d = cert(doctype, new=True, **{TABLE: rows, TEXT: f"{A}\n{B}"})
					self.assertIsNone(run(d, user=C))
					self.assertEqual(as_stored(d.fillers), [(None, C, None, NOW)])
					# and under `ignore_validate`
					d = cert(doctype, new=True, **{TABLE: rows, TEXT: f"{A}\n{B}"})
					with (
						site387(user=C),
						mock.patch.object(amb2, "refuse_taking_rows_of_approved", lambda d: None),
					):
						d.before_validate()
					self.assertEqual((d.fillers, d.__dict__[TEXT]), ([], None))

	def test_the_cancel_writes_the_stored_rows(self):
		"""A cancel runs no `before_validate`, and the framework writes the rows it carries: `before_cancel` puts
		the stored ones back (an amendment starts from the cancelled certificate's stored rows)."""
		for how in HOW:
			with self.subTest(how=how):
				before = approved(filled_by=B, workflow_state_1="Certificate Shared", docstatus=1)
				before[TABLE] = stored_with_rows("COA AMB")[TABLE]
				d = as_sent("COA AMB", before, docstatus=2, **{TABLE: tampered(before, how), TEXT: C})
				with site387(user=C):
					rules.keep_stored_fillers(d)
				self.assertEqual(as_stored(d.fillers), STORED_ROWS)
				self.assertIsNone(d.__dict__[TEXT])
		for cls in (amb.COAAMB, amb2.COAAMB2):
			body = inspect.getsource(cls.before_cancel).split('"""')[-1]
			self.assertIn("certificate_rules.keep_stored_fillers(self)", body, cls.__name__)

	def test_a_save_of_a_submitted_certificate_writes_the_stored_rows(self):
		"""It runs no `before_validate`. The framework's own check there passes a row of ANOTHER certificate named
		with that row's own values (it compares the number of rows, and each row with the stored row of its name),
		and the write would move that row here: the stored rows are put back before, by both certificates."""
		for doctype, cls in (("COA AMB", amb.COAAMB), ("COA AMB2", amb2.COAAMB2)):
			with self.subTest(doctype=doctype):
				self.assertIs(cls.before_update_after_submit, amb2.ApprovedLock.before_update_after_submit)
				before = stored_with_rows(doctype, "Certificate Shared")
				before.docstatus = 1
				stolen = filler_row(D, "Quality User", EARLIER, name="filler-of-another-certificate", idx=1)
				d = as_sent(doctype, before, **{TABLE: [stolen, frappe._dict(before[TABLE][1])]})
				with site387(user=C):
					d.before_update_after_submit()
				self.assertEqual(as_stored(d.fillers), STORED_ROWS)

	def test_the_stored_rows_are_put_back_before_any_rule_reads_them(self):
		body = [
			line.strip() for line in inspect.getsource(rules.before_validate).split('"""')[-1].splitlines()
		]
		body = [line for line in body if line and not line.startswith("#")]
		self.assertEqual(
			body[:2],
			[
				"start_amendment(doc)  # TASKS-422 item A: before every other rule reads the state or the signature",
				"keep_stored_fillers(doc)",
			],
		)
		for cls in (amb.COAAMB, amb2.COAAMB2):
			self.assertIn("certificate_rules.before_validate(self)", inspect.getsource(cls.before_validate))
		# and `validate` starts again from the stored rows before it adds the server's own
		source = inspect.getsource(rules.set_filled_by).split('"""')[-1]
		self.assertIn("rows = keep_stored_fillers(doc)", source)
		self.assertLess(source.index("keep_stored_fillers(doc)"), source.index("_put_filler_rows(doc, rows)"))

	def test_a_row_changed_between_before_validate_and_validate_is_put_back_too(self):
		for doctype in BOTH:
			s = stored_with_rows(doctype)
			d = as_sent(doctype, s, state="Approved")
			with site387(user=A), mock.patch.object(amb2, "refuse_taking_rows_of_approved", lambda d: None):
				d.before_validate()
				d.__dict__[TABLE] = []
				with self.assertRaises(frappe.ValidationError) as refused:
					d.validate()
			self.assertIn(IN_THE_LIST, str(refused.exception), doctype)

	def test_a_stored_certificate_without_a_loaded_stored_document_reads_its_rows_and_text(self):
		"""The event run outside a save (the framework loads the stored document only in a save): the stored rows
		and the stored text are read from the database; a stored certificate never ends with fewer rows than it
		has, and a stored AMENDMENT is not started again from its original's rows."""
		stored_rows = [
			filler_row(A, "Quality User", EARLIER, name="filler-1", idx=1),
			filler_row(B, "Quality Manager", EARLIER, name="filler-2", idx=2),
		]
		for doctype in BOTH:
			for amended_from in (None, "COA-0"):
				with self.subTest(doctype=doctype, amended_from=amended_from):
					d = cert(doctype, amended_from=amended_from, **{TABLE: [], TEXT: C})
					d._doc_before_save = None
					with site(user=C, stored_filler_rows={(doctype, "COA-1"): stored_rows}) as fake:
						fake.db.get_value = mock.Mock(return_value=f"{A} {B}")
						rows = rules.keep_stored_fillers(d)
					self.assertEqual(as_stored(d.fillers), STORED_ROWS)
					self.assertEqual(as_stored(rows), STORED_ROWS)
					self.assertEqual(d.__dict__[TEXT], f"{A} {B}")
					fake.db.get_value.assert_called_once_with(doctype, "COA-1", TEXT)

	def test_the_frameworks_document_gets_the_rows_through_its_own_set(self):
		"""On a site the document knows its table: the rows go in by `set`, which builds the row documents; a row
		with a name is written back under that name, one without is inserted."""
		doc = mock.Mock(doctype="COA AMB")
		doc.get_doc_before_save.return_value = frappe._dict(
			{TABLE: [mock.Mock(as_dict=lambda: {"name": "filler-1", "user": A, "idx": 1})], TEXT: "kept"}
		)
		doc.is_new.return_value = False
		with mock.patch.object(rules, "_description", lambda doctype: ([], {}, [])):
			rows = rules.keep_stored_fillers(doc)
		doc.set.assert_called_once_with(TABLE, [{"name": "filler-1", "user": A, "idx": 1}])
		self.assertEqual(rows, [{"name": "filler-1", "user": A, "idx": 1}])
		self.assertEqual(getattr(doc, TEXT), "kept")


class TestTheOldTextIsReadAndNeverWritten(unittest.TestCase):
	def test_a_user_on_the_old_text_cannot_approve_or_share_while_the_table_is_empty(self):
		"""The patch has not run, or the code runs before the migrate: nobody on the text becomes free."""
		for doctype in BOTH:
			s = in_review(doctype, filled_by=B, signed_by=A, **{TEXT: f"{A}\n{B}"})
			self.assertEqual(s[TABLE], [])
			self.assertIn(IN_THE_LIST, run(as_sent(doctype, s, state="Approved"), user=A) or "", doctype)
			s.signed_by = C
			self.assertIsNone(run(as_sent(doctype, s, state="Approved"), user=C), doctype)
		before = approved(filled_by=B, fillers_since_draft=f"{A}\n{B}")
		self.assertIn(SHARE_REFUSED, attempt(by_the_form(before), A)[0] or "")
		self.assertIsNone(attempt(by_the_form(before), C)[0])

	def test_the_text_and_the_rows_both_count(self):
		"""After the patch (the text stays as it was), or when a row was added before the patch ran."""
		for doctype in BOTH:
			s = in_review(doctype, filled_by=C, **{TEXT: A})
			s[TABLE] = filler_rows_of(B)
			for user in (A, B):
				s.signed_by = user
				refusal = run(as_sent(doctype, s, state="Approved"), user=user)
				self.assertIn(IN_THE_LIST, refusal or "", (doctype, user))
			s.signed_by = D
			self.assertIsNone(run(as_sent(doctype, s, state="Approved"), user=D), doctype)

	def test_no_save_changes_the_stored_text(self):
		for doctype in BOTH:
			for sent in (None, "", C, f"{A}\n{B}\n{C}"):
				with self.subTest(doctype=doctype, sent=sent):
					s = in_review(doctype, filled_by=B, **{TEXT: f"{A} {B}"})
					s[rules.STATE_FIELD[doctype]] = "Draft"
					d = as_sent(doctype, s, coa_quality_test_parameter=changed(s), **{TEXT: sent})
					self.assertIsNone(run(d, user=C))
					self.assertEqual(d.__dict__[TEXT], f"{A} {B}")
					self.assertEqual(users_of(d), [B, C])  # the fill is a row; the text gains nothing

	def test_a_filler_on_the_old_text_who_fills_again_gets_a_row(self):
		"""A row is that user's first fill SINCE the table exists; the text is left as it is."""
		s = in_review("COA AMB", filled_by=A, **{TEXT: A})
		s.workflow_state_1 = "Draft"
		d, _s = fill("COA AMB", s, A, role="Quality User")
		self.assertEqual([(r.get("user"), r.get("filled_on")) for r in d.fillers], [(A, NOW)])
		self.assertEqual(d.__dict__[TEXT], A)

	def test_a_row_saved_by_itself_writes_filled_by_and_rows_only(self):
		with site(user=C, stored_filler_rows={("COA AMB", "COA-1"): filler_rows_of(A)}) as fake:
			fake.db.get_value = mock.Mock(return_value=frappe._dict(name="COA-1", filled_by=B))
			with mock.patch.object(filler_role, "held_now", lambda doctype: "Quality User"):
				rules._note_filler_on_stored("COA AMB", "COA-1")
		fake.db.get_value.assert_called_once_with(
			"COA AMB", "COA-1", ["name", "filled_by"], as_dict=True, for_update=True
		)
		fake.db.set_value.assert_called_once_with("COA AMB", "COA-1", {"filled_by": C})
		place = {"doctype": "COA Filler", "parent": "COA-1", "parenttype": "COA AMB", "parentfield": TABLE}
		self.assertEqual(
			fake.filler_rows_inserted,
			[
				{**place, "idx": 2, "user": B, "role": None, "filled_on": None},
				{**place, "idx": 3, "user": C, "role": "Quality User", "filled_on": NOW},
			],
		)

	def test_a_row_saved_by_itself_by_a_listed_user_inserts_nothing(self):
		with site(user=C.title(), stored_filler_rows={("COA AMB2", "COA-1"): filler_rows_of(A, C)}) as fake:
			fake.db.get_value = mock.Mock(return_value=frappe._dict(name="COA-1", filled_by=A.upper()))
			rules._note_filler_on_stored("COA AMB2", "COA-1")
		self.assertEqual(fake.filler_rows_inserted, [])
		fake.db.set_value.assert_called_once_with("COA AMB2", "COA-1", {"filled_by": C.title()})

	def test_a_row_saved_by_itself_by_the_stored_last_filler_who_has_no_row_records_this_fill(self):
		with site(user=C) as fake:
			fake.db.get_value = mock.Mock(return_value=frappe._dict(name="COA-1", filled_by=C.upper()))
			with mock.patch.object(filler_role, "held_now", lambda doctype: "Quality User"):
				rules._note_filler_on_stored("COA AMB", "COA-1")
		self.assertEqual(
			[(v["idx"], v["user"], v["role"], v["filled_on"]) for v in fake.filler_rows_inserted],
			[(1, C, "Quality User", NOW)],
		)

	def test_a_row_saved_by_itself_under_a_certificate_that_is_not_stored_writes_nothing(self):
		with site(user=C) as fake:
			fake.db.get_value = mock.Mock(return_value=None)
			rules._note_filler_on_stored("COA AMB", "COA-404")
		self.assertEqual(fake.filler_rows_inserted, [])
		fake.db.set_value.assert_not_called()


class TestAmendAndCopy(unittest.TestCase):
	ORIGINAL_ROWS = (
		filler_row(A, "Quality User", EARLIER, name="filler-1", idx=1),
		filler_row(B, "Quality Manager", "2026-11-21 09:00:00", name="filler-2", idx=2),
	)

	def test_an_amendment_starts_from_its_originals_rows_as_they_are_there(self):
		"""Each user with the role and the time of the original's row, as new rows; then the maker, if the insert
		fills."""
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				d = amendment(doctype, **{TABLE: [filler_row(C)], TEXT: C})
				refusal, _site = insert(d, D, {"COA-0": {"filled_by": B, "rows": self.ORIGINAL_ROWS}})
				self.assertIsNone(refusal)
				self.assertEqual(
					as_stored(d.fillers),
					[
						(None, A, "Quality User", EARLIER),
						(None, B, "Quality Manager", "2026-11-21 09:00:00"),
						(None, D, None, NOW),
					],
				)
				self.assertEqual((d.filled_by, d.__dict__[TEXT]), (D, None))

	def test_the_originals_old_text_and_last_filler_come_as_rows_too(self):
		"""An original from before the table (or before the patch): its text ids, then its `filled_by`, each once."""
		for doctype in BOTH:
			for original, expected in (
				({"filled_by": B, "old_text": f"{A}\n{B}", "rows": []}, [A, B, D]),
				({"filled_by": C, "old_text": f"{A} | {B}", "rows": []}, [A, B, C, D]),
				({"filled_by": A, "old_text": None, "rows": []}, [A, D]),
				({"filled_by": B.upper(), "old_text": f"{A}\n{C}", "rows": self.ORIGINAL_ROWS}, [A, B, C, D]),
				({"filled_by": None, "old_text": None, "rows": []}, [D]),
			):
				with self.subTest(doctype=doctype, original=original):
					d = amendment(doctype)
					self.assertIsNone(insert(d, D, {"COA-0": original})[0])
					self.assertEqual(users_of(d), expected)
					self.assertIsNone(d.__dict__[TEXT])

	def test_a_word_of_the_originals_old_text_too_long_to_be_a_user_id_is_no_row(self):
		"""Review of TASKS-433, finding 5: as a row it would stop the amendment's insert on the length of the
		row's `user` (a Link holds 140 characters). It cannot be a User's id, so it names nobody: the amendment
		goes on, with the other fillers of its original."""
		self.assertEqual(rules.USER_ID_LENGTH, 140)
		too_long, longest = "glued.ids." * 15, "g" * 140
		self.assertEqual((len(too_long), len(longest)), (150, 140))
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				d = amendment(doctype)
				original = {"filled_by": B, "old_text": f"{A}\n{too_long}\n{longest}", "rows": []}
				self.assertIsNone(insert(d, D, {"COA-0": original})[0])
				self.assertEqual(users_of(d), [A, longest, B, D])
				for r in d.fillers:
					self.assertLessEqual(len(r.get("user")), 140)

	def test_a_filler_of_the_original_cannot_approve_the_amendment(self):
		for doctype in BOTH:
			d = amendment(doctype, **{TABLE: []})
			self.assertIsNone(insert(d, D, {"COA-0": {"filled_by": B, "rows": self.ORIGINAL_ROWS}})[0])
			s = in_review(doctype, filled_by=D, signed_by=A, amended_from="COA-0")
			s[TABLE] = [frappe._dict(r, name=f"new-{i}") for i, r in enumerate(d.fillers)]
			self.assertIn(IN_THE_LIST, run(as_sent(doctype, s, state="Approved"), user=A) or "", doctype)

	def test_an_amendment_inserted_under_ignore_validate_carries_the_originals_rows(self):
		for doctype in BOTH:
			d = amendment(doctype, **{TABLE: [filler_row(C)]})
			with (
				site387(user=D) as fake,
				mock.patch.object(amb2, "refuse_taking_rows_of_approved", lambda d: None),
			):
				fake.db.get_value = mock.Mock(
					side_effect=lambda dt, name=None, fields=None, **k: frappe._dict(filled_by=C)
					if name == "COA-0"
					else None
				)
				plain = fake.get_all
				fake.get_all = lambda dt, **kw: (
					[frappe._dict(r) for r in self.ORIGINAL_ROWS]
					if dt == rules.FILLER_ROW_DOCTYPE
					else plain(dt, **kw)
				)
				d.before_validate()
			self.assertEqual(users_of(d), [A, B, C], doctype)

	def test_the_original_is_asked_for_its_rows_by_its_own_name_and_type(self):
		asked = []
		d = amendment("COA AMB2")
		with site387(user=D) as fake:
			fake.db.get_value = mock.Mock(return_value=frappe._dict(filled_by=None))
			fake.get_all = lambda dt, **kw: asked.append((dt, kw)) or []
			rules.fillers_of_original(d)
		self.assertEqual(
			asked,
			[
				(
					"COA Filler",
					{
						"filters": {"parent": "COA-0", "parenttype": "COA AMB2", "parentfield": TABLE},
						"fields": ["user", "role", "filled_on"],
						"order_by": "idx asc",
					},
				)
			],
		)

	def test_a_duplicate_starts_empty(self):
		"""The form's Duplicate does not copy the table (`no_copy`); the server's copy does. Either way."""
		for doctype in BOTH:
			d = cert(doctype, new=True, **{TABLE: [dict(r, name=None) for r in self.ORIGINAL_ROWS]})
			refusal, fake = insert(d, C, {"COA-0": {"filled_by": A, "rows": self.ORIGINAL_ROWS}})
			self.assertIsNone(refusal)
			self.assertEqual(users_of(d), [C], doctype)


class TestTheApprovedLockAndTheTable(unittest.TestCase):
	def approved_with_rows(self, doctype):
		s = stored_with_rows(doctype, "Approved", approved_by=C, approval_date="2026-11-26")
		s.update(overall_result="Pass", signed_by=C)
		return s

	def test_the_reject_writes_no_row_and_passes_with_the_stored_rows(self):
		for doctype in BOTH:
			for how in (None, *HOW):
				with self.subTest(doctype=doctype, how=how):
					s = self.approved_with_rows(doctype)
					values = {} if how is None else {TABLE: tampered(s, how)}
					d = as_sent(doctype, s, state="Draft", **values)
					self.assertIsNone(run(d, user=D))
					self.assertEqual(as_stored(d.fillers), STORED_ROWS)

	def test_the_reject_of_a_certificate_whose_last_filler_has_no_row_writes_none(self):
		"""A filler row is not needed there: the stored `filled_by` is still read by the rule."""
		for doctype in BOTH:
			s = self.approved_with_rows(doctype)
			s[TABLE] = []
			d = as_sent(doctype, s, state="Draft")
			self.assertIsNone(run(d, user=D))
			self.assertEqual((d.fillers, d.filled_by), ([], B))

	def test_the_share_writes_no_row(self):
		before = approved(filled_by=B)
		d = by_the_form(before)
		self.assertIsNone(attempt(d, C)[0])
		self.assertEqual((d.fillers, d.filled_by), ([], B))
		before[TABLE] = stored_with_rows("COA AMB")[TABLE]
		d = by_the_form(before)
		self.assertIsNone(attempt(d, C)[0])
		self.assertEqual(as_stored(d.fillers), STORED_ROWS)

	def test_an_approved_certificate_is_still_not_saved_and_gains_no_row(self):
		for doctype in BOTH:
			s = self.approved_with_rows(doctype)
			d = as_sent(doctype, s, coa_quality_test_parameter=changed(s), **{TABLE: []})
			self.assertIn("its results cannot be changed", run(d, user=D) or "", doctype)

	def test_the_locks_row_hooks_do_not_know_the_filler_rows(self):
		"""`refuse_taking_rows_of_approved` asks only for the two result tables; the filler rows a document names
		are replaced by its stored ones before anything is written, and a filler row is never written by itself."""
		self.assertNotIn(rules.FILLER_ROW_DOCTYPE, amb2.LOCKED_CHILD_DOCTYPES)
		asked = []
		doc = mock.Mock(doctype="COA AMB", name="COA-1")
		doc.meta.get_table_fields.return_value = [
			frappe._dict(fieldname=TABLE, options=rules.FILLER_ROW_DOCTYPE),
		]
		doc.get.return_value = [frappe._dict(name="filler-of-an-approved-certificate")]
		with mock.patch.object(amb2.frappe, "get_all", lambda *a, **k: asked.append(a) or []):
			amb2.refuse_taking_rows_of_approved(doc)
		self.assertEqual(asked, [])


class TestTheTextsAreTranslated(unittest.TestCase):
	def test_the_row_refusal_has_its_spanish(self):
		import csv

		from amb_w_tds.amb_w_tds.doctype.coa_filler import coa_filler

		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf-8", newline="") as f:
			spanish = {r[0]: r[1] for r in csv.reader(f) if r}
		src = inspect.getsource(coa_filler.COAFiller.refuse_written_alone)
		sentence = src.split('_(\n\t\t\t\t"')[1].split('"\n')[0]
		self.assertIn("written by the certificate's own save only", sentence)
		for text in (sentence, "Filled By (all)", "Filled By (all), old list", "Filled On"):
			self.assertTrue(spanish.get(text, "").strip(), text)


if __name__ == "__main__":
	unittest.main()
