"""TASKS-433 item C.8 (decision 498), DB-free: the child DocType of the fillers and its place on both certificates.

- `COA Filler` is a child table with three fields: `user` (Link to User), `role` (Data: text, so that a role's
  rename does not rewrite the record and the record does not stop a role's deletion), `filled_on` (Datetime).
- Both certificates carry it as the table `fillers`: read-only, not copied. The old text field stays, read-only,
  not copied, hidden.
- A row is never written by itself: its insert, save, delete and rename are refused by its own controller.
- A row's `user` is not checked as a link when its certificate is saved (a stored id that is no User of the site
  would otherwise make the certificate unsaveable)."""

import json
import os
import unittest
from unittest import mock

import frappe

from amb_w_tds.amb_w_tds.doctype.coa_filler import coa_filler

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def doctype(folder):
	with open(os.path.join(PKG, "amb_w_tds", "doctype", folder, folder + ".json"), encoding="utf-8") as f:
		return json.load(f)


class TestTheChildDocType(unittest.TestCase):
	def test_it_is_a_child_table_with_the_three_fields(self):
		d = doctype("coa_filler")
		self.assertEqual((d["name"], d.get("istable"), d["module"]), ("COA Filler", 1, "Amb W Tds"))
		self.assertEqual(d["field_order"], ["user", "role", "filled_on"])
		fields = {f["fieldname"]: f for f in d["fields"]}
		self.assertEqual(list(fields), d["field_order"])
		self.assertEqual((fields["user"]["fieldtype"], fields["user"]["options"]), ("Link", "User"))
		self.assertEqual(fields["role"]["fieldtype"], "Data")
		self.assertNotIn("options", fields["role"])
		self.assertEqual(fields["filled_on"]["fieldtype"], "Datetime")
		for f in fields.values():
			self.assertEqual((f.get("read_only"), f.get("reqd", 0)), (1, 0), f["fieldname"])
		self.assertFalse(d.get("track_seen"))

	def test_both_certificates_carry_it_and_keep_the_old_field_hidden(self):
		for folder in ("coa_amb", "coa_amb2"):
			d = doctype(folder)
			order = d["field_order"]
			self.assertEqual(order.index("fillers"), order.index("fillers_since_draft") + 1, folder)
			fields = {f["fieldname"]: f for f in d["fields"]}
			table = fields["fillers"]
			self.assertEqual(
				(table["fieldtype"], table["options"], table.get("read_only"), table.get("no_copy")),
				("Table", "COA Filler", 1, 1),
				folder,
			)
			self.assertFalse(table.get("allow_on_submit"), folder)
			old = fields["fillers_since_draft"]
			self.assertEqual(
				(old["fieldtype"], old.get("read_only"), old.get("no_copy"), old.get("hidden")),
				("Small Text", 1, 1, 1),
				folder,
			)
			self.assertEqual([f for f in d["fields"] if f.get("options") == "COA Filler"], [table], folder)


class TestARowIsNeverWrittenByItself(unittest.TestCase):
	def test_insert_save_delete_and_rename_of_a_row_are_refused(self):
		row = object.__new__(coa_filler.COAFiller)
		for event in ("before_insert", "before_validate", "on_trash", "before_rename"):
			with (
				self.subTest(event=event),
				mock.patch.object(coa_filler, "_", lambda s: s),
				mock.patch.object(
					coa_filler.frappe,
					"throw",
					side_effect=lambda m, **k: (_ for _ in ()).throw(frappe.ValidationError(m)),
				),
				self.assertRaises(frappe.ValidationError) as refused,
			):
				getattr(row, event)(*(("old", "new", False) if event == "before_rename" else ()))
			self.assertIn("written by the certificate's own save only", str(refused.exception))

	def test_the_refusal_reads_no_role_no_user_and_no_flag(self):
		import inspect

		src = inspect.getsource(coa_filler.COAFiller.refuse_written_alone)
		for word in ("Administrator", "get_roles", "session", "flags", "has_permission", "ignore"):
			self.assertNotIn(word, src)

	def test_the_user_of_a_row_is_not_checked_as_a_link(self):
		row = object.__new__(coa_filler.COAFiller)
		row.__dict__.update(doctype="COA Filler", user="an.id.that.is.no.user", parentfield="fillers", idx=1)
		self.assertEqual(row.get_invalid_links(), ([], []))
		self.assertEqual(row.get_invalid_links(is_submittable=True), ([], []))
		self.assertEqual(row.user, "an.id.that.is.no.user")  # the framework's own check would have emptied it


if __name__ == "__main__":
	unittest.main()
