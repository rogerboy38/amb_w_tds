"""TASKS-427 item B.6 (decision 470): the certificates' posts in Raven.

Three posts, one text each (`text_of`):

- the SHARE of a customer certificate (COA AMB, Approved -> Certificate Shared): the certificate's name, the
  product's code and its name as the Item carries it, the lot record, the result and the release date (the
  certificate's approval date; TASKS-438 item E.6);
- a LOT RELEASE: the final approval of a certificate (either type) that names a lot record: the lot record, its
  quality status after the lot app wrote it, the certificate, and who approved AS A ROLE;
- a WITHDRAWAL: the Reject of an Approved certificate (either type) or the cancel of a shared COA AMB that names a
  lot record: the lot record, its status after, the certificate, and who withdrew as a role. It says "after the
  release by … was withdrawn" only when this certificate had released that record; otherwise that it had not, and
  either that the withdrawal did not change the record's status or which status from this certificate was taken
  away (review of TASKS-438, finding 1: the same decision as the withdrawal's other texts, item E.5,
  `certificate_rules.what_it_gave`, read before the lot app wrote: `withdrawal_found`).

No post names a person: neither a user id nor a full name is read. The withdrawal's reason is not in the post (a
reason is free text and may name somebody); it is in the certificate's history and in the lot's.

WHERE THEY ARE WRITTEN. Doc events of the two certificates registered in hooks.py, which the framework runs after
the controller's own method: `on_update` (after `certificate_rules.write_lot` released the lot or took the release
back), `on_cancel` of COA AMB (after `withdraw_on_cancel`), `on_submit` of COA AMB (the share). Here only the facts
of the post are read (`facts_of`: no write), and a job is queued AFTER the transaction is committed: an action that
is rolled back posts nothing. The job (`send`) finds the channel and the bot, builds the text in the site's
language and sends it through Raven's own bot (`Raven Bot.send_message`, as Raven's document notifications do).

A POST NEVER BLOCKS (decision 328). Everything here runs inside `try`: a site without Raven queues nothing; a
failure to read the facts, to queue the job or to send the message leaves the approval, share, cancel or
withdrawal as it is, and writes ONE line in the site's log file (`frappe.logger`, at the level ERROR, which is the
level a site writes by default: `not_posted`), never an Error Log and never a message to the user. Mail being muted changes nothing here: a post is not mail.

WHICH CHANNEL AND BOT (never typed into this code; `where`):

1. TDS Settings, section "Raven posts of the certificates" (TASKS-433 item C.7, decision 495), each field by
   itself when filled: `coa_raven_bot` (the Raven Bot, by the name of its record), `coa_quality_raven_channel` (the
   lot posts) and `coa_share_raven_channel` (the share post); a channel is named by its id or by its channel name
   (`channel_id`). They are Data fields, not Links: the settings are shipped to every site, and a Link to a DocType
   of an app that is not installed cannot be saved or customised there. The settings are read in the job, straight
   from the stored values (`settings`): no permission of a user is asked.
2. for a field left empty, what the site already has: the Raven Document Notification of COA AMB on "Submit" (the
   site's own share post: its `sender` bot and its static Channel recipients), enabled or not, the enabled one
   first.

With neither, nothing is posted (one log line).

A FIELD THAT IS FILLED IS THE SITE'S STATED INTENT (review of TASKS-433, finding 8). When its value names no record
(a mistyped bot; a channel value that is neither a channel's id nor the channel name of exactly one channel), the
post is NOT sent and does NOT fall back to the notification's bot or channels: it would go where the site did not
say. The one log line then says that the VALUE of that field names no bot, or resolves to no channel, naming the
field, and not that nothing is configured.

The three keys of the same names in site_config.json, which
TASKS-427 read first, are NOT read any more: a site that had set them types the values into TDS Settings.

THE SHARE POST AND THE SITE'S OWN ONE. No code and no fixture of this app wrote the share post before this item: on
the sites it is a Raven Document Notification record, whose text is a template in the site's database. While such a
record is ENABLED for COA AMB on "Submit", Raven sends it and this module sends no share post (never two). When it
is disabled or absent, the text here is the share post.
"""

import frappe
from frappe import _
from frappe.utils import cint, cstr, escape_html, formatdate

