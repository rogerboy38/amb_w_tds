"""TASKS-446 item B.7 (decision 573 a), DB-free but with the REAL framework (pattern:
`test_permission_messages_taken_back_444`): Frappe's own `frappe.has_permission`,
`frappe.permissions.has_permission` and its printing decorator, `frappe.throw`, `frappe.msgprint` and the response's
message log, and Frappe's own list query (`frappe.get_list` / `frappe.get_all`: `frappe.model.qb_query` and
`frappe.database.query.Engine`, with its select check and its permission conditions). Only the database reads are
stubbed: the meta, the role permissions, the shares, the user permissions, the hooks, and the SQL the list query
runs (`FakeDb` keeps a table's rows to the names the query's `name IN` carries).

The two `get_running_batch_announcements` of this app list only lot records the user may read: all for a reader, the
shared one for a user it is shared with, none (and no message, no Error Log) for user B of the site run, who reads
certificates and no lot record."""

import re
import unittest
from unittest import mock

import frappe
import frappe.permissions as perms
from frappe.query_builder.utils import get_query_builder

from amb_w_tds.amb_w_tds.api import batch_api as navbar_api
from amb_w_tds.api import batch_api as widget_api
from amb_w_tds.tests.test_permission_messages_taken_back_444 import same

# ── item B.7 ───────────────────────────────────────────────────────────────────

LOTS = [
	frappe._dict(
		name=name, item_to_manufacture="ITEM-1", item_name="Invented product", batch_status="Running"
	)
	for name in ("LOT-1", "LOT-2", "LOT-3")
]
ANNOUNCEMENTS = [
	frappe._dict(
		title=f"About {ref or 'nothing'}", message="m", batch_reference=ref, priority="High", company="CO"
	)
	for ref in ("LOT-1", "LOT-2", None)
]


FIELDS = sorted(
	{key for row in LOTS + ANNOUNCEMENTS for key in row} | {"name", "docstatus", "modified", "creation"}
)
FIELDS += ["batch_number", "company", "production_start_date", "produced_qty", "uom", "status", "start_date"]
FIELDS += ["end_date"]


class FakeDb:
	"""Runs the SQL of Frappe's list query over stored rows: the table of its FROM, kept to the names of every
	"`name` IN (...)" it carries (a filter on the name, or the condition of the documents shared with the user)."""

	db_type = "mariadb"

	def __init__(self, tables):
		self.tables, self.queries = tables, []

	def sql(self, query, values=None, *args, as_dict=False, pluck=None, **kwargs):
		self.queries.append(query)
		table = re.search(r"FROM `tab([^`]+)`", query).group(1)
		rows = list(self.tables.get(table, []))
		for group in re.findall(r"`name` IN \(((?:%\(\w+\)s,?\s*)*)\)", query):
			names = {(values or {}).get(key) for key in re.findall(r"%\((\w+)\)s", group)}
			rows = [r for r in rows if r.name in names]
		if pluck:
			return [r[pluck] for r in rows]
		return [frappe._dict(r) for r in rows]


class Meta(frappe._dict):
	def get_permissions(self, **kwargs):
		return []  # no field-level rule to judge here

	def get_field(self, fieldname):
		return None

	def has_field(self, fieldname):
		return True

	def get_masked_fields(self):
		return []


class ListFramework:
	"""The framework's list query and permission functions over stand-in database reads. `read` maps a doctype to the
	role read the user holds on it; `shared` the names of the records shared with the user."""

	def __init__(self, read, shared=(), tables=None):
		self.read, self.shared = read, list(shared)
		self.db = FakeDb(tables or {"Batch AMB": LOTS, "Batch Announcement": ANNOUNCEMENTS})

	def __enter__(self):
		self.saved = {
			key: getattr(frappe.local, key, None)
			for key in ("flags", "message_log", "session", "lang", "db", "qb", "conf")
		}
		frappe.local.flags = frappe._dict()
		frappe.local.message_log = []
		frappe.local.session = frappe._dict(user="clerk.c")
		frappe.local.lang = "en"
		frappe.local.db = self.db
		frappe.local.qb = get_query_builder("mariadb")
		read = self.read

		def role(meta, **kwargs):
			name = meta.name if hasattr(meta, "name") else meta
			return {"read": read.get(name, 0), "select": read.get(name, 0)}

		self.patches = [
			mock.patch.object(
				frappe, "get_meta", side_effect=lambda dt, *a, **k: Meta(name=dt, istable=0, issingle=0)
			),
			mock.patch.object(frappe, "is_table", return_value=False),
			mock.patch.object(frappe, "get_system_settings", return_value=0),
			mock.patch.object(
				frappe,
				"get_hooks",
				side_effect=lambda hook=None, default=None, *a, **k: [] if default is None else default,
			),
			mock.patch.object(frappe, "log_error"),
			mock.patch.object(perms, "get_role_permissions", side_effect=role),
			mock.patch.object(perms, "get_doctype_ptype_map", return_value={}),
			mock.patch.object(perms, "get_user_permissions", return_value={}),
			mock.patch("frappe.share.get_shared", side_effect=lambda doctype, *a, **k: list(self.shared)),
			mock.patch("frappe.model.meta.get_table_columns", return_value=["name"]),
			# every field is at level 0 here
			mock.patch("frappe.database.query.get_permitted_fields", return_value=FIELDS),
			mock.patch(
				"frappe.core.doctype.server_script.server_script_utils.get_server_script_map", return_value={}
			),
			mock.patch("frappe.utils.nowdate", return_value="2026-12-03"),
			# translations and HTML cleaning read the site; the text is kept as written
			mock.patch.object(perms, "_", side_effect=same),
			mock.patch("frappe.utils.messages._", side_effect=same),
			mock.patch("frappe.database.query._", side_effect=same),
			mock.patch("frappe.utils.html_utils.clean_html", side_effect=lambda s: s),
		]
		for p in self.patches:
			p.start()
		self.log_error = frappe.log_error
		return self

	def __exit__(self, *exc):
		for p in reversed(self.patches):
			p.stop()
		for key, value in self.saved.items():
			setattr(frappe.local, key, value)


