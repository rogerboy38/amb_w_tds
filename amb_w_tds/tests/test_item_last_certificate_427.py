"""TASKS-427 item B.5 (decision 469), DB-free: the Item's three last-certificate fields.

The final approval of a customer certificate (COA AMB) writes them on the certificate's Item; a Reject or a cancel
restores them from the newest other approved certificate of that Item, or empties them. The module is run as the framework runs it (its doc events, with the document) against a stand-in
site that holds Items and certificates in memory."""

import csv
import importlib
import inspect
import json
import os
import types
import unittest
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds import item_last_certificate as last

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
STATE = rules.STATE_FIELD["COA AMB"]
SHARED = rules.SHARED_STATE["COA AMB"]
EMPTY = {"last_coa_date": None, "last_coa_result": None, "last_coa_reference": None}


class Certificate(dict):
	"""What the rules read of a certificate during a save: its values, and the document stored before."""

	def __init__(self, before=None, new=False, **values):
		super().__init__(values)
		self._before, self._new = before, new

	def __getattr__(self, key):
		try:
			return self[key]
		except KeyError:
			raise AttributeError(key)

	def is_new(self):
		return self._new

	def get_doc_before_save(self):
		return self._before


class Site:
	"""Items and customer certificates in memory, and what the module asks of the framework."""

	def __init__(self, meta_fields=last.FIELDS, columns=last.FIELDS):
		self.items = {"ITEM-1": dict(EMPTY), "ITEM-2": dict(EMPTY)}
		self.certificates = {}
		self.meta_fields, self.columns = meta_fields, columns
		self.writes, self.queries = [], []
		self.log_error = mock.Mock()
		self.db = types.SimpleNamespace(
			has_column=lambda doctype, column: doctype == "Item" and column in self.columns,
			get_value=self.get_value,
			set_value=self.set_value,
		)

	def get_meta(self, doctype):
		assert doctype == "Item", doctype
		return types.SimpleNamespace(has_field=lambda f: f in self.meta_fields)

	def get_value(self, doctype, name, fields, as_dict=False):
		assert doctype == "Item" and as_dict, (doctype, as_dict)
		item = self.items.get(name)
		return frappe._dict({f: item.get(f) for f in fields}) if item is not None else None

	def set_value(self, doctype, name, values, **kw):
		assert doctype == "Item", doctype
		self.writes.append((name, dict(values), kw))
		self.items[name].update(values)

	def get_all(self, doctype, filters=None, fields=None, **kw):
		assert doctype == "COA AMB", doctype
		self.queries.append(dict(filters))
		found = []
		for row in self.certificates.values():
			for key, wanted in filters.items():
				if isinstance(wanted, list):
					assert wanted[0] == "!=", wanted
					if row.get(key) == wanted[1]:
						break
				elif row.get(key) != wanted:
					break
			else:
				found.append(frappe._dict({f: row.get(f) for f in fields}))
		return found

	# what a user does, as the events the framework then runs
	def store(self, name, state, docstatus=0, item="ITEM-1", date=None, result="Pass", modified=None):
		self.certificates[name] = dict(
			doctype="COA AMB",
			name=name,
			product_item=item,
			docstatus=docstatus,
			approval_date=date,
			overall_result=result,
			modified=modified or f"{date or '2026-01-01'} 10:00:00",
			**{STATE: state},
		)
		return self.certificates[name]

	def run(self, event, name, before=None, doctype="COA AMB"):
		doc = Certificate(before=Certificate(**before) if before else None, **self.certificates[name])
		for document in (doc, doc._before):
			if document is not None:
				# the same certificate as another type: that type's own state field carries the state
				document.update({"doctype": doctype, rules.STATE_FIELD[doctype]: document[STATE]})
		with (
			mock.patch.object(last, "frappe", self),
			mock.patch.object(last, "nowdate", lambda: "2026-12-01"),
		):
			getattr(last, event)(doc, event)

	def approve(self, name, date, **kw):
		before = dict(self.store(name, "Pending Supervisor", date=None, **kw))
		self.store(name, rules.APPROVED, date=date, **kw)
		self.run("on_update", name, before)

	def share(self, name):
		before = dict(self.certificates[name])
		self.certificates[name].update({STATE: SHARED, "docstatus": 1})
		self.run("on_update", name, before)

	def reject(self, name):
		before = dict(self.certificates[name])
		self.certificates[name].update({STATE: "Draft", "approval_date": None})
		self.run("on_update", name, before)

	def cancel(self, name):
		before = dict(self.certificates[name])
		self.certificates[name].update({STATE: "Cancelled", "docstatus": 2})
		self.run("on_cancel", name, before)


