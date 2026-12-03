"""TASKS-440 item H.1 (decision 534), DB-free: after a Discard the certificate's state is "Cancelled", with one Comment
("Discarded from Draft; state set to Cancelled."), on both certificate types.

The framework's own `Document.discard` (Frappe 16.17.5) is run on a stand-in certificate whose stored row lives in an
in-memory SQLite table, so the rule's OWN SQL (`certificate_rules.cancel_after_discard`) runs as written: backquoted
names and `%s` mean the same there. Only what needs a site is replaced: the lock, the timestamp check, the permission,
and the framework's write `db_set("docstatus", 2)`, which here writes docstatus 2 and a new `modified` to the row as
`db_set` does. `before_discard` (decision 528, `refuse_discard`) is the real one, reading the stored row. The
certificate codes are invented."""

import csv
import inspect
import os
import re
import sqlite3
import unittest
from unittest import mock

import frappe
from frappe.desk.form import save
from frappe.model import document as framework
from frappe.model.document import Document

from amb_w_tds import certificate_rules as rules
from amb_w_tds.amb_w_tds.doctype.coa_amb import coa_amb as amb
from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2 as amb2

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLASSES = {"COA AMB": amb.COAAMB, "COA AMB2": amb2.COAAMB2}
STORED_MODIFIED = "2026-01-01 00:00:00"
DISCARD_MODIFIED = "2026-12-03 10:00:00"  # what the framework's own discard write gives `modified`
TEXT = "Discarded from Draft; state set to Cancelled."
SPANISH = "Descartado desde Borrador; estado cambiado a Cancelado."


def _throw(msg, *args, **kwargs):
	raise frappe.ValidationError(msg)


class Site:
	"""One certificate table per type, in SQLite; the Comments inserted; every SQL statement run."""

	def __init__(self):
		self.db = sqlite3.connect(":memory:")
		for doctype, field in rules.STATE_FIELD.items():
			self.db.execute(
				f"create table `tab{doctype}` (name text primary key, docstatus int, `{field}` text,"
				" modified text, modified_by text)"
			)
		self.comments, self.statements, self.rowcount = [], [], -1
		# a state written by another session between `before_discard` and `on_discard` (None: nothing)
		self.meanwhile = None

	def add(self, doctype, name, state, docstatus=0):
		field = rules.STATE_FIELD[doctype]
		self.db.execute(
			f"insert into `tab{doctype}` (name, docstatus, `{field}`, modified, modified_by) values (?, ?, ?, ?, ?)",
			(name, docstatus, state, STORED_MODIFIED, "filler"),
		)

	def row(self, doctype, name):
		field = rules.STATE_FIELD[doctype]
		return self.db.execute(
			f"select docstatus, `{field}`, modified, modified_by from `tab{doctype}` where name = ?", (name,)
		).fetchone()

	# the framework calls the rules make
	def get_value(self, doctype, name, fields, as_dict=False):
		found = self.db.execute(
			f"select {', '.join(f'`{f}`' for f in fields)} from `tab{doctype}` where name = ?", (name,)
		).fetchone()
		return frappe._dict(zip(fields, found, strict=True)) if found else None

	def sql(self, query, values=None, **kwargs):
		if self.meanwhile:
			doctype, name, state = self.meanwhile
			self.db.execute(
				f"update `tab{doctype}` set `{rules.STATE_FIELD[doctype]}` = ? where name = ?", (state, name)
			)
			self.meanwhile = None
		self.statements.append((query, values))
		cursor = self.db.execute(query.replace("%s", "?"), values or ())
		self.rowcount = cursor.rowcount
		return ()

	def get_doc(self, values):
		site = self

		class Comment:
			flags = frappe._dict()

			def insert(self, ignore_permissions=False):
				site.comments.append(dict(values, ignore_permissions=ignore_permissions))

		assert values["doctype"] == "Comment"
		return Comment()

	def discard(self, doctype, name="COA-1", sent_state="Draft", translate=lambda s: s):
		"""The framework's `Document.discard` on the certificate `name` (in memory: docstatus 0, `sent_state`).
		-> (the refusal or None, the document)."""
		site = self
		field = rules.STATE_FIELD[doctype]
		d = object.__new__(CLASSES[doctype])

		def db_set(fieldname, value=None, *a, **k):
			# the framework's discard write: docstatus 2 and a new `modified`, on the row and on the document
			assert (fieldname, int(value)) == ("docstatus", 2)
			site.db.execute(
				f"update `tab{doctype}` set docstatus = 2, modified = ?, modified_by = ? where name = ?",
				(DISCARD_MODIFIED, "discarder", name),
			)
			d.__dict__["docstatus"] = 2

		d.__dict__.update(
			doctype=doctype,
			name=name,
			docstatus=0,
			_table_fieldnames={},
			check_if_locked=lambda: None,
			set_user_and_timestamp=lambda: None,
			check_if_latest=lambda: None,
			check_permission=lambda *a, **k: None,
			db_set=db_set,
		)
		d.__dict__[field] = sent_state
		db = mock.Mock(get_value=self.get_value, sql=self.sql, _cursor=self)
		with (
			mock.patch.object(frappe, "db", db),
			mock.patch.object(frappe, "get_doc", self.get_doc),
			mock.patch.object(frappe, "session", frappe._dict(user="discarder")),
			mock.patch.object(frappe, "throw", _throw),
			mock.patch.object(frappe, "get_doc_hooks", lambda: {}),
			mock.patch.object(rules, "_", translate),
			mock.patch.object(Document, "run_notifications", lambda self, method: None),
			mock.patch.object(framework, "run_webhooks", lambda doc, method: None),
			mock.patch.object(framework, "run_server_script_for_doc_event", lambda doc, method: None),
		):
			try:
				Document.discard(d)
			except frappe.ValidationError as e:
				return str(e), d
		return None, d


