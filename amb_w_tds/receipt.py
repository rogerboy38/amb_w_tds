"""TASKS-428 (decisions 474, 476 and 532): the Receipt specification and the Receipt certificate.

A specification has a type (item F.1): "Analysis", the certificate of a lot or a sub-lot that sets its quality status
(every specification made before this field), or "Receipt", the receipt inspection AFRP-051 of one Container of
cuñetes: the seven checks as grade rows, graded OK (Accepted) or Not OK (Rejected), no numeric limits.

The reader of the type lives in `certificate_rules` (`specification_types`), beside the rules that ask it; this
module publishes it with the signature the other apps late-bind (TASKS-428 `INTERFACES.md`).

The type field ships in two fixture files, `custom_field.json` and its own `custom_field_specification_type.json`;
`bench export-fixtures` rewrites only the big one (no `fixtures` entry in hooks.py names the small one, so it is
never rewritten nor deleted), and since `sync_fixtures` imports the files in name order with force, the small one,
imported last, wins at the next migrate: change the field in both files, or the small one undoes the change.
"""

import frappe
from frappe import _
from frappe.utils import cint, cstr

from amb_w_tds import certificate_rules as rules

SPECIFICATION_TYPE_FIELD = rules.SPECIFICATION_TYPE_FIELD
ANALYSIS, RECEIPT = rules.ANALYSIS_SPECIFICATION, rules.RECEIPT_SPECIFICATION


def specification_type(spec_name):
	"""-> "Receipt" only when the specification's `custom_specification_type` is exactly "Receipt"; "Analysis" for an
	empty, NULL or other type, a specification that does not exist, no name, and on a site whose specifications have
	no type field. One read, without permissions."""
	if not spec_name:
		return ANALYSIS
	return rules.specification_type(spec_name)


def _row_label(row, place):
	return cstr(row.get("specification")).strip() or _("row {0}").format(row.get("idx") or place)


def refuse_receipt_rows_that_are_not_grade_rows(doc, method=None):
	"""TASKS-428 item F.1, `validate` doc_event of the specification: a specification of type Receipt has at least one
	row, and every row is a grade row (`custom_is_grade_row`). Refused with the rows named that are not (a title row
	is not a grade row either). A grade row's limits are refused by `certificate_rules.refuse_limits_on_grade_rows`.
	A specification of type Analysis is not judged here."""
	if cstr(doc.get(SPECIFICATION_TYPE_FIELD)) != RECEIPT:
		return
	rows = doc.get(rules.SPECIFICATION_ROWS) or []
	if not rows:
		frappe.throw(
			_(
				"Specification {0} is of type Receipt and has no rows. A Receipt specification carries its checks as grade rows (OK = Accepted, Not OK = Rejected): add them, then save."
			).format(doc.name or ""),
			title=_("Receipt specification"),
		)
	not_graded = [
		_row_label(row, place)
		for place, row in enumerate(rows, 1)
		if not cint(row.get(rules.SPECIFICATION_GRADE_ROW_FIELD))
	]
	if not_graded:
		frappe.throw(
			_(
				"Specification {0} is of type Receipt, and these rows are not grade rows: {1}. A Receipt specification has grade rows only (OK = Accepted, Not OK = Rejected), with no numeric limits: mark them as grade rows, remove them, or make the specification of type Analysis."
			).format(doc.name or "", ", ".join(not_graded)),
			title=_("Receipt specification"),
		)


