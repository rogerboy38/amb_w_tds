"""TASKS-433 item C.8 (decision 498), TASKS-437 item D.2 (decision 515): the roles a new row of a certificate's
table "Filled By (all)" records.

"Every role the user held, at that moment, of those the workflow names for the certificate":

- THE ROLES THE WORKFLOW NAMES: the `allowed` role of each transition row of the certificate type's ACTIVE workflow,
  each role once, in the order of the workflow's transition rows (first row first). It is the source that
  `certificate_posts.workflow_roles` reads; that function keeps only the rows of one step (stored state -> state
  now), and a fill is an ordinary save that takes no step, so here every row counts.
- HELD AT THAT MOMENT: the roles of the session user when the save that first makes that user a filler runs
  (`frappe.get_roles()`: the user's own roles and the automatic ones).
- EVERY ONE: each role of that ordered list that the user holds, in the WORKFLOW's order (not in the order of the
  user's roles), joined by ", ". None (an empty `role`) when the user holds none of them, or when the certificate
  type has no active workflow. Until 13.12.36 only the first of them was recorded; a row written then keeps it.
- NEVER TOO LONG FOR THE COLUMN: `role` is a Data field, a column of `column_length()` characters (140, Frappe's
  default for Data, while the DocType gives the field no `length`). A longer value would make the save fail (the
  framework refuses it before the write, "will get truncated"; a row inserted directly, as `_note_filler_on_stored`
  does, is refused by the database in strict mode). So a value that would not fit is cut after the last whole role
  that fits, followed by ", " and `MORE`: the record says that roles were left out and never stops a fill. The
  shipped workflows never need the cut (longest values: 63 characters on COA AMB, 29 on COA AMB2).

It is a record of that moment and nothing else. No rule of the certificate reads it: the filler rule is per person
(`certificate_rules.is_filler_of`), so a role, held then or now, exempts nobody. That is also why this reader is not
in `certificate_rules`, which reads no role at all."""

import frappe
from frappe.utils import cint

FILLER_ROW_DOCTYPE = "COA Filler"
ROLE_FIELD = "role"
SEPARATOR = ", "
# What ends a value cut to the column's length: "more roles were held than this record shows".
MORE = "…"


def workflow_role_names(doctype):
	"""The roles the active workflow of `doctype` names, each once, in the order of its transition rows."""
	name = frappe.db.get_value("Workflow", {"document_type": doctype, "is_active": 1}, "name")
	workflow = frappe.get_cached_doc("Workflow", name) if name else None
	roles = []
	for row in (workflow.get("transitions") if workflow else None) or []:
		if row.get("allowed") and row.get("allowed") not in roles:
			roles.append(row.get("allowed"))
	return roles


def column_length():
	"""The characters the column `role` of a filler row holds, as the framework sizes and checks it: the field's own
	`length` (the DocType gives none; a site's Property Setter could), else Frappe's default for Data (140)."""
	field = frappe.get_meta(FILLER_ROW_DOCTYPE).get_field(ROLE_FIELD)
	return cint(field.get("length") if field else 0) or cint(frappe.db.VARCHAR_LEN)


def joined_within(roles, length):
	"""`roles` joined by ", " when that fits in `length` characters; else the most whole roles, from the first, that
	fit together with ", " and `MORE` after them; `MORE` alone when not even the first one fits so."""
	text = SEPARATOR.join(roles)
	if len(text) <= length:
		return text
	for count in range(len(roles) - 1, 0, -1):
		cut = SEPARATOR.join([*roles[:count], MORE])
		if len(cut) <= length:
			return cut
	return MORE


def held_now(doctype):
	"""-> every role of `workflow_role_names(doctype)` that the session user holds now, in that order, joined by ", "
	and cut to the column's length (`joined_within`); None when the user holds none of them."""
	named = workflow_role_names(doctype)
	if not named:
		return None
	held = set(frappe.get_roles())
	roles = [role for role in named if role in held]
	if not roles:
		return None
	return joined_within(roles, column_length())
