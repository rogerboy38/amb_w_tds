"""TASKS-428 (decisions 474, 476 and 532): the Receipt specification and the Receipt certificate.

A specification has a type (item F.1): "Analysis", the certificate of a lot or a sub-lot that sets its quality status
(every specification made before this field), or "Receipt", the receipt inspection AFRP-051 of one Container of
cuñetes: the seven checks as grade rows, graded OK (Accepted) or Not OK (Rejected), no numeric limits.

The reader of the type lives in `certificate_rules` (`specification_types`), beside the rules that ask it; this
module publishes it with the signature the other apps late-bind (TASKS-428 `INTERFACES.md`).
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
