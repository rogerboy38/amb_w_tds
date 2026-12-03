"""TASKS-425 item D (decisions 442 and 446): what a workflow action on a certificate will do to its lot, asked
BEFORE the action, and the one way to withdraw a release with its reason. Item E (decision 447): the same question
for the final approval, for a confirmation that asks no reason.

The lot app (amb_w_spc) owns the lot's status, the walk down the hierarchy and the history rows; this app asks it,
late-bound (`certificate_rules._find_spc`), so this app keeps installing without it. The forms of COA AMB and COA
AMB2 call `for_action` when a workflow action is chosen: for an action that takes a release away from a lot they
show what it answers and ask the reason, then call `withdraw`. Nothing here decides a rule: the server refuses a
withdrawal without a reason on every path, whatever the form did (`certificate_rules.refuse_withdrawal_without_reason`).

Reads write nothing. With a lot app from before TASKS-425 (no `preview_withdrawal`) the answer says so
(`available` false) and the dialog shows no list; the action itself is not changed by that.
"""

from contextlib import contextmanager

import frappe
import frappe.permissions
from frappe import _
from frappe.utils import cint, escape_html

from amb_w_tds import cancel_role, sales_only_shares
from amb_w_tds import certificate_rules as rules

WITHDRAWAL = "withdrawal"
PREVIEW_WITHDRAWAL = "preview_withdrawal"
# TASKS-425 item E (decision 447): the final approval
APPROVAL = "approval"
PREVIEW_APPROVAL = "preview_approval"


def not_readable_certificate(doctype, name):
	"""TASKS-444 item N5 (decision 560): the one sentence for a certificate name the user may not read AND for one
	that does not exist. It is true in both cases, so it says nothing about which one it is."""
	return _("{0} {1}: your user may not read this certificate, or it does not exist.").format(
		_(doctype), name
	)


@contextmanager
def messages_taken_back():
	"""TASKS-444, second read (findings 1, 2 and 12): every message the block puts in the response's message log is
	taken back when it ends normally or with DoesNotExistError (any other fault keeps its message).

	A permission question asked WITHOUT a message still prints one: when the record-level check fails, Frappe's
	`frappe.permissions.has_permission` asks the doctype-level question again with its default `print_logs=True`
	(`permissions.py`, "elif has_permission(doc.doctype)"), and for a user without role read on the type that inner
	question prints "User … does not have doctype access via role permission …" (decorator
	`print_has_permission_check_logs`). `print_logs=False` or no `throw` does not reach the inner call.

	So the log's length is noted before the block and the log is cut back to it after: exactly what the block
	added, whether that is nothing, one message or more. `frappe.clear_last_message()` would take back one message
	whatever was added: one too few after the inner question's message, and under `frappe.flags.mute_messages`
	(where `msgprint` adds nothing) an earlier, unrelated message of the response."""
	mark = len(frappe.message_log)
	try:
		yield
	except frappe.DoesNotExistError:
		del frappe.message_log[mark:]
		raise
	del frappe.message_log[mark:]


def _certificate(doctype, name):
	"""The stored certificate, for a user who may read it. Only the two certificate types are served.

	TASKS-444 item N5 (decision 560): read is judged before anything is said about the name. A name the user may not
	read and a name that does not exist get the same answer: a PermissionError with `not_readable_certificate`'s
	sentence, and nothing else in the message log (the framework's "not found" message and its permission message
	are taken back, `messages_taken_back`; the read is asked through `holds`). Before, a name that did not exist was
	answered "not found" and one that existed "No permission", which told a user who may read neither which names
	exist."""
	if doctype not in rules.STATE_FIELD:
		frappe.throw(_("{0} is not a certificate.").format(doctype), title=_("Certificate"))
	try:
		with messages_taken_back():
			doc = frappe.get_doc(doctype, name)
	except frappe.DoesNotExistError:
		doc = None
	if doc is None or not holds(doc, "read"):
		# escaped: the desk shows a thrown message as markup, and the name is the caller's
		frappe.throw(
			escape_html(not_readable_certificate(doctype, name)),
			frappe.PermissionError,
			title=_("Not permitted"),
		)
	return doc