# ---------------------------------------------------------------------------------------------------------------
# Review of TASKS-428, finding 3: a specification that certificates use keeps its type
# ---------------------------------------------------------------------------------------------------------------
# Every reader of the type reads it from the specification when it is needed (`specification_types`): the level
# rule, `standing_certificates`, `write_lot`, `receipt_states`, the previews and the warehouse app's gates. So the
# type is frozen at the specification: while ANY certificate (COA AMB or COA AMB2, any docstatus) names it in
# `linked_tds`, its type does not change. Asked as the stored type (`specification_type`, so an empty or NULL type,
# or a specification not yet stored, is Analysis) against the type the save would store; when they are the same
# nothing more is read. Hooked where the specification's other rules are (`certificate_rows.refuse_taking_rows`):
# `before_validate` (desk save, submit, insert, `frappe.client.set_value`, Data Import: every `save()`, and it runs
# even under `flags.ignore_validate`), `before_update_after_submit` and `before_cancel` (the framework writes the
# whole document at both, `validate` does not run there); and `before_rename` for a merge.
# On the certificate's side nothing more is needed: `linked_tds` is one of `certificate_rules.IDENTITY_FIELDS`, so in
# Approved the lock refuses its change and before that a change is filling (the changer may not approve), and the
# level rule judges the new specification's type (`LEVEL_JUDGED_FIELDS`). An amendment of a specification is a new
# name: no certificate follows it (`linked_tds` keeps naming the cancelled original, whose type no save can change),
# so an amendment may take either type.
TO_RECEIPT_SENTENCE = "Specification {0} cannot change from type Analysis to type Receipt: certificates use it ({1} in all, among them {2} {3}), and each would change what it certifies. Make a new specification of type Receipt instead."
TO_ANALYSIS_SENTENCE = "Specification {0} cannot change from type Receipt to type Analysis: certificates use it ({1} in all, among them {2} {3}), and each would change what it certifies. Make a new specification of type Analysis instead."
MERGE_SENTENCE = "Specification {0} cannot be merged into specification {1}, which is of another type: certificates use {0} ({2} in all, among them {3} {4}), and each would change what it certifies."


def certificates_using(spec_name):
	"""-> (how many certificates name the specification in `linked_tds`, the newest of them as (DocType, name), or
	None): COA AMB and COA AMB2, any docstatus, without permissions; matched as the database compares names. One
	read per certificate DocType."""
	found = []
	for doctype in sorted(rules.STATE_FIELD):
		found.extend(
			(cstr(row.get("creation")), doctype, row.get("name"))
			for row in frappe.get_all(
				doctype,
				filters={"linked_tds": spec_name},
				fields=["name", "creation"],
				order_by="creation desc",
			)
		)
	if not found:
		return 0, None
	_created, doctype, name = max(found)
	return len(found), (doctype, name)


def _type_of(value):
	return RECEIPT if cstr(value) == RECEIPT else ANALYSIS


def refuse_type_change_while_used(doc, method=None, *args, **kwargs):
	"""Review of TASKS-428, finding 3, doc_event of the specification at `before_validate`,
	`before_update_after_submit` and `before_cancel`: a save that would change the specification's type (as every
	reader reads it: "Receipt" only for the exact word) is refused while any certificate names the specification,
	in one sentence that says how many and names the newest. A specification with no certificate may change type.
	Nothing is judged on a site whose specifications have no type field."""
	if not doc.get("name") or not frappe.get_meta(rules.SPECIFICATION_DOCTYPE).has_field(
		SPECIFICATION_TYPE_FIELD
	):
		return  # without the field no type is stored, whatever the caller sends: everything reads Analysis
	stored = specification_type(doc.name)
	wanted = _type_of(doc.get(SPECIFICATION_TYPE_FIELD))
	if stored == wanted:
		return
	count, newest = certificates_using(doc.name)
	if not count:
		return
	frappe.throw(
		(_(TO_RECEIPT_SENTENCE) if wanted == RECEIPT else _(TO_ANALYSIS_SENTENCE)).format(
			doc.name, count, _(newest[0]), newest[1]
		),
		title=_("Specification in use"),
	)


def refuse_merge_into_another_type(doc, method=None, old=None, new=None, merge=False, *args, **kwargs):
	"""Review of TASKS-428, finding 3, doc_event of the specification at `before_rename`: a merge points every
	certificate of `old` at `new`, so they would read `new`'s type. Refused when the two types differ and a
	certificate names `old`. A plain rename keeps the type (the certificates follow the new name)."""
	if not merge or not old or not new:
		return
	types = rules.specification_types([old, new])
	if types.get(cstr(old)) == types.get(cstr(new)):
		return
	count, newest = certificates_using(old)
	if not count:
		return
	frappe.throw(
		_(MERGE_SENTENCE).format(old, new, count, _(newest[0]), newest[1]),
		title=_("Specification in use"),
	)


