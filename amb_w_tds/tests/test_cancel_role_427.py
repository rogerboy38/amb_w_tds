"""TASKS-427 item B.3 (decision 463), DB-free: Quality Manager on every cancel path of a shared customer certificate.

- The rule (`amb_w_tds.cancel_role`): the role Quality Manager, or the built-in Administrator (the user of that id;
  not the role System Manager, not the role "Administrator" held by another user).
- Through the API: the reason call `release_preview.withdraw` refuses a System Manager without the role, with or
  without the workflow's action, before the permissions and before the reason; a Quality Manager passes; the
  Administrator passes; the refusal says which role is missing.
- At the cancel itself: `before_cancel` and `on_cancel` of COA AMB ask the same question first, so the workflow's
  Cancel, `frappe.client.cancel`, a bulk cancel and a `doc.cancel()` of server code meet it (each of them is the
  framework's cancel: pinned on Frappe's source as installed).
- Not judged: the Reject of an Approved certificate, the internal certificate."""

import csv
import inspect
import os
import unittest
from unittest import mock

import frappe

from amb_w_tds import cancel_role
from amb_w_tds import certificate_rules as rules
from amb_w_tds.amb_w_tds.doctype.coa_amb import coa_amb as amb
from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2 as amb2
from amb_w_tds.api import release_preview as api
from amb_w_tds.tests import test_withdrawal_reason_425 as item_d
from amb_w_tds.tests.test_release_at_approved_b3 import site
from amb_w_tds.tests.test_withdrawal_reason_425 import NEEDS, REASON, Endpoint, cancelled, stored

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QM = ("Quality Manager",)
SM = ("System Manager",)
# a user who holds the ROLE named Administrator, with every other role but Quality's
ROLE_ADMINISTRATOR = ("Administrator", "System Manager", "Sales Manager", "Quality User")
BUILT_IN = "Administrator"
NO_QM = "cancelling or withdrawing a shared customer certificate needs the role Quality Manager, and your user does not hold it. Nothing was changed."
NO_WORKFLOW_ROLE = "the workflow gives the action Cancel to the role"


def shared(permissions=None, name="COA-1"):
	doc = stored("COA AMB", "Certificate Shared", docstatus=1, name=name)
	if permissions is not None:
		doc.permissions = set(permissions)
	return doc


def judged(doctype, user, roles):
	"""`cancel_role.missing` for a certificate of `doctype`, a session user and that user's roles."""
	fake = mock.Mock()
	fake.session.user = user
	fake.get_roles = lambda *a: list(roles)
	with mock.patch.object(cancel_role, "frappe", fake), mock.patch.object(cancel_role, "_", lambda s: s):
		return cancel_role.missing(frappe._dict(doctype=doctype, name="COA-1"))


class TestTheRule(unittest.TestCase):
	def test_a_quality_manager_passes(self):
		self.assertIsNone(judged("COA AMB", "quality.g", QM))
		self.assertIsNone(judged("COA AMB", "quality.g", ("Quality User", "Quality Manager", "Employee")))

	def test_a_system_manager_without_the_role_is_refused_and_told_the_role(self):
		sentence = judged("COA AMB", "system.h", SM)
		self.assertEqual(sentence, "COA AMB COA-1: " + NO_QM)
		for roles in (
			(),
			("Guest",),
			("Quality User",),
			("Quality Inspector", "Sales Manager", "Marketing Manager"),
		):
			self.assertIn(NO_QM, judged("COA AMB", "someone.i", roles) or "", roles)

	def test_only_the_built_in_administrator_is_exempt(self):
		self.assertIsNone(judged("COA AMB", BUILT_IN, ()))  # the user of that id, whatever its roles
		# the ROLE of that name, held by another user, exempts nobody
		self.assertIn(NO_QM, judged("COA AMB", "other.j", ROLE_ADMINISTRATOR) or "")
		for user in ("administrator", "Administrator ", "ADMINISTRATOR", "admin", "", None, "Guest"):
			self.assertIn(NO_QM, judged("COA AMB", user, SM) or "", user)
		self.assertEqual(
			(cancel_role.BUILT_IN_ADMINISTRATOR, cancel_role.CANCEL_ROLE), (BUILT_IN, "Quality Manager")
		)

	def test_the_internal_certificate_is_not_judged(self):
		self.assertIsNone(judged("COA AMB2", "system.h", SM))
		self.assertEqual(cancel_role.SHARED_CERTIFICATES, tuple(rules.SHARED_STATE))

	def test_nothing_but_the_user_and_the_role_is_read(self):
		"""No document flag and no permission exempts: the rule reads the session user and that user's roles."""
		src = inspect.getsource(cancel_role.missing) + inspect.getsource(
			cancel_role.refuse_unless_quality_manager
		)
		for word in ("flags", "ignore_permissions", "has_permission", "System Manager", "owner"):
			self.assertNotIn(word, src)
		# and the rules of the approval and of the share still exempt nobody
		for word in ("Administrator", "get_roles"):
			self.assertNotIn(word, inspect.getsource(rules).replace("Administrator included", ""))

	def test_the_refusal_is_a_permission_error_with_the_escaped_sentence(self):
		fake = mock.Mock()
		fake.session.user = "system.h"
		fake.get_roles = lambda *a: list(SM)
		fake.throw = item_d._throw
		fake.PermissionError = frappe.PermissionError
		doc = frappe._dict(doctype="COA AMB", name="COA-<b>1</b>")
		with mock.patch.object(cancel_role, "frappe", fake), mock.patch.object(cancel_role, "_", lambda s: s):
			with self.assertRaises(frappe.PermissionError) as refused:
				cancel_role.refuse_unless_quality_manager(doc)
			fake.get_roles = lambda *a: list(QM)
			self.assertIsNone(cancel_role.refuse_unless_quality_manager(doc))
		self.assertEqual(str(refused.exception), "COA AMB COA-&lt;b&gt;1&lt;/b&gt;: " + NO_QM)
		self.assertIn(
			'title=_("Not permitted")', inspect.getsource(cancel_role.refuse_unless_quality_manager)
		)