def lot_not_readable(lot):
	"""TASKS-444 item A1 (decision 558): None when the user may read lot record `lot` (or no lot is named), else the
	sentence the previews answer in place of what the lot app would list. Asked as the letter rules,
	`frappe.has_permission("Batch AMB", "read", lot)`. Every message the question prints is taken back
	(`messages_taken_back`): for a user without role read on Batch AMB the framework prints one even without
	`throw`, and a successful preview must carry none. A lot record that does not exist gets the same sentence (its
	"not found" message is taken back too): the preview says nothing about which lot names exist."""
	if not lot:
		return None
	try:
		with messages_taken_back():
			readable = frappe.has_permission(rules.LOT_DOCTYPE, "read", lot)
	except frappe.DoesNotExistError:
		readable = False
	if readable:
		return None
	return _("Your user may not read lot record {0}, so this dialog cannot show what changes there.").format(
		lot
	)


def _workflow(doctype):
	"""The certificate's active workflow (its states and transitions), or None."""
	name = frappe.db.get_value("Workflow", {"document_type": doctype, "is_active": 1}, "name")
	return frappe.get_cached_doc("Workflow", name) if name else None


def next_states(doc, action):
	"""[(next state, its docstatus)] of the workflow action `action` from the certificate's stored state, for every
	transition of that name (one per role), each state once. Empty without a workflow or such an action."""
	workflow = _workflow(doc.doctype)
	if not workflow or not action:
		return []
	docstatus_of = {row.get("state"): cint(row.get("doc_status")) for row in workflow.get("states") or []}
	state = rules.state_of(doc)
	found = []
	for row in workflow.get("transitions") or []:
		if row.get("state") == state and row.get("action") == action:
			target = (row.get("next_state"), docstatus_of.get(row.get("next_state")))
			if target not in found:
				found.append(target)
	return found


def cancelled_state(doctype):
	"""The workflow's state at docstatus 2 when it has exactly one, else None."""
	workflow = _workflow(doctype)
	states = [
		row.get("state")
		for row in (workflow.get("states") if workflow else None) or []
		if cint(row.get("doc_status")) == 2
	]
	return states[0] if len(set(states)) == 1 else None


def withdraws(doc, action=None):
	"""True when `action` on the stored certificate takes a release away from a lot (decision 442), by the same two
	rules the server enforces: an Approved certificate (not submitted) that goes to another state without being
	submitted (`certificate_rules.leaves_approved`: the Reject), and the cancel of a submitted COA AMB
	(`withdraw_on_cancel`). Without `action`: a plain cancel of a submitted COA AMB."""
	approved = cint(doc.docstatus) == 0 and rules.state_of(doc) == rules.APPROVED
	shared = cint(doc.docstatus) == 1 and doc.doctype in rules.SHARED_STATE
	if not action:
		return shared
	for state, docstatus in next_states(doc, action):
		if approved and state != rules.APPROVED and docstatus != 1:
			return True
		if shared and docstatus == 2:
			return True
	return False


# TASKS-426 item F (decision 455): the permissions of the certificate type that a withdrawal needs: Write when the
# action saves the certificate (the Reject); Write and then Cancel when it cancels it. The labels are the framework's.
PERMISSION_LABEL = {"cancel": "Cancel", "write": "Write"}


def holds(doc, ptype):
	"""Site run of TASKS-426 (item F.3): does the user hold the permission `ptype` on this certificate? The question
	of `Document.has_permission`, asked WITHOUT its message.

	`doc.has_permission(ptype)` is `frappe.permissions.has_permission(doc.doctype, ptype, doc)`, whose `print_logs`
	is then True: for a user who is refused, the framework adds a message of its own to the response's message log
	(`print_has_permission_check_logs`), and here that message is EMPTY (the inner question about the certificate
	type, also printing, takes the log away before the outer one prints it). The desk shows the messages of a
	successful answer after the call's own callback has run, and hides the message box first (`request.js`): so the
	form's sentence was replaced by a box titled "Message" with nothing in it.

	The same function is called here with `print_logs=False`: the same role permissions, `if_owner`, user
	permissions, shares and permission hooks, in the same order (the parameter decides only whether the message is
	printed); `ignore_permissions` on the document is honoured as `Document.has_permission` does. So `for_action`
	answers with no server message, and `withdraw`'s refusal carries its one sentence and nothing beside it.

	TASKS-444, second read (finding 1): `print_logs=False` does not reach the framework's inner doctype-level
	question, which prints for a user without role read on the type (a user who reads the record through a share
	or a user permission, say). What the question prints is therefore taken back (`messages_taken_back`)."""
	if doc.flags.ignore_permissions:
		return True
	with messages_taken_back():
		return bool(frappe.permissions.has_permission(doc.doctype, ptype, doc, print_logs=False))