# ---------------------------------------------------------------------------------------------------------------
# TASKS-428 item F.2: the Receipt certificate
# ---------------------------------------------------------------------------------------------------------------
# A COA AMB2 whose specification is of type Receipt. It names ONE Container (a level 3 lot record) of cuñetes, carries
# the checks as grade rows (Accepted = OK, Rejected = Not OK) and follows the certificate's workflow and filler rules.
# It writes NO lot status, ever: no `certificate_approved`, no status source, no `coa_amb2` link
# (`certificate_rules.write_lot` returns before the lot app). Its approval decides only whether the Container may
# leave Powder Receiving: every check OK (result Pass) makes it RECEIVABLE (it may move to the QC hold warehouse);
# a Not OK (result Fail) makes it REJECTED (it may only move to Powder Rejected). That state is not stored: it is
# derived at read time from the Receipt certificates that stand (`receipt_states`), so the Reject or the withdrawal
# of the certificate (with its mandatory reason, as for any certificate) takes it back by itself.
RECEIPT_CERTIFICATE = "COA AMB2"
CONTAINER_LEVEL = "3"
PASS, FAIL = "Pass", "Fail"
RECEIPT_RESULTS = (PASS, FAIL)
RECEIVABLE, REJECTED, PENDING = "receivable", "rejected", "pending"


def refuse_receipt_record(doc):
	"""`certificate_rules.refuse_lot_level` for a certificate whose specification is of type Receipt (decisions 474,
	532): it is a COA AMB2 (a COA AMB is refused), and it names a Container (level 3), never a lot or a sub-lot. A
	certificate that names no record yet may be saved; its final approval is refused. On a site whose lot records
	have no level field it cannot be told that the record is a Container: refused (fail closed)."""
	specification = doc.get("linked_tds")
	if doc.doctype != RECEIPT_CERTIFICATE:
		frappe.throw(
			_(
				"{0} {1}: specification {2} is of type Receipt. A Receipt certificate (AFRP-051) is always a {3}: make it as a {3}, or choose a specification of type Analysis."
			).format(_(doc.doctype), doc.name or "", specification, _(RECEIPT_CERTIFICATE)),
			title=_("Receipt certificate"),
		)
	lot = doc.get("batch_reference")
	if not lot:
		if rules.becomes_approved(doc):
			rules._refuse(
				doc,
				_(
					"it is a Receipt certificate and names no Container. A Receipt certificate names the one Container (level 3) it inspects: choose it, then approve."
				),
			)
		return
	if not frappe.get_meta(rules.LOT_DOCTYPE).has_field(rules.LOT_LEVEL_FIELD):
		frappe.throw(
			_(
				"{0} {1}: the lot records of this site have no level, so it cannot be told whether lot record {2} is a Container (level 3). A Receipt certificate is made only for a Container."
			).format(_(doc.doctype), doc.name or "", lot),
			title=_("Lot level"),
		)
	level = rules.lot_level(frappe.db.get_value(rules.LOT_DOCTYPE, lot, rules.LOT_LEVEL_FIELD))
	if level != CONTAINER_LEVEL:
		frappe.throw(
			_(
				"Lot record {0} is a level {1} record. A Receipt certificate (specification {2}) is made for one Container (level 3) of cuñetes, never for a lot or a sub-lot: choose the Container. A lot or a sub-lot takes a certificate on a specification of type Analysis."
			).format(lot, level, specification),
			title=_("Lot level"),
		)


def result_reason(doc):
	"""Point 4 of the design brief: a Receipt certificate is approved only with result Pass (every check OK) or Fail (a
	check Not OK); Partial is refused (Held is refused before, by the Held rows). -> the reason, or None."""
	result = doc.get("overall_result")
	if result in RECEIPT_RESULTS:
		return None
	return _(
		"it is a Receipt certificate and its result is {0}. A Receipt certificate is approved only with result Pass (every check graded {1}, OK) or Fail (a check graded {2}, Not OK): grade every check, then approve."
	).format(_(result) if result else _("empty"), _(rules.GRADE_ACCEPTED), _(rules.GRADE_REJECTED))


def refuse_rows_that_are_not_grade_rows(doc):
	"""At the Review and at the final approval of a Receipt certificate (`certificate_rules.refuse_receipt_rows`):
	every test row is a grade row (title rows are no tests). A row typed by hand, or a Numeric row, has no place on a
	Receipt certificate: it is judged by OK / Not OK only."""
	other = [
		rules._row_label(row, place)
		for place, row in enumerate(doc.get(rules.RESULT_TABLE) or [], 1)
		if not rules._is_header_row(row) and not rules.is_grade_row(row)
	]
	if other:
		frappe.throw(
			_(
				"{0} {1} is a Receipt certificate, and these rows are not grade rows: {2}. A Receipt certificate carries its checks as grade rows only (OK = {3}, Not OK = {4}). Nothing was saved. Load the parameters from the specification again, or remove these rows."
			).format(
				_(doc.doctype),
				doc.name or "",
				", ".join(other),
				_(rules.GRADE_ACCEPTED),
				_(rules.GRADE_REJECTED),
			),
			title=_("Receipt certificate"),
		)


