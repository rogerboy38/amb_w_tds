"""TASKS-438 item E.1 (decision 523): the workflow state of every certificate is set once, explicitly, BEFORE the
migrate imports the certificates' workflows.

WHY BEFORE: the workflow fixture is imported by the fixture sync (`frappe.migrate.SiteMigration.post_schema_updates`
-> `sync_fixtures`), after the model sync. Its `Workflow.on_update` -> `update_default_workflow_status`
(frappe/workflow/doctype/workflow/workflow.py) sets every certificate whose state is EMPTY to the first state of
its docstatus, by one UPDATE: no Version, no Comment, `modified` unchanged. This patch is in `[pre_model_sync]`
(run by `run_schema_updates` before `frappe.model.sync.sync_all`), so it runs before both: on such a site it finds
the certificates still as they were, sets each state with a Comment that says so, and the framework then finds no
empty state of a docstatus the workflow knows.

It runs on the OLD schema of every site (the model sync has not run yet): every table and column it reads is looked
up first (`frappe.db.table_exists`, `frappe.db.has_column`). Prod (13.12.13) has no `filled_by`; TEST (13.12.26)
has it. On a site whose certificate type has no `filled_by` (or no `approved_by`) column, nothing of it was ever
recorded there: the column is read as empty for every certificate of that type (`''` stands in its place in the
query), so each of them counts as "no filler" (or "no approver"). A certificate type whose table or state column does
not exist is not read and nothing is written for it.

THE GROUPS (decision 523; state field `workflow_state_1` of COA AMB, `workflow_state` of COA AMB2):

| Group  | Condition                                                         | Target             |
|--------|-------------------------------------------------------------------|--------------------|
| (a)(b) | COA AMB, docstatus 1, no state                                    | Certificate Shared |
| (c)    | COA AMB, docstatus 1, a state other than Certificate Shared       | Certificate Shared |
| (d)    | COA AMB, docstatus 0, state Certificate Shared or Cancelled       | Draft              |
| (e)    | COA AMB, docstatus 2, a state other than Cancelled (or none)      | Cancelled          |
| (0)    | COA AMB2 or COA AMB, docstatus 0, no state                        | Draft              |
| (f)    | COA AMB2, docstatus 0, Approved, no filler or no approver         | unchanged, listed  |
| (x)    | COA AMB, docstatus 1, Certificate Shared, no filler or no approver | unchanged, listed  |

The groups are disjoint, and no condition matches a certificate whose state is already its target. (x) is read
on the stored states, before this patch writes: a certificate of (a)(b) or (c) without a filler or approver is in
(x) at the next run.

THE COUNT QUERY (printed first, as run on the site; on a site with every column and both tables it is the one
below; it reads only, and a reader can run it read-only on prod and on TEST):

    select '(a)(b)' as grp, count(*) as n from `tabCOA AMB`
     where docstatus = 1 and ifnull(`workflow_state_1`, '') = ''
    union all select '(c)', count(*) from `tabCOA AMB`
     where docstatus = 1 and ifnull(`workflow_state_1`, '') not in ('', 'Certificate Shared')
    union all select '(d)', count(*) from `tabCOA AMB`
     where docstatus = 0 and ifnull(`workflow_state_1`, '') in ('Certificate Shared', 'Cancelled')
    union all select '(e)', count(*) from `tabCOA AMB`
     where docstatus = 2 and ifnull(`workflow_state_1`, '') <> 'Cancelled'
    union all select '(0) COA AMB', count(*) from `tabCOA AMB`
     where docstatus = 0 and ifnull(`workflow_state_1`, '') = ''
    union all select '(0) COA AMB2', count(*) from `tabCOA AMB2`
     where docstatus = 0 and ifnull(`workflow_state`, '') = ''
    union all select '(f)', count(*) from `tabCOA AMB2`
     where docstatus = 0 and ifnull(`workflow_state`, '') = 'Approved'
       and (ifnull(`filled_by`, '') = '' or ifnull(`approved_by`, '') = '')
    union all select '(x)', count(*) from `tabCOA AMB`
     where docstatus = 1 and ifnull(`workflow_state_1`, '') = 'Certificate Shared'
       and (ifnull(`filled_by`, '') = '' or ifnull(`approved_by`, '') = '');

On prod (no `filled_by`) the two `ifnull(`filled_by`, '')` read `''`.

WHAT IT PRINTS, in this order, before any write: the count query; one line per group with its count, its target
(or "unchanged, listed only") and the names of its certificates (certificate names only: no person, no lot). Then,
with 0 certificates to change, "nothing written"; else one line per changed certificate (name, old state, new
state) and the totals.

HOW IT WRITES: the state field only, by one SQL UPDATE per certificate whose WHERE repeats the group's condition
(so a certificate changed meanwhile is not written); `modified`, `modified_by` and every other column are left as
they are; no save, no validation, no Version. Only when that UPDATE changed the row (the cursor's `rowcount`, DB-API
2.0, as Frappe reads it itself; every row a group's condition matches is changed, since no condition matches its
target) it gets ONE Comment (type Info) and counts as changed; a certificate changed or deleted between the select
and the UPDATE matches nothing, gets no Comment, is not counted, and is printed as "not written" (review of TASKS-438,
finding 4). The Comment:

    State set from <old> to <new> at the install (TASKS-438, decision 523); no release, no approval.

(<old> "(none)" when empty), inserted with `ignore_permissions` and no Version (`flags.ignore_version`; a patch
writes none for an insert anyway). The Comment DocType is the framework's own and exists on every site before any
model sync; an Info Comment sends no mail (only a Comment with a mention does) and no realtime update. Without its
table the patch writes nothing: no state is set without a Comment.

It never reads or writes a lot record. RUN AGAIN: every certificate it changed is at its target, which no condition
matches; a second run finds 0 and writes nothing.
"""