def not_allowed(doc, action=None):
	"""TASKS-426 item F.3 (decision 455): None when the user holds the rights the withdrawal `action` needs on the
	stored certificate, else ONE plain sentence that names the right that is missing. Asked before the reason
	dialog is opened (`for_action`) and again by `withdraw`, so that nobody types a reason for an action that is then
	refused with a bare permission error.

	The rights that are then asked, in this order, and the FIRST one missing is named: the workflow's (the user
	holds a role of a transition of that name from the stored state; none without `action`, a plain cancel), then,
	for an action that cancels, the role Quality Manager (TASKS-427 item B.3, decision 463: `cancel_role.missing`),
	then the permissions of the certificate type: Write when the action saves the certificate (the Reject); Write and then
	Cancel when it cancels it (the framework's cancel is a save: `Document.save` asks Write, then
	`check_docstatus_transition` asks Cancel). It gives no right and takes none: the framework's own checks run as
	before (a transition's condition and the self-approval rule included, which are not judged here; the two
	withdrawals of the shipped workflows carry neither)."""
	# TASKS-433 item C.6 (decision 494): a user who may only share is told that rule first, whatever the action
	only_shares = sales_only_shares.restricted(
		frappe.session.user, frappe.get_roles(), _workflow(doc.doctype), doc.doctype
	)
	if only_shares:
		return sales_only_shares.sentence(doc, only_shares, _)
	cancels = not action
	if action:
		workflow = _workflow(doc.doctype)
		state = rules.state_of(doc)
		allowed = []
		for row in (workflow.get("transitions") if workflow else None) or []:
			if (
				row.get("state") == state
				and row.get("action") == action
				and row.get("allowed") not in allowed
			):
				allowed.append(row.get("allowed"))
		if not set(allowed) & set(frappe.get_roles()):
			return _(
				"{0} {1}: the workflow gives the action {2} to the role {3}, and your user does not hold it. Nothing was changed."
			).format(_(doc.doctype), doc.name, _(action), ", ".join(_(role) for role in allowed))
		cancels = any(docstatus == 2 for _state, docstatus in next_states(doc, action))
	if cancels:
		# TASKS-427 item B.3 (decision 463): the cancel of a shared customer certificate needs the role Quality Manager
		# whether or not it comes through the workflow (a plain cancel names no action, so no workflow role was asked
		# above; and a site's workflow may give its Cancel to another role). Only the built-in Administrator is
		# exempt. The controller asks again at the cancel itself (`cancel_role.refuse_unless_quality_manager`).
		no_role = cancel_role.missing(doc)
		if no_role:
			return no_role
	for needs in ("write", "cancel") if cancels else ("write",):
		if not holds(doc, needs):
			return _(
				"{0} {1}: your user does not hold the {2} permission on {0}, which this action needs. Nothing was changed. A System Manager can give it to your role in Role Permission Manager."
			).format(_(doc.doctype), doc.name, _(PERMISSION_LABEL[needs]))
	return None


# Review of TASKS-425 items D and E: the title of the Error Log written when the lot app's preview fails with
# anything but a refusal. Stable, so the faults can be found and counted.
PREVIEW_FAULT_TITLE = "Certificate release preview failed"


