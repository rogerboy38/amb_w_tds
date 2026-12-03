"""Rules shared by the two certificates, COA AMB and COA AMB2 (TASKS-384 B1).

One place for what both controllers do the same way on the server:

- `filled_by`: who last changed what the certificate certifies (decision 313; TASKS-387 decision 321): a test
  result, the customers list, or (in Draft / Validated) the lot, product or specification. Set here, never taken
  from the caller.
- `signed_by` (COA AMB): who last drew or changed the signature; the approver must be that person (decision 321).
  A save that makes someone the filler empties the signature and its signer and says so (TASKS-388, decision 331).
- Pending Supervisor: the lot, product and specification are refused there; "Return for correction" takes the
  certificate back to Draft (decision 321).
- The share (COA AMB, Approved -> Certificate Shared) changes nothing but the state (decision 322); nor does the save
  that takes an Approved certificate back to a docstatus-0 state, the workflow's Reject (TASKS-388, decision 332).
- "may this be approved": run when the workflow state becomes Approved (decisions 312 and 313). Each refusal
  has its own message. There is no bypass for any role or user, Administrator included.
- `approved_by` / `approval_date`: filled here at approval, kept as stored on every other save.

The Approved lock itself (TASKS-335 / 361 / 365) lives in `coa_amb2.py` and reads `STATE_FIELD` from here.
"""

import contextvars
import datetime
import inspect
import unicodedata
from contextlib import contextmanager
from types import SimpleNamespace

import frappe
from frappe import _, _dict
from frappe.utils import cint, cstr, flt, get_datetime, getdate, now_datetime, nowdate

from amb_w_tds import filler_role
from amb_w_tds.quality_vocabulary import RESULT_TO_LOT_STATUS

# The workflow state field of each certificate type (the two workflows are fixtures; not changed here).
STATE_FIELD = {"COA AMB2": "workflow_state", "COA AMB": "workflow_state_1"}


def folded(value):
	"""`value` as the database compares a text (review of TASKS-433, finding 2): MariaDB's `utf8mb4_unicode_ci`
	is blind to case and accents, and PAD SPACE ignores trailing spaces, so "coa amb", "COA AMB " and "CÓA AMB"
	all find the rows of "COA AMB". Leading spaces, which the database does not ignore, are dropped too (a value
	written that way is never a DocType's own spelling)."""
	text = unicodedata.normalize("NFKD", str(value or ""))
	text = "".join(c for c in text if unicodedata.category(c) not in ("Mn", "Cf"))
	return text.casefold().strip()


_CERTIFICATE_BY_FOLD = {folded(doctype): doctype for doctype in STATE_FIELD}


def certificate_type(value):
	"""The certificate DocType (a key of `STATE_FIELD`, in its own spelling) that `value` names as the database
	compares it, else None. Every rule that asks "is this row's parenttype a certificate" asks it here, never by
	an exact string, so a row written with "coa amb" or "COA AMB " as its parenttype is judged as a row of COA AMB."""
	return _CERTIFICATE_BY_FOLD.get(folded(value)) if value else None


APPROVED = "Approved"
RESULT_TABLE = "coa_quality_test_parameter"
RESULT_ROW_DOCTYPE = "COA Quality Test Parameter"
# The fields of a test row that the evaluation reads (`evaluate_overall_result`, `check_parameter_compliance`,
# `_is_header_row`, and at submit `validate_test_parameters` / `evaluate_formula_parameters`, in both controllers):
# a change of any of them can change the verdict, or what the certificate says was tested, so it is a change of
# the results. `status` is not here: the evaluation writes it and never reads it.
# TASKS-422 item E (decisions 430 and 432): `grade` and `is_grade` are read too (a grade row is judged by its grade).
EVALUATION_TEXT_FIELDS = ("result", "specification", "value", "acceptance_formula", "parameter_name", "grade")
EVALUATION_NUMBER_FIELDS = ("min_value", "max_value")
EVALUATION_CHECK_FIELDS = ("numeric", "formula_based_criteria", "custom_is_title_row", "is_grade")
EVALUATION_FIELDS = EVALUATION_TEXT_FIELDS + EVALUATION_NUMBER_FIELDS + EVALUATION_CHECK_FIELDS

# TASKS-422 item E (decision 430): a GRADE row of a certificate is judged by a choice, not by a result against limits.
# What is stored is the English word; the user reads its translation (Spanish: "Aceptado", "Retenido", "Rechazado",
# shipped in `translations/es.csv`). No rule reads a translated word.
GRADE_ROW_FIELD = "is_grade"
GRADE_FIELD = "grade"
GRADE_ACCEPTED, GRADE_HELD, GRADE_REJECTED = "Accepted", "Held", "Rejected"
GRADES = (GRADE_ACCEPTED, GRADE_HELD, GRADE_REJECTED)
# The status of a test row (`COA Quality Test Parameter.status`). "Held" (decision 432) is neither Pass nor Fail.
ROW_PENDING, ROW_PASS, ROW_FAIL, ROW_HELD = "Pending", "Pass", "Fail", "Held"
GRADE_TO_ROW_STATUS = {GRADE_ACCEPTED: ROW_PASS, GRADE_HELD: ROW_HELD, GRADE_REJECTED: ROW_FAIL}
# The mark on a row of the specification (a Custom Field on ERPNext's `Item Quality Inspection Parameter`).
SPECIFICATION_GRADE_ROW_FIELD = "custom_is_grade_row"
SPECIFICATION_ROWS = "item_quality_inspection_parameter"

# Only COA AMB is a customer certificate: it is signed and names its customers before approval (decision 312).
SIGNED_CERTIFICATES = ("COA AMB",)
SIGNATURE_FIELD = "autorizacion"
CUSTOMERS_TABLE = "custom_coa_customers"
# TASKS-387 (decision 321): who last drew or changed the signature. Written by the server, never taken from the caller.
SIGNER_FIELD = "signed_by"
# TASKS-390 (decision 337), TASKS-391 (decision 340): everyone who changed what the certificate certifies (its
# results, its customers list, its lot, product or specification) in the certificate's whole life. Written by the
# server, never taken from the caller; none of them may approve or share. `filled_by` stays the LAST of them. The
# list is never emptied: entering Draft again (Return for correction, the Reject, a Reopen) keeps it. A Duplicate
# is a new certificate and starts its own; an amendment starts from its original's stored rows and stored
# `filled_by` (TASKS-397, decision 349).
#
# TASKS-433 item C.8 (decision 498): the list is a child table of users, `fillers` (rows of `COA Filler`), on both
# certificates: one row per user, written at that user's FIRST fill and never changed afterwards (`user`; `role`,
# see `filler_role.held_now`; `filled_on`, the time of that save). The rule stays per person: a row's role exempts nobody.
FILLERS_TABLE = "fillers"
FILLER_ROW_DOCTYPE = "COA Filler"
# The old text list (13.12.23 to 13.12.35: one user id per line). It stays in both DocTypes, read-only and hidden,
# and NO code writes a value into it any more: a stored certificate keeps the value it has (every save writes the
# stored value back, whatever the caller sent), a new certificate is stored with none, and the patch
# `t433_fillers_to_rows` copies its ids into rows without touching it. It is still READ: an id that is one of its
# words counts as a filler (`is_filler_of`), so that nobody on it becomes free to approve or share before, without
# or despite the patch.
FILLERS_FIELD = "fillers_since_draft"
# What the `user` of a filler row holds: a Link, 140 characters (the framework's varchar length). No User's id is longer.
USER_ID_LENGTH = 140

# TASKS-387 (decision 321): what the certificate is FOR. A change of any of them in Draft or Validated is filling
# (the changer becomes `filled_by`); in Pending Supervisor it is refused (the way back is "Return for correction");
# in Approved the lock refuses every change.
IDENTITY_FIELDS = ("batch_reference", "product_item", "linked_tds")
PENDING_SUPERVISOR = "Pending Supervisor"
RETURN_FOR_CORRECTION = "Return for correction"
SPECIFICATION_DOCTYPE = "TDS Product Specification"
# The framework's own columns of a row: not what a row says. A customers row that differs only in these is the same
# row (its place in the list included: the order of the customers is not what the certificate certifies).
ROW_META_FIELDS = frozenset(
	("doctype", "name", "idx", "owner", "creation", "modified", "modified_by", "docstatus")
).union(("parent", "parentfield", "parenttype"))

# The lot's native Batches: `Batch` rows whose `custom_batch_amb` is the lot (amb_w_spc's projection).
LOT_DOCTYPE = "Batch AMB"
# A certificate is made for a lot (level 1) or a sub-lot (level 2); the records below follow their sub-lot
# (decision 319). The same two levels as amb_w_spc's `lot_quality.CERTIFICATE_LEVELS`; an empty level is level 1.
LOT_LEVEL_FIELD = "custom_batch_level"
CERTIFICATE_LEVELS = ("1", "2")
# TASKS-384 B3: the lot's status is written by amb_w_spc, the only writer, through these two functions. They are
# looked up when they are called (late binding): this app imports without amb_w_spc.
SPC_APP = "amb_w_spc"
SPC_LOT_QUALITY = "amb_w_spc.sfc_manufacturing.lot_quality"
# The state in which a submitted certificate still stands for its lot (COA AMB only; no COA AMB2 is submitted).
SHARED_STATE = {"COA AMB": "Certificate Shared"}
# TASKS-384 B2: the certificate's `work_order` follows the lot's `work_order_ref`; the lot's item is the Work
# Order's item (`item_to_manufacture`, what the lot picker shows).
LOT_WORK_ORDER_FIELD = "work_order_ref"
LOT_ITEM_FIELD = "item_to_manufacture"
# TASKS-422 item C (decision 431): the lot record's other item field; both are read (see `lot_items`).
LOT_CURRENT_ITEM_FIELD = "current_item_code"
ITEM_TEMPLATE_FIELD = "variant_of"
DRAFT = "Draft"
# TASKS-387 (decision 323): the records below a lot record name it in `parent_batch_amb`. They are read level by level,
# at most this many levels below the certificate's record (a lot is level 1; the deepest level is 4 or, for a
# formulated record, 5), with a guard against a loop in the data.
LOT_PARENT_FIELD = "parent_batch_amb"
LOT_LEVELS_BELOW = 4
# The customers of a COA AMB come from the specification's table, else from the Item's (decision 312).
SPECIFICATION_CUSTOMERS = ("TDS Product Specification", "custom_tds_customers")
ITEM_CUSTOMERS = ("Item", "custom_amb_customer_items")
CUSTOMER_ROW_FIELDS = (
	"customer",
	"custom_customer_name",
	"custom_customer_part_number",
	"custom_lead_time_days",
	"custom_min_order_qty",
	"custom_max_order_qty_",
)
BATCH_LOT_FIELD = "custom_batch_amb"
# rnd_warehouse_management's release check reads Quality Inspection by `batch_no` and Non Conformance by
# `custom_batch_reference`; the same two keys are read here.
NON_CONFORMANCE = "Non Conformance"
NON_CONFORMANCE_BATCH_FIELD = "custom_batch_reference"
# "Closed" is what rnd's check asks for; ERPNext's own list is Open / Resolved / Cancelled and has no "Closed".
# A Non Conformance in any of these three is finished and does not stop an approval (narrowest reading).
NON_CONFORMANCE_CLOSED_STATUSES = ("Closed", "Resolved", "Cancelled")


def state_of(doc):
	return doc.get(STATE_FIELD[doc.doctype])


def _before(doc):
	return None if doc.is_new() else doc.get_doc_before_save()


def _was_approved(before):
	"""True when the stored document is Approved and not submitted."""
	return bool(
		before and cint(before.get("docstatus")) == 0 and before.get(STATE_FIELD[before.doctype]) == APPROVED
	)


def becomes_approved(doc):
	"""This save takes the certificate to Approved (the workflow's Approve, or any other way to that state)."""
	return cint(doc.docstatus) == 0 and state_of(doc) == APPROVED and not _was_approved(_before(doc))


def leaves_approved(doc):
	"""This save takes an Approved certificate to another state without submitting it (the workflow's Reject)."""
	return cint(doc.docstatus) == 0 and state_of(doc) != APPROVED and _was_approved(_before(doc))


def _evaluated(row):
	"""What the evaluation reads of one test row, in one comparable form: text without the spaces around it, the
	two limits as numbers (an empty limit and 0 both mean "no bound" to the evaluation), the three checks as 0/1.
	The same row read from the database and sent back by the form compares equal."""
	return (
		tuple(cstr(row.get(f)).strip() for f in EVALUATION_TEXT_FIELDS)
		+ tuple(round(flt(row.get(f)), 9) for f in EVALUATION_NUMBER_FIELDS)
		+ tuple(cint(row.get(f)) for f in EVALUATION_CHECK_FIELDS)
	)


def results_changed(doc):
	"""True when this save changes the results: a stored row with a field the evaluation reads that differs from
	the stored one (the result, but also a limit, the specification, the formula, the title mark: see
	`EVALUATION_FIELDS`), a row that was added, or a stored row that is no longer in the table."""
	before = _before(doc)
	stored = {row.get("name"): _evaluated(row) for row in (before.get(RESULT_TABLE) or [])} if before else {}
	kept = set()
	for row in doc.get(RESULT_TABLE) or []:
		name = row.get("name")
		if name not in stored or name in kept:
			return True  # a row that was added (a name sent twice is one stored row and one added)
		kept.add(name)
		if stored[name] != _evaluated(row):
			return True
	return len(kept) != len(stored)


def _comparable(value, fieldtype=None):
	"""One value in a form that compares equal whether it was read from the database or sent by a client: a check
	or an integer as a number, a number rounded, a date or a moment as its text, an empty value as "". Without a
	field type (a framework column, or a document without its DocType's description) the value's own type decides."""
	if fieldtype in ("Check", "Int"):
		return cint(value)
	if fieldtype in ("Float", "Currency", "Percent"):
		return round(flt(value), 9)
	if fieldtype == "Date":
		return cstr(getdate(value)) if value else ""
	if fieldtype == "Datetime":
		return cstr(get_datetime(value)) if value else ""
	if value is None:
		return ""
	if isinstance(value, bool):
		return int(value)
	if isinstance(value, int | float):
		return round(float(value), 9)
	if isinstance(value, datetime.date | datetime.timedelta):
		return cstr(value)
	return cstr(value)


# The framework's columns whose type is not in the DocType's field list.
STANDARD_FIELD_TYPES = {"docstatus": "Int", "idx": "Int", "creation": "Datetime", "modified": "Datetime"}


def _description(doctype):
	"""(columns, field types, table fields) of a DocType as the framework describes it, or None when the site's
	description has none of that (a document built without the database, in a test)."""
	meta = frappe.get_meta(doctype)
	columns = getattr(meta, "get_valid_columns", None)
	if not callable(columns):
		return None
	types = dict(STANDARD_FIELD_TYPES)
	for df in meta.get("fields") or []:
		types[df.fieldname] = df.fieldtype
	tables = [(df.fieldname, df.options) for df in meta.get_table_fields()]
	return list(columns()), types, tables


def _plain_fields(d):
	"""The field names a document or a row carries, read from the object itself (no DocType description)."""
	values = d if isinstance(d, dict) else getattr(d, "__dict__", {})
	return [
		k
		for k, v in values.items()
		if not k.startswith("_") and k != "flags" and not callable(v) and not isinstance(v, list)
	]


