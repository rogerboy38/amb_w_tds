"""TASKS-446 item B.4 (decision 570), DB-free but with the REAL framework (pattern:
`test_permission_messages_taken_back_444`): Frappe's own `frappe.has_permission`,
`frappe.permissions.has_permission` and its printing decorator, `frappe.throw`, `frappe.msgprint` and the response's
message log. Only the database reads are stubbed (the documents, the meta, the role and document permissions, the
shares).

`duplicate_coa` of both certificate types: a source the user may not read and a source that does not exist get the
same PermissionError, the same sentence and the same message log (the sentence alone); a reader copies as before."""

import unittest
from unittest import mock

import frappe

from amb_w_tds.amb_w_tds.doctype.coa_amb import coa_amb as amb
from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2 as amb2
from amb_w_tds.tests.test_permission_messages_taken_back_444 import RealFramework, certificate, outcome, same

# ── item B.4 ───────────────────────────────────────────────────────────────────


class TestDuplicateSourceUnreadableLikeMissing(unittest.TestCase):
	"""Item B.4: `duplicate_coa` of both types, through the release previews' quiet read."""

	MODULES = ((amb, "COA AMB"), (amb2, "COA AMB2"))

	def duplicate(self, module, name, read):
		doctype = "COA AMB" if module is amb else "COA AMB2"
		source = certificate(doctype)
		source.update(
			linked_tds="TDS-1", product_item="ITEM-1", item_name="Invented product", item_code="ITEM-1"
		)
		source.coa_quality_test_parameter = [frappe._dict(parameter_name="pH", is_grade=0)]
		made = frappe._dict(name="COA-2", rows=[], insert=mock.Mock())
		made.append = lambda table, values: made.rows.append(values)
		with (
			RealFramework(read, {"COA-1": source}),
			mock.patch.object(frappe, "new_doc", return_value=made) as new_doc,
			mock.patch.object(frappe, "log_error") as log_error,
			mock.patch.object(module, "_", side_effect=same),
		):
			return outcome(lambda: module.duplicate_coa(name)), new_doc, log_error, made

	def test_unreadable_and_missing_same_exception_sentence_and_log(self):
		for module, doctype in self.MODULES:
			with self.subTest(doctype=doctype):
				unreadable, new_doc, log_error, _made = self.duplicate(module, "COA-1", {})
				sentence = f"{doctype} COA-1: your user may not read this certificate, or it does not exist."
				self.assertEqual(unreadable, (frappe.PermissionError, sentence, [sentence]))
				new_doc.assert_not_called()
				log_error.assert_not_called()
				missing, new_doc, log_error, _made = self.duplicate(module, "COA-9", {})
				self.assertEqual(
					missing, (unreadable[0], unreadable[1].replace("COA-1", "COA-9"), [missing[1]])
				)
				new_doc.assert_not_called()
				log_error.assert_not_called()

	def test_a_reader_copies_as_before_with_no_message(self):
		for module, doctype in self.MODULES:
			with self.subTest(doctype=doctype):
				answer, new_doc, log_error, made = self.duplicate(module, "COA-1", {doctype: 1})
				self.assertEqual(answer, (None, None, []))
				new_doc.assert_called_once_with(doctype)
				made.insert.assert_called_once_with()
				self.assertEqual([r["parameter_name"] for r in made.rows], ["pH"])
				log_error.assert_not_called()
