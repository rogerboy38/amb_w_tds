"""TASKS-433 item C.6 (decision 494): A SALES USER MAY ONLY SHARE.

Decision 494 gives the roles Sales Manager and Marketing Manager the rights Read, Write and Submit on the customer
certificate (COA AMB), because the share is a submit and the framework asks Write and Submit for it. Those rights
alone would let such a user edit a Draft, insert, amend or delete a certificate. This rule takes all of that back:

THE RESTRICTED USER holds one of the two roles of `RESTRICTED_ROLES`, and NONE of the roles that the certificate's
ACTIVE workflow gives a transition other than the share. The share is the transition from Approved to the shared
state (`certificate_rules.SHARED_STATE`), whatever its action is called. Those other roles are read from the
Workflow record of the site at each judgement (`other_roles`), never from a list in this code: a site that changes
its workflow changes who is restricted.

- A role that stands on the share's rows AND on another row is an "other" role: its holder is not restricted.
- A role the workflow does not name on another row lifts nothing, whatever rights it carries elsewhere on the site.
- With no active workflow no role is named on any other transition, so every holder of one of the two roles is
  restricted (the narrower reading).
- The built-in Administrator, the user whose id is exactly that word, is never restricted. The role of that name
  held by another user exempts nobody.
- No document flag exempts: code that saves a certificate in such a user's session is judged as that user.

WHAT SUCH A USER MAY DO to a customer certificate: the share, and nothing else. The share is the submit of a stored
Approved certificate (`certificate_rules.is_share`); the Approved lock lets that submit go only to the shared state,
and `certificate_rules.refuse_changes_at_share` refuses every change in it, both in the controller's
`before_validate`, which the framework runs before this module's doc event of that name. Reading and printing a
certificate are not judged here.

REFUSED, as a permission refusal with one sentence (`sentence`), in the doc events registered in hooks.py:

- any insert, an amendment included (an amendment is an insert that carries `amended_from`): `before_insert`;
- any save that is not the share: a Draft, another state, any other workflow action (the framework's workflow action
  is a save, a submit or a cancel of the document), a save through `frappe.client.set_value` or a bulk update, an
  import: `before_validate`, which the framework runs for every save and submit, also when validation is skipped;
- a save of a shared (submitted) certificate: `before_update_after_submit`, and `on_update_after_submit`, which
  also runs when validation is skipped;
- the cancel: `before_cancel`, and `on_cancel`, which also runs when validation is skipped;
- the delete: `on_trash`; the Discard of a draft: `before_discard`; a rename: `before_rename`.

The app's reason call for a withdrawal (`api.release_preview.withdraw`) and the preview before it (`for_action`)
ask `restricted` first, through `release_preview.not_allowed`, so such a user is told this rule and types no reason.
"""

import frappe
from frappe import _
from frappe.utils import escape_html

from amb_w_tds import certificate_rules as rules

# The two roles of decision 494. No other role is named in this module.
RESTRICTED_ROLES = ("Sales Manager", "Marketing Manager")
# The one user who is never restricted: the built-in one, by user id.
BUILT_IN_ADMINISTRATOR = "Administrator"
# The certificate types this rule judges: the ones that are shared.
JUDGED = tuple(rules.SHARED_STATE)

SENTENCE = "{0}: your user holds the role {1} and none of the roles that review or approve this certificate type, so it may only share an Approved certificate, exactly as it was approved. Nothing was changed."


def active_workflow(doctype):
	"""The active Workflow record of `doctype`, or None."""
	name = frappe.db.get_value("Workflow", {"document_type": doctype, "is_active": 1}, "name")
	return frappe.get_cached_doc("Workflow", name) if name else None


def other_roles(workflow, doctype):
	"""The roles `workflow` gives a transition of `doctype` other than the share, as a set; empty without a
	workflow. A row is the share when it leads from Approved to the type's shared state."""
	shared = rules.SHARED_STATE.get(doctype)
	roles = set()
	for row in (workflow.get("transitions") if workflow else None) or []:
		if row.get("state") == rules.APPROVED and row.get("next_state") == shared:
			continue
		if row.get("allowed"):
			roles.add(row.get("allowed"))
	return roles


def restricted(user, roles, workflow, doctype):
	"""The restricted role `user` holds (the first of `RESTRICTED_ROLES`) when the user may only share a
	certificate of `doctype`, else None. `roles` are the user's roles, `workflow` the type's active Workflow record
	or None. Pure: nothing is read here."""
	if doctype not in JUDGED or user == BUILT_IN_ADMINISTRATOR:
		return None
	held = set(roles or ())
	role = next((r for r in RESTRICTED_ROLES if r in held), None)
	if not role or held & other_roles(workflow, doctype):
		return None
	return role


def restricted_role(doctype):
	"""`restricted` for the session user and the site's active workflow. The workflow is read only for a user who
	holds one of the two roles."""
	if doctype not in JUDGED or frappe.session.user == BUILT_IN_ADMINISTRATOR:
		return None
	roles = frappe.get_roles()
	if not set(roles) & set(RESTRICTED_ROLES):
		return None
	return restricted(frappe.session.user, roles, active_workflow(doctype), doctype)


def sentence(doc, role, translate=None):
	"""The one sentence of the refusal, for the certificate `doc` and the restricted role the user holds."""
	t = translate or _
	return t(SENTENCE).format(" ".join(part for part in (t(doc.doctype), doc.name) if part), t(role))


def refuse(doc, method=None, *args, **kwargs):
	"""Every doc event of a customer certificate but `before_validate`: refuse the restricted user."""
	role = restricted_role(doc.doctype)
	if role:
		frappe.throw(escape_html(sentence(doc, role)), frappe.PermissionError, title=_("Not permitted"))


def before_validate(doc, method=None):
	"""A save or a submit: the share passes (what it may change is judged before this, see the module's text);
	everything else is refused to the restricted user."""
	if not doc.is_new() and rules.is_share(doc):
		return
	refuse(doc)
