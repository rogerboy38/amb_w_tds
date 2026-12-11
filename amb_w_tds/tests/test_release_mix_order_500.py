"""TASKS-500 item A4, DB-free: a released formula makes its own draft Mix Work Order behind its own switch, and
`simulate_blend` asks write, keeps the measurements already entered and saves under the user's own rights.

The site is a stand-in (`Site`) that knows only the calls `formulation/mix_order.py` makes. The release right and
the write asked by `simulate_blend` are also proven with Frappe's REAL permission code (`frappe.has_permission`,
`frappe.permissions.has_permission`, `Document.check_permission`) over stand-in role rights, as
`test_permission_messages_taken_back_444.py` does."""

import json
import os
import types
import unittest
from unittest import mock

import frappe
import frappe.permissions as perms

from amb_w_tds.amb_w_tds.doctype.bom_formula.bom_formula import BOMFormula
from amb_w_tds.formulation import mix_order as mo

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_MISSING = object()
USER = "planner.p"
BOM = "BOM-TEST-ITEM-001"
NEW_WO = "WO-TEST-0001"
#: the function itself, kept before any test patches the module's name
MAKE_MIX_ORDER = mo.make_mix_order


def same(s, *args, **kwargs):
	return s


class FakeWorkOrder(frappe._dict):
	"""A new Work Order: it records its insert and refuses a submit."""

	def __init__(self, site):
		super().__init__(doctype="Work Order", name=None, docstatus=0, flags=frappe._dict())
		self._site = site

	def set(self, key, value):
		self[key] = value

	def insert(self, *a, **k):
		self._site.inserted.append(dict(self, ignore_permissions=self.flags.ignore_permissions))
		if self._site.insert_raises:
			frappe.local.message_log.append({"message": "the framework's own message"})
			if isinstance(self._site.insert_raises, frappe.PermissionError):
				# as Document.raise_no_permission_to does
				frappe.flags.error_message = "You need the 'create' permission on Work Order."
			raise self._site.insert_raises
		self.name = NEW_WO
		return self

	def submit(self, *a, **k):
		raise AssertionError("the Mix order must never be submitted")


def draft(bom=BOM, item="TEST-ITEM", docstatus=0):
	"""A stored Work Order as `recorded_order` reads it."""
	return {"docstatus": docstatus, "bom_no": bom, "production_item": item}


def sales_order(
	items=("TEST-ITEM",), status="To Deliver and Bill", docstatus=1, skip=0, bundles=None, packed=()
):
	"""A stored Sales Order: its line items, the Product Bundle items of a line item, its Packed Items."""
	return {
		"status": status,
		"docstatus": docstatus,
		"skip_delivery_note": skip,
		"items": list(items),
		"bundles": dict(bundles or {}),
		"packed": list(packed),
	}


def formula(**values):
	doc = frappe._dict(
		name="FORMULA-T1",
		doctype="BOM Formula",
		product_sku="TEST-ITEM",
		batch_size_kg=500,
		sales_order=None,
		work_order=None,
		flags=frappe._dict(),
	)
	doc.update(values)
	return doc


