"""TASKS-427 item B.7.1 (decision 471), DB-free: "Filled By (all)" (`fillers_since_draft`) is stored one user id per
line at every write, and the patch splits the values stored otherwise, against the site's users, never by guessing.

The only e-mail-shaped strings here are two invented ids on the reserved domain example.com: the patch tells two
ids on one line by their "@"."""

import os
import re
import types
import unittest
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds.patches import t427_fillers_one_per_line as patch
from amb_w_tds.tests.test_certificate_rules_b1 import row, site
from amb_w_tds.tests.test_filler_list_and_share_391 import IN_THE_LIST, save, signed_by
from amb_w_tds.tests.test_identity_share_freeze_387 import as_sent, run
from amb_w_tds.tests.test_quality_chain_390 import in_review

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BOTH = ("COA AMB", "COA AMB2")
A, B, C = "first.a", "second.b", "third.c"
ONE, TWO = "a@example.com", "b@example.com"
FIELD = rules.FILLERS_FIELD


class TestEveryWriteIsOnePerLine(unittest.TestCase):
	def test_a_list_is_read_at_line_breaks_spaces_tabs_commas_and_semicolons(self):
		for value in (
			f"{A}\n{B}",
			f"{A} {B}",
			f"{A}\t{B}",
			f"{A},{B}",
			f"{A}, {B}",
			f"{A};{B}",
			f"{A}\r\n{B}",
			f" {A} \n\n {B} \n",
			f"{A}\n{B}\n{A}",
		):
			self.assertEqual(rules.fillers_of(value), [A, B], repr(value))
		self.assertEqual(rules.fillers_of(None), [])
		self.assertEqual(rules.fillers_of(" \n "), [])

	def test_two_ids_with_nothing_between_them_are_not_guessed_at_here(self):
		"""Told apart only by the patch, against the site's users."""
		self.assertEqual(rules.fillers_of(ONE + TWO), [ONE + TWO])

	def test_adding_a_filler_writes_one_id_per_line(self):
		for value in (f"{A} {B}", f"{A},{B}", f"{A}; {B}"):
			self.assertEqual(rules.with_filler(value, C), f"{A}\n{B}\n{C}")
			self.assertEqual(rules.with_filler(value, B), f"{A}\n{B}")

	def test_a_save_of_the_certificate_stores_the_list_one_per_line(self):
		"""A stored list with two ids on one line: the next save writes them one per line, whether or not that save
		names a new filler."""
		for doctype in BOTH:
			for filling in (False, True):
				with self.subTest(doctype=doctype, filling=filling):
					s = in_review(doctype, filled_by=B, fillers=f"{A} {B}")
					values = {}
					if filling:
						rows = [frappe._dict(r) for r in s.coa_quality_test_parameter]
						rows[0].result = "7"
						values = {"coa_quality_test_parameter": rows}
					d, _now = save(doctype, s, C, **values)
					expected = [A, B, C] if filling else [A, B]
					self.assertEqual(d.fillers_since_draft, "\n".join(expected))
			# also when the stored certificate names no last filler (nothing else touches the list in that save)
			d, _now = save(doctype, in_review(doctype, filled_by=None, fillers=f"{A}, {B}"), C)
			self.assertEqual(d.fillers_since_draft, f"{A}\n{B}")

	def test_a_row_saved_by_itself_stores_the_list_one_per_line(self):
		for doctype in BOTH:
			with site(user=C) as fake:
				fake.db.get_value = mock.Mock(return_value=frappe._dict({"filled_by": B, FIELD: f"{A}, {B}"}))
				rules._note_filler_on_stored(doctype, "COA-1")
			fake.db.set_value.assert_called_once_with(
				doctype, "COA-1", {"filled_by": C, FIELD: f"{A}\n{B}\n{C}"}
			)
			with site(user=C) as fake:
				fake.db.get_value = mock.Mock(
					return_value=frappe._dict({"filled_by": None, FIELD: f"{A} {B}"})
				)
				rules._note_filler_on_stored(doctype, "COA-1")
			fake.db.set_value.assert_called_once_with(
				doctype, "COA-1", {"filled_by": C, FIELD: f"{A}\n{B}\n{C}"}
			)

	def test_a_filler_on_a_line_shared_with_another_cannot_approve(self):
		"""The rule the list serves: both ids of such a line are fillers."""
		for doctype in BOTH:
			for approver in (A, B):
				with self.subTest(doctype=doctype, approver=approver):
					s = in_review(doctype, filled_by=C, fillers=f"{A} {B}")
					s = signed_by(doctype, s, approver)
					refusal = run(as_sent(doctype, s, state="Approved"), user=approver)
					self.assertIn(IN_THE_LIST, refusal or "")

	def test_every_writer_of_the_field_goes_through_the_one_reader(self):
		"""The field is written in two places of the rules, and nowhere else in the app's code."""
		import inspect

		self.assertIn("fillers_of(fillers)", inspect.getsource(rules.set_filled_by))
		self.assertIn("with_filler(fillers, user)", inspect.getsource(rules._note_filler_on_stored))
		self.assertIn("fillers_of(value)", inspect.getsource(rules.with_filler))
		writers = []
		for folder, _dirs, files in os.walk(PKG):
			if os.sep + "tests" in folder or os.sep + "patches" in folder:
				continue
			for name in files:
				if name.endswith(".py"):
					with open(os.path.join(folder, name), encoding="utf8", errors="replace") as f:
						if re.search(r"fillers_since_draft|FILLERS_FIELD", f.read()):
							writers.append(os.path.relpath(os.path.join(folder, name), PKG))
		self.assertEqual(writers, ["certificate_rules.py"])


