"""TASKS-440 item H.2 (decision 535), DB-free: the COA AMB2 workflow of the shipped fixture has the state "Cancelled"
at docstatus 2, with NO transition into it, and nothing else of that workflow (or of the other three) changes.

The base is the frozen head 147aee2c (13.12.38). Its transitions are written out below; the rest is pinned by the
sha256 of its canonical JSON (keys sorted, no spaces), computed from that head. The framework's own Workflow code
(Frappe 16.17.5 `frappe/workflow/doctype/workflow/workflow.py`) is run on the fixture's rows: `validate_docstatus`
(the import's validation) and `update_default_workflow_status` (the import's `on_update`), the latter against an
in-memory SQLite table so its own UPDATE runs as written. The certificate codes are invented."""

import hashlib
import json
import os
import sqlite3
import unittest
from unittest import mock

import frappe
from frappe.workflow.doctype.workflow.workflow import Workflow

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE_MODIFIED = "2026-11-27 18:00:00.000000"
# the COA AMB2 workflow at 147aee2c, every key but `states` and `modified`, and its states
BASE_REST = "271f73706060c970b900c7370f783b1a6191b886d699840dbd5855e1908316fb"
BASE_STATES = "f39683eb1631ca6febfdcd0a622d7d0ddbe287b70933b81b98f35746226090ff"
# the three other workflows of the file at 147aee2c, whole
OTHERS = {
	"TDS Product Specification": "e976c9a5e56a2c3aa4bd86cbaa7be58480e8105ef653bc9a87a8d87b5945e10e",
	"COA AMB": "2f4a54789e471403d184ef901ee75cf05f519a1ff1a039c409f9dbf1531da992",
	"BOM Formula": "12c33516583288b1b5468b32b0fdc270156b64d248cecf7c79a4b8d27e0864d8",
}
# (state, action, next_state, allowed, allow_self_approval) of the COA AMB2 workflow at 147aee2c, in order
BASE_TRANSITIONS = [
	("Draft", "Review", "Validated", "Quality User", 1),
	("Validated", "Submit for Supervisor Approval", "Pending Supervisor", "Quality Manager", 1),
	("Pending Supervisor", "Approve", "Approved", "Quality Manager", 0),
	("Validated", "Approve (Quality)", "Pending Supervisor", "Quality User", 1),
	("Auto Approved", "Reopen", "Draft", "Quality User", 1),
	("Pending Supervisor", "Reject", "Draft", "Quality Manager", 1),
	("Approved", "Reject", "Draft", "Quality Manager", 1),
	("Pending Supervisor", "Return for correction", "Draft", "Quality User", 1),
	("Pending Supervisor", "Return for correction", "Draft", "Quality Manager", 1),
]
CANCELLED = {
	"allow_edit": "Quality Manager",
	"doc_status": "2",
	"doctype": "Workflow Document State",
	"is_optional_state": 0,
	"state": "Cancelled",
	"update_field": None,
	"update_value": None,
}

# (name, docstatus, state) of the COA AMB2 rows the import meets
ROWS = [
	("C2-0", 0, None),
	("C2-0E", 0, ""),
	("C2-1", 1, None),
	("C2-2E", 2, None),
	("C2-2B", 2, ""),
	("C2-2D", 2, "Draft"),
	("C2-2A", 2, "Approved"),
]


def sha(value):
	return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def workflows():
	with open(os.path.join(PKG, "fixtures", "workflow.json"), encoding="utf-8") as f:
		return {w["document_type"]: w for w in json.load(f)}


def framework_workflow(fixture):
	"""The framework's Workflow controller holding the fixture's rows (no site: its methods read only these)."""
	w = object.__new__(Workflow)
	w.__dict__.update(
		doctype="Workflow",
		document_type=fixture["document_type"],
		workflow_state_field=fixture["workflow_state_field"],
		_table_fieldnames={},
		states=[frappe._dict(s) for s in fixture["states"]],
		transitions=[frappe._dict(t, idx=i) for i, t in enumerate(fixture["transitions"], 1)],
	)
	return w


