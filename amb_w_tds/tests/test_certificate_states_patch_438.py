"""TASKS-438 item E.1 (decision 523), DB-free: the pre_model_sync patch that sets every certificate's state once,
explicitly, with a Comment, before the fixture sync imports the workflows.

The site is a stand-in whose tables live in an in-memory SQLite database, so the patch's OWN SQL (its count query,
its lists, its UPDATEs) is run as written, against tables shaped like prod's (no `filled_by`) and TEST's (with it).
`ifnull`, backquoted names, `union all`, `<>` and `not in` mean the same in both engines. The stand-in knows the
framework calls the patch makes (`table_exists`, `has_column`, `sql`, `get_doc` of a Comment) and nothing else:
any other write would fail the test as an unknown attribute. Certificate codes are invented."""

import os
import re
import sqlite3
import types
import unittest
from unittest import mock

import frappe

from amb_w_tds.patches import t438_certificate_states as patch

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MODIFIED = "2026-01-01 00:00:00"
TEST_COLUMNS = ("filled_by", "approved_by")
PROD_COLUMNS = ("approved_by",)


class Site:
	def __init__(
		self, amb=(), amb2=(), columns=TEST_COLUMNS, amb2_table=True, comment_table=True, no_state_column=()
	):
		"""`no_state_column`: the certificate types whose table has no state column on this site (review of
		TASKS-438, finding 2)."""
		self.db = sqlite3.connect(":memory:")
		self.tables = {"COA AMB": patch.STATE_FIELD["COA AMB"]}
		if amb2_table:
			self.tables["COA AMB2"] = patch.STATE_FIELD["COA AMB2"]
		self.columns = columns
		for doctype, field in self.tables.items():
			extra = "".join(f", `{c}` text" for c in columns)
			state = "" if doctype in no_state_column else f" `{field}` text,"
			self.db.execute(
				f"create table `tab{doctype}` (name text primary key, docstatus int,{state}"
				f" batch_reference text, modified text, modified_by text{extra})"
			)
		for doctype, rows in (("COA AMB", amb), ("COA AMB2", amb2)):
			for row in rows:
				self.add(doctype, *row)
		self.comment_table = comment_table
		self.comments, self.writes, self.events, self.queries = [], [], [], []
		# review of TASKS-438, finding 4: {(doctype, name): state} written by another session after the patch read its
		# lists and before its first UPDATE (None: the row is deleted)
		self.meanwhile, self.rowcount = {}, -1

	def add(self, doctype, name, docstatus, state, filled_by=None, approved_by=None, lot=None):
		values = {
			"name": name,
			"docstatus": docstatus,
			patch.STATE_FIELD[doctype]: state,
			"batch_reference": lot,
			"modified": MODIFIED,
			"modified_by": "someone",
		}
		if "filled_by" in self.columns:
			values["filled_by"] = filled_by
		if "approved_by" in self.columns:
			values["approved_by"] = approved_by
		keys = ", ".join(f"`{k}`" for k in values)
		self.db.execute(
			f"insert into `tab{doctype}` ({keys}) values ({', '.join('?' * len(values))})",
			list(values.values()),
		)

	def namespace(self):
		return types.SimpleNamespace(
			db=types.SimpleNamespace(
				table_exists=self.table_exists,
				has_column=self.has_column,
				sql=self.sql,
				# the cursor's DB-API `rowcount` after the last statement (review of TASKS-438, finding 4)
				_cursor=self,
			),
			get_doc=self.get_doc,
		)

	def table_exists(self, doctype, cached=True):
		assert cached is False  # pre_model_sync: what the database has now, not a cached list
		if doctype == "Comment":
			return self.comment_table
		return doctype in self.tables

	def has_column(self, doctype, column):
		assert doctype in self.tables, "has_column raises on a table that does not exist"
		names = [r[1] for r in self.db.execute(f"pragma table_info(`tab{doctype}`)")]
		return column in names

	def sql(self, query, values=None, as_dict=False):
		self.queries.append(query)
		assert "Batch AMB" not in query, "a lot record is read"
		if query.lstrip().lower().startswith("update") and self.meanwhile:
			for (doctype, name), state in self.meanwhile.items():
				if state is None:
					self.db.execute(f"delete from `tab{doctype}` where name = ?", (name,))
				else:
					field = patch.STATE_FIELD[doctype]
					self.db.execute(f"update `tab{doctype}` set `{field}` = ? where name = ?", (state, name))
			self.meanwhile = {}
		cursor = self.db.execute(query.replace("%s", "?"), values or ())
		self.rowcount = cursor.rowcount
		if query.lstrip().lower().startswith("update"):
			self.writes.append((query, values))
			self.events.append(("write", values[1]))
			return ()
		rows = cursor.fetchall()
		if as_dict:
			names = [d[0] for d in cursor.description]
			return [frappe._dict(zip(names, r, strict=True)) for r in rows]
		return rows

	def get_doc(self, values):
		site = self
		assert values["doctype"] == "Comment"

		class Comment:
			flags = frappe._dict()

			def insert(self, ignore_permissions=False):
				assert ignore_permissions
				assert self.flags.ignore_version
				site.comments.append(dict(values))
				site.events.append(("comment", values["reference_name"]))

		return Comment()

	def run(self):
		printed = []

		def say(*a, **k):
			printed.append(" ".join(str(x) for x in a))
			self.events.append(("print", printed[-1]))

		with mock.patch.object(patch, "frappe", self.namespace()), mock.patch("builtins.print", say):
			result = patch.execute()
		return result, printed

	def row(self, doctype, name):
		cursor = self.db.execute(f"select * from `tab{doctype}` where name = ?", (name,))
		names = [d[0] for d in cursor.description]
		return dict(zip(names, cursor.fetchone(), strict=True))

	def state(self, doctype, name):
		return self.row(doctype, name)[patch.STATE_FIELD[doctype]]


