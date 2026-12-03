"""TASKS-427 item B.2 (decisions 481 and 478), DB-free: the two certificate workflows as the app ships them.

- `fixtures/workflow.json` carries both records exactly as ruled: every transition with its role, every condition
  empty, self approval allowed on every row except "Approve" (Pending Supervisor -> Approved).
- The share (Approved -> "Submit for Sales Approval" -> Certificate Shared, COA AMB only) is given to Sales Manager,
  Marketing Manager and Quality Manager; Quality User is no longer offered it (decision 478). Asked of Frappe's own
  workflow module, unchanged, over the fixture.
- Every Workflow State and Workflow Action Master the two workflows name is shipped, and is in the export filter of
  `hooks.py` (a re-export would otherwise write it out of the fixture); the state field of each certificate exists.
- What the app's own permissions give the roles of the share on COA AMB (nothing, for the two that are not
  Quality's: the site's permission set must), and what Frappe does with a fixture at a migrate (it imports it again,
  forced, every time)."""

import inspect
import json
import os
import unittest
from unittest import mock

import frappe

from amb_w_tds import hooks
from amb_w_tds.tests.test_identity_share_freeze_387 import FILLER, THIRD, approved_doc, as_sent, in_review
from amb_w_tds.tests.test_review_signature_reject_388 import (
	_throw,
	as_document,
	fixture_workflow,
	frappe_workflow,
	run,
)

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
QU, QM, SM, MM = "Quality User", "Quality Manager", "Sales Manager", "Marketing Manager"
SHARE = "Submit for Sales Approval"
SHARED = "Certificate Shared"

# (state, action, next state, role, self approval allowed): the letter's list, section 3, item B.2
COMMON = [
	("Draft", "Review", "Validated", QU, 1),
	("Validated", "Submit for Supervisor Approval", "Pending Supervisor", QM, 1),
	("Validated", "Approve (Quality)", "Pending Supervisor", QU, 1),
	("Pending Supervisor", "Approve", "Approved", QM, 0),
	("Pending Supervisor", "Reject", "Draft", QM, 1),
	("Pending Supervisor", "Return for correction", "Draft", QU, 1),
	("Pending Supervisor", "Return for correction", "Draft", QM, 1),
	("Approved", "Reject", "Draft", QM, 1),
	("Auto Approved", "Reopen", "Draft", QU, 1),
]
CUSTOMER_ONLY = [
	("Approved", SHARE, SHARED, SM, 1),
	("Approved", SHARE, SHARED, MM, 1),
	("Approved", SHARE, SHARED, QM, 1),
	(SHARED, "Cancel", "Cancelled", QM, 1),
]
RULED = {
	"COA AMB": ("submit_and_start_workflow_1", "workflow_state_1", COMMON + CUSTOMER_ONLY),
	"COA AMB2": ("submit_and_start_workflow", "workflow_state", COMMON),
}
# the docstatus each workflow gives its states
DOCSTATUS = {
	"COA AMB": {
		"Draft": "0",
		"Validated": "0",
		"Pending Supervisor": "0",
		"Approved": "0",
		SHARED: "1",
		"Auto Approved": "0",
		"Saved": "0",
		"Cancelled": "2",
	},
	"COA AMB2": {
		"Draft": "0",
		"Validated": "0",
		"Pending Supervisor": "0",
		"Approved": "0",
		"Auto Approved": "0",
		"Saved": "0",
		# TASKS-440 item H.2 (decision 535): no transition goes there; a Discard from Draft sets it (item H.1)
		"Cancelled": "2",
	},
}


def fixture(name):
	with open(os.path.join(PKG, "fixtures", name), encoding="utf-8") as f:
		return json.load(f)


def shipped():
	"""document type -> its Workflow record in the fixture (exactly one each)."""
	found = {}
	for record in fixture("workflow.json"):
		if record["document_type"] in RULED:
			assert record["document_type"] not in found, "two workflows for one certificate"
			found[record["document_type"]] = record
	return found


def rows(record):
	return [
		(t["state"], t["action"], t["next_state"], t["allowed"], t["allow_self_approval"])
		for t in record["transitions"]
	]


def export_filter(doctype):
	(entry,) = [f for f in hooks.fixtures if isinstance(f, dict) and f.get("doctype") == doctype]
	return entry["filters"]