def _rows_differ(stored_rows, rows, row_doctype, ignore=ROW_META_FIELDS):
	"""True when a table differs from the stored one: a row added (or a name sent twice), a stored row removed, or
	any field of a row that is not in `ignore` changed. Rows are matched by name; their order is not compared."""
	description = _description(row_doctype) if row_doctype else None
	types = description[1] if description else {}
	stored_by_name = {r.get("name"): r for r in stored_rows or []}
	kept = set()
	for r in rows or []:
		name = r.get("name")
		if name not in stored_by_name or name in kept:
			return True
		kept.add(name)
		old = stored_by_name[name]
		fields = description[0] if description else set(_plain_fields(old)) | set(_plain_fields(r))
		for f in fields:
			if f not in ignore and _comparable(old.get(f), types.get(f)) != _comparable(
				r.get(f), types.get(f)
			):
				return True
	return len(kept) != len(stored_by_name)


def customers_changed(doc):
	"""TASKS-387 (decision 321): the customers list of a stored COA AMB differs from the stored one: a row added or
	removed, or any field of a row changed. A certificate without that table never changes it."""
	before = _before(doc)
	if not before or (doc.get(CUSTOMERS_TABLE) is None and before.get(CUSTOMERS_TABLE) is None):
		return False
	row_doctype = None
	description = _description(doc.doctype)
	if description:
		row_doctype = dict(description[2]).get(CUSTOMERS_TABLE)
	ignore = tuple(ROW_META_FIELDS) + _fetched_row_fields(row_doctype)
	return _rows_differ(before.get(CUSTOMERS_TABLE), doc.get(CUSTOMERS_TABLE), row_doctype, ignore=ignore)


# TASKS-387 review, finding 1: fields of a customers row that the framework re-fetches on every save of a draft
# (`fetch_from`, not "fetch if empty"), before any rule runs. Their change is the server's, not the user's, and is
# not a change of the customers list. The shipped `Customer Item.custom_customer_name` fetches `customer.customer_name`;
# it is named here too so a document built without the database (a test) is judged the same way.
FETCHED_CUSTOMER_ROW_FIELDS = ("custom_customer_name",)


def _fetched_row_fields(row_doctype):
	fields = set(FETCHED_CUSTOMER_ROW_FIELDS)
	if row_doctype:
		meta = frappe.get_meta(row_doctype)
		for df in meta.get("fields") or []:
			if df.get("fetch_from") and not df.get("fetch_if_empty"):
				fields.add(df.get("fieldname"))
	return tuple(sorted(fields))


def _product_follows_specification(doc, before):
	"""The product field of both certificates is fetched by the framework from the specification
	(`fetch_from: linked_tds.product_item`) on every save of a draft, before any rule runs. When the specification is
	the stored one and the product now is that specification's product, the change was made by the server, not by
	the user, and is not a change of identity."""
	specification = doc.get("linked_tds")
	if not specification or cstr(specification) != cstr(before.get("linked_tds")):
		return False
	fetched = frappe.db.get_value(SPECIFICATION_DOCTYPE, specification, "product_item")
	return bool(fetched) and cstr(fetched) == cstr(doc.get("product_item"))


def identity_changes(doc):
	"""TASKS-387 (decision 321): the identity fields (lot, product, specification) that this save of a stored
	certificate changes, in that order. A new certificate changes none (it is judged as it is made: see
	`set_filled_by`). The product written by the framework's fetch from an unchanged specification is not a change
	(`_product_follows_specification`); the server writes no other identity field in a save of a stored certificate."""
	before = _before(doc)
	if not before:
		return []
	changed = []
	for field in IDENTITY_FIELDS:
		if cstr(doc.get(field)) == cstr(before.get(field)):
			continue
		if field == "product_item" and _product_follows_specification(doc, before):
			continue
		changed.append(field)
	return changed


def filling_changes(doc):
	"""What this save changes of what the certificate certifies, as text, in this order: its results, its customers
	list, the identity fields it changes (`identity_changes`). Empty when it changes none of them. A new certificate
	changes only its results (when it carries test rows); see `set_filled_by`."""
	before = _before(doc)
	changes = []
	if results_changed(doc):
		changes.append(_("its results"))
	if before:
		if customers_changed(doc):
			changes.append(_("its customers list"))
		changes.extend(identity_changes(doc))
	return changes


def filler_rows(source):
	"""The rows of the table "Filled By (all)" that `source` (a document, or a stored one as a dict) carries."""
	return list((source.get(FILLERS_TABLE) if source else None) or [])


def _same_user(a, b):
	"""Two user ids name the same user: compared without regard to case or to spaces around them (the database
	compares a user's id without regard to case, so two ids that differ only so are one User)."""
	a, b = cstr(a).strip().casefold(), cstr(b).strip().casefold()
	return bool(a) and a == b


def _listed(rows, user):
	"""True when a row of `rows` names `user` (the row's `user`: an id, never a full name)."""
	return any(_same_user(row.get("user"), user) for row in rows or [])


def _with_filler_row(rows, user, role=None, filled_on=None):
	"""`rows` with one more row for `user`, unless a row names that user already or `user` is empty. A user is
	listed once, at the first fill: a later fill adds nothing and changes nothing of the row."""
	user = cstr(user).strip()
	if user and not _listed(rows, user):
		rows.append({"user": user, "role": role or None, "filled_on": filled_on or None})
	return rows


def fillers_of_original(doc):
	"""TASKS-397 (decision 349): the rows a new amendment starts from: its original's stored filler rows (each
	with the user, role and time it has there), then a row for each id of the original's old text list and for the
	original's stored `filled_by` that no row names yet (role and time empty: not recorded). All read from the
	database, never from the form, which may carry copied or typed rows. `amended_from` is the framework's field
	(read-only and no copy in both DocTypes, set by Amend); the framework itself refuses, in the same insert, an
	amendment whose original is not cancelled (`Document.validate_amended_from`), but it does not check that the
	cancelled certificate named is the one being amended: read-only and no copy hold in the form only, and an
	insert over the API may name any cancelled certificate. TASKS-397 review, finding 2: such an insert starts from
	THAT certificate's fillers, so it is no weaker than a Duplicate (which starts from no one, as ruled) and no
	stronger; the new certificate is named as an amendment of the certificate it names, so the swap shows. When the
	original cannot be read the save is refused, rather than start the amendment with an empty list."""
	original = frappe.db.get_value(
		doc.doctype, doc.get("amended_from"), ["filled_by", FILLERS_FIELD], as_dict=True
	)
	if not original:
		frappe.throw(
			_(
				"{0} {1} is an amendment of {2}, which cannot be read, so it is not known who filled it. Amend the certificate again from its cancelled original."
			).format(_(doc.doctype), doc.name or "", doc.get("amended_from")),
			title=_("Original not found"),
		)
	rows = []
	for row in frappe.get_all(
		FILLER_ROW_DOCTYPE,
		filters={"parent": doc.get("amended_from"), "parenttype": doc.doctype, "parentfield": FILLERS_TABLE},
		fields=["user", "role", "filled_on"],
		order_by="idx asc",
	):
		_with_filler_row(rows, row.get("user"), row.get("role"), row.get("filled_on"))
	for user in (*filler_words(original.get(FILLERS_FIELD)), original.get("filled_by")):
		# Review of TASKS-433, finding 5: a word longer than a Link holds cannot be a user id (ids run together in
		# an old text); as a row it would stop the amendment's insert on its length. It names nobody; no row.
		if len(cstr(user).strip()) <= USER_ID_LENGTH:
			_with_filler_row(rows, user)
	return rows


def _row_values(row):
	"""A stored filler row as plain values, its name and the framework's own columns included."""
	return dict(row.as_dict()) if callable(getattr(row, "as_dict", None)) else dict(row)


def _put_filler_rows(doc, rows):
	"""Make `rows` (plain values) the document's filler rows, replacing whatever it carried. A row that has a name
	is the stored row of that name (written back as it is); one without is inserted by this save."""
	if _description(doc.doctype):
		doc.set(FILLERS_TABLE, [dict(row) for row in rows])
	else:  # a document built without the database (a test): the rows as plain values
		doc.__dict__[FILLERS_TABLE] = [_dict(row) for row in rows]


def keep_stored_fillers(doc):
	"""TASKS-433 item C.8 (decision 498): THE TABLE CANNOT BE WRITTEN BY A CALLER. A save of a document replaces its
	child rows by the ones it carries, so the rows a caller sends are never kept: they are replaced here, before
	any rule reads them, by the rows the certificate starts this save from, read from the database:

	- a stored certificate: its stored rows, as the framework loaded them before the save (`get_doc_before_save`),
	  each under its own name, in their order, with every value they have; when the framework loaded no stored
	  document (the event is run outside a save), the stored rows and the stored text are read here, so that a
	  stored certificate never ends with fewer rows than it has;
	- a new amendment: its original's rows (`fillers_of_original`);
	- any other new certificate (a Duplicate, an insert that carries rows): none.

	So a row removed, added or altered by the caller, a row of another certificate named in this one's table, and
	rows sent in another order all come to nothing. The old text field is put back the same way (the stored value;
	none on a new certificate): no caller and no code writes a value into it.

	Called first in `before_validate` (every insert, save and submit, the workflow's actions and `set_value`
	included, also when the caller skips `validate`), again by `set_filled_by` in `validate` (which then adds the
	server's own row), and in `before_cancel` and `before_update_after_submit` of both certificates (a cancel and
	a save of a submitted certificate run no `before_validate`; the framework skips these two events when the
	caller, which is then server code, asks it to skip validation).

	Returns the rows it put, as a new list of plain values."""
	before = _before(doc)
	text = before.get(FILLERS_FIELD) if before else None
	if before:
		rows = [_row_values(row) for row in filler_rows(before)]
	elif not doc.is_new():
		place = {"parent": doc.name, "parenttype": doc.doctype, "parentfield": FILLERS_TABLE}
		rows = [
			dict(row)
			for row in frappe.get_all(FILLER_ROW_DOCTYPE, filters=place, fields=["*"], order_by="idx asc")
		]
		text = frappe.db.get_value(doc.doctype, doc.name, FILLERS_FIELD)
	elif doc.get("amended_from"):
		rows = fillers_of_original(doc)
	else:
		rows = []
	_put_filler_rows(doc, rows)
	setattr(doc, FILLERS_FIELD, text)
	return rows


# TASKS-422 item A: what a new amendment never takes over from its cancelled original. The form's Amend copies every
# field, the ones marked "no copy" included (`frappe.model.copy_doc(doc, from_amend)` skips only the name,
# `amended_from`, `amendment_date` and `cancel_reason`), so the mark on a field changes nothing; they are emptied here.
AMENDMENT_STARTS_WITHOUT = (SIGNATURE_FIELD, "approved_by", "approval_date")
NUMBER_FIELD = "coa_number"


def is_new_amendment(doc):
	"""This save inserts a certificate made by Amend (`amended_from` set, not stored yet)."""
	return bool(doc.is_new() and doc.get("amended_from"))


def start_amendment(doc):
	"""TASKS-422 item A, both certificates, in `before_validate` (which runs for every insert, also when the caller
	skips `validate`): a new amendment starts without its original's signature, approver and approval date, and (COA
	AMB) without a signer, whatever the caller sent. So its approver must draw the signature again, and nobody is
	shown as having approved it.

	It also starts in the first state of its workflow: the copy carries the state of the cancelled original
	("Cancelled"), which the framework's workflow check refuses for a new document ("transition not allowed from
	Draft to Cancelled") as soon as the number no longer stops the save. The state is emptied here and the framework
	writes the workflow's first state (`validate_workflow`: an empty state becomes `states[0]`).

	The fillers are not this function's: an amendment starts from its original's stored rows (`keep_stored_fillers`,
	`fillers_of_original`, decision 349). Its number is its own (`set_number`). A stored amendment is not judged again."""
	if not is_new_amendment(doc):
		return
	for field in AMENDMENT_STARTS_WITHOUT:
		setattr(doc, field, None)
	if doc.doctype in SIGNED_CERTIFICATES:
		setattr(doc, SIGNER_FIELD, None)
	setattr(doc, STATE_FIELD[doc.doctype], None)


def set_number(doc):
	"""TASKS-422 item A, `before_save` of both certificates (`set_coa_number`): the certificate's number is its own
	name. An empty number takes the name, as before. A NEW amendment always takes its own name (`<original>-1`, the
	framework's name for an amendment), whatever number the copy carried: the original's number is never reused, and
	the unique check on the field no longer refuses the save. Before, an amendment was the one case that kept the
	copied number. A stored certificate that has a number keeps it."""
	if is_new_amendment(doc) or not doc.get(NUMBER_FIELD):
		setattr(doc, NUMBER_FIELD, doc.name)


def set_filled_by(doc):
	"""`filled_by` is the user who last changed what the certificate certifies (decision 313; TASKS-387 decision
	321): a test result (`results_changed`), the customers list (`customers_changed`), or the lot, product or
	specification (`identity_changes`; the last two are refused in Pending Supervisor before this runs, and every
	change is refused in Approved). It is written here and nowhere else: a value sent by the caller is replaced by the
	stored one, so the field cannot be typed. The signature is not filling (`set_signed_by`).

	A new certificate is filled by its maker when it carries test rows, as before: its identity and the customers
	the server fills in from the specification (`fill_customers`) do not name the maker by themselves. A certificate
	without test rows cannot be approved, and whoever adds them becomes the filler, so this changes no approval.

	TASKS-390 (decision 337), TASKS-391 (decision 340), TASKS-433 item C.8 (decision 498): the table "Filled By
	(all)" holds every user named so in this way in the certificate's whole life, one row per user. This save
	starts from the STORED rows (`keep_stored_fillers`: never the rows the caller sent; never emptied, so a save
	that enters Draft again, by Return for correction, the Reject or a Reopen, keeps them, and the one who returns
	or rejects changes nothing, so is not added for that). When this save changes what the certificate certifies,
	the session user gets a row, unless one names that user already: with the roles held now (`filler_role.held_now`) and the
	time of this save. A later fill by the same user adds no row and changes none. In that same save the stored
	`filled_by`, when it is ANOTHER user and no row names them, gets a row too, before the session user's (TASKS-391
	review, finding 1: a certificate stored before the list existed carries only `filled_by`, and that user is
	about to be replaced there); its role and time are not known and stay empty. A save that fills nothing writes no row at all, so the share and the Reject of an
	Approved certificate need none and write none.

	A new certificate starts from no rows (a Duplicate, whatever rows it carries), except an amendment (TASKS-397,
	decision 349): it starts from its original's stored rows and stored `filled_by` (`fillers_of_original`), so
	whoever filled the original stays barred from approving the amendment.

	Returns what made the session user the filler (`filling_changes`), empty when nobody was named by this save."""
	before = _before(doc)
	changes = filling_changes(doc)
	rows = keep_stored_fillers(doc)
	if changes:
		if before and not _same_user(before.get("filled_by"), frappe.session.user):
			_with_filler_row(rows, before.get("filled_by"))
		doc.filled_by = frappe.session.user
		if not _listed(rows, frappe.session.user):
			_with_filler_row(rows, frappe.session.user, filler_role.held_now(doc.doctype), now_datetime())
		_put_filler_rows(doc, rows)
	else:
		doc.filled_by = before.get("filled_by") if before else None
	return changes


def _signature_cleared_message(doctype, name, changes):
	frappe.msgprint(
		_(
			"The signature of {0} {1} was cleared: this save changed {2}, and whoever changes that becomes its filler. The approver must draw the signature again before approving."
		).format(_(doctype), name or "", ", ".join(changes)),
		title=_("Signature cleared"),
		indicator="orange",
	)


