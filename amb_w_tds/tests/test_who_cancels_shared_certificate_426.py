"""TASKS-426 item F (decision 455), DB-free: a Quality Manager cancels a shared customer certificate, with the reason.

- The workflow and the permission agree in the app: every role the COA AMB workflow gives an action that cancels
  holds Cancel in the DocType's own permissions. The fixture of custom permissions ships NO row for COA AMB (a
  single shipped row would replace the standard rows on a site that has none of its own).
- The reason of decision 446 stays mandatory, for the Quality Manager too.
- F.3: `release_preview.not_allowed` names the right a user lacks (the workflow's role, or the permission of the
  certificate type); `for_action` carries it to the form, which then shows it and asks no reason (under node,
  skipped without node); `withdraw` refuses with the same sentence, before any reason is judged."""

import csv
import json
import os
import shutil
import unittest
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds.api import release_preview as api
from amb_w_tds.tests import test_withdrawal_reason_425 as item_d
from amb_w_tds.tests.test_withdrawal_reason_425 import REASON, Endpoint, stored, workflows

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QM = ("Quality Manager", "Quality User")
SM = ("System Manager",)
NO_ROLE = "the workflow gives the action Cancel to the role Quality Manager, and your user does not hold it"
NO_CANCEL = "your user does not hold the Cancel permission on COA AMB, which this action needs"
NO_WRITE = "your user does not hold the Write permission on"


def doctype_permissions(folder):
	with open(os.path.join(PKG, "amb_w_tds", "doctype", folder, folder + ".json"), encoding="utf-8") as f:
		return {row["role"]: row for row in json.load(f)["permissions"] if not row.get("permlevel")}


def shared(permissions=None):
	doc = stored("COA AMB", "Certificate Shared", docstatus=1)
	if permissions is not None:
		doc.permissions = set(permissions)
	return doc


class TestTheWorkflowAndThePermissionAgree(unittest.TestCase):
	def test_quality_manager_holds_cancel_on_the_customer_certificate(self):
		row = doctype_permissions("coa_amb")["Quality Manager"]
		self.assertEqual((row["cancel"], row["submit"], row["amend"], row["write"]), (1, 1, 1, 1))
		self.assertEqual(row["delete"], 0)  # nothing else was widened

	def test_every_role_the_workflow_lets_cancel_holds_the_cancel_permission(self):
		flow = workflows()["COA AMB"]
		cancelled = {s["state"] for s in flow["states"] if int(s["doc_status"]) == 2}
		roles = {t["allowed"] for t in flow["transitions"] if t["next_state"] in cancelled}
		self.assertEqual(roles, {"Quality Manager"})
		permissions = doctype_permissions("coa_amb")
		for role in roles:
			self.assertEqual(permissions[role]["cancel"], 1, role)

	def test_the_other_rows_are_as_they_were(self):
		permissions = doctype_permissions("coa_amb")
		self.assertEqual(sorted(permissions), ["Quality Inspector", "Quality Manager", "System Manager"])
		self.assertEqual(permissions["System Manager"]["cancel"], 1)
		self.assertEqual(permissions["Quality Inspector"]["cancel"], 0)

	def test_the_three_rows_whole(self):
		"""Review of TASKS-426 (R5): every right of every row, so that "nothing else changed" is pinned. Against
		the rows before this task, the one difference is Quality Manager's cancel."""
		every = "read write create delete submit cancel amend print email export import report share".split()

		def row(role, held):
			return dict({right: int(right in held.split()) for right in every}, role=role)

		self.assertEqual(
			doctype_permissions("coa_amb"),
			{
				"System Manager": row(
					"System Manager",
					"read write create delete submit cancel amend print email export report share",
				),
				"Quality Manager": row(
					"Quality Manager", "read write create submit cancel amend print email export report share"
				),
				"Quality Inspector": row("Quality Inspector", "read write create print report"),
			},
		)
		with open(
			os.path.join(PKG, "amb_w_tds", "doctype", "coa_amb", "coa_amb.json"), encoding="utf-8"
		) as f:
			self.assertEqual(len(json.load(f)["permissions"]), 3)  # and no row at another level

	def test_the_fixture_of_custom_permissions_ships_no_row_for_the_customer_certificate(self):
		"""A site's custom rows for a DocType replace the DocType's own. The app ships none for COA AMB: one shipped
		row would, on a site without rows of its own, leave that row as the only permission of the certificate."""
		with open(os.path.join(PKG, "fixtures", "custom_docperm.json"), encoding="utf-8") as f:
			parents = [row["parent"] for row in json.load(f)]
		self.assertNotIn("COA AMB", parents)


