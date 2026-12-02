"""A ROW OF A CERTIFICATE WRITTEN BY ITSELF. Review of TASKS-433, findings 1 and 2.

The framework lets a caller save, insert, delete, rename, submit, cancel or discard a child row BY ITSELF
(`frappe.client.save`, `frappe.desk.form.save.savedocs`, `frappe.client.bulk_update` on the row DocType,
`frappe.handler.run_doc_method`). It then asks the rights of the row's PARENT (`permissions.has_child_permission`)
and runs only the ROW's own events: no event of the certificate runs, so no rule of the certificate is asked. The
rules that must hold on that path are here, as doc events of every row DocType of the certificates (hooks.py), and
called first by the controller of `COA Filler`.

WHICH ROWS ARE JUDGED: a row whose parent is a certificate, by the parent the caller SENDS and by the parent the
row HAS in the database (`owners`): the caller chooses what is sent, not what is stored, so a row cannot leave a
certificate unjudged with `parent` or `parenttype` changed in the same call. Two of the row DocTypes belong to
other apps and are carried by other documents too: `SPC Batch Parameter` (the lot app: Batch AMB, SPC Batch Record)
and `Customer Item` (ERPNext: its Promotional Scheme; here also an Item and a specification, by Custom Fields).
`COA Quality Test Parameter`, `COA Preservative` and `COA Filler` are carried by the two certificates only. A row
of any other parent is not judged here.

WHEN A CERTIFICATE WRITES ITS OWN ROWS none of the row rules runs. The framework's `Document.insert` and
`Document.update_child_table` write a parent's rows with `db_insert` / `db_update`, and every `run_method` of
`frappe/model/document.py` is called on the document being saved itself, never on one of its rows (pinned on the
framework's source by the tests). One exception, in `frappe/model/naming.py`: at a parent's INSERT,
`Document.set_new_name` names each row with `naming.set_new_name`, which runs that ROW's `before_naming` and
`autoname`. No rule of this module, and no hook of this app, is registered on those two events of a row DocType,
so the certificate's own save, share, cancel and Reject are not touched, and nothing is asked twice: every event
a rule here stands on is somebody writing that row by itself.

A ROW TAKEN BY ANOTHER PARENT'S SAVE (review of TASKS-433, second read, finding 1) is the path the row rules cannot
see: a parent's save points every row it carries at itself and writes it by name, running no event of the row.
That path is closed by `refuse_taking_rows`, a doc event of every PARENT (see its text).

A PARENTTYPE IS COMPARED AS THE DATABASE COMPARES IT (second read, finding 2): case-, accent- and
trailing-space-blind (`certificate_rules.certificate_type`). A row sent with "coa amb" or "COA AMB " as its
parenttype is refused first (`refuse_misspelled_parenttype`); a stored one is judged as a row of that
certificate.

THE RULE HERE (finding 1, decision 494): the user who may only share a customer certificate
(`sales_only_shares.restricted_role`) writes none of its rows by itself. Refused with that rule's own sentence, as a
permission refusal, at every event the framework runs for a document saved by itself:

- `before_insert` (an insert);
- `before_validate` (a save and a submit, also when validation is skipped);
- `before_update_after_submit`, `on_update_after_submit` (a save of a submitted row; the second also runs when
  validation is skipped);
- `before_cancel`, `on_cancel` (the same pair for a cancel);
- `on_trash` (a delete), `before_discard` (a Discard), `before_rename` (a rename).

THE SECOND RULE (findings 1, last point, and 2), for EVERYONE and for the rows of both certificates: A ROW IS NEVER
WRITTEN BY ITSELF ONCE IT IS SHARED OR CANCELLED (`refuse_once_settled`). The framework's check of a save of a
submitted document compares neither `parent`, `parenttype`, `parentfield` nor `idx`, so a submitted row saved by
itself could be moved to another certificate or re-ordered; its cancel runs no validation at all and writes every
column sent; a Discard sets a draft row's docstatus by a column write. Refused:

- whatever the row's state, the events that only a submitted or cancelled row, or a row becoming one, runs:
  `before_submit`, `before_update_after_submit`, `on_update_after_submit`, `before_cancel`, `on_cancel`,
  `before_discard`;
- at `before_insert`, `before_validate`, `on_trash` and `before_rename`: a row that carries docstatus 1 or 2 (sent
  or stored), and a row whose certificate, sent or stored, is submitted or cancelled. `before_validate` also runs
  when validation is skipped, and is where a submit of a row is stopped first.

A draft row of a draft certificate is not judged by this rule (the Approved lock and the filler rules judge it,
after this one). A `COA Filler` row is refused all of these events in ANY state by its own controller.
"""