def clear_signature_on_filling(doc, changes):
	"""TASKS-388 (decision 331), COA AMB: a save of a stored certificate that makes someone the filler (`changes`, from
	`set_filled_by`: a change of the results, of the customers list or of the lot, product or specification) also
	empties the signature (`autorizacion`) and its signer (`signed_by`) in that save, and the user is told so (a
	message, not a refusal). Run AFTER `set_signed_by`, so a signature drawn in the same save is cleared too and the
	clear is not undone. A save that only draws the signature names no filler and clears nothing. A new certificate is
	not judged here: it never carries a signer (`set_signed_by`), so its signature cannot serve an approval."""
	if doc.doctype not in SIGNED_CERTIFICATES or not changes or not _before(doc):
		return
	if not (doc.get(SIGNATURE_FIELD) or doc.get(SIGNER_FIELD)):
		return
	setattr(doc, SIGNATURE_FIELD, None)
	setattr(doc, SIGNER_FIELD, None)
	_signature_cleared_message(doc.doctype, doc.name, changes)


def _clear_stored_signature(parenttype, parent, what):
	"""TASKS-388 (decision 331), for a row saved by itself that makes someone the filler of a COA AMB (the row hooks
	below): the certificate's stored signature and signer are emptied in the same transaction, and the user told."""
	if parenttype not in SIGNED_CERTIFICATES:
		return
	stored = frappe.db.get_value(parenttype, parent, [SIGNATURE_FIELD, SIGNER_FIELD], as_dict=True)
	if not stored or not (stored.get(SIGNATURE_FIELD) or stored.get(SIGNER_FIELD)):
		return
	frappe.db.set_value(parenttype, parent, {SIGNATURE_FIELD: None, SIGNER_FIELD: None})
	_signature_cleared_message(parenttype, parent, [what])


def set_signed_by(doc):
	"""TASKS-387 (decision 321), COA AMB: `signed_by` is the user who last drew or changed the signature
	(`autorizacion`) in a save of the stored certificate; emptied with the signature. Written here and nowhere else:
	a value sent by the caller is replaced by the stored one. A new certificate carries no signer, signature or not:
	the form's Amend and Duplicate copy the signature of the certificate they come from, so whoever saves a new
	certificate has not necessarily drawn what it carries. Changing the signature does not make anyone the filler."""
	if doc.doctype not in SIGNED_CERTIFICATES:
		return
	before = _before(doc)
	if not before:
		doc.signed_by = None
	elif cstr(doc.get(SIGNATURE_FIELD)) != cstr(before.get(SIGNATURE_FIELD)):
		doc.signed_by = frappe.session.user if doc.get(SIGNATURE_FIELD) else None
	else:
		doc.signed_by = before.get(SIGNER_FIELD)


def refuse_identity_change_in_review(doc):
	"""TASKS-387 (decision 321): in Pending Supervisor the lot, product and specification of a certificate are not
	changed, by any user (no role is exempt), on any path (the form, `frappe.client.save` / `submit` /
	`set_value`). What decides is the STORED state: a plain save that sends another state with a new lot in the same
	call (Pending Supervisor -> Approved, or -> Draft) is refused as well. The way to correct them is the workflow's
	"Return for correction" (Pending Supervisor -> Draft); in Draft they can be changed, and the changer becomes the
	filler. Called in `before_validate`, which runs for every save and submit."""
	before = _before(doc)
	if not before or cint(before.get("docstatus")) != 0:
		return
	if before.get(STATE_FIELD[doc.doctype]) != PENDING_SUPERVISOR:
		return
	changed = identity_changes(doc)
	if changed:
		frappe.throw(
			_(
				'{0} {1} is {2}: its {3} cannot be changed in this state. Use "{4}" to take it back to Draft, correct it there and send it for review again.'
			).format(
				_(doc.doctype),
				doc.name,
				_(PENDING_SUPERVISOR),
				", ".join(changed),
				_(RETURN_FOR_CORRECTION),
			),
			title=_("Certificate under review"),
		)


def _note_filler_on_stored(parenttype, parent):
	"""For a row saved by itself (the two row hooks below): the session user becomes the stored certificate's
	`filled_by` and, unless a stored row names that user already, gets a row in its stored table "Filled By (all)"
	(TASKS-390, decision 337; TASKS-433 item C.8, decision 498), in the same transaction as the row. The stored
	`filled_by` this replaces gets a row first when none names that user (role and time empty: not recorded).

	The rows are inserted directly (no save of the certificate, which may not be saved from inside a row's own
	save; no event of the filler row runs, and its user is not checked as a link: it is the session user). The old
	text field is not written. A certificate that is not stored gets nothing."""
	user = frappe.session.user
	# TASKS-391 review: read under a row lock (finding 6) and keep the stored `filled_by` in the list (finding 1).
	stored = frappe.db.get_value(parenttype, parent, ["name", "filled_by"], as_dict=True, for_update=True)
	if not stored:
		return
	place = {"parent": parent, "parenttype": parenttype, "parentfield": FILLERS_TABLE}
	# Review of TASKS-433, finding 3: the stored filler rows are read under a lock too, AFTER the certificate's own
	# row lock. A plain read here answers from the view this transaction opened at its first read, so a second
	# request that waited for the lock above would not see the row the first one committed meanwhile, and would
	# write a second row for the same user, or a row with the same `idx`. A locking read answers with what is
	# committed now. (With the database's snapshot isolation on, the second request gets the framework's "record
	# has changed since last read" at the lock above and nothing of it is written: the accepted "save again",
	# decision 483.)
	rows = frappe.db.get_values(
		FILLER_ROW_DOCTYPE, place, ["user", "idx"], as_dict=True, order_by="idx asc", for_update=True
	)
	last = max([cint(row.get("idx")) for row in rows], default=0)
	new = []
	if not _same_user(stored.get("filled_by"), user) and not _listed(rows, stored.get("filled_by")):
		_with_filler_row(new, stored.get("filled_by"))
	if not _listed([*rows, *new], user):
		_with_filler_row(new, user, filler_role.held_now(parenttype), now_datetime())
	for idx, row in enumerate(new, last + 1):
		frappe.get_doc({"doctype": FILLER_ROW_DOCTYPE, **place, "idx": idx, **row}).db_insert()
	frappe.db.set_value(parenttype, parent, {"filled_by": user})


def note_filler_of_row(doc, method=None):
	"""doc_events hook on the result row DocType (`before_validate`, `on_trash`): a result row saved, inserted or
	deleted BY ITSELF does not pass through the certificate's `validate`, so `set_filled_by` never sees it. When
	such a save changes the results (a field the evaluation reads differs from the stored row, the row is new, or
	it is deleted: the same rule as `results_changed`), the certificate the row belongs to (the one sent and the
	one stored) gets the session user as `filled_by`, and a COA AMB loses its stored signature and signer
	(`_clear_stored_signature`, TASKS-388 decision 331). Rows of any other parent are not touched. A save of the
	certificate itself runs no row event."""
	stored = None
	if doc.get("name") and not doc.is_new():
		stored = frappe.db.get_value(
			doc.doctype, doc.get("name"), ["parent", "parenttype", *EVALUATION_FIELDS], as_dict=True
		)
	if method == "on_trash":
		changed = bool(stored)
		owners = {(stored.parenttype, stored.parent)} if stored else set()
	else:
		changed = not stored or _evaluated(stored) != _evaluated(doc)
		owners = {(doc.get("parenttype"), doc.get("parent"))}
		if stored:
			owners.add((stored.parenttype, stored.parent))
	if not changed:
		return
	# second read, finding 2: a parenttype is a certificate as the database compares it ("coa amb", "COA AMB ")
	owners = {(certificate_type(t), p) for t, p in owners}
	for parenttype, parent in sorted(o for o in owners if o[0] and o[1]):
		_note_filler_on_stored(parenttype, parent)
		_clear_stored_signature(parenttype, parent, _("its results"))  # TASKS-388 (decision 331)


def note_customer_row(doc, method=None):
	"""TASKS-387 (decision 321), doc_events hook on the customers row DocType (`Customer Item`; `before_validate`,
	`on_trash`): a row of a certificate's customers list saved, inserted or deleted BY ITSELF does not pass through
	the certificate's save. When it changes the list (a new row, a deleted row, any field of the row, or the row
	moved to another parent), the certificate it belongs to (the one sent and the one stored) is refused when it is
	Approved (the lock), else gets the session user as `filled_by` and loses its stored signature and signer
	(TASKS-388, decision 331), as `note_filler_of_row` does for a result row.
	Rows of any other parent (an Item, a specification) are not judged."""
	stored = None
	if doc.get("name") and not doc.is_new():
		stored = frappe.db.get_value(doc.doctype, doc.get("name"), "*", as_dict=True)
	owners = set()
	if method != "on_trash":
		owners.add((doc.get("parenttype"), doc.get("parent")))
	if stored:
		owners.add((stored.get("parenttype"), stored.get("parent")))
	# second read, finding 2: a parenttype is a certificate as the database compares it ("coa amb", "COA AMB ")
	owners = sorted({(certificate_type(t), p) for t, p in owners if certificate_type(t) and p})
	if not owners:
		return
	if method == "on_trash":
		changed = bool(stored)
	else:
		changed = (
			not stored
			or any(cstr(stored.get(f)) != cstr(doc.get(f)) for f in ("parent", "parenttype", "parentfield"))
			or _rows_differ([stored], [doc], doc.doctype)
		)
	if not changed:
		return
	for parenttype, parent in owners:
		state = frappe.db.get_value(parenttype, parent, [STATE_FIELD[parenttype], "docstatus"], as_dict=True)
		if state and cint(state.get("docstatus")) == 0 and state.get(STATE_FIELD[parenttype]) == APPROVED:
			frappe.throw(
				_(
					"{0} {1} is Approved: its customers list cannot be changed. A Quality Manager must Reject it to Draft first."
				).format(_(parenttype), parent),
				title=_("Approved certificate"),
			)
	for parenttype, parent in owners:
		_note_filler_on_stored(parenttype, parent)
		_clear_stored_signature(parenttype, parent, _("its customers list"))  # TASKS-388 (decision 331)


def refuse_submit_unless_approved(doc):
	"""A certificate that its workflow submits (COA AMB: Approved -> Certificate Shared) goes from docstatus 0 to 1
	only from the STORED state Approved. Every other submit is refused, for every role and every way there: the
	form's Submit, `frappe.client.submit`, a save or an insert that carries docstatus 1, a bulk submit. Without
	this a Draft could be submitted directly: the framework then names it by the first submitted state of the
	workflow, "Certificate Shared", and it would count as a certificate that stands for its lot without ever
	having been approved by a second person.

	What is read is what the database holds, not what the caller sends. A new document has no stored state, so it
	is never inserted as submitted; that covers the amendment of a cancelled certificate, which is a new draft and
	goes through approval again. From Approved, WHERE the submit may go is the lock's business
	(`ApprovedLock.refuse_edit_of_approved`). A document that is already submitted is not judged here."""
	if doc.doctype not in SHARED_STATE or cint(doc.docstatus) != 1:
		return
	before = _before(doc)
	if before and cint(before.get("docstatus")) != 0:
		return
	if _was_approved(before):
		return
	frappe.throw(
		_(
			"{0} {1} cannot be submitted: {2}. A certificate is submitted only by its workflow, from the state Approved to {3}, after another person approved it. Take it through Review and Approve first."
		).format(
			_(doc.doctype),
			doc.name or "",
			_("its stored state is {0}, not Approved").format(
				before.get(STATE_FIELD[doc.doctype]) or _("empty")
			)
			if before
			else _("it is new and was never approved"),
			SHARED_STATE[doc.doctype],
		),
		title=_("Certificate not approved"),
	)


def refuse_changed_results_at_share(doc):
	"""The submit of an Approved COA AMB (Approved -> Certificate Shared) is the workflow's own move and passes the
	lock; the results it was approved with do not change in that save."""
	if cint(doc.docstatus) == 1 and _was_approved(_before(doc)) and results_changed(doc):
		frappe.throw(
			_(
				"{0} {1} is Approved: its results cannot be changed while it is shared. A Quality Manager must Reject it to Draft first."
			).format(_(doc.doctype), doc.name),
			title=_("Approved certificate"),
		)


def is_share(doc):
	"""This save submits a certificate whose stored state is Approved (COA AMB: the workflow's share, Approved ->
	Certificate Shared; every other submit from Approved is refused by the lock)."""
	return cint(doc.docstatus) == 1 and _was_approved(_before(doc))


# TASKS-387 (decision 322): what the share may change. Not compared at the share:
# - the state field and `docstatus` (the share's own move), `modified` / `modified_by` (written by the framework in
#   every save, before any rule runs);
# - the framework's metadata columns `_user_tags`, `_comments`, `_assign`, `_liked_by`, `_seen`: tags, the comment
#   cache, assignments, likes and views are written by the framework outside the certificate's save (`db.set_value`,
#   and `_seen` by `reset_seen` at the start of this very save); they are not part of what is certified, and a form
#   read before a comment was added would otherwise not be shared;
# - what this save derives from the stored rows: the result fields, recomputed from the same rows in `validate`
#   (`evaluate_overall_result`), and the `status` of each test row (written by the evaluation and by
#   `evaluate_formula_parameters`, never read by them);
# - what this save writes from the stored certificate whatever the caller sends: `filled_by` (`set_filled_by`: the
#   results, customers and identity are unchanged, so the stored one), the old text list of fillers
#   (`keep_stored_fillers`: the stored one; the table of fillers IS compared, after the stored rows were put back
#   in it, so it never differs), `approved_by` / `approval_date`
#   (`set_approval`: the stored ones), `signed_by` (`set_signed_by`: the signature is unchanged, so the stored one).
# Everything else is compared, the framework's `name`, `owner`, `creation`, `idx`, and each row's `idx`, `parent`,
# `parentfield`, `parenttype`, `owner` and `creation` included. The QR token and the shared PDF are written in
# `on_submit`, AFTER this comparison (`coa_qr.on_coa_submit`: the token by `db.set_value`, the PDF as an attached
# File): the token sent in the share must still be the stored one, and the PDF is no field of the certificate.
# Also after it, in `before_save`: `set_coa_number` (only when the number is empty) and `set_approval_info` (only
# when the approval date is empty).
SHARE_UNCOMPARED_FIELDS = frozenset(
	("docstatus", "modified", "modified_by", "_user_tags", "_comments", "_assign", "_liked_by", "_seen")
)
SHARE_DERIVED_FIELDS = frozenset(
	("overall_result", "compliance_status", "failed_parameters", "pass_percentage", "tested_percentage")
).union(("filled_by", FILLERS_FIELD, "approved_by", "approval_date", SIGNER_FIELD))
SHARE_UNCOMPARED_ROW_FIELDS = frozenset(("docstatus", "modified", "modified_by"))
SHARE_DERIVED_ROW_FIELDS = {RESULT_ROW_DOCTYPE: frozenset(("status",))}


# TASKS-388 (decision 332): the fields of both certificates that the framework fetches from the specification
# (`fetch_from: linked_tds.<field>`), as shipped in coa_amb.json and coa_amb2.json. In a save at docstatus 0 the
# framework writes them before any rule runs (`BaseDocument.get_invalid_links`, called by `_validate_links`): the
# first group always (the value sent is overwritten), the second ("fetch if empty") only when the value is empty.
# At docstatus 1 (the share) it writes none of them. Named here so that a document built without the database (a
# test) is judged as on a site; on a site the DocType's description is read as well.
REFETCHED_CERTIFICATE_FIELDS = (
	"product_item",
	"item_name",
	"item_code",
	"tds_settings",
	"tds_naming_series",
	"tds_version",
	"tds_sequence",
)
FETCHED_IF_EMPTY_CERTIFICATE_FIELDS = (
	"cas_number",
	"inci_name",
	"shelf_life",
	"packaging",
	"storage_and_handling_conditions",
	"formula_based_criteria",
)