class TestTheRightThatIsMissing(unittest.TestCase):
	def test_a_quality_manager_with_the_cancel_permission_lacks_nothing(self):
		with Endpoint(shared(), roles=QM) as e:
			self.assertIsNone(api.not_allowed(e.doc, "Cancel"))
			self.assertIsNone(api.not_allowed(e.doc, None))

	def test_a_quality_manager_without_the_cancel_permission_is_told_so(self):
		"""The site of the TASKS-425 run: the workflow's role, and no Cancel on the certificate type."""
		with Endpoint(shared({"read", "write", "submit", "amend"}), roles=QM) as e:
			for action in ("Cancel", None):
				sentence = api.not_allowed(e.doc, action)
				self.assertIn(NO_CANCEL, sentence)
				self.assertIn("COA AMB COA-1:", sentence)
				self.assertIn("Role Permission Manager", sentence)
				self.assertIn("Nothing was changed", sentence)

	def test_a_system_manager_alone_is_told_the_workflows_role(self):
		with Endpoint(shared(), roles=SM) as e:
			sentence = api.not_allowed(e.doc, "Cancel")
			self.assertIn(NO_ROLE, sentence)
			self.assertNotIn("permission on", sentence)  # one right is named: the first the framework asks
			# a plain cancel asks no workflow role: the permission alone decides, as in the framework
			self.assertIsNone(api.not_allowed(e.doc, None))

	def test_neither_right(self):
		with Endpoint(shared({"read"}), roles=("Quality Inspector",)) as e:
			self.assertIn(NO_ROLE, api.not_allowed(e.doc, "Cancel"))
			# a plain cancel asks no role; of the two permissions the first the framework asks is named
			self.assertIn(f"{NO_WRITE} COA AMB", api.not_allowed(e.doc, None))

	def test_a_cancel_needs_write_and_then_cancel_and_the_first_one_missing_is_named(self):
		"""Review of TASKS-426 (R1): the framework's cancel is a save: it asks Write, then Cancel. A user who holds
		Cancel without Write is told so before any reason is asked, not refused by the framework afterwards."""
		for action in ("Cancel", None):
			with self.subTest(action=action):
				with Endpoint(shared({"read", "cancel"}), roles=QM) as e:
					sentence = api.not_allowed(e.doc, action)
					self.assertIn(f"{NO_WRITE} COA AMB, which this action needs", sentence)
					self.assertNotIn("Cancel permission", sentence)
				with Endpoint(shared({"read"}), roles=QM) as e:
					self.assertIn(
						f"{NO_WRITE} COA AMB", api.not_allowed(e.doc, action)
					)  # Write is asked first
				with Endpoint(shared({"read", "write"}), roles=QM) as e:
					self.assertIn(NO_CANCEL, api.not_allowed(e.doc, action))
				with Endpoint(shared({"read", "write", "cancel"}), roles=QM) as e:
					self.assertIsNone(api.not_allowed(e.doc, action))

	def test_the_role_is_asked_for_the_stored_state_only(self):
		"""Review of TASKS-426 (R8): a role that holds the action from another state does not hold it from this one,
		and the sentence names the roles of the stored state only. A stand-in workflow: the shipped ones give Reject
		to one role from every state."""
		flow = frappe._dict(
			states=[
				frappe._dict(state=s, doc_status="0") for s in ("Draft", "Pending Supervisor", "Approved")
			],
			transitions=[
				frappe._dict(
					state="Pending Supervisor", action="Reject", next_state="Draft", allowed="Quality User"
				),
				frappe._dict(
					state="Approved", action="Reject", next_state="Draft", allowed="Quality Manager"
				),
			],
		)
		with Endpoint(stored("COA AMB2", "Approved"), roles=("Quality User",)) as e:
			with mock.patch.object(api, "_workflow", lambda doctype: flow):
				sentence = api.not_allowed(e.doc, "Reject")
				self.assertIn("gives the action Reject to the role Quality Manager, and your user", sentence)
				e.roles[:] = ["Quality Manager"]
				self.assertIsNone(api.not_allowed(e.doc, "Reject"))

	def test_the_reject_of_an_approved_certificate_needs_the_role_and_write(self):
		for doctype in item_d.BOTH:
			with self.subTest(doctype=doctype):
				with Endpoint(stored(doctype, "Approved"), roles=QM) as e:
					self.assertIsNone(api.not_allowed(e.doc, "Reject"))
					e.doc.permissions = {"read", "cancel"}  # Cancel is not what a Reject needs
					self.assertIn(f"{NO_WRITE} {doctype}", api.not_allowed(e.doc, "Reject"))
				with Endpoint(stored(doctype, "Approved"), roles=("Quality User",)) as e:
					self.assertIn(
						"the workflow gives the action Reject to the role Quality Manager",
						api.not_allowed(e.doc, "Reject"),
					)

	def test_it_reads_only_and_gives_no_right(self):
		with Endpoint(shared({"read"}), roles=SM) as e:
			api.not_allowed(e.doc, "Cancel")
			api.not_allowed(e.doc, None)
		self.assertEqual((e.asked, e.applied), ([], []))
		e.doc.cancel.assert_not_called()