class Site:
	"""The calls mix_order makes, answered from the arguments. Anything else is the real framework (and fails
	without a site)."""

	def __init__(
		self,
		switch=1,
		has_switch=True,
		write=True,
		roles=("Marketing Manager",),
		workflow=True,
		work_orders=None,
		plan_orders=(),
		installed=("frappe", "erpnext", "amb_w_tds", "rnd_warehouse_management"),
		module="present",
		wo_fields=("production_plant_amb", "custom_plant_code"),
		plants=({"name": "1 (Mix)", "production_plant_id": "1", "production_plant_name": "Mix"},),
		defaults_set=("source_warehouse", "wip_warehouse", "fg_warehouse", "project"),
		insert_raises=None,
		sales_orders=None,
	):
		self.switch, self.has_switch, self.write, self.roles = switch, has_switch, write, roles
		self.workflow, self.work_orders, self.plan_orders = (
			workflow,
			dict(work_orders or {}),
			list(plan_orders),
		)
		self.installed, self.module, self.wo_fields, self.plants = installed, module, wo_fields, plants
		self.defaults_set, self.insert_raises = defaults_set, insert_raises
		self.calls, self.comments, self.said, self.inserted, self.queries = [], [], [], [], []
		self.savepoints, self.rollbacks, self.defaults_calls = [], [], []
		self.sales_orders = {"SO-TEST-1": sales_order()} if sales_orders is None else sales_orders

	# -- the framework calls --
	def get_meta(self, doctype):
		self.calls.append(("get_meta", doctype))
		fields = {mo.SETTINGS: (mo.SWITCH,) if self.has_switch else (), mo.WORK_ORDER: self.wo_fields}[
			doctype
		]
		return types.SimpleNamespace(has_field=lambda f: f in fields)

	def get_single_value(self, doctype, field):
		self.calls.append(("get_single_value", doctype, field))
		return self.switch

	def get_value(self, doctype, name, field, as_dict=False):
		self.calls.append(("get_value", doctype, name, field))
		if doctype == "BOM":
			return "Test Company"
		stored = {mo.WORK_ORDER: self.work_orders, "Sales Order": self.sales_orders}[doctype].get(name)
		assert as_dict
		return frappe._dict({f: stored[f] for f in field}) if stored else None

	def get_values(self, doctype, filters, field):
		self.queries.append((doctype, filters))
		if doctype == "Sales Order Item":
			return [(i,) for i in self.sales_orders[filters["parent"]]["items"]]
		if doctype == "Product Bundle Item":
			assert filters["parent"][0] == "in"
			return [
				(f"{parent}-{item}",)
				for so in self.sales_orders.values()
				for parent, items in so["bundles"].items()
				for item in items
				if parent in filters["parent"][1] and item == filters["item_code"]
			]
		if doctype == "Packed Item":
			so = self.sales_orders[filters["parent"]]
			return [(parent,) for parent, item in so["packed"] if item == filters["item_code"]]
		raise AssertionError(doctype)

	def has_permission(self, doctype, ptype, doc=None, user=None, **k):
		self.calls.append(("has_permission", doctype, ptype, doc.name, user))
		return self.write

	def get_roles(self, user=None):
		return list(self.roles)

	def get_workflow_name(self, doctype):
		return "BOM Formula Aprobación" if self.workflow else None

	def get_cached_doc(self, doctype, name):
		assert doctype == "Workflow", doctype
		rows = [
			("Autorizado", "Liberado", "Marketing Manager"),
			("Autorizado", "Rechazado", "Marketing Manager"),
			# a row OUT of Autorizado to another state: only Autorizado -> Liberado is the release
			("Autorizado", "Rechazado", "Quality Engineer"),
			("En Revisión", "Autorizado", "Quality Manager"),
			# a row INTO Liberado from another state: only Autorizado -> Liberado is the release
			("Borrador", "Liberado", "Quality Manager"),
		]
		return frappe._dict(transitions=[frappe._dict(state=a, next_state=b, allowed=r) for a, b, r in rows])

	def get_all(self, doctype, filters=None, fields=None, pluck=None, order_by=None):
		self.queries.append((doctype, filters))
		if doctype == mo.WORK_ORDER:
			return list(self.plan_orders)
		if doctype == mo.PLANT_DOCTYPE:
			return [frappe._dict(p) for p in self.plants]
		raise AssertionError(doctype)

	def get_installed_apps(self):
		return list(self.installed)

	def import_module(self, name):
		assert name == mo.PLANT_DEFAULTS_MODULE, name
		if self.module == "absent":
			raise ImportError(name)
		if self.module == "no function":
			return types.SimpleNamespace()
		if self.module == "kwargs":
			return types.SimpleNamespace(apply_plant_defaults=self.kwargs_apply_plant_defaults)
		if self.module == "old":
			return types.SimpleNamespace(apply_plant_defaults=self.old_apply_plant_defaults)
		return types.SimpleNamespace(apply_plant_defaults=self.apply_plant_defaults)

	def apply_plant_defaults(self, work_order, reason, plant_code=None):
		# the contract: called on the NEW order, before its insert
		self.defaults_calls.append((work_order.name, reason, dict(work_order), plant_code))
		for f in self.defaults_set:
			work_order[f] = f"<{f}>"
		return list(self.defaults_set)

	def kwargs_apply_plant_defaults(self, work_order, reason, **kwargs):
		# a function that takes any keyword: it accepts plant_code
		self.defaults_calls.append((work_order.name, reason, dict(work_order), kwargs.get("plant_code")))
		return []

	def old_apply_plant_defaults(self, work_order, reason):
		# the warehouse app's function before it took a plant code
		self.defaults_calls.append((work_order.name, reason, dict(work_order), "<no argument>"))
		return []

	def new_doc(self, doctype):
		assert doctype == mo.WORK_ORDER, doctype
		self.calls.append(("new_doc", doctype))
		return FakeWorkOrder(self)

	def comment(self, doctype, name, text):
		self.comments.append((doctype, name, text))

	def msgprint(self, text, **k):
		self.said.append(text)

	def run(self, doc, bom=BOM):
		saved = {k: getattr(frappe.local, k, _MISSING) for k in ("session", "message_log", "flags")}
		frappe.local.session = frappe._dict(user=USER)
		frappe.local.message_log = [{"message": "an earlier message"}]
		frappe.local.flags = frappe._dict()
		db = types.SimpleNamespace(
			get_single_value=self.get_single_value,
			get_value=self.get_value,
			get_values=self.get_values,
			savepoint=lambda name: self.savepoints.append(name),
			rollback=lambda save_point=None: self.rollbacks.append(save_point),
		)
		patches = [
			mock.patch.object(mo.frappe, "get_meta", self.get_meta),
			mock.patch.object(mo.frappe, "db", db),
			mock.patch.object(mo.frappe, "has_permission", self.has_permission),
			mock.patch.object(mo.frappe, "get_roles", self.get_roles),
			mock.patch.object(mo.frappe, "get_cached_doc", self.get_cached_doc),
			mock.patch.object(mo.frappe, "get_all", self.get_all),
			mock.patch.object(mo.frappe, "get_installed_apps", self.get_installed_apps),
			mock.patch.object(mo.frappe, "new_doc", self.new_doc),
			mock.patch.object(mo.frappe, "msgprint", self.msgprint),
			mock.patch("frappe.model.workflow.get_workflow_name", self.get_workflow_name),
			mock.patch.object(mo.importlib, "import_module", self.import_module),
			mock.patch.object(mo, "_comment", self.comment),
			mock.patch.object(mo, "_", side_effect=same),
		]
		for p in patches:
			p.start()
		try:
			result = MAKE_MIX_ORDER(doc, bom)
			self.log_after = list(frappe.local.message_log)
			self.flags_after = dict(frappe.local.flags)
			return result
		finally:
			for p in reversed(patches):
				p.stop()
			for k, v in saved.items():
				if v is _MISSING:
					if hasattr(frappe.local, k):
						delattr(frappe.local, k)
				else:
					setattr(frappe.local, k, v)