def shown(name, date, result="Pass"):
	return {"last_coa_date": date, "last_coa_result": result, "last_coa_reference": name}


class TestTheFinalApprovalWritesTheItem(unittest.TestCase):
	def test_the_three_fields_are_the_certificates_date_result_and_name(self):
		site = Site()
		site.approve("COA-1", "2026-11-20")
		self.assertEqual(site.items["ITEM-1"], shown("COA-1", "2026-11-20"))
		self.assertEqual(site.items["ITEM-2"], EMPTY)

	def test_it_is_one_write_that_saves_no_item_and_moves_no_timestamp(self):
		site = Site()
		site.approve("COA-1", "2026-11-20", result="Partial")
		self.assertEqual(
			site.writes, [("ITEM-1", shown("COA-1", "2026-11-20", "Partial"), {"update_modified": False})]
		)

	def test_a_later_approval_takes_the_place_of_an_earlier_one(self):
		site = Site()
		site.approve("COA-1", "2026-11-20")
		site.approve("COA-2", "2026-11-25", result="Fail")
		self.assertEqual(site.items["ITEM-1"], shown("COA-2", "2026-11-25", "Fail"))

	def test_no_write_when_the_item_already_shows_it(self):
		site = Site()
		site.items["ITEM-1"] = shown("COA-1", "2026-11-20")
		site.approve("COA-1", "2026-11-20")
		self.assertEqual(site.writes, [])

	def test_without_an_approval_date_the_date_is_today(self):
		site = Site()
		site.approve("COA-1", None)
		self.assertEqual(site.items["ITEM-1"], shown("COA-1", "2026-12-01"))

	def test_a_save_that_is_not_the_approval_writes_nothing(self):
		site = Site()
		site.store("COA-1", "Draft")
		site.run("on_update", "COA-1", dict(site.certificates["COA-1"]))  # a draft save
		site.approve("COA-2", "2026-11-20", item="ITEM-2")
		writes = list(site.writes)
		site.run(
			"on_update", "COA-2", dict(site.certificates["COA-2"])
		)  # an Approved certificate saved again
		site.share("COA-2")  # the share: a submit, no approval
		self.assertEqual(site.writes, writes)
		self.assertEqual(site.items["ITEM-1"], EMPTY)