import frappe
from frappe import _
from frappe.utils import cint, escape_html

from amb_w_tds import certificate_rules as rules
from amb_w_tds import sales_only_shares

# The two certificate types whose rows are judged here.
CERTIFICATES = tuple(rules.STATE_FIELD)
# docstatus 1 (submitted: a shared certificate) and 2 (cancelled)
SETTLED = (1, 2)
# The events the framework runs only for a row that is submitted or cancelled, or becomes so in this call.
SETTLING_EVENTS = (
	"before_submit",
	"before_update_after_submit",
	"on_update_after_submit",
	"before_cancel",
	"on_cancel",
	"before_discard",
)
SETTLED_SENTENCE = (
	"A row of a shared or cancelled certificate cannot be changed by itself; nothing was changed."
)

# Review of TASKS-433 (second read), finding 1: the row DocTypes of the certificates' tables, and every DocType that
# carries one of them in a Table field (its DocType file in Frappe, ERPNext, the lot app or this app, or this app's
# Custom Field fixture; pinned against those files by the tests). `refuse_taking_rows` is a doc event of each.
ROW_DOCTYPES = (
	"COA Quality Test Parameter",
	"SPC Batch Parameter",
	"Customer Item",
	"COA Preservative",
	"COA Filler",
)
PARENT_DOCTYPES = (
	"COA AMB",
	"COA AMB2",
	"Batch AMB",
	"SPC Batch Record",
	"Promotional Scheme",
	"Item",
	"TDS Product Specification",
)
# The events of a parent that run BEFORE the framework writes its rows: a save and a submit (also when validation
# is skipped), a save of a submitted document, a cancel.
TAKING_EVENTS = ("before_validate", "before_update_after_submit", "before_cancel")
TAKING_SENTENCE = "A row of certificate {0} cannot be taken into {1} {2}; nothing was saved."
MISSPELLED_SENTENCE = "The parent type of a row of {0} must be written exactly as {0}; nothing was saved."


def stored_row(doc):
	"""Where the row is in the database (`parenttype`, `parent`, `docstatus`), or None for a row that is not
	stored. Read by the row's name, never taken from the caller."""
	if not doc.get("name"):
		return None
	return frappe.db.get_value(
		doc.doctype, doc.get("name"), ["parenttype", "parent", "docstatus"], as_dict=True
	)


def owners(doc, stored="read"):
	"""The certificates this row belongs to, as (type, name) pairs in a fixed order: the one the caller sends and
	the one the row has in the database (`stored`: what `stored_row` answered, when the caller has it already).
	Empty for a row of any other parent."""
	if stored == "read":
		stored = stored_row(doc)
	found = {(doc.get("parenttype"), doc.get("parent"))}
	if stored:
		found.add((stored.get("parenttype"), stored.get("parent")))
	# second read, finding 2: a parenttype is a certificate as the database compares it ("coa amb", "COA AMB ")
	found = {(rules.certificate_type(t), n or "") for t, n in found}
	return sorted((t, n) for t, n in found if t)


def refuse_misspelled_parenttype(doc):
	"""Review of TASKS-433 (second read), finding 2: a row sent BY ITSELF whose `parenttype` names a certificate as
	the database compares it but is not that DocType's exact name ("coa amb", "COA AMB ") is refused. The database
	would file it under the certificate, while a rule that compared the text exactly would not see it; such a
	spelling is never legitimate (the framework writes the exact name of the parent). Called first by both rules of
	this module, so at every event of every row DocType of the certificates."""
	sent = doc.get("parenttype")
	certificate = rules.certificate_type(sent)
	if certificate and sent != certificate:
		frappe.throw(_(MISSPELLED_SENTENCE).format(certificate), title=_("Not permitted"))


