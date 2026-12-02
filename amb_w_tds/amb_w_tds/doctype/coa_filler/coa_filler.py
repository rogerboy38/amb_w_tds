"""COA Filler: one row of the table "Filled By (all)" of a certificate (COA AMB, COA AMB2). TASKS-433 item C.8,
decision 498.

A row says that `user` changed what the certificate certifies (its results, its customers list, its lot, product or
specification); `role` and `filled_on` record that user's first such change. The rows are written by the server
only: by the certificate's own save (`amb_w_tds.certificate_rules.set_filled_by`), by a result or customers row
saved by itself (`_note_filler_on_stored`), and once by the patch `t433_fillers_to_rows`. Each of them writes the
row to the database directly or inside the certificate's save, where the framework runs none of a row's events.

So every event of a row that DOES run is somebody writing a row by itself (an insert, a save, a submit, a save of
a submitted row, a cancel, a Discard, a delete or a rename of the row over the API), and each is refused here, in
ANY state of the row and of its certificate: who counts as a filler is never changed that way. The exception is
`before_naming` / `autoname`, which the framework runs on each row when its certificate is INSERTED (naming of the
rows); this class defines neither (second read of TASKS-433, finding 6).

Review of TASKS-433, finding 2: the first four events below did not cover a row that is already submitted (the
framework runs `before_validate` for a save and a submit only): such a row could be moved to another certificate
with a save that carries docstatus 1, rewritten with one that carries docstatus 2, and a draft row discarded."""

import frappe
from frappe import _
from frappe.model.document import Document

from amb_w_tds import certificate_rows


class COAFiller(Document):
	def get_invalid_links(self, is_submittable=False):
		"""The row's `user` is not checked as a link when its certificate is saved. The framework checks the links of
		every row BEFORE any event of the certificate runs, so before the rows a caller sent are replaced by the
		stored ones (`certificate_rules.keep_stored_fillers`); and a stored row may name an id that is no User of
		the site (written by the patch as it was stored, decision 498): with the check, such a certificate could
		never be saved again, by anyone. The rows are the server's own; nothing a caller sends in them is kept."""
		return [], []

	def refuse_written_alone(self, *args, **kwargs):
		# Review of TASKS-433, finding 1: the user who may only share a customer certificate is told THAT rule
		certificate_rows.refuse_restricted(self)
		frappe.throw(
			_(
				"A row of the table Filled By (all) is written by the certificate's own save only: it cannot be added, changed, renamed or removed by itself."
			),
			title=_("Filled By (all)"),
		)

	before_insert = refuse_written_alone
	before_validate = refuse_written_alone
	on_trash = refuse_written_alone
	before_rename = refuse_written_alone
	# a submit, a save of a submitted row (the second event also runs when validation is skipped), a cancel (the
	# same pair), a Discard
	before_submit = refuse_written_alone
	before_update_after_submit = refuse_written_alone
	on_update_after_submit = refuse_written_alone
	before_cancel = refuse_written_alone
	on_cancel = refuse_written_alone
	before_discard = refuse_written_alone