class TestACancelRestoresThePreviousApprovedCertificate(unittest.TestCase):
	def two(self):
		site = Site()
		site.approve("COA-1", "2026-11-20")
		site.share("COA-1")
		site.approve("COA-2", "2026-11-25", result="Partial")
		site.share("COA-2")
		self.assertEqual(site.items["ITEM-1"], shown("COA-2", "2026-11-25", "Partial"))
		return site

	def test_approve_two_cancel_the_newer_the_older_shows(self):
		site = self.two()
		site.cancel("COA-2")
		self.assertEqual(site.items["ITEM-1"], shown("COA-1", "2026-11-20"))

	def test_cancel_the_only_one_the_fields_are_empty(self):
		site = Site()
		site.approve("COA-1", "2026-11-20")
		site.share("COA-1")
		site.cancel("COA-1")
		self.assertEqual(site.items["ITEM-1"], EMPTY)
		self.assertEqual(site.writes[-1], ("ITEM-1", EMPTY, {"update_modified": False}))

	def test_cancel_both_the_fields_are_empty(self):
		site = self.two()
		site.cancel("COA-2")
		site.cancel("COA-1")
		self.assertEqual(site.items["ITEM-1"], EMPTY)

	def test_cancel_the_older_the_newer_stays_and_nothing_is_written(self):
		site = self.two()
		writes = list(site.writes)
		site.cancel("COA-1")
		self.assertEqual(site.items["ITEM-1"], shown("COA-2", "2026-11-25", "Partial"))
		self.assertEqual(site.writes, writes)

	def test_no_error_log_at_a_cancel(self):
		site = self.two()
		site.cancel("COA-2")
		site.cancel("COA-1")
		site.log_error.assert_not_called()
		self.assertNotIn("log_error", inspect.getsource(last))

	def test_the_cancelled_certificate_itself_never_comes_back(self):
		site = self.two()
		site.cancel("COA-2")
		self.assertTrue(all(q.get("name") == ["!=", "COA-2"] for q in site.queries))
		self.assertEqual(
			{(q[STATE], q["docstatus"]) for q in site.queries}, {(rules.APPROVED, 0), (SHARED, 1)}
		)

	def test_only_certificates_of_the_same_item_count(self):
		site = Site()
		site.approve("COA-9", "2026-11-28", item="ITEM-2")
		site.approve("COA-1", "2026-11-20")
		site.share("COA-1")
		site.cancel("COA-1")
		self.assertEqual(site.items["ITEM-1"], EMPTY)
		self.assertEqual(site.items["ITEM-2"], shown("COA-9", "2026-11-28"))


class TestAWithdrawalByRejectRestoresToo(unittest.TestCase):
	"""The Reject takes an Approved certificate (not shared yet) back to Draft: the other way a release is withdrawn."""

	def test_reject_the_newer_the_older_shows(self):
		site = Site()
		site.approve("COA-1", "2026-11-20")
		site.share("COA-1")
		site.approve("COA-2", "2026-11-25")
		site.reject("COA-2")
		self.assertEqual(site.items["ITEM-1"], shown("COA-1", "2026-11-20"))

	def test_reject_the_only_one_the_fields_are_empty(self):
		site = Site()
		site.approve("COA-1", "2026-11-20")
		site.reject("COA-1")
		self.assertEqual(site.items["ITEM-1"], EMPTY)

	def test_approved_again_after_a_reject_it_shows_again(self):
		site = Site()
		site.approve("COA-1", "2026-11-20")
		site.reject("COA-1")
		site.approve("COA-1", "2026-11-27")
		self.assertEqual(site.items["ITEM-1"], shown("COA-1", "2026-11-27"))

	def test_the_item_is_the_one_named_when_it_was_approved(self):
		site = Site()
		site.approve("COA-1", "2026-11-20")
		before = dict(site.certificates["COA-1"])
		site.certificates["COA-1"].update({STATE: "Draft", "product_item": "ITEM-2"})
		site.run("on_update", "COA-1", before)
		self.assertEqual(site.items["ITEM-1"], EMPTY)
		self.assertEqual(site.items["ITEM-2"], EMPTY)


class TestNewest(unittest.TestCase):
	def newest(self, *stored):
		site = Site()
		for values in stored:
			site.store(**values)
		with mock.patch.object(last, "frappe", site):
			return [row.name for row in last.approved_certificates("ITEM-1", excluding="COA-X")]

	def test_the_latest_approval_date_first(self):
		self.assertEqual(
			self.newest(
				dict(name="COA-1", state=rules.APPROVED, date="2026-11-20", modified="2026-11-30 09:00:00"),
				dict(
					name="COA-2", state=SHARED, docstatus=1, date="2026-11-25", modified="2026-11-25 09:00:00"
				),
				dict(name="COA-3", state=rules.APPROVED, date="2026-11-22", modified="2026-11-29 09:00:00"),
			),
			["COA-2", "COA-3", "COA-1"],
		)

	def test_on_one_day_the_one_saved_last_then_the_name(self):
		self.assertEqual(
			self.newest(
				dict(name="COA-1", state=rules.APPROVED, date="2026-11-20", modified="2026-11-20 09:00:00"),
				dict(name="COA-2", state=rules.APPROVED, date="2026-11-20", modified="2026-11-20 11:00:00"),
				dict(name="COA-3", state=rules.APPROVED, date="2026-11-20", modified="2026-11-20 09:00:00"),
			),
			["COA-2", "COA-3", "COA-1"],
		)

	def test_only_approved_and_shared_certificates_are_approved(self):
		self.assertEqual(
			self.newest(
				dict(name="COA-1", state="Draft", date="2026-11-28"),
				dict(name="COA-2", state="Pending Supervisor", date="2026-11-28"),
				dict(name="COA-3", state="Cancelled", docstatus=2, date="2026-11-28"),
				dict(
					name="COA-4", state=SHARED, docstatus=2, date="2026-11-28"
				),  # cancelled outside the workflow
				dict(
					name="COA-5", state=rules.APPROVED, docstatus=1, date="2026-11-28"
				),  # no such certificate
				dict(name="COA-6", state=SHARED, docstatus=1, date="2026-11-10"),
				dict(name="COA-7", state=rules.APPROVED, date="2026-11-12"),
				dict(name="COA-X", state=rules.APPROVED, date="2026-11-30"),  # the one excluded
				dict(name="COA-8", state=rules.APPROVED, date="2026-11-29", item="ITEM-2"),
			),
			["COA-7", "COA-6"],
		)


