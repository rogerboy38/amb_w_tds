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
from amb_w_tds.tests.test_certificate_rules_b1 import row, site, users_of
from amb_w_tds.tests.test_filler_list_and_share_391 import IN_THE_LIST, save, signed_by
from amb_w_tds.tests.test_identity_share_freeze_387 import as_sent, run
from amb_w_tds.tests.test_quality_chain_390 import in_review

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BOTH = ("COA AMB", "COA AMB2")
A, B, C = "first.a", "second.b", "third.c"
ONE, TWO = "a@example.com", "b@example.com"
FIELD = rules.FILLERS_FIELD


class TestTheTextListIsReadAndNoLongerWritten(unittest.TestCase):
	"""TASKS-433 item C.8 (decision 498). This class pinned that every WRITE of the text list stored one id per line
	(`fillers_of`, `with_filler`, `set_filled_by`, `_note_filler_on_stored`). The fillers are rows of a table now
	and the text is never written again; what is pinned here is that the stored text is still READ at every
	separator, and that each of those former writers leaves it exactly as it is stored."""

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
			self.assertEqual(list(dict.fromkeys(rules.filler_words(value))), [A, B], repr(value))
			for user in (A, B):
				self.assertTrue(rules.is_filler_of(frappe._dict({FIELD: value}), user), repr(value))
			self.assertFalse(rules.is_filler_of(frappe._dict({FIELD: value}), C), repr(value))
		self.assertEqual(rules.filler_words(None), [])
		self.assertEqual(rules.filler_words(" \n "), [])

	def test_two_ids_with_nothing_between_them_are_not_guessed_at_here(self):
		"""Told apart only by the patches, against the site's users."""
		self.assertEqual(rules.filler_words(ONE + TWO), [ONE + TWO])

	def test_a_new_filler_is_a_row_and_the_text_stays_as_stored(self):
		"""Before: adding a filler rewrote the text one id per line. Now the text is not touched and the new filler
		is one row (after a row for the stored last filler, which the save is about to replace)."""
		for doctype in BOTH:
			for value in (f"{A} {B}", f"{A},{B}", f"{A}; {B}"):
				with self.subTest(doctype=doctype, value=value):
					s = in_review(doctype, filled_by=B, **{FIELD: value})
					rows = [frappe._dict(r) for r in s.coa_quality_test_parameter]
					rows[0].result = "7"
					d, _now = save(doctype, s, C, coa_quality_test_parameter=rows)
					self.assertEqual((d.__dict__[FIELD], users_of(d), d.filled_by), (value, [B, C], C))

	def test_a_save_of_the_certificate_leaves_the_text_as_it_is_stored(self):
		"""Before: a stored list with two ids on one line was written one per line by the next save, whether or not
		that save named a new filler. Now no save writes it, whatever the caller sends for it."""
		for doctype in BOTH:
			for filling in (False, True):
				with self.subTest(doctype=doctype, filling=filling):
					s = in_review(doctype, filled_by=B, **{FIELD: f"{A} {B}"})
					values = {FIELD: f"{A}\n{B}"}  # what the old code would have written, sent by the caller
					if filling:
						rows = [frappe._dict(r) for r in s.coa_quality_test_parameter]
						rows[0].result = "7"
						values["coa_quality_test_parameter"] = rows
					d, _now = save(doctype, s, C, **values)
					self.assertEqual(d.__dict__[FIELD], f"{A} {B}")
					self.assertEqual(users_of(d), [B, C] if filling else [])
			# also when the stored certificate names no last filler
			d, _now = save(doctype, in_review(doctype, filled_by=None, **{FIELD: f"{A}, {B}"}), C)
			self.assertEqual((d.__dict__[FIELD], users_of(d)), (f"{A}, {B}", []))

	def test_a_row_saved_by_itself_does_not_write_the_text(self):
		"""Before: it wrote the text one id per line with the session user added. Now it writes `filled_by` only and
		inserts the rows (the stored last filler, then the session user)."""
		for doctype in BOTH:
			for stored_filler, added in ((B, [(1, B), (2, C)]), (None, [(1, C)])):
				with self.subTest(doctype=doctype, stored_filler=stored_filler), site(user=C) as fake:
					fake.db.get_value = mock.Mock(
						side_effect=lambda dt, *a, **k: frappe._dict(name="COA-1", filled_by=stored_filler)
						if dt == doctype
						else None
					)
					rules._note_filler_on_stored(doctype, "COA-1")
					fake.db.set_value.assert_called_once_with(doctype, "COA-1", {"filled_by": C})
					self.assertEqual([(v["idx"], v["user"]) for v in fake.filler_rows_inserted], added)

	def test_a_filler_on_a_line_shared_with_another_cannot_approve(self):
		"""The rule the list serves: both ids of such a line of the old text are fillers."""
		for doctype in BOTH:
			for approver in (A, B):
				with self.subTest(doctype=doctype, approver=approver):
					s = in_review(doctype, filled_by=C, **{FIELD: f"{A} {B}"})
					s = signed_by(doctype, s, approver)
					refusal = run(as_sent(doctype, s, state="Approved"), user=approver)
					self.assertIn(IN_THE_LIST, refusal or "")

	def test_the_field_has_no_writer_in_the_apps_code(self):
		"""Before: "every writer of the field goes through the one reader" (two writers in the rules). Now the field
		is named in the rules only, and the only value ever put in it is the one it has stored (none on a new
		certificate); no direct write names it."""
		import inspect

		src = inspect.getsource(rules)
		self.assertEqual(
			[line.strip() for line in src.splitlines() if re.search(r"setattr\(\w+, FILLERS_FIELD", line)],
			["setattr(doc, FILLERS_FIELD, text)"],
		)
		# `text` there is the stored value and nothing else: the stored document's, or the database's
		keep = inspect.getsource(rules.keep_stored_fillers).split('"""')[-1]
		self.assertEqual(
			sorted(line.strip() for line in keep.splitlines() if re.match(r"\s*text = ", line)),
			[
				"text = before.get(FILLERS_FIELD) if before else None",
				"text = frappe.db.get_value(doc.doctype, doc.name, FILLERS_FIELD)",
			],
		)
		for writer in (rules.set_filled_by, rules._note_filler_on_stored):
			self.assertNotIn("FILLERS_FIELD", inspect.getsource(writer).split('"""')[-1], writer.__name__)
		self.assertNotRegex(src, r"set_value\([^)]*FILLERS_FIELD")
		self.assertNotRegex(src, r"db_set\([^)]*FILLERS_FIELD")
		named = []
		for folder, _dirs, files in os.walk(PKG):
			if os.sep + "tests" in folder or os.sep + "patches" in folder:
				continue
			for name in files:
				if name.endswith(".py"):
					with open(os.path.join(folder, name), encoding="utf8", errors="replace") as f:
						if re.search(r"fillers_since_draft|FILLERS_FIELD", f.read()):
							named.append(os.path.relpath(os.path.join(folder, name), PKG))
		self.assertEqual(named, ["certificate_rules.py"])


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