def _lot_preview(function, *args, **kwargs):
	"""-> {"available", "preview", "refused"}: what the lot app's preview answers; or `refused`, its message, when
	it refuses what the real call would refuse; or `available` False when the lot app or the function is not there,
	and when the preview fails with any other fault.

	Such a fault (a programming error or a data fault in the lot app's preview) is logged under
	`PREVIEW_FAULT_TITLE` and answered as "no preview": the dialog then says that the records cannot be listed and
	still asks the reason, or the confirmation. A preview is a read for a prompt; were its fault raised, no final
	approval and no Reject could be started from the form at all. Nothing of the server's rules is touched by
	this: the action itself runs the real call, which refuses what it refuses (a withdrawal without a reason
	included)."""
	found, _why, _absent = rules._find_spc(function)
	if found is None:
		return {"available": False, "preview": {}, "refused": None}
	try:
		return {"available": True, "preview": found(*args, **kwargs) or {}, "refused": None}
	except frappe.ValidationError as e:
		# the refusal is shown in the dialog, not as a message of its own
		frappe.clear_last_message()
		return {"available": True, "preview": {}, "refused": str(e)}
	except Exception:
		# TASKS-444 item A2 (decision 559): the title is written as a literal, as the app's lint test asks of every
		# `log_error` (`amb_w_tds/test_log_error_title.py`); it is `PREVIEW_FAULT_TITLE`, which a test holds equal
		frappe.log_error(
			title="Certificate release preview failed",
			message=f"{function}{args!r}\n{frappe.get_traceback()}",
		)
		return {"available": False, "preview": {}, "refused": None}


NO_LOT = {"available": True, "preview": {}, "refused": None}
# TASKS-438 item E.2: who refuses the final approval in its preview (`approval`'s `refused_by`)
REFUSED_BY_CERTIFICATE, REFUSED_BY_LOT_APP = "certificate", "lot app"


def _answer(doc, lot, asked):
	"""The dialog's data: the certificate, its lot, and the lot app's preview as it came (`records` in the order the
	real call writes them; the lot itself is not always among them)."""
	preview = asked["preview"]
	return {
		"doctype": doc.doctype,
		"name": doc.name,
		"lot": lot or None,
		# False: the lot app on this site has no preview (older than TASKS-425), so no list can be shown
		"available": asked["available"],
		"refused": asked["refused"],
		"becomes": preview.get("becomes"),
		"outcome": preview.get("outcome"),
		"records": [
			{
				"record": row.get("record"),
				"level": row.get("level"),
				"from": row.get("from"),
				"to": row.get("to"),
				"source_to": row.get("source_to"),
			}
			for row in preview.get("records") or []
		],
	}


@frappe.whitelist()
def withdrawal(doctype, name):
	"""What taking this certificate's release away would do: the lot records that would change and what each would
	become, from the lot app's `preview_withdrawal`, with the certificates that still stand for the lot as the real
	withdrawal passes them. A certificate without a lot changes no lot record (`lot` None, no records). Read only.

	TASKS-438 item E.5 (decision 528): `effect` is what the withdrawal does to the lot record, in the server's own
	words (`certificate_rules.withdrawal_effect`: "it takes the release away from lot record …" only when this
	certificate released it), and `released` says whether it did.

	TASKS-444 item A1 (decision 558): a user who may not read the lot record gets `lot_not_readable`, the sentence
	that says so, and nothing read from the lot: no records, levels or statuses, and `effect` and `released` None
	(both are read from the lot record's own release fields). The lot app is not asked. The server's refusals of the
	withdrawal itself are not changed by this."""
	doc = _certificate(doctype, name)
	lot = doc.get("batch_reference")
	hidden = lot_not_readable(lot)
	if hidden:
		return dict(_answer(doc, lot, NO_LOT), lot_not_readable=hidden, effect=None, released=None)
	asked = NO_LOT
	if lot:
		standing = rules.standing_certificates(lot, doc.doctype, doc.name)
		asked = _lot_preview(PREVIEW_WITHDRAWAL, doc.doctype, doc.name, lot, standing=standing)
	return dict(
		_answer(doc, lot, asked),
		lot_not_readable=None,
		effect=rules.withdrawal_effect(doc, lot),
		released=rules.what_it_gave(doc, lot)[0] == rules.RELEASED,
	)


