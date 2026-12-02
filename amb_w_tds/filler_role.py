"""TASKS-433 item C.8 (decision 498): the role a new row of a certificate's table "Filled By (all)" records.

"The first role the user held, at that moment, of those the workflow names for the certificate":

- THE ROLES THE WORKFLOW NAMES: the `allowed` role of each transition row of the certificate type's ACTIVE workflow,
  each role once, in the order of the workflow's transition rows (first row first). It is the source that
  `certificate_posts.workflow_roles` reads; that function keeps only the rows of one step (stored state -> state
  now), and a fill is an ordinary save that takes no step, so here every row counts.
- HELD AT THAT MOMENT: the roles of the session user when the save that first makes that user a filler runs
  (`frappe.get_roles()`: the user's own roles and the automatic ones).
- THE FIRST: the first role of that ordered list that the user holds. None when the user holds none of them, or
  when the certificate type has no active workflow.

It is a record of that moment and nothing else. No rule of the certificate reads it: the filler rule is per person
(`certificate_rules.is_filler_of`), so a role, held then or now, exempts nobody. That is also why this reader is not
in `certificate_rules`, which reads no role at all."""

import frappe


def workflow_role_names(doctype):
	"""The roles the active workflow of `doctype` names, each once, in the order of its transition rows."""
	name = frappe.db.get_value("Workflow", {"document_type": doctype, "is_active": 1}, "name")
	workflow = frappe.get_cached_doc("Workflow", name) if name else None
	roles = []
	for row in (workflow.get("transitions") if workflow else None) or []:
		if row.get("allowed") and row.get("allowed") not in roles:
			roles.append(row.get("allowed"))
	return roles


def held_now(doctype):
	"""-> the first role of `workflow_role_names(doctype)` that the session user holds now, else None."""
	named = workflow_role_names(doctype)
	if not named:
		return None
	held = set(frappe.get_roles())
	return next((role for role in named if role in held), None)
