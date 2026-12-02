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

WHEN A CERTIFICATE WRITES ITS OWN ROWS none of this runs. The framework's `Document.insert` and
`Document.update_child_table` write a parent's rows with `db_insert` / `db_update`, and every `run_method` of
`frappe/model/document.py` is called on the document being saved itself, never on one of its rows (pinned on the
framework's source by the tests). So an event of a row is always somebody writing that row by itself, the
certificate's own save, share, cancel and Reject are not touched, and nothing is asked twice.

THE RULE HERE (finding 1, decision 494): the user who may only share a customer certificate
(`sales_only_shares.restricted_role`) writes none of its rows by itself. Refused with that rule's own sentence, as a
permission refusal, at every event the framework runs for a document saved by itself:

- `before_insert` (an insert);
- `before_validate` (a save and a submit, also when validation is skipped);
- `before_update_after_submit`, `on_update_after_submit` (a save of a submitted row; the second also runs when
  validation is skipped);
- `before_cancel`, `on_cancel` (the same pair for a cancel);
- `on_trash` (a delete), `before_discard` (a Discard), `before_rename` (a rename).
"""

import frappe
from frappe import _
from frappe.utils import escape_html

from amb_w_tds import certificate_rules as rules
from amb_w_tds import sales_only_shares

# The two certificate types whose rows are judged here.
CERTIFICATES = tuple(rules.STATE_FIELD)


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
	return sorted((t, n or "") for t, n in found if t in CERTIFICATES)


def refuse_restricted(doc, method=None, *args, **kwargs):
	"""doc_events hook, first at every event of every row DocType of the customer certificate (and called first by
	the controller of `COA Filler`): the user who may only share writes no row of a customer certificate by
	itself. The sentence is the rule's own, naming the certificate, not the row."""
	for parenttype, parent in owners(doc):
		role = sales_only_shares.restricted_role(parenttype)
		if role:
			certificate = frappe._dict(doctype=parenttype, name=parent)
			frappe.throw(
				escape_html(sales_only_shares.sentence(certificate, role)),
				frappe.PermissionError,
				title=_("Not permitted"),
			)