class TestTheFixture(unittest.TestCase):
	def test_cancelled_is_added_at_docstatus_2_as_the_last_state(self):
		states = workflows()["COA AMB2"]["states"]
		self.assertEqual(states[-1], CANCELLED)
		self.assertEqual([s for s in states if s["doc_status"] != "0"], [CANCELLED])
		self.assertEqual(sha(states[:-1]), BASE_STATES, "the states before are unchanged")

	def test_no_transition_goes_into_it_or_out_of_it_and_the_transitions_are_the_bases(self):
		transitions = workflows()["COA AMB2"]["transitions"]
		self.assertEqual(
			[
				(t["state"], t["action"], t["next_state"], t["allowed"], t["allow_self_approval"])
				for t in transitions
			],
			BASE_TRANSITIONS,
		)
		self.assertFalse([t for t in transitions if "Cancelled" in (t["state"], t["next_state"])])
		for t in transitions:
			self.assertEqual((t["condition"], t["doctype"]), (None, "Workflow Transition"))

	def test_nothing_else_of_the_workflow_changes_but_its_modified(self):
		w = workflows()["COA AMB2"]
		self.assertEqual(sha({k: v for k, v in w.items() if k not in ("states", "modified")}), BASE_REST)
		self.assertGreater(w["modified"], BASE_MODIFIED)
		self.assertEqual(
			(w["workflow_state_field"], w["name"]), ("workflow_state", "submit_and_start_workflow")
		)

	def test_the_other_three_workflows_are_unchanged(self):
		found = workflows()
		self.assertEqual(set(found), {"COA AMB2", *OTHERS})
		for doctype, whole in OTHERS.items():
			self.assertEqual(sha(found[doctype]), whole, doctype)

	def test_both_certificate_workflows_now_say_the_same_of_cancelled(self):
		found = workflows()
		self.assertEqual(
			[s for s in found["COA AMB"]["states"] if s["state"] == "Cancelled"],
			[s for s in found["COA AMB2"]["states"] if s["state"] == "Cancelled"],
		)

	def test_the_workflow_state_record_is_shipped_and_exported(self):
		with open(os.path.join(PKG, "fixtures", "workflow_state.json"), encoding="utf-8") as f:
			self.assertIn("Cancelled", [s["name"] for s in json.load(f)])
		from amb_w_tds import hooks

		names = [f for f in hooks.fixtures if isinstance(f, dict) and f.get("doctype") == "Workflow State"]
		self.assertIn("Cancelled", names[0]["filters"][0][2])


class TestTheFrameworksWorkflowCode(unittest.TestCase):
	def test_a_state_without_a_transition_passes_the_imports_validation(self):
		"""`Workflow.validate_docstatus` judges only the transitions' two states; a state no transition names is not
		looked at."""
		framework_workflow(workflows()["COA AMB2"]).validate_docstatus()

	def test_instrument_a_transition_into_cancelled_from_a_draft_state_is_refused(self):
		fixture = json.loads(json.dumps(workflows()["COA AMB2"]))
		fixture["transitions"].append(
			dict(fixture["transitions"][0], state="Draft", action="Cancel", next_state="Cancelled")
		)
		with (
			mock.patch.object(frappe, "_", lambda m, *a, **k: m),
			mock.patch.object(frappe, "throw", lambda msg, *a, **k: (_ for _ in ()).throw(ValueError(msg))),
		):
			with self.assertRaises(ValueError):
				framework_workflow(fixture).validate_docstatus()

	def run_on_update(self, fixture, rows):
		"""The import's `update_default_workflow_status` on a COA AMB2 table holding `rows` (name, docstatus,
		state). -> {name: state} after, and the statements run."""
		db = sqlite3.connect(":memory:")
		db.execute(
			"create table `tabCOA AMB2` (name text, docstatus int, `workflow_state` text, modified text)"
		)
		db.executemany("insert into `tabCOA AMB2` values (?, ?, ?, 'unchanged')", rows)
		run = []

		def sql(query, values=None, **k):
			run.append(values)
			db.execute(query.replace("%s", "?"), values)

		with mock.patch.object(frappe, "db", mock.Mock(sql=sql)):
			framework_workflow(fixture).update_default_workflow_status()
		after = dict(db.execute("select name, `workflow_state` from `tabCOA AMB2`"))
		self.assertEqual({m for (m,) in db.execute("select modified from `tabCOA AMB2`")}, {"unchanged"})
		return after, run

	def test_the_import_now_sets_an_empty_state_at_docstatus_2_to_cancelled(self):
		"""It sets the FIRST state of each docstatus in the states table, to the rows of that docstatus whose state
		is empty, by one UPDATE (no Version, no Comment, `modified` not moved). Cancelled is the first (and only)
		state at docstatus 2. A row at docstatus 2 that already has a state keeps it; docstatus 1 has no state."""
		after, run = self.run_on_update(workflows()["COA AMB2"], ROWS)
		self.assertEqual(run, [("Draft", "0"), ("Cancelled", "2")])
		self.assertEqual(
			after,
			{
				"C2-0": "Draft",
				"C2-0E": "Draft",
				"C2-1": None,
				"C2-2E": "Cancelled",
				"C2-2B": "Cancelled",
				"C2-2D": "Draft",
				"C2-2A": "Approved",
			},
		)

	def test_before_this_item_the_import_left_them_empty(self):
		base = json.loads(json.dumps(workflows()["COA AMB2"]))
		base["states"] = base["states"][:-1]
		after, run = self.run_on_update(base, ROWS)
		self.assertEqual(run, [("Draft", "0")])
		self.assertEqual((after["C2-2E"], after["C2-2B"]), (None, ""))


if __name__ == "__main__":
	unittest.main()