def _fetch_fields(doctype):
	"""({field: df} fetched on every draft save, {field: df} fetched when empty) of a DocType, from its description
	when the site has one, and the shipped fields of the certificates named above."""
	always = {f: _dict(fieldname=f, fetch_from=f"linked_tds.{f}") for f in REFETCHED_CERTIFICATE_FIELDS}
	if_empty = {
		f: _dict(fieldname=f, fetch_from=f"linked_tds.{f}", fetch_if_empty=1)
		for f in FETCHED_IF_EMPTY_CERTIFICATE_FIELDS
	}
	meta = frappe.get_meta(doctype)
	if callable(getattr(meta, "get", None)):
		for df in meta.get("fields") or []:
			if df.get("fetch_from"):
				(if_empty if df.get("fetch_if_empty") else always)[df.get("fieldname")] = df
				(always if df.get("fetch_if_empty") else if_empty).pop(df.get("fieldname"), None)
	return always, if_empty


# TASKS-422 item D1: the field types that hold text. A certificate field of one of them that the framework fetches
# from a NUMBER field of the specification gets the number itself in memory (`BaseDocument.set_fetch_from_value`
# copies the value as it is), while the database holds its text.
TEXT_FIELD_TYPES = frozenset(("Data", "Small Text", "Text", "Long Text", "Link", "Select", "Read Only"))


def keep_fetched_text_as_text(doc, method=None):
	"""TASKS-422 item D1, both certificates: "TDS Sequence number" (`tds_sequence`) is a Data field fetched from the
	specification's `tds_sequence`, which is an Int. On every save of a draft the framework fetches it again and
	writes the integer 1 over the stored text "1"; the two are not equal, so the version of that save recorded
	"TDS Sequence number from 1 to 1" although nothing changed (`frappe.core.doctype.version.version.get_diff`
	compares the values as they are). Here, in `validate` (after the fetch, before the version is taken), a number in
	a fetched text field becomes its text, which is what the database stores for it; the comparison then finds no
	change. Every fetched text field of the certificate is covered, not that one by name; today it is the only one
	whose source is a number. A value that is already text, an empty value and a check are left as they are.

	TASKS-427 item B.7.2 (decision 471): it also runs as a `before_validate` doc event of both certificates
	(hooks.py). The framework fetches in every save at docstatus 0, before `before_validate`, and takes the version
	after; `validate`, where this was called alone, is skipped when the caller asks for `ignore_validate`, and the
	number then stayed on the document, so such a save still recorded "from 1 to 1". `before_validate` runs for
	every save and insert. `method` is the event's name, given by the framework and not read."""
	always, if_empty = _fetch_fields(doc.doctype)
	for fieldname, df in {**always, **if_empty}.items():
		if df.get("fieldtype") and df.get("fieldtype") not in TEXT_FIELD_TYPES:
			continue
		value = doc.get(fieldname)
		if isinstance(value, int | float) and not isinstance(value, bool):
			setattr(doc, fieldname, cstr(value))


def _fetched_from_empty(doc, before, df):
	"""A "fetch if empty" field that was empty in the stored certificate and now holds exactly what the framework
	fetches into it in this save (Frappe's own `set_fetch_from_value`, on the value read from the linked record):
	the server's write, not the caller's. The link is the stored one; a change of the link is compared by itself."""
	if cstr(before.get(df.fieldname)).strip() or not cstr(doc.get(df.fieldname)).strip():
		return False
	link_field, source = df.fetch_from.split(".", 1)
	link = doc.get(link_field)
	if not link or cstr(link) != cstr(before.get(link_field)):
		return False
	link_doctype = SPECIFICATION_DOCTYPE
	meta = frappe.get_meta(doc.doctype)
	if callable(getattr(meta, "get_field", None)) and meta.get_field(link_field):
		link_doctype = meta.get_field(link_field).options or link_doctype
	values = frappe.db.get_value(link_doctype, link, [source], as_dict=True)
	if not values:
		return False
	from frappe.model.base_document import BaseDocument

	probe = SimpleNamespace()
	BaseDocument.set_fetch_from_value(probe, link_doctype, df, values)
	return cstr(getattr(probe, df.fieldname, None)) == cstr(doc.get(df.fieldname))


def _first_difference_at_share(doc, before, refetched=False):
	"""The first difference between this save and the stored certificate, as text, or None. Parent fields first (in
	the DocType's order), then each table: its number of rows, the name of each row in its place, then each field.

	`refetched` (TASKS-388, decision 332: a save at docstatus 0, where the framework fetches before any rule runs):
	the fields it always fetches, of the certificate and of each row (`_fetch_fields`, `_fetched_row_fields`), are
	not compared, and a "fetch if empty" field is not a difference when it was empty and now holds what the framework
	fetches into it (`_fetched_from_empty`)."""
	description = _description(doc.doctype)
	ignore = SHARE_UNCOMPARED_FIELDS | SHARE_DERIVED_FIELDS | {STATE_FIELD[doc.doctype]}
	fetched_if_empty = {}
	if refetched:
		always, fetched_if_empty = _fetch_fields(doc.doctype)
		ignore = ignore | set(always)
	if description:
		columns, types, tables = description
	else:
		tables = [
			(f, None)
			for f in dict.fromkeys(
				[k for k, v in (before.items() if isinstance(before, dict) else []) if isinstance(v, list)]
				+ [k for k, v in getattr(doc, "__dict__", {}).items() if isinstance(v, list)]
			)
		]
		table_names = {t for t, _o in tables}
		columns = [
			f for f in dict.fromkeys(_plain_fields(before) + _plain_fields(doc)) if f not in table_names
		]
		types = dict(STANDARD_FIELD_TYPES)
	for f in columns:
		if f in ignore:
			continue
		if _comparable(before.get(f), types.get(f)) != _comparable(doc.get(f), types.get(f)):
			if f in fetched_if_empty and _fetched_from_empty(doc, before, fetched_if_empty[f]):
				continue
			return _("field {0}").format(f)
	for table, row_doctype in tables:
		old_rows, new_rows = list(before.get(table) or []), list(doc.get(table) or [])
		if len(old_rows) != len(new_rows):
			return _("table {0}: {1} rows instead of the {2} stored").format(
				table, len(new_rows), len(old_rows)
			)
		row_description = _description(row_doctype) if row_doctype else None
		row_types = row_description[1] if row_description else dict(STANDARD_FIELD_TYPES)
		row_ignore = SHARE_UNCOMPARED_ROW_FIELDS | SHARE_DERIVED_ROW_FIELDS.get(row_doctype, frozenset())
		if not row_doctype and table == RESULT_TABLE:
			row_ignore = row_ignore | SHARE_DERIVED_ROW_FIELDS[RESULT_ROW_DOCTYPE]
		if refetched:
			row_ignore = row_ignore | set(_fetched_row_fields(row_doctype))
		for place, (old, new) in enumerate(zip(old_rows, new_rows, strict=True), 1):
			if cstr(old.get("name")) != cstr(new.get("name")):
				return _("table {0}, row {1}: row {2} instead of the stored row {3}").format(
					table, place, new.get("name") or _("(new)"), old.get("name")
				)
			fields = (
				row_description[0]
				if row_description
				else list(dict.fromkeys(_plain_fields(old) + _plain_fields(new)))
			)
			for f in fields:
				if f in row_ignore:
					continue
				if _comparable(old.get(f), row_types.get(f)) != _comparable(new.get(f), row_types.get(f)):
					return _("table {0}, row {1} ({2}): field {3}").format(table, place, old.get("name"), f)
	return None


# TASKS-427 item B.1 (decisions 467 and 478): WHO SHARES. The share of a customer certificate (COA AMB: the stored
# state Approved at docstatus 0 -> docstatus 1, the workflow's "Submit for Sales Approval" -> Certificate Shared) is
# made by Sales or the Director, or by the Quality Manager as their delegate: WHICH ROLES is the workflow's business
# (the roles of that transition, shipped in `fixtures/workflow.json`; the framework offers and checks the action by
# them). What is refused here, to every role and on every path, is the share by a FILLER of the certificate: a user
# who is the `user` of a row of its stored table "Filled By (all)", or is its stored `filled_by`.
#
# The share asks nothing about the signature: who drew it (`signed_by`) is judged at Quality's final approval only
# (`refuse_unless_approvable`), and whoever shares need not be that person.
#
# No user is exempt, the built-in Administrator included: a filler does not share, as a filler does not approve
# (`refuse_unless_approvable` exempts nobody either), and a caller that skips the permission checks is judged like
# any other: this is a rule of the certificate, not a permission.
#
# WHO IS A FILLER (TASKS-433 item C.8, decision 498; one reader, `is_filler_of`, for the share and for the final
# approval). The rule is PER PERSON: a user is a filler of a certificate when their id is
#   - its `filled_by`, or
#   - the `user` of one of its filler rows (the id; never a full name, never the row's role), or
#   - a word of its old text list (`FILLERS_FIELD`: what a certificate filled before the table existed carries
#     until, and after, the patch has copied it into rows; the words are what stands between line ends, spaces,
#     tabs, commas, semicolons and vertical bars),
# each compared without regard to case. The roles the user holds now, and the role a row records, are not read:
# no role exempts a filler. A row holds one id, so nothing is read as "two ids run together" any more, and a word
# that merely CONTAINS a user's id names nobody (review of TASKS-427, finding 3: the old doubt refused a person
# whose id was part of another's).
FILLER_LIST_SEPARATORS = (",", ";", "|")


def filler_words(value):
	"""The words of an old text list of fillers: what stands between line ends, spaces, tabs and
	`FILLER_LIST_SEPARATORS`."""
	text = cstr(value)
	for separator in FILLER_LIST_SEPARATORS:
		text = text.replace(separator, " ")
	return text.split()


def is_filler_of(stored, user):
	"""True when `user` is a filler of the certificate `stored` (see above): its `filled_by`, the `user` of one of
	its filler rows, or a word of its old text list. No query."""
	if not cstr(user).strip() or not stored:
		return False
	if _same_user(stored.get("filled_by"), user) or _listed(filler_rows(stored), user):
		return True
	return any(_same_user(word, user) for word in filler_words(stored.get(FILLERS_FIELD)))


def refuse_share_by_filler(doc):
	"""TASKS-427 item B.1 (decisions 467 and 478): the share of a customer certificate is refused to a filler of it
	(see above). Judged on the STORED certificate (what the caller sends for the rows and the two fields is not
	read) and for the session user. Called from `refuse_changes_at_share`, so in `before_validate`, which runs for every submit, also
	when `validate` is skipped: the workflow's action (the form, `frappe.model.workflow.apply_workflow`, a bulk
	workflow action), `frappe.client.submit`, a save that carries docstatus 1, a bulk submit. A document that is not
	being shared in this save is not judged (`is_share`)."""
	if not is_share(doc) or doc.doctype not in SHARED_STATE:
		return
	if is_filler_of(_before(doc), frappe.session.user):
		frappe.throw(
			_(
				"{0} {1} cannot be shared by you: you entered or changed its results, its customers list, its lot, its product or its specification, so your user is on its list of fillers. A person who changed none of them shares it. Nothing was shared."
			).format(_(doc.doctype), doc.name or ""),
			title=_("Share refused"),
		)


def refuse_changes_at_share(doc):
	"""TASKS-387 (decision 322): the share of a COA AMB (stored Approved at docstatus 0 -> docstatus 1) changes
	nothing of the certificate but its state: every parent field and every row of every child table (all its
	fields, the rows matched by their name in their place, their number too) is compared with the stored Approved
	certificate, and the first difference is refused by name. What is not compared is listed above
	(`SHARE_UNCOMPARED_FIELDS`, `SHARE_DERIVED_FIELDS`, the rows' own). The form's share (`apply_workflow`) reloads the
	certificate from the database and passes; a direct `frappe.client.submit` / `save` carries what the caller sent.
	Called in `before_validate`, which runs also when `validate` is skipped; the result rows keep their own message
	first (`refuse_changed_results_at_share`)."""
	if not is_share(doc):
		return
	# TASKS-427 item B.1 (decisions 467 and 478): who shares is judged before what is shared
	refuse_share_by_filler(doc)
	refuse_changed_results_at_share(doc)
	difference = _first_difference_at_share(doc, _before(doc))
	if difference:
		frappe.throw(
			_(
				"{0} {1} is Approved: it is shared exactly as it was approved, and this save changes {2}. Nothing was shared. To change it, a Quality Manager must Reject it to Draft first."
			).format(_(doc.doctype), doc.name, difference),
			title=_("Approved certificate"),
		)


def refuse_changes_leaving_approved(doc):
	"""TASKS-388 (decision 332): the save that takes a certificate from the stored state Approved (docstatus 0) to
	another state at docstatus 0 (the workflow's Reject, or a plain save that sends another state) changes nothing
	but the state. The share's comparison is used (`_first_difference_at_share`): every parent field and every row of
	every table against the stored certificate, the first difference refused by name, with the share's exclusions
	(the derived fields include `approved_by` / `approval_date`, which `set_approval` empties in this save, and
	`filled_by` / `signed_by`, which stay as stored), and, because the framework fetches at docstatus 0 before any
	rule runs, what it fetches (`refetched`). The withdrawal of the lot is as before (`note_lot_move`, `write_lot`).
	Corrections are made afterwards, in Draft. Both certificates, every role and path; in `before_validate`."""
	if not leaves_approved(doc):
		return
	difference = _first_difference_at_share(doc, _before(doc), refetched=True)
	if difference:
		frappe.throw(
			_(
				"{0} {1} is Approved: going back to {2} changes nothing but its state, and this save changes {3}. Nothing was saved. Take it back first (the workflow's Reject), then correct it in Draft."
			).format(_(doc.doctype), doc.name, _(state_of(doc) or ""), difference),
			title=_("Approved certificate"),
		)


def _state_docstatus(doctype, state):
	"""The docstatus the certificate's active workflow gives a state (0, 1 or 2), else None (no workflow, or a
	state the workflow does not have)."""
	workflow = frappe.db.get_value("Workflow", {"document_type": doctype, "is_active": 1}, "name")
	if not workflow:
		return None
	for row in frappe.get_cached_doc("Workflow", workflow).get("states") or []:
		if row.get("state") == state:
			return cint(row.get("doc_status"))
	return None


def refuse_draft_in_submitted_state(doc):
	"""TASKS-387 (decision 322): a save at docstatus 0 does not take a certificate INTO a state that its workflow
	gives docstatus 1 (COA AMB: Certificate Shared). Without this, a plain save from the stored state Approved with
	that state and docstatus 0 passed the lock and the workflow check, counted as leaving Approved (so it withdrew
	the lot) and left a draft in a submitted state. The state's docstatus is read from the workflow. A save that
	keeps the stored state is not judged here. Both certificates; every role."""
	if cint(doc.docstatus) != 0:
		return
	state = state_of(doc)
	before = _before(doc)
	if not state or (before and before.get(STATE_FIELD[doc.doctype]) == state):
		return
	if _state_docstatus(doc.doctype, state) == 1:
		frappe.throw(
			_(
				"{0} {1} cannot be saved as {2} without being submitted: in its workflow {2} is a submitted state. Use the workflow's action."
			).format(_(doc.doctype), doc.name or "", _(state)),
			title=_("Workflow state"),
		)


