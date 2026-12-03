"""TASKS-433 item C.6 (decision 494), DB-free: a user who holds Sales Manager or Marketing Manager, and no role
that the customer certificate's active workflow gives a transition other than the share, may only share.

- Who is restricted (`sales_only_shares.restricted`): read from the workflow given to it, here the shipped fixture
  and changed copies of it; the built-in Administrator never; nobody on the internal certificate.
- Every path: each doc event registered in hooks.py refuses such a user; the share alone passes.
- The reason call of a withdrawal and the preview before it tell such a user this rule; the share's preview is
  answered as for anybody.
- The module names no role but the two."""

import ast
import csv
import importlib
import inspect
import os
import types
import unittest
from unittest import mock

import frappe
from frappe.model import delete_doc, rename_doc
from frappe.model.document import Document

from amb_w_tds import certificate_rules as rules
from amb_w_tds import sales_only_shares as only
from amb_w_tds.amb_w_tds.doctype.coa_amb import coa_amb as amb
from amb_w_tds.api import release_preview as api
from amb_w_tds.tests import test_withdrawal_reason_425 as item_d
from amb_w_tds.tests.test_withdrawal_reason_425 import REASON, Endpoint, stored

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SALES, MARKETING = ("Sales Manager",), ("Marketing Manager",)
SHARED_STATE = "Certificate Shared"
RULE = "and none of the roles that review or approve this certificate type, so it may only share an Approved certificate, exactly as it was approved. Nothing was changed."
PATH = "amb_w_tds.sales_only_shares."
# every doc event of a change that the framework runs for a document (see `TestTheFrameworkRunsTheseEvents`)
EVENTS = {
	"before_insert": "refuse",
	"before_validate": "before_validate",
	"before_update_after_submit": "refuse",
	"on_update_after_submit": "refuse",
	"before_cancel": "refuse",
	"on_cancel": "refuse",
	"on_trash": "refuse",
	"before_discard": "refuse",
	"before_rename": "refuse",
}


def workflow(change=None):
	"""The shipped COA AMB workflow as a record; `change(transitions)` edits a copy of its rows first."""
	flow = item_d.workflows()["COA AMB"]
	transitions = [dict(t) for t in flow["transitions"]]
	if change:
		transitions = change(transitions) or transitions
	return frappe._dict(transitions=[frappe._dict(t) for t in transitions])


def judged(roles, user="sales.a", flow="shipped", doctype="COA AMB"):
	return only.restricted(user, roles, workflow() if flow == "shipped" else flow, doctype)


def certificate(state="Draft", docstatus=0, before="same", new=False, name="COA-1", doctype="COA AMB", **kw):
	"""A certificate as an event sees it: what is being saved, and the stored one (`before`: a (state, docstatus)
	pair, "same" for an unchanged state, None for a new document)."""
	field = rules.STATE_FIELD[doctype]
	d = types.SimpleNamespace(doctype=doctype, name=name, docstatus=docstatus, **kw)
	setattr(d, field, state)
	d.get = lambda f: getattr(d, f, None)
	d.is_new = lambda: new
	stored_ = None
	if not new:
		b_state, b_docstatus = (state, docstatus) if before == "same" else before
		stored_ = frappe._dict(doctype=doctype, name=name, docstatus=b_docstatus)
		stored_[field] = b_state
	d.get_doc_before_save = lambda: stored_
	return d


class Site:
	"""The framework as `sales_only_shares` uses it: the session user, the user's roles, the active workflow."""

	def __init__(self, roles, user="sales.a", flow="shipped"):
		self.roles, self.user = list(roles), user
		self.flow = workflow() if flow == "shipped" else flow
		self.workflow_reads = 0

	def get_value(self, doctype, filters, field):
		assert (doctype, field) == ("Workflow", "name"), (doctype, field)
		assert filters == {"document_type": "COA AMB", "is_active": 1}, filters
		self.workflow_reads += 1
		return "the active one" if self.flow else None

	def __enter__(self):
		fake = types.SimpleNamespace(
			session=types.SimpleNamespace(user=self.user),
			get_roles=lambda *a: list(self.roles),
			db=types.SimpleNamespace(get_value=self.get_value),
			get_cached_doc=lambda doctype, name: self.flow,
			throw=item_d._throw,
			PermissionError=frappe.PermissionError,
		)
		self.patches = [mock.patch.object(only, "frappe", fake), mock.patch.object(only, "_", lambda s: s)]
		for p in self.patches:
			p.start()
		return self

	def __exit__(self, *exc):
		for p in reversed(self.patches):
			p.stop()

	def run(self, event, doc, *args):
		"""The doc event `event` as hooks.py registers it for COA AMB -> the refusal, or None."""
		hooks = importlib.import_module("amb_w_tds.hooks")
		paths = [p for p in hooks.doc_events["COA AMB"][event] if p.startswith(PATH)]
		assert len(paths) == 1, (event, paths)
		try:
			getattr(only, paths[0][len(PATH) :])(doc, event, *args)
		except frappe.PermissionError as e:
			return str(e)
		return None


