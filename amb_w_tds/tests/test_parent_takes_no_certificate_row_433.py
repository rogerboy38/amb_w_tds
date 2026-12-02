"""Review of TASKS-433 (second read), finding 1, DB-free: a save of a document NEVER takes over a stored row of a
certificate it is not.

- The framework writes a parent's rows by name, after pointing them at the parent being saved, and runs no event of
  a row (pinned on the framework as installed). So a document saved with the name of a certificate's row in its own
  table would move that row out of the certificate.
- `certificate_rows.refuse_taking_rows` is a doc event of every DocType that carries a table of a certificate's row
  DocTypes (the list is pinned against the DocType files of Frappe, ERPNext, the lot app and this app, and this app's
  Custom Field fixture), at every event that runs before the rows are written.
- A row stored under a certificate, whatever the certificate's state, is refused when its stored parent, type or
  table differs from this save's; compared as the database compares them. Rows of any other parent are not judged.
- One query per row DocType, only for rows that carry a name and are not new; none for a new document."""

import csv
import importlib
import importlib.util
import inspect
import json
import os
import types
import unittest
from unittest import mock

import frappe
from frappe.model.document import Document

from amb_w_tds import certificate_rows as rows
from amb_w_tds.tests import test_withdrawal_reason_425 as item_d

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULE = "amb_w_tds.certificate_rows.refuse_taking_rows"
BASE = "amb_w_tds.amb_w_tds.doctype.coa_amb2.coa_amb2.refuse_taking_rows_of_approved"
SENTENCE = "A row of certificate {0} cannot be taken into {1} {2}; nothing was saved."
EVENTS = ("before_validate", "before_update_after_submit", "before_cancel")
# every table of a certificate's row DocTypes, as shipped (DocType file or this app's Custom Field fixture)
TABLES = {
	"COA AMB": {
		"coa_quality_test_parameter": "COA Quality Test Parameter",
		"spc_parameters": "SPC Batch Parameter",
		"fillers": "COA Filler",
		"custom_coa_customers": "Customer Item",
		"coa_preservatives": "COA Preservative",
	},
	"COA AMB2": {
		"coa_quality_test_parameter": "COA Quality Test Parameter",
		"spc_parameters": "SPC Batch Parameter",
		"fillers": "COA Filler",
		"coa_preservatives": "COA Preservative",
	},
	"Batch AMB": {"batch_parameters": "SPC Batch Parameter"},
	"SPC Batch Record": {"parameters_tested": "SPC Batch Parameter"},
	"Promotional Scheme": {"customer": "Customer Item"},
	"Item": {"custom_amb_customer_items": "Customer Item"},
	"TDS Product Specification": {"custom_tds_customers": "Customer Item"},
}


def table_fields_in(root):
	"""(parent DocType, fieldname, row DocType) of every Table field of a certificate's row DocTypes in the DocType
	files under `root` and in any Custom Field fixture there."""
	found = set()
	for folder, dirs, files in os.walk(root):
		dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", "__pycache__", "tests")]
		for name in files:
			if not name.endswith(".json"):
				continue
			path = os.path.join(folder, name)
			is_doctype = name == os.path.basename(folder) + ".json"
			is_fixture = name == "custom_field.json" and os.path.basename(folder) == "fixtures"
			if not (is_doctype or is_fixture):
				continue
			with open(path, encoding="utf-8") as f:
				try:
					data = json.load(f)
				except ValueError:
					continue
			if is_fixture:
				items = [(x.get("dt"), x) for x in data if isinstance(x, dict)]
			elif isinstance(data, dict) and data.get("doctype") == "DocType":
				items = [(data.get("name"), x) for x in data.get("fields") or []]
			else:
				continue
			for parent, field in items:
				if (
					field.get("fieldtype") in ("Table", "Table MultiSelect")
					and field.get("options") in rows.ROW_DOCTYPES
				):
					found.add((parent, field.get("fieldname"), field.get("options")))
	return found


def app_root(module):
	spec = importlib.util.find_spec(module)
	if spec is None or not spec.submodule_search_locations:
		return None
	return next(iter(spec.submodule_search_locations))


class Row(types.SimpleNamespace):
	def get(self, field):
		return getattr(self, field, None)

	def is_new(self):
		return bool(getattr(self, "__islocal", None))


