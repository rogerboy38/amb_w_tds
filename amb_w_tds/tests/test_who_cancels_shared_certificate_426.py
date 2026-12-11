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
# TASKS-427 item B.3 (decision 463)
NO_QUALITY_MANAGER = "needs the role Quality Manager, and your user does not hold it"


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
		# TASKS-500 item A5: the two rows of the share's Sales roles came after this task
		self.assertEqual(
			sorted(permissions),
			["Marketing Manager", "Quality Inspector", "Quality Manager", "Sales Manager", "System Manager"],
		)
		self.assertEqual(permissions["System Manager"]["cancel"], 1)
		self.assertEqual(permissions["Quality Inspector"]["cancel"], 0)

	def test_the_five_rows_whole(self):
		"""Review of TASKS-426 (R5): every right of every row, so that "nothing else changed" is pinned. Against
		the rows before TASKS-426, its one difference is Quality Manager's cancel; TASKS-500 item A5 adds the two
		Sales rows (Read, Write, Submit)."""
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
				# TASKS-500 item A5 (owner's ruling 5): the share's two Sales roles, Read, Write and Submit only
				"Sales Manager": row("Sales Manager", "read write submit"),
				"Marketing Manager": row("Marketing Manager", "read write submit"),
			},
		)
		with open(
			os.path.join(PKG, "amb_w_tds", "doctype", "coa_amb", "coa_amb.json"), encoding="utf-8"
		) as f:
			self.assertEqual(len(json.load(f)["permissions"]), 5)  # and no row at another level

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
			# a plain cancel asks no workflow role; since TASKS-427 item B.3 (decision 463) it asks for the role
			# Quality Manager all the same (it used to pass: the permission alone decided)
			self.assertIn(NO_QUALITY_MANAGER, api.not_allowed(e.doc, None))

	def test_neither_right(self):
		with Endpoint(shared({"read"}), roles=("Quality Inspector",)) as e:
			self.assertIn(NO_ROLE, api.not_allowed(e.doc, "Cancel"))
			# a plain cancel asks no workflow role; TASKS-427 item B.3: the role Quality Manager is asked before the
			# permissions (it was the Write permission that was named here)
			self.assertIn(NO_QUALITY_MANAGER, api.not_allowed(e.doc, None))
			e.roles = ["Quality Manager"]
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