# Review of TASKS-425 item D: the framework's Discard (`Document.discard`, also `frappe.desk.form.save.discard`) sets
# docstatus 2 by `db_set` on a docstatus-0 document and runs `before_discard` and `on_discard` only: no
# `before_validate`, no `validate`, no `on_update`, no cancel hook. An Approved certificate is at docstatus 0 on both
# types, so without a refusal here anyone with write could discard it: no reason, the lot's release not withdrawn,
# the Approved lock not asked, and the certificate then deletable.
# THE RULE (TASKS-438 item E.5, decision 528): a Discard is refused unless the STORED certificate, at docstatus 0, is
# in Draft. Every other stored state at docstatus 0 is refused with one sentence: Approved (a release is at stake),
# the states of the approval chain (a Review or Quality's approval is at stake; the workflow's own way back to Draft
# is role-checked, the Discard is not), a state the workflow gives docstatus 1 or 2 (prod's "Certificate Shared" at
# docstatus 0, discarded in the TASKS-437 run and left docstatus 2 still marked shared), the two states no transition
# enters, and no state at all (the install's patch, TASKS-438 item E.1, gives every draft one). A row that is not a
# stored draft is left to the framework, which refuses to discard it.
#
# WHERE: `before_discard` of both controllers (`ApprovedLock`). Frappe 16.17.5 runs it by `run_method` inside
# `Document.discard` before its only write (`db_set("docstatus", 2)`), on every path: the form's
# `frappe.desk.form.save.discard` and `run_doc_method("discard")` (whitelisted) call that same method, and
# `run_method` has no flag that skips the controller's method. The state is read from the database, not from the
# document the caller sent.


def refuse_discard(doc):
	"""`before_discard` of both certificates (`ApprovedLock`): refused unless the stored state is Draft (above)."""
	field = STATE_FIELD[doc.doctype]
	stored = frappe.db.get_value(doc.doctype, doc.name, [field, "docstatus"], as_dict=True)
	if not stored or cint(stored.get("docstatus")) != 0:
		return  # no stored draft: the framework's own refusals speak
	state = stored.get(field)
	if state == DRAFT:
		return
	frappe.throw(
		_(
			"{0} {1} cannot be discarded: its stored state is {2}, and only a certificate in Draft can be discarded."
		).format(_(doc.doctype), doc.name or "", _(state) if state else _("empty")),
		title=_("Discard refused"),
	)


# TASKS-440 item H.1 (decision 534): after a Discard the certificate's state is "Cancelled", with one Comment.
# WHERE: `on_discard` of both controllers (`ApprovedLock`). Frappe 16.17.5 `Document.discard` runs it by `run_method`
# right after its only write (`db_set("docstatus", 2)`), on every path that discards (the form's
# `frappe.desk.form.save.discard`, `run_doc_method("discard")`): it is the framework's own "after Discard" event (a
# Server Script calls it "After Discard"), and ERPNext uses it the same way (`WorkOrder.on_discard` sets its status
# to Cancelled). `before_discard` would write before the framework knows the discard goes through; nothing else runs.
# ONLY FROM DRAFT: `refuse_discard` (decision 528) refuses every stored state but Draft before the framework writes,
# and a refusal stops `discard` before `db_set` and before this event. The write here repeats that condition anyway
# (stored state Draft, docstatus 2): a row that is not such a discarded Draft is not written and gets no Comment.
# HOW IT WRITES, as the install's state patch (`patches/t438_certificate_states.py`): the state column only, by one SQL
# UPDATE; `modified` and every other column are left as the framework's discard left them; no save, no validation,
# no Version. Only when that UPDATE changed the row (the cursor's `rowcount`), ONE Comment (type Info), by the
# framework's `add_comment` (inserted without a permission check, as every Comment of this module; an insert writes no
# Version: `Document.save_version` returns for a document with nothing before it). The Comment is stored in the
# language of the user who discards (as the withdrawal's Comment, `keep_withdrawal_reason`): a timeline shows a
# Comment's stored text, untranslated.
DISCARD_COMMENT = "Discarded from Draft; state set to Cancelled."
DISCARDED_STATE = "Cancelled"


def cancel_after_discard(doc):
	"""`on_discard` of both certificates (`ApprovedLock`): the discarded Draft's state becomes Cancelled (above).
	-> True when it was written."""
	field = STATE_FIELD[doc.doctype]
	frappe.db.sql(
		f"update `tab{doc.doctype}` set `{field}` = %s where name = %s and docstatus = 2 and `{field}` = %s",
		(DISCARDED_STATE, doc.name, DRAFT),
	)
	if frappe.db._cursor.rowcount != 1:
		return False
	doc.set(field, DISCARDED_STATE)
	doc.add_comment("Info", _(DISCARD_COMMENT))
	return True


def lot_records(lot):
	"""TASKS-387 (decision 323): the lot record and every record below it, read level by level through
	`parent_batch_amb` (at most `LOT_LEVELS_BELOW` levels below; a record met twice is not read again, so a loop in
	the data ends). On a site whose lot records have no parent field, the record alone."""
	if not lot:
		return []
	records, level = [lot], [lot]
	if not frappe.get_meta(LOT_DOCTYPE).has_field(LOT_PARENT_FIELD):
		return records
	seen = {lot}
	for _depth in range(LOT_LEVELS_BELOW):
		below = [
			name
			for name in frappe.get_all(LOT_DOCTYPE, filters={LOT_PARENT_FIELD: ["in", level]}, pluck="name")
			if name not in seen
		]
		if not below:
			break
		seen.update(below)
		records.extend(below)
		level = below
	return records


def lot_batches(lot):
	"""The names of the native Batches of a lot record AND of every record below it (TASKS-387, decision 323:
	amb_w_spc's projection links a Batch to a level-2 record, so a lot (level 1) has Batches only through its
	sub-lots; `lot_records`). On a site where `Batch` has no `custom_batch_amb` (the projection of amb_w_spc is not
	installed) no Batch belongs to a lot, so the list is empty and the two checks that read it find nothing: that is
	said here, not hidden; any error of the read itself is raised."""
	if not lot or not frappe.get_meta("Batch").has_field(BATCH_LOT_FIELD):
		return []
	return frappe.get_all("Batch", filters={BATCH_LOT_FIELD: ["in", lot_records(lot)]}, pluck="name")


def lot_batches_or_reason(doc):
	"""TASKS-438 item E.2 (decision 525): the Batches the two approval checks read (`lot_batches`), or the reason the
	approval is refused for want of them. -> (batches, None), or ([], the reason). A certificate that names a lot
	record has a reason when the site's `Batch` has no `custom_batch_amb` field (no Batch can name a lot there), or
	when no Batch is linked to the record or to any record below it. A certificate that names no lot record: ([],
	None). Read by the approval (`approvable_lot_batches`) and by its preview (`approval_refused_for`): one text."""
	lot = doc.get("batch_reference")
	if not lot:
		return [], None
	if not frappe.get_meta("Batch").has_field(BATCH_LOT_FIELD):
		return [], _(
			"on this site Batch has no field {0}, so no stock Batch can be linked to lot record {1}: the inspection and non-conformance checks cannot be run."
		).format(BATCH_LOT_FIELD, lot)
	batches = lot_batches(lot)
	if not batches:
		return [], _(
			"no stock Batch is linked to lot record {0} or below it: the inspection and non-conformance checks cannot be run."
		).format(lot)
	return batches, None


def approvable_lot_batches(doc):
	"""TASKS-390 (decision 335): the Batches the two approval checks read (`lot_batches`), failing CLOSED. A
	certificate that names a lot record is refused, with its own message, when the site's `Batch` has no
	`custom_batch_amb` field (no Batch can name a lot there), or when no Batch is linked to the record or to any record
	below it: in both cases the Rejected-inspection and open-Non-Conformance checks could not be run, and an empty
	answer would pass them. Every role. A certificate that names no lot releases no lot and reads no Batch (as
	before). The reason is `lot_batches_or_reason`'s (TASKS-438 item E.2)."""
	batches, reason = lot_batches_or_reason(doc)
	if reason:
		_refuse(doc, reason)
	return batches


def rejected_inspections(batches):
	"""Submitted Quality Inspections with status Rejected on these Batches. A draft inspection, filled or not, is
	not a failure (Quality, 2026-11-26: results are captured in the certificate itself)."""
	if not batches:
		return []
	return frappe.get_all(
		"Quality Inspection",
		filters={"batch_no": ["in", batches], "status": "Rejected", "docstatus": 1},
		pluck="name",
	)


def open_non_conformances(batches):
	"""Non Conformances of these Batches that are not finished. On a site without the Non Conformance DocType, or
	where it has no `custom_batch_reference` field, a Non Conformance cannot name a Batch: nothing is read and
	nothing is refused."""
	if not batches or not frappe.db.exists("DocType", NON_CONFORMANCE):
		return []
	if not frappe.get_meta(NON_CONFORMANCE).has_field(NON_CONFORMANCE_BATCH_FIELD):
		return []
	return frappe.get_all(
		NON_CONFORMANCE,
		filters={
			NON_CONFORMANCE_BATCH_FIELD: ["in", batches],
			"status": ["not in", list(NON_CONFORMANCE_CLOSED_STATUSES)],
		},
		pluck="name",
	)


def _is_header_row(row):
	"""A title row of the table, as both controllers read it; never a test."""
	if row.get("custom_is_title_row"):
		return True
	return cstr(row.get("value") or row.get("specification") or "").strip().lower() == "specification"


def is_grade_row(row):
	"""TASKS-422 item E: a row marked as a grade row (copied from its specification row when the rows are loaded)."""
	return bool(cint(row.get(GRADE_ROW_FIELD)))


def grade_status(row):
	"""Decisions 430 and 432, the judgement of a grade row, on the server: Accepted is Pass, Rejected is Fail, Held is
	Held (neither), no grade is Pending ("not tested", as a numeric row without a result). The row's limits, its
	specification text and anything typed in its result are not read. A word that is none of the three is refused
	(the framework refuses it too, as a value outside the field's options)."""
	grade = cstr(row.get(GRADE_FIELD)).strip()
	if not grade:
		return ROW_PENDING
	if grade not in GRADE_TO_ROW_STATUS:
		frappe.throw(
			_("Row {0}: {1} is not a grade. Choose one of: {2}.").format(
				row.get("parameter_name") or row.get("idx") or "", grade, ", ".join(_(g) for g in GRADES)
			),
			title=_("Grade"),
		)
	return GRADE_TO_ROW_STATUS[grade]


def held_rows(doc):
	"""The grade rows of the certificate that are Held, as the names the user knows them by (the parameter, else the
	row's place in the table)."""
	held = []
	for place, row in enumerate(doc.get(RESULT_TABLE) or [], 1):
		if _is_header_row(row) or not is_grade_row(row):
			continue
		if cstr(row.get(GRADE_FIELD)).strip() == GRADE_HELD:
			held.append(cstr(row.get("parameter_name")) or _("row {0}").format(row.get("idx") or place))
	return held


def refuse_limits_on_grade_rows(doc, method=None):
	"""TASKS-422 item E, `validate` doc_event of the specification: a row marked as a grade row has no numeric limits
	and no formula, and is no title row. Refused with the row named, rather than emptied here: the limits of a
	specification are not removed by a save. A specification without grade rows is not judged."""
	for place, row in enumerate(doc.get(SPECIFICATION_ROWS) or [], 1):
		if not cint(row.get(SPECIFICATION_GRADE_ROW_FIELD)):
			continue
		carries = []
		if cint(row.get("custom_is_title_row")):
			carries.append(_("it is a title row"))
		if cint(row.get("numeric")):
			carries.append(_("it is marked Numeric"))
		if flt(row.get("min_value")) or flt(row.get("max_value")):
			carries.append(_("it has a minimum or a maximum"))
		if cint(row.get("formula_based_criteria")) or cstr(row.get("acceptance_formula")).strip():
			carries.append(_("it has a formula"))
		if carries:
			frappe.throw(
				_(
					"Row {0} ({1}) is a grade row, and {2}. A grade row is judged by its grade only ({3}): remove these from the row, or unmark it."
				).format(
					row.get("idx") or place,
					row.get("specification") or "",
					", ".join(carries),
					" / ".join(_(g) for g in GRADES),
				),
				title=_("Grade row"),
			)


# TASKS-428 item F.1 (decisions 474 and 476): the type of a specification, a Custom Field of this app
# (`fixtures/custom_field.json` and `fixtures/custom_field_specification_type.json`). "Analysis" is the certificate of
# a lot or a sub-lot, which sets the lot's quality status; "Receipt" is the receipt inspection (AFRP-051) of one
# Container, which sets none (`amb_w_tds.receipt`). The readers live here, beside the rules that ask them; the
# published reader is `amb_w_tds.receipt.specification_type`.
SPECIFICATION_TYPE_FIELD = "custom_specification_type"
ANALYSIS_SPECIFICATION, RECEIPT_SPECIFICATION = "Analysis", "Receipt"


def specification_types(names):
	"""TASKS-428 item F.1: {name: "Analysis" or "Receipt"} for every specification name in `names` (one name, or a
	list; each name once; an empty name is not asked), in ONE read, without permissions. "Receipt" only when the
	specification's `custom_specification_type` is exactly "Receipt"; an empty or NULL type, a specification that
	does not exist and a site whose specifications have no such field (its fixture not arrived) give "Analysis",
	the type of every specification made before this field. Names are matched as the database compares them."""
	if isinstance(names, str):
		names = [names]
	asked = [name for name in dict.fromkeys(cstr(name) for name in names or []) if name]
	types = dict.fromkeys(asked, ANALYSIS_SPECIFICATION)
	if not asked or not frappe.get_meta(SPECIFICATION_DOCTYPE).has_field(SPECIFICATION_TYPE_FIELD):
		return types
	receipt = {
		folded(row.get("name"))
		for row in frappe.get_all(
			SPECIFICATION_DOCTYPE,
			filters={"name": ["in", asked]},
			fields=["name", SPECIFICATION_TYPE_FIELD],
		)
		if cstr(row.get(SPECIFICATION_TYPE_FIELD)) == RECEIPT_SPECIFICATION
	}
	for name in asked:
		if folded(name) in receipt:
			types[name] = RECEIPT_SPECIFICATION
	return types


def specification_type(name):
	"""TASKS-428 item F.1: "Receipt" or "Analysis" for one specification (`specification_types`)."""
	return specification_types([name]).get(cstr(name), ANALYSIS_SPECIFICATION)


def is_receipt_certificate(doc):
	"""TASKS-428 item F.2: the certificate's specification is of type Receipt (`amb_w_tds.receipt`). One read; a
	certificate without a specification is not one."""
	specification = doc.get("linked_tds")
	return bool(specification) and specification_type(specification) == RECEIPT_SPECIFICATION


# TASKS-425 item G.1 (decision 448): the grade mark of a certificate row is the specification's, checked on the
# server at Review (the save that takes the certificate into Validated) and at the final approval.
VALIDATED = "Validated"
SPECIFICATION_ROW_DOCTYPE = "Item Quality Inspection Parameter"
# How a certificate row finds its row of the specification: the certificate row's `parameter_name` is the
# specification row's `specification` (its parameter), as the forms copy it when the parameters are loaded.
CERTIFICATE_ROW_KEY = "parameter_name"
SPECIFICATION_ROW_KEY = "specification"


def specification_rows(specification):
	"""The rows of a specification, in their order, read from the database (every column the site has)."""
	if not specification:
		return []
	return frappe.get_all(
		SPECIFICATION_ROW_DOCTYPE,
		filters={
			"parent": specification,
			"parenttype": SPECIFICATION_DOCTYPE,
			"parentfield": SPECIFICATION_ROWS,
		},
		fields=["*"],
		order_by="idx asc",
	)


def _row_label(row, place):
	return cstr(row.get(CERTIFICATE_ROW_KEY)).strip() or _("row {0}").format(row.get("idx") or place)


def enters_review_or_approval(doc):
	"""This save is the Review (the certificate goes into Validated from another state, or is made in it) or the
	final approval (`becomes_approved`)."""
	if becomes_approved(doc):
		return True
	if cint(doc.docstatus) != 0 or state_of(doc) != VALIDATED:
		return False
	before = _before(doc)
	return not before or before.get(STATE_FIELD[doc.doctype]) != VALIDATED


