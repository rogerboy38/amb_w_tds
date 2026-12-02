"""TASKS-433 item C.8 (decision 498), DB-free: the patch that copies each stored list of fillers into rows.

The site is a stand-in that answers the patch's own queries (the certificates that have a list or a last filler;
the stored filler rows) and records every row inserted. It has NO way to write anything else: a `set_value`, a
save or any other write would fail the test as an unknown attribute.

The data is shaped like a site's: lists of one to five ids, some of them Administrator. The only e-mail-shaped
strings are invented ids on the reserved domain example.com, needed where the split tells ids by their "@"."""

import inspect
import os
import re
import types
import unittest
from unittest import mock

import frappe
import frappe.database.database

from amb_w_tds import certificate_rules as rules
from amb_w_tds.patches import t427_fillers_one_per_line as one_per_line
from amb_w_tds.patches import t433_fillers_to_rows as patch

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
A, B, C, D, E = "first.a", "second.b", "third.c", "fourth.d", "fifth.e"
ONE, TWO = "a@example.com", "b@example.com"
ADMIN = "Administrator"
USERS = {A, B, C, D, E, ONE, TWO, ADMIN}
BOTH = ("COA AMB", "COA AMB2")
ALL_TABLES = ("COA AMB", "COA AMB2", "COA Filler")
BOTH_COLUMNS = ("fillers_since_draft", "filled_by")


def certificate(name, text=None, filled_by=None, docstatus=0):
	return frappe._dict(name=name, docstatus=docstatus, fillers_since_draft=text, filled_by=filled_by)


class Site:
	def __init__(self, certificates=None, rows=(), users=USERS, tables=ALL_TABLES, columns=None):
		self.certificates = certificates or {}
		self.rows = [frappe._dict(r) for r in rows]
		self.users, self.tables = users, tables
		self.columns = {doctype: BOTH_COLUMNS for doctype in BOTH} if columns is None else columns
		self.queries, self.inserted, self.user_reads = [], [], 0

	def namespace(self):
		return types.SimpleNamespace(
			db=types.SimpleNamespace(
				table_exists=self.table_exists, has_column=self.has_column, sql=self.sql
			),
			get_all=self.get_all,
			get_doc=self.get_doc,
		)

	def table_exists(self, doctype, cached=True):
		assert cached is False  # the table of the new DocType was made in this same migrate
		return doctype in self.tables

	def has_column(self, doctype, column):
		assert doctype in self.tables, "has_column raises on a table that does not exist"
		return column in self.columns.get(doctype, ())

	def sql(self, query, values=None, as_dict=False):
		assert as_dict
		self.queries.append((query, values))
		table = re.search(r"from `tab([^`]+)`", query).group(1)
		assert table in self.tables, table
		if table == "COA Filler":
			assert "order by parent, idx" in query
			doctype, parentfield = values
			return sorted(
				(
					frappe._dict(parent=r.parent, user=r.user, idx=r.idx)
					for r in self.rows
					if (r.parenttype, r.parentfield) == (doctype, parentfield)
				),
				key=lambda r: (r.parent, r.idx),
			)
		for column in BOTH_COLUMNS:
			if f"ifnull(`{column}`, '') != ''" in query:
				assert column in self.columns[table], f"{column} is read on a site without it"
		asked = [c for c in BOTH_COLUMNS if f"ifnull(`{c}`, '') != ''" in query]
		out = []
		for c in sorted(self.certificates.get(table, []), key=lambda c: c.name):
			if any(c.get(column) for column in asked):
				out.append(
					frappe._dict(
						name=c.name,
						docstatus=c.docstatus,
						**{k: c.get(k) if k in asked else None for k in BOTH_COLUMNS},
					)
				)
		return out

	def get_all(self, doctype, pluck=None, **kw):
		assert (doctype, pluck, kw) == ("User", "name", {})
		self.user_reads += 1
		return sorted(self.users)

	def get_doc(self, values):
		site = self

		def db_insert():
			site.inserted.append(dict(values))
			site.rows.append(frappe._dict(values))

		return types.SimpleNamespace(db_insert=db_insert)

	def run(self):
		with mock.patch.object(patch, "frappe", self.namespace()), mock.patch("builtins.print") as printed:
			result = patch.execute()
		return result, [str(c.args[0]) for c in printed.call_args_list]

	def users_of(self, doctype, name):
		rows = [r for r in self.rows if (r.parenttype, r.parent, r.parentfield) == (doctype, name, "fillers")]
		return [r.user for r in sorted(rows, key=lambda r: r.idx)]