def prod_like(columns=TEST_COLUMNS):
	"""One certificate of each shape of the prod-shaped run (TASKS-437 D.4), and some that are already right."""
	return Site(
		amb=[
			("C-A", 1, None),  # (a): shared, no state, no lot
			("C-B", 1, "", None, None, "L-1"),  # (b): as (a), names a lot
			("C-C", 1, "Draft"),  # (c)
			("C-D", 0, "Certificate Shared"),  # (d)
			("C-D2", 0, "Cancelled"),  # (d)
			("C-E", 2, None),  # (e): cancelled, no state
			("C-E2", 2, "Certificate Shared"),  # (e): discarded while marked shared
			("C-0", 0, None),  # (0)
			("C-X", 1, "Certificate Shared"),  # (x): no filler, no approver
			("C-OK", 1, "Certificate Shared", "u.a", "u.b"),  # already right, with both
			("C-OK2", 0, "Draft"),
			("C-OK3", 2, "Cancelled"),
			("C-AP", 0, "Approved"),  # COA AMB Approved without filler: not a group of the ruling
		],
		amb2=[
			("I-0", 0, ""),  # (0)
			("I-F", 0, "Approved", None, "u.b"),  # (f): no filler
			("I-F2", 0, "Approved", "u.a", None),  # (f): no approver
			("I-OK", 0, "Approved", "u.a", "u.b"),
			("I-R", 0, "Validated"),
		],
		columns=columns,
	)


TARGETS = {
	("COA AMB", "C-A"): ("", "Certificate Shared"),
	("COA AMB", "C-B"): ("", "Certificate Shared"),
	("COA AMB", "C-C"): ("Draft", "Certificate Shared"),
	("COA AMB", "C-D"): ("Certificate Shared", "Draft"),
	("COA AMB", "C-D2"): ("Cancelled", "Draft"),
	("COA AMB", "C-E"): ("", "Cancelled"),
	("COA AMB", "C-E2"): ("Certificate Shared", "Cancelled"),
	("COA AMB", "C-0"): ("", "Draft"),
	("COA AMB2", "I-0"): ("", "Draft"),
}
UNCHANGED = {
	("COA AMB", "C-X"): "Certificate Shared",
	("COA AMB", "C-OK"): "Certificate Shared",
	("COA AMB", "C-OK2"): "Draft",
	("COA AMB", "C-OK3"): "Cancelled",
	("COA AMB", "C-AP"): "Approved",
	("COA AMB2", "I-F"): "Approved",
	("COA AMB2", "I-F2"): "Approved",
	("COA AMB2", "I-OK"): "Approved",
	("COA AMB2", "I-R"): "Validated",
}