def grade_mark_differences(doc):
	"""-> (numeric, differing, missing): the certificate's test rows (title rows are no tests) that are marked as
	grade rows and are Numeric; the rows whose grade mark is not the mark of the same row of the certificate's
	specification, each as (label, what differs); and the names of the specification's grade rows that the
	certificate does not carry as marked rows.

	The same row: the certificate row's `parameter_name` equals the specification row's `specification` (its
	parameter; title rows of the specification are not counted). When a parameter stands more than once, the first
	certificate row of that name goes with the first such row of the specification, the second with the second.
	A certificate row with no row of that name in the specification (typed by hand, or more of a name than the
	specification has) has no mark to equal: marked as a grade row it differs; unmarked it is not judged.

	Review of item G.1: every grade row of the specification must be on the certificate, marked. A name that stands
	N times as a grade row in the specification must stand N times as a marked test row on the certificate; else
	the name is missing (once for each one that lacks). So a grade row renamed, left without a name, deleted or
	turned into a title row on the certificate does not pass. A row of that name that is on the certificate
	unmarked is already told as a differing row and is not told again as missing. A row of the specification that
	is NOT a grade row and that the certificate does not carry is not judged: a certificate may omit it."""
	marks = {}
	for row in specification_rows(doc.get("linked_tds")):
		if cint(row.get("custom_is_title_row")) or cint(row.get("is_title")):
			continue
		key = cstr(row.get(SPECIFICATION_ROW_KEY)).strip()
		if key:
			marks.setdefault(key, []).append(cint(row.get(SPECIFICATION_GRADE_ROW_FIELD)))
	numeric, differing, met, marked_here, told_unmarked = [], [], {}, {}, {}
	for place, row in enumerate(doc.get(RESULT_TABLE) or [], 1):
		if _is_header_row(row):
			continue
		marked = is_grade_row(row)
		label = _row_label(row, place)
		if marked and cint(row.get("numeric")):
			numeric.append(label)
		key = cstr(row.get(CERTIFICATE_ROW_KEY)).strip()
		nth = met.get(key, 0)
		met[key] = nth + 1
		if marked:
			marked_here[key] = marked_here.get(key, 0) + 1
		of_specification = marks.get(key, [])[nth : nth + 1] if key else []
		if not of_specification:
			if marked:
				differing.append((label, _("a grade row here; the specification has no such row")))
		elif bool(of_specification[0]) != marked:
			if not marked:
				told_unmarked[key] = told_unmarked.get(key, 0) + 1
			differing.append(
				(
					label,
					_("a grade row here, not in the specification")
					if marked
					else _("a grade row in the specification, not here"),
				)
			)
	missing = []
	for key, of_specification in marks.items():
		lacking = (
			sum(1 for mark in of_specification if mark) - marked_here.get(key, 0) - told_unmarked.get(key, 0)
		)
		missing.extend([key] * max(lacking, 0))
	return numeric, differing, missing


def refuse_grade_marks_that_differ(doc):
	"""TASKS-425 item G.1 (decision 448), both certificates, at Review and at the final approval
	(`enters_review_or_approval`): refused, with the rows named, when a Numeric row is marked as a grade row, and
	when a row's grade mark is not the mark of the same row in the certificate's specification, and when a grade
	row of the specification is not on the certificate as a marked row (`grade_mark_differences`). The mark is copied by the form when the parameters are loaded; a mark changed on a
	row afterwards (it decides whether the row is judged by its grade or by its result) does not pass. Other saves
	are not judged: a Draft can be saved while it is being corrected."""
	if not enters_review_or_approval(doc):
		return
	numeric, differing, missing = grade_mark_differences(doc)
	if numeric:
		frappe.throw(
			_(
				"{0} {1}: these rows are marked as grade rows and are Numeric: {2}. A grade row is judged by its grade only, a Numeric row by its result. Nothing was saved. Load the parameters from the specification again, or correct these rows."
			).format(_(doc.doctype), doc.name or "", ", ".join(numeric)),
			title=_("Grade row"),
		)
	told = [_("{0} ({1})").format(label, what) for label, what in differing]
	if missing:
		told.append(
			_("a grade row of the specification is not on the certificate: {0}").format(", ".join(missing))
		)
	if told:
		frappe.throw(
			_(
				"{0} {1}: the grade mark of these rows is not the one of specification {2}: {3}. Nothing was saved. Load the parameters from the specification again, or correct the specification."
			).format(
				_(doc.doctype),
				doc.name or "",
				doc.get("linked_tds") or _("(none linked)"),
				"; ".join(told),
			),
			title=_("Grade row"),
		)


def refuse_receipt_rows(doc):
	"""TASKS-428 item F.2: at the Review and at the final approval (`enters_review_or_approval`), a Receipt
	certificate carries grade rows only (`amb_w_tds.receipt.refuse_rows_that_are_not_grade_rows`)."""
	if not enters_review_or_approval(doc) or not is_receipt_certificate(doc):
		return
	from amb_w_tds import receipt

	receipt.refuse_rows_that_are_not_grade_rows(doc)


def refusal(doc, reason):
	"""The whole sentence of an approval that is refused for `reason` (what `_refuse` throws)."""
	return _("{0} {1} cannot be approved: {2}").format(_(doc.doctype), doc.name or "", reason)


def _refuse(doc, reason):
	frappe.throw(refusal(doc, reason), title=_("Approval refused"))


def no_filler_reason(doc):
	"""TASKS-438 item E.2 (decision 525): the reason the approval is refused when no filler is recorded on the
	certificate (`filled_by` empty), else None. Read by the approval (`refuse_unless_approvable`) and by its preview
	(`approval_refused_for`): one text."""
	if doc.get("filled_by"):
		return None
	return _(
		"it is not recorded who entered its results (it was filled before this was recorded), so the approver cannot be told apart from that person. A person other than the approver must re-enter or confirm a result: the save in which a result changes records who made it (a save that changes nothing records no one), and that person cannot approve it. Then another person approves."
	)


def approval_refused_for(doc):
	"""TASKS-438 item E.2 (decision 525), for the preview of the final approval (`api.release_preview.approval`):
	the server's own sentence when the approval of the STORED certificate would be refused, whoever approves,
	because no filler is recorded on it (`no_filler_reason`) or because no stock Batch is linked to its lot record
	or below it (`lot_batches_or_reason`), in the order the approval asks them; else None. The other refusals of
	`refuse_unless_approvable` are not judged here (they depend on who approves, or are shown by the preview in
	their own way: a Held row)."""
	reason = receipt_result_reason(doc) or no_filler_reason(doc) or lot_batches_or_reason(doc)[1]
	return refusal(doc, reason) if reason else None


def receipt_result_reason(doc):
	"""TASKS-428 item F.2 (point 4 of the design brief): the reason a Receipt certificate's approval is refused for its
	result (only Pass or Fail are approved: `amb_w_tds.receipt.result_reason`), else None. Not asked while a row is
	Held: that refusal comes first and is shown by the preview in its own way."""
	if held_rows(doc) or not is_receipt_certificate(doc):
		return None
	from amb_w_tds import receipt

	return receipt.result_reason(doc)


def refuse_unless_approvable(doc):
	""" "May this be approved" (TASKS-384 B1). Run when the state becomes Approved, after the result was derived from
	the rows and `filled_by` was set for this save. No role and no user is exempt."""
	if not doc.get("linked_tds"):
		_refuse(doc, _("no specification is linked."))
	if not [row for row in (doc.get(RESULT_TABLE) or []) if not _is_header_row(row)]:
		_refuse(doc, _("it has no test rows."))
	# TASKS-422 item E (decision 432): a Held row blocks the final approval only; Review and Approve (Quality) pass.
	held = held_rows(doc)
	if held:
		_refuse(
			doc,
			_(
				"these rows are graded {0}: {1}. A row that is {0} is neither accepted nor rejected, so the lot stays Pending. Grade them {2} or {3}, then approve."
			).format(_(GRADE_HELD), ", ".join(held), _(GRADE_ACCEPTED), _(GRADE_REJECTED)),
		)
	if doc.get("overall_result") not in RESULT_TO_LOT_STATUS:
		_refuse(
			doc,
			_("its result is {0}; only Pass, Fail or Partial can be approved.").format(
				doc.get("overall_result") or _("empty")
			),
		)
	# TASKS-428 item F.2: a Receipt certificate only with Pass or Fail
	receipt_reason = receipt_result_reason(doc)
	if receipt_reason:
		_refuse(doc, receipt_reason)
	unrecorded = no_filler_reason(doc)
	if unrecorded:
		_refuse(doc, unrecorded)
	if doc.get("filled_by") == frappe.session.user:
		_refuse(
			doc,
			_(
				"you entered or changed its results last (or its customers list, lot, product or specification); another person must approve it."
			),
		)
	# TASKS-390 (decision 337), TASKS-391 (decision 340): not only the last filler; everyone who ever filled it.
	# Review of TASKS-427, finding 2: read here as the share reads it (`is_filler_of`), so that what refuses the
	# share to a filler refuses the approval to that filler as well. TASKS-433 item C.8 (decision 498): the rows
	# judged are the STORED ones plus the server's own addition in this save (`set_filled_by` ran before this);
	# what the caller sent in the table was replaced. Per person: no role held now or then is read.
	if is_filler_of(doc, frappe.session.user):
		_refuse(
			doc,
			_(
				"you changed its results, customers list, lot, product or specification; a person who changed none of them must approve it."
			),
		)
	if doc.doctype in SIGNED_CERTIFICATES:
		if not doc.get(SIGNATURE_FIELD):
			_refuse(doc, _("it is not signed. Sign it, save, then approve."))
		if doc.get(SIGNER_FIELD) != frappe.session.user:
			_refuse(
				doc,
				_(
					"its signature was not drawn by you. Sign it yourself as approver: draw your signature, save, then approve. A signature drawn before the signer was recorded, or copied into a new certificate, has no recorded signer and must be drawn again by the approver."
				),
			)
		if not [row for row in (doc.get(CUSTOMERS_TABLE) or []) if row.get("customer")]:
			_refuse(doc, _("its customers list is empty."))
	batches = approvable_lot_batches(doc)
	rejected = rejected_inspections(batches)
	if rejected:
		_refuse(
			doc,
			_("lot {0} has a submitted Quality Inspection that is Rejected: {1}.").format(
				doc.get("batch_reference"), ", ".join(rejected)
			),
		)
	open_ncs = open_non_conformances(batches)
	if open_ncs:
		_refuse(
			doc,
			_("lot {0} has a Non Conformance that is not closed: {1}.").format(
				doc.get("batch_reference"), ", ".join(open_ncs)
			),
		)


def set_approval(doc):
	"""`approved_by` and `approval_date` belong to the server. At approval: the session user and today. When an
	Approved certificate goes back (Reject): emptied, the certificate is no longer approved. On any other save of
	a stored certificate: the stored values, whatever the caller sent. On a new certificate that is not becoming
	Approved: empty, whatever the caller sent. A copy and an amendment are new certificates, and the form's Amend
	copies every field, the ones marked "no copy" included, so they are emptied here and not by the field mark."""
	before = _before(doc)
	if becomes_approved(doc):
		refuse_unless_approvable(doc)
		doc.approved_by = frappe.session.user
		doc.approval_date = nowdate()
	elif leaves_approved(doc):
		doc.approved_by = None
		doc.approval_date = None
	elif before:
		doc.approved_by = before.get("approved_by")
		doc.approval_date = before.get("approval_date")
	else:
		doc.approved_by = None
		doc.approval_date = None


def follow_lot(doc):
	"""TASKS-384 B2. The certificate's Work Order is the lot's: written here from the lot's `work_order_ref` on
	every save of a certificate that names a lot whose record names a Work Order (one read of the lot).

	TASKS-425 item G.2: when the certificate's lot CHANGES in this save (another lot, a lot where there was none, a
	new certificate that names a lot, or the lot taken away), the Work Order is the new lot's, and it is EMPTIED when
	the new lot names none (or there is no lot any more). Before, a lot without a Work Order left the field as it
	was, so a certificate whose lot was corrected to one without a Work Order kept the Work Order of the lot it had
	named first. A save that does not change the lot still leaves the field as it is when the lot names no Work
	Order (a stored value is not emptied by a save that does not touch the lot).

	The lot's item and the certificate's product may differ inside one template (TASKS-422, decision 431: a lot of
	another template is refused before this runs, `refuse_lot_of_another_product`), so a difference that is left
	is SHOWN, not refused: once, in the save that sets or changes the lot or the product.

	Not in the share: there the stored Work Order stays (TASKS-387, decision 322). Nor in the save that takes an
	Approved certificate back (TASKS-388, decision 332: it changes only the state); the next save in Draft follows the
	lot."""
	if is_share(doc) or leaves_approved(doc):
		return  # the share and the Reject keep the stored Work Order (decisions 322, 332)
	lot = doc.get("batch_reference")
	before = _before(doc)
	lot_changed = cstr(before.get("batch_reference")) != cstr(lot) if before else bool(lot)
	if not lot:
		if lot_changed:
			doc.work_order = None  # G.2: the lot was taken away; the Work Order was the lot's
		return
	row = frappe.db.get_value(LOT_DOCTYPE, lot, [LOT_WORK_ORDER_FIELD, LOT_ITEM_FIELD], as_dict=True)
	if not row:
		return
	if row.get(LOT_WORK_ORDER_FIELD):
		doc.work_order = row.get(LOT_WORK_ORDER_FIELD)
	elif lot_changed:
		doc.work_order = None  # G.2: the new lot names no Work Order
	before = _before(doc)
	touched = not before or any(before.get(f) != doc.get(f) for f in ("batch_reference", "product_item"))
	lot_item, product = row.get(LOT_ITEM_FIELD), doc.get("product_item")
	if touched and lot_item and product and lot_item != product:
		frappe.msgprint(
			_(
				"Lot {0} is of item {1}; this certificate is for product {2}. The product was not changed."
			).format(lot, lot_item, product),
			title=_("Lot and product differ"),
			indicator="orange",
			alert=True,
		)


def refuse_wrong_type(doc):
	"""TASKS-384 B2, decisions 317 and 320: the product decides the type of its certificate, through the Item's own
	"Allow Sales" check (see `amb_w_tds.api.certificate.certificate_type_for_item`). Judged when the certificate is
	made and when its product changes; a stored certificate whose product stays is not judged again, so its workflow
	is not stopped by a later change of the check on the Item. A product that is not an Item is not judged here."""
	before = _before(doc)
	product = doc.get("product_item")
	if not product or (before and before.get("product_item") == product):
		return
	if is_receipt_certificate(doc):
		# TASKS-428 item F.2 (point 4): a Receipt certificate is a COA AMB2 whatever "Allow Sales" says; on a COA AMB it
		# is refused by `refuse_lot_level`
		return
	from amb_w_tds.api.certificate import ALLOW_SALES_LABEL, CUSTOMER_CERTIFICATE, certificate_type_for_item

	expected = certificate_type_for_item(product)
	if expected and expected != doc.doctype:
		frappe.throw(
			_(
				'Product {0} takes a {1}, not a {2}: the "{3}" check on Item {0} is {4}. Make its certificate as {1}, or, if the check is wrong, correct it on the Item first.'
			).format(
				product,
				_(expected),
				_(doc.doctype),
				_(ALLOW_SALES_LABEL),
				_("on") if expected == CUSTOMER_CERTIFICATE else _("off"),
			),
			title=_("Wrong certificate type"),
		)


def lot_level(value):
	"""The level of a lot record as text; an empty level is level 1 (as amb_w_spc reads it)."""
	return cstr(value).strip() or CERTIFICATE_LEVELS[0]