class TestWhatTheFormIsTold(unittest.TestCase):
	def test_a_withdrawal_carries_the_missing_right_or_none(self):
		with Endpoint(shared(), roles=QM):
			answer = api.for_action("COA AMB", "COA-1", "Cancel")
			self.assertEqual((answer["kind"], answer["not_allowed"]), ("withdrawal", None))
		with Endpoint(shared({"read", "write", "submit", "amend"}), roles=QM):
			answer = api.for_action("COA AMB", "COA-1", "Cancel")
			self.assertEqual(answer["kind"], "withdrawal")
			self.assertIn(NO_CANCEL, answer["not_allowed"])

	def test_a_system_manager_alone_is_told_the_workflows_role(self):
		"""Review of TASKS-426 (R4): the acceptance case of item F.4, through the call the form makes."""
		with Endpoint(shared(), roles=SM):
			answer = api.for_action("COA AMB", "COA-1", "Cancel")
			self.assertEqual((answer["kind"], answer["action"]), ("withdrawal", "Cancel"))
			self.assertIn(NO_ROLE, answer["not_allowed"])
		for doctype in item_d.BOTH:
			with self.subTest(doctype=doctype), Endpoint(stored(doctype, "Approved"), roles=SM):
				answer = api.for_action(doctype, "COA-1", "Reject")
				self.assertEqual(answer["kind"], "withdrawal")
				self.assertIn(
					"the workflow gives the action Reject to the role Quality Manager, and your user does not hold it",
					answer["not_allowed"],
				)

	def test_a_user_who_is_refused_gets_the_sentence_and_nothing_of_the_lot(self):
		"""Review of TASKS-426 (R11): the right is judged first; the lot app's preview is not run for a refused user
		(no lot, no records, no Error Log from a preview that faults)."""
		for doc, roles in ((shared(), SM), (shared({"read", "cancel"}), QM), (shared({"read", "write"}), QM)):
			with Endpoint(doc, roles=roles, preview=KeyError("level")) as e:
				answer = api.for_action("COA AMB", "COA-1", "Cancel")
				self.assertEqual(
					sorted(answer), ["action", "doctype", "kind", "name", "not_allowed"], sorted(answer)
				)
				self.assertEqual(
					(answer["doctype"], answer["name"], answer["kind"], answer["action"]),
					("COA AMB", "COA-1", "withdrawal", "Cancel"),
				)
				self.assertEqual(answer["not_allowed"], api.not_allowed(doc, "Cancel"))
				self.assertEqual(e.asked, [])
				e.fake.log_error.assert_not_called()
		with Endpoint(shared(), roles=QM) as e:  # a user who may: the preview is the lot app's, as before
			answer = api.for_action("COA AMB", "COA-1", "Cancel")
			self.assertEqual((len(answer["records"]), answer["not_allowed"], len(e.asked)), (3, None, 1))

	def test_an_action_that_is_no_withdrawal_is_not_judged_here(self):
		with Endpoint(stored("COA AMB", "Pending Supervisor"), roles=SM):
			for action in ("Reject", "Return for correction"):
				self.assertNotIn("not_allowed", api.for_action("COA AMB", "COA-1", action))