def approves(doc, action):
	"""True when `action` on the stored certificate is the FINAL approval (decision 447): it takes a certificate
	that is not Approved to the state Approved (`certificate_rules.becomes_approved`). Review and Approve (Quality)
	lead to other states and are not."""
	if cint(doc.docstatus) != 0 or rules.state_of(doc) == rules.APPROVED:
		return False
	return any(state == rules.APPROVED for state, _docstatus in next_states(doc, action))


def product_name(doc):
	"""TASKS-426 item H.1: the name of the certificate's product, read from the Item (`Item.item_name` of
	`product_item`), so that the confirmation shows a name and not only a code. The certificate's own `item_name`
	is a copy fetched from its specification and is empty where the specification carries none (every certificate
	of the TASKS-425 site run); it is used only when the Item gives no name. None when there is neither."""
	product = doc.get("product_item")
	named = frappe.db.get_value("Item", product, "item_name") if product else None
	return named or doc.get("item_name") or None


@frappe.whitelist()
def approval(doctype, name):
	"""TASKS-425 item E (decision 447), for the confirmation the forms show before the final approval: the
	certificate's product (its code, and its name as the Item carries it: `product_name`), its lot, the lot's item or items (`certificate_rules.lot_items`: both item fields of the
	lot record), its Held rows, and what the lot would become, from the lot app's `preview_approval` with the
	certificates that still stand for the lot, as the real approval passes them. Read only; it decides nothing: the
	server's rules for the approval are what they were.

	`becomes` is None ("nothing") when no lot is named, when a row is Held (the approval is refused, decision 432)
	or when the certificate's result maps to no lot status; the lot app is then not asked. With a lot app that has
	no preview (`available` false), `by_result` says what this certificate's result alone maps to.

	TASKS-438 item E.2 (decision 525): when the approval would be refused whoever approves, because no filler is
	recorded on the certificate or no stock Batch is linked to its lot record or below it, `refused` is the server's
	own sentence (`certificate_rules.approval_refused_for`, the function the approval's refusals read their text
	from) and `refused_by` is "certificate"; the lot app is then not asked. A refusal of the lot app's preview has
	`refused_by` "lot app". The forms then show the sentence and Close only (decision 492).

	TASKS-444 item A1 (decision 558): a user who may not read the lot record gets `lot_not_readable`, the sentence
	that says so, and nothing read from the lot: no records, no `becomes` or `outcome`, no `lot_items`, and
	`by_result` None (it is what the lot would become). The lot app is not asked. The certificate's own facts are
	answered as before: its product, result, Held rows and its own refusal (`refused`, `refused_by` "certificate")."""
	doc = _certificate(doctype, name)
	lot = doc.get("batch_reference")
	result = doc.get("overall_result")
	held = rules.held_rows(doc)
	mapped = rules.RESULT_TO_LOT_STATUS.get(result)
	hidden = lot_not_readable(lot)
	asked = NO_LOT
	refused = rules.approval_refused_for(doc)
	if refused:
		asked = {"available": True, "preview": {}, "refused": refused}
	elif lot and not held and mapped and not hidden:
		others = rules.standing_certificates(lot, doc.doctype, doc.name)
		asked = _lot_preview(PREVIEW_APPROVAL, doc.doctype, doc.name, lot, result, others=others)
	answer = _answer(doc, lot, asked)
	answer.update(
		refused_by=(REFUSED_BY_CERTIFICATE if refused else REFUSED_BY_LOT_APP) if answer["refused"] else None,
		product=doc.get("product_item") or None,
		product_name=product_name(doc),
		lot_items=(rules.lot_items(lot) or []) if (lot and not hidden) else [],
		held_rows=held,
		result=result or None,
		by_result=mapped if (lot and not held and not hidden) else None,
		lot_not_readable=hidden,
	)
	return answer


