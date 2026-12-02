"""TASKS-427 site defect 1 (items B.1 / B.2), DB-free: the share's own validation does not ask the sharer's
permission on another DocType.

`validate_css_on_submit` is an `on_submit` doc event of COA AMB (hooks.py): at the share it compares each result row
with the approved Customer-Specific Specifications of the certificate's customers. It read them with
`frappe.db.get_list`, which asks the ACTING USER's permission, so a Sales Manager or a Marketing Manager who holds
Read, Write and Submit on COA AMB only was refused the share ("Insufficient Permission for Customer-Specific
Specification"). It is the server's validation, not a listing shown to the user: it reads with `frappe.get_all`.

The function is run against a stand-in framework whose permission-asking readers raise, as they do for such a
user; what it decides is pinned for each of its cases."""

import ast
import inspect
import os
import types
import unittest
from unittest import mock

import frappe

from amb_w_tds.amb_w_tds.doctype.coa_amb import coa_amb as coa

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CSS = "Customer-Specific Specification"
TODAY = "2026-06-15"
FIELDS = [
	"name",
	"value_type",
	"value_text",
	"value_min",
	"value_max",
	"unit_of_measurement",
	"regulatory_reference",
	"effective_to",
]


class Refused(Exception):
	"""What the framework raises for a user without Read on the DocType (frappe.PermissionError there)."""


class Thrown(Exception):
	pass


class Site:
	"""What `validate_css_on_submit` asks of the framework. `get_list` in both spellings asks the user's
	permission, and this user holds none on the specifications: it raises. `get_all` does not ask."""

	def __init__(self, records=(), block=0):
		self.records, self.block = list(records), block
		self.reads, self.asked, self.shown, self.thrown = [], [], [], []
		self.db = types.SimpleNamespace(get_list=self.get_list, get_single_value=self.get_single_value)
		self.utils = types.SimpleNamespace(today=lambda: TODAY)

	def get_list(self, doctype, *args, **kwargs):
		self.asked.append(doctype)
		if not kwargs.get("ignore_permissions"):
			raise Refused(f"Insufficient Permission for {doctype}")
		return self.get_all(doctype, *args, **kwargs)

	def get_all(self, doctype, *args, **kwargs):
		kwargs.pop("ignore_permissions", None)
		self.reads.append((doctype, args, kwargs))
		wanted = kwargs["filters"]
		return [
			frappe._dict(row)
			for row in self.records
			if row["parameter"] == wanted["parameter"] and row["customer"] == wanted["customer"]
		]

	def get_single_value(self, doctype, field):
		assert (doctype, field) == ("TDS Settings", "css_block_on_mismatch"), (doctype, field)
		return self.block

	def msgprint(self, text, **kw):
		self.shown.append((text, kw))

	def throw(self, text, **kw):
		self.thrown.append((text, kw))
		raise Thrown(text)


def record(name="CSS-T1", parameter="PARAM-A", customer="CUST-1", **values):
	row = dict(
		name=name,
		parameter=parameter,
		customer=customer,
		value_type="Numeric Range",
		value_text=None,
		value_min=1.0,
		value_max=5.0,
		unit_of_measurement=None,
		regulatory_reference=None,
		effective_to=None,
	)
	row.update(values)
	return row


def certificate(rows=(("PARAM-A", "3"),), customers=("CUST-1",)):
	return frappe._dict(
		doctype="COA AMB",
		name="COA-T-0001",
		custom_coa_customers=[types.SimpleNamespace(customer=c) for c in customers],
		coa_quality_test_parameter=[
			types.SimpleNamespace(idx=i, parameter_name=p, value=v) for i, (p, v) in enumerate(rows, start=1)
		],
	)


def run(site, doc):
	with mock.patch.object(coa, "frappe", site), mock.patch.object(coa, "_", lambda text, *a, **k: text):
		return coa.validate_css_on_submit(doc)


class TestTheReadAsksNoPermission(unittest.TestCase):
	def test_stand_in_refuses_a_permission_asking_read(self):
		"""The instrument: the stand-in's `get_list` raises, as the framework does for this user."""
		site = Site([record()])
		with self.assertRaises(Refused):
			site.db.get_list(CSS, filters={"parameter": "PARAM-A", "customer": "CUST-1"})
		with self.assertRaises(Refused):
			site.get_list(CSS, filters={"parameter": "PARAM-A", "customer": "CUST-1"})

	def test_share_validation_reads_without_asking_the_user(self):
		site = Site([record()])
		run(site, certificate())  # no Refused
		self.assertEqual([r[0] for r in site.reads], [CSS])
		self.assertEqual(site.asked, [], "a permission-asking reader was called")

	def test_mismatch_is_still_found_for_a_user_without_read(self):
		site = Site([record()], block=1)
		with self.assertRaises(Thrown):
			run(site, certificate(rows=(("PARAM-A", "9"),)))
		self.assertEqual(site.asked, [])

	def test_read_is_the_same_query(self):
		"""Same DocType, filters, fields and order as before; nothing else passed (no limit, no extra filter)."""
		site = Site([record()])
		run(site, certificate())
		doctype, args, kwargs = site.reads[0]
		self.assertEqual((doctype, args), (CSS, ()))
		self.assertEqual(
			kwargs,
			{
				"filters": {
					"parameter": "PARAM-A",
					"customer": "CUST-1",
					"status": "Approved",
					"is_active": 1,
					"effective_from": ["<=", TODAY],
				},
				"fields": FIELDS,
				"order_by": "effective_from DESC",
			},
		)

	def test_framework_get_all_is_the_permission_free_reader(self):
		"""Frappe: `get_all` is `get_list` with `ignore_permissions=True` and no page limit; `frappe.db.get_list` is
		`frappe.get_list`, which asks."""
		source = inspect.getsource(frappe.get_all)
		self.assertIn('kwargs["ignore_permissions"] = True', source)
		self.assertIn("return get_list(doctype, *args, **kwargs)", source)
		from frappe.database.database import Database

		self.assertIn("return frappe.get_list(*args, **kwargs)", inspect.getsource(Database.get_list))