from amb_w_tds import certificate_rules as rules

RAVEN_APP = "raven"
BOT_DOCTYPE = "Raven Bot"
CHANNEL_DOCTYPE = "Raven Channel"
NOTIFICATION = "Raven Document Notification"
NOTIFICATION_RECIPIENTS = "Raven Document Notification Recipients"
SHARED_CERTIFICATE = "COA AMB"
SHARE_EVENT = "Submit"

# TASKS-433 item C.7 (decision 495): the three fields of TDS Settings (a Single)
SETTINGS = "TDS Settings"
BOT_FIELD = "coa_raven_bot"
SHARED, RELEASED, WITHDRAWN = "shared", "released", "withdrawn"
CHANNEL_FIELD = {
	SHARED: "coa_share_raven_channel",
	RELEASED: "coa_quality_raven_channel",
	WITHDRAWN: "coa_quality_raven_channel",
}

SEND = "amb_w_tds.certificate_posts.send"
LOG = "amb_w_tds.certificate_posts"
LOT_STATUS_FIELD = "quality_status"
# TASKS-440 item H.3 (decision 535): the translation context of a lot status value (the lot DocType)
LOT_STATUS_CONTEXT = rules.LOT_DOCTYPE
# When the acting user holds no role of the workflow step: the first of these the user holds is named.
KNOWN_ROLES = ("Quality Manager", "Quality User", "Sales Manager", "Marketing Manager", "System Manager")
NO_ROLE = "a role outside the workflow"


# ---------------------------------------------------------------------------------------------------------------
# in the request: the facts of a post, and the job queued after the commit
# ---------------------------------------------------------------------------------------------------------------


def not_posted(why):
	"""ONE line in the site's log file; never an Error Log, never a message, never an exception.

	At the level ERROR (TASKS-427 site defect 4): Frappe's logger writes ERROR and above unless the site configures
	a log level or the process is the development server (`frappe/utils/logger.py`: `default_log_level`, and
	`logger.setLevel(frappe.log_level or default_log_level)` in `get_logger`), so the `.warning(...)` that stood
	here was dropped on every site and nothing recorded a post that was not sent. A line of this logger is a line
	in `logs/amb_w_tds.certificate_posts.log` (the bench's and the site's); it is not an Error Log row (a logger has
	file handlers only)."""
	try:
		frappe.logger(LOG).error(f"certificate post not sent: {why}")
	except Exception:
		pass


def raven_installed():
	return RAVEN_APP in frappe.get_installed_apps()


def workflow_roles(doctype, state_before, state_after):
	"""The roles the certificate's active workflow gives the step from `state_before` to `state_after`."""
	name = frappe.db.get_value("Workflow", {"document_type": doctype, "is_active": 1}, "name")
	workflow = frappe.get_cached_doc("Workflow", name) if name else None
	roles = []
	for row in (workflow.get("transitions") if workflow else None) or []:
		if row.get("state") == state_before and row.get("next_state") == state_after:
			if row.get("allowed") and row.get("allowed") not in roles:
				roles.append(row.get("allowed"))
	return roles


def acting_role(doc):
	"""Who acted, AS A ROLE: the first role of the workflow step just taken (stored state -> state now) that the
	session user holds; else the first of `KNOWN_ROLES` the user holds; else none. Never a name or a user id."""
	held = set(frappe.get_roles())
	before = doc.get_doc_before_save()
	step = workflow_roles(doc.doctype, rules.state_of(before) if before else None, rules.state_of(doc))
	for role in [*step, *KNOWN_ROLES]:
		if role in held:
			return role
	return None


def product_name(doc):
	"""The product's name as the Item carries it, else the certificate's own copy (as the approval's confirmation
	reads it, `api.release_preview.product_name`); None when there is neither."""
	product = doc.get("product_item")
	named = frappe.db.get_value("Item", product, "item_name") if product else None
	return named or doc.get("item_name") or None