class Parent:
	"""A document being saved: its type, its name, its tables (fieldname -> row DocType, from `TABLES`) and the
	rows it carries (fieldname -> [row names])."""

	def __init__(self, doctype, name, new=False, **tables):
		self.doctype, self.name, self.new = doctype, name, new
		self.meta = types.SimpleNamespace(
			get_table_fields=lambda: [
				frappe._dict(fieldname=f, options=o) for f, o in {**TABLES.get(doctype, {}), **OTHER}.items()
			]
		)
		self.tables = {
			f: [Row(name=n) if not isinstance(n, Row) else n for n in names] for f, names in tables.items()
		}

	def get(self, field):
		return self.tables.get(field)

	def is_new(self):
		return self.new


# a table of some other row DocType, which the rule never reads
OTHER = {"items": "Sales Order Item"}


class Site:
	"""The database as the rule reads it: the stored rows of each row DocType by name, compared as MariaDB does
	(case-blind, trailing spaces ignored)."""

	def __init__(self, stored=None):
		self.stored = stored or {}  # (row DocType, name) -> (parenttype, parent, parentfield)
		self.queries = []

	def get_values(self, doctype, filters, fields, as_dict=False):
		assert fields == ["name", "parent", "parenttype", "parentfield"] and as_dict, fields
		assert list(filters) == ["name"] and filters["name"][0] == "in", filters
		self.queries.append((doctype, tuple(filters["name"][1])))
		asked = {n.casefold().rstrip() for n in filters["name"][1]}
		return [
			frappe._dict(name=n, parenttype=t, parent=p, parentfield=f)
			for (dt, n), (t, p, f) in sorted(self.stored.items())
			if dt == doctype and n.casefold().rstrip() in asked
		]

	def no_other_read(self, *a, **k):
		raise AssertionError("the rule reads nothing but the stored rows")

	def run(self, doc, event="before_validate"):
		"""The rule as hooks.py registers it for `event` of the parent DocType -> the refusal, or None."""
		hooks = importlib.import_module("amb_w_tds.hooks")
		assert RULE in hooks.doc_events[doc.doctype][event], (doc.doctype, event)
		fake = types.SimpleNamespace(
			db=types.SimpleNamespace(get_values=self.get_values, get_value=self.no_other_read),
			get_all=self.no_other_read,
			get_doc=self.no_other_read,
			throw=item_d._throw,
		)
		with mock.patch.object(rows, "frappe", fake), mock.patch.object(rows, "_", lambda s: s):
			try:
				rows.refuse_taking_rows(doc, event)
			except frappe.ValidationError as e:
				assert not isinstance(e, frappe.PermissionError)
				return str(e)
		return None


def refusal(certificate, doctype, name):
	return SENTENCE.format(certificate, doctype, name)


class TestTheListOfParents(unittest.TestCase):
	def test_the_row_doctypes_are_the_tables_of_both_certificates(self):
		shipped = table_fields_in(PKG)
		of = {dt: {o for p, _f, o in shipped if p == dt} for dt in ("COA AMB", "COA AMB2")}
		self.assertEqual(of["COA AMB"] | of["COA AMB2"], set(rows.ROW_DOCTYPES))

	def test_every_parent_in_the_shipped_files_is_listed(self):
		"""Frappe, ERPNext (found through their modules), the lot app and this app: every DocType with a Table
		field of a certificate's row DocTypes is in `PARENT_DOCTYPES`, and each listed one has such a field. A
		table shipped later fails here until its DocType is hooked."""
		found = table_fields_in(PKG)
		roots = {
			"frappe": app_root("frappe"),
			"erpnext": app_root("erpnext"),
			"amb_w_spc": app_root("amb_w_spc"),
		}
		missing = sorted(m for m, r in roots.items() if r is None)
		if missing:
			self.skipTest("not on the path: " + ", ".join(missing))
		for root in roots.values():
			found |= table_fields_in(root)
		self.assertEqual(
			{p: {f: o for q, f, o in found if q == p} for p, _f, _o in found},
			TABLES,
		)
		self.assertEqual(set(rows.PARENT_DOCTYPES), set(TABLES))
		self.assertEqual(len(rows.PARENT_DOCTYPES), len(set(rows.PARENT_DOCTYPES)))

	def test_the_instrument_sees_a_table_in_a_doctype_file_and_in_the_fixture(self):
		import tempfile

		with tempfile.TemporaryDirectory() as root:
			folder = os.path.join(root, "mod", "doctype", "new_parent")
			os.makedirs(folder)
			os.makedirs(os.path.join(root, "fixtures"))
			with open(os.path.join(folder, "new_parent.json"), "w", encoding="utf-8") as f:
				json.dump(
					{
						"doctype": "DocType",
						"name": "New Parent",
						"fields": [{"fieldname": "t", "fieldtype": "Table", "options": "Customer Item"}],
					},
					f,
				)
			with open(os.path.join(root, "fixtures", "custom_field.json"), "w", encoding="utf-8") as f:
				json.dump(
					[
						{
							"dt": "Other",
							"fieldname": "c",
							"fieldtype": "Table MultiSelect",
							"options": "COA Filler",
						}
					],
					f,
				)
			self.assertEqual(
				table_fields_in(root),
				{("New Parent", "t", "Customer Item"), ("Other", "c", "COA Filler")},
			)


