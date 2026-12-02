"""TASKS-427 item B.5 (decision 469): the Item's three last-certificate fields.

The app ships three read-only Custom Fields on Item, in a collapsed section (fixtures/custom_field.json):
`last_coa_date`, `last_coa_result`, `last_coa_reference`. They say which CUSTOMER certificate (COA AMB) of the Item
was approved last. The internal certificate (COA AMB2) writes none of them: decision 469 speaks of the customer
certificate, and `last_coa_reference` is a link to COA AMB.

Written here and nowhere else, by doc events of COA AMB registered in hooks.py (they run after the controller's own
method, so after the lot was written, in the same transaction):

- `on_update`, when the save takes the certificate to Approved (`certificate_rules.becomes_approved`, the final
  approval): the Item of the certificate (`product_item`) gets the certificate's approval date, its overall result
  and its name;
- `on_update`, when the save takes an Approved certificate back (`leaves_approved`, the Reject), and `on_cancel`
  (the cancel of a shared certificate): the Item gets the same three values of the NEWEST OTHER certificate of
  that Item that is still approved (`approved_certificates`), or the three fields are emptied when there is none.

Nothing is done at a delete, because no certificate that is on its Item can be deleted: the controller's own
`on_trash` (`ApprovedLock.on_trash`) refuses the delete of an Approved certificate, and it runs before any doc
event; the framework refuses the delete of a submitted (shared) one; a cancelled one was restored at its cancel;
a draft never was on its Item.

"Approved" is: state Approved and not submitted, or state Certificate Shared and submitted (so not cancelled).
"Newest" is the latest approval date (`approval_date`, the one stored fact about when a certificate was approved;
it is a date, so two approvals of one day are told apart by the later `modified`, then by the name).

The write is `frappe.db.set_value(..., update_modified=False)`, and only when a value differs: no save of the
Item, so no Item validation, no Version row on the Item and no "document has been modified" for somebody who has
the Item open; the trace of an approval or a cancel is the certificate's own history. It is skipped, silently and
with no Error Log, when there is nothing to write on: the certificate names no product, the Item does not exist,
or the site does not have the three fields yet (the Custom Field or its column; `fields_on_site`). Nothing is
caught: any other error is a fault of the database and fails the approval or the cancel with it, as the lot write
does, so that the Item never shows a certificate whose approval was rolled back.

A SAVE OF THE ITEM NEVER CHANGES THE THREE FIELDS (review of TASKS-427, finding 1). Because the write above leaves
the Item's `modified` alone, somebody who has the Item open (or an API client that holds the whole Item) gets no
"document has been modified" when they save after an approval or a cancel, and read-only is a rule of the form
only: their save would write the three old values back. So `keep_stored` runs as a `before_validate` doc event of
Item (hooks.py), which the framework runs for every insert and save, also for one that skips `validate`
(`flags.ignore_validate`: `Document.run_before_save_methods`): on a save of an existing Item the three fields of
the document are put back to what is stored (one read of the three columns), and a new Item starts with the three
empty, whatever was sent (a copy carries none anyway: they are `no_copy`). Nothing is refused and nothing is
said: the save goes on with the stored values, so no Version line is written for them. The code above is not
affected: it writes with `frappe.db.set_value`, which saves no Item and runs no doc event.
"""

import frappe
from frappe.utils import cstr, nowdate

from amb_w_tds import certificate_rules as rules

CERTIFICATE = "COA AMB"
ITEM = "Item"
PRODUCT_FIELD = "product_item"
DATE_FIELD, RESULT_FIELD, REFERENCE_FIELD = "last_coa_date", "last_coa_result", "last_coa_reference"
FIELDS = (DATE_FIELD, RESULT_FIELD, REFERENCE_FIELD)
NOTHING = dict.fromkeys(FIELDS)


def fields_on_site():
	"""True when the site has the three fields: in the Item's description and as columns of its table."""
	meta = frappe.get_meta(ITEM)
	return all(meta.has_field(f) and frappe.db.has_column(ITEM, f) for f in FIELDS)


def approved_states():
	"""[(state, docstatus)] in which a customer certificate is approved and not cancelled."""
	return [(rules.APPROVED, 0), (rules.SHARED_STATE[CERTIFICATE], 1)]


def approved_certificates(item, excluding=None):
	"""The approved (not cancelled) customer certificates of `item`, the newest first (see the module's text),
	without the certificate named `excluding`."""
	found = []
	for state, docstatus in approved_states():
		filters = {PRODUCT_FIELD: item, rules.STATE_FIELD[CERTIFICATE]: state, "docstatus": docstatus}
		if excluding:
			filters["name"] = ["!=", excluding]
		found.extend(
			frappe.get_all(
				CERTIFICATE, filters=filters, fields=["name", "approval_date", "overall_result", "modified"]
			)
		)
	found.sort(
		key=lambda row: (cstr(row.get("approval_date")), cstr(row.get("modified")), cstr(row.get("name"))),
		reverse=True,
	)
	return found


def values_of(certificate):
	"""The three values a certificate (a document or a row of `approved_certificates`) puts on its Item."""
	return {
		DATE_FIELD: certificate.get("approval_date") or None,
		RESULT_FIELD: certificate.get("overall_result") or None,
		REFERENCE_FIELD: certificate.get("name"),
	}


def _write(item, values):
	"""Write `values` on the Item when they differ from what is stored. -> True when written."""
	stored = frappe.db.get_value(ITEM, item, list(FIELDS), as_dict=True)
	if not stored:
		return False  # no such Item
	if all(cstr(stored.get(f) or "") == cstr(values.get(f) or "") for f in FIELDS):
		return False
	frappe.db.set_value(ITEM, item, values, update_modified=False)
	return True


def show(doc):
	"""The final approval: the Item shows this certificate. -> True when written."""
	item = doc.get(PRODUCT_FIELD)
	if not item or not fields_on_site():
		return False
	values = values_of(doc)
	values[DATE_FIELD] = values[DATE_FIELD] or nowdate()
	return _write(item, values)


def restore(doc, item=None):
	"""This certificate is no longer approved: the Item shows the newest other approved one, or nothing.
	-> True when written."""
	item = item or doc.get(PRODUCT_FIELD)
	if not item or not fields_on_site():
		return False
	others = approved_certificates(item, excluding=doc.name)
	return _write(item, values_of(others[0]) if others else dict(NOTHING))


def on_update(doc, method=None):
	if doc.doctype != CERTIFICATE:
		return
	if rules.becomes_approved(doc):
		show(doc)
	elif rules.leaves_approved(doc):
		# the product named when it was approved (the Reject changes nothing but the state)
		restore(doc, (rules._before(doc) or doc).get(PRODUCT_FIELD))


def on_cancel(doc, method=None):
	if doc.doctype == CERTIFICATE:
		restore(doc)


def keep_stored(doc, method=None):
	"""`before_validate` of Item: a save of the Item never changes the three fields (see the module's text). An
	existing Item keeps what is stored, a new Item starts with the three empty. Skipped when the site does not
	have the fields."""
	if doc.doctype != ITEM or not fields_on_site():
		return
	stored = None if doc.is_new() else frappe.db.get_value(ITEM, doc.name, list(FIELDS), as_dict=True)
	for field in FIELDS:
		doc.set(field, (stored or NOTHING).get(field))
