"""TASKS-427 item B.3 (decision 463): WHO CANCELS A SHARED CUSTOMER CERTIFICATE.

The cancel of a shared customer certificate (a submitted COA AMB: it takes the certificate's release away from its
lot) needs the role Quality Manager on EVERY path, whether or not it comes through the workflow:

- the workflow's Cancel (the form, `frappe.model.workflow.apply_workflow`, a bulk workflow action);
- the reason call `amb_w_tds.api.release_preview.withdraw`, with the workflow's action or without one (a plain cancel);
- `frappe.client.cancel`, the form's Cancel, a bulk cancel, a `doc.cancel()` of server code.

Each of them is the framework's cancel of the document, which runs `before_cancel` and `on_cancel` of the COA AMB
controller; both call `refuse_unless_quality_manager` (the framework skips `before_cancel` when the caller skips
validation, `on_cancel` it always runs). The reason call asks the same question first (`release_preview.not_allowed`),
so that nobody types a reason for a cancel that is then refused.

ONE user is exempt: the built-in Administrator, the user whose id is "Administrator". Not the role System Manager,
and not the role "Administrator" held by another user. Nothing else exempts: not a document flag that skips the
permission checks, not the right to cancel in Role Permission Manager (that right is asked as well, by the
framework). Server code is judged by its session user. A job put on the queue runs as the user who queued it
(`frappe.utils.background_jobs.execute_job` sets that user), so a cancel made in a worker for a user, a bulk cancel
for one, is judged as that user. Only a job of the scheduler and a console session run as the built-in
Administrator and pass; code that has set another user is judged as that user. The reason of decision 446 stays
mandatory for everybody, the Administrator included (`certificate_rules.refuse_withdrawal_without_reason`).

This rule lives here, and not in `certificate_rules`, because it is the one rule of the certificates with an
exemption: the rules of the approval and of the share exempt nobody.

Not judged here: the Reject of an Approved certificate (not submitted, so not shared: the workflow's role and the
Write permission decide), the internal certificate COA AMB2, an amendment (a new draft, approved again from the
start) and the deletion of a certificate that is already cancelled (the Delete permission decides)."""

import frappe
from frappe import _
from frappe.utils import escape_html

# The role that cancels or withdraws a shared customer certificate (decision 463).
CANCEL_ROLE = "Quality Manager"
# The one user who is exempt: the built-in Administrator, by user id.
BUILT_IN_ADMINISTRATOR = "Administrator"
# The certificate types whose submitted documents are shared customer certificates.
SHARED_CERTIFICATES = ("COA AMB",)


def missing(doc):
	"""None when the session user may cancel or withdraw the shared customer certificate `doc` by this rule, else ONE
	plain sentence that names the role that is missing. A document of another type is not judged."""
	if doc.doctype not in SHARED_CERTIFICATES:
		return None
	if frappe.session.user == BUILT_IN_ADMINISTRATOR:
		return None
	if CANCEL_ROLE in frappe.get_roles():
		return None
	return _(
		"{0} {1}: cancelling or withdrawing a shared customer certificate needs the role {2}, and your user does not hold it. Nothing was changed."
	).format(_(doc.doctype), doc.name, _(CANCEL_ROLE))


def refuse_unless_quality_manager(doc):
	"""`before_cancel` and `on_cancel` of COA AMB: refuse the cancel to a user without the role (see above), as a
	PermissionError whose one sentence names the role."""
	sentence = missing(doc)
	if sentence:
		frappe.throw(escape_html(sentence), frappe.PermissionError, title=_("Not permitted"))