class TestThroughTheReasonCall(unittest.TestCase):
	"""`release_preview.withdraw` and what the form is told before it (`for_action`, `not_allowed`)."""

	def refused(self, doc, roles, action, reason=REASON, user="system.h"):
		with Endpoint(doc, roles=roles, user=user) as e:
			with self.assertRaises(frappe.PermissionError) as refused:
				api.withdraw(doc.doctype, doc.name, action, reason)
		self.assertEqual(e.applied, [])
		doc.cancel.assert_not_called()
		doc.add_comment.assert_not_called()
		self.assertEqual(doc.sets, [])  # the state is not touched
		return str(refused.exception)

	def test_a_system_manager_without_the_role_is_refused_without_the_workflow(self):
		"""Finding R2 of the review of TASKS-426: the call without an action was the one way past the workflow's role."""
		self.assertEqual(self.refused(shared(), SM, None), "COA AMB COA-1: " + NO_QM)

	def test_and_through_the_workflows_action(self):
		self.assertIn(NO_WORKFLOW_ROLE + " Quality Manager", self.refused(shared(), SM, "Cancel"))

	def test_also_on_a_site_whose_workflow_gives_the_cancel_to_another_role(self):
		"""The role is asked whether or not the cancel comes through the workflow, and whatever the workflow says."""
		flows = item_d.workflows()
		for t in flows["COA AMB"]["transitions"]:
			if t["action"] == "Cancel":
				t["allowed"] = "System Manager"
		with mock.patch.object(item_d, "workflows", lambda: flows):
			self.assertEqual(self.refused(shared(), SM, "Cancel"), "COA AMB COA-1: " + NO_QM)
			with Endpoint(shared(), roles=SM, user="system.h") as e:
				answer = api.for_action("COA AMB", "COA-1", "Cancel")
				self.assertEqual(answer["not_allowed"], "COA AMB COA-1: " + NO_QM)
				self.assertNotIn("records", answer)  # and nothing of the lot
				self.assertEqual(e.asked, [])
			# a user with both roles passes there
			with Endpoint(shared(), roles=(*SM, *QM), user="both.k") as e:
				self.assertIsNone(api.not_allowed(e.doc, "Cancel"))

	def test_the_role_is_named_before_the_permissions_and_before_the_reason(self):
		for permissions in ({"read"}, {"read", "write"}, {"read", "cancel"}):
			self.assertIn(NO_QM, self.refused(shared(permissions), SM, None))
		for reason in (None, "", "  "):
			self.assertIn(NO_QM, self.refused(shared(), SM, None, reason=reason))

	def test_a_user_with_the_role_named_administrator_is_refused(self):
		self.assertIn(NO_QM, self.refused(shared(), ROLE_ADMINISTRATOR, None, user="other.j"))

	def test_a_quality_manager_passes_with_a_reason(self):
		with Endpoint(shared(), roles=QM, user="quality.g") as e:
			self.assertIsNone(api.not_allowed(e.doc, None))
			self.assertIs(api.withdraw("COA AMB", "COA-1", None, REASON), e.doc)
			e.doc.cancel.assert_called_once_with()
			self.assertEqual(e.doc.sets, [("workflow_state_1", "Cancelled")])
		with Endpoint(shared(), roles=QM, user="quality.g") as e:
			self.assertEqual(api.withdraw("COA AMB", "COA-1", "Cancel", REASON), "applied")

	def test_the_built_in_administrator_passes_and_still_needs_a_reason(self):
		with Endpoint(shared(), roles=(), user=BUILT_IN) as e:
			self.assertIsNone(api.not_allowed(e.doc, None))
			with self.assertRaises(frappe.ValidationError) as refused:
				api.withdraw("COA AMB", "COA-1", None, " ")
			self.assertIn("A reason is required", str(refused.exception))
			e.doc.cancel.assert_not_called()
			self.assertIs(api.withdraw("COA AMB", "COA-1", None, REASON), e.doc)
			e.doc.cancel.assert_called_once_with()

	def test_the_permission_is_still_asked_of_a_quality_manager(self):
		"""The role gives no permission: Write and Cancel on the certificate type are asked after it, as before."""
		with Endpoint(shared({"read", "write"}), roles=QM) as e:
			self.assertIn("does not hold the Cancel permission on COA AMB", api.not_allowed(e.doc, None))

	def test_the_form_is_told_the_role_before_it_asks_a_reason(self):
		with Endpoint(shared(), roles=SM, user="system.h") as e:
			answer = api.for_action("COA AMB", "COA-1", None)
			self.assertEqual(
				(answer["kind"], answer["not_allowed"]), ("withdrawal", "COA AMB COA-1: " + NO_QM)
			)
			self.assertEqual(e.asked, [])

	def test_the_reject_of_an_approved_certificate_is_not_judged(self):
		"""Not a shared certificate: the workflow's role and the Write permission decide, as before."""
		for doctype in item_d.BOTH:
			with Endpoint(stored(doctype, "Approved"), roles=QM) as e:
				with mock.patch.object(cancel_role, "missing", side_effect=AssertionError("not asked")):
					self.assertIsNone(api.not_allowed(e.doc, "Reject"))