def lot_level_refusal(lot, level):
	return _(
		"Lot record {0} is a level {1} record. A certificate is made for a lot (level 1) or a sub-lot (level 2); the records below them follow their sub-lot. Choose the lot or the sub-lot."
	).format(lot, level)


# TASKS-428 item F.2: the level rule is judged when one of these changes (and at the final approval)
LEVEL_JUDGED_FIELDS = ("batch_reference", "linked_tds")


def refuse_lot_level(doc):
	"""TASKS-384 B3/B4 (decision 319): a certificate names a lot or a sub-lot, never a record below them. Judged in
	the save that sets or changes the lot, so the wrong record is refused when it is chosen and not only when the
	certificate is approved. On a site whose lot records have no level field nothing is read and nothing is
	refused.

	TASKS-428 item F.2 (decisions 474, 476, 532): by the type of the certificate's specification. A Receipt
	specification makes a COA AMB2 for ONE Container (level 3) and nothing else (`amb_w_tds.receipt.refuse_receipt_record`:
	a COA AMB on it is refused, so is a lot or a sub-lot, and the final approval of one that names no Container); an
	Analysis specification keeps the lot and the sub-lot (levels 1 and 2), so an Analysis certificate on a Container
	is refused. Judged in the save that sets or changes the lot OR the specification, and again at the final
	approval (a certificate stored before this rule meets it there)."""
	lot = doc.get("batch_reference")
	before = _before(doc)
	if (
		before
		and not becomes_approved(doc)
		and all(cstr(before.get(f)) == cstr(doc.get(f)) for f in LEVEL_JUDGED_FIELDS)
	):
		return
	if is_receipt_certificate(doc):
		from amb_w_tds import receipt

		receipt.refuse_receipt_record(doc)
		return
	if not lot:
		return
	if not frappe.get_meta(LOT_DOCTYPE).has_field(LOT_LEVEL_FIELD):
		return
	level = lot_level(frappe.db.get_value(LOT_DOCTYPE, lot, LOT_LEVEL_FIELD))
	if level not in CERTIFICATE_LEVELS:
		frappe.throw(lot_level_refusal(lot, level), title=_("Lot level"))


def lot_items(lot):
	"""TASKS-422 item C (decision 431): the item or items a lot record names, or None when the record cannot be
	read; [] when it names none.

	A lot record carries its item in two fields, and this rule reads BOTH (TASKS-422 review, finding 2):
	`item_to_manufacture`, the production item of the lot's Work Order, fetched again by the framework on every
	save of the record (`fetch_from: work_order_ref.production_item`), which the lot picker shows; and
	`current_item_code`, which the lot app reads FIRST for its own history rows and codes
	(`current_item_code or item_to_manufacture`) and which a sub-lot takes from its parent. Neither is preferred
	here: each one that is filled is returned, the current item first, and the rule refuses a record whose two
	items are not of one template instead of choosing between them. `current_item_code` is read only on a site
	whose lot records have that field. The record's `item_code` is NOT read: it is fetched from the record's
	specification (`tds_link.item_code`), so it is the specification's item, empty on a record without one."""
	fields = [LOT_ITEM_FIELD]
	if frappe.get_meta(LOT_DOCTYPE).has_field(LOT_CURRENT_ITEM_FIELD):
		fields.append(LOT_CURRENT_ITEM_FIELD)
	row = frappe.db.get_value(LOT_DOCTYPE, lot, fields, as_dict=True)
	if not row:
		return None
	found = []
	for fieldname in (LOT_CURRENT_ITEM_FIELD, LOT_ITEM_FIELD):
		item = cstr(row.get(fieldname)).strip()
		if item and item not in found:
			found.append(item)
	return found


def item_family(item):
	"""The template an Item belongs to: its `variant_of`, else the Item itself (a template, or an Item without
	variants, is its own family; so is a code that is no Item)."""
	return cstr(frappe.db.get_value("Item", item, ITEM_TEMPLATE_FIELD)).strip() or item


def same_product(lot_item_code, product):
	"""Decision 431: the lot's item is the certificate's product, or both belong to the same template (one is the
	other's template, or both are variants of one template)."""
	if lot_item_code == product:
		return True
	return item_family(lot_item_code) == item_family(product)


def refuse_lot_of_another_product(doc):
	"""TASKS-422 item C (decision 431), both certificates: a certificate names a lot only when the lot's item
	(`lot_items`) is the certificate's product or of the same template (`same_product`). Otherwise the save is
	refused, with the lot, its item and the product named.

	Judged on EVERY save of a certificate that names a lot, not only when the lot or the product changes: each
	workflow step is a save (Review, Approve (Quality), the final approval, the share), so a certificate stored
	before this rule cannot go on, or be approved, on a lot of another product. One save is not judged: the one
	that takes a stored certificate back to Draft from another state (Reject, Return for correction, Reopen). It
	is the way to withdraw a release or to reach the state in which the lot or the product can be corrected, and
	in Pending Supervisor and Approved neither can be changed.

	A lot record that names no item is REFUSED (the safer of the two): allowed, any product could be certified on
	it and its approval would release the lot, which is the defect this rule closes; refused, such a record gets no
	certificate until its item is there. A record that names TWO items of different templates is refused too, by
	name of both fields: which of them is the lot's item is not guessed. A record that cannot be read is not judged here: the
	controller's `validate_batch_reference`, which runs before, refuses a lot that does not exist."""
	lot, product = doc.get("batch_reference"), cstr(doc.get("product_item")).strip()
	if not lot or not product:
		return
	before = _before(doc)
	if before and state_of(doc) == DRAFT and before.get(STATE_FIELD[doc.doctype]) != DRAFT:
		return
	items = lot_items(lot)
	if items is None:
		return
	if len(items) == 2 and not same_product(items[0], items[1]):
		# review finding 2: the record names two items of different templates; it is not guessed which is its item
		frappe.throw(
			_(
				"{0} {1}: lot {2} names two items that are not of one template: Current Item Code {3} and Item to Manufacture {4}. It cannot be told whether it is a lot of product {5}. Nothing was saved. Correct the lot record first, or choose another lot."
			).format(_(doc.doctype), doc.name or "", lot, items[0], items[1], product),
			title=_("Lot with two items"),
		)
	item = items[0] if items else ""
	if not item:
		frappe.throw(
			_(
				"{0} {1}: lot {2} names no item (its Current Item Code and its Item to Manufacture are both empty), so it cannot be told whether it is a lot of product {3}. Nothing was saved. Complete the lot record first, or choose another lot."
			).format(_(doc.doctype), doc.name or "", lot, product),
			title=_("Lot without item"),
		)
	if not same_product(item, product):
		frappe.throw(
			_(
				"{0} {1}: lot {2} is of item {3}; this certificate is for product {4}, which is neither that item nor of the same template. Nothing was saved. Choose a lot of this product, or make the certificate for the lot's item."
			).format(_(doc.doctype), doc.name or "", lot, item, product),
			title=_("Lot of another product"),
		)


def customers_for(specification, item):
	"""The customers of a product: the rows of the specification's customers table, else the Item's."""
	for (doctype, table), name in ((SPECIFICATION_CUSTOMERS, specification), (ITEM_CUSTOMERS, item)):
		if not name or not frappe.db.exists(doctype, name):
			continue
		rows = [row for row in (frappe.get_doc(doctype, name).get(table) or []) if row.get("customer")]
		if rows:
			return [{field: row.get(field) for field in CUSTOMER_ROW_FIELDS} for row in rows]
	return []


def fill_customers(doc):
	"""TASKS-384 B2, decision 312: the customers list is filled when the certificate is created, on the server.
	Called by `before_insert` of a certificate that has the table (COA AMB), after the specification was read. A
	list that already has rows is left as it is."""
	if not doc.meta.has_field(CUSTOMERS_TABLE) or doc.get(CUSTOMERS_TABLE):
		return
	for row in customers_for(doc.get("linked_tds"), doc.get("product_item") or doc.get("item_code")):
		doc.append(CUSTOMERS_TABLE, row)


def note_lot_move(doc):
	"""TASKS-384 B3, decided in `validate` from the state before the save and the state now: does this save release
	the lot (the state becomes Approved) or take the release back (an Approved certificate goes back, the
	workflow's Reject)? The answer is kept on the document for `on_update`, which runs after the certificate is
	written, in the same transaction. A release speaks of the lot the certificate names now; a withdrawal of the
	lot it named when it was approved."""
	doc._lot_move = None
	if becomes_approved(doc):
		doc._lot_move = ("approved", doc.get("batch_reference"))
	elif leaves_approved(doc):
		doc._lot_move = ("withdrawn", _before(doc).get("batch_reference"))


# TASKS-425 item D (decisions 442 and 446): a release is taken away from a lot only with a reason.
#
# WHICH saves take a release away: the save that takes an Approved certificate to another state at docstatus 0
# (`leaves_approved`: the workflow's Reject of both certificates, and any plain save that sends another state), and
# the cancel of a COA AMB (`withdraw_on_cancel`: the workflow's Cancel from Certificate Shared, and a plain cancel).
#
# HOW the reason reaches the server: it is no field of the certificate. The save that leaves Approved may change
# nothing but the state (decision 332), a cancel carries no document from the caller, and the workflow's own
# endpoint reloads the certificate from the database and takes nothing else. The reason is given for ONE certificate
# for the length of ONE call, by `withdrawal_reason_given` (used by the whitelisted
# `amb_w_tds.api.release_preview.withdraw`, which the two forms call, and by any server code that withdraws). It is
# held in a context variable of this module, which lives only inside that block, in the thread that runs it: no
# request parameter, no document field and no site-wide setting can stand in for it. Every other way to the same
# save carries none and is refused: the workflow's endpoint called directly, a plain save, a plain cancel, a bulk
# action.
#
# WHERE it is kept: on the certificate as an Info Comment in its timeline (who, when, the action's effect and the
# reason), written in the same transaction; and in the history row of each lot record the withdrawal writes, by
# the lot app (`certificate_withdrawn(..., reason=...)`).
_WITHDRAWAL_REASONS = contextvars.ContextVar("certificate_withdrawal_reasons", default=None)
# One line, at most this long: it is written into a history row of each lot record that changes.
WITHDRAWAL_REASON_MAX = 500
WITHDRAW_ENDPOINT = "amb_w_tds.api.release_preview.withdraw"
REASON_NOT_IN_LOT_HISTORY = "the reason is kept on the certificate; it was not written into the lot's history: the lot app on this site is older than this version and does not take it"


def clean_reason(reason):
	"""A reason as it is kept: one line, the white space inside it collapsed, none around it. Empty when there is none."""
	return " ".join(cstr(reason).split())


@contextmanager
def withdrawal_reason_given(doctype, name, reason):
	"""For the length of the block, the withdrawal of certificate `name` has this reason (see above). The reason is
	taken away again when the block ends, whatever happened in it."""
	given = dict(_WITHDRAWAL_REASONS.get() or {})
	given[(doctype, name)] = clean_reason(reason)
	token = _WITHDRAWAL_REASONS.set(given)
	try:
		yield
	finally:
		_WITHDRAWAL_REASONS.reset(token)


def withdrawal_reason(doc):
	"""The reason given for the withdrawal of this certificate in this call, cleaned; "" when none was given."""
	return clean_reason((_WITHDRAWAL_REASONS.get() or {}).get((doc.doctype, doc.name)))


# TASKS-438 item E.5 (decision 528): the texts of a withdrawal say what really happens to the lot record. "It takes the
# release away" is said only when THIS certificate released that record, as the lot app recorded it on the record
# (amb_w_spc `lot_quality`: the record's `released_by_doctype` / `released_by` name this certificate, its
# `certificate_status` is Passed, and its `status_source` is "Own certificate", or "Hold action" when a hand hold
# lies over that release: the hold keeps those fields). When the record's status comes from this certificate but is
# no release (Failed, or Hold by a Partial result), the text names that status. When the record does not name this
# certificate (the certificates shared before the release was recorded, TASKS-437 shapes (b) and (f)), the record's
# status does not change and the text says so. On a site whose lot records lack those fields nothing was recorded:
# the certificate released nothing there.
LOT_RELEASE_FIELDS = ("status_source", "released_by_doctype", "released_by", "certificate_status")
OWN_CERTIFICATE, HOLD_ACTION, RELEASED_STATUS = "Own certificate", "Hold action", "Passed"
RELEASED, DECIDED = "released", "decided"


def what_it_gave(doc, lot):
	"""-> (RELEASED, status) when this certificate released lot record `lot` (above); (DECIDED, status) when the
	record's status comes from this certificate and is no release; (None, None) otherwise. Reads the record as it is
	stored now (before the withdrawal writes it). Writes nothing. TASKS-428 item F.2: a Receipt certificate gave no
	lot record anything, so nothing is read: (None, None)."""
	if lot and is_receipt_certificate(doc):
		return None, None
	if not lot or not all(frappe.get_meta(LOT_DOCTYPE).has_field(f) for f in LOT_RELEASE_FIELDS):
		return None, None
	record = frappe.db.get_value(LOT_DOCTYPE, lot, list(LOT_RELEASE_FIELDS), as_dict=True)
	if not record or (record.get("released_by_doctype"), record.get("released_by")) != (
		doc.doctype,
		doc.name,
	):
		return None, None
	status = record.get("certificate_status")
	if status == RELEASED_STATUS and record.get("status_source") in (OWN_CERTIFICATE, HOLD_ACTION):
		return RELEASED, status
	return DECIDED, status


def withdrawal_effect(doc, lot, done=False, gave=None):
	"""What the withdrawal of this certificate does to its lot record, as a sentence part: before the action (the
	refusal without a reason, the form's dialog), or, with `done`, as it was done (the Comment that keeps the reason;
	written before the lot app writes, so the record is read as the withdrawal found it). `gave`: what
	`what_it_gave` answered, when the caller has read it already (`keep_withdrawal_reason`); else it is read here."""
	if not lot:
		if done:
			return _(
				"the approval was withdrawn; the certificate names no lot record, so no lot record changed"
			)
		return _(
			"it withdraws the approval of a certificate that names no lot record (no lot record changes)"
		)
	if is_receipt_certificate(doc):
		# TASKS-428 item F.2: no lot record's status changes; the sentence speaks of the Container's receipt state
		from amb_w_tds import receipt

		return receipt.withdrawal_effect(doc, lot, done=done)
	gave, status = gave if gave is not None else what_it_gave(doc, lot)
	if gave == RELEASED:
		if done:
			return _("the release was taken away from lot record {0}").format(lot)
		return _("it takes the release away from lot record {0}").format(lot)
	if gave == DECIDED:
		if done:
			return _(
				"this certificate had not released lot record {0}; the status {1} the record had from this certificate was taken away"
			).format(lot, _(status or "Pending"))
		return _(
			"this certificate did not release lot record {0}; it takes away the status {1} the record has from this certificate"
		).format(lot, _(status or "Pending"))
	if done:
		return _("this certificate had not released lot record {0}; the lot's status did not change").format(
			lot
		)
	return _("this certificate did not release lot record {0}; the lot's status does not change").format(lot)