class TestSwitchOffChangesNothing(unittest.TestCase):
	"""The switch: Formulation Settings `release_creates_mix_work_order`, default 0."""

	def test_switch_off_reads_the_switch_and_nothing_else(self):
		site = Site(switch=0)
		doc = formula()
		self.assertEqual(site.run(doc), {"path": "off"})
		self.assertEqual(
			site.calls,
			[("get_meta", mo.SETTINGS), ("get_single_value", mo.SETTINGS, mo.SWITCH)],
		)
		self.assertEqual((site.comments, site.said, site.inserted, site.queries), ([], [], [], []))
		self.assertIsNone(doc.work_order)

	def test_a_site_without_the_switch_field_is_off_without_reading_it(self):
		site = Site(has_switch=False, switch=1)
		self.assertEqual(site.run(formula()), {"path": "off"})
		self.assertEqual(site.calls, [("get_meta", mo.SETTINGS)])

	def test_the_switch_ships_off(self):
		path = os.path.join(PKG, "amb_w_tds", "doctype", "formulation_settings", "formulation_settings.json")
		with open(path, encoding="utf8") as f:
			fields = {d["fieldname"]: d for d in json.load(f)["fields"]}
		self.assertEqual(fields[mo.SWITCH]["fieldtype"], "Check")
		self.assertEqual(fields[mo.SWITCH]["default"], "0")
		self.assertNotIn(
			"TASKS-", fields[mo.SWITCH]["description"]
		)  # no planning reference in the user's text


class TestTheReleaseRightComesFirst(unittest.TestCase):
	def test_without_write_on_the_formula_no_order(self):
		site = Site(write=False)
		doc = formula()
		self.assertEqual(site.run(doc), {"path": "refused"})
		self.assertEqual(site.inserted, [])
		self.assertNotIn(("new_doc", mo.WORK_ORDER), site.calls)
		self.assertEqual(site.comments[0][:2], ("BOM Formula", "FORMULA-T1"))
		self.assertIn("does not hold the release right", site.comments[0][2])
		self.assertIsNone(doc.work_order)

	def test_write_without_the_release_role_of_the_workflow_no_order(self):
		site = Site(roles=("Quality Manager",))
		self.assertEqual(site.run(formula()), {"path": "refused"})
		self.assertEqual(site.inserted, [])

	def test_the_right_is_asked_before_anything_is_read(self):
		site = Site(write=False, work_orders={"WO-OLD": draft()})
		site.run(formula(work_order="WO-OLD"))
		self.assertFalse([c for c in site.calls if c[0] == "get_value"])

	def test_a_role_on_another_transition_out_of_autorizado_is_no_release_right(self):
		site = Site(roles=("Quality Engineer",))  # it may reject (Autorizado -> Rechazado), not release
		self.assertEqual(site.run(formula()), {"path": "refused"})

	def test_without_an_active_workflow_write_on_the_formula_is_the_right(self):
		site = Site(workflow=False, roles=())
		self.assertEqual(site.run(formula())["path"], "created")

	def test_the_user_needs_no_work_order_right(self):
		site = Site()
		site.run(formula())
		self.assertEqual([c[1:3] for c in site.calls if c[0] == "has_permission"], [("BOM Formula", "write")])
		self.assertTrue(site.inserted[0]["ignore_permissions"])


class TestTheOrder(unittest.TestCase):
	def test_one_draft_order_with_the_formula_s_values(self):
		site = Site()
		doc = formula(sales_order="SO-TEST-1")
		result = site.run(doc)
		self.assertEqual(result["path"], "created")
		[wo] = site.inserted
		self.assertEqual(
			(
				wo["production_item"],
				wo["bom_no"],
				wo["qty"],
				wo["company"],
				wo["sales_order"],
				wo["docstatus"],
			),
			("TEST-ITEM", BOM, 500.0, "Test Company", "SO-TEST-1", 0),
		)
		# plant Mix on both plant fields the lot app reads
		self.assertEqual((wo["production_plant_amb"], wo["custom_plant_code"]), ("1 (Mix)", "1"))
		self.assertEqual(doc.work_order, NEW_WO)

	def test_without_a_sales_order_the_order_names_none(self):
		site = Site()
		site.run(formula())
		self.assertNotIn("sales_order", site.inserted[0])

	def test_the_plant_defaults_are_called_on_the_new_order_before_its_insert(self):
		site = Site()
		site.run(formula())
		[(name, reason, seen, plant_code)] = site.defaults_calls
		self.assertIsNone(name)  # not inserted yet
		self.assertEqual(plant_code, "Mix")  # the plant is given, not read from the item
		self.assertEqual(seen["production_plant_amb"], "1 (Mix)")  # the plant is set before
		self.assertIn("FORMULA-T1", reason)
		self.assertEqual(
			site.inserted[0]["wip_warehouse"], "<wip_warehouse>"
		)  # the insert carries what it set

	def test_comments_on_both_documents_name_the_user_and_the_right(self):
		site = Site()
		site.run(formula())
		on = {(d, n): t for d, n, t in site.comments}
		self.assertIn(("BOM Formula", "FORMULA-T1"), on)
		self.assertIn(("Work Order", NEW_WO), on)
		for text in on.values():
			self.assertIn(USER, text)
			self.assertIn("release right", text)
			self.assertIn("not submitted or scheduled", text)
		self.assertIn("source_warehouse", on[("Work Order", NEW_WO)])

	def test_no_lot_size_no_order(self):
		site = Site()
		doc = formula(batch_size_kg=0)
		self.assertEqual(site.run(doc), {"path": "no_quantity"})
		self.assertEqual(site.inserted, [])
		self.assertIn("no lot size", site.comments[0][2])