class TestNoMessageOfTheFrameworkBesideTheSentence(unittest.TestCase):
	"""Site run of TASKS-426 (defect 1, item F.3): in the browser the sentence never showed. `not_allowed` asked
	`doc.has_permission`, which makes the framework add a message of its own (an empty one) to the response; the
	desk shows the server's messages after the call's callback and empties the message box first, so the form's
	sentence was replaced by an empty box. The right is now asked without the framework's message."""

	REFUSED = (
		("no Cancel", {"read", "write", "submit", "amend"}, QM),
		("no Write", {"read", "cancel"}, QM),
		("neither", {"read"}, QM),
		("no role of the workflow", None, SM),
	)

	def test_the_stand_in_prints_as_the_framework_does(self):
		"""The model is honest: the printing question adds one (empty) message for a refused user, the
		non-printing one adds none, and both give the same answer; a user who holds the right gets no message."""
		doc = shared({"read", "write"})
		self.assertIs(doc.has_permission("cancel"), False)
		self.assertEqual(doc.messages, [{"message": "", "title": "Message"}])
		doc = shared({"read", "write"})
		self.assertIs(item_d.framework_has_permission("COA AMB", "cancel", doc, print_logs=False), False)
		self.assertEqual(doc.messages, [])
		self.assertIs(doc.has_permission("write"), True)
		self.assertEqual(doc.messages, [])

	def test_the_framework_is_what_the_stand_in_says(self):
		"""Read from the installed framework, no site needed: `Document.has_permission` cannot be asked not to
		print; `frappe.permissions.has_permission` takes `print_logs` (default True) and is wrapped by the decorator
		that prints for a refused user."""
		import inspect

		import frappe.permissions
		from frappe.model.document import Document

		self.assertEqual(
			list(inspect.signature(Document.has_permission).parameters)[1:], ["permtype", "debug", "user"]
		)
		parameters = inspect.signature(frappe.permissions.has_permission).parameters
		self.assertIs(parameters["print_logs"].default, True)
		self.assertEqual(list(parameters)[:3], ["doctype", "ptype", "doc"])
		self.assertIn(
			"@print_has_permission_check_logs\ndef has_permission(", inspect.getsource(frappe.permissions)
		)
		printer = inspect.getsource(frappe.permissions.print_has_permission_check_logs)
		self.assertIn('print_logs = kwargs.get("print_logs", True)', printer)
		self.assertIn("if not result and self_perm_check and print_logs:\n\t\t\tmsgprint(", printer)

	def test_the_answer_for_a_refused_user_comes_with_no_server_message(self):
		for case, permissions, roles in self.REFUSED:
			for action in ("Cancel", None) if roles is QM else ("Cancel",):
				with self.subTest(case=case, action=action), Endpoint(shared(permissions), roles=roles) as e:
					answer = api.for_action("COA AMB", "COA-1", action)
					self.assertTrue(answer["not_allowed"])
					self.assertEqual(e.fake.message_log, [])

	def test_the_answer_for_a_user_who_may_comes_with_none_either(self):
		with Endpoint(shared(), roles=QM) as e:
			self.assertIsNone(api.for_action("COA AMB", "COA-1", "Cancel")["not_allowed"])
			self.assertEqual(e.fake.message_log, [])

	def test_the_reject_of_an_approved_certificate_too(self):
		for doctype in item_d.BOTH:
			doc = stored(doctype, "Approved")
			doc.permissions = {"read"}
			with self.subTest(doctype=doctype), Endpoint(doc, roles=QM) as e:
				self.assertIn(NO_WRITE, api.for_action(doctype, "COA-1", "Reject")["not_allowed"])
				self.assertEqual(e.fake.message_log, [])

	def test_the_refusal_of_the_call_carries_its_one_sentence_and_nothing_beside_it(self):
		"""`withdraw` throws the sentence (the framework's `throw` is what puts THAT message in the response); the
		permission question itself adds none."""
		for case, permissions, roles in self.REFUSED:
			with self.subTest(case=case), Endpoint(shared(permissions), roles=roles) as e:
				with self.assertRaises(frappe.PermissionError) as refused:
					api.withdraw("COA AMB", "COA-1", "Cancel", REASON)
				self.assertIn("Nothing was changed", str(refused.exception))
				self.assertEqual(e.fake.message_log, [])

	def test_the_right_is_asked_of_the_frameworks_own_function_for_this_document(self):
		"""The same question as `doc.has_permission`: the same function, for this document (so role permissions,
		`if_owner`, user permissions and shares are judged as before), with only the printing off."""
		doc = shared()
		with Endpoint(doc, roles=QM) as e:
			e.fake.permissions.has_permission = mock.Mock(return_value=1)
			self.assertIs(api.holds(doc, "cancel"), True)
			e.fake.permissions.has_permission.assert_called_once_with(
				"COA AMB", "cancel", doc, print_logs=False
			)
			e.fake.permissions.has_permission = mock.Mock(return_value=0)
			self.assertIs(api.holds(doc, "write"), False)

	def test_a_document_that_ignores_permissions_is_not_asked_as_before(self):
		doc = shared({"read"})
		doc.flags.ignore_permissions = True
		with Endpoint(doc, roles=QM) as e:
			self.assertEqual((doc.has_permission("cancel"), api.holds(doc, "cancel")), (True, True))
			self.assertIsNone(api.not_allowed(doc, None))
			self.assertEqual(e.fake.message_log, [])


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

	def test_the_sentence_is_shown_once_and_stays_in_the_message_box(self):
		"""Site run of TASKS-426 (defect 1): the answer of the fixed server carries no message of its own, so the one
		thing in the desk's message box is the form's sentence, shown by ONE message call."""
		out = self.form(self.withdrawal(not_allowed=SENTENCE), action="Cancel")
		self.assertEqual(len(out["messages"]), 1)
		self.assertEqual(
			out["box"],
			[
				{
					"title": "Not permitted",
					"message": "COA AMB COA-1: your user does not hold the Cancel permission &lt;b&gt;x&lt;/b&gt;",
					"from": "form",
				}
			],
		)

	def test_what_the_browser_showed_while_the_server_sent_an_empty_message(self):
		"""The mechanism the site run met, kept as a test of the runner's model of the desk: an answer that carries
		a server message (the framework's empty permission message, as it travels) empties the box after the form's
		call and shows the server's message instead. This is why the server must send none."""
		empty = json.dumps({"message": "", "title": "Message"})
		out = self.form(self.withdrawal(not_allowed=SENTENCE), action="Cancel", server_messages=[empty])
		self.assertEqual(len(out["messages"]), 1)  # the form did show its sentence
		self.assertEqual(
			out["box"], [{"title": "Message", "message": "", "from": "server"}]
		)  # and it was lost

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
				e.roles = list(QM)  # TASKS-427 item B.3: with the role, a plain cancel names the permission
				api.not_allowed(e.doc, None)
		sentences = [s for s in seen if "{0}" in s]
		self.assertEqual(len(sentences), 2)
		for source in [*sentences, "Not permitted"]:
			self.assertTrue(spanish.get(source), source)
			self.assertNotEqual(spanish[source], source)


if __name__ == "__main__":
	unittest.main()