def withdrawal_found(doc, lot):
	"""-> (gave, status): what lot record `lot` said of this certificate when the withdrawal found it
	(`certificate_rules.what_it_gave`: RELEASED, DECIDED or None, and the record's status from this certificate).
	This runs after the lot app wrote the record, which no longer names the certificate then; so it is the answer
	the withdrawal read BEFORE the lot app wrote, kept on the document by `certificate_rules.keep_withdrawal_reason`
	(the read the Comment's text comes from). When this save kept none for that lot record (the lot app was not
	called by it, so the record is as the withdrawal found it), the record is read now. Reads only."""
	kept = getattr(doc, "_withdrawal_gave", None)
	if kept and kept[0] == lot:
		return kept[1], kept[2]
	return rules.what_it_gave(doc, lot)


def facts_of(kind, doc, lot=None):
	"""What a post says, as plain values (they travel to the job). Reads only. A withdrawal also carries `gave` and
	`gave_status` (`withdrawal_found`), decided here in the request, not in the job."""
	facts = {
		"kind": kind,
		"doctype": doc.doctype,
		"name": doc.name,
		"product": doc.get("product_item") or None,
		"product_name": product_name(doc),
		"lot": lot or None,
		"status": (frappe.db.get_value(rules.LOT_DOCTYPE, lot, LOT_STATUS_FIELD) or None) if lot else None,
		"result": doc.get("overall_result") or None,
		"role": acting_role(doc),
		# TASKS-438 item E.6 (decision 522): the certificate's approval date, for the share post (as text: it travels
		# to the job); None when the certificate records none
		"approval_date": cstr(doc.get("approval_date")) or None,
	}
	if kind == WITHDRAWN:
		gave, status = withdrawal_found(doc, lot)
		facts.update(gave=gave or None, gave_status=cstr(status) or None)
	return facts


def post(kind, doc, lot=None):
	"""Queue one post for after the commit. Never raises. -> True when a job will be queued."""
	try:
		if not raven_installed():
			return False
		facts = facts_of(kind, doc, lot)

		def queue():
			try:
				frappe.enqueue(SEND, queue="short", facts=facts)
			except Exception as e:
				not_posted(f"{kind} {facts.get('doctype')} {facts.get('name')}: not queued ({e!r})")

		frappe.db.after_commit.add(queue)
		return True
	except Exception as e:
		not_posted(f"{kind} {doc.get('doctype')} {doc.get('name')}: {e!r}")
		return False


def on_update(doc, method=None):
	"""Both certificates: the final approval released the lot; the Reject of an Approved certificate took the
	release back. A certificate that names no lot record has no lot post. TASKS-428 item F.2: nor has a Receipt
	certificate (its specification of type Receipt): it releases no lot and takes no release back."""
	try:
		if doc.doctype not in rules.STATE_FIELD:
			return
		if not (rules.becomes_approved(doc) or rules.leaves_approved(doc)):
			return
		if rules.is_receipt_certificate(doc):
			return
		if rules.becomes_approved(doc):
			kind, lot = RELEASED, doc.get("batch_reference")
		elif rules.leaves_approved(doc):
			# the lot record it named when it was approved, as `certificate_rules.note_lot_move` reads it
			kind, lot = WITHDRAWN, rules._before(doc).get("batch_reference")
		else:
			return
	except Exception as e:
		return not_posted(f"{doc.get('doctype')} {doc.get('name')}: {e!r}")
	if lot:
		post(kind, doc, lot)


def on_cancel(doc, method=None):
	"""COA AMB: the cancel of a shared certificate took its release back."""
	if doc.doctype in rules.SHARED_STATE and doc.get("batch_reference"):
		post(WITHDRAWN, doc, doc.get("batch_reference"))


def on_submit(doc, method=None):
	"""COA AMB: the share."""
	if doc.doctype in rules.SHARED_STATE:
		post(SHARED, doc, doc.get("batch_reference"))


# ---------------------------------------------------------------------------------------------------------------
# in the job: the channel, the bot, the text, the message
# ---------------------------------------------------------------------------------------------------------------