class _Throws:
	"""The stand-in site of `test_release_at_approved_b3`, whose `throw` honours the exception class."""

	def __init__(self, user, roles, **kw):
		self.user, self.kw = user, dict(kw, roles=roles, given_reason=False)

	def __enter__(self):
		self.site = site(**self.kw)
		fake = self.site.__enter__()
		fake.session.user = self.user
		fake.throw = item_d._throw
		fake.utils = frappe._dict(escape_html=frappe.utils.escape_html)
		return fake

	def __exit__(self, *exc):
		return self.site.__exit__(*exc)


def cancel(steps, user, roles, reason=None, flags=None):
	"""The hooks a cancel runs on a shared COA AMB. -> (the exception or None, the certificate, the site)."""
	d = cancelled()
	d.add_comment = mock.Mock()
	if flags:
		d.flags = frappe._dict(flags)
	# TASKS-446 item B.6: these users may read the lot record (the full sentence, as before)
	with (
		_Throws(user, roles) as fake,
		mock.patch.object(amb.frappe, "msgprint", mock.Mock()),
		mock.patch.object(rules, "lot_hidden", return_value=False),
	):
		try:
			if reason is None:
				for step in steps:
					getattr(d, step)()
			else:
				with rules.withdrawal_reason_given(d.doctype, d.name, reason):
					for step in steps:
						getattr(d, step)()
		except (frappe.PermissionError, frappe.ValidationError) as e:
			return e, d, fake
	return None, d, fake