class TestGroups(unittest.TestCase):
	def test_each_group_gets_its_target_and_nothing_else_moves(self):
		site = prod_like()
		before = {key: site.row(*key) for key in [*TARGETS, *UNCHANGED]}
		result, said = site.run()
		for (doctype, name), (_old, new) in TARGETS.items():
			self.assertEqual(site.state(doctype, name), new, name)
			after = site.row(doctype, name)
			# the state field only: `modified`, `modified_by`, the lot and the fillers are as they were
			changed = {k for k in after if after[k] != before[(doctype, name)][k]}
			self.assertEqual(changed, {patch.STATE_FIELD[doctype]}, name)
			self.assertEqual(after["modified"], MODIFIED)
		for key, state in UNCHANGED.items():
			self.assertEqual(site.row(*key), before[key], key)
			self.assertEqual(site.state(*key), state)
		self.assertEqual(
			{(d, n): (o, t) for d, n, o, t in result["changed"]},
			{k: (o or "", t) for k, (o, t) in TARGETS.items()},
		)
		self.assertEqual(len(site.writes), len(TARGETS))

	def test_the_counts_follow_the_ruling_table(self):
		site = prod_like()
		result, _said = site.run()
		self.assertEqual(
			result["counts"],
			{
				"(a)(b)": 2,
				"(c)": 1,
				"(d)": 2,
				"(e)": 2,
				"(0) COA AMB": 1,
				"(0) COA AMB2": 1,
				"(f)": 2,
				"(x)": 1,
			},
		)

	def test_the_two_listed_groups_are_listed_and_never_written(self):
		site = prod_like()
		result, said = site.run()
		self.assertEqual(result["listed"], {"(f)": ["I-F", "I-F2"], "(x)": ["C-X"]})
		written = {values[1] for _q, values in site.writes}
		self.assertFalse(written & {"I-F", "I-F2", "C-X"})
		self.assertIn("t438_certificate_states: (f) COA AMB2: 2 -> unchanged, listed only: I-F, I-F2", said)
		self.assertIn("t438_certificate_states: (x) COA AMB: 1 -> unchanged, listed only: C-X", said)

	def test_a_certificate_already_at_its_target_is_never_touched(self):
		site = prod_like()
		site.run()
		for _query, values in site.writes:
			doctype = "COA AMB2" if values[1].startswith("I-") else "COA AMB"
			self.assertNotEqual(TARGETS[(doctype, values[1])][0], values[0])

	def test_each_update_repeats_the_groups_condition_and_writes_the_state_field_only(self):
		site = prod_like()
		site.run()
		for query, values in site.writes:
			self.assertRegex(
				query, r"^update `tabCOA AMB2?` set `workflow_state(_1)?` = %s where name = %s and "
			)
			self.assertEqual(query.count("set "), 1)
			self.assertNotIn("modified", query)
			self.assertEqual(len(values), 2)