class TestReuse(unittest.TestCase):
	def test_a_draft_of_this_release_is_kept(self):
		site = Site(work_orders={"WO-OLD": draft()})
		doc = formula(work_order="WO-OLD")
		self.assertEqual(site.run(doc), {"path": "reused", "work_order": "WO-OLD"})
		self.assertEqual(site.inserted, [])
		self.assertEqual(doc.work_order, "WO-OLD")

	def test_a_recorded_order_that_does_not_match_is_replaced_and_the_formula_says_why(self):
		cases = (
			# a duplicated formula's order: the original's BOM
			(draft(bom="BOM-OTHER-001"), "its BOM is BOM-OTHER-001, not the released " + BOM),
			(draft(item="OTHER-ITEM"), "its item is OTHER-ITEM, not the formula's TEST-ITEM"),
			(draft(docstatus=1), "it is not a draft"),
			(draft(docstatus=2), "it is not a draft"),
			(None, "it does not exist"),
		)
		for stored, why in cases:
			site = Site(work_orders={"WO-OLD": stored} if stored else {})
			doc = formula(work_order="WO-OLD")
			self.assertEqual(site.run(doc)["path"], "created", why)
			self.assertEqual(doc.work_order, NEW_WO)
			said = [t for d, _n, t in site.comments if d == "BOM Formula" and "WO-OLD" in t]
			self.assertEqual(len(said), 1, why)
			self.assertIn("is not reused: " + why, said[0])

	def test_the_field_is_not_copied_with_the_formula(self):
		path = os.path.join(PKG, "amb_w_tds", "doctype", "bom_formula", "bom_formula.json")
		with open(path, encoding="utf8") as f:
			fields = {d["fieldname"]: d for d in json.load(f)["fields"]}
		self.assertEqual(fields["work_order"].get("no_copy"), 1)


class TestAnOpenOrderOfAPlan(unittest.TestCase):
	def test_no_second_order_and_the_formula_says_so(self):
		site = Site(plan_orders=["WO-PLAN-1"])
		doc = formula(sales_order="SO-TEST-1")
		self.assertEqual(site.run(doc), {"path": "plan_order_open", "open_orders": ["WO-PLAN-1"]})
		self.assertEqual(site.inserted, [])
		self.assertIsNone(doc.work_order)
		[(dt, name, text)] = site.comments
		self.assertEqual((dt, name), ("BOM Formula", "FORMULA-T1"))
		for part in ("WO-PLAN-1", "SO-TEST-1", "TEST-ITEM", BOM, "Planning decides"):
			self.assertIn(part, text)
		self.assertEqual(site.said, [text])

	def test_the_query_asks_open_plan_orders_of_the_item_and_sales_order(self):
		site = Site()
		site.run(formula(sales_order="SO-TEST-1"))
		[filters] = [f for dt, f in site.queries if dt == mo.WORK_ORDER]
		self.assertEqual(
			filters,
			{
				"production_item": "TEST-ITEM",
				"sales_order": "SO-TEST-1",
				"production_plan": ["is", "set"],
				"docstatus": ["<", 2],
				"status": ["not in", ["Completed", "Closed", "Cancelled"]],
			},
		)

	def test_without_a_sales_order_no_plan_order_is_looked_for(self):
		site = Site(plan_orders=["WO-PLAN-1"])
		self.assertEqual(site.run(formula())["path"], "created")
		self.assertFalse([q for q in site.queries if q[0] == mo.WORK_ORDER])


class TestTheWarehouseAppIsGuarded(unittest.TestCase):
	def test_app_not_installed_skips_and_says_so_on_the_formula(self):
		site = Site(installed=("frappe", "erpnext", "amb_w_tds"))
		result = site.run(formula())
		self.assertEqual(result["path"], "created")
		self.assertIsNone(result["defaults_fields"])
		self.assertEqual(site.defaults_calls, [])
		self.assertTrue(
			any(d == "BOM Formula" and "warehouse app is not installed" in t for d, _n, t in site.comments)
		)

	def test_an_older_function_without_the_plant_code_is_called_without_it_and_said(self):
		site = Site(module="old")
		result = site.run(formula())
		self.assertEqual(result["path"], "created")
		self.assertEqual([c[3] for c in site.defaults_calls], ["<no argument>"])
		self.assertTrue(any("takes no plant code" in t for d, _n, t in site.comments if d == "BOM Formula"))

	def test_a_function_taking_any_keyword_gets_the_plant_code(self):
		site = Site(module="kwargs")
		self.assertEqual(site.run(formula())["path"], "created")
		self.assertEqual([c[3] for c in site.defaults_calls], ["Mix"])
		self.assertFalse(any("takes no plant code" in t for _d, _n, t in site.comments))

	def test_module_or_function_missing_skips_and_says_so(self):
		for module, words in (("absent", "no plant defaults module"), ("no function", "no function")):
			site = Site(module=module)
			self.assertEqual(site.run(formula())["path"], "created")
			self.assertTrue(any(d == "BOM Formula" and words in t for d, _n, t in site.comments), module)

	def test_an_empty_table_sets_nothing_and_the_order_says_so(self):
		site = Site(defaults_set=())
		result = site.run(formula())
		self.assertEqual(result["defaults_fields"], [])
		self.assertNotIn("wip_warehouse", site.inserted[0])

	def test_no_single_mix_plant_record_is_said_not_guessed(self):
		two = (
			{"name": "1 (Mix)", "production_plant_id": "1", "production_plant_name": "Mix"},
			{"name": "Mix B", "production_plant_id": "", "production_plant_name": ""},
		)
		for plants in ((), two):
			site = Site(plants=plants)
			result = site.run(formula())
			# no guess: the plant defaults are not asked without the one Mix record
			self.assertEqual((site.defaults_calls, result["defaults_fields"]), ([], None))
			said = " ".join(t for d, _n, t in site.comments if d == "BOM Formula")
			self.assertIn("not asked without the Mix plant record", said)
			self.assertIn("set: custom_plant_code", said)
			self.assertEqual(site.inserted[0]["custom_plant_code"], "1")
			self.assertNotIn("production_plant_amb", site.inserted[0])
			self.assertTrue(any("plant Mix not fully set" in t for _d, _n, t in site.comments))