class TestTheTwoWorkflowsAsRuled(unittest.TestCase):
	def test_both_records_are_shipped_under_their_names(self):
		records = shipped()
		self.assertEqual(sorted(records), ["COA AMB", "COA AMB2"])
		for doctype, (name, state_field, _rows) in RULED.items():
			record = records[doctype]
			# a Workflow is named by its `workflow_name` (autoname "field:workflow_name"); the import finds the
			# record to replace by `name`
			self.assertEqual((record["name"], record["workflow_name"]), (name, name))
			self.assertEqual(record["doctype"], "Workflow")
			self.assertEqual(record["workflow_state_field"], state_field)
			self.assertEqual((record["is_active"], record["docstatus"]), (1, 0))
			self.assertEqual((record["send_email_alert"], record["override_status"]), (0, 0))

	def test_every_transition_is_as_ruled_and_nothing_else_is_there(self):
		for doctype, (_name, _field, ruled) in RULED.items():
			with self.subTest(doctype):
				found = rows(shipped()[doctype])
				self.assertEqual(sorted(found), sorted(ruled))
				self.assertEqual(len(found), len(set(found)))  # no row twice

	def test_every_condition_is_empty(self):
		for doctype, record in shipped().items():
			for t in record["transitions"]:
				self.assertIn(t.get("condition"), (None, ""), (doctype, t["action"]))
				self.assertFalse(t.get("transition_tasks"), (doctype, t["action"]))

	def test_self_approval_is_allowed_on_every_row_but_the_approve(self):
		for doctype, record in shipped().items():
			refused = [
				(t["state"], t["action"], t["next_state"])
				for t in record["transitions"]
				if not t["allow_self_approval"]
			]
			self.assertEqual(refused, [("Pending Supervisor", "Approve", "Approved")], doctype)
			for t in record["transitions"]:
				self.assertIn(t["allow_self_approval"], (0, 1))

	def test_the_share_is_given_to_sales_the_director_and_the_quality_manager(self):
		"""Decision 478: Sales Manager, Marketing Manager, Quality Manager; Quality User removed."""
		share = [t for t in shipped()["COA AMB"]["transitions"] if t["action"] == SHARE]
		self.assertEqual([t["allowed"] for t in share], [SM, MM, QM])
		for t in share:
			self.assertEqual((t["state"], t["next_state"]), ("Approved", SHARED))
		self.assertFalse(
			[t for t in shipped()["COA AMB2"]["transitions"] if t["action"] in (SHARE, "Cancel")]
		)
		# TASKS-440 item H.2 (decision 535): COA AMB2 has the state Cancelled (docstatus 2), with no transition
		self.assertFalse([s for s in shipped()["COA AMB2"]["states"] if s["state"] == SHARED])

	def test_the_states_and_their_docstatus(self):
		for doctype, record in shipped().items():
			with self.subTest(doctype):
				found = {}
				for s in record["states"]:
					self.assertEqual(found.setdefault(s["state"], s["doc_status"]), s["doc_status"])
					self.assertFalse(s.get("update_field"))
				self.assertEqual(found, DOCSTATUS[doctype])
				self.assertEqual(record["states"][0]["state"], "Draft")  # the state of a new certificate
				used = {t["state"] for t in record["transitions"]} | {
					t["next_state"] for t in record["transitions"]
				}
				self.assertLessEqual(used, set(found))

	def test_frappes_own_check_of_a_workflow_accepts_both(self):
		"""`Workflow.validate` runs when the fixture is imported (a fixture is imported as data: nothing is skipped)."""
		from frappe.workflow.doctype.workflow.workflow import Workflow

		for doctype in RULED:
			with mock.patch.object(frappe, "throw", _throw), mock.patch.object(frappe, "_", lambda s: s):
				Workflow.validate_docstatus(fixture_workflow(doctype))