class TestWhoIsRestricted(unittest.TestCase):
	def test_the_shipped_workflow_names_these_roles_on_its_other_transitions(self):
		self.assertEqual(only.other_roles(workflow(), "COA AMB"), {"Quality User", "Quality Manager"})
		share = [
			t["allowed"]
			for t in workflow().transitions
			if (t["state"], t["next_state"]) == ("Approved", SHARED_STATE)
		]
		self.assertEqual(share, ["Sales Manager", "Marketing Manager", "Quality Manager"])
		self.assertEqual(rules.SHARED_STATE, {"COA AMB": SHARED_STATE})

	def test_either_role_alone_is_restricted(self):
		self.assertEqual(judged(SALES), "Sales Manager")
		self.assertEqual(judged(MARKETING), "Marketing Manager")
		self.assertEqual(judged((*MARKETING, *SALES, "Employee", "All", "Desk User")), "Sales Manager")

	def test_a_role_of_another_transition_lifts_it(self):
		self.assertIsNone(judged((*SALES, "Quality User")))
		self.assertIsNone(judged((*MARKETING, "Quality User")))
		# Quality Manager stands on the share's rows AND on other rows: an "other" role
		self.assertIsNone(judged((*SALES, "Quality Manager")))

	def test_a_role_the_workflow_does_not_name_lifts_nothing(self):
		for more in ("System Manager", "Quality Inspector", "Administrator", "Stock Manager"):
			self.assertEqual(judged((*SALES, more)), "Sales Manager", more)

	def test_a_user_without_either_role_is_not_judged(self):
		for roles in ((), ("Quality User",), ("System Manager",), ("Sales User",), ("Guest",)):
			self.assertIsNone(judged(roles), roles)

	def test_only_the_built_in_administrator_is_exempt(self):
		self.assertIsNone(judged(SALES, user="Administrator"))
		for user in ("administrator", "Administrator ", "ADMINISTRATOR", "admin", "", None, "Guest"):
			self.assertEqual(judged(SALES, user=user), "Sales Manager", user)
		self.assertEqual(only.BUILT_IN_ADMINISTRATOR, "Administrator")

	def test_the_internal_certificate_is_not_judged(self):
		self.assertIsNone(judged(SALES, doctype="COA AMB2"))
		self.assertEqual(only.JUDGED, ("COA AMB",))

	def test_the_roles_are_read_from_the_workflow(self):
		"""A changed workflow changes the set: nothing is kept in the code."""

		def review_by_stock(rows):
			for t in rows:
				if t["action"] == "Review":
					t["allowed"] = "Stock User"

		flow = workflow(review_by_stock)
		self.assertEqual(only.other_roles(flow, "COA AMB"), {"Stock User", "Quality User", "Quality Manager"})
		self.assertIsNone(judged((*SALES, "Stock User"), flow=flow))
		self.assertEqual(judged((*SALES, "Stock User")), "Sales Manager")  # the shipped one does not name it

		def only_the_share(rows):
			return [t for t in rows if t["next_state"] == SHARED_STATE]

		flow = workflow(only_the_share)
		self.assertEqual(only.other_roles(flow, "COA AMB"), set())
		# there Quality Manager stands on the share's rows only, and lifts nothing
		self.assertEqual(judged((*SALES, "Quality Manager", "Quality User"), flow=flow), "Sales Manager")

		def sales_reviews(rows):
			for t in rows:
				if t["action"] == "Review":
					t["allowed"] = "Sales Manager"

		# the workflow gives a restricted role another transition: its holder is not restricted
		self.assertIsNone(judged(SALES, flow=workflow(sales_reviews)))
		self.assertEqual(judged(MARKETING, flow=workflow(sales_reviews)), "Marketing Manager")

	def test_the_share_is_known_by_its_states_not_by_the_name_of_its_action(self):
		def renamed(rows):
			for t in rows:
				if t["next_state"] == SHARED_STATE:
					t["action"] = "Share"

		self.assertEqual(only.other_roles(workflow(renamed), "COA AMB"), {"Quality User", "Quality Manager"})

		def shared_from_draft(rows):
			rows.append(
				{"state": "Draft", "action": "Share", "next_state": SHARED_STATE, "allowed": "Sales Manager"}
			)

		# a row to the shared state from another state is not the share
		self.assertIsNone(judged(SALES, flow=workflow(shared_from_draft)))

	def test_without_an_active_workflow_the_user_is_restricted(self):
		for flow in (None, frappe._dict(transitions=[]), frappe._dict()):
			self.assertEqual(judged(SALES, flow=flow), "Sales Manager")
			self.assertEqual(judged((*SALES, "Quality Manager"), flow=flow), "Sales Manager")
			self.assertIsNone(judged(("Quality Manager",), flow=flow))

	def test_the_module_names_no_role_but_the_two(self):
		self.assertEqual(only.RESTRICTED_ROLES, ("Sales Manager", "Marketing Manager"))
		tree = ast.parse(inspect.getsource(only))
		docstrings = {
			id(node.body[0].value)
			for node in ast.walk(tree)
			if isinstance(node, ast.Module | ast.FunctionDef)
			and node.body
			and isinstance(node.body[0], ast.Expr)
			and isinstance(node.body[0].value, ast.Constant)
		}
		texts = [
			node.value
			for node in ast.walk(tree)
			if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
		]
		named = {t["allowed"] for flow in item_d.workflows().values() for t in flow["transitions"]}
		named |= {"System Manager", "Quality Inspector", "All", "Guest"}
		self.assertEqual(sorted(t for t in texts if t in named), sorted(only.RESTRICTED_ROLES))
		self.assertEqual([t for t in texts if t.endswith((" Manager", " User"))], list(only.RESTRICTED_ROLES))
		# instrument: the scan sees a role that is typed into code
		seen = [n.value for n in ast.walk(ast.parse("x = ('Quality User',)")) if isinstance(n, ast.Constant)]
		self.assertEqual(seen, ["Quality User"])