class TestTheCallAnswersTheSameSentence(unittest.TestCase):
	def refused(self, doc, roles, action, reason=REASON):
		with Endpoint(doc, roles=roles) as e:
			expected = api.not_allowed(doc, action)
			with self.assertRaises(frappe.PermissionError) as refused:
				api.withdraw(doc.doctype, "COA-1", action, reason)
		self.assertEqual(str(refused.exception), expected)
		self.assertEqual(e.applied, [])
		doc.cancel.assert_not_called()
		return str(refused.exception)

	def test_without_the_cancel_permission(self):
		for action in ("Cancel", None):
			self.assertIn(NO_CANCEL, self.refused(shared({"read", "write", "submit"}), QM, action))

	def test_without_the_workflows_role(self):
		self.assertIn(NO_ROLE, self.refused(shared(), SM, "Cancel"))

	def test_without_the_write_permission_a_holder_of_cancel_is_refused_here_too(self):
		"""Review of TASKS-426 (R1)."""
		for action in ("Cancel", None):
			self.assertIn(f"{NO_WRITE} COA AMB", self.refused(shared({"read", "cancel"}), QM, action))

	def test_the_right_is_named_before_a_reason_is_asked(self):
		for reason in (None, "", "  "):
			self.assertIn(NO_CANCEL, self.refused(shared({"read", "write"}), QM, "Cancel", reason=reason))

	def test_the_thrown_sentence_is_escaped(self):
		"""Review of TASKS-426 (R13): the desk shows a thrown message as markup. `for_action` answers the sentence
		as it is (the forms escape it); `withdraw` throws it escaped."""
		doc = stored("COA AMB", "Certificate Shared", docstatus=1, name="COA-<b>1</b>")
		doc.permissions = {"read", "write"}
		with Endpoint(doc, roles=QM):
			plain = api.for_action("COA AMB", doc.name, "Cancel")["not_allowed"]
			self.assertIn("COA AMB COA-<b>1</b>: your user", plain)
			with self.assertRaises(frappe.PermissionError) as refused:
				api.withdraw("COA AMB", doc.name, "Cancel", REASON)
		self.assertIn("COA AMB COA-&lt;b&gt;1&lt;/b&gt;: your user", str(refused.exception))
		self.assertNotIn("<", str(refused.exception))
		doc.cancel.assert_not_called()

	def test_with_both_rights_the_reason_is_still_mandatory(self):
		"""Decision 446 is not weakened: a Quality Manager who may cancel is refused without a reason."""
		for action in ("Cancel", None):
			with Endpoint(shared(), roles=QM) as e:
				with self.assertRaises(frappe.ValidationError) as refused:
					api.withdraw("COA AMB", "COA-1", action, " ")
				self.assertIn("A reason is required", str(refused.exception))
				self.assertEqual(e.applied, [])
				e.doc.cancel.assert_not_called()

	def test_with_both_rights_and_a_reason_the_cancel_is_run(self):
		with Endpoint(shared(), roles=QM) as e:
			self.assertEqual(api.withdraw("COA AMB", "COA-1", "Cancel", REASON), "applied")
			self.assertEqual(e.applied, [({"doctype": "COA AMB", "name": "COA-1"}, "Cancel", REASON)])

	def test_the_servers_rule_without_a_reason_is_what_it_was(self):
		refusal, _site = item_d.run(item_d.cancelled(), item_d.CANCEL)
		self.assertIn(item_d.NEEDS, refusal)
		self.assertTrue(callable(rules.refuse_withdrawal_without_reason))


