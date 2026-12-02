"""Review of TASKS-433, finding 1 (item C.6, decision 494), DB-free: the user who may only share a customer
certificate writes none of its ROWS by itself.

- Every child table of COA AMB is covered, at every event the framework runs for a document written by itself; the
  refusal is the rule's own sentence, naming the certificate.
- A row is judged by the parent the caller sends AND by the parent it has in the database; a row of any other
  parent (the row DocTypes that other documents carry too) is not judged, and no workflow is read for it.
- Nobody else is refused here.
- A certificate's own save runs no event of its rows (pinned on the framework as installed, and run on the
  framework's own `update_child_table`), so the share by such a user still passes."""

import ast
import importlib
import inspect
import json
import os
import textwrap
import types
import unittest
from unittest import mock

import frappe
from frappe.model.document import Document

from amb_w_tds import certificate_rows as rows
from amb_w_tds import sales_only_shares as only
from amb_w_tds.amb_w_tds.doctype.coa_filler import coa_filler
from amb_w_tds.tests import test_sales_only_shares_433 as c6
from amb_w_tds.tests import test_withdrawal_reason_425 as item_d

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SALES, MARKETING = c6.SALES, c6.MARKETING
RULE = c6.RULE
FIRST = "amb_w_tds.certificate_rows.refuse_restricted"
# every event the framework runs for a document written by itself that a caller can reach before anything is kept
# (`c6.TestTheFrameworkRunsTheseEvents`): a save and a submit run `before_validate`
EVENTS = (
	"before_insert",
	"before_validate",
	"before_update_after_submit",
	"on_update_after_submit",
	"before_cancel",
	"on_cancel",
	"on_trash",
	"before_discard",
	"before_rename",
)
# the row DocTypes of COA AMB that take the rule from hooks.py -> the other documents that carry them
HOOKED = {
	"COA Quality Test Parameter": ("COA AMB2",),
	"Customer Item": ("Item", "Promotional Scheme", "TDS Product Specification"),
	"SPC Batch Parameter": ("COA AMB2", "Batch AMB", "SPC Batch Record"),
	"COA Preservative": ("COA AMB2",),
}
FILLER_ROW = "COA Filler"  # asks the rule from its own controller


def row(doctype="COA Quality Test Parameter", name="ROW-1", parenttype="COA AMB", parent="COA-1", **kw):
	values = dict(doctype=doctype, name=name, parenttype=parenttype, parent=parent, docstatus=0, **kw)
	d = types.SimpleNamespace(**values)
	d.get = lambda f: getattr(d, f, None)
	d.is_new = lambda: not name
	return d


class RowSite(c6.Site):
	"""`c6.Site` (the session user, the roles, the workflow) plus the database as `certificate_rows` reads it: the
	stored row, by its name."""

	def __init__(self, roles, stored=None, **kw):
		super().__init__(roles, **kw)
		self.stored = stored or {}
		self.row_reads = []

	def row_value(self, doctype, name, fields, as_dict=False):
		assert fields == ["parenttype", "parent", "docstatus"] and as_dict, fields
		self.row_reads.append((doctype, name))
		found = self.stored.get(name)
		return frappe._dict(found) if found else None

	def __enter__(self):
		super().__enter__()
		fake = types.SimpleNamespace(
			db=types.SimpleNamespace(get_value=self.row_value),
			throw=item_d._throw,
			PermissionError=frappe.PermissionError,
			_dict=frappe._dict,
		)
		self.patches += [mock.patch.object(rows, "frappe", fake), mock.patch.object(rows, "_", lambda s: s)]
		for p in self.patches[-2:]:
			p.start()
		return self

	def first(self, doctype, event, doc, *args):
		"""The FIRST function hooks.py registers for `event` of the row DocType -> the refusal, or None."""
		hooks = importlib.import_module("amb_w_tds.hooks")
		paths = hooks.doc_events[doctype][event]
		assert isinstance(paths, list) and paths[0] == FIRST, (doctype, event, paths)
		try:
			rows.refuse_restricted(doc, event, *args)
		except frappe.PermissionError as e:
			return str(e)
		return None