class TestEveryPath(unittest.TestCase):
	def test_the_events_registered_for_the_customer_certificate(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		found = {
			event: path[len(PATH) :]
			for event, paths in hooks.doc_events["COA AMB"].items()
			for path in paths
			if path.startswith(PATH)
		}
		self.assertEqual(found, EVENTS)
		for event, paths in hooks.doc_events["COA AMB2"].items():
			self.assertFalse([p for p in paths if p.startswith(PATH)], event)

	def test_the_share_passes(self):
		share = certificate(SHARED_STATE, 1, before=("Approved", 0))
		for roles in (SALES, MARKETING):
			with Site(roles) as site:
				self.assertIsNone(site.run("before_validate", share))

	def test_every_save_that_is_not_the_share_is_refused(self):
		saves = {
			"a draft": certificate("Draft", 0),
			"the review": certificate("Validated", 0, before=("Draft", 0)),
			"the final approval": certificate("Approved", 0, before=("Pending Supervisor", 0)),
			"the reject": certificate("Draft", 0, before=("Approved", 0)),
			"an approved one saved again": certificate("Approved", 0),
			"a submit from a draft": certificate(SHARED_STATE, 1, before=("Draft", 0)),
			"a new one": certificate("Draft", 0, new=True, name=None),
			"a new one sent as submitted": certificate(SHARED_STATE, 1, new=True),
			"an amendment": certificate("Draft", 0, new=True, amended_from="COA-0"),
		}
		for what, doc in saves.items():
			for roles in (SALES, MARKETING):
				with self.subTest(what=what, roles=roles), Site(roles) as site:
					self.assertIn(RULE, site.run("before_validate", doc) or "")

	def test_every_other_event_is_refused(self):
		docs = {
			"before_insert": certificate("Draft", 0, new=True, name=None),
			"before_update_after_submit": certificate(SHARED_STATE, 1),
			"on_update_after_submit": certificate(SHARED_STATE, 1),
			"before_cancel": certificate("Cancelled", 2, before=(SHARED_STATE, 1)),
			"on_cancel": certificate("Cancelled", 2, before=(SHARED_STATE, 1)),
			"on_trash": certificate("Draft", 0),
			"before_discard": certificate("Draft", 0),
			"before_rename": certificate("Draft", 0),
		}
		self.assertEqual(set(docs) | {"before_validate"}, set(EVENTS))
		for event, doc in docs.items():
			args = ("COA-1", "COA-9", False) if event == "before_rename" else ()
			with self.subTest(event=event), Site(SALES) as site:
				self.assertIn(RULE, site.run(event, doc, *args) or "")
			# the share's own document does not pass these events either: only `before_validate` knows the share
			with self.subTest(event=event, doc="the share"), Site(SALES) as site:
				share = certificate(SHARED_STATE, 1, before=("Approved", 0))
				self.assertIn(RULE, site.run(event, share, *args) or "")

	def test_an_amendment_is_refused_at_its_insert(self):
		with Site(MARKETING) as site:
			amendment = certificate("Draft", 0, new=True, name=None, amended_from="COA-0")
			self.assertEqual(
				site.run("before_insert", amendment),
				"COA AMB: your user holds the role Marketing Manager " + RULE,
			)

	def test_nobody_else_is_refused_anything_here(self):
		docs = (
			certificate("Draft", 0),
			certificate("Draft", 0, new=True),
			certificate("Cancelled", 2, before=(SHARED_STATE, 1)),
		)
		for roles, user in (
			((*SALES, "Quality User"), "both.b"),
			((*MARKETING, "Quality Manager"), "both.c"),
			(("Quality User",), "inspector.d"),
			((), "nobody.e"),
			(SALES, "Administrator"),
		):
			for event in EVENTS:
				for doc in docs:
					with self.subTest(roles=roles, event=event), Site(roles, user=user) as site:
						args = ("COA-1", "COA-9", False) if event == "before_rename" else ()
						self.assertIsNone(site.run(event, doc, *args))

	def test_the_workflow_is_read_only_for_a_holder_of_one_of_the_two_roles(self):
		with Site(("Quality User",)) as site:
			site.run("before_validate", certificate())
			self.assertEqual(site.workflow_reads, 0)
		with Site(SALES, user="Administrator") as site:
			site.run("before_validate", certificate())
			self.assertEqual(site.workflow_reads, 0)
		with Site(SALES) as site:
			site.run("before_validate", certificate())
			self.assertEqual(site.workflow_reads, 1)  # at each judgement: nothing is kept between two

	def test_the_site_without_an_active_workflow(self):
		with Site((*SALES, "Quality Manager"), flow=None) as site:
			self.assertIn(RULE, site.run("before_validate", certificate()) or "")
			self.assertIsNone(
				site.run("before_validate", certificate(SHARED_STATE, 1, before=("Approved", 0)))
			)

	def test_another_document_type_is_not_judged(self):
		with Site(SALES) as site:
			for event in ("refuse", "before_validate"):
				self.assertIsNone(getattr(only, event)(certificate(doctype="COA AMB2")))
			self.assertEqual(site.workflow_reads, 0)

	def test_no_flag_and_no_permission_exempts(self):
		src = "".join(
			inspect.getsource(f)
			for f in (only.restricted, only.restricted_role, only.refuse, only.before_validate)
		)
		for word in ("flags", "ignore_permissions", "has_permission", "owner", "in_import", "in_patch"):
			self.assertNotIn(word, src)

	def test_the_refusal_is_a_permission_error_with_one_escaped_sentence(self):
		with Site(SALES) as site:
			doc = certificate(name="COA-<b>1</b>")
			with self.assertRaises(frappe.PermissionError) as refused:
				only.refuse(doc)
			self.assertEqual(
				str(refused.exception),
				"COA AMB COA-&lt;b&gt;1&lt;/b&gt;: your user holds the role Sales Manager " + RULE,
			)
			self.assertEqual(site.run("before_validate", doc), str(refused.exception))
		self.assertIn('title=_("Not permitted")', inspect.getsource(only.refuse))

	def test_the_sentence_has_its_spanish(self):
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf-8", newline="") as f:
			spanish = {r[0]: r[1] for r in csv.reader(f) if r}
		self.assertTrue(only.SENTENCE.endswith(RULE))
		self.assertTrue(spanish.get(only.SENTENCE))
		self.assertNotEqual(spanish[only.SENTENCE], only.SENTENCE)
		for placeholder in ("{0}", "{1}"):
			self.assertIn(placeholder, spanish[only.SENTENCE])


class TestWhatTheShareMayChangeIsJudgedBeforeThisRule(unittest.TestCase):
	"""The share passes this rule; that it changes nothing and goes to the shared state only is decided by rules
	that run in the controller's own `before_validate`, which the framework runs before the doc events of hooks."""

	def test_the_controller_judges_the_share_in_before_validate(self):
		src = inspect.getsource(amb.COAAMB.before_validate)
		for call in ("self.refuse_edit_of_approved()", "certificate_rules.before_validate(self)"):
			self.assertIn(call, src)
		self.assertIn("refuse_changes_at_share(doc)", inspect.getsource(rules.before_validate))
		self.assertIn("_first_difference_at_share", inspect.getsource(rules.refuse_changes_at_share))

	def test_the_rule_is_the_last_function_at_before_validate(self):
		"""Review of TASKS-433, finding 10: the position of the hook, pinned. The controller's own `before_validate`
		(the Approved lock, what the share may change) is run by the framework before every hook; of the hooks,
		this rule is the LAST. So the controller's own refusals and the three hooks before it speak first: they
		judge the document, for every user alike, and write nothing outside it, and a restricted user who saves an
		Approved certificate is told the lock's sentence, one who saves a Draft with a row without parameter is told
		that row's, as any user would be. Only a save that is otherwise in order is told that this user may only
		share. Nothing of a refused save is kept wherever the rule stands: the position decides which sentence is
		read, and a change of it is a decision, not a side effect."""
		hooks = importlib.import_module("amb_w_tds.hooks")
		self.assertEqual(
			hooks.doc_events["COA AMB"]["before_validate"],
			[
				"amb_w_tds.amb_w_tds.doctype.coa_amb2.coa_amb2.refuse_taking_rows_of_approved",
				"amb_w_tds.result_rows.refuse_rows_without_parameter",
				"amb_w_tds.certificate_rules.keep_fetched_text_as_text",
				# review of TASKS-433 (second read), finding 1: no row of another certificate taken (every user)
				"amb_w_tds.certificate_rows.refuse_taking_rows",
				PATH + "before_validate",
			],
		)
		# the four before it write nothing outside the document they judge
		for path in hooks.doc_events["COA AMB"]["before_validate"][:-1]:
			module, name = path.rsplit(".", 1)
			src = inspect.getsource(getattr(importlib.import_module(module), name))
			for write in (
				"set_value",
				"db_set",
				".save(",
				".insert(",
				"db_insert",
				"db_update",
				"enqueue",
				"sql(",
			):
				self.assertNotIn(write, src, (name, write))
		# at the other events of a change the rule is the first or the only function
		for event, paths in hooks.doc_events["COA AMB"].items():
			if event != "before_validate" and PATH + "refuse" in paths:
				self.assertEqual(paths[0], PATH + "refuse", event)

	def test_the_framework_runs_the_controllers_method_before_the_hooks(self):
		src = inspect.getsource(Document.hook)
		self.assertLess(
			src.index("add_to_return_value(self, fn(self, *args, **kwargs))"), src.index("for f in hooks:")
		)


class TestTheFrameworkRunsTheseEvents(unittest.TestCase):
	"""Pinned on Frappe's source as installed: which event each path of a change runs."""

	def test_insert_save_submit_cancel_and_the_save_of_a_submitted_document(self):
		insert = inspect.getsource(Document.insert)
		self.assertLess(insert.index('run_method("before_insert")'), insert.index("self.db_insert("))
		self.assertIn("self.run_before_save_methods()", insert)
		before = inspect.getsource(Document.run_before_save_methods)
		# `before_validate` for a save and a submit, BEFORE the caller's "skip validation" is honoured
		self.assertLess(
			before.index('self.run_method("before_validate")'), before.index("if self.flags.ignore_validate")
		)
		for skipped in ("before_cancel", "before_update_after_submit"):
			self.assertGreater(
				before.index(f'self.run_method("{skipped}")'), before.index("if self.flags.ignore_validate")
			)
		after = inspect.getsource(Document.run_post_save_methods)
		for event in ("on_cancel", "on_update_after_submit"):
			self.assertIn(f'self.run_method("{event}")', after)
		self.assertNotIn("ignore_validate", after)

	def test_delete_discard_and_rename(self):
		self.assertIn('doc.run_method("on_trash")', inspect.getsource(delete_doc.delete_doc))
		discard = inspect.getsource(Document.discard)
		self.assertLess(discard.index('run_method("before_discard")'), discard.index("self.db_set("))
		self.assertIn(
			'run_method("before_rename", old, new, merge)', inspect.getsource(rename_doc.rename_doc)
		)


class TestTheAppsOwnCalls(unittest.TestCase):
	"""`release_preview`: the withdrawal's preview and its reason call tell the restricted user this rule first."""

	def sentence(self, role="Sales Manager"):
		return f"COA AMB COA-1: your user holds the role {role} " + RULE

	def test_the_preview_of_a_withdrawal_says_the_rule_and_nothing_of_the_lot(self):
		for state, docstatus, action in (
			("Approved", 0, "Reject"),
			(SHARED_STATE, 1, "Cancel"),
			(SHARED_STATE, 1, None),
		):
			with self.subTest(action=action), Endpoint(stored("COA AMB", state, docstatus), roles=SALES) as e:
				answer = api.for_action("COA AMB", "COA-1", action)
				self.assertEqual((answer["kind"], answer["not_allowed"]), ("withdrawal", self.sentence()))
				self.assertNotIn("records", answer)
				self.assertEqual(e.asked, [])

	def test_the_reason_call_is_refused_with_the_rule(self):
		for state, docstatus, action in (
			("Approved", 0, "Reject"),
			(SHARED_STATE, 1, "Cancel"),
			(SHARED_STATE, 1, None),
		):
			doc = stored("COA AMB", state, docstatus)
			with self.subTest(action=action), Endpoint(doc, roles=MARKETING, user="marketing.f") as e:
				with self.assertRaises(frappe.PermissionError) as refused:
					api.withdraw("COA AMB", "COA-1", action, REASON)
				self.assertEqual(str(refused.exception), self.sentence("Marketing Manager"))
				self.assertEqual(e.applied, [])
				doc.cancel.assert_not_called()

	def test_the_preview_of_the_share_is_answered_as_for_anybody(self):
		with Endpoint(stored("COA AMB", "Approved"), roles=SALES) as e:
			self.assertEqual(
				api.for_action("COA AMB", "COA-1", "Submit for Sales Approval"),
				{"kind": None, "action": "Submit for Sales Approval"},
			)
			# TASKS-444 item N5: read is asked of the certificate, by the framework's question, without a message
			self.assertEqual(e.doc.messages, [])

	def test_a_user_who_is_not_restricted_is_told_what_was_told_before(self):
		with Endpoint(stored("COA AMB", "Approved"), roles=(*SALES, "Quality User")) as e:
			self.assertIn(
				"the workflow gives the action Reject to the role Quality Manager",
				api.not_allowed(e.doc, "Reject"),
			)
		with Endpoint(stored("COA AMB", "Approved"), roles=(*SALES, "Quality Manager")) as e:
			self.assertIsNone(api.not_allowed(e.doc, "Reject"))
		with Endpoint(stored("COA AMB", SHARED_STATE, 1), roles=SALES, user="Administrator") as e:
			self.assertIsNone(api.not_allowed(e.doc, None))

	def test_the_internal_certificate_is_not_judged_there(self):
		with Endpoint(stored("COA AMB2", "Approved"), roles=SALES) as e:
			self.assertIn("the workflow gives the action Reject", api.not_allowed(e.doc, "Reject"))


if __name__ == "__main__":
	unittest.main()