class TestComments(unittest.TestCase):
	def test_one_comment_per_changed_certificate_with_the_ruled_text(self):
		site = prod_like()
		site.run()
		self.assertEqual(len(site.comments), len(TARGETS))
		for comment in site.comments:
			key = (comment["reference_doctype"], comment["reference_name"])
			old, new = TARGETS[key]
			self.assertEqual(comment["comment_type"], "Info")
			self.assertEqual(
				comment["content"],
				f"State set from {old or '(none)'} to {new} at the install (TASKS-438, decision 523); "
				"no release, no approval.",
			)

	def test_the_text_of_the_ruling(self):
		self.assertEqual(
			patch.comment_text("", "Draft"),
			"State set from (none) to Draft at the install (TASKS-438, decision 523); no release, no approval.",
		)
		self.assertEqual(
			patch.comment_text("Certificate Shared", "Draft"),
			"State set from Certificate Shared to Draft at the install (TASKS-438, decision 523); no release, "
			"no approval.",
		)

	def test_every_write_is_followed_by_its_comment(self):
		site = prod_like()
		site.run()
		acts = [e for e in site.events if e[0] in ("write", "comment")]
		self.assertEqual(len(acts), 2 * len(TARGETS))
		for i in range(0, len(acts), 2):
			self.assertEqual((acts[i][0], acts[i + 1][0]), ("write", "comment"))
			self.assertEqual(acts[i][1], acts[i + 1][1])

	def test_a_certificate_changed_after_it_was_read_gets_no_comment(self):
		"""Review of TASKS-438, finding 4: its UPDATE matches nothing; no Comment says a state was set, and it is not
		counted as changed. C-C (group (c)) was set to Certificate Shared by another session, C-D (group (d)) deleted."""
		site = prod_like()
		site.meanwhile = {("COA AMB", "C-C"): "Certificate Shared", ("COA AMB", "C-D"): None}
		result, said = site.run()
		commented = {(c["reference_doctype"], c["reference_name"]) for c in site.comments}
		gone = {("COA AMB", "C-C"), ("COA AMB", "C-D")}
		self.assertEqual(commented, set(TARGETS) - gone)
		self.assertEqual({(d, n) for d, n, _o, _t in result["changed"]}, set(TARGETS) - gone)
		self.assertEqual(sorted(result["not_written"]), sorted(gone))
		self.assertEqual(site.state("COA AMB", "C-C"), "Certificate Shared")
		self.assertIn(
			"t438_certificate_states: COA AMB C-C: changed since it was read; not written, no Comment", said
		)
		self.assertTrue(
			said[-1].startswith(f"t438_certificate_states: {len(TARGETS) - 2} certificates changed")
		)

	def test_without_the_comment_table_nothing_is_written(self):
		site = prod_like()
		site.comment_table = False
		result, said = site.run()
		self.assertEqual((site.writes, site.comments, result["changed"]), ([], [], []))
		self.assertTrue(said[-1].endswith("nothing written"), said[-1])


class TestPrintsFirstAndRunsAgain(unittest.TestCase):
	def test_the_count_query_and_the_lists_are_printed_before_any_write(self):
		site = prod_like()
		_result, said = site.run()
		self.assertTrue(said[0].startswith("t438_certificate_states: count query:\nselect '(a)(b)' as grp"))
		first_write = next(i for i, e in enumerate(site.events) if e[0] == "write")
		printed_before = [e[1] for e in site.events[:first_write] if e[0] == "print"]
		self.assertEqual(len(printed_before), 1 + 8)  # the query, then one line per group
		for line in printed_before[1:]:
			self.assertRegex(line, r"^t438_certificate_states: \(")
		# certificate names only: no person, no lot
		for line in said:
			self.assertNotIn("u.a", line)
			self.assertNotIn("u.b", line)
			self.assertNotIn("L-1", line)

	def test_the_printed_count_query_reads_only_and_counts_every_group(self):
		site = prod_like()
		_result, said = site.run()
		query = said[0].split("count query:\n", 1)[1]
		self.assertNotRegex(query.lower(), r"\b(update|insert|delete|replace|alter|drop|create)\b")
		got = dict(prod_like().db.execute(query).fetchall())
		self.assertEqual(sum(got.values()), len(TARGETS) + 3)

	def test_nothing_is_written_at_zero(self):
		# a site where every certificate is already right
		site = Site(
			amb=[("C-1", 1, "Certificate Shared", "a", "b"), ("C-2", 0, "Draft")], amb2=[("I-1", 0, "Draft")]
		)
		result, said = site.run()
		self.assertEqual((site.writes, site.comments, result["changed"]), ([], [], []))
		self.assertEqual(said[-1], "t438_certificate_states: 0 certificates to change; nothing written")

	def test_a_second_run_finds_zero_and_writes_nothing(self):
		site = prod_like()
		site.run()
		comments, writes = len(site.comments), len(site.writes)
		result, said = site.run()
		self.assertEqual((len(site.comments), len(site.writes)), (comments, writes))
		self.assertEqual(result["changed"], [])
		changing = ("(a)(b)", "(c)", "(d)", "(e)", "(0) COA AMB", "(0) COA AMB2")
		self.assertEqual({k: result["counts"][k] for k in changing}, dict.fromkeys(changing, 0))
		self.assertEqual(said[-1], "t438_certificate_states: 0 certificates to change; nothing written")
		# what (a)(b) and (c) became without a filler or approver is listed in (x) now
		self.assertEqual(result["listed"]["(x)"], ["C-A", "C-B", "C-C", "C-X"])