def _asked(names):
	if isinstance(names, str):
		names = [names]
	return [name for name in dict.fromkeys(cstr(name) for name in names or []) if name]


def _states(names, excluding=None):
	"""`receipt_states`, with `excluding` (a COA AMB2's name) left out of the certificates read: what the state is
	without that certificate (the effect of its withdrawal, or the state its approval meets)."""
	asked = _asked(names)
	states = {name: {"state": PENDING, "certificate": None} for name in asked}
	if not asked or not frappe.get_meta(rules.SPECIFICATION_DOCTYPE).has_field(SPECIFICATION_TYPE_FIELD):
		return states
	rows = frappe.db.sql(
		f"""
		select c.name, c.batch_reference, c.overall_result, c.approved_by, c.filled_by, c.approval_date, c.modified,
			s.`{SPECIFICATION_TYPE_FIELD}` as specification_type
		from `tabCOA AMB2` c
		inner join `tabTDS Product Specification` s on s.name = c.linked_tds
		where c.batch_reference in %(containers)s
			and c.`{rules.STATE_FIELD[RECEIPT_CERTIFICATE]}` = %(approved)s
			and c.docstatus = 0
			and c.overall_result in %(results)s
			and s.`{SPECIFICATION_TYPE_FIELD}` = %(receipt)s
		""",
		{
			"containers": tuple(asked),
			"approved": rules.APPROVED,
			"results": RECEIPT_RESULTS,
			"receipt": RECEIPT,
		},
		as_dict=True,
	)
	standing = [
		row
		for row in rows
		if cstr(row.get("specification_type")) == RECEIPT
		and row.get("overall_result") in RECEIPT_RESULTS
		and rules._approved_by_another(row)
		and not (excluding and rules.folded(row.get("name")) == rules.folded(excluding))
	]
	# the newest first: approved last, then saved last, then the name
	standing.sort(
		key=lambda row: (cstr(row.get("approval_date")), cstr(row.get("modified")), cstr(row.get("name"))),
		reverse=True,
	)
	for name in asked:
		mine = [row for row in standing if rules.folded(row.get("batch_reference")) == rules.folded(name)]
		failed = [row for row in mine if row.get("overall_result") == FAIL]
		if failed:
			states[name] = {"state": REJECTED, "certificate": failed[0].get("name")}
		elif mine:
			states[name] = {"state": RECEIVABLE, "certificate": mine[0].get("name")}
	return states


def receipt_states(container_names):
	"""-> {name: {"state": "receivable" | "rejected" | "pending", "certificate": name or None}} for every Container
	name asked (one name, or a list).

	Derived at read time, in ONE query, from the Receipt certificates that STAND for the Container: a COA AMB2 that
	names it in `batch_reference`, whose specification's type is exactly Receipt, in state Approved at docstatus 0, with
	result Pass or Fail, approved by a person other than its last filler (`certificate_rules._approved_by_another`,
	the two-person rule of `standing_certificates`). Any Fail gives "rejected" (the worst wins, as decision 338), with
	the newest failed certificate; else a Pass gives "receivable", with the newest; else "pending" and None. A Reject
	or a withdrawal takes the certificate out of Approved, so the state goes back by itself. Without permissions: the
	gates of the warehouse app and the split of the lot app read it for any user. On a site whose specifications have
	no type field no certificate is a Receipt one: everything is pending."""
	return _states(container_names)


def receipt_text(state, certificate=None):
	"""The line the Container form shows, in the user's language."""
	if state == RECEIVABLE:
		return _("Receipt: OK ({0})").format(certificate)
	if state == REJECTED:
		return _("Receipt: rejected ({0})").format(certificate)
	return _("Receipt: pending")


@frappe.whitelist()
def receipt_line(container):
	"""For the Container form (TASKS-428 item F.6): {"state", "certificate", "text"}, the text in the user's
	language: "Receipt: pending" / "Receipt: OK ({certificate})" / "Receipt: rejected ({certificate})". The caller
	needs read on the Container."""
	container = cstr(container).strip()
	if not container:
		frappe.throw(_("Name a Container."), title=_("Receipt certificate"))
	frappe.has_permission(rules.LOT_DOCTYPE, "read", container, throw=True)
	found = receipt_states([container])[container]
	return dict(found, text=receipt_text(found["state"], found["certificate"]))


