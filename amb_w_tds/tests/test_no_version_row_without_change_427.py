"""TASKS-427 item B.7.2 (decision 471), DB-free: no version line "TDS Sequence number from 1 to 1" when nothing
changed, also in a save that skips `validate`.

What was found. The line is the framework's version of a save: `tds_sequence` of both certificates is a Data field
fetched from the specification's `tds_sequence`, an Int; the framework fetches it in every save at docstatus 0
(before `before_validate`) and puts the integer over the stored text, and its comparison (`get_diff`, run here as
shipped) records "1" != 1. TASKS-422 turned the number into its text in the certificates' `validate`. A save whose
caller sets `flags.ignore_validate` runs `before_validate` but not `validate`, so there the number stayed. The
conversion is now also a `before_validate` doc event of both certificates (hooks.py)."""

import importlib
import inspect
import unittest
from unittest import mock

from amb_w_tds import certificate_rules as rules
from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2 as amb2
from amb_w_tds.tests.test_certificate_rules_b1 import cert, row, site, stored
from amb_w_tds.tests.test_no_version_row_without_change_422 import version_lines

BOTH = ("COA AMB", "COA AMB2")
FIELD = "tds_sequence"
EVENT = "amb_w_tds.certificate_rules.keep_fetched_text_as_text"


def saved_without_validate(doctype, fetched=1, stored_value="1", event=True):
	"""A stored draft whose sequence is the text `stored_value`, saved again under `flags.ignore_validate` with
	nothing changed: the framework's fetch has put the specification's number on the document; then the controller's
	`before_validate` runs and, with `event`, the doc event registered for it. `validate` does not run."""
	before = stored(doctype, "Draft", [row("r1", "5")], **{FIELD: stored_value})
	d = cert(doctype, before=before, **{FIELD: fetched})
	with site(user="someone"):
		with mock.patch.object(amb2, "refuse_taking_rows_of_approved", lambda doc: None):
			d.before_validate()
		if event:
			rules.keep_fetched_text_as_text(d, "before_validate")
	return before, d


class TestNoVersionLineInASaveThatSkipsValidate(unittest.TestCase):
	def test_the_cause_without_the_event_the_number_stays_and_a_line_is_written(self):
		for doctype in BOTH:
			before, d = saved_without_validate(doctype, event=False)
			self.assertEqual(d.tds_sequence, 1)
			self.assertEqual(
				version_lines(doctype, {FIELD: before[FIELD]}, {FIELD: d.tds_sequence}), [(FIELD, "1", 1)]
			)

	def test_with_the_event_nothing_is_written_when_nothing_changed(self):
		for doctype in BOTH:
			for fetched, stored_value in ((1, "1"), (12, "12"), (0, "0")):
				with self.subTest(doctype=doctype, fetched=fetched):
					before, d = saved_without_validate(doctype, fetched, stored_value)
					self.assertEqual(d.tds_sequence, stored_value)
					self.assertEqual(
						version_lines(doctype, {FIELD: before[FIELD]}, {FIELD: d.tds_sequence}), []
					)

	def test_a_real_change_is_still_recorded(self):
		for doctype in BOTH:
			before, d = saved_without_validate(doctype, 2, "1")
			self.assertEqual(
				version_lines(doctype, {FIELD: before[FIELD]}, {FIELD: d.tds_sequence}), [(FIELD, "1", "2")]
			)

	def test_both_certificates_carry_the_event_at_before_validate(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		for doctype in BOTH:
			self.assertIn(EVENT, hooks.doc_events[doctype]["before_validate"], doctype)

	def test_the_function_takes_the_events_name_and_validate_still_calls_it(self):
		parameters = list(inspect.signature(rules.keep_fetched_text_as_text).parameters.values())
		self.assertEqual([p.name for p in parameters], ["doc", "method"])
		self.assertIsNone(parameters[1].default)
		self.assertIn("keep_fetched_text_as_text(doc)", inspect.getsource(rules.apply))


if __name__ == "__main__":
	unittest.main()