class TestWhatTheValidationDecidesIsUnchanged(unittest.TestCase):
	def test_no_customers_list_reads_nothing(self):
		site = Site([record()])
		self.assertIsNone(run(site, certificate(customers=())))
		self.assertEqual((site.reads, site.shown, site.thrown), ([], [], []))

	def test_customers_rows_without_a_customer_read_nothing(self):
		site = Site([record()])
		run(site, certificate(customers=(None, "")))
		self.assertEqual(site.reads, [])

	def test_row_without_parameter_is_not_judged(self):
		site = Site([record()], block=1)
		run(site, certificate(rows=((None, "9"), ("", "9"))))
		self.assertEqual((site.reads, site.thrown), ([], []))

	def test_one_read_per_parameter_and_customer(self):
		site = Site([])
		run(site, certificate(rows=(("PARAM-A", "3"), ("PARAM-B", "3")), customers=("CUST-1", "CUST-2")))
		self.assertEqual(
			[(r[2]["filters"]["parameter"], r[2]["filters"]["customer"]) for r in site.reads],
			[("PARAM-A", "CUST-1"), ("PARAM-A", "CUST-2"), ("PARAM-B", "CUST-1"), ("PARAM-B", "CUST-2")],
		)
		self.assertEqual((site.shown, site.thrown), ([], []))

	def test_value_in_range_passes_silently(self):
		for block in (0, 1):
			site = Site([record()], block=block)
			run(site, certificate(rows=(("PARAM-A", "5"),)))
			self.assertEqual((site.shown, site.thrown), ([], []), block)

	def test_mismatch_warns_when_the_setting_is_off(self):
		site = Site([record(regulatory_reference="REF-9")], block=0)
		run(site, certificate(rows=(("PARAM-A", "9"),)))
		self.assertEqual(site.thrown, [])
		self.assertEqual(len(site.shown), 1)
		text, kw = site.shown[0]
		self.assertEqual(
			text,
			"Row 1 (parameter 'PARAM-A', value '9'): does not match Customer-Specific Specification "
			'<a href="/app/customer-specific-specification/CSS-T1">CSS-T1</a> for CUST-1 '
			"(expected: 1.0-5.0) [ref: REF-9]",
		)
		self.assertEqual(kw, {"indicator": "orange", "alert": True, "title": "CSS Warning"})

	def test_mismatch_refuses_when_the_setting_is_on(self):
		site = Site([record(), record(name="CSS-T2", customer="CUST-2", value_max=4.0)], block=1)
		with self.assertRaises(Thrown):
			run(site, certificate(rows=(("PARAM-A", "9"),), customers=("CUST-1", "CUST-2")))
		text, kw = site.thrown[0]
		self.assertEqual(kw, {"title": "CSS Validation Failed"})
		parts = text.split("<br>")
		self.assertEqual(len(parts), 2)
		self.assertIn("CSS-T1</a> for CUST-1 (expected: 1.0-5.0)", parts[0])
		self.assertIn("CSS-T2</a> for CUST-2 (expected: 1.0-4.0)", parts[1])
		self.assertEqual(site.shown, [])

	def test_specification_past_its_end_is_skipped(self):
		site = Site([record(effective_to="2026-06-14")], block=1)
		run(site, certificate(rows=(("PARAM-A", "9"),)))
		self.assertEqual(site.thrown, [])
		site = Site([record(effective_to=TODAY)], block=1)  # its last day still counts
		with self.assertRaises(Thrown):
			run(site, certificate(rows=(("PARAM-A", "9"),)))

	def test_choice_is_compared_without_case_and_spaces(self):
		choice = dict(value_type="Choice", value_text="Negative", value_min=None, value_max=None)
		site = Site([record(**choice)], block=1)
		run(site, certificate(rows=(("PARAM-A", " NEGATIVE "),)))
		self.assertEqual(site.thrown, [])
		with self.assertRaises(Thrown):
			run(site, certificate(rows=(("PARAM-A", "Positive"),)))
		self.assertIn("(expected: Negative)", site.thrown[0][0])

	def test_both_passes_on_either_and_text_is_no_number(self):
		both = dict(value_type="Both", value_text="ND")
		site = Site([record(**both)], block=1)
		run(site, certificate(rows=(("PARAM-A", "nd"),)))
		run(site, certificate(rows=(("PARAM-A", "2"),)))
		self.assertEqual(site.thrown, [])
		with self.assertRaises(Thrown):
			run(site, certificate(rows=(("PARAM-A", "7"),)))
		site = Site([record()], block=1)  # a text where a number is expected does not match
		with self.assertRaises(Thrown):
			run(site, certificate(rows=(("PARAM-A", "ND"),)))

	def test_range_without_limits_and_unknown_type_match(self):
		site = Site(
			[record(value_min=None, value_max=None), record(name="CSS-T3", value_type="Other")], block=1
		)
		run(site, certificate(rows=(("PARAM-A", "999"),)))
		self.assertEqual(site.thrown, [])