class TestADiscardedDraftIsCancelled(unittest.TestCase):
	def test_the_state_is_cancelled_with_one_comment_on_both_types(self):
		for doctype in CLASSES:
			with self.subTest(doctype=doctype):
				site = Site()
				site.add(doctype, "COA-1", "Draft")
				refusal, doc = site.discard(doctype)
				self.assertIsNone(refusal)
				self.assertEqual(site.row(doctype, "COA-1")[:2], (2, "Cancelled"))
				self.assertEqual(
					doc.get(rules.STATE_FIELD[doctype]), "Cancelled", "the form gets it back too"
				)
				self.assertEqual(
					site.comments,
					[
						{
							"doctype": "Comment",
							"comment_type": "Info",
							"reference_doctype": doctype,
							"reference_name": "COA-1",
							"content": TEXT,
							"comment_email": "discarder",
							"comment_by": None,
							"ignore_permissions": True,
						}
					],
				)

	def test_modified_is_left_as_the_frameworks_discard_left_it(self):
		for doctype in CLASSES:
			with self.subTest(doctype=doctype):
				site = Site()
				site.add(doctype, "COA-1", "Draft")
				site.discard(doctype)
				self.assertEqual(site.row(doctype, "COA-1")[2:], (DISCARD_MODIFIED, "discarder"))

	def test_one_update_of_the_state_column_only_and_nothing_else(self):
		for doctype in CLASSES:
			with self.subTest(doctype=doctype):
				site = Site()
				site.add(doctype, "COA-1", "Draft")
				site.discard(doctype)
				self.assertEqual(len(site.statements), 1)
				query, values = site.statements[0]
				field = rules.STATE_FIELD[doctype]
				self.assertRegex(query, rf"^update `tab{doctype}` set `{field}` = %s where ")
				self.assertEqual(query.lower().count(" = %s,"), 0, "one column set")
				self.assertNotIn("modified", query)
				self.assertEqual(values, ("Cancelled", "COA-1", "Draft"))

	def test_another_certificate_is_not_touched(self):
		site = Site()
		site.add("COA AMB2", "COA-1", "Draft")
		site.add("COA AMB2", "COA-2", "Draft")
		site.add("COA AMB", "COA-1", "Draft")
		site.discard("COA AMB2")
		self.assertEqual(site.row("COA AMB2", "COA-2"), (0, "Draft", STORED_MODIFIED, "filler"))
		self.assertEqual(site.row("COA AMB", "COA-1"), (0, "Draft", STORED_MODIFIED, "filler"))


class TestOnlyFromDraft(unittest.TestCase):
	def test_a_refused_discard_writes_no_state_and_no_comment(self):
		"""Decision 528 refuses every stored state but Draft BEFORE the framework writes; the refusal stops
		`discard`, so `on_discard` never runs: nothing is written."""
		for doctype in CLASSES:
			for state in (
				"Approved",
				"Validated",
				"Pending Supervisor",
				"Saved",
				"Auto Approved",
				"Cancelled",
				None,
			):
				with self.subTest(doctype=doctype, state=state):
					site = Site()
					site.add(doctype, "COA-1", state)
					refusal, _doc = site.discard(doctype)
					self.assertIn("cannot be discarded", refusal or "")
					self.assertEqual(site.row(doctype, "COA-1")[:2], (0, state))
					self.assertEqual((site.statements, site.comments), ([], []))

	def test_the_state_the_caller_sent_does_not_count(self):
		for doctype in CLASSES:
			with self.subTest(doctype=doctype):
				site = Site()
				site.add(doctype, "COA-1", "Draft")
				self.assertIsNone(site.discard(doctype, sent_state="Approved")[0])
				self.assertEqual(site.row(doctype, "COA-1")[:2], (2, "Cancelled"))
				self.assertEqual(len(site.comments), 1)

	def test_a_state_changed_after_before_discard_read_it_is_not_written_and_gets_no_comment(self):
		for doctype in CLASSES:
			with self.subTest(doctype=doctype):
				site = Site()
				site.add(doctype, "COA-1", "Draft")
				site.meanwhile = (doctype, "COA-1", "Approved")
				self.assertIsNone(site.discard(doctype)[0])
				self.assertEqual(site.row(doctype, "COA-1")[:2], (2, "Approved"))
				self.assertEqual(site.comments, [])

	def test_a_row_the_framework_discards_although_not_a_stored_draft_is_not_written(self):
		"""`refuse_discard` leaves a row that is not a stored draft to the framework (its own refusals). Should the
		framework still write it, this event writes nothing: the UPDATE asks for the stored Draft."""
		for doctype in CLASSES:
			with self.subTest(doctype=doctype):
				site = Site()
				site.add(doctype, "COA-1", "Approved", docstatus=1)
				self.assertIsNone(site.discard(doctype)[0])
				self.assertEqual(site.row(doctype, "COA-1")[1], "Approved")
				self.assertEqual(site.comments, [])
				self.assertEqual(
					len(site.statements), 1, "instrument: the event ran and its UPDATE matched nothing"
				)