class TestWhatTheTwoWorkflowsNeedIsShipped(unittest.TestCase):
	def needed(self):
		states, actions = set(), set()
		for record in shipped().values():
			states |= {s["state"] for s in record["states"]}
			states |= {t[0] for t in rows(record)} | {t[2] for t in rows(record)}
			actions |= {t[1] for t in rows(record)}
		return states, actions

	def test_the_names_the_letter_asks_about_are_among_them(self):
		states, actions = self.needed()
		self.assertLessEqual({SHARED, "Auto Approved", "Cancelled", "Pending Supervisor", "Saved"}, states)
		self.assertLessEqual(
			{"Return for correction", SHARE, "Reopen", "Cancel", "Approve (Quality)"}, actions
		)

	def test_every_state_and_action_is_a_shipped_record(self):
		states, actions = self.needed()
		shipped_states = {r["name"]: r for r in fixture("workflow_state.json")}
		shipped_actions = {r["name"]: r for r in fixture("workflow_action_master.json")}
		self.assertLessEqual(states, set(shipped_states))
		self.assertLessEqual(actions, set(shipped_actions))
		for name, record in shipped_states.items():
			self.assertEqual((record["doctype"], record["workflow_state_name"]), ("Workflow State", name))
		for name, record in shipped_actions.items():
			self.assertEqual(
				(record["doctype"], record["workflow_action_name"]), ("Workflow Action Master", name)
			)

	def test_the_export_filter_of_the_hooks_keeps_them_all(self):
		"""A `bench export-fixtures` writes only what the filters select: a name missing there leaves the fixture."""
		states, actions = self.needed()
		((field, operator, names),) = export_filter("Workflow State")
		self.assertEqual((field, operator), ("name", "in"))
		self.assertLessEqual(states, set(names))
		((field, operator, names),) = export_filter("Workflow Action Master")
		self.assertEqual((field, operator), ("name", "in"))
		self.assertLessEqual(actions, set(names))
		((field, operator, doctypes),) = export_filter("Workflow")
		self.assertEqual((field, operator), ("document_type", "in"))
		self.assertLessEqual(set(RULED), set(doctypes))

	def test_the_state_field_of_each_certificate_exists(self):
		"""COA AMB's is a Custom Field of the app's fixture; without the field `Workflow.on_update` would make one."""
		custom = {(r["dt"], r["fieldname"]): r for r in fixture("custom_field.json")}
		for doctype, (_name, state_field, _rows) in RULED.items():
			with open(
				os.path.join(
					PKG,
					"amb_w_tds",
					"doctype",
					doctype.lower().replace(" ", "_"),
					doctype.lower().replace(" ", "_") + ".json",
				),
				encoding="utf-8",
			) as f:
				own = {df["fieldname"] for df in json.load(f)["fields"]}
			self.assertTrue(state_field in own or (doctype, state_field) in custom, doctype)
			if (doctype, state_field) in custom:
				field = custom[(doctype, state_field)]
				self.assertEqual((field["fieldtype"], field["options"]), ("Link", "Workflow State"))
				self.assertEqual(field["allow_on_submit"], 1)


class TestWhoIsOfferedTheShare(unittest.TestCase):
	"""Frappe's `get_transitions` (the form's Actions menu, and what `apply_workflow` accepts), over the fixture."""

	def offered(self, roles, before=None, doctype="COA AMB"):
		with frappe_workflow(roles) as wf:
			return sorted(
				t["action"] for t in wf.get_transitions(as_document(doctype, before or approved_doc()))
			)

	def test_each_role_on_an_approved_customer_certificate(self):
		self.assertEqual(self.offered((SM,)), [SHARE])
		self.assertEqual(self.offered((MM,)), [SHARE])
		self.assertEqual(self.offered((QM,)), ["Reject", SHARE])
		self.assertEqual(
			self.offered((QU,)), []
		)  # decision 478: the inspector's role is not offered the share
		self.assertEqual(self.offered(("Quality Inspector", "System Manager", "All")), [])

	def test_a_user_with_several_of_the_roles_is_offered_it_once_per_row_and_it_runs_once(self):
		"""`apply_workflow` takes one of the rows of that action; all three lead to the same state."""
		with frappe_workflow((SM, MM, QM)) as wf:
			found = [
				t for t in wf.get_transitions(as_document("COA AMB", approved_doc())) if t["action"] == SHARE
			]
		self.assertEqual({t["next_state"] for t in found}, {SHARED})
		self.assertEqual(len(found), 3)

	def test_the_share_is_offered_in_no_other_state(self):
		for state in ("Draft", "Validated", "Pending Supervisor", SHARED, "Auto Approved", "Saved"):
			before = approved_doc(workflow_state_1=state)
			self.assertNotIn(SHARE, self.offered((SM, MM, QM, QU), before), state)

	def test_the_internal_certificate_offers_no_share(self):
		before = in_review("COA AMB2")
		before.update(workflow_state="Approved")
		self.assertEqual(self.offered((SM, MM, QM, QU), before, "COA AMB2"), ["Reject"])

	def test_a_direct_submit_by_a_role_without_the_row_is_refused_by_frappe(self):
		"""`frappe.client.submit` runs Frappe's `validate_workflow`: the move needs a row for one of the user's roles."""

		def submit(roles, user):
			d = as_sent("COA AMB", approved_doc(), state=SHARED, docstatus=1)
			d.__dict__["_action"] = "submit"
			d._doc_before_save = as_document("COA AMB", approved_doc())
			return run(d, workflow_roles=roles, user=user)

		self.assertIsNone(submit((SM,), THIRD))
		self.assertIsNone(submit((MM,), THIRD))
		self.assertIsNone(submit((QM,), THIRD))
		self.assertIn(
			"transition not allowed from Approved to Certificate Shared", submit((QU,), THIRD) or ""
		)
		# and the rule of item B.1 holds whatever the role: a filler does not share
		self.assertIn("cannot be shared by you", submit((SM, MM, QM), FILLER) or "")

	def test_only_the_approve_asks_for_another_person_than_the_owner(self):
		"""Frappe's `has_approval_access`: the document's owner is refused where self approval is off."""
		from frappe.model.workflow import has_approval_access

		record = shipped()["COA AMB"]
		owner = frappe._dict(owner=FILLER)
		for t in record["transitions"]:
			expected = not (t["action"] == "Approve" and t["next_state"] == "Approved")
			self.assertEqual(bool(has_approval_access(FILLER, owner, t)), expected, t["action"])
			self.assertTrue(has_approval_access(THIRD, owner, t))