USERS = {ONE, TWO, "Administrator", A, B}


class TestTheSplit(unittest.TestCase):
	def test_two_ids_run_together_are_split_against_the_users(self):
		self.assertEqual(patch.one_per_line(ONE + TWO, USERS), f"{ONE}\n{TWO}")
		self.assertEqual(patch.one_per_line(f"{TWO}{ONE}\n{A}", USERS), f"{TWO}\n{ONE}\n{A}")
		self.assertEqual(patch.one_per_line("Administrator" + ONE, USERS), f"Administrator\n{ONE}")
		self.assertEqual(patch.one_per_line(ONE + TWO + ONE, USERS), f"{ONE}\n{TWO}")  # each id once

	def test_ids_on_one_line_with_a_separator_are_split_without_asking_the_users(self):
		for value in (f"{ONE} {TWO}", f"{ONE},{TWO}", f"{ONE}; {TWO}", f"{ONE}\t{TWO}"):
			self.assertEqual(patch.one_per_line(value, set()), f"{ONE}\n{TWO}", repr(value))

	def test_a_list_that_is_already_one_per_line_is_unchanged(self):
		for value in (ONE, f"{ONE}\n{TWO}", f"{A}\n{ONE}"):
			self.assertEqual(patch.one_per_line(value, USERS), value)

	def test_an_id_that_is_no_user_is_one_id_and_is_kept(self):
		self.assertEqual(patch.one_per_line(f"gone.user\n{ONE}", USERS), f"gone.user\n{ONE}")
		self.assertEqual(patch.one_per_line(f"{TWO} {ONE}", {ONE}), f"{TWO}\n{ONE}")

	def test_two_ids_run_together_of_which_one_is_no_user_are_left(self):
		self.assertIsNone(patch.one_per_line(ONE + TWO, {ONE}))
		self.assertIsNone(patch.one_per_line(ONE + TWO, set()))
		self.assertIsNone(patch.one_per_line(f"{A}\n{ONE}{TWO}", {A, TWO}))

	def test_a_piece_that_can_be_cut_in_two_ways_is_left(self):
		ambiguous = {"ab@x", "c@y", "ab@xc", "@y"}  # "ab@xc@y" is "ab@x"+"c@y" and "ab@xc"+"@y"
		self.assertEqual(len(patch.cuts("ab@xc@y", ambiguous)), 2)
		self.assertIsNone(patch.one_per_line("ab@xc@y", ambiguous))
		self.assertEqual(patch.cuts("ab@xc@y", {"ab@x", "c@y"}), [["ab@x", "c@y"]])
		self.assertEqual(patch.cuts("ab@xc@y", {"ab@x"}), [])

	def test_a_user_id_is_never_cut(self):
		"""An id that is a user is kept whole, also when two shorter users would spell it."""
		users = {ONE + TWO, ONE, TWO}
		self.assertEqual(patch.one_per_line(ONE + TWO, users), ONE + TWO)