def withdrawal_effect(doc, lot, done=False):
	"""`certificate_rules.withdrawal_effect` for a Receipt certificate: it set no lot status, so no lot record's status
	changes; the Container's receipt state is what the OTHER standing Receipt certificates make it."""
	after = _states([lot], excluding=doc.name)[cstr(lot)]
	line = receipt_text(after["state"], after["certificate"])
	if done:
		return _(
			"the receipt decision of this Receipt certificate on Container {0} was taken back; it had set no quality status, so no lot record's status changed; the Container now reads: {1}"
		).format(lot, line)
	return _(
		"it takes back the receipt decision of this Receipt certificate on Container {0}; it set no quality status, so no lot record's status changes; the Container then reads: {1}"
	).format(lot, line)


def approval_effect(doc):
	"""What the final approval of this Receipt certificate does, for its confirmation (`release_preview.approval`): the
	Container's receipt state with this certificate (a Not OK of another standing Receipt certificate stays the
	worst); never a lot status. None when its result is neither Pass nor Fail (the approval is refused)."""
	lot, result = doc.get("batch_reference"), doc.get("overall_result")
	if not lot or result not in RECEIPT_RESULTS:
		return None
	tail = _("This Receipt certificate sets no quality status: no lot record's status changes.")
	if result == FAIL:
		return " ".join(
			(
				_(
					"Container {0} becomes rejected: its cuñetes may only move from Powder Receiving to Powder Rejected."
				).format(lot),
				tail,
			)
		)
	other = _states([lot], excluding=doc.name)[cstr(lot)]
	if other["state"] == REJECTED:
		return " ".join(
			(
				_(
					"Container {0} stays rejected: Receipt certificate {1}, which stands, has a check Not OK, and the worst stands."
				).format(lot, other["certificate"]),
				tail,
			)
		)
	return " ".join(
		(
			_(
				"Container {0} becomes receivable: its cuñetes may move from Powder Receiving to the QC hold warehouse."
			).format(lot),
			tail,
		)
	)


def newest_receipt_specification(items):
	"""The newest submitted specification of type Receipt whose product is one of `items`, or None (also on a site
	whose specifications have no type field)."""
	items = [item for item in items or [] if item]
	if not items or not frappe.get_meta(rules.SPECIFICATION_DOCTYPE).has_field(SPECIFICATION_TYPE_FIELD):
		return None
	for row in frappe.get_all(
		rules.SPECIFICATION_DOCTYPE,
		filters={"product_item": ["in", items], "docstatus": 1, SPECIFICATION_TYPE_FIELD: RECEIPT},
		fields=["name", "product_item", SPECIFICATION_TYPE_FIELD],
		order_by="creation desc, name desc",
	):
		if cstr(row.get(SPECIFICATION_TYPE_FIELD)) == RECEIPT:
			return row
	return None


def make_receipt_certificate(lot_doc):
	"""`api.certificate.make_certificate_for_lot` for a Container (level 3): a Draft COA AMB2 on the newest submitted
	Receipt specification of the Container's item (`certificate_rules.lot_items`: either item field of the record),
	else refused. -> {"doctype", "name"}."""
	items = rules.lot_items(lot_doc.name) or []
	specification = newest_receipt_specification(items)
	if not specification:
		frappe.throw(
			_(
				"Container {0} is of item {1}, and no submitted specification of type Receipt exists for it, so its Receipt certificate cannot be made. Make and submit a Receipt specification (AFRP-051) for that item first."
			).format(lot_doc.name, ", ".join(items) or _("(none named)")),
			title=_("Certificate"),
		)
	certificate = frappe.new_doc(RECEIPT_CERTIFICATE)
	certificate.batch_reference = lot_doc.name
	certificate.work_order = lot_doc.get(rules.LOT_WORK_ORDER_FIELD)
	certificate.product_item = specification.get("product_item")
	certificate.linked_tds = specification.get("name")
	certificate.insert()
	return {"doctype": certificate.doctype, "name": certificate.name}


@frappe.whitelist()
def form_specification_type(specification):
	"""TASKS-428 item F.6, for the COA AMB2 form: "Receipt" or "Analysis" for the specification it names
	(`specification_type`), so that a Receipt certificate says that it does not release the lot. The caller needs read
	on COA AMB2."""
	frappe.has_permission(RECEIPT_CERTIFICATE, "read", throw=True)
	return specification_type(specification)