class TestSiteShapes(unittest.TestCase):
	def test_a_site_without_the_filler_column_reads_it_as_empty(self):
		"""Prod (13.12.13): no `filled_by`. Nothing of it was recorded there, so every certificate counts as
		having no filler; the column is never named in a query."""
		site = prod_like(columns=PROD_COLUMNS)
		site.add("COA AMB", "C-X2", 1, "Certificate Shared", None, "u.b")
		site.add("COA AMB2", "I-F3", 0, "Approved", None, "u.b")
		result, _said = site.run()
		for query in site.queries:
			self.assertNotIn("filled_by", query)
		self.assertEqual(result["listed"]["(f)"], ["I-F", "I-F2", "I-F3", "I-OK"])
		self.assertEqual(result["listed"]["(x)"], ["C-OK", "C-X", "C-X2"])
		for (doctype, name), (_old, new) in TARGETS.items():
			self.assertEqual(site.state(doctype, name), new)

	def test_a_site_without_any_filler_or_approver_column(self):
		site = prod_like(columns=())
		result, _said = site.run()
		for query in site.queries:
			self.assertNotIn("filled_by", query)
			self.assertNotIn("approved_by", query)
		self.assertEqual(len(result["changed"]), len(TARGETS))

	def test_a_site_without_the_table_of_coa_amb2(self):
		site = Site(amb=[("C-A", 1, None), ("C-D", 0, "Cancelled")], amb2_table=False)
		result, said = site.run()
		for query in site.queries:
			self.assertNotIn("COA AMB2", query)
		self.assertEqual(site.state("COA AMB", "C-A"), "Certificate Shared")
		self.assertEqual(site.state("COA AMB", "C-D"), "Draft")
		self.assertNotIn("(f)", result["counts"])
		self.assertNotIn("(0) COA AMB2", result["counts"])

	def test_a_site_whose_certificate_table_lacks_the_state_column(self):
		"""Review of TASKS-438, finding 2: the type is not read (a select of its state column would stop the migrate
		with "Unknown column"); the other type is done as on any site."""
		site = Site(amb2=[("I-0", 0, ""), ("I-F", 0, "Approved", None, "u.b")], no_state_column=("COA AMB",))
		site.db.execute("insert into `tabCOA AMB` (name, docstatus) values ('C-A', 1)")
		result, said = site.run()
		for query in site.queries:
			self.assertNotIn("`tabCOA AMB`", query)
		self.assertEqual(result["changed"], [("COA AMB2", "I-0", "", "Draft")])
		self.assertEqual(set(result["counts"]), {"(0) COA AMB2", "(f)"})
		self.assertEqual(len(site.comments), 1)
		site = Site(amb=[("C-A", 1, None)], no_state_column=("COA AMB2",))
		site.db.execute("insert into `tabCOA AMB2` (name, docstatus) values ('I-0', 0)")
		result, said = site.run()
		for query in site.queries:
			self.assertNotIn("`tabCOA AMB2`", query)
		self.assertEqual(result["changed"], [("COA AMB", "C-A", "", "Certificate Shared")])

	def test_a_site_where_neither_table_has_its_state_column(self):
		site = Site(no_state_column=("COA AMB", "COA AMB2"))
		result, said = site.run()
		self.assertEqual((site.queries, site.writes, site.comments), ([], [], []))
		self.assertIn("nothing written", said[-1])

	def test_a_site_without_either_table(self):
		site = Site()
		site.tables = {}
		result, said = site.run()
		self.assertEqual((site.queries, site.writes, site.comments), ([], [], []))
		self.assertIn("nothing written", said[-1])