def stored_rows(**by_doctype):
	return {
		doctype: [frappe._dict(name=name, fillers=value) for name, value in rows]
		for doctype, rows in by_doctype.items()
	}


class Database:
	def __init__(self, stored, users=USERS, columns=True):
		self.stored, self.users, self.columns = stored, users, columns
		self.queries, self.writes, self.user_reads = [], [], 0

	def namespace(self):
		return types.SimpleNamespace(
			db=types.SimpleNamespace(has_column=self.has_column, sql=self.sql, set_value=self.set_value),
			get_all=self.get_all,
		)

	def has_column(self, doctype, column):
		return self.columns and column == FIELD

	def sql(self, query, values=None, as_dict=False):
		self.queries.append((query, values))
		doctype = re.search(r"`tab([^`]+)`", query).group(1)
		pattern = re.compile(values[0])
		return [r for r in self.stored.get(doctype, []) if pattern.search(r.fillers or "")]

	def set_value(self, doctype, name, field, value, **kw):
		self.writes.append((doctype, name, field, value, kw))

	def get_all(self, doctype, pluck=None, **kw):
		assert (doctype, pluck) == ("User", "name")
		self.user_reads += 1
		return sorted(self.users)

	def run(self):
		with mock.patch.object(patch, "frappe", self.namespace()), mock.patch("builtins.print") as printed:
			result = patch.execute()
		return result, " ".join(str(c.args[0]) for c in printed.call_args_list)