class TestNothingIsDoneAtADelete(unittest.TestCase):
	"""Review of TASKS-427, finding 5: there is no `on_trash` event, and none is needed."""

	def test_the_controller_refuses_the_delete_of_the_only_certificate_a_delete_could_leave_on_its_item(self):
		"""An Approved certificate (not submitted) is the only one that is on its Item and that the framework would
		delete. The customer certificate's own `on_trash`, the first thing a delete runs, refuses it; every other
		certificate that passes it is not on its Item."""
		from amb_w_tds.amb_w_tds.doctype.coa_amb import coa_amb as amb
		from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2 as amb2

		def trash(state, docstatus):
			d = type("D", (), {"doctype": "COA AMB", "name": "COA-2", "docstatus": docstatus})()
			d.get = lambda key: state if key == STATE else None
			with (
				mock.patch.object(amb2, "_", lambda text: text),
				mock.patch.object(amb2.frappe, "throw", side_effect=frappe.ValidationError) as throw,
			):
				try:
					amb.COAAMB.on_trash(d)
				except frappe.ValidationError:
					return throw.call_args.args[0].format("COA-2", state)
			return None

		self.assertEqual(
			trash(rules.APPROVED, 0),
			"COA COA-2 is Approved: it cannot be deleted. A Quality Manager must Reject it to Draft first.",
		)
		site = Site()
		site.approve("COA-1", "2026-11-20")
		site.approve("COA-2", "2026-11-25")
		self.assertEqual(site.items["ITEM-1"]["last_coa_reference"], "COA-2")  # so it stays, and stays right
		# what the controller lets through is not on its Item: back in Draft (the Reject restored the Item) ...
		site.reject("COA-2")
		self.assertIsNone(trash("Draft", 0))
		self.assertEqual(site.items["ITEM-1"], shown("COA-1", "2026-11-20"))
		# ... or cancelled (the cancel restored the Item)
		site.share("COA-1")
		site.cancel("COA-1")
		self.assertIsNone(trash("Cancelled", 2))
		self.assertEqual(site.items["ITEM-1"], EMPTY)
		# and the module and the hooks carry no delete event
		self.assertFalse(hasattr(last, "on_trash"))
		# TASKS-433 item C.6: the delete event that is registered since then is the rule "Sales may only share"; it
		# reads the user and the workflow and touches no Item
		self.assertEqual(
			importlib.import_module("amb_w_tds.hooks").doc_events["COA AMB"].get("on_trash", []),
			["amb_w_tds.sales_only_shares.refuse"],
		)