def like_a_site():
	"""Lists of one to five ids, some of them Administrator; every id a User; nothing to split."""
	return {
		"COA AMB": [
			certificate("COA-26-0001", A, A),
			certificate("COA-26-0002", f"{ADMIN}\n{A}", A, docstatus=1),
			certificate("COA-26-0003", f"{A}\n{B}\n{ADMIN}", ADMIN, docstatus=2),
			certificate("COA-26-0004"),  # nobody filled it
		],
		"COA AMB2": [
			certificate("COA2-26-0001", f"{A}\n{B}\n{C}\n{D}\n{E}", E),
			certificate("COA2-26-0002", f"{ADMIN}\n{B}\n{C}\n{D}", D),
			certificate("COA2-26-0003", ADMIN, ADMIN),
			certificate("COA2-26-0004", "", None),
		],
	}


class TestTheSplit(unittest.TestCase):
	def test_it_uses_the_split_of_b71_and_also_separates_at_the_bar(self):
		"""Review of TASKS-433, finding 6: B.7.1's cut of ids run together, B.7.1's separators, and "|", at which
		the rule's reader of the old text separates too. The earlier patch is left as shipped."""
		self.assertIs(patch.cuts, one_per_line.cuts)
		self.assertEqual(one_per_line.SEPARATORS.pattern, r"[\s,;]+")
		self.assertEqual(patch.SEPARATORS.pattern, r"[\s,;|]+")
		for separator in rules.FILLER_LIST_SEPARATORS:
			self.assertEqual(patch.SEPARATORS.split(f"{A}{separator}{B}"), [A, B], separator)
		# the patch and the rule cut a text into the same words
		for text in (f"{A}|{B}", f"{A} | {B};{C},{D}\n{E}", f"|{A}||{B}|", f"{A}\t{B}\r\n{C}", "", None):
			pieces = [piece for piece in patch.SEPARATORS.split(frappe.utils.cstr(text)) if piece]
			self.assertEqual(pieces, rules.filler_words(text), repr(text))

	def test_a_text_with_bars_between_ids_is_those_ids(self):
		self.assertEqual(patch.ids_of(f"{A}|{B}", USERS), ([A, B], [], []))
		self.assertEqual(
			patch.ids_of(f"{A} | {B}|{ONE}|gone.user", USERS), ([A, B, ONE, "gone.user"], ["gone.user"], [])
		)
		site = Site(
			{
				"COA AMB": [certificate("C-1", f"{A}|{B}", B)],
				"COA AMB2": [certificate("I-1", f"{C}|{ADMIN}|{A}")],
			}
		)
		result, said = site.run()
		self.assertEqual(site.users_of("COA AMB", "C-1"), [A, B])
		self.assertEqual(site.users_of("COA AMB2", "I-1"), [C, ADMIN, A])
		self.assertEqual((result["no_user"], result["not_told_apart"], result["rows"]), ([], [], 5))
		self.assertTrue(said[2].endswith(": none") and said[3].endswith(": none"), said)
		# so what the output says of a row "as stored" is true: every user the rule reads on that text has a row
		for doctype, name, text in (("COA AMB", "C-1", f"{A}|{B}"), ("COA AMB2", "I-1", f"{C}|{ADMIN}|{A}")):
			self.assertEqual(site.users_of(doctype, name), rules.filler_words(text))

	def test_one_id_per_line_and_every_separator_of_b71(self):
		for value in (
			f"{A}\n{B}",
			f"{A} {B}",
			f"{A}\t{B}",
			f"{A},{B}",
			f"{A}; {B}",
			f" {A}\r\n\n{B} ",
			f"{A}\n{B}\n{A}",
		):
			self.assertEqual(patch.ids_of(value, USERS), ([A, B], [], []), repr(value))
		for value in (None, "", " \n "):
			self.assertEqual(patch.ids_of(value, USERS), ([], [], []))

	def test_ids_run_together_are_cut_against_the_users_in_exactly_one_way(self):
		self.assertEqual(patch.ids_of(ONE + TWO, USERS), ([ONE, TWO], [], []))
		self.assertEqual(patch.ids_of(f"{ADMIN}{ONE}\n{A}", USERS), ([ADMIN, ONE, A], [], []))
		self.assertEqual(patch.ids_of(A + B, USERS), ([A, B], [], []))

	def test_an_id_that_is_no_user_is_one_row_as_stored(self):
		self.assertEqual(patch.ids_of(f"gone.user\n{A}", USERS), (["gone.user", A], ["gone.user"], []))
		# a "|" between two ids separates them (finding 6): a piece that is no User is named by itself
		self.assertEqual(patch.ids_of(f"{A}|gone.user", USERS), ([A, "gone.user"], ["gone.user"], []))

	def test_ids_that_cannot_be_told_apart_are_one_row_as_stored(self):
		glued = f"{ONE}gone@example.com"
		self.assertEqual(patch.ids_of(glued, USERS), ([glued], [glued], []))
		ambiguous = {"ab@x", "c@y", "ab@xc", "@y"}  # two ways to cut "ab@xc@y"
		self.assertEqual(patch.ids_of("ab@xc@y", ambiguous), (["ab@xc@y"], ["ab@xc@y"], []))

	def test_an_id_that_differs_from_a_user_only_in_case_is_that_user_in_the_users_own_spelling(self):
		"""Review of TASKS-433, finding 6: such an id was listed as "no User of this site" and written as stored."""
		self.assertEqual(patch.spellings({A, ADMIN}), {A: A, "administrator": ADMIN})
		self.assertEqual(
			patch.ids_of(f"{A.upper()}\nADMINISTRATOR\n{B.title()}", USERS), ([A, ADMIN, B], [], [])
		)
		self.assertEqual(patch.ids_of(ONE.upper(), USERS), ([ONE], [], []))
		self.assertEqual(patch.ids_of(f"{A.upper()}\n{A}\n{A.title()}", USERS), ([A], [], []))
		# an id that is no User in any case is still written as stored, in its own case
		self.assertEqual(patch.ids_of("Gone.User", USERS), (["Gone.User"], ["Gone.User"], []))

	def test_a_user_is_listed_once_whatever_the_case(self):
		self.assertEqual(patch.once([A, B, A.upper(), B, A]), [A, B])