class TestWhatTheAppsPermissionsGiveTheShareRoles(unittest.TestCase):
	"""The workflow's share is `apply_workflow` -> `doc.submit()`: Frappe asks Read (`get_transitions`), Write (`_save`)
	and Submit (`check_docstatus_transition`) of the certificate type. A role of the share row without them is offered
	nothing and can share nothing."""

	def test_frappe_asks_read_write_and_submit(self):
		import frappe.model.workflow as wf
		from frappe.model.document import Document

		self.assertIn('doc.check_permission("read")', inspect.getsource(wf.get_transitions))
		self.assertIn("doc.submit()", inspect.getsource(wf.apply_workflow))
		self.assertIn('self.check_permission("write", "save")', inspect.getsource(Document._save))
		self.assertIn(
			'self.check_permission("submit")', inspect.getsource(Document.check_docstatus_transition)
		)

	def test_the_doctype_gives_them_to_the_quality_manager_only(self):
		with open(
			os.path.join(PKG, "amb_w_tds", "doctype", "coa_amb", "coa_amb.json"), encoding="utf-8"
		) as f:
			permissions = {p["role"]: p for p in json.load(f)["permissions"] if not p.get("permlevel")}
		self.assertEqual(sorted(permissions), ["Quality Inspector", QM, "System Manager"])
		self.assertEqual([permissions[QM].get(p) for p in ("read", "write", "submit")], [1, 1, 1])
		# Sales Manager and Marketing Manager have no row: on a site without permission rows of its own for COA AMB
		# they are not offered the share; the sites carry their own rows (Role Permission Manager), which must
		# give the two roles Read, Write and Submit
		self.assertNotIn(SM, permissions)
		self.assertNotIn(MM, permissions)

	def test_the_app_ships_no_custom_permission_row_for_the_customer_certificate(self):
		"""One shipped row would replace the DocType's rows on a site that has none of its own; not asked for."""
		self.assertEqual([r for r in fixture("custom_docperm.json") if r.get("parent") == "COA AMB"], [])


class TestWhatAMigrateDoesWithTheFixture(unittest.TestCase):
	"""The statements of the reply about a site whose workflow differs, pinned on Frappe's source as installed."""

	def source(self, *path):
		"""A module of the installed Frappe as text (two of them cannot be imported without a site)."""
		with open(os.path.join(os.path.dirname(frappe.__file__), *path), encoding="utf-8") as f:
			return f.read()

	def test_a_fixture_is_imported_again_at_every_migrate_whatever_its_stamp(self):
		self.assertIn("import_doc(file_path, sort=True)", self.source("utils", "fixtures.py"))
		forced = self.source("core", "doctype", "data_import", "data_import.py")
		self.assertIn(
			"import_file_by_path(\n\t\t\t\tf, data_import=True, force=True, pre_process=pre_process, reset_permissions=True\n",
			forced,
		)
		# `force` skips the comparison of the `modified` stamps
		self.assertIn(
			"\t\t\tif not force and db_modified_timestamp:\n", self.source("modules", "import_file.py")
		)

	def test_the_stored_record_is_deleted_whole_and_inserted_from_the_file(self):
		source = self.source("modules", "import_file.py")
		self.assertIn(
			"\tif frappe.db.exists(doc.doctype, doc.name):\n\t\tdelete_old_doc(doc, reset_permissions)\n",
			source,
		)
		self.assertIn("\tdoc.insert()\n", source)
		# imported as data: `validate` and `on_update` of the Workflow run
		self.assertIn("\tif not data_import:\n\t\tdoc.flags.ignore_validate = True\n", source)
		self.assertIn(
			"frappe.delete_doc(doc.doctype, doc.name, force=1, ignore_doctypes=ignore, for_reload=True)",
			source,
		)

	def test_what_the_workflow_itself_does_when_it_is_saved(self):
		from frappe.workflow.doctype.workflow.workflow import Workflow

		self.assertIn("self.set_active()", inspect.getsource(Workflow.validate))
		self.assertIn("WHERE `document_type`=%s", inspect.getsource(Workflow.set_active))
		self.assertIn("self.update_default_workflow_status()", inspect.getsource(Workflow.on_update))
		# only documents with NO state get one; a document that sits in a state is not touched
		self.assertIn(
			"WHERE ifnull(`{self.workflow_state_field}`, '') = ''",
			inspect.getsource(Workflow.update_default_workflow_status),
		)


if __name__ == "__main__":
	unittest.main()
