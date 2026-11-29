"""TASKS-414 Part B.2 (decision 401): the read-only "lot is on a hand hold" line on COA AMB and COA AMB2.

The lot app (amb_w_spc) owns the hand hold and the walk up `parent_batch_amb`; this endpoint asks it, late-bound
(`lot_quality.held_record`), so this app keeps installing without amb_w_spc: then, and when the user may not read
the lot record, it answers nothing and the form shows no line. Read only: a hold never changes a certificate's state
(decision 401), and nothing here writes.
"""

import frappe

SPC_APP = "amb_w_spc"
HELD_RECORD = "amb_w_spc.sfc_manufacturing.lot_quality.held_record"
LOT_DOCTYPE = "Batch AMB"


@frappe.whitelist()
def held_record_of(lot=None):
	"""-> the name of the lot record on hand hold from `lot` up its `parent_batch_amb` chain (`lot` included), or
	None: no lot, the lot app absent or without the function, or no read permission on the lot record."""
	if not lot or SPC_APP not in frappe.get_installed_apps():
		return None
	if not frappe.has_permission(LOT_DOCTYPE, "read", lot):
		return None
	try:
		held_record = frappe.get_attr(HELD_RECORD)
	except (ImportError, AttributeError):
		return None
	return held_record(lot) or None