# ---------------------------------------------------------------------------------------------------------------
# the share path and the cancel path of COA AMB: no permission-asking read of another DocType
# ---------------------------------------------------------------------------------------------------------------

ASKING = {"get_list", "check_permission", "has_permission", "only_for"}
# The modules of this app that the events of COA AMB run at a share and at a cancel: its controller's own
# `before_validate`, `validate`, `before_save`, `on_update`, `on_submit`, `before_cancel`, `on_cancel` and the doc
# events of COA AMB in hooks.py. Whole modules, except the controller (its whitelisted functions are not events).
MODULES = (
	"certificate_rules.py",
	"cancel_role.py",
	"result_rows.py",
	"coa_qr.py",
	"certificate_posts.py",
	"item_last_certificate.py",
	"sales_only_shares.py",  # TASKS-433 item C.6: reads the Workflow record without asking a permission
	# review of TASKS-433 (second read), finding 1: the stored rows by name (`frappe.db.get_values`) only
	"certificate_rows.py",
)
CONTROLLER = os.path.join("amb_w_tds", "doctype", "coa_amb", "coa_amb.py")
# whitelisted functions of the controller's module, called by a form and not by a document event
NOT_EVENTS = {
	"create_coa_from_tds",
	"get_batch_quality_data",
	"generate_coa_pdf",
	"fetch_parameter_details",
	"validate_all_tests",
	"duplicate_coa",
}


def asking_calls(tree):
	return sorted(
		(node.lineno, node.func.attr)
		for node in ast.walk(tree)
		if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ASKING
	)


def parsed(relative):
	with open(os.path.join(PKG, relative), encoding="utf-8") as f:
		return ast.parse(f.read())


class TestNoPermissionAskingReadOnTheSharePath(unittest.TestCase):
	def test_instrument_sees_such_a_call(self):
		tree = ast.parse("def f():\n\tx = frappe.db.get_list('T')\n\tdoc.check_permission('read')\n")
		self.assertEqual(asking_calls(tree), [(2, "get_list"), (3, "check_permission")])

	def test_modules_of_the_events(self):
		for module in MODULES:
			self.assertEqual(asking_calls(parsed(module)), [], module)

	def test_controller_class_and_its_doc_event(self):
		tree = parsed(CONTROLLER)
		judged, seen = [], set()
		for node in tree.body:
			if isinstance(node, ast.ClassDef) or (
				isinstance(node, ast.FunctionDef) and node.name not in NOT_EVENTS
			):
				judged.extend(asking_calls(node))
				seen.add(node.name)
		self.assertLessEqual({"COAAMB", "validate_css_on_submit", "_row_value_matches_css"}, seen)
		self.assertEqual(judged, [])

	def test_events_of_the_certificate_in_hooks_are_in_the_modules_read(self):
		"""Every doc event registered for COA AMB lives in a module this test reads: a new event in another module
		fails here until that module is added above."""
		from amb_w_tds import hooks

		read = {"amb_w_tds." + m[: -len(".py")] for m in MODULES} | {
			"amb_w_tds.amb_w_tds.doctype.coa_amb.coa_amb",
			# the Approved lock's function for rows taken from another certificate: `frappe.get_all` only
			"amb_w_tds.amb_w_tds.doctype.coa_amb2.coa_amb2",
		}
		events = hooks.doc_events["COA AMB"]
		self.assertLessEqual({"before_validate", "on_submit", "on_update", "on_cancel"}, set(events))
		for event, paths in events.items():
			for path in [paths] if isinstance(paths, str) else paths:
				self.assertIn(path.rsplit(".", 1)[0], read, (event, path))

	def test_the_lock_function_of_the_other_module(self):
		tree = parsed(os.path.join("amb_w_tds", "doctype", "coa_amb2", "coa_amb2.py"))
		for node in tree.body:
			if isinstance(node, ast.ClassDef) and node.name == "ApprovedLock":
				self.assertEqual(asking_calls(node), [])
			if isinstance(node, ast.FunctionDef) and node.name == "refuse_taking_rows_of_approved":
				self.assertEqual(asking_calls(node), [])


if __name__ == "__main__":
	unittest.main()
