"""TASKS-444 item N1 (decision 560), DB-free: a copy checks read on its source. `duplicate_coa` of both certificate
types checks read on the source before anything is copied; a user without read is refused with a PermissionError,
nothing is returned, nothing is inserted and no Error Log is written.

TASKS-446 item B.4 (decision 570): the source is read through `release_preview._certificate` (N5: unreadable and
missing answer alike); that it does so with the real framework is `test_duplicate_n5_real_framework_446`. Here it is
a stand-in, and what is held is that the copy asks it first and copies only what it served."""

import types
import unittest
from unittest import mock

import frappe

from amb_w_tds.amb_w_tds.doctype.coa_amb import coa_amb as amb
from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2 as amb2
from amb_w_tds.tests import test_withdrawal_reason_425 as item_d


class TestDuplicateReadsTheSource(unittest.TestCase):
	"""Item N1: `duplicate_coa` of both types."""

	def run_duplicate(self, module, doctype, readable):
		source = frappe._dict(
			doctype=doctype,
			name="COA-1",
			linked_tds="TDS-1",
			product_item="ITEM-1",
			item_name="Invented product",
			item_code="ITEM-1",
			coa_quality_test_parameter=[frappe._dict(parameter_name="pH", is_grade=0)],
		)
		served = mock.Mock(
			side_effect=None if readable else frappe.PermissionError("No permission for the source"),
			return_value=source,
		)
		made = types.SimpleNamespace(name="COA-2", rows=[], insert=mock.Mock())
		made.append = lambda table, values: made.rows.append(values)
		fake = types.SimpleNamespace(
			get_doc=mock.Mock(side_effect=AssertionError("the source is read through _certificate only")),
			new_doc=mock.Mock(return_value=made),
			log_error=mock.Mock(),
			throw=item_d._throw,
			PermissionError=frappe.PermissionError,
			whitelist=frappe.whitelist,
		)
		with (
			mock.patch.object(module, "frappe", fake),
			mock.patch.object(module, "_", lambda s: s),
			mock.patch("amb_w_tds.api.release_preview._certificate", served),
		):
			try:
				return module.duplicate_coa("COA-1"), None, served, fake
			except Exception as e:
				return None, e, served, fake

	def test_without_read_refused_and_nothing_copied(self):
		for module, doctype in ((amb, "COA AMB"), (amb2, "COA AMB2")):
			with self.subTest(doctype=doctype):
				answer, error, served, fake = self.run_duplicate(module, doctype, readable=False)
				self.assertIsNone(answer)
				self.assertIsInstance(error, frappe.PermissionError)
				served.assert_called_once_with(doctype, "COA-1")
				fake.new_doc.assert_not_called()
				fake.log_error.assert_not_called()

	def test_with_read_copied_as_before(self):
		for module, doctype in ((amb, "COA AMB"), (amb2, "COA AMB2")):
			with self.subTest(doctype=doctype):
				answer, error, served, fake = self.run_duplicate(module, doctype, readable=True)
				self.assertIsNone(error)
				self.assertEqual(answer["new_coa"], "COA-2")
				served.assert_called_once_with(doctype, "COA-1")
				fake.new_doc.return_value.insert.assert_called_once_with()
				self.assertEqual([r["parameter_name"] for r in fake.new_doc.return_value.rows], ["pH"])