class TestThePatch(unittest.TestCase):
	def test_it_prints_the_count_first(self):
		site = Site(like_a_site())
		_result, said = site.run()
		self.assertEqual(
			said[0],
			"t433_fillers_to_rows: count: COA AMB 3, COA AMB2 3 certificates with a stored list of fillers "
			"or a stored last filler",
		)

	def test_the_count_query_is_the_one_in_the_patchs_text(self):
		site = Site(like_a_site())
		site.run()
		where = "where ifnull(`fillers_since_draft`, '') != '' or ifnull(`filled_by`, '') != ''"
		asked = [q for q, _v in site.queries if "COA Filler" not in q]
		self.assertEqual(len(asked), 2)
		for doctype, query in zip(BOTH, asked, strict=True):
			self.assertIn(f"from `tab{doctype}` {where} order by name", query)
			self.assertIn(
				f"from `tab{doctype}`\n     where {where.removeprefix('where ').replace('`', '')}",
				patch.__doc__,
			)

	def test_with_a_count_of_zero_nothing_else_is_read_and_nothing_is_written(self):
		empty = {"COA AMB": [certificate("COA-1"), certificate("COA-2", "", "")], "COA AMB2": []}
		site = Site(empty)
		result, said = site.run()
		self.assertEqual((result["found"], result["rows"]), ({"COA AMB": 0, "COA AMB2": 0}, 0))
		self.assertEqual((site.inserted, site.user_reads, len(site.queries)), ([], 0, 2))
		self.assertEqual(len(said), 2)
		self.assertIn("COA AMB 0, COA AMB2 0", said[0])
		self.assertIn("nothing written", said[1])

	def test_each_list_becomes_rows_in_the_order_of_the_text(self):
		site = Site(like_a_site())
		result, said = site.run()
		self.assertEqual(site.users_of("COA AMB", "COA-26-0001"), [A])
		self.assertEqual(site.users_of("COA AMB", "COA-26-0002"), [ADMIN, A])
		self.assertEqual(site.users_of("COA AMB", "COA-26-0003"), [A, B, ADMIN])
		self.assertEqual(site.users_of("COA AMB", "COA-26-0004"), [])
		self.assertEqual(site.users_of("COA AMB2", "COA2-26-0001"), [A, B, C, D, E])
		self.assertEqual(site.users_of("COA AMB2", "COA2-26-0002"), [ADMIN, B, C, D])
		self.assertEqual(site.users_of("COA AMB2", "COA2-26-0003"), [ADMIN])
		self.assertEqual(site.users_of("COA AMB2", "COA2-26-0004"), [])
		self.assertEqual((result["rows"], result["certificates"]), (16, 6))
		self.assertEqual((result["no_user"], result["not_told_apart"]), ([], []))
		self.assertIn("16 rows written on 6 certificates", said[1])
		self.assertTrue(said[2].endswith(": none") and said[3].endswith(": none"), said)
		self.assertEqual(site.user_reads, 1)

	def test_a_row_holds_the_user_no_role_no_time_and_the_certificates_docstatus(self):
		site = Site(like_a_site())
		site.run()
		self.assertEqual(
			[r for r in site.inserted if r["parent"] == "COA-26-0003"],
			[
				{
					"doctype": "COA Filler",
					"parent": "COA-26-0003",
					"parenttype": "COA AMB",
					"parentfield": "fillers",
					"idx": idx,
					"docstatus": 2,
					"user": user,
					"role": None,
					"filled_on": None,
				}
				for idx, user in enumerate((A, B, ADMIN), 1)
			],
		)
		for r in site.inserted:
			self.assertEqual(
				(r["role"], r["filled_on"], r["doctype"], r["parentfield"]),
				(None, None, "COA Filler", "fillers"),
			)

	def test_the_last_filler_gets_a_row_when_the_text_lacks_them(self):
		site = Site(
			{
				"COA AMB": [
					certificate("C-1", f"{A}\n{B}", C),  # not on the text: after its ids
					certificate("C-2", None, A),  # a certificate from before the text list: only `filled_by`
					certificate("C-3", f"{A}\n{B}", A.upper()),  # on the text, in another case: no second row
					certificate("C-4", " \n ", B),
				]
			}
		)
		result, _said = site.run()
		self.assertEqual(site.users_of("COA AMB", "C-1"), [A, B, C])
		self.assertEqual(site.users_of("COA AMB", "C-2"), [A])
		self.assertEqual(site.users_of("COA AMB", "C-3"), [A, B])
		self.assertEqual(site.users_of("COA AMB", "C-4"), [B])
		self.assertEqual(result["no_user"], [])

	def test_ids_in_another_case_are_rows_in_the_users_spelling_and_not_named_as_no_user(self):
		site = Site(
			{
				"COA AMB": [
					certificate("C-1", f"{A.upper()}\nADMINISTRATOR", B.upper()),
					certificate("C-2", None, ONE.upper()),
					certificate("C-3", "Gone.User", "administrator"),
				]
			}
		)
		result, said = site.run()
		self.assertEqual(site.users_of("COA AMB", "C-1"), [A, ADMIN, B])
		self.assertEqual(site.users_of("COA AMB", "C-2"), [ONE])
		self.assertEqual(site.users_of("COA AMB", "C-3"), ["Gone.User", ADMIN])
		self.assertEqual(result["no_user"], ["COA AMB C-3"])  # for "Gone.User" only
		self.assertIn("1 certificates name an id that is no User of this site (written as stored)", said[2])
		for r in site.inserted:
			self.assertTrue(r["user"] in USERS or r["user"] == "Gone.User", r["user"])

	def test_a_stored_row_in_another_case_is_still_that_users_row(self):
		"""The completion compares without case, as before: no second row for a user the certificate lists."""
		place = dict(parenttype="COA AMB", parentfield="fillers", parent="C-1")
		site = Site(
			{"COA AMB": [certificate("C-1", A.upper(), A)]}, rows=[dict(place, user=A.title(), idx=1)]
		)
		site.run()
		self.assertEqual((site.inserted, site.users_of("COA AMB", "C-1")), ([], [A.title()]))

	def test_ids_run_together_are_split_against_the_sites_users(self):
		site = Site({"COA AMB2": [certificate("I-1", f"{ONE}{TWO}\n{A}", A)]})
		result, _said = site.run()
		self.assertEqual(site.users_of("COA AMB2", "I-1"), [ONE, TWO, A])
		self.assertEqual((result["no_user"], result["not_told_apart"]), ([], []))

	def test_an_id_that_is_no_user_gets_a_row_as_stored_and_its_certificate_is_named(self):
		site = Site(
			{
				"COA AMB": [certificate("C-1", f"gone.user\n{A}", A), certificate("C-2", A, "renamed.away")],
				"COA AMB2": [certificate("I-1", B, B)],
			}
		)
		result, said = site.run()
		self.assertEqual(site.users_of("COA AMB", "C-1"), ["gone.user", A])
		self.assertEqual(site.users_of("COA AMB", "C-2"), [A, "renamed.away"])
		self.assertEqual(result["no_user"], ["COA AMB C-1", "COA AMB C-2"])
		self.assertEqual(result["not_told_apart"], [])
		self.assertIn("2 certificates name an id that is no User of this site", said[2])
		self.assertIn("COA AMB C-1, COA AMB C-2", said[2])
		for line in said:  # the certificate is named, never the id
			self.assertNotIn("gone.user", line)
			self.assertNotIn("renamed.away", line)

	def test_ids_that_cannot_be_told_apart_get_one_row_and_their_certificate_is_named(self):
		glued = f"{ONE}gone@example.com"
		site = Site({"COA AMB": [certificate("C-1", f"{A}\n{glued}", A)]})
		result, said = site.run()
		self.assertEqual(site.users_of("COA AMB", "C-1"), [A, glued])
		self.assertEqual((result["no_user"], result["not_told_apart"]), ([], ["COA AMB C-1"]))
		self.assertIn("1 certificates hold ids that could not be told apart", said[3])
		self.assertIn("COA AMB C-1", said[3])
		self.assertNotIn("example.com", " ".join(said))

	def test_a_piece_too_long_to_be_one_user_id_is_no_row_and_its_certificate_is_named(self):
		"""Review of TASKS-433, finding 5: ids run together that are not cut, longer than a Link holds. Written
		"as stored" the row would stop the migrate on the length of its `user`."""
		long_piece = "".join(f"gone{i}@example.com" for i in range(9))  # no User of the site, cut in no way
		self.assertGreater(len(long_piece), 140)
		self.assertEqual(patch.ids_of(f"{A}\n{long_piece}\n{B}", USERS), ([A, B], [], [long_piece]))
		site = Site(
			{
				"COA AMB": [certificate("C-1", f"{A}\n{long_piece}\n{B}", A), certificate("C-2", long_piece)],
				"COA AMB2": [certificate("I-1", B, B)],
			}
		)
		result, said = site.run()
		self.assertEqual(site.users_of("COA AMB", "C-1"), [A, B])  # the other ids are moved as usual
		self.assertEqual(site.users_of("COA AMB", "C-2"), [])
		for r in site.inserted:
			self.assertLessEqual(len(r["user"]), 140)
		self.assertEqual(result["too_long"], ["COA AMB C-1", "COA AMB C-2"])
		self.assertEqual((result["no_user"], result["not_told_apart"], result["rows"]), ([], [], 3))
		self.assertEqual(
			said[4],
			"t433_fillers_to_rows: 2 certificates hold a piece too long to be one user id: left in the old "
			"list, which the rule still reads by whole words: COA AMB C-1, COA AMB C-2",
		)
		self.assertNotIn("example.com", " ".join(said))
		# a second run writes nothing and says the same
		site.inserted.clear()
		again, said_again = site.run()
		self.assertEqual((site.inserted, again["too_long"], said_again[4]), ([], result["too_long"], said[4]))

	def test_the_longest_id_a_link_holds_is_still_a_row(self):
		self.assertEqual(patch.LINK_LENGTH, frappe.database.database.Database.VARCHAR_LEN)
		exactly, one_more = "g" * 140, "g" * 141
		self.assertEqual(patch.ids_of(exactly, USERS), ([exactly], [exactly], []))
		self.assertEqual(patch.ids_of(one_more, USERS), ([], [], [one_more]))
		# a long piece that IS cut into Users in exactly one way is those users
		many = {f"user{i:02d}@example.com" for i in range(12)}
		glued = "".join(sorted(many))
		self.assertGreater(len(glued), 140)
		self.assertEqual(patch.ids_of(glued, many), (sorted(many), [], []))

	def test_a_last_filler_too_long_is_no_row_either(self):
		site = Site({"COA AMB2": [certificate("I-1", A, "x" * 141)]})
		result, said = site.run()
		self.assertEqual(site.users_of("COA AMB2", "I-1"), [A])
		self.assertEqual((result["too_long"], result["no_user"]), (["COA AMB2 I-1"], []))

	def test_the_line_is_printed_with_none_when_there_is_none(self):
		_result, said = Site(like_a_site()).run()
		self.assertEqual(len(said), 5)
		self.assertTrue(said[4].endswith("by whole words: none"), said[4])

	def test_run_again_it_writes_nothing(self):
		site = Site(like_a_site())
		first, said_first = site.run()
		rows = list(site.rows)
		site.inserted.clear()
		second, said_second = site.run()
		self.assertEqual((site.inserted, site.rows), ([], rows))
		self.assertEqual((first["rows"], second["rows"], second["certificates"]), (16, 0, 0))
		self.assertEqual(
			said_first[0], said_second[0]
		)  # the count does not change: the columns are not written
		self.assertIn("0 rows written on 0 certificates", said_second[1])

	def test_a_certificate_that_already_has_rows_is_completed_after_its_last_row(self):
		"""A fill between the code and the patch gave B a row (with role and time): A and C are added after it."""
		place = dict(parenttype="COA AMB", parentfield="fillers", parent="C-1")
		stored = [dict(place, user=B.upper(), idx=4, role="Quality User", filled_on="2026-12-02 09:00:00")]
		site = Site({"COA AMB": [certificate("C-1", f"{A}\n{B}", C)]}, rows=stored)
		result, _said = site.run()
		self.assertEqual(site.users_of("COA AMB", "C-1"), [B.upper(), A, C])
		self.assertEqual([(r["idx"], r["user"]) for r in site.inserted], [(5, A), (6, C)])
		self.assertEqual(site.rows[0], frappe._dict(stored[0]))  # the stored row is not touched
		self.assertEqual(result["rows"], 2)

	def test_rows_of_the_other_certificate_type_under_the_same_name_do_not_count(self):
		other = [dict(parenttype="COA AMB2", parentfield="fillers", parent="C-1", user=A, idx=1)]
		site = Site({"COA AMB": [certificate("C-1", A, A)]}, rows=other)
		site.run()
		self.assertEqual(site.users_of("COA AMB", "C-1"), [A])

	def test_a_site_without_the_row_table_reads_and_writes_nothing(self):
		site = Site(like_a_site(), tables=BOTH)
		result, said = site.run()
		self.assertEqual((site.queries, site.inserted, site.user_reads, result["rows"]), ([], [], 0, 0))
		self.assertEqual(len(said), 1)
		self.assertIn("nothing read, nothing written", said[0])

	def test_a_site_without_a_certificate_table_does_not_ask_for_it(self):
		site = Site(like_a_site(), tables=("COA AMB2", "COA Filler"))
		result, said = site.run()
		self.assertEqual(result["found"], {"COA AMB": 0, "COA AMB2": 3})
		self.assertEqual({r["parenttype"] for r in site.inserted}, {"COA AMB2"})
		self.assertIn("COA AMB 0, COA AMB2 3", said[0])

	def test_a_site_without_the_columns_reads_and_writes_nothing(self):
		site = Site(like_a_site(), columns={"COA AMB": (), "COA AMB2": ()})
		result, said = site.run()
		self.assertEqual((site.queries, site.inserted, site.user_reads), ([], [], 0))
		self.assertEqual(result["found"], {"COA AMB": 0, "COA AMB2": 0})
		self.assertIn("nothing written", said[1])

	def test_a_site_with_only_the_last_filler_column_moves_the_last_fillers(self):
		"""A version that had `filled_by` and not yet the text list: the text is not read (it does not exist)."""
		site = Site(like_a_site(), columns={"COA AMB": ("filled_by",), "COA AMB2": ()})
		result, _said = site.run()
		self.assertEqual(result["found"], {"COA AMB": 3, "COA AMB2": 0})
		self.assertEqual(site.users_of("COA AMB", "COA-26-0003"), [ADMIN])
		self.assertNotIn("ifnull(`fillers_since_draft`", site.queries[0][0])
		self.assertIn("null as `fillers_since_draft`", site.queries[0][0])

	def test_it_writes_rows_only_and_saves_no_certificate(self):
		src = inspect.getsource(patch).split('"""', 2)[2]
		for word in (
			"set_value",
			"db_set",
			".save(",
			".insert(",
			"update `",
			"delete ",
			"db.commit",
			"rename",
		):
			self.assertNotIn(word, src, word)
		self.assertEqual(src.count(".db_insert()"), 1)

	def test_it_is_registered_once_after_the_model_sync_and_after_b71(self):
		with open(os.path.join(PKG, "patches.txt"), encoding="utf8") as f:
			lines = [line.strip() for line in f]
		self.assertEqual(lines.count("[post_model_sync]"), 1)
		self.assertEqual(lines.count("[pre_model_sync]"), 1)
		self.assertEqual(lines.count("amb_w_tds.patches.t433_fillers_to_rows"), 1)
		self.assertGreater(
			lines.index("amb_w_tds.patches.t433_fillers_to_rows"),
			lines.index("amb_w_tds.patches.t427_fillers_one_per_line"),
		)
		self.assertGreater(
			lines.index("amb_w_tds.patches.t427_fillers_one_per_line"), lines.index("[post_model_sync]")
		)
		patches = [line for line in lines if line and not line.startswith(("#", "["))]
		self.assertEqual(len(patches), len(set(patches)))


if __name__ == "__main__":
	unittest.main()