def tables_of(doctype):
	"""Every Table field of `doctype` as shipped: its DocType file and the app's Custom Field fixture."""
	folder = doctype.lower().replace(" ", "_")
	with open(os.path.join(PKG, "amb_w_tds", "doctype", folder, folder + ".json"), encoding="utf-8") as f:
		found = {x["options"] for x in json.load(f)["fields"] if x["fieldtype"].startswith("Table")}
	with open(os.path.join(PKG, "fixtures", "custom_field.json"), encoding="utf-8") as f:
		found |= {
			x["options"]
			for x in json.load(f)
			if x.get("dt") == doctype and x.get("fieldtype", "").startswith("Table")
		}
	return found


class TestEveryChildTableAtEveryEvent(unittest.TestCase):
	def test_these_are_the_child_tables_of_the_customer_certificate(self):
		self.assertEqual(tables_of("COA AMB"), {*HOOKED, FILLER_ROW})
		self.assertEqual(rows.CERTIFICATES, ("COA AMB2", "COA AMB"))
		self.assertEqual(only.JUDGED, ("COA AMB",))

	def test_the_rule_is_first_at_every_event_of_every_row_doctype(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		for doctype in HOOKED:
			events = hooks.doc_events[doctype]
			self.assertEqual({e for e, paths in events.items() if FIRST in paths}, set(EVENTS), doctype)
			for event in EVENTS:
				self.assertIsInstance(events[event], list, (doctype, event))
				self.assertEqual(events[event].index(FIRST), 0, (doctype, event))
				self.assertEqual(events[event].count(FIRST), 1, (doctype, event))
		# it is a row's rule: no event of a certificate asks it (nor any function of the module but the parent's rule
		# of the second read, finding 1, which judges only rows the certificate does not own)
		for doctype in ("COA AMB", "COA AMB2"):
			for event, paths in hooks.doc_events[doctype].items():
				asked = [p for p in ([paths] if isinstance(paths, str) else paths) if "certificate_rows" in p]
				self.assertLessEqual(set(asked), {"amb_w_tds.certificate_rows.refuse_taking_rows"}, event)

	def test_the_restricted_user_is_refused_with_the_rules_sentence(self):
		for doctype in HOOKED:
			for event in EVENTS:
				for roles, role in ((SALES, "Sales Manager"), (MARKETING, "Marketing Manager")):
					args = ("ROW-1", "ROW-9", False) if event == "before_rename" else ()
					stored = {"ROW-1": {"parenttype": "COA AMB", "parent": "COA-1", "docstatus": 0}}
					with (
						self.subTest(doctype=doctype, event=event, role=role),
						RowSite(roles, stored) as site,
					):
						self.assertEqual(
							site.first(doctype, event, row(doctype), *args),
							f"COA AMB COA-1: your user holds the role {role} " + RULE,
						)

	def test_a_new_row_sent_for_a_certificate_is_refused(self):
		with RowSite(SALES) as site:
			new = row(name=None)
			self.assertIn("COA AMB COA-1: ", site.first("COA Quality Test Parameter", "before_insert", new))
			self.assertEqual(site.row_reads, [])  # a row without a name is not looked up
			# and one that names no certificate yet
			self.assertIn(RULE, site.first("Customer Item", "before_validate", row(name=None, parent=None)))

	def test_the_stored_parent_decides_too(self):
		"""The caller sends another parent for a stored row of a certificate: judged by what is stored."""
		stored = {"ROW-1": {"parenttype": "COA AMB", "parent": "COA-7", "docstatus": 0}}
		for parenttype, parent in (("Batch AMB", "LOT-1"), ("COA AMB2", "COA2-1"), (None, None)):
			with self.subTest(sent=parenttype), RowSite(SALES, stored) as site:
				sent = row("SPC Batch Parameter", parenttype=parenttype, parent=parent)
				self.assertIn("COA AMB COA-7: ", site.first("SPC Batch Parameter", "before_validate", sent))
		# and the other way: a row of another document sent as a row of a certificate
		stored = {"ROW-1": {"parenttype": "Item", "parent": "ITEM-1", "docstatus": 0}}
		with RowSite(SALES, stored) as site:
			self.assertIn(
				"COA AMB COA-1: ", site.first("Customer Item", "before_validate", row("Customer Item"))
			)

	def test_a_row_of_any_other_parent_is_not_judged(self):
		for doctype, others in HOOKED.items():
			for parenttype in others:
				stored = {"ROW-1": {"parenttype": parenttype, "parent": "X-1", "docstatus": 0}}
				for event in EVENTS:
					with self.subTest(doctype=doctype, parent=parenttype, event=event):
						with RowSite(SALES, stored) as site:
							sent = row(doctype, parenttype=parenttype, parent="X-1")
							self.assertIsNone(site.first(doctype, event, sent))
							self.assertEqual(site.workflow_reads, 0)

	def test_nobody_else_is_refused(self):
		stored = {"ROW-1": {"parenttype": "COA AMB", "parent": "COA-1", "docstatus": 0}}
		for roles, user in (
			((*SALES, "Quality User"), "both.b"),
			((*MARKETING, "Quality Manager"), "both.c"),
			(("Quality Manager",), "manager.d"),
			(("System Manager",), "system.e"),
			((), "nobody.f"),
			(SALES, "Administrator"),
		):
			for doctype in HOOKED:
				for event in EVENTS:
					with self.subTest(roles=roles, doctype=doctype, event=event):
						with RowSite(roles, stored, user=user) as site:
							self.assertIsNone(site.first(doctype, event, row(doctype)))

	def test_the_refusal_is_a_permission_error_escaped_and_reads_no_flag(self):
		with RowSite(SALES) as site:
			with self.assertRaises(frappe.PermissionError) as refused:
				rows.refuse_restricted(row(parent="COA-<b>1</b>", name=None), "before_validate")
			self.assertEqual(
				str(refused.exception),
				"COA AMB COA-&lt;b&gt;1&lt;/b&gt;: your user holds the role Sales Manager " + RULE,
			)
			self.assertEqual(site.workflow_reads, 1)
		src = inspect.getsource(rows.refuse_restricted) + inspect.getsource(rows.owners)
		for word in ("flags", "ignore_permissions", "has_permission", "in_import", "in_patch", "get_roles"):
			self.assertNotIn(word, src)
		self.assertIn('title=_("Not permitted")', src)


class TestTheFillerRow(unittest.TestCase):
	"""`COA Filler` has no doc event in hooks.py: its controller refuses every write of a row by itself, and asks
	this rule first, so the user who may only share is told that rule."""

	def run_event(self, event, site_roles, user="sales.a", **kw):
		filler = object.__new__(coa_filler.COAFiller)
		filler.__dict__.update(doctype=FILLER_ROW, name="FIL-1", parenttype="COA AMB", parent="COA-1", **kw)
		stored = {"FIL-1": {"parenttype": "COA AMB", "parent": "COA-1", "docstatus": 0}}
		args = ("FIL-1", "FIL-9", False) if event == "before_rename" else ()
		with (
			RowSite(site_roles, stored, user=user),
			mock.patch.object(coa_filler, "_", lambda s: s),
			mock.patch.object(coa_filler.frappe, "throw", item_d._throw),
		):
			try:
				getattr(filler, event)(*args)
			except (frappe.PermissionError, frappe.ValidationError) as e:
				return type(e), str(e)
		return None

	def test_it_asks_the_rule_first(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		self.assertNotIn(FILLER_ROW, hooks.doc_events)
		for event in ("before_insert", "before_validate", "on_trash", "before_rename"):
			with self.subTest(event=event):
				self.assertEqual(
					self.run_event(event, SALES),
					(frappe.PermissionError, "COA AMB COA-1: your user holds the role Sales Manager " + RULE),
				)

	def test_anybody_else_is_told_the_rows_own_sentence(self):
		for roles, user in (((*SALES, "Quality User"), "both.b"), (SALES, "Administrator"), ((), "nobody.f")):
			kind, text = self.run_event("before_validate", roles, user=user)
			self.assertIs(kind, frappe.ValidationError)
			self.assertIn("written by the certificate's own save only", text)


class TestACertificatesOwnSaveRunsNoRowEvent(unittest.TestCase):
	"""Why the share still passes, and why nothing is asked twice: when a certificate is saved, submitted (the
	share), cancelled or saved after submit, the framework writes its rows without any event of a row."""

	def test_the_framework_runs_events_on_the_saved_document_only(self):
		tree = ast.parse(textwrap.dedent(inspect.getsource(Document)))
		receivers = [
			ast.unparse(node.func.value)
			for node in ast.walk(tree)
			if isinstance(node, ast.Call)
			and isinstance(node.func, ast.Attribute)
			and node.func.attr in ("run_method", "run_trigger")
		]
		self.assertGreaterEqual(len(receivers), 15)
		self.assertEqual(set(receivers), {"self"})
		insert = inspect.getsource(Document.insert)
		self.assertIn("for d in self.get_all_children():\n\t\t\t\td.db_insert()", insert)
		children = inspect.getsource(Document.update_child_table)
		self.assertIn("for d in all_rows:\n\t\t\td: Document\n\t\t\td.db_update()", children)
		self.assertNotIn("run_", children)

	def test_the_frameworks_write_of_a_parents_rows_calls_nothing_but_the_write(self):
		"""The framework's own `update_child_table`, run on a stand-in parent: each row is asked for `db_update`
		and for nothing else."""
		written = [mock.Mock(), mock.Mock()]
		parent = mock.Mock()
		parent.get.return_value = written
		parent.flags.ignore_children_type = (
			"COA Quality Test Parameter",
		)  # skips the delete of dropped rows
		df = frappe._dict(fieldname="coa_quality_test_parameter", options="COA Quality Test Parameter")
		Document.update_child_table(parent, df.fieldname, df)
		for one in written:
			self.assertEqual(one.mock_calls, [mock.call.db_update()])

	def test_the_share_by_such_a_user_passes(self):
		"""Every function hooks.py registers for the events of a submit of a customer certificate that belongs to
		this rule or to the rows' rule lets the share of an Approved certificate through; the rows' rule is
		registered at no event of a certificate, so the rows the share writes are not judged. (The parent's rule
		of the second read, finding 1, `refuse_taking_rows`, judges only rows the certificate does not own: its
		own test.)"""
		hooks = importlib.import_module("amb_w_tds.hooks")
		share = c6.certificate(c6.SHARED_STATE, 1, before=("Approved", 0))
		for roles in (SALES, MARKETING):
			with RowSite(roles) as site:
				asked = 0
				for event in ("before_validate", "before_submit", "on_update", "on_submit"):
					for path in hooks.doc_events["COA AMB"].get(event, []):
						module, name = path.rsplit(".", 1)
						if name == "refuse_taking_rows":
							continue
						if module in ("amb_w_tds.sales_only_shares", "amb_w_tds.certificate_rows"):
							getattr(importlib.import_module(module), name)(share, event)
							asked += 1
				self.assertEqual(asked, 1)  # the certificate's own rule, at `before_validate`
				self.assertEqual(site.row_reads, [])
				# the same user saving one of that certificate's rows by itself is refused
				self.assertIn(RULE, site.first("COA Quality Test Parameter", "before_validate", row()))


if __name__ == "__main__":
	unittest.main()