class TestWhereTheRuleStands(unittest.TestCase):
	def test_it_is_registered_on_every_parent_at_every_event_before_the_rows_are_written(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		self.assertEqual(rows.TAKING_EVENTS, EVENTS)
		for doctype in rows.PARENT_DOCTYPES:
			events = hooks.doc_events[doctype]
			got = {e for e, p in events.items() if RULE in ([p] if isinstance(p, str) else p)}
			self.assertEqual(got, set(EVENTS), doctype)

	def test_it_is_registered_on_no_other_doctype(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		wired = {
			dt
			for dt, events in hooks.doc_events.items()
			for p in events.values()
			if RULE in ([p] if isinstance(p, str) else p)
		}
		self.assertEqual(wired, set(rows.PARENT_DOCTYPES))

	def test_the_approved_lock_of_the_base_stays_first_where_it_was(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		for doctype in ("COA AMB", "Batch AMB", "SPC Batch Record"):
			paths = hooks.doc_events[doctype]["before_validate"]
			self.assertEqual(paths[0], BASE, doctype)
			self.assertLess(paths.index(BASE), paths.index(RULE), doctype)
		# COA AMB2 calls it from its controller, which runs before any doc event
		from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2

		self.assertIn(
			"refuse_taking_rows_of_approved(self)", inspect.getsource(coa_amb2.COAAMB2.before_validate)
		)
		# the Sales-only rule of COA AMB stays the last at `before_validate`
		self.assertEqual(
			hooks.doc_events["COA AMB"]["before_validate"][-1], "amb_w_tds.sales_only_shares.before_validate"
		)

	def test_the_function_named_in_hooks_is_this_one(self):
		module, name = RULE.rsplit(".", 1)
		self.assertIs(getattr(importlib.import_module(module), name), rows.refuse_taking_rows)


class TestTheFrameworkWritesRowsByNameWithoutTheirEvents(unittest.TestCase):
	"""Frappe as installed: what makes the move possible, and where the rule can stand."""

	def source(self, fn):
		return inspect.getsource(fn)

	def test_a_save_points_the_rows_at_itself_before_its_events_and_writes_them_after(self):
		save = self.source(Document._save)
		order = [
			save.index("self.set_parent_in_children()"),
			save.index("self.run_before_save_methods()"),
			save.index("self.update_children()"),
		]
		self.assertEqual(order, sorted(order))

	def test_the_rows_are_written_by_name(self):
		self.assertIn("d.db_update()", self.source(Document.update_child_table))
		from frappe.model.base_document import BaseDocument

		update = self.source(BaseDocument.db_update)
		self.assertIn("WHERE `name`=%s", update)
		self.assertIn('if self.get("__islocal") or not self.name:', update)

	def test_cancel_and_update_after_submit_are_saves_and_their_before_events_run_first(self):
		self.assertIn("return self.save()", self.source(Document._cancel))
		self.assertIn("return self.save()", self.source(Document._submit))
		before = self.source(Document.run_before_save_methods)
		self.assertLess(
			before.index('run_method("before_validate")'), before.index("if self.flags.ignore_validate")
		)
		for event in ("before_cancel", "before_update_after_submit"):
			self.assertIn(f'run_method("{event}")', before)

	def test_an_insert_renames_every_row_and_inserts_it(self):
		insert = self.source(Document.insert)
		self.assertIn("d.db_insert()", insert)
		self.assertIn(
			"for d in self.get_all_children():\n\t\t\t\tset_new_name(d)", self.source(Document.set_new_name)
		)


class TestTheNamingEventsOfARowAreHookedNowhere(unittest.TestCase):
	"""Second read, finding 6: at a parent's insert the framework names each row with `naming.set_new_name`, which
	runs the ROW's `before_naming` and `autoname`. Nothing of this app stands on those two events of a row DocType,
	so the row rules still run only when a row is written by itself."""

	def test_the_framework_runs_them_on_each_row_at_an_insert(self):
		from frappe.model import naming

		self.assertIn('doc.run_method("before_naming")', inspect.getsource(naming.set_new_name))
		self.assertIn('doc.run_method("autoname")', inspect.getsource(naming.set_new_name))
		self.assertIn("set_new_name(d)", inspect.getsource(Document.set_new_name))

	def test_no_hook_and_no_controller_method_on_them(self):
		from amb_w_tds.amb_w_tds.doctype.coa_filler import coa_filler

		hooks = importlib.import_module("amb_w_tds.hooks")
		for doctype in rows.ROW_DOCTYPES:
			events = hooks.doc_events.get(doctype, {})
			self.assertEqual({"before_naming", "autoname"} & set(events), set(), doctype)
		for name in ("before_naming", "autoname"):
			self.assertNotIn(name, vars(coa_filler.COAFiller))


class TestAParentTakesNoRowOfACertificate(unittest.TestCase):
	def test_another_document_takes_no_row_of_a_certificate(self):
		"""Scenario (b) of the finding: a Batch AMB, an SPC Batch Record, an Item, a specification, and scenario
		(a): a Promotional Scheme (which a Sales Manager may write)."""
		cases = (
			("Batch AMB", "batch_parameters", "SPC Batch Parameter", "spc_parameters"),
			("SPC Batch Record", "parameters_tested", "SPC Batch Parameter", "spc_parameters"),
			("Promotional Scheme", "customer", "Customer Item", "custom_coa_customers"),
			("Item", "custom_amb_customer_items", "Customer Item", "custom_coa_customers"),
			("TDS Product Specification", "custom_tds_customers", "Customer Item", "custom_coa_customers"),
		)
		for doctype, field, row_doctype, at in cases:
			with self.subTest(doctype=doctype):
				site = Site({(row_doctype, "ROW-1"): ("COA AMB", "COA-1", at)})
				doc = Parent(doctype, "DOC-1", **{field: ["ROW-1"]})
				for event in EVENTS:
					self.assertEqual(site.run(doc, event), refusal("COA-1", doctype, "DOC-1"), event)

	def test_a_certificate_takes_no_row_of_another_certificate_whatever_its_state(self):
		"""No state is read: a draft, an Approved, a shared or a cancelled certificate is the same here (the stand-in
		refuses every read but the stored rows)."""
		for doctype in ("COA AMB", "COA AMB2"):
			for field, row_doctype in TABLES[doctype].items():
				for other in ("COA AMB", "COA AMB2"):
					with self.subTest(doctype=doctype, field=field, other=other):
						site = Site({(row_doctype, "ROW-1"): (other, "COA-9", field)})
						doc = Parent(doctype, "COA-1", **{field: ["ROW-1"]})
						self.assertEqual(site.run(doc), refusal("COA-9", doctype, "COA-1"))

	def test_a_certificate_of_the_other_type_with_the_same_name_is_another_certificate(self):
		site = Site({("SPC Batch Parameter", "ROW-1"): ("COA AMB2", "COA-1", "spc_parameters")})
		self.assertEqual(
			site.run(Parent("COA AMB", "COA-1", spc_parameters=["ROW-1"])),
			refusal("COA-1", "COA AMB", "COA-1"),
		)

	def test_a_row_of_the_same_certificate_moved_to_another_table_is_refused(self):
		"""The same row DocType in two tables does not exist today; the stand-in gives COA AMB a second one."""
		site = Site({("Customer Item", "ROW-1"): ("COA AMB", "COA-1", "custom_coa_customers")})
		doc = Parent("COA AMB", "COA-1", second_customers=["ROW-1"])
		doc.meta.get_table_fields = lambda: [
			frappe._dict(fieldname="second_customers", options="Customer Item")
		]
		self.assertEqual(site.run(doc), refusal("COA-1", "COA AMB", "COA-1"))

	def test_the_certificates_own_rows_pass(self):
		for doctype in ("COA AMB", "COA AMB2"):
			stored = {(o, f"{f}-1"): (doctype, "COA-1", f) for f, o in TABLES[doctype].items()}
			doc = Parent(doctype, "COA-1", **{f: [f"{f}-1"] for f in TABLES[doctype]})
			for event in EVENTS:
				with self.subTest(doctype=doctype, event=event):
					site = Site(stored)
					self.assertIsNone(site.run(doc, event))
					# one query per row DocType
					self.assertEqual(
						sorted(q[0] for q in site.queries), sorted(set(TABLES[doctype].values()))
					)

	def test_own_rows_are_compared_as_the_database_compares(self):
		"""A row stored as "coa amb " under "coa-1" in "Custom_COA_Customers", sent as "row-1": the database finds
		it as this certificate's own row, so it is."""
		site = Site({("Customer Item", "ROW-1"): ("coa amb ", "coa-1", "Custom_COA_Customers ")})
		self.assertIsNone(site.run(Parent("COA AMB", "COA-1", custom_coa_customers=["row-1"])))

	def test_a_row_stored_under_a_misspelled_certificate_is_a_row_of_that_certificate(self):
		"""Finding 2 on this path: a row inserted with "coa amb" or "COA AMB " as its parenttype is still judged."""
		for spelling in ("coa amb", "COA AMB ", "Coa Amb2", " COA AMB"):
			with self.subTest(spelling=spelling):
				site = Site({("Customer Item", "ROW-1"): (spelling, "COA-1", "custom_coa_customers")})
				self.assertEqual(
					site.run(Parent("Promotional Scheme", "PS-1", customer=["ROW-1"])),
					refusal("COA-1", "Promotional Scheme", "PS-1"),
				)

	def test_rows_of_any_other_parent_are_not_judged(self):
		"""ERPNext's and the lot app's own behaviour is unchanged: a Promotional Scheme may take an Item's row,
		a Batch AMB another Batch AMB's (whatever the framework does with it)."""
		site = Site(
			{
				("Customer Item", "ROW-1"): ("Item", "ITEM-1", "custom_amb_customer_items"),
				("Customer Item", "ROW-2"): ("COA AMB3", "X-1", "custom_coa_customers"),
				("SPC Batch Parameter", "ROW-3"): ("Batch AMB", "LOT-2", "batch_parameters"),
			}
		)
		self.assertIsNone(site.run(Parent("Promotional Scheme", "PS-1", customer=["ROW-1", "ROW-2"])))
		self.assertIsNone(site.run(Parent("Batch AMB", "LOT-1", batch_parameters=["ROW-3"])))

	def test_unstored_new_and_unnamed_rows_are_not_read(self):
		site = Site()
		new_row = Row(name="ROW-NEW")
		setattr(new_row, "__islocal", 1)
		doc = Parent("Item", "ITEM-1", custom_amb_customer_items=[new_row, Row(name=None), Row(name="")])
		self.assertIsNone(site.run(doc))
		self.assertEqual(site.queries, [])
		# a named row that is not stored is not judged
		self.assertIsNone(site.run(Parent("Item", "ITEM-1", custom_amb_customer_items=["GONE-1"])))
		self.assertEqual(site.queries, [("Customer Item", ("GONE-1",))])

	def test_a_new_document_is_not_read(self):
		site = Site({("Customer Item", "ROW-1"): ("COA AMB", "COA-1", "custom_coa_customers")})
		self.assertIsNone(site.run(Parent("Item", "ITEM-1", new=True, custom_amb_customer_items=["ROW-1"])))
		self.assertEqual(site.queries, [])

	def test_one_query_per_row_doctype_for_all_its_tables_and_rows(self):
		site = Site()
		doc = Parent(
			"COA AMB",
			"COA-1",
			custom_coa_customers=["C-1", "C-2", "C-3"],
			spc_parameters=["S-1"],
			items=["X-1"],
		)
		self.assertIsNone(site.run(doc))
		self.assertEqual(
			site.queries, [("Customer Item", ("C-1", "C-2", "C-3")), ("SPC Batch Parameter", ("S-1",))]
		)

	def test_the_sentence_is_escaped_and_names_no_row(self):
		site = Site({("Customer Item", "ROW-SECRET"): ("COA AMB", "<b>C</b>", "custom_coa_customers")})
		said = site.run(Parent("Item", "<i>I</i>", custom_amb_customer_items=["ROW-SECRET"]))
		self.assertEqual(
			said,
			"A row of certificate &lt;b&gt;C&lt;/b&gt; cannot be taken into Item &lt;i&gt;I&lt;/i&gt;; nothing was saved.",
		)
		self.assertNotIn("ROW-SECRET", said)
		self.assertEqual(rows.TAKING_SENTENCE, SENTENCE)

	def test_the_sentence_has_its_spanish(self):
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf-8", newline="") as f:
			spanish = {r[0]: r[1] for r in csv.reader(f) if r}
		self.assertTrue(spanish.get(SENTENCE))
		self.assertEqual(spanish[SENTENCE].count("{"), 3)


if __name__ == "__main__":
	unittest.main()