class TestAFailedInsertLeavesTheReleaseStanding(unittest.TestCase):
	def test_rolled_back_message_taken_back_formula_says_why(self):
		site = Site(insert_raises=frappe.ValidationError("Sales Order SO-TEST-1 is not valid"))
		doc = formula(sales_order="SO-TEST-1")
		result = site.run(doc)
		self.assertEqual(result["path"], "failed")
		self.assertEqual(site.savepoints, ["mix_order_insert"])
		self.assertEqual(site.rollbacks, ["mix_order_insert"])
		self.assertEqual(site.log_after, [{"message": "an earlier message"}])
		self.assertIsNone(doc.work_order)
		self.assertIn("is not valid", site.comments[-1][2])
		self.assertIn("The release itself stands", site.comments[-1][2])

	def test_every_framework_refusal_of_the_insert_is_handled_alike(self):
		refusals = (
			frappe.LinkValidationError("Could not find Warehouse: X"),
			frappe.MandatoryError("Work Order: wip_warehouse"),
			frappe.DuplicateEntryError("Work Order", NEW_WO),
			frappe.PermissionError(),  # raised from another app's hook; its sentence is in flags.error_message
		)
		for error in refusals:
			site = Site(insert_raises=error)
			doc = formula()
			result = site.run(doc)
			self.assertEqual(result["path"], "failed", type(error).__name__)
			self.assertEqual(site.rollbacks, ["mix_order_insert"])
			self.assertEqual(site.log_after, [{"message": "an earlier message"}])
			self.assertIsNone(doc.work_order)
		self.assertEqual(result["error"], "You need the 'create' permission on Work Order.")
		self.assertIn("You need the 'create' permission", site.comments[-1][2])
		self.assertNotIn("error_message", site.flags_after)

	def test_a_deadlock_is_not_caught(self):
		# the database has already rolled the transaction back: the savepoint is gone, the release fails as a save would
		site = Site(insert_raises=frappe.QueryDeadlockError("deadlock"))
		with self.assertRaises(frappe.QueryDeadlockError):
			site.run(formula())
		self.assertEqual(site.rollbacks, [])


class TestTheSalesOrderAsErpnextReadsIt(unittest.TestCase):
	"""ERPNext 16.17.0 `WorkOrder.validate_sales_order`: the item is a line, a line's bundle item or a packed item."""

	def made(self, so, item="TEST-ITEM"):
		site = Site(sales_orders={"SO-TEST-1": so})
		result = site.run(formula(sales_order="SO-TEST-1", product_sku=item))
		self.assertEqual(result["path"], "created")
		return site

	def test_the_item_is_a_line_of_the_order(self):
		self.assertEqual(self.made(sales_order()).inserted[0]["sales_order"], "SO-TEST-1")

	def test_the_item_is_in_the_bundle_of_a_line(self):
		site = self.made(sales_order(items=("KIT-1",), bundles={"KIT-1": ["TEST-ITEM"]}))
		self.assertEqual(site.inserted[0]["sales_order"], "SO-TEST-1")

	def test_the_item_is_a_packed_item_of_a_line(self):
		site = self.made(sales_order(items=("KIT-1",), packed=[("KIT-1", "TEST-ITEM")]))
		self.assertEqual(site.inserted[0]["sales_order"], "SO-TEST-1")

	def test_a_packed_item_whose_parent_is_no_line_does_not_count(self):
		site = self.made(sales_order(items=("FG-1",), packed=[("KIT-9", "TEST-ITEM")]))
		self.assertNotIn("sales_order", site.inserted[0])

	def test_a_mix_intermediate_not_on_the_order_gets_none_and_the_formula_names_the_order(self):
		site = self.made(sales_order(items=("FG-1",)))
		self.assertNotIn("sales_order", site.inserted[0])
		said = " ".join(t for d, _n, t in site.comments if d == "BOM Formula")
		self.assertIn("Sales Order SO-TEST-1 of the formula is not set on the order", said)
		self.assertIn("item TEST-ITEM is not a line or a packed item of it", said)

	def history(self, site):
		"""The release's history comment on the formula and on the order."""
		on_formula = [t for d, _n, t in site.comments if d == "BOM Formula" and "made by the app" in t]
		on_order = [t for d, _n, t in site.comments if d == "Work Order"]
		self.assertEqual((len(on_formula), len(on_order)), (1, 1))
		return on_formula[0], on_order[0]

	def test_the_history_names_the_sales_order_the_order_carries(self):
		site = Site()
		self.assertIsNone(site.run(formula(sales_order="SO-TEST-1"))["no_sales_order"])
		for text in self.history(self.made(sales_order())):
			self.assertIn("Kg, Sales Order SO-TEST-1.", text)
			self.assertNotIn("no Sales Order set", text)

	def test_the_history_says_no_sales_order_set_and_why(self):
		for text in self.history(self.made(sales_order(items=("FG-1",)))):
			self.assertIn(
				"Kg, no Sales Order set (Sales Order SO-TEST-1 of the formula: item TEST-ITEM is not a line or a "
				"packed item of it).",
				text,
			)
			self.assertNotIn("Kg, Sales Order SO-TEST-1", text)

	def test_the_history_of_a_formula_without_a_sales_order(self):
		site = Site()
		site.run(formula())
		for text in self.history(site):
			self.assertIn("Kg, no Sales Order set (the formula names none).", text)

	def test_closed_on_hold_draft_or_no_delivery_orders_are_not_set(self):
		for so, why in (
			(sales_order(status="Closed"), "it is Closed"),
			(sales_order(status="On Hold"), "it is On Hold"),
			(sales_order(docstatus=0), "it is not a submitted order with delivery"),
			(sales_order(skip=1), "it is not a submitted order with delivery"),
		):
			site = self.made(so)
			self.assertNotIn("sales_order", site.inserted[0], why)
			self.assertTrue(any(why in t for _d, _n, t in site.comments), why)


