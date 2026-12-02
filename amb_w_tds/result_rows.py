"""TASKS-427 item B.4 (decision 468): a result row with no parameter is refused at save, on both certificates.

The results of a certificate are the rows of its table `coa_quality_test_parameter` (`COA Quality Test Parameter`);
the parameter of a row is its field `parameter_name` (label "Parameter", a link to Quality Inspection Parameter). A
row without it says a result of nothing: it prints as an empty line and no rule can tell what was tested. The save
is refused with ONE sentence that names the rows by their number in the table (`idx`).

Registered in hooks.py as `before_validate` doc events (they run for every save and insert, also when the caller
skips `validate`): `refuse_rows_without_parameter` for the two certificates, `refuse_row_without_parameter` for a
result row saved or inserted by itself (it does not pass through the certificate's save).

What is NOT judged, and why:
- a title row (`certificate_rules._is_header_row`: marked as a title, or the "Specification" placeholder): it is no
  result row, the evaluation never reads it;
- a table with no rows at all: there is no row to name (the certificate is "No Tests"; the approval has its own
  refusals);
- a save at docstatus 1 (the share) and the save that takes a stored Approved certificate back (the Reject): both
  may change nothing but the state, and the rows of an Approved certificate are locked, so a certificate stored
  with such a row before this rule could otherwise neither be shared nor be taken back to Draft to be corrected;
- a cancel (the framework runs no `before_validate` for it).
"""

import frappe
from frappe import _
from frappe.utils import cint, cstr

from amb_w_tds import certificate_rules as rules

PARAMETER_FIELD = "parameter_name"


def has_no_parameter(row):
	"""True for a result row (not a title row) whose parameter is empty; only spaces count as empty."""
	return not rules._is_header_row(row) and not cstr(row.get(PARAMETER_FIELD)).strip()


def rows_without_parameter(doc):
	"""The numbers (`idx`, else the place in the table) of the certificate's result rows that have no parameter."""
	return [
		cint(row.get("idx")) or place
		for place, row in enumerate(doc.get(rules.RESULT_TABLE) or [], 1)
		if has_no_parameter(row)
	]


def _refuse(doctype, name, numbers):
	frappe.throw(
		_(
			"{0} {1} cannot be saved: result row(s) {2} have no parameter; choose a parameter for each, or delete the row."
		).format(_(doctype), name or "", ", ".join(str(n) for n in numbers)),
		title=_("Parameter missing"),
	)


def refuse_rows_without_parameter(doc, method=None):
	"""`before_validate` of COA AMB and COA AMB2: refuse the save when a result row has no parameter, naming every
	such row. Not judged: see the module's text."""
	if doc.doctype not in rules.STATE_FIELD or cint(doc.docstatus) != 0:
		return
	if rules._was_approved(rules._before(doc)):
		return
	numbers = rows_without_parameter(doc)
	if numbers:
		_refuse(doc.doctype, doc.name, numbers)


def refuse_row_without_parameter(doc, method=None):
	"""`before_validate` of the result row DocType: a row of a certificate's results saved or inserted BY ITSELF is
	refused when it has no parameter (after the Approved lock and before the filler is named: hooks.py). Rows of any other
	parent, and rows of another table, are not judged."""
	# review of TASKS-433 (second read), finding 2: the parenttype as the database compares it
	parenttype = rules.certificate_type(doc.get("parenttype"))
	if not parenttype or doc.get("parentfield") != rules.RESULT_TABLE:
		return
	if has_no_parameter(doc):
		_refuse(parenttype, doc.get("parent"), [cint(doc.get("idx")) or 1])
