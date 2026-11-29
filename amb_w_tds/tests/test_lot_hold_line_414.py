"""TASKS-414 Part B.2 (decision 401), DB-free: the read-only hand-hold line on COA AMB and COA AMB2."""

import os
import re
import unittest
from unittest import mock

from amb_w_tds.api import lot_hold

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def fake(installed=("frappe", "amb_w_spc"), may_read=True, held=None, attr_raises=None):
	f = mock.MagicMock()
	f.get_installed_apps.return_value = list(installed)
	f.has_permission.return_value = may_read
	calls = []

	def get_attr(path):
		if attr_raises:
			raise attr_raises
		assert path == lot_hold.HELD_RECORD
		return lambda lot: calls.append(lot) or held

	f.get_attr.side_effect = get_attr
	return f, calls


def ask(lot="LOT-C", **kw):
	f, calls = fake(**kw)
	with mock.patch.object(lot_hold, "frappe", f):
		return lot_hold.held_record_of(lot), calls, f


class TestTheEndpoint(unittest.TestCase):
	def test_it_answers_what_the_lot_app_says(self):
		for held in ("LOT-C", "LOT-L", None):
			with self.subTest(held=held):
				out, calls, f = ask(held=held)
				self.assertEqual((out, calls), (held, ["LOT-C"]))
				f.has_permission.assert_called_once_with("Batch AMB", "read", "LOT-C")

	def test_nothing_without_the_lot_app_a_lot_or_read_permission(self):
		for kw, lot in (
			(dict(installed=("frappe",)), "LOT-C"),
			(dict(may_read=False), "LOT-C"),
			(dict(attr_raises=AttributeError("no held_record")), "LOT-C"),
			(dict(attr_raises=ImportError("old app")), "LOT-C"),
			(dict(), None),
		):
			with self.subTest(kw=kw, lot=lot):
				out, calls, _f = ask(lot=lot, **kw)
				self.assertEqual((out, calls), (None, []))

	def test_the_lot_app_is_never_imported_at_module_load(self):
		import inspect

		self.assertNotIn("import amb_w_spc", inspect.getsource(lot_hold))


class TestTheForms(unittest.TestCase):
	def test_both_certificate_forms_show_the_line_on_refresh_and_write_nothing(self):
		for folder, doctype in (("coa_amb", "COA AMB"), ("coa_amb2", "COA AMB2")):
			with self.subTest(doctype=doctype):
				with open(
					os.path.join(PKG, "amb_w_tds", "doctype", folder, folder + ".js"), encoding="utf-8"
				) as f:
					js = f.read()
				refresh = js[js.index(f"frappe.ui.form.on('{doctype}'") :]
				refresh = refresh[: refresh.index("},", refresh.index("refresh:"))]
				self.assertIn("show_lot_hold_line(frm);", refresh)
				body = js[js.index("function show_lot_hold_line(frm)") :]
				self.assertIn('method: "amb_w_tds.api.lot_hold.held_record_of"', body)
				self.assertIn("set_headline_alert", body)
				self.assertIsNone(re.search(r"frm\.(set_value|save|savesubmit)|frappe\.db\.set_value", body))


if __name__ == "__main__":
	unittest.main()