class TestThePlantFields(unittest.TestCase):
	def test_a_plant_id_like_21_is_not_mix(self):
		plants = (
			{"name": "Plant 21", "production_plant_id": "21", "production_plant_name": "Other"},
			{"name": "1 (Mix)", "production_plant_id": "1", "production_plant_name": "Mix"},
		)
		site = Site(plants=plants)
		site.run(formula())
		self.assertEqual(site.inserted[0]["production_plant_amb"], "1 (Mix)")

	def test_only_the_fields_the_order_has_are_set_and_claimed(self):
		site = Site(wo_fields=("production_plant_amb",))
		result = site.run(formula())
		self.assertNotIn("custom_plant_code", site.inserted[0])
		self.assertEqual(result["plant_fields"], ["production_plant_amb"])
		site = Site(wo_fields=("custom_plant_code",))
		result = site.run(formula())
		self.assertNotIn("production_plant_amb", site.inserted[0])
		self.assertEqual(result["plant_fields"], ["custom_plant_code"])


class TestTheControllerCallsIt(unittest.TestCase):
	def released(self):
		d = object.__new__(BOMFormula)
		d.__dict__.update(
			doctype="BOM Formula", name="FORMULA-T1", workflow_state="Liberado", flags=frappe._dict()
		)
		d.get_doc_before_save = lambda: frappe._dict(workflow_state="Autorizado")
		return d

	def test_after_the_bom_with_the_bom_released(self):
		d = self.released()
		order = []
		with (
			mock.patch(
				"amb_w_tds.formulation.release.build_release_bom",
				side_effect=lambda f: order.append("bom") or {"bom": BOM, "path": "built"},
			),
			mock.patch.object(
				mo,
				"make_mix_order",
				side_effect=lambda f, bom: order.append(("order", bom)) or {"path": "off"},
			),
		):
			d._release_on_transition()
		self.assertEqual(order, ["bom", ("order", BOM)])
		self.assertEqual(d.flags.mix_order_result, {"path": "off"})
		self.assertEqual(d.bom_liberada, BOM)

	def test_switch_off_the_release_is_what_it_was(self):
		d = self.released()
		site = Site(switch=0)
		with (
			mock.patch(
				"amb_w_tds.formulation.release.build_release_bom", return_value={"bom": BOM, "path": "built"}
			),
			mock.patch.object(mo, "make_mix_order", side_effect=lambda f, bom: site.run(f, bom)),
		):
			d._release_on_transition()
		self.assertNotIn("work_order", d.__dict__)
		self.assertEqual((site.comments, site.said, site.inserted), ([], [], []))
		self.assertEqual(d.flags.mix_order_result, {"path": "off"})


# ---- Frappe's REAL permission code over stand-in role rights ----


class RealFramework:
	"""`rights` maps a ptype to 0/1, the same for every BOM Formula (role rights, no share)."""

	def __init__(self, rights, roles=()):
		self.rights, self.roles = rights, roles

	def __enter__(self):
		self.saved = {
			k: getattr(frappe.local, k, _MISSING) for k in ("flags", "message_log", "session", "lang")
		}
		frappe.local.flags = frappe._dict()
		frappe.local.message_log = []
		frappe.local.session = frappe._dict(user=USER)
		frappe.local.lang = "en"
		rights = self.rights
		self.patches = [
			mock.patch.object(
				frappe,
				"get_meta",
				side_effect=lambda dt, *a, **k: frappe._dict(name=dt, issingle=0, istable=0),
			),
			mock.patch.object(frappe, "is_table", return_value=False),
			mock.patch.object(frappe, "get_system_settings", return_value=0),
			mock.patch.object(perms, "get_doc_permissions", side_effect=lambda doc, **k: dict(rights)),
			mock.patch.object(perms, "get_role_permissions", side_effect=lambda meta, **k: dict(rights)),
			mock.patch.object(perms, "get_doctype_ptype_map", return_value={}),
			mock.patch("frappe.share.get_shared", return_value=[]),
			mock.patch.object(perms, "_", side_effect=same),
			mock.patch.object(frappe, "_", side_effect=same),
			mock.patch("frappe.model.document._", side_effect=same),
			mock.patch("frappe.utils.messages._", side_effect=same),
			mock.patch("frappe.utils.html_utils.clean_html", side_effect=lambda s: s),
			mock.patch.object(frappe, "get_roles", return_value=list(self.roles)),
			mock.patch("frappe.model.workflow.get_workflow_name", return_value="BOM Formula Aprobación"),
			mock.patch.object(
				frappe, "get_cached_doc", side_effect=lambda dt, n: Site().get_cached_doc(dt, n)
			),
		]
		for p in self.patches:
			p.start()
		return self

	def __exit__(self, *exc):
		for p in reversed(self.patches):
			p.stop()
		for k, v in self.saved.items():
			if v is _MISSING:
				if hasattr(frappe.local, k):
					delattr(frappe.local, k)
			else:
				setattr(frappe.local, k, v)