class TestThePatch(unittest.TestCase):
	def test_nothing_found_nothing_read_and_nothing_written(self):
		db = Database(stored_rows(**{"COA AMB": [("C-1", f"{ONE}\n{TWO}"), ("C-2", None), ("C-3", A)]}))
		result, said = db.run()
		self.assertEqual(result, {"found": 0, "split": 0, "left": []})
		self.assertEqual((db.writes, db.user_reads), ([], 0))
		self.assertIn("0 certificates", said)
		self.assertIn("nothing written", said)

	def test_both_certificates_are_asked_with_the_count_querys_expression(self):
		db = Database({})
		db.run()
		self.assertEqual([re.search(r"`tab([^`]+)`", q).group(1) for q, _v in db.queries], list(BOTH))
		for query, values in db.queries:
			self.assertEqual(values, (patch.PATTERN,))
			self.assertIn("`fillers_since_draft` regexp %s", query)
		# the SQL a reader runs, as typed in SQL: the same expression, once per certificate type
		typed = "regexp '" + patch.PATTERN.replace("\\", "\\\\") + "'"
		self.assertEqual(patch.__doc__.count(typed), len(BOTH))

	def test_the_expression_finds_the_lists_that_are_not_one_per_line_and_no_other(self):
		found = re.compile(patch.PATTERN)
		for value in (ONE + TWO, f"{ONE} {TWO}", f"{A},{B}", f"{A};{B}", f"{A}\t{B}", f"{A}\n{ONE}{TWO}"):
			self.assertTrue(found.search(value), repr(value))
		for value in (ONE, f"{ONE}\n{TWO}", f"{A}\n{B}\n{ONE}", A, "Administrator"):
			self.assertFalse(found.search(value), repr(value))

	def test_every_run_says_what_the_count_does_not_see(self):
		"""Review of TASKS-427, finding 9: an id without "@" glued to another id is not selected (one "@" at most
		on the line, no separator), although it could be split; the summary says so, also when the count is 0."""
		glued = "Administrator" + ONE
		self.assertFalse(re.search(patch.PATTERN, glued))
		self.assertEqual(patch.one_per_line(glued, {"Administrator", ONE}), f"Administrator\n{ONE}")
		nothing = Database(stored_rows(**{"COA AMB": [("C-1", glued)]}))
		something = Database(stored_rows(**{"COA AMB": [("C-1", glued), ("C-2", f"{ONE} {TWO}")]}))
		for db, found in ((nothing, 0), (something, 1)):
			result, said = db.run()
			self.assertEqual(result["found"], found)
			self.assertEqual(said.count(patch.NOT_SEEN), 1)
			self.assertNotIn("C-1", [w[1] for w in db.writes])
		self.assertEqual(nothing.writes, [])
		self.assertIn('an id without "@" is written together with another id', patch.NOT_SEEN)
		self.assertIn("not selected and not counted", patch.NOT_SEEN)
		self.assertIn("NOT_SEEN", patch.__doc__)

	def test_what_can_be_split_is_split_and_what_cannot_is_left_and_named(self):
		db = Database(
			stored_rows(
				**{
					"COA AMB": [
						("C-1", ONE + TWO),
						("C-2", f"{ONE}\n{TWO}"),
						("C-3", f"{ONE}gone@nowhere"),
					],
					"COA AMB2": [("I-1", f"{A}, {B}")],
				}
			)
		)
		result, said = db.run()
		self.assertEqual(result, {"found": 3, "split": 2, "left": ["COA AMB C-3"]})
		self.assertEqual(
			db.writes,
			[
				("COA AMB", "C-1", FIELD, f"{ONE}\n{TWO}", {"update_modified": False}),
				("COA AMB2", "I-1", FIELD, f"{A}\n{B}", {"update_modified": False}),
			],
		)
		self.assertEqual(db.user_reads, 1)
		self.assertIn("3 found, 2 split, 1 left", said)
		self.assertIn("COA AMB C-3", said)

	def test_run_again_it_writes_nothing_more(self):
		stored = stored_rows(**{"COA AMB": [("C-1", ONE + TWO), ("C-3", f"{ONE}gone@nowhere")]})
		first = Database(stored)
		first.run()
		for _doctype, name, _field, value, _kw in first.writes:
			next(r for r in stored["COA AMB"] if r.name == name).fillers = value
		second = Database(stored)
		result, _said = second.run()
		self.assertEqual((result["found"], result["split"], second.writes), (1, 0, []))

	def test_a_site_without_the_column_is_not_asked(self):
		db = Database(stored_rows(**{"COA AMB": [("C-1", ONE + TWO)]}), columns=False)
		result, _said = db.run()
		self.assertEqual((result["found"], db.queries, db.writes), (0, [], []))

	def test_it_is_registered_once_in_the_one_post_model_sync_section(self):
		with open(os.path.join(PKG, "patches.txt"), encoding="utf8") as f:
			lines = [line.strip() for line in f]
		self.assertEqual(lines.count("[post_model_sync]"), 1)
		self.assertEqual(lines.count("[pre_model_sync]"), 1)
		self.assertEqual(lines.count("amb_w_tds.patches.t427_fillers_one_per_line"), 1)
		self.assertGreater(
			lines.index("amb_w_tds.patches.t427_fillers_one_per_line"), lines.index("[post_model_sync]")
		)
		patches = [line for line in lines if line and not line.startswith(("#", "["))]
		self.assertEqual(len(patches), len(set(patches)))


if __name__ == "__main__":
	unittest.main()
