"""TASKS-414 Part B.2 (decision 401), TASKS-419 (decision 417): the read-only "lot is on a hand hold" line on COA AMB
and COA AMB2.

The lot app (amb_w_spc) owns the hand hold, the walk up `parent_batch_amb` and the read checks; this endpoint asks
it, late-bound, so this app keeps installing without amb_w_spc (then it answers "not held" and the form shows no
line). Decision 417: the answer always says WHETHER the lot is held; it NAMES the held record only when the user may
read that record (amb_w_spc's `lot_quality.hold_line` decides, record by record). Nothing throws. Read only: a hold
never changes a certificate's state (decision 401), and nothing here writes.
"""

import frappe

SPC_APP = "amb_w_spc"
HOLD_LINE = "amb_w_spc.sfc_manufacturing.lot_quality.hold_line"
# an amb_w_spc from before TASKS-419 has no `hold_line` with `is_held`; its `held_record` gives a name or nothing
HELD_RECORD = "amb_w_spc.sfc_manufacturing.lot_quality.held_record"
NOT_HELD = {"is_held": False, "held": None}


def _lot_app(path):
	try:
		return frappe.get_attr(path)
	except (ImportError, AttributeError):
		return None


@frappe.whitelist()
def held_record_of(lot=None):
	"""-> {"is_held": bool, "held": <name or None>} for the certificate's lot record `lot`: whether it, or a record
	above it on its `parent_batch_amb` chain, is on a hand hold, and that record's name when the user may read it
	(decision 417). "Not held" when there is no lot or the lot app is absent. Never raises a permission error."""
	if not lot or SPC_APP not in frappe.get_installed_apps():
		return dict(NOT_HELD)
	hold_line = _lot_app(HOLD_LINE)
	if hold_line:
		# TASKS-419 review, finding 1: the lot app of TASKS-414 already has a `hold_line`, which REFUSES a user who
		# may not read the lot; that refusal is "nothing to show" here, as it was before, never an error on the form
		try:
			line = hold_line(lot) or {}
		except frappe.PermissionError:
			return dict(NOT_HELD)
		if "is_held" in line:
			return {"is_held": bool(line.get("is_held")), "held": line.get("held") or None}
	# an older lot app: its answer is the held record's name, given only to a user who may read the lot
	held_record = _lot_app(HELD_RECORD)
	if not held_record:
		return dict(NOT_HELD)
	try:
		held = held_record(lot) or None
	except frappe.PermissionError:
		return dict(NOT_HELD)
	return {"is_held": bool(held), "held": held}