class TestNothingToWriteOn(unittest.TestCase):
	"""Skipped silently: no exception (the approval or the cancel goes on), no write, no Error Log."""

	def both(self, site, item="ITEM-1"):
		site.store("COA-0", SHARED, docstatus=1, item=item, date="2026-11-01")
		site.approve("COA-1", "2026-11-20", item=item)
		site.share("COA-1")
		site.cancel("COA-1")
		site.store("COA-2", rules.APPROVED, item=item, date="2026-11-21")
		site.reject("COA-2")
		self.assertEqual(site.writes, [])
		site.log_error.assert_not_called()

	def test_the_site_does_not_have_the_fields_yet(self):
		for missing in last.FIELDS:
			present = tuple(f for f in last.FIELDS if f != missing)
			for site in (Site(meta_fields=present), Site(columns=present), Site(meta_fields=(), columns=())):
				with self.subTest(missing=missing):
					self.both(site)
					self.assertEqual(site.queries, [])  # nor is any certificate read

	def test_the_certificate_names_no_product(self):
		for nothing in (None, ""):
			self.both(Site(), item=nothing)

	def test_the_item_does_not_exist(self):
		site = Site()
		self.both(site, item="ITEM-GONE")
		self.assertNotIn("ITEM-GONE", site.items)

	def test_any_other_error_is_not_swallowed(self):
		"""A fault of the database fails the approval with it (as the lot write does): nothing is caught."""
		site = Site()
		site.db.set_value = mock.Mock(side_effect=RuntimeError("the database said no"))
		with self.assertRaises(RuntimeError):
			site.approve("COA-1", "2026-11-20")
		source = inspect.getsource(last)
		self.assertNotIn("except", source.split('"""', 2)[2])


