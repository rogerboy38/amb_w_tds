"""TASKS-414 Part B.2 (decision 401) and TASKS-419 (decision 417), DB-free: the read-only hand-hold line on COA AMB and
COA AMB2. The endpoint says whether the lot is held and names the held record only when the lot app gives the name
(it gives it only to a user who may read that record); nothing throws."""

import os
import re
import unittest
from unittest import mock

from amb_w_tds.api import lot_hold

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PermissionError_(Exception):
	pass


def fake(
	installed=("frappe", "amb_w_spc"),
	line=None,
	older=None,
	older_raises=False,
	has=("hold_line", "held_record"),
	line_raises=False,
):
	"""line: what the lot app's `hold_line` answers; older: what an older lot app's `held_record` answers."""
	f = mock.MagicMock()
	f.get_installed_apps.return_value = list(installed)
	f.PermissionError = PermissionError_
	calls = []

	def hold_line(lot):
		calls.append(("hold_line", lot))
		if line_raises:
			raise PermissionError_()
		return line

	def held_record(lot):
		calls.append(("held_record", lot))
		if older_raises:
			raise PermissionError_()
		return older

	def get_attr(path):
		name = path.rsplit(".", 1)[1]
		if name not in has:
			raise AttributeError(path)
		assert path in (lot_hold.HOLD_LINE, lot_hold.HELD_RECORD), path
		return {"hold_line": hold_line, "held_record": held_record}[name]

	f.get_attr.side_effect = get_attr
	return f, calls


def ask(lot="LOT-C", **kw):
	f, calls = fake(**kw)
	with mock.patch.object(lot_hold, "frappe", f):
		return lot_hold.held_record_of(lot), calls, f


class TestTheEndpoint(unittest.TestCase):
	def test_held_with_a_name_the_user_may_read(self):
		for held in ("LOT-C", "LOT-L"):
			with self.subTest(held=held):
				out, calls, _f = ask(line={"is_held": True, "held": held, "hold": "QH-1"})
				self.assertEqual(out, {"is_held": True, "held": held})  # the hold's name is not passed on
				self.assertEqual(calls, [("hold_line", "LOT-C")])

	def test_held_but_the_user_may_not_read_the_held_record_no_name_and_no_error(self):
		"""Decision 417: the answer still says the lot is held."""
		out, _calls, f = ask(line={"is_held": True, "held": None, "hold": None})
		self.assertEqual(out, {"is_held": True, "held": None})
		f.has_permission.assert_not_called()  # the lot app decides, record by record; this app adds no gate that hides "held"

	def test_not_held(self):
		self.assertEqual(
			ask(line={"is_held": False, "held": None, "hold": None})[0], {"is_held": False, "held": None}
		)

	def test_nothing_without_the_lot_app_or_a_lot(self):
		for kw, lot in ((dict(installed=("frappe",)), "LOT-C"), (dict(has=()), "LOT-C"), (dict(), None)):
			with self.subTest(kw=kw, lot=lot):
				out, calls, _f = ask(lot=lot, **kw)
				self.assertEqual((out, calls), ({"is_held": False, "held": None}, []))

	def test_an_older_lot_app_answers_through_held_record_and_its_permission_error_is_not_raised(self):
		# no hold_line at all
		out, calls, _f = ask(has=("held_record",), older="LOT-L")
		self.assertEqual((out, calls), ({"is_held": True, "held": "LOT-L"}, [("held_record", "LOT-C")]))
		# a hold_line without is_held (the TASKS-414 shape): fall back
		out, _calls, _f = ask(line={"held": "LOT-L", "hold": None}, older="LOT-L")
		self.assertEqual(out, {"is_held": True, "held": "LOT-L"})
		out, _calls, _f = ask(has=("held_record",), older=None)
		self.assertEqual(out, {"is_held": False, "held": None})
		out, _calls, _f = ask(has=("held_record",), older_raises=True)
		self.assertEqual(
			out, {"is_held": False, "held": None}
		)  # the older function throws without read: no line

	def test_the_lot_app_of_tasks_414_whose_hold_line_refuses_a_user_without_read_on_the_lot(self):
		"""Review finding 1: that lot app's `hold_line` throws a permission error; the form gets no line, no error."""
		out, calls, _f = ask(line_raises=True)
		self.assertEqual((out, calls), ({"is_held": False, "held": None}, [("hold_line", "LOT-C")]))

	def test_the_lot_app_is_never_imported_at_module_load(self):
		import inspect

		self.assertNotIn("import amb_w_spc", inspect.getsource(lot_hold))


class TestTheForms(unittest.TestCase):
	def body(self, folder, doctype):
		with open(os.path.join(PKG, "amb_w_tds", "doctype", folder, folder + ".js"), encoding="utf-8") as f:
			js = f.read()
		refresh = js[js.index(f"frappe.ui.form.on('{doctype}'") :]
		refresh = refresh[: refresh.index("},", refresh.index("refresh:"))]
		return refresh, js[js.index("function show_lot_hold_line(frm)") :]

	def test_both_certificate_forms_show_the_line_on_refresh_and_write_nothing(self):
		for folder, doctype in (("coa_amb", "COA AMB"), ("coa_amb2", "COA AMB2")):
			with self.subTest(doctype=doctype):
				refresh, body = self.body(folder, doctype)
				self.assertIn("show_lot_hold_line(frm);", refresh)
				self.assertIn('method: "amb_w_tds.api.lot_hold.held_record_of"', body)
				self.assertIn("set_headline_alert", body)
				self.assertIsNone(re.search(r"frm\.(set_value|save|savesubmit)|frappe\.db\.set_value", body))

	def test_the_three_lines_named_above_named_self_and_nameless(self):
		"""Decision 417: a line in each case; held without a name gets a sentence with no record in it."""
		for folder, doctype in (("coa_amb", "COA AMB"), ("coa_amb2", "COA AMB2")):
			with self.subTest(doctype=doctype):
				_refresh, body = self.body(folder, doctype)
				self.assertIn("if (!line.is_held) return;", body)
				nameless = body[
					body.index("if (!line.held) {") : body.index(
						"} else if (line.held === frm.doc.batch_reference)"
					)
				]
				self.assertIn(
					"This certificate's lot record, or a record above it, is on a hand hold.", nameless
				)
				self.assertNotIn("{0}", nameless)
				self.assertIn('__("Lot record {0} is on a hand hold."', body)
				self.assertIn("above this certificate's lot record {1}, is on a hand hold.", body)


if __name__ == "__main__":
	unittest.main()