def lots_in(answer):
	"""The lot records the widget's answer names."""
	return sorted(a["name"] for a in answer["announcements"])


class TestWidgetListsOnlyReadableLots(unittest.TestCase):
	"""Item B.7, `amb_w_tds.api.batch_api.get_running_batch_announcements`."""

	def test_a_reader_sees_them_all(self):
		with ListFramework({"Batch AMB": 1}) as site:
			answer = widget_api.get_running_batch_announcements()
			self.assertEqual(lots_in(answer), ["LOT-1", "LOT-2", "LOT-3"])
			self.assertEqual(frappe.local.message_log, [])
			site.log_error.assert_not_called()

	def test_a_user_without_lot_read_sees_no_lot_record_and_no_message(self):
		"""User B of the site run: certificates read, no lot read."""
		with ListFramework({"COA AMB": 1, "COA AMB2": 1}) as site:
			answer = widget_api.get_running_batch_announcements()
			self.assertTrue(answer["success"])
			self.assertEqual((answer["announcements"], answer["grouped_announcements"]), ([], {}))
			self.assertEqual(answer["stats"], {"total": 0})
			self.assertEqual(frappe.local.message_log, [])  # the query's refusal is taken back
			site.log_error.assert_not_called()  # a widget that polls writes no Error Log
			self.assertEqual(site.db.queries, [])  # refused before any SQL

	def test_a_user_with_one_shared_lot_sees_only_it(self):
		with ListFramework({}, shared=["LOT-2"]) as site:
			self.assertEqual(lots_in(widget_api.get_running_batch_announcements()), ["LOT-2"])
			self.assertEqual(frappe.local.message_log, [])
			site.log_error.assert_not_called()

	def test_the_query_is_the_permission_aware_one(self):
		with (
			ListFramework({}, shared=["LOT-2"]),
			mock.patch.object(frappe, "get_list", wraps=frappe.get_list) as asked,
		):
			widget_api.get_running_batch_announcements()
			self.assertEqual(asked.call_args.args, ("Batch AMB",))
			self.assertNotIn("ignore_permissions", asked.call_args.kwargs)

	def test_an_earlier_message_is_kept(self):
		with ListFramework({}):
			frappe.local.message_log.append({"message": "earlier"})
			widget_api.get_running_batch_announcements()
			self.assertEqual(frappe.local.message_log, [{"message": "earlier"}])


class TestNavbarAnnouncementsOnlyReadableLots(unittest.TestCase):
	"""Item B.7, `amb_w_tds.amb_w_tds.api.batch_api.get_running_batch_announcements` (Batch Announcement rows that
	name a lot record in `batch_reference`)."""

	def test_a_reader_sees_them_all(self):
		with ListFramework({"Batch AMB": 1}):
			answer = navbar_api.get_running_batch_announcements()
			self.assertEqual([a.batch_reference for a in answer], ["LOT-1", "LOT-2", None])
			self.assertEqual(frappe.local.message_log, [])

	def test_a_user_without_lot_read_sees_no_lot_record(self):
		with ListFramework({"COA AMB": 1}) as site:
			answer = navbar_api.get_running_batch_announcements()
			self.assertEqual([a.batch_reference for a in answer], [None])  # the one that names no lot stays
			self.assertEqual(frappe.local.message_log, [])
			site.log_error.assert_not_called()

	def test_a_user_with_one_shared_lot_sees_only_its_announcement(self):
		with ListFramework({}, shared=["LOT-2"]):
			answer = navbar_api.get_running_batch_announcements()
			self.assertEqual([a.batch_reference for a in answer], ["LOT-2", None])

	def test_without_companies_still_only_readable(self):
		with ListFramework({}, shared=["LOT-1"]):
			answer = navbar_api.get_running_batch_announcements(include_companies=False)
			self.assertEqual([a.batch_reference for a in answer], ["LOT-1", None])
			self.assertNotIn("company", answer[0])
