"""TASKS-437 item D.2 (decision 515), DB-free: a filler row records EVERY role the user held at the first fill.

- `role` holds every role the user held at the first fill, of those the certificate type's active workflow names,
  in the order of the workflow's transition rows (not in the order of the user's roles), each once, joined by
  ", ". Empty when the user holds none of them.
- The shipped workflows: COA AMB names Quality User, Quality Manager, Sales Manager, Marketing Manager (longest
  value 63 characters); COA AMB2 names Quality User, Quality Manager (29 characters). Both fit the column.
- The column is a Data field without its own `length`: 140 characters, Frappe's default. A value that would not
  fit (a site whose own workflow names many roles) is cut after the last whole role that fits, followed by ", …";
  so a fill never fails on it.
- Rows already written keep what they hold; the patch `t433_fillers_to_rows` writes no role and reads none.
- It is a record: a row's roles exempt nobody (the rule is per person)."""

import inspect
import json
import os
import unittest
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds import filler_role
from amb_w_tds.patches import t433_fillers_to_rows as patch
from amb_w_tds.tests.test_certificate_rules_b1 import filler_row
from amb_w_tds.tests.test_filler_table_433 import EARLIER, IN_THE_LIST, fill, workflow_site
from amb_w_tds.tests.test_identity_share_freeze_387 import as_sent, run
from amb_w_tds.tests.test_quality_chain_390 import in_review

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
QU, QM, SM, MM = "Quality User", "Quality Manager", "Sales Manager", "Marketing Manager"
LONGEST = {"COA AMB": f"{QU}, {QM}, {SM}, {MM}", "COA AMB2": f"{QU}, {QM}"}


def own_workflow_site(allowed, roles_held, field_length=None):
	"""A site whose active workflow's transition rows name `allowed` (in that order), whose session user holds
	`roles_held`, and whose `role` field has `field_length` (None: the shipped field, no length of its own)."""
	fake = mock.Mock()
	fake.db.get_value.side_effect = lambda dt, filters, field: "a site's own workflow"
	fake.get_cached_doc.side_effect = lambda dt, name: frappe._dict(
		transitions=[frappe._dict(allowed=role) for role in allowed]
	)
	fake.get_roles.side_effect = lambda *a: list(roles_held)
	field = frappe._dict(fieldname="role", fieldtype="Data", length=field_length)
	fake.get_meta.side_effect = lambda dt: frappe._dict(get_field={"role": field}.get)
	fake.db.VARCHAR_LEN = 140
	return fake


def held(doctype, roles):
	with mock.patch.object(filler_role, "frappe", workflow_site(roles, doctype)):
		return filler_role.held_now(doctype)


class TestEveryRoleHeld(unittest.TestCase):
	def test_quality_user_and_quality_manager_get_both(self):
		for doctype in ("COA AMB", "COA AMB2"):
			for roles in ([QU, QM], [QM, QU], [QM, "System Manager", QU, "All"]):
				with self.subTest(doctype=doctype, roles=roles):
					self.assertEqual(held(doctype, roles), "Quality User, Quality Manager")

	def test_none_held_is_empty(self):
		for doctype in ("COA AMB", "COA AMB2"):
			for roles in ([], ["All", "Guest"], ["System Manager", "Quality Inspector", "Desk User"]):
				with self.subTest(doctype=doctype, roles=roles):
					self.assertIsNone(held(doctype, roles))

	def test_one_role_only(self):
		for doctype, roles, expected in (
			("COA AMB", [QM], QM),
			("COA AMB", [MM, "System Manager"], MM),
			("COA AMB2", [QU, "Stock User"], QU),
			("COA AMB2", [QU, SM, MM], QU),  # the internal certificate's workflow names no Sales role
		):
			with self.subTest(doctype=doctype, roles=roles):
				self.assertEqual(held(doctype, roles), expected)

	def test_a_role_the_workflow_does_not_name_is_not_recorded(self):
		value = held("COA AMB", ["System Manager", QM, "Quality Inspector", "Stock Manager", SM])
		self.assertEqual(value, "Quality Manager, Sales Manager")
		for other in ("System Manager", "Quality Inspector", "Stock Manager"):
			self.assertNotIn(other, value)

	def test_the_order_is_the_workflows_not_the_users(self):
		users_order = [MM, SM, QM, QU]
		self.assertEqual(held("COA AMB", users_order), LONGEST["COA AMB"])
		self.assertEqual(held("COA AMB", list(reversed(users_order))), LONGEST["COA AMB"])
		# a site's own workflow that names them in another order records them in that order
		with mock.patch.object(filler_role, "frappe", own_workflow_site([SM, QM, SM, QU], users_order)):
			self.assertEqual(filler_role.held_now("COA AMB"), "Sales Manager, Quality Manager, Quality User")

	def test_the_shipped_workflows_roles_their_order_and_longest_values(self):
		with open(os.path.join(PKG, "fixtures", "workflow.json"), encoding="utf8") as f:
			shipped = {w["document_type"]: w for w in json.load(f)}
		for doctype, longest in LONGEST.items():
			with self.subTest(doctype=doctype):
				named = []
				for t in shipped[doctype]["transitions"]:
					if t["allowed"] not in named:
						named.append(t["allowed"])
				self.assertEqual(", ".join(named), longest)
				self.assertEqual(held(doctype, named), longest)  # the user who holds them all
		self.assertEqual((len(LONGEST["COA AMB"]), len(LONGEST["COA AMB2"])), (63, 29))