class TestWhereItRuns(unittest.TestCase):
	def test_registered_once_in_pre_model_sync(self):
		with open(os.path.join(PKG, "patches.txt"), encoding="utf8") as f:
			lines = [line.strip() for line in f]
		self.assertEqual(lines.count("[pre_model_sync]"), 1)
		self.assertEqual(lines.count("[post_model_sync]"), 1)
		self.assertEqual(lines.count("amb_w_tds.patches.t438_certificate_states"), 1)
		self.assertLess(
			lines.index("[pre_model_sync]"), lines.index("amb_w_tds.patches.t438_certificate_states")
		)
		self.assertLess(
			lines.index("amb_w_tds.patches.t438_certificate_states"), lines.index("[post_model_sync]")
		)

	def test_frappe_runs_pre_model_sync_before_the_model_sync_and_the_fixture_sync(self):
		"""The framework's order this patch relies on (Frappe 16.17.5, `frappe/migrate.py`): `run` calls
		`run_schema_updates` (pre_model_sync patches, `sync_all`, post_model_sync patches) before
		`post_schema_updates` (`sync_fixtures`, which imports the workflows)."""
		migrate = framework_source("migrate.py")
		run = method_source(migrate, "def run(self, site: str):")
		self.assertLess(run.index("self.run_schema_updates()"), run.index("self.post_schema_updates()"))
		schema = method_source(migrate, "def run_schema_updates(self):")
		pre = schema.index("PatchType.pre_model_sync")
		self.assertLess(pre, schema.index("frappe.model.sync.sync_all()"))
		self.assertLess(
			schema.index("frappe.model.sync.sync_all()"), schema.index("PatchType.post_model_sync")
		)
		self.assertIn("sync_fixtures()", method_source(migrate, "def post_schema_updates(self):"))

	def test_the_framework_writes_empty_states_at_the_workflow_import(self):
		"""What the patch runs before: `Workflow.on_update` sets every EMPTY state to the first state of its
		docstatus. A state the patch set is not empty, so the framework leaves it."""
		workflow = framework_source(os.path.join("workflow", "doctype", "workflow", "workflow.py"))
		self.assertIn("WHERE ifnull(`{self.workflow_state_field}`, '') = ''", workflow)
		self.assertIn(
			"self.update_default_workflow_status()", method_source(workflow, "def on_update(self):")
		)

	def test_the_docstring_count_query_matches_the_query_run_on_a_full_site(self):
		site = prod_like()
		query = patch.count_query(site_groups(site))
		doc = patch.__doc__
		for label, _doctype, where, _target in site_groups(site):
			self.assertIn(f"'{label}'", doc)
			normal = re.sub(r"\s+", " ", where)
			self.assertIn(normal, re.sub(r"\s+", " ", doc), label)
		self.assertIn("union all", query)


def framework_source(path):
	"""A file of the installed framework, read as text (importing `frappe.migrate` needs a bench's log folder)."""
	with open(os.path.join(os.path.dirname(frappe.__file__), path), encoding="utf8") as f:
		return f.read()


def method_source(source, header):
	"""The text of one method of a class: from its `def` line to the next `def` at the same indent."""
	start = source.index(header)
	indent = source[source.rindex("\n", 0, start) + 1 : start]
	end = source.find("\n" + indent + "def ", start + 1)
	return source[start : end if end != -1 else len(source)]


def site_groups(site):
	with mock.patch.object(patch, "frappe", site.namespace()):
		return patch.groups()


if __name__ == "__main__":
	unittest.main()