# ---------------------------------------------------------------------------------------------------------------
# the two forms, under node (the runner of item D)
# ---------------------------------------------------------------------------------------------------------------
SENTENCE = "COA AMB COA-1: your user does not hold the Cancel permission <b>x</b>"


class FormBase(item_d.FormBase):
	def test_a_user_who_would_be_refused_is_told_and_no_reason_is_asked(self):
		out = self.form(self.withdrawal(not_allowed=SENTENCE), action="Cancel", press="primary", typed=REASON)
		self.assertEqual(out["dialogs"], [])  # the reason dialog is not opened
		self.assertEqual(len(out["calls"]), 1)  # only the question; nothing is run
		self.assertEqual((out["resolved"], out["unfreeze"], out["reloads"]), (False, 1, 0))
		self.assertIsNone(out["selected"])
		(message,) = out["messages"]
		self.assertEqual(message["title"], "Not permitted")
		self.assertEqual(
			message["message"],
			"COA AMB COA-1: your user does not hold the Cancel permission &lt;b&gt;x&lt;/b&gt;",
		)

	def test_the_sentence_alone_is_enough_for_the_form(self):
		"""Review of TASKS-426 (R11): the answer for a refused user carries no lot and no records."""
		answer = {"doctype": self.DOCTYPE, "name": "COA-1", "kind": "withdrawal", "action": "Cancel"}
		out = self.form(dict(answer, not_allowed=SENTENCE), action="Cancel", press="primary", typed=REASON)
		self.assertEqual((out["dialogs"], len(out["calls"]), len(out["messages"])), ([], 1, 1))
		self.assertEqual(out["messages"][0]["title"], "Not permitted")

	def test_a_user_who_may_gets_the_reason_dialog_as_before(self):
		for value in (None, ""):
			out = self.form(self.withdrawal(not_allowed=value), action="Cancel")
			self.assertEqual((len(out["dialogs"]), out["shown"], out["messages"]), (1, True, []))


# the inherited tests of item D run in its own module; here only the two of this item
for _name in [n for n in dir(item_d.FormBase) if n.startswith("test_")]:
	setattr(FormBase, _name, None)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmbForm(FormBase, unittest.TestCase):
	FOLDER, DOCTYPE = "coa_amb", "COA AMB"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmb2Form(FormBase, unittest.TestCase):
	FOLDER, DOCTYPE = "coa_amb2", "COA AMB2"


class TestSpanishByTranslation(unittest.TestCase):
	def test_the_two_sentences_and_the_title_have_their_spanish(self):
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf8", newline="") as f:
			spanish = {row[0]: row[1] for row in csv.reader(f) if row}
		with Endpoint(shared({"read"}), roles=SM) as e:
			seen = []
			with mock.patch.object(api, "_", lambda s: seen.append(s) or s):
				api.not_allowed(e.doc, "Cancel")
				api.not_allowed(e.doc, None)
		sentences = [s for s in seen if "{0}" in s]
		self.assertEqual(len(sentences), 2)
		for source in [*sentences, "Not permitted"]:
			self.assertTrue(spanish.get(source), source)
			self.assertNotEqual(spanish[source], source)


if __name__ == "__main__":
	unittest.main()