class TestHowTheFrameworkCallsIt(unittest.TestCase):
	def test_discard_runs_on_discard_after_its_only_write(self):
		source = inspect.getsource(Document.discard)
		write, event = 'self.db_set("docstatus", DocStatus.CANCELLED)', 'self.run_method("on_discard")'
		self.assertIn(write, source)
		self.assertIn(event, source)
		self.assertLess(source.index(write), source.index(event))
		self.assertEqual(source.count("db_set("), 1)
		self.assertIn("@frappe.whitelist()", inspect.getsource(Document).split("def discard(self)")[0][-60:])

	def test_the_form_endpoint_calls_the_same_method(self):
		self.assertIn("doc.discard()", inspect.getsource(save.discard))

	def test_both_certificates_take_the_event_from_the_shared_lock(self):
		for cls in CLASSES.values():
			self.assertIs(cls.on_discard, amb2.ApprovedLock.on_discard)
		self.assertIn(
			"certificate_rules.cancel_after_discard(self)", inspect.getsource(amb2.ApprovedLock.on_discard)
		)

	def test_the_workflow_does_not_fight_it(self):
		"""The framework's workflow sets or checks a state only in a validated save (`_validate` ->
		`validate_workflow` -> `set_workflow_state_on_action`); a Discard runs no validate, and its `db_set` runs
		only `before_change` / `on_change`, which no workflow code uses. A discarded certificate (docstatus 2) is
		never saved again."""
		self.assertIn("self.validate_workflow()", inspect.getsource(Document._validate))
		for method in (Document.discard, Document.db_set):
			self.assertNotIn("validate", inspect.getsource(method).split('"""', 2)[-1])
			self.assertNotIn("workflow", inspect.getsource(method))
		from frappe import hooks as framework_hooks

		hooks = framework_hooks.doc_events["*"]
		for event in ("before_change", "on_change", "before_discard", "on_discard"):
			self.assertFalse([h for h in hooks.get(event, []) if "workflow" in h], event)

	def test_the_comment_is_inserted_by_add_comment_which_writes_no_version(self):
		"""`add_comment` inserts the Comment without a permission check; an insert has nothing before it, so
		`save_version` returns before any Version (the certificate itself is not saved at all)."""
		source = inspect.getsource(rules.cancel_after_discard)
		self.assertIn('doc.add_comment("Info", _(DISCARD_COMMENT))', source)
		for absent in ("save(", "insert(", "db_set", "set_value", "modified"):
			self.assertNotIn(absent, source, absent)
		self.assertIn(".insert(ignore_permissions=True)", inspect.getsource(Document.add_comment))
		self.assertIn(
			"if not doc_to_compare and not self.flags.updater_reference:\n\t\t\treturn",
			inspect.getsource(Document.save_version),
		)

	def test_the_state_cancelled_exists_as_a_workflow_state_record(self):
		import json

		with open(os.path.join(PKG, "fixtures", "workflow_state.json"), encoding="utf-8") as f:
			self.assertIn("Cancelled", [s["name"] for s in json.load(f)])


class TestSpanish(unittest.TestCase):
	def spanish(self):
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf8", newline="") as f:
			return {r[0]: r[1] for r in csv.reader(f) if r and not r[2]}

	def test_the_comment_has_its_spanish_row(self):
		self.assertEqual(rules.DISCARD_COMMENT, TEXT)
		self.assertEqual(self.spanish().get(TEXT), SPANISH)

	def test_the_comment_is_stored_in_the_language_of_the_user_who_discards(self):
		"""A timeline shows a Comment's stored text as it is; so the text is translated when it is written."""
		spanish = self.spanish()
		site = Site()
		site.add("COA AMB2", "COA-1", "Draft")
		site.discard("COA AMB2", translate=lambda s: spanish.get(s, s))
		self.assertEqual([c["content"] for c in site.comments], [SPANISH])
		texts = re.findall(r'_\(\s*([A-Z_]+|"[^"]*")\s*\)', inspect.getsource(rules.cancel_after_discard))
		self.assertEqual(texts, ["DISCARD_COMMENT"])


if __name__ == "__main__":
	unittest.main()