class TestAtTheCancelItself(unittest.TestCase):
	"""`before_cancel` and `on_cancel` of COA AMB: what every cancel of the framework runs."""

	BOTH_HOOKS = ("before_cancel", "on_cancel")

	def test_a_system_manager_is_refused_before_anything_is_written(self):
		for steps in (("before_cancel",), ("on_cancel",), self.BOTH_HOOKS):
			with self.subTest(steps=steps):
				refused, d, fake = cancel(steps, "system.h", SM, reason=REASON)
				self.assertIsInstance(refused, frappe.PermissionError)
				self.assertEqual(str(refused), "COA AMB COA-1: " + NO_QM)
				fake.withdrawn.assert_not_called()  # the lot is not written
				d.add_comment.assert_not_called()  # the reason is not kept

	def test_the_role_is_asked_before_the_reason(self):
		for steps in (("before_cancel",), ("on_cancel",)):
			refused, _d, _fake = cancel(steps, "system.h", SM)
			self.assertIsInstance(refused, frappe.PermissionError)
			self.assertNotIn(NEEDS, str(refused))

	def test_a_quality_manager_with_a_reason_cancels(self):
		refused, d, fake = cancel(self.BOTH_HOOKS, "quality.g", QM, reason=REASON)
		self.assertIsNone(refused)
		fake.withdrawn.assert_called_once_with("COA AMB", "COA-1", "LOTE-1", standing=[], reason=REASON)
		self.assertIn(f"Reason: {REASON}", d.add_comment.call_args.args[1])

	def test_a_quality_manager_without_a_reason_is_refused_as_before(self):
		refused, _d, fake = cancel(self.BOTH_HOOKS, "quality.g", QM)
		self.assertIn(NEEDS, str(refused))
		fake.withdrawn.assert_not_called()

	def test_the_built_in_administrator_cancels_with_a_reason_and_not_without(self):
		"""Server code with no user of its own (a job of the scheduler, a console) runs as this user; a job put on
		the queue by a user runs as that user and is judged like the users of the tests above."""
		refused, _d, fake = cancel(self.BOTH_HOOKS, BUILT_IN, (), reason=REASON)
		self.assertIsNone(refused)
		self.assertEqual(fake.withdrawn.call_count, 1)
		refused, _d, fake = cancel(self.BOTH_HOOKS, BUILT_IN, ())
		self.assertIn(NEEDS, str(refused))

	def test_the_role_named_administrator_and_a_document_flag_exempt_nobody(self):
		refused, _d, _fake = cancel(self.BOTH_HOOKS, "other.j", ROLE_ADMINISTRATOR, reason=REASON)
		self.assertIn(NO_QM, str(refused))
		flags = {"ignore_permissions": True, "ignore_validate": True, "ignore_links": True}
		for steps in (("before_cancel",), ("on_cancel",)):
			refused, _d, fake = cancel(steps, "system.h", SM, reason=REASON, flags=flags)
			self.assertIn(NO_QM, str(refused))
			fake.withdrawn.assert_not_called()

	def test_the_role_is_the_first_thing_each_hook_asks(self):
		for hook in (amb.COAAMB.before_cancel, amb.COAAMB.on_cancel):
			body = inspect.getsource(hook).split('"""')[-1]
			calls = [
				line.strip()
				for line in body.splitlines()
				if line.strip() and not line.strip().startswith("#")
			]
			self.assertEqual(calls[0], "cancel_role.refuse_unless_quality_manager(self)", hook.__name__)

	def test_the_internal_certificates_cancel_does_not_ask(self):
		self.assertNotIn("cancel_role", inspect.getsource(amb2))


class TestEveryCancelIsTheFrameworksCancel(unittest.TestCase):
	"""Why the two hooks cover every path: read on Frappe's source as installed."""

	def source(self, *path):
		with open(os.path.join(os.path.dirname(frappe.__file__), *path), encoding="utf-8") as f:
			return f.read()

	def test_the_paths_that_cancel_call_the_documents_cancel(self):
		self.assertIn("\t\tdoc.cancel()\n", self.source("model", "workflow.py"))  # the workflow's action
		client = self.source("client.py")
		self.assertIn("def cancel(doctype, name):", client)
		self.assertIn("\twrapper.cancel()\n", client)  # `frappe.client.cancel`
		self.assertIn(
			"\t\t\t\tdoc.cancel()\n", self.source("desk", "doctype", "bulk_update", "bulk_update.py")
		)

	def test_the_documents_cancel_runs_both_hooks(self):
		document = self.source("model", "document.py")
		self.assertIn("\t\tself.docstatus = DocStatus.CANCELLED\n\t\treturn self.save()\n", document)
		self.assertIn(
			'\t\telif self._action == "cancel":\n\t\t\tself.run_method("before_cancel")\n', document
		)
		self.assertIn('\t\telif self._action == "cancel":\n\t\t\tself.run_method("on_cancel")\n', document)
		# `before_cancel` is skipped when the caller skips validation; `on_cancel` is not
		before = document.index('self.run_method("before_cancel")')
		self.assertLess(document.index("\t\tif self.flags.ignore_validate:\n\t\t\treturn\n"), before)

	def test_the_reason_call_cancels_through_the_same_two(self):
		source = inspect.getsource(api.withdraw)
		self.assertIn("apply_workflow(doc.as_dict(), action)", source)
		self.assertIn("doc.cancel()", source)
		self.assertIn("cancel_role.missing(doc)", inspect.getsource(api.not_allowed))


class TestTheSentenceIsTranslated(unittest.TestCase):
	def test_it_has_its_spanish(self):
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf-8", newline="") as f:
			spanish = {r[0]: r[1] for r in csv.reader(f) if r}
		source = "{0} {1}: " + NO_QM.replace("Quality Manager", "{2}")
		self.assertIn(source, inspect.getsource(cancel_role.missing))
		self.assertTrue(spanish.get(source))
		self.assertNotEqual(spanish[source], source)
		for placeholder in ("{0}", "{1}", "{2}"):
			self.assertIn(placeholder, spanish[source])
		self.assertTrue(spanish.get("Not permitted"))


if __name__ == "__main__":
	unittest.main()