def share_notification():
	"""The site's own share post: the Raven Document Notification of COA AMB on "Submit" (the enabled one first,
	then the one changed last) -> {"name", "enabled", "sender", "channels"}, or None."""
	rows = frappe.get_all(
		NOTIFICATION,
		filters={"document_type": SHARED_CERTIFICATE, "send_alert_on": SHARE_EVENT},
		fields=["name", "enabled", "sender", "modified"],
	)
	if not rows:
		return None
	rows.sort(key=lambda row: (cint(row.get("enabled")), cstr(row.get("modified"))), reverse=True)
	row = rows[0]
	channels = frappe.get_all(
		NOTIFICATION_RECIPIENTS,
		filters={
			"parent": row.get("name"),
			"parenttype": NOTIFICATION,
			"channel_type": "Channel",
			"variable_type": "Static",
		},
		pluck="value",
		order_by="idx asc",
	)
	return {
		"name": row.get("name"),
		"enabled": cint(row.get("enabled")),
		"sender": row.get("sender") or None,
		"channels": [c for c in channels if c],
	}


def channel_id(value):
	"""A Raven Channel named by its id, else by its channel name when exactly one channel has it; else None."""
	if not value:
		return None
	if frappe.db.exists(CHANNEL_DOCTYPE, value):
		return value
	named = frappe.get_all(CHANNEL_DOCTYPE, filters={"channel_name": value}, pluck="name", limit=2)
	return named[0] if len(named) == 1 else None


def settings():
	"""The three fields of TDS Settings as stored, each a text or None. Read from the Single's stored values, so
	without a permission of the job's user, and without an error on a site where a field was never saved."""
	stored = frappe.db.get_singles_dict(SETTINGS) or {}
	return {
		field: cstr(stored.get(field)).strip() or None
		for field in (BOT_FIELD, *dict.fromkeys(CHANNEL_FIELD.values()))
	}


def _source(field, value, notification, found=True):
	"""Where a bot or a channel was looked for, for the log line of a post that is not sent. `found` is False when
	the field is filled and its value names no record."""
	if value and not found:
		return f"{SETTINGS} {field} is filled, but its value names no record"
	if value:
		return f"{SETTINGS} {field}"
	if notification.get("name"):
		return f"{SETTINGS} {field} is empty; {NOTIFICATION} {notification.get('name')}"
	return f"{SETTINGS} {field} is empty; no {NOTIFICATION} of {SHARED_CERTIFICATE} on {SHARE_EVENT}"


def where(kind, notification=None):
	"""-> {"bot", "channels", "source", "unresolved"}: the bot and the channels of a post of `kind` (see the
	module's text). TDS Settings first, each field by itself; what a field does not give comes from the site's
	share notification. A field that is FILLED with a value that names no record gives nothing and is not replaced
	by the notification (no fallback); `unresolved` then says so, one sentence per such field."""
	stored = settings()
	bot, channel = stored.get(BOT_FIELD), stored.get(CHANNEL_FIELD[kind])
	notification = notification or {}
	channels = [channel] if channel else list(notification.get("channels") or [])
	channels = list(dict.fromkeys(c for c in (channel_id(c) for c in channels) if c))
	bot_found = bool(bot) and bool(frappe.db.exists(BOT_DOCTYPE, bot))
	unresolved = []
	if bot and not bot_found:
		unresolved.append(f"the value of {SETTINGS} {BOT_FIELD} names no {BOT_DOCTYPE}")
	if channel and not channels:
		unresolved.append(
			f"the value of {SETTINGS} {CHANNEL_FIELD[kind]} resolves to no {CHANNEL_DOCTYPE} "
			"(neither a channel's id nor the channel name of exactly one channel)"
		)
	return {
		"bot": (bot if bot_found else None) if bot else (notification.get("sender") or None),
		"channels": channels,
		"source": {
			"bot": _source(BOT_FIELD, bot, notification, bot_found),
			"channels": _source(CHANNEL_FIELD[kind], channel, notification, bool(channels)),
		},
		"unresolved": unresolved,
	}