def stored_formula(rows=()):
	d = object.__new__(BOMFormula)
	d.__dict__.update(
		doctype="BOM Formula",
		name="FORMULA-T1",
		owner="author.a",
		docstatus=0,
		flags=frappe._dict(),
		predicted_analytics=[frappe._dict(r) for r in rows],
		mix_input_lines=[],
	)
	return d


class TestReleaseRightRealFramework(unittest.TestCase):
	def test_write_and_the_release_role(self):
		with RealFramework({"read": 1, "write": 1}, roles=("Marketing Manager",)):
			self.assertTrue(mo.holds_release_right(stored_formula()))

	def test_read_only_is_no_release_right(self):
		with RealFramework({"read": 1}, roles=("Marketing Manager",)):
			self.assertFalse(mo.holds_release_right(stored_formula()))

	def test_write_without_the_release_role(self):
		with RealFramework({"read": 1, "write": 1}, roles=("Quality Manager",)):
			self.assertFalse(mo.holds_release_right(stored_formula()))


class TestSimulateBlendAsksWrite(unittest.TestCase):
	def test_read_only_is_refused_before_anything_is_computed_or_saved(self):
		d = stored_formula()
		built, saved = [], []
		with (
			RealFramework({"read": 1}),
			mock.patch.object(BOMFormula, "_build_parameters", lambda s: built.append(1) or []),
			mock.patch.object(BOMFormula, "save", lambda s, *a, **k: saved.append((a, k))),
		):
			with self.assertRaises(frappe.PermissionError):
				d.simulate_blend()
		self.assertEqual((built, saved), ([], []))

	def test_write_runs_and_saves_without_ignoring_permissions(self):
		d = stored_formula()
		saved = []
		with (
			RealFramework({"read": 1, "write": 1}),
			mock.patch.object(BOMFormula, "_build_parameters", lambda s: []),
			mock.patch.object(BOMFormula, "_build_lots", lambda s, p=None: ([], 0, 0)),
			mock.patch.object(BOMFormula, "_recompute_mix_totals", lambda s: None),
			mock.patch.object(BOMFormula, "save", lambda s, *a, **k: saved.append((a, k))),
			mock.patch.object(BOMFormula, "set", lambda s, k, v=None, *a, **kw: s.__dict__.__setitem__(k, v)),
			mock.patch("frappe.msgprint", mock.Mock()),
		):
			d.simulate_blend()
		self.assertEqual(saved, [((), {})])
		self.assertFalse(d.flags.get("ignore_permissions"))

	def test_no_ignore_permissions_left_in_simulate_blend(self):
		import inspect

		self.assertNotIn("ignore_permissions", inspect.getsource(BOMFormula.simulate_blend))