def refuse_restricted(doc, method=None, *args, **kwargs):
	"""doc_events hook, first at every event of every row DocType of the customer certificate (and called first by
	the controller of `COA Filler`): the user who may only share writes no row of a customer certificate by
	itself. The sentence is the rule's own, naming the certificate, not the row."""
	refuse_misspelled_parenttype(doc)
	for parenttype, parent in owners(doc):
		role = sales_only_shares.restricted_role(parenttype)
		if role:
			certificate = frappe._dict(doctype=parenttype, name=parent)
			frappe.throw(
				escape_html(sales_only_shares.sentence(certificate, role)),
				frappe.PermissionError,
				title=_("Not permitted"),
			)


def is_settled(doc, method=None):
	"""True when `doc` is a row of a certificate that may not be written by itself under the second rule of this
	module: `method` is one of `SETTLING_EVENTS`, or the row (sent or stored) carries docstatus 1 or 2, or one of
	its certificates (sent or stored) is submitted or cancelled in the database."""
	stored = stored_row(doc)
	certificates = owners(doc, stored)
	if not certificates:
		return False
	if method in SETTLING_EVENTS:
		return True
	if cint(doc.get("docstatus")) in SETTLED or (stored and cint(stored.get("docstatus")) in SETTLED):
		return True
	return any(
		cint(frappe.db.get_value(parenttype, parent, "docstatus")) in SETTLED
		for parenttype, parent in certificates
		if parent
	)


def refuse_once_settled(doc, method=None, *args, **kwargs):
	"""doc_events hook on every row DocType of the certificates, after `refuse_restricted`: nobody writes a row of
	a shared or cancelled certificate by itself (see the module's text). No role, user or flag is read."""
	refuse_misspelled_parenttype(doc)
	if is_settled(doc, method):
		frappe.throw(_(SETTLED_SENTENCE), title=_("Not permitted"))


def refuse_taking_rows(doc, method=None, *args, **kwargs):
	"""doc_events hook of every DocType in `PARENT_DOCTYPES`, at `TAKING_EVENTS` (review of TASKS-433, second read,
	finding 1): a save of a document NEVER takes over a stored row of a certificate it is not.

	When a parent is saved, the framework points every row of its tables at itself (`set_parent_in_children`) and
	writes each row that carries a name with `UPDATE ... WHERE name = %s` (`Document.update_child_table`), running
	no event of the row. So a document saved with, in one of its tables, the name of a row of a COA AMB or
	a COA AMB2 would move that row out of the certificate, whatever the certificate's state and whoever saves.

	For each Table field whose row DocType is one of `ROW_DOCTYPES`, the rows that carry a name and are not new are
	read from the database, ONE query per row DocType; a row stored under a certificate whose stored parent, type or
	table differs from this save's is refused. Compared as the database compares them (`rules.folded`): a stored
	"coa amb" row of this very certificate is its own. Rows stored under any other parent, or not stored, are not
	judged. A new document is not judged: the framework renames every row of an insert (`set_new_name`) and writes
	it with an INSERT, which cannot take a stored row."""
	if doc.is_new():
		return
	sent = {}  # row DocType -> {the row's name as sent: the table it is sent in}
	for df in doc.meta.get_table_fields():
		if df.options not in ROW_DOCTYPES:
			continue
		for row in doc.get(df.fieldname) or []:
			if row.get("name") and not row.is_new():
				sent.setdefault(df.options, {})[row.get("name")] = df.fieldname
	for row_doctype in sorted(sent):
		field_of = {rules.folded(name): field for name, field in sent[row_doctype].items()}
		stored = frappe.db.get_values(
			row_doctype,
			{"name": ["in", sorted(sent[row_doctype])]},
			["name", "parent", "parenttype", "parentfield"],
			as_dict=True,
		)
		for row in stored:
			certificate = rules.certificate_type(row.get("parenttype"))
			if not certificate:
				continue
			field = field_of.get(rules.folded(row.get("name")))
			if (
				certificate == doc.doctype
				and rules.folded(row.get("parent")) == rules.folded(doc.name)
				and rules.folded(row.get("parentfield")) == rules.folded(field)
			):
				continue
			frappe.throw(
				escape_html(_(TAKING_SENTENCE).format(row.get("parent"), _(doc.doctype), doc.name)),
				title=_("Not permitted"),
			)