class TestTheInternalCertificateWritesNothing(unittest.TestCase):
	def test_no_event_of_coa_amb2_touches_the_item(self):
		site = Site()
		site.store("COA2-1", rules.APPROVED, date="2026-11-20")
		before = dict(site.certificates["COA2-1"], **{STATE: "Pending Supervisor"})
		for event in ("on_update", "on_cancel"):
			site.run(event, "COA2-1", before, doctype="COA AMB2")
		self.assertEqual((site.writes, site.queries), ([], []))
		self.assertEqual(site.items["ITEM-1"], EMPTY)

	def test_only_the_customer_certificate_is_hooked(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		for event in ("on_update", "on_cancel"):
			path = f"amb_w_tds.item_last_certificate.{event}"
			# first of the steps that write; before it only a rule that refuses (TASKS-433 item C.6, at the cancel)
			steps = [
				p for p in hooks.doc_events["COA AMB"][event] if p != "amb_w_tds.sales_only_shares.refuse"
			]
			self.assertEqual(steps[0], path)
			self.assertNotIn(path, hooks.doc_events["COA AMB2"].get(event, []))


class Item(dict):
	"""What `keep_stored` reads and sets of an Item that is being saved."""

	def __init__(self, name="ITEM-1", new=False, doctype="Item", **values):
		super().__init__(values)
		self.name, self.doctype, self._new = name, doctype, new

	def is_new(self):
		return self._new

	def set(self, key, value):
		self[key] = value


class TestASaveOfTheItemNeverChangesTheThreeFields(unittest.TestCase):
	"""Review of TASKS-427, finding 1: the approval and the cancel leave the Item's `modified` alone, so a form opened
	before them saves without a conflict; what it carries for the three fields is not what is stored."""

	def save(self, site, item):
		reads = []
		get_value = site.db.get_value
		site.db.get_value = lambda *a, **kw: reads.append((a, kw)) or get_value(*a, **kw)
		writes = list(site.writes)
		with mock.patch.object(last, "frappe", site):
			last.keep_stored(item, "before_validate")
		site.db.get_value = get_value
		self.assertEqual(site.writes, writes)  # the event sets the document; it writes nothing itself
		return reads

	def test_a_form_opened_before_a_cancel_does_not_bring_the_cancelled_certificate_back(self):
		site = Site()
		site.approve("COA-1", "2026-11-20")
		site.share("COA-1")
		form = Item(item_name="Opened before the cancel", **site.items["ITEM-1"])
		site.cancel("COA-1")
		self.assertEqual(site.items["ITEM-1"], EMPTY)
		self.save(site, form)
		self.assertEqual(form, dict(EMPTY, item_name="Opened before the cancel"))

	def test_a_form_opened_before_an_approval_does_not_bring_the_older_certificate_back(self):
		site = Site()
		site.approve("COA-1", "2026-11-20")
		form = Item(**site.items["ITEM-1"])
		site.approve("COA-2", "2026-11-25", result="Fail")
		self.save(site, form)
		self.assertEqual(form, shown("COA-2", "2026-11-25", "Fail"))

	def test_values_typed_by_an_api_client_are_not_taken(self):
		site = Site()
		site.approve("COA-1", "2026-11-20")
		for sent in (shown("COA-9", "2020-01-01", "Fail"), dict(EMPTY), {}, {"last_coa_result": "Fail"}):
			with self.subTest(sent=sent):
				item = Item(**sent)
				self.save(site, item)
				self.assertEqual(item, shown("COA-1", "2026-11-20"))

	def test_it_is_one_read_of_the_three_columns(self):
		site = Site()
		site.approve("COA-1", "2026-11-20")
		reads = self.save(site, Item(**EMPTY))
		self.assertEqual(reads, [(("Item", "ITEM-1", list(last.FIELDS)), {"as_dict": True})])
		self.assertEqual(site.queries, [])  # no certificate is read

	def test_a_new_item_starts_with_the_three_empty_whatever_was_sent(self):
		site = Site()
		site.approve("COA-1", "2026-11-20")
		# also when it is sent under the name of an Item that exists: nothing stored is read for a new Item
		for name in ("ITEM-NEW", "ITEM-1"):
			item = Item(name=name, new=True, item_name="New", **shown("COA-1", "2026-11-20"))
			self.assertEqual(self.save(site, item), [])
			self.assertEqual(item, dict(EMPTY, item_name="New"))

	def test_an_item_that_is_not_stored_gets_the_three_empty(self):
		site = Site()
		item = Item(name="ITEM-GONE", **shown("COA-1", "2026-11-20"))
		self.save(site, item)
		self.assertEqual(item, EMPTY)

	def test_a_site_without_the_fields_is_left_alone(self):
		sent = shown("COA-9", "2020-01-01")
		for missing in last.FIELDS:
			present = tuple(f for f in last.FIELDS if f != missing)
			for site in (Site(meta_fields=present), Site(columns=present), Site(meta_fields=(), columns=())):
				for new in (False, True):
					with self.subTest(missing=missing, new=new):
						item = Item(new=new, **sent)
						self.assertEqual(self.save(site, item), [])
						self.assertEqual(item, sent)

	def test_a_document_of_another_type_is_not_touched(self):
		site = Site()
		item = Item(doctype="Item Group", **shown("COA-9", "2020-01-01"))
		self.assertEqual(self.save(site, item), [])
		self.assertEqual(item, shown("COA-9", "2020-01-01"))

	def test_the_certificates_own_write_still_reaches_the_item_and_saves_none(self):
		"""The writer is `db.set_value`: no Item document, so no doc event of Item stands in its way."""
		site = Site()
		with mock.patch.object(last, "keep_stored", side_effect=AssertionError("no Item is saved")):
			site.approve("COA-1", "2026-11-20")
		self.assertEqual(site.items["ITEM-1"], shown("COA-1", "2026-11-20"))
		self.assertEqual(site.writes[-1][2], {"update_modified": False})

	def test_the_event_is_before_validate_of_item(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		# first at `before_validate`; after it, the rule of the review of TASKS-433 (second read), finding 1, at its
		# three events (no row of a certificate taken by a save of an Item)
		taking = "amb_w_tds.certificate_rows.refuse_taking_rows"
		self.assertEqual(
			hooks.doc_events["Item"]["before_validate"],
			["amb_w_tds.item_last_certificate.keep_stored", taking],
		)
		self.assertEqual(
			list(hooks.doc_events["Item"]),
			["before_insert", "before_validate", "before_update_after_submit", "before_cancel"],
		)
		self.assertEqual(hooks.doc_events["Item"]["before_update_after_submit"], [taking])
		self.assertEqual(hooks.doc_events["Item"]["before_cancel"], [taking])

	def test_the_framework_runs_that_event_also_when_validation_is_skipped(self):
		"""The framework's own `run_before_save_methods`, run on a stand-in document: `before_validate` is run for a
		save and for a submit before `ignore_validate` is looked at; `validate` is not run under that flag."""
		from frappe.model.document import Document

		for action in ("save", "submit"):
			for ignore in (True, False):
				ran = []
				doc = types.SimpleNamespace(
					_action=action,
					flags=frappe._dict(ignore_validate=ignore),
					reset_seen=lambda: None,
					run_method=lambda method, *a, _ran=ran, **kw: _ran.append(method),
					set_title_field=lambda: None,
					meta=types.SimpleNamespace(title_field=None, istable=0),
				)
				try:
					Document.run_before_save_methods(doc)
				except AttributeError:
					pass  # what the framework does after the methods (titles) is not this test's business
				with self.subTest(action=action, ignore=ignore):
					self.assertEqual(ran[0], "before_validate")
					self.assertEqual("validate" in ran, not ignore)


def _json(*parts):
	with open(os.path.join(PKG, *parts), encoding="utf8") as f:
		return json.load(f)


class TestTheFixture(unittest.TestCase):
	def setUp(self):
		self.fields = {
			row["fieldname"]: row for row in _json("fixtures", "custom_field.json") if row["dt"] == "Item"
		}

	def test_the_three_fields_are_shipped_read_only_and_not_copied(self):
		expected = {"last_coa_date": "Date", "last_coa_result": "Select", "last_coa_reference": "Link"}
		for fieldname, fieldtype in expected.items():
			row = self.fields[fieldname]
			self.assertEqual(
				(row["name"], row["fieldtype"], row["read_only"], row["no_copy"], row["reqd"], row["hidden"]),
				(f"Item-{fieldname}", fieldtype, 1, 1, 0, 0),
			)
		self.assertEqual(tuple(expected), last.FIELDS)
		self.assertEqual(self.fields["last_coa_reference"]["options"], last.CERTIFICATE)

	def test_the_result_has_the_options_of_the_certificates_result(self):
		certificate = {
			row["fieldname"]: row
			for row in _json("amb_w_tds", "doctype", "coa_amb", "coa_amb.json")["fields"]
		}
		options = self.fields["last_coa_result"]["options"].split("\n")
		self.assertEqual(options[0], "")  # empty: no certificate
		self.assertEqual(options[1:], certificate["overall_result"]["options"].split("\n"))

	def test_they_sit_in_a_collapsed_section_of_their_own_in_this_order(self):
		section = self.fields["last_coa_section"]
		self.assertEqual(
			(section["fieldtype"], section["collapsible"], section["name"]),
			("Section Break", 1, "Item-last_coa_section"),
		)
		self.assertFalse(section["collapsible_depends_on"])
		chain = ["last_coa_section", "last_coa_date", "last_coa_result", "last_coa_reference"]
		self.assertEqual([self.fields[f]["insert_after"] for f in chain[1:]], chain[:-1])
		# the section follows a field that ERPNext's Item has
		erpnext_item = "/home/frappe/frappe-bench/apps/erpnext/erpnext/stock/doctype/item/item.json"
		if os.path.exists(erpnext_item):
			with open(erpnext_item, encoding="utf8") as f:
				self.assertIn(section["insert_after"], json.load(f)["field_order"])

	def test_the_fixture_filter_takes_item(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		self.assertIn("Item", hooks._AMB_W_TDS_DOCTYPES)
		custom_field = next(
			f for f in hooks.fixtures if isinstance(f, dict) and f.get("doctype") == "Custom Field"
		)
		self.assertIn(["dt", "in", hooks._AMB_W_TDS_DOCTYPES], custom_field["or_filters"])

	def test_the_labels_and_descriptions_are_in_spanish(self):
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf8", newline="") as f:
			spanish = {line[0]: line[1] for line in csv.reader(f) if len(line) > 1}
		for fieldname in ("last_coa_section", *last.FIELDS):
			for text in (self.fields[fieldname]["label"], self.fields[fieldname]["description"]):
				if text:
					self.assertTrue(spanish.get(text), text)


if __name__ == "__main__":
	unittest.main()