class TestSimulateBlendKeepsMeasurements(unittest.TestCase):
	STORED = (
		{
			"parameter": "Arsenic",
			"measured_value": "1.1",
			"confirmed": 1,
			"note": "n1",
			"computed_value": "1.9",
		},
		{"parameter": "pH", "measured_value": "", "confirmed": 0, "computed_value": "4"},
		{"parameter": "Lead", "measured_value": "0.2", "confirmed": 0, "computed_value": "0.3"},
		{"parameter": "Color", "measured_value": "", "confirmed": 1, "computed_value": "DESCRIPTIVE"},
	)

	def run_simulate(self, results, params, lots=None, resolve=lambda n: n):
		d = stored_formula(self.STORED)
		appended, self.saved = [], []
		with (
			mock.patch.object(BOMFormula, "check_permission", lambda s, *a, **k: None),
			mock.patch.object(BOMFormula, "_build_parameters", lambda s: params),
			mock.patch.object(
				BOMFormula,
				"_build_lots",
				lambda s, p=None: (lots if lots is not None else (["lot"] if params else []), 1, 1),
			),
			mock.patch.object(BOMFormula, "_recompute_mix_totals", lambda s: None),
			mock.patch.object(BOMFormula, "_resolve_parameter", lambda s, n: resolve(n)),
			mock.patch.object(BOMFormula, "save", lambda s, *a, **k: self.saved.append((a, k))),
			mock.patch.object(BOMFormula, "set", lambda s, k, v=None, *a, **kw: s.__dict__.__setitem__(k, v)),
			mock.patch.object(BOMFormula, "append", lambda s, k, row: appended.append(row)),
			mock.patch(
				"amb_w_tds.amb_w_tds.doctype.bom_formula.bom_formula.engine.blend", lambda lots, p: results
			),
			mock.patch("amb_w_tds.amb_w_tds.doctype.bom_formula.bom_formula._", side_effect=same),
			mock.patch("frappe.msgprint", mock.Mock()),
		):
			d.__dict__.update(total_input_kg=100, total_amount=0)
			d.simulate_blend()
		return appended

	@staticmethod
	def result(value):
		return types.SimpleNamespace(
			computed_value=value,
			blend_method="mass_avg",
			min_value=None,
			max_value=None,
			in_spec_estimate=True,
			critical=False,
			note="",
			requires_lab_measurement=True,
			lots_no_data=[],
			lots_used=["lot"],
			mass_no_data_kg=0,
			mass_used_kg=100,
		)

	def params(self, *names):
		return [frappe._dict(name=n, uom="", numeric=1) for n in names]

	def test_a_measured_row_keeps_its_measurement_and_an_unmeasured_one_stays_empty(self):
		rows = self.run_simulate(
			{
				"Arsenic": self.result(2.0),
				"pH": self.result(4.1),
				"Lead": self.result(0.4),
				"Color": self.result(None),
			},
			self.params("Arsenic", "pH", "Lead", "Color"),
		)
		by = {r["parameter"]: r for r in rows}
		self.assertEqual(len(rows), 4)
		self.assertEqual(by["Color"]["confirmed"], 1)  # a confirmed tick alone is an entered measurement
		self.assertEqual((by["Arsenic"]["measured_value"], by["Arsenic"]["confirmed"]), ("1.1", 1))
		self.assertEqual((by["Lead"]["measured_value"], by["Lead"]["confirmed"]), ("0.2", 0))
		self.assertEqual((by["pH"]["measured_value"], by["pH"]["confirmed"]), (None, 0))
		self.assertEqual(by["Arsenic"]["computed_value"], "2")  # the prediction itself is new
		self.assertEqual(self.saved, [((), {})])  # saved under the user's own rights

	def test_a_measured_row_the_new_prediction_lacks_is_kept_with_a_note(self):
		rows = self.run_simulate({"pH": self.result(4.1)}, self.params("pH"))
		kept = {r["parameter"]: r for r in rows if r["parameter"] != "pH"}
		self.assertEqual(set(kept), {"Arsenic", "Lead", "Color"})
		self.assertEqual(kept["Arsenic"]["measured_value"], "1.1")
		self.assertEqual(kept["Arsenic"]["computed_value"], "1.9")
		self.assertTrue(kept["Arsenic"]["note"].startswith("n1 — Kept from the earlier prediction"))
		self.assertTrue(kept["Lead"]["note"].startswith("Kept from the earlier prediction"))

	def test_an_unresolved_parameter_keeps_its_measurement_by_its_unresolved_key(self):
		# two unresolved parameters (no Quality Inspection Parameter): told apart by "UNRESOLVED: <name>" only
		self.STORED = (
			{"parameter": None, "measured_value": "7", "confirmed": 1, "computed_value": "UNRESOLVED: Odor"},
			{"parameter": None, "measured_value": "8", "confirmed": 1, "computed_value": "UNRESOLVED: Taste"},
		)
		rows = self.run_simulate(
			{"Taste": self.result(1.0), "Odor": self.result(1.0)},
			self.params("Taste", "Odor"),
			resolve=lambda n: None,
		)
		by = {r["computed_value"]: r["measured_value"] for r in rows}
		self.assertEqual(by, {"UNRESOLVED: Taste": "8", "UNRESOLVED: Odor": "7"})

	def test_the_kept_sentence_is_said_once_over_three_predictions(self):
		note = "Kept from the earlier prediction"
		self.STORED = (
			{
				"parameter": "Lead",
				"measured_value": "0.2",
				"confirmed": 0,
				"computed_value": "0.3",
				"note": "n1",
			},
		)
		for _run in range(3):
			rows = self.run_simulate({}, [])
			self.STORED = tuple(rows)
		[row] = rows
		self.assertEqual(row["note"].count(note), 1)
		self.assertTrue(row["note"].startswith("n1 — " + note))

	def test_an_empty_prediction_keeps_every_measured_row(self):
		# no COA on any line, and lots but no TDS parameters: both early paths
		for lots in ([], ["lot"]):
			rows = self.run_simulate({}, [], lots=lots)
			self.assertEqual({r["parameter"] for r in rows}, {"Arsenic", "Lead", "Color"}, lots)


class TestSpanish(unittest.TestCase):
	"""A Spanish row for every new sentence: all of mix_order.py, the kept-row note, the switch's label and text."""

	def test_every_new_sentence_has_a_spanish_row(self):
		import csv
		import re

		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf8") as f:
			have = {row[0] for row in csv.reader(f) if row}
		with open(os.path.join(PKG, "formulation", "mix_order.py"), encoding="utf8") as f:
			text = f.read()
		sentences = [
			"".join(re.findall(r'"([^"]*)"', m.group(1)))
			for m in re.finditer(r'_\(\s*((?:"[^"]*"\s*)+)\)', text)
		]
		self.assertGreater(len(sentences), 15)
		sentences.append(
			"Kept from the earlier prediction: a measurement was entered here and the new prediction has no row for it."
		)
		path = os.path.join(PKG, "amb_w_tds", "doctype", "formulation_settings", "formulation_settings.json")
		with open(path, encoding="utf8") as f:
			fields = {d["fieldname"]: d for d in json.load(f)["fields"]}
		sentences += [
			fields["release_section"]["label"],
			fields[mo.SWITCH]["label"],
			fields[mo.SWITCH]["description"],
		]
		self.assertEqual([s for s in sentences if s not in have], [])


if __name__ == "__main__":
	unittest.main()