import frappe
from frappe.utils import cstr

NAME = "t438_certificate_states"
COA_AMB, COA_AMB2 = "COA AMB", "COA AMB2"
STATE_FIELD = {COA_AMB: "workflow_state_1", COA_AMB2: "workflow_state"}
DRAFT, APPROVED, SHARED, CANCELLED = "Draft", "Approved", "Certificate Shared", "Cancelled"
FILLER, APPROVER = "filled_by", "approved_by"
COMMENT = "Comment"
LISTED_ONLY = "unchanged, listed only"
NO_STATE = "(none)"
COMMENT_TEXT = (
	"State set from {old} to {new} at the install (TASKS-438, decision 523); no release, no approval."
)


def comment_text(old, new):
	return COMMENT_TEXT.format(old=cstr(old) or NO_STATE, new=new)


def _q(value):
	return "'" + value.replace("'", "''") + "'"


def readable(doctype):
	"""The certificate type's table and state column exist on this site."""
	return frappe.db.table_exists(doctype, cached=False) and frappe.db.has_column(
		doctype, STATE_FIELD[doctype]
	)


def column(doctype, name):
	"""`ifnull(<name>, '')`, or `''` when this site's table has no such column (nothing of it was recorded)."""
	return f"ifnull(`{name}`, '')" if frappe.db.has_column(doctype, name) else "''"