def text_of(facts, lang=None):
	"""The text of a post, in `lang` (the site's language in the job). Raven shows a message as markup, so every
	value is escaped."""

	def t(text):
		return _(text, lang) if lang else _(text)

	def status_word(value):
		# TASKS-440 item H.3 (decision 535): a lot status value (Pending, Passed, Failed, Hold) is asked with the lot
		# DocType as context, as the lot form asks its Select options (`__(option, null, df.parent)`): the rows
		# "Pending" and "Failed" of es.csv carry that context and change no other text of the site. Without a row
		# for that context the framework falls back to the plain one ("Passed" -> ERPNext's "Aprobado").
		return _(value, lang, LOT_STATUS_CONTEXT)

	def v(value):
		return escape_html(cstr(value))

	none = t("none")
	certificate = f"{v(t(facts.get('doctype')))} {v(facts.get('name'))}"
	lot = v(facts.get("lot")) if facts.get("lot") else none
	status = v(status_word(facts.get("status"))) if facts.get("status") else t("unknown")
	result = v(t(facts.get("result"))) if facts.get("result") else none
	role = v(t(facts.get("role"))) if facts.get("role") else t(NO_ROLE)
	if facts.get("kind") == SHARED:
		if facts.get("product") and facts.get("product_name"):
			product = t("Product: {0} ({1})").format(v(facts.get("product")), v(facts.get("product_name")))
		else:
			product = t("Product: {0}").format(v(facts.get("product")) if facts.get("product") else none)
		# TASKS-438 item E.6 (decision 522): the release date is the certificate's approval date, in the site's
		# date format (`formatdate`: System Settings' date format, in the job); "not recorded" when it has none (a
		# certificate shared before the approval recorded its date).
		approved_on = facts.get("approval_date")
		released = v(formatdate(approved_on)) if approved_on else t("not recorded")
		# One paragraph per line, not line breaks: Raven removes every empty tag at the end of a message
		# until it meets a tag with content, and a text whose only tags are line breaks loses all of them
		# (seen on a site with Raven 2.8.11: the four parts arrived as one run-on line).
		return "".join(
			f"<p>{line}</p>"
			for line in (
				t("Certificate shared: {0}").format(certificate),
				product,
				t("Lot record: {0}").format(lot),
				t("Result: {0}").format(result),
				t("Release date: {0}").format(released),
			)
		)
	if facts.get("kind") == RELEASED:
		return t(
			"Lot record {0}: quality status {1}, by the approval of {2} (result {3}). Approved by the role {4}."
		).format(lot, status, certificate, result, role)
	# Review of TASKS-438, finding 1: "after the release … was withdrawn" only when this certificate released the
	# record (`gave`, decided in the request). A job queued by the version before carries no `gave`: its text is the
	# one that version would have sent.
	gave = facts.get("gave", rules.RELEASED)
	if gave == rules.RELEASED:
		return t(
			"Lot record {0}: quality status {1}, after the release by {2} was withdrawn. Withdrawn by the role {3}."
		).format(lot, status, certificate, role)
	if gave == rules.DECIDED:
		return t(
			"Lot record {0}: quality status {1}; {2} was withdrawn. It had not released this lot record: the status {3} the record had from it was taken away. Withdrawn by the role {4}."
		).format(lot, status, certificate, v(status_word(facts.get("gave_status") or "Pending")), role)
	return t(
		"Lot record {0}: quality status {1}; {2} was withdrawn. It had not released this lot record, so this withdrawal did not change its status. Withdrawn by the role {3}."
	).format(lot, status, certificate, role)


def send(facts):
	"""The job: send one post. Never raises (a failed job would write an Error Log each time). -> the number of
	channels the message went to."""
	kind, label = facts.get("kind"), f"{facts.get('kind')} {facts.get('doctype')} {facts.get('name')}"
	try:
		if not raven_installed():
			return 0
		notification = share_notification()
		if kind == SHARED and notification and notification.get("enabled"):
			return 0  # the site's own share post is sent by Raven: never two
		target = where(kind, notification)
		if not target["bot"] or not target["channels"]:
			# a filled field whose value names nothing is said as that, not as "nothing configured"
			why = "; ".join(target["unresolved"]) or "no Raven bot or channel is configured"
			not_posted(f"{label}: {why} ({target['source']})")
			return 0
		lang = frappe.db.get_single_value("System Settings", "language") or None
		text = text_of(facts, lang)
		bot = frappe.get_doc(BOT_DOCTYPE, target["bot"])
		for channel in target["channels"]:
			bot.send_message(
				channel_id=channel,
				text=text,
				link_doctype=facts.get("doctype"),
				link_document=facts.get("name"),
			)
		return len(target["channels"])
	except Exception as e:
		try:
			frappe.db.rollback()
		except Exception:
			pass
		not_posted(f"{label}: {e!r}")
		return 0