def refuse_withdrawal_without_reason(doc, lot):
	"""Decision 446: the save (or cancel) that takes a release away is refused without a reason, for every role and
	on every path; also when the certificate names no lot (`lot` empty: no lot record changes, and the message says
	so). A reason longer than `WITHDRAWAL_REASON_MAX` is refused too, rather than cut. -> the reason. The message
	says what the withdrawal does to the lot record (`withdrawal_effect`, TASKS-438 item E.5)."""
	reason = withdrawal_reason(doc)
	if not reason:
		frappe.throw(
			_(
				"{0} {1}: this action needs a reason, and none was given: {2}. Nothing was changed. Use the action on the certificate's form, which asks for the reason; from code or the API call {3} with a reason."
			).format(_(doc.doctype), doc.name or "", withdrawal_effect(doc, lot), WITHDRAW_ENDPOINT),
			title=_("Reason required"),
		)
	if len(reason) > WITHDRAWAL_REASON_MAX:
		frappe.throw(
			_(
				"{0} {1}: the reason has {2} characters; at most {3} fit. Nothing was changed. Shorten the reason."
			).format(_(doc.doctype), doc.name or "", len(reason), WITHDRAWAL_REASON_MAX),
			title=_("Reason too long"),
		)
	return reason


def refuse_leaving_approved_without_reason(doc):
	"""`before_validate` of both certificates (it runs for every save, also when `validate` is skipped): the save
	that takes an Approved certificate back needs a reason. The lot is the one the certificate named when it was
	approved (the stored one), as in `note_lot_move`."""
	if leaves_approved(doc):
		refuse_withdrawal_without_reason(doc, _before(doc).get("batch_reference"))


def keep_withdrawal_reason(doc, reason, lot):
	"""The reason, kept on the certificate: an Info Comment in its timeline, in the transaction of the withdrawal,
	with what the withdrawal did to the lot record (`withdrawal_effect`, TASKS-438 item E.5).

	Review of TASKS-438, finding 1: what the record said of this certificate before the lot app writes it
	(`what_it_gave`, read ONCE here) is also kept on the document as `_withdrawal_gave` = (lot, gave, status), for
	the withdrawal's Raven post (`certificate_posts.facts_of`), which runs after the lot app wrote the record and so
	cannot read it any more. The Comment and the post say the same thing from the same read."""
	gave = what_it_gave(doc, lot)
	doc._withdrawal_gave = (lot, *gave)
	effect = withdrawal_effect(doc, lot, done=True, gave=gave)
	doc.add_comment(
		"Info",
		_("{0} {1}: {2}. Reason: {3}").format(
			_(doc.doctype), doc.name, effect, frappe.utils.escape_html(reason)
		),
	)


def _find_spc(function):
	"""The lookup of `_spc`, without refusing: -> (the function, None, None) when the installed amb_w_spc provides
	it, else (None, the message that says why, `absent`). `absent` is True when the app is not installed, when its
	module `lot_quality` (or a package above it) does not exist (ModuleNotFoundError naming it), or when the module
	has no such function (AttributeError of the lookup); False for any other ImportError, which is raised while
	amb_w_spc's own module is imported (its code, not its absence)."""
	path = f"{SPC_LOT_QUALITY}.{function}"
	if SPC_APP not in frappe.get_installed_apps():
		return (
			None,
			_(
				"The lot's quality status is written by the app {0}, which is not installed on this site ({1}). Nothing was saved."
			).format(SPC_APP, path),
			True,
		)
	try:
		return frappe.get_attr(path), None, None
	except (ImportError, AttributeError) as e:
		parts = SPC_LOT_QUALITY.split(".")
		absent = isinstance(e, AttributeError) or (
			isinstance(e, ModuleNotFoundError)
			and getattr(e, "name", None) in {".".join(parts[: i + 1]) for i in range(len(parts))}
		)
		return (
			None,
			_(
				"The lot's quality status cannot be written: {0} is not available in the installed {1} ({2}). Nothing was saved."
			).format(path, SPC_APP, e),
			absent,
		)


def _spc(function):
	"""A function of amb_w_spc's lot_quality module, found at the moment of the call. Without that app, or with a
	version of it that lacks the function, the lot cannot be written: the approval (or the Reject, or the Cancel)
	fails here with a message that says so. Only the LOOKUP is guarded; the call itself is never wrapped."""
	found, why, _absent = _find_spc(function)
	if found is None:
		frappe.throw(why, title=_("Lot not written"))
	return found


SPC_TOO_OLD = (
	"the lot app on this site is older than this version: install amb_w_spc's matching version first"
)


def _takes(function, keyword):
	"""True when `function` accepts the keyword argument `keyword`: a parameter of that name (not positional-only),
	or a `**kwargs`. A signature that cannot be read (`inspect.signature` raises) does not show it: False."""
	try:
		parameters = inspect.signature(function).parameters.values()
	except (TypeError, ValueError):
		return False
	return any(
		p.kind == p.VAR_KEYWORD or (p.name == keyword and p.kind != p.POSITIONAL_ONLY) for p in parameters
	)


def _refuse_old_spc(function, keyword):
	"""TASKS-390 review, finding 2: an amb_w_spc older than TASKS-390 has `certificate_approved` without `others`; the
	call would fail with a raw TypeError. Refused here, before the call, with a message that says what to do."""
	if not _takes(function, keyword):
		frappe.throw(
			_("{0} ({1}.{2} takes no `{3}`). Nothing was saved.").format(
				_(SPC_TOO_OLD), SPC_LOT_QUALITY, getattr(function, "__name__", function), keyword
			),
			title=_("Lot not written"),
		)


def _approved_by_another(row):
	approver, filler = cstr(row.get("approved_by")).strip(), cstr(row.get("filled_by")).strip()
	return bool(approver and filler and approver != filler)


def standing_certificates(lot, doctype, name):
	"""TASKS-390 (decision 338): EVERY other certificate of the same lot record that still stands (the definition of
	`standing_certificate` below, unchanged), the one approved last first (then saved last). Returned as a list of
	{"doctype", "name", "result"}, empty when none stands. Passed to amb_w_spc as `others` at an approval and as
	`standing` at a withdrawal, where the record takes the worst of them. TASKS-428 item F.2: a Receipt certificate is
	never one of them."""
	found = []
	for certificate_doctype, field in STATE_FIELD.items():
		standing_states = [(APPROVED, 0)]
		if certificate_doctype in SHARED_STATE:
			standing_states.append((SHARED_STATE[certificate_doctype], 1))
		for state, docstatus in standing_states:
			filters = {"batch_reference": lot, field: state, "docstatus": docstatus}
			if certificate_doctype == doctype:
				filters["name"] = ["!=", name]
			for row in frappe.get_all(
				certificate_doctype,
				filters=filters,
				fields=[
					"name",
					"overall_result",
					"approval_date",
					"modified",
					"approved_by",
					"filled_by",
					"linked_tds",
				],
			):
				if row.get("overall_result") in RESULT_TO_LOT_STATUS and _approved_by_another(row):
					found.append(
						(cstr(row.get("approval_date")), cstr(row.get("modified")), certificate_doctype, row)
					)
	# TASKS-428 item F.2: a Receipt certificate (its specification of type Receipt) is never in force for a lot
	# record: it sets no status. Left out for the lot app's `others` and `standing`, for the release preview and
	# for the warehouse app's shipping check (decision 395). One read of the specifications' types, none when
	# nothing was found.
	types = specification_types([row.get("linked_tds") for *_rest, row in found])
	found = [f for f in found if types.get(cstr(f[3].get("linked_tds"))) != RECEIPT_SPECIFICATION]
	found.sort(key=lambda f: f[:3], reverse=True)
	return [
		{"doctype": certificate_doctype, "name": row.get("name"), "result": row.get("overall_result")}
		for _approved, _modified, certificate_doctype, row in found
	]


def standing_certificate(lot, doctype, name):
	"""ANOTHER certificate of the same lot record, of either type, that still stands: Approved and not submitted,
	or (COA AMB) Certificate Shared and not cancelled, with a result that maps to a lot status, AND approved by
	the two-person rule: it records who approved it and who filled it, and the two differ. A certificate in one of
	those states without that record (one written past the approval, or approved before `filled_by` existed) does
	not stand: it cannot decide the status of a lot when another certificate is taken back. Returned as
	{"doctype", "name", "result"}, or None. When several stand, the one approved last (then saved last) is taken
	(the first of `standing_certificates`). Since TASKS-390 the two calls to amb_w_spc pass them all."""
	found = standing_certificates(lot, doctype, name)
	return found[0] if found else None


def write_lot(doc):
	"""TASKS-384 B3, `on_update` of both certificates: carry out what `note_lot_move` decided. A certificate that
	names no lot has nothing to write. NO try/except: if the lot cannot be written the exception leaves this save
	and the certificate's own write is rolled back with it; the user sees why."""
	move = getattr(doc, "_lot_move", None)
	doc._lot_move = None
	if not move:
		return
	kind, lot = move
	reason = None
	if kind == "withdrawn":
		# TASKS-425 item D (decision 446): no withdrawal without a reason, with or without a lot. Judged again here
		# (it was judged in `before_validate`), so that nothing is written to a lot on a path that skipped that.
		reason = refuse_withdrawal_without_reason(doc, lot)
		keep_withdrawal_reason(doc, reason, lot)
	if not lot:
		return
	if is_receipt_certificate(doc):
		# TASKS-428 item F.2 (decisions 474, 476): a Receipt certificate writes no lot status, ever: the lot app is not
		# called (no `certificate_approved`, no status source, no `coa_amb2` link). Its approval and its withdrawal
		# change only what `amb_w_tds.receipt.receipt_states` derives; the withdrawal's reason was kept above.
		return
	# TASKS-390 (decision 338): every other certificate that stands for the record is passed, so that amb_w_spc gives
	# the record the worst of them (Failed over Hold over Passed).
	others = standing_certificates(lot, doc.doctype, doc.name)
	if kind == "approved":
		approved = _spc("certificate_approved")
		_refuse_old_spc(approved, "others")
		approved(doc.doctype, doc.name, lot, doc.get("overall_result"), others=others)
	else:
		_withdraw(doc.doctype, doc.name, lot, others, reason=reason)


def _withdraw(doctype, name, lot, standing, reason=None):
	"""The withdrawal's call of amb_w_spc, with `standing` a LIST. A signature cannot show that a list is understood
	(an amb_w_spc older than TASKS-390 has the same `standing=None` and reads it as one dict), so list support is
	detected by the change that brought it: the same amb_w_spc version gave `certificate_approved` its `others`
	keyword. A non-empty list is passed only to an amb_w_spc whose `certificate_approved` takes `others`; else the
	withdrawal is refused with the readable message. An empty list reads as "none" on either version: not checked.

	TASKS-425 item D (decision 446): `reason` is passed on as `reason=`, and the lot app writes it into the history
	row of each lot record the withdrawal writes. A lot app from before TASKS-425 takes no `reason`: the withdrawal
	is then carried out WITHOUT it (an older lot app must not stop a certificate), the reason stays on the certificate
	(`keep_withdrawal_reason`), and the user is told that the lot's history does not carry it."""
	withdrawn = _spc("certificate_withdrawn")
	_refuse_old_spc(withdrawn, "standing")
	if standing:
		_refuse_old_spc(_spc("certificate_approved"), "others")
	if not reason:
		withdrawn(doctype, name, lot, standing=standing)
	elif _takes(withdrawn, "reason"):
		withdrawn(doctype, name, lot, standing=standing, reason=reason)
	else:
		withdrawn(doctype, name, lot, standing=standing)
		frappe.msgprint(
			_("{0} {1}: {2} ({3}.certificate_withdrawn).").format(
				_(doctype), name, _(REASON_NOT_IN_LOT_HISTORY), SPC_LOT_QUALITY
			),
			indicator="orange",
			alert=True,
		)


def withdraw_on_cancel(doc):
	"""TASKS-384 B3, `on_cancel` of COA AMB: a shared certificate that is cancelled no longer stands for its lot.
	amb_w_spc resets only what this certificate wrote. No try/except, as in `write_lot`.

	TASKS-425 item D (decision 446): the cancel needs a reason, with or without a lot (judged in `before_cancel`
	too; again here, because `before_cancel` is skipped when the caller skips validation). The reason is kept on the
	certificate and passed to the lot app."""
	lot = doc.get("batch_reference")
	reason = refuse_withdrawal_without_reason(doc, lot)
	keep_withdrawal_reason(doc, reason, lot)
	if not lot:
		return
	_withdraw(doc.doctype, doc.name, lot, standing_certificates(lot, doc.doctype, doc.name), reason=reason)


SHARE_SUMMARY_ABSENT = (
	"the share stands; its summary was not sent: the lot app does not provide it on this site"
)


def share_summary(doc):
	"""TASKS-390 (decision 334), `on_submit` of COA AMB (the share, Approved -> Certificate Shared): one summary of
	the share, sent by amb_w_spc under the rules of a release (`certificate_shared`: the filler, the user who shared and
	the lot's Work Order owner; queued; muted or no account noted on the lot's history; never fails the share; it
	writes no lot status). It replaces the old `notify_quality_team`. Looked up late, like the two lot writes; a
	certificate that names no lot has nothing to tell.

	TASKS-390 review, finding 2 (the summary never fails the share): when amb_w_spc is not installed, or the
	installed one does not provide `certificate_shared` (`_find_spc`: `absent`), the share stands: the user gets an
	orange notice and the certificate an Info Comment, both with `SHARE_SUMMARY_ABSENT`. Any other failure of the
	lookup (an ImportError raised by amb_w_spc's own module) fails the share as before. No try/except around the
	call: an error raised inside `certificate_shared` is amb_w_spc's code and still fails the share (it raises none
	for a reason of mail)."""
	lot = doc.get("batch_reference")
	if not lot:
		return
	shared, why, absent = _find_spc("certificate_shared")
	if shared is None:
		if not absent:
			frappe.throw(why, title=_("Lot not written"))
		text = _("{0} {1}: {2} ({3}.certificate_shared).").format(
			doc.doctype, doc.name, _(SHARE_SUMMARY_ABSENT), SPC_LOT_QUALITY
		)
		frappe.msgprint(text, indicator="orange", alert=True)
		doc.add_comment("Info", text)
		return
	shared(doc.doctype, doc.name, lot)


def apply(doc):
	"""Called by `validate` of both certificates, after the result was derived from the rows."""
	keep_fetched_text_as_text(doc)  # TASKS-422 item D1
	refuse_submit_unless_approved(doc)
	refuse_changed_results_at_share(doc)
	refuse_wrong_type(doc)
	refuse_lot_level(doc)
	# TASKS-422 item C (decision 431): on every save, so at each workflow step
	refuse_lot_of_another_product(doc)
	follow_lot(doc)
	filling = set_filled_by(doc)
	set_signed_by(doc)
	# TASKS-388 (decision 331): after `set_signed_by`, so the clear wins over a signature drawn in the same save.
	clear_signature_on_filling(doc, filling)
	# TASKS-425 item G.1 (decision 448): at Review and at the final approval, before the approval's own checks
	refuse_grade_marks_that_differ(doc)
	refuse_receipt_rows(doc)  # TASKS-428 item F.2
	set_approval(doc)
	note_lot_move(doc)


def before_validate(doc):
	"""TASKS-387: called by `before_validate` of both certificates, after the Approved lock. `before_validate` runs
	for every save and submit, also when the caller skips `validate`."""
	start_amendment(doc)  # TASKS-422 item A: before every other rule reads the state or the signature
	# TASKS-433 item C.8 (decision 498): the rows of fillers a caller sent are replaced by the stored ones, before
	# any rule reads or compares them
	keep_stored_fillers(doc)
	if is_new_amendment(doc) and doc.name:
		# review finding 7: `before_save` (where `set_number` is called) is skipped under `ignore_validate`; the
		# amendment's own name exists here already (the framework names a new document before `before_validate`)
		set_number(doc)
	refuse_draft_in_submitted_state(doc)
	refuse_identity_change_in_review(doc)
	refuse_changes_at_share(doc)
	refuse_changes_leaving_approved(doc)  # TASKS-388 (decision 332)
	refuse_leaving_approved_without_reason(doc)  # TASKS-425 item D (decision 446)