def groups():
	"""[(label, doctype, condition, target or None)] for the certificate types this site has, in the order of the
	ruling's table. `None`: listed only."""
	found = []
	amb = readable(COA_AMB)
	if amb:
		s = f"ifnull(`{STATE_FIELD[COA_AMB]}`, '')"
		found += [
			("(a)(b)", COA_AMB, f"docstatus = 1 and {s} = ''", SHARED),
			("(c)", COA_AMB, f"docstatus = 1 and {s} not in ('', {_q(SHARED)})", SHARED),
			("(d)", COA_AMB, f"docstatus = 0 and {s} in ({_q(SHARED)}, {_q(CANCELLED)})", DRAFT),
			("(e)", COA_AMB, f"docstatus = 2 and {s} <> {_q(CANCELLED)}", CANCELLED),
			("(0) COA AMB", COA_AMB, f"docstatus = 0 and {s} = ''", DRAFT),
		]
	if readable(COA_AMB2):
		s = f"ifnull(`{STATE_FIELD[COA_AMB2]}`, '')"
		missing = f"({column(COA_AMB2, FILLER)} = '' or {column(COA_AMB2, APPROVER)} = '')"
		found += [
			("(0) COA AMB2", COA_AMB2, f"docstatus = 0 and {s} = ''", DRAFT),
			("(f)", COA_AMB2, f"docstatus = 0 and {s} = {_q(APPROVED)} and {missing}", None),
		]
	if amb:
		s = f"ifnull(`{STATE_FIELD[COA_AMB]}`, '')"
		missing = f"({column(COA_AMB, FILLER)} = '' or {column(COA_AMB, APPROVER)} = '')"
		found.append(("(x)", COA_AMB, f"docstatus = 1 and {s} = {_q(SHARED)} and {missing}", None))
	return found


def count_query(found):
	"""The one read-only query that counts every group, as it is run on this site."""
	return "\nunion all ".join(
		f"select {_q(label)} as grp, count(*) as n from `tab{doctype}` where {where}"
		for label, doctype, where, _target in found
	)


def execute():
	result = {"counts": {}, "changed": [], "listed": {}, "not_written": []}
	found = groups()
	if not found:
		print(
			f"{NAME}: this site has neither certificate table with its state column; nothing read, nothing written"
		)
		return result
	query = count_query(found)
	print(f"{NAME}: count query:\n{query}")
	counts = {label: n for label, n in frappe.db.sql(query)}
	result["counts"] = counts
	rows = {}
	for label, doctype, where, target in found:
		field = STATE_FIELD[doctype]
		rows[label] = frappe.db.sql(
			f"select name, ifnull(`{field}`, '') as state from `tab{doctype}` where {where} order by name",
			as_dict=True,
		)
		names = ", ".join(r.name for r in rows[label]) or "none"
		print(f"{NAME}: {label} {doctype}: {counts.get(label, 0)} -> {target or LISTED_ONLY}: {names}")
		if target is None:
			result["listed"][label] = [r.name for r in rows[label]]
	to_change = sum(len(rows[label]) for label, _dt, _w, target in found if target)
	if not to_change:
		print(f"{NAME}: 0 certificates to change; nothing written")
		return result
	if not frappe.db.table_exists(COMMENT, cached=False):
		print(
			f"{NAME}: this site has no table of {COMMENT}; no state is set without its Comment: nothing written"
		)
		return result
	for label, doctype, where, target in found:
		if not target:
			continue
		field = STATE_FIELD[doctype]
		for row in rows[label]:
			frappe.db.sql(
				f"update `tab{doctype}` set `{field}` = %s where name = %s and {where}",
				(target, row.name),
			)
			if frappe.db._cursor.rowcount != 1:
				# changed (or deleted) since it was read: the UPDATE set nothing, so no Comment says it did
				result["not_written"].append((doctype, row.name))
				print(f"{NAME}: {doctype} {row.name}: changed since it was read; not written, no Comment")
				continue
			comment = frappe.get_doc(
				{
					"doctype": COMMENT,
					"comment_type": "Info",
					"reference_doctype": doctype,
					"reference_name": row.name,
					"content": comment_text(row.state, target),
				}
			)
			comment.flags.ignore_version = True
			comment.insert(ignore_permissions=True)
			result["changed"].append((doctype, row.name, row.state, target))
			print(f"{NAME}: {doctype} {row.name}: {row.state or NO_STATE} -> {target} (Comment added)")
	print(f"{NAME}: {len(result['changed'])} certificates changed, each with one Comment; modified not moved")
	return result