@frappe.whitelist()
def for_action(doctype, name, action=None):
	"""Asked by the two forms when a workflow action is chosen: -> {"kind": "withdrawal", ...`withdrawal`} when the
	action takes a release away from a lot, {"kind": "approval", ...`approval`} when it is the final approval
	(TASKS-425 item E), else {"kind": None}. The kind is decided here, from the certificate's
	stored state and its workflow, not in the browser."""
	doc = _certificate(doctype, name)
	if withdraws(doc, action):
		# TASKS-426 item F.3: `not_allowed` is None, or the sentence that names the right the user lacks; the form then
		# shows it and asks no reason. It is judged FIRST: a user who is refused gets the sentence and nothing of the
		# lot (the lot app's preview is not run for them).
		missing = not_allowed(doc, action)
		if missing:
			return {
				"doctype": doc.doctype,
				"name": doc.name,
				"kind": WITHDRAWAL,
				"action": action,
				"not_allowed": missing,
			}
		return dict(withdrawal(doctype, name), kind=WITHDRAWAL, action=action, not_allowed=None)
	if approves(doc, action):
		return dict(approval(doctype, name), kind=APPROVAL, action=action)
	return {"kind": None, "action": action}


@frappe.whitelist(methods=["POST"])
def withdraw(doctype, name, action=None, reason=None):
	"""Take the release away, with its reason: run the workflow action `action` (the Reject of an Approved
	certificate, the Cancel of a shared COA AMB) through the framework's own `apply_workflow`, which checks the
	user's role and the transition as for any workflow action; without `action`, cancel a submitted COA AMB (the
	framework asks Write and Cancel). Either cancel needs the role Quality Manager (TASKS-427 item B.3, decision 463;
	only the built-in Administrator is exempt), asked here first and again at the cancel itself. The reason is given to the rules for this one call
	(`certificate_rules.withdrawal_reason_given`); they keep it on the certificate and pass it to the lot app.

	Refused here: a user without the workflow's role or without the permission the action needs (`not_allowed`: the
	sentence names the right; TASKS-426 item F.3), an empty reason, and an action that takes no release away (it
	needs no reason and is run by the workflow's own endpoint)."""
	doc = _certificate(doctype, name)
	if withdraws(doc, action):
		# TASKS-426 item F.3: the right that is missing, in a plain sentence, before a reason is asked or judged.
		# Escaped here: the desk shows a thrown message as markup (the forms escape `for_action`'s answer themselves).
		missing = not_allowed(doc, action)
		if missing:
			frappe.throw(escape_html(missing), frappe.PermissionError, title=_("Not permitted"))
	if not rules.clean_reason(reason):
		frappe.throw(
			_("A reason is required to withdraw {0} {1}.").format(_(doctype), name),
			title=_("Reason required"),
		)
	if not withdraws(doc, action):
		frappe.throw(
			_(
				"{0} {1}: this action takes no release away from a lot, so it is not run here. Use the workflow's action."
			).format(_(doctype), name),
			title=_("Not a withdrawal"),
		)
	with rules.withdrawal_reason_given(doc.doctype, doc.name, reason):
		if action:
			from frappe.model.workflow import apply_workflow

			return apply_workflow(doc.as_dict(), action)
		# The scratch-site run of TASKS-425: a plain cancel left the workflow state as it was ("Certificate Shared" on
		# a cancelled certificate). The workflow's cancelled state is set on the document BEFORE the cancel, as the
		# framework's own workflow action does (`frappe.model.workflow.apply_workflow`: `doc.set`, `doc.cancel()`,
		# then a "Workflow" comment), when the workflow has exactly one state at docstatus 2 and the certificate type
		# has the state field. The cancel's own update then writes it, and the cancel's Version shows it beside the
		# docstatus; nothing is written after the cancel. A cancel runs no `before_validate`, `validate` or
		# workflow validation, and the rules of the cancel (`before_cancel`, `on_cancel`) read the reason and the
		# lot, not the state. A cancel that is refused writes nothing. Who may cancel is not changed.
		state = cancelled_state(doc.doctype)
		field = rules.STATE_FIELD.get(doc.doctype)
		moves = bool(state and field and doc.meta.has_field(field) and doc.get(field) != state)
		if moves:
			doc.set(field, state)
		doc.cancel()
		if moves:
			doc.add_comment("Workflow", _(state))
		return doc