class TestTheColumnsLength(unittest.TestCase):
	def test_the_role_field_has_no_length_of_its_own_so_the_column_holds_140(self):
		with open(
			os.path.join(PKG, "amb_w_tds", "doctype", "coa_filler", "coa_filler.json"), encoding="utf8"
		) as f:
			role = {d["fieldname"]: d for d in json.load(f)["fields"]}["role"]
		self.assertEqual((role["fieldtype"], role.get("length")), ("Data", None))
		from frappe.database.mariadb.database import MariaDBDatabase

		self.assertEqual(MariaDBDatabase.VARCHAR_LEN, 140)
		self.assertIn(
			'"Data": ("varchar", self.VARCHAR_LEN)', inspect.getsource(MariaDBDatabase.setup_type_map)
		)
		with mock.patch.object(filler_role, "frappe", workflow_site([QU])):
			self.assertEqual(filler_role.column_length(), 140)
		# a field given its own length (a site's Property Setter) is read as the framework reads it
		with mock.patch.object(filler_role, "frappe", own_workflow_site([QU], [QU], field_length=40)):
			self.assertEqual(filler_role.column_length(), 40)

	def test_the_shipped_longest_values_fit(self):
		for longest in LONGEST.values():
			self.assertLessEqual(len(longest), 140)
			self.assertEqual(filler_role.joined_within(longest.split(", "), 140), longest)

	def test_a_value_too_long_is_cut_after_the_last_whole_role_that_fits(self):
		roles = [f"Site Role {n:02d} of a long workflow" for n in range(1, 9)]  # 31 characters each
		with mock.patch.object(filler_role, "frappe", own_workflow_site(roles, list(reversed(roles)))):
			value = filler_role.held_now("COA AMB")
		# all 8: 8*31 + 7*2 = 262. 4 roles and ", …": 4*31 + 4*2 + 1 = 133; 5 would need 5*31 + 5*2 + 1 = 166
		self.assertEqual(value, ", ".join(roles[:4]) + ", …")
		self.assertEqual(len(value), 133)
		self.assertLessEqual(len(value), 140)
		self.assertTrue(all(part in roles for part in value.split(", ")[:-1]))  # whole roles only

	def test_the_cut_is_exact_at_the_edge(self):
		r = ["A" * 68, "B" * 70]  # 68 + 2 + 70 = 140: fits whole
		self.assertEqual(filler_role.joined_within(r, 140), ", ".join(r))
		r = ["A" * 68, "B" * 71]  # 141: cut; "A"*68 + ", …" = 71
		self.assertEqual(filler_role.joined_within(r, 140), "A" * 68 + ", …")
		r = ["A" * 138, "B"]  # 141: the first role and ", …" do not fit (141): the marker alone
		self.assertEqual(filler_role.joined_within(r, 140), "…")
		r = ["A" * 137, "BB"]  # 141: cut; "A"*137 + ", …" = 140, the most that fits
		self.assertEqual(filler_role.joined_within(r, 140), "A" * 137 + ", …")
		self.assertEqual(filler_role.joined_within(["A" * 137, "B"], 140), "A" * 137 + ", B")  # 140: whole
		self.assertEqual(filler_role.joined_within(["A" * 141], 140), "…")

	def test_a_shorter_column_is_honoured(self):
		with mock.patch.object(filler_role, "frappe", own_workflow_site([QU, QM, SM], [QU, QM, SM], 30)):
			self.assertEqual(filler_role.held_now("COA AMB"), "Quality User, …")

	def test_the_length_is_not_read_when_nothing_is_recorded(self):
		with mock.patch.object(filler_role, "frappe", workflow_site(["System Manager"])) as fake:
			self.assertIsNone(filler_role.held_now("COA AMB"))
		fake.get_meta.assert_not_called()


class TestTheRowAndTheRule(unittest.TestCase):
	def test_a_first_fill_writes_the_joined_roles_and_a_later_fill_changes_nothing(self):
		for doctype in ("COA AMB", "COA AMB2"):
			with self.subTest(doctype=doctype):
				s = in_review(doctype, filled_by=None)
				s[rules.STATE_FIELD[doctype]] = "Draft"
				d, s = fill(doctype, s, "first.a", role="Quality User, Quality Manager")
				self.assertEqual([r.get("role") for r in d.fillers], ["Quality User, Quality Manager"])
				d, s = fill(doctype, s, "first.a", role="Quality User", result="8")
				self.assertEqual([r.get("role") for r in d.fillers], ["Quality User, Quality Manager"])

	def test_a_row_already_written_keeps_its_one_role(self):
		s = in_review("COA AMB", filled_by="first.a")
		s.workflow_state_1 = "Draft"
		s[rules.FILLERS_TABLE] = [filler_row("first.a", QU, EARLIER, name="filler-1", idx=1)]
		d, _s = fill("COA AMB", s, "first.a", role="Quality User, Quality Manager")
		self.assertEqual([(r.role, r.filled_on) for r in d.fillers], [(QU, EARLIER)])

	def test_the_roles_of_a_row_exempt_nobody(self):
		for doctype in ("COA AMB", "COA AMB2"):
			with self.subTest(doctype=doctype):
				s = in_review(doctype, filled_by="second.b", signed_by="first.a")
				s[rules.FILLERS_TABLE] = [
					filler_row("first.a", LONGEST[doctype], EARLIER, name="f1"),
					filler_row("second.b", None, None, name="f2"),
				]
				with mock.patch.object(filler_role, "held_now", lambda dt: LONGEST[dt]):
					refusal = run(as_sent(doctype, s, state="Approved"), user="first.a")
				self.assertIn(IN_THE_LIST, refusal or "")

	def test_the_patch_writes_no_role_and_reads_none(self):
		src = inspect.getsource(patch)
		for word in ("filler_role", "held_now", "get_roles", "workflow_role_names"):
			self.assertNotIn(word, src)
		self.assertIn('"role": None', src)


if __name__ == "__main__":
	unittest.main()
