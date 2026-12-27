"""TASKS-575 item B, DB-free: the formula release leaves the item's default BOM alone (owner's ruling 157).

The BOM table and the Item's `default_bom` live in a stand-in (`Store`). The new BOM's submit runs ERPNext's OWN
`BOM.manage_default_bom` (16.17.0, erpnext/manufacturing/doctype/bom/bom.py:670-692, called by `on_submit` at
bom.py:397-399) and Frappe's own `frappe.model.utils.set_default` against that stand-in, so what ERPNext does with
an active, non-default BOM at submit is shown by its own code, not by a model of it. The Mix Work Order is made by
the real `make_mix_order` over the stand-in site of `test_release_mix_order_500.py`, and the released BOM is put
through ERPNext's own `validate_bom_no` (bom.py:1519), the only BOM check of `WorkOrder.validate` (work_order.py:192).
"""

import os
import types
import unittest
from unittest import mock

import frappe
from erpnext.manufacturing.doctype.bom.bom import BOM as ErpnextBOM
from erpnext.manufacturing.doctype.bom.bom import validate_bom_no

from amb_w_tds.amb_w_tds.doctype.bom_formula.bom_formula import BOMFormula
from amb_w_tds.formulation import mix_order as mo
from amb_w_tds.formulation import release as rel
from amb_w_tds.tests.test_release_mix_order_500 import Site

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PRODUCT = "TEST-0803-V1"
PLANNING = f"BOM-{PRODUCT}-001"
OTHER = "TEST-OTHER-ITEM"
_MISSING = object()
#: the function itself, kept before any test patches the module's name
BUILD_RELEASE_BOM = rel.build_release_bom

#: the two comments, word for word (the same sentence on the formula and on the BOM)
KEPT = "Liberación de {0}: {1} es la BOM liberada, pero no es la predeterminada de {2}; la predeterminada sigue siendo {3}."
NONE_BEFORE = "Liberación de {0}: {1} es ahora la BOM predeterminada de {2} (no había una predeterminada)."
#: the refusals after the submit, word for word
MOVED = "La BOM liberada {0} cambiaba la BOM predeterminada de {1}, que debe seguir siendo {2}; no se liberó."
NOT_ONLY = "La BOM liberada {0} no quedó como única predeterminada de {1} ({2})."


def same(s, *args, **kwargs):
	return s


def bom_row(name, item=PRODUCT, is_default=0, is_active=1, docstatus=1):
	return frappe._dict(name=name, item=item, is_default=is_default, is_active=is_active, docstatus=docstatus)


class FakeBOM(frappe._dict):
	"""A new BOM: insert stores it (Frappe applies the field defaults, is_default 1 and is_active 1, only to a value
	left empty); submit runs ERPNext's own on_submit default handling, `manage_default_bom`."""

	manage_default_bom = ErpnextBOM.manage_default_bom

	def __init__(self, store, values):
		super().__init__(values)
		self.flags = frappe._dict()
		self._store = store

	def insert(self, set_name=None, **k):
		self.name = set_name or self._store.next_name(self.item)
		for field in ("is_default", "is_active"):
			if self.get(field) is None:
				self[field] = 1  # bom.json: default "1"
		self.docstatus = 0
		self._store.inserted.append({k: v for k, v in self.items() if not k.startswith("_") and k != "flags"})
		self._store.boms[self.name] = bom_row(
			self.name, self.item, self.is_default, self.is_active, docstatus=0
		)
		return self

	def submit(self):
		self.docstatus = 1
		self._store.boms[self.name].docstatus = 1
		self.manage_default_bom()  # ERPNext BOM.on_submit, bom.py:397-399
		self._store.after_submit(self)
		return self

	def db_set(self, field, value, **k):
		self[field] = value
		self._store.boms[self.name][field] = value
		self._store.writes.append(("db_set", self.name, field, value))


class Store:
	"""The rows build_release_bom and ERPNext's manage_default_bom read and write; every write is recorded."""

	def __init__(self, boms=(), item_default=None, after_submit=None):
		self.boms = {b.name: b for b in boms}
		self.items = {
			PRODUCT: frappe._dict(default_bom=item_default, stock_uom="Kg"),
			"TEST-RM-A": frappe._dict(default_bom=None, stock_uom="Kg"),
			"TEST-RM-B": frappe._dict(default_bom=None, stock_uom="Kg"),
		}
		self.inserted, self.comments, self.writes, self.reads = [], [], [], []
		self._after_submit = after_submit

	def after_submit(self, bom):
		if self._after_submit:
			self._after_submit(self, bom)

	def next_name(self, item):
		n = 1 + sum(1 for b in self.boms.values() if b.item == item)
		return f"BOM-{item}-{n:03d}"

	def matches(self, row, filters):
		return all(row.get(k) == v for k, v in filters.items() if k != "doctype")

	# -- frappe.db --
	def get_value(self, doctype, name, field, as_dict=False):
		self.reads.append((doctype, name, field))
		if doctype == "BOM":
			if isinstance(name, dict):
				found = [b.name for b in self.boms.values() if self.matches(b, name)]
				assert field == "name", field
				return found[0] if found else None
			row = self.boms.get(name)
			if not row:
				return None
			assert as_dict
			return frappe._dict({f: row[f] for f in field})
		if doctype == "Item":
			return self.items[name][field]
		raise AssertionError(doctype)

	def exists(self, doctype, filters=None):
		if isinstance(doctype, dict):  # manage_default_bom: frappe.db.exists(dict(doctype="BOM", ...))
			assert doctype["doctype"] == "BOM"
			return any(self.matches(b, doctype) for b in self.boms.values())
		assert doctype == "Item"
		return filters["name"] in self.items

	def set_value(self, doctype, name, field, value, **k):
		assert doctype == "Item", doctype
		self.items[name][field] = value
		self.writes.append(("set_value", doctype, name, field, value))

	def set(self, doc, field, value):
		# frappe.model.utils.set_default: frappe.db.set(doc, "is_default", 1)
		doc[field] = value
		self.boms[doc.name][field] = value
		self.writes.append(("set", doc.name, field, value))

	def sql(self, query, values=None, **k):
		# frappe.model.utils.set_default: unticks every other row of the item (any docstatus)
		assert query.split() == "update `tabBOM` set `is_default`=0 where `item`=%s and name!=%s".split(), query
		item, keep = values
		for b in self.boms.values():
			if b.item == item and b.name != keep:
				b.is_default = 0
		self.writes.append(("sql", item, keep))

	def get_all(self, doctype, filters=None, pluck=None, **k):
		assert doctype == "BOM" and pluck == "name", (doctype, pluck)
		return [b.name for b in self.boms.values() if self.matches(b, filters)]

	# -- frappe.get_doc --
	def get_doc(self, doctype, name=None):
		if isinstance(doctype, dict):
			values = doctype
			if values["doctype"] == "BOM":
				return FakeBOM(self, values)
			assert values["doctype"] == "Comment", values
			store = self

			class Comment(frappe._dict):
				def insert(self, **k):
					store.comments.append((self.reference_doctype, self.reference_name, self.content))
					return self

			return Comment(values)
		if doctype == "Item":
			return frappe._dict(name=name, **self.items[name])
		if doctype == "BOM":
			# an object, not a dict: ERPNext reads `bom.items` (a dict's method would answer)
			return types.SimpleNamespace(**self.boms[name], items=[], secondary_items=[])
		raise AssertionError(doctype)

	# -- the run --
	def frame(self):
		db = mock.Mock(spec=["get_value", "exists", "set_value", "set", "sql", "savepoint", "rollback"])
		db.get_value.side_effect = self.get_value
		db.exists.side_effect = self.exists
		db.set_value.side_effect = self.set_value
		db.set.side_effect = self.set
		db.sql.side_effect = self.sql
		return [
			mock.patch.object(frappe, "db", db),
			mock.patch.object(frappe, "get_doc", self.get_doc),
			mock.patch.object(frappe, "get_all", self.get_all),
			mock.patch("amb_w_tds.formulation.bom_naming.next_free_bom_name", self.next_name),
			mock.patch.object(rel, "_", side_effect=same),
		]

	def __enter__(self):
		self.saved = {k: getattr(frappe.local, k, _MISSING) for k in ("flags", "message_log", "lang")}
		frappe.local.flags = frappe._dict()
		frappe.local.message_log = []
		frappe.local.lang = "es"
		self.patches = self.frame()
		for p in self.patches:
			p.start()
		return self

	def __exit__(self, *a):
		for p in reversed(self.patches):
			p.stop()
		for k, v in self.saved.items():
			if v is _MISSING:
				if hasattr(frappe.local, k):
					delattr(frappe.local, k)
			else:
				setattr(frappe.local, k, v)

	def release(self, doc):
		with self:
			return BUILD_RELEASE_BOM(doc)

	def is_default(self, name):
		return self.boms[name].is_default


def formula(name="FORMULA-T575-1", bom_liberada=None):
	return frappe._dict(
		name=name,
		product_sku=PRODUCT,
		bom_liberada=bom_liberada,
		mix_input_lines=[
			frappe._dict(item_code="TEST-RM-A", kg=60),
			frappe._dict(item_code="TEST-RM-B", kg=40),
		],
	)


def with_planning_default():
	"""The item as ruling 157 finds it: a submitted, active planning BOM that is the default."""
	return Store(boms=[bom_row(PLANNING, is_default=1)], item_default=PLANNING)


# ---- what ERPNext's own code does at submit ----


class TestErpnextAtSubmit(unittest.TestCase):
	"""ERPNext's `manage_default_bom` on the stand-in rows, no build_release_bom involved."""

	def submit(self, store, is_default, is_active=1):
		with store:
			bom = FakeBOM(store, {"doctype": "BOM", "item": PRODUCT, "is_default": is_default, "is_active": is_active})
			bom.insert()
			store.writes.clear()
			bom.submit()
		return bom.name

	def test_an_active_non_default_bom_moves_nothing_but_itself(self):
		# its last branch (bom.py:688-692): a submitted default exists, so is_default = 0 on the NEW row only, and the
		# Item's default_bom is cleared only if it named the new BOM (it names the planning BOM)
		store = with_planning_default()
		new = self.submit(store, is_default=0)
		self.assertEqual(store.writes, [("db_set", new, "is_default", 0)])
		self.assertEqual((store.is_default(PLANNING), store.is_default(new)), (1, 0))
		self.assertEqual(store.boms[new].is_active, 1)
		self.assertEqual(store.items[PRODUCT].default_bom, PLANNING)

	def test_a_default_bom_unticks_the_old_one_and_takes_the_item(self):
		# its first branch (bom.py:675-681): what 13.11.2 relied on, and why the release now inserts is_default 0
		store = with_planning_default()
		new = self.submit(store, is_default=1)
		self.assertEqual((store.is_default(PLANNING), store.is_default(new)), (0, 1))
		self.assertEqual(store.items[PRODUCT].default_bom, new)

	def test_without_a_submitted_default_even_a_non_default_bom_is_promoted(self):
		# its middle branch (bom.py:682-687): no submitted default of the item, so ERPNext ticks the new BOM
		store = Store(boms=[bom_row("BOM-OLD", is_default=0)])
		new = self.submit(store, is_default=0)
		self.assertEqual(store.is_default(new), 1)
		self.assertEqual(store.items[PRODUCT].default_bom, new)

	def test_an_inactive_new_bom_is_never_the_default(self):
		store = Store()
		new = self.submit(store, is_default=1, is_active=0)
		self.assertEqual(store.is_default(new), 0)
		self.assertIsNone(store.items[PRODUCT].default_bom)


# ---- build_release_bom ----


class TestItemWithADefault(unittest.TestCase):
	def test_the_released_bom_is_not_the_default_and_the_planning_bom_stays(self):
		store = with_planning_default()
		result = store.release(formula())
		new = result["bom"]
		self.assertEqual(new, f"BOM-{PRODUCT}-002")
		self.assertEqual(result["path"], "built")
		self.assertEqual(result["previous_default"], PLANNING)
		self.assertEqual(store.inserted[0]["is_default"], 0)
		self.assertEqual(store.inserted[0]["is_active"], 1)
		self.assertEqual(store.boms[new], bom_row(new, is_default=0, is_active=1, docstatus=1))
		self.assertEqual(store.boms[PLANNING], bom_row(PLANNING, is_default=1, is_active=1, docstatus=1))
		self.assertEqual(store.items[PRODUCT].default_bom, PLANNING)
		self.assertNotIn(("set_value", "Item", PRODUCT, "default_bom", new), store.writes)

	def test_the_two_comments_say_it_in_spanish(self):
		store = with_planning_default()
		new = store.release(formula())["bom"]
		text = KEPT.format("FORMULA-T575-1", new, PRODUCT, PLANNING)
		self.assertEqual(text, (
			"Liberación de FORMULA-T575-1: BOM-TEST-0803-V1-002 es la BOM liberada, pero no es la predeterminada de "
			"TEST-0803-V1; la predeterminada sigue siendo BOM-TEST-0803-V1-001."
		))
		self.assertEqual(store.comments, [("BOM Formula", "FORMULA-T575-1", text), ("BOM", new, text)])

	def test_a_default_that_moves_anyway_fails_the_release(self):
		# should anything at the submit (another app's hook, a later ERPNext) still move the default, the check
		# after the submit refuses and the whole save rolls back
		def promote(store, bom):
			store.boms[PLANNING].is_default = 0
			store.boms[bom.name].is_default = 1

		store = Store(boms=[bom_row(PLANNING, is_default=1)], item_default=PLANNING, after_submit=promote)
		with self.assertRaises(frappe.ValidationError) as cm:
			store.release(formula())
		self.assertEqual(str(cm.exception), MOVED.format(f"BOM-{PRODUCT}-002", PRODUCT, PLANNING))
		self.assertEqual(str(cm.exception), (
			"La BOM liberada BOM-TEST-0803-V1-002 cambiaba la BOM predeterminada de TEST-0803-V1, que debe seguir "
			"siendo BOM-TEST-0803-V1-001; no se liberó."
		))
		self.assertEqual(store.comments, [])

	def test_the_item_default_moving_alone_fails_the_release(self):
		def repoint(store, bom):
			store.items[PRODUCT].default_bom = bom.name

		store = Store(boms=[bom_row(PLANNING, is_default=1)], item_default=PLANNING, after_submit=repoint)
		with self.assertRaises(frappe.ValidationError) as cm:
			store.release(formula())
		self.assertEqual(str(cm.exception), MOVED.format(f"BOM-{PRODUCT}-002", PRODUCT, PLANNING))

	def test_an_item_default_that_already_differs_is_left_as_it_was(self):
		# the check is "nothing moved", not "the Item names the planning BOM": a drifted Item default is no refusal
		store = Store(boms=[bom_row(PLANNING, is_default=1)], item_default=None)
		new = store.release(formula())["bom"]
		self.assertEqual(store.is_default(new), 0)
		self.assertIsNone(store.items[PRODUCT].default_bom)


class TestItemWithoutADefault(unittest.TestCase):
	def test_the_released_bom_becomes_the_default_as_today(self):
		store = Store()
		result = store.release(formula())
		new = result["bom"]
		self.assertIsNone(result["previous_default"])
		self.assertEqual(store.inserted[0]["is_default"], 1)
		self.assertEqual(store.boms[new], bom_row(new, is_default=1, is_active=1, docstatus=1))
		self.assertEqual(store.items[PRODUCT].default_bom, new)
		text = NONE_BEFORE.format("FORMULA-T575-1", new, PRODUCT)
		self.assertEqual(text, (
			"Liberación de FORMULA-T575-1: BOM-TEST-0803-V1-001 es ahora la BOM predeterminada de TEST-0803-V1 "
			"(no había una predeterminada)."
		))
		self.assertEqual(store.comments, [("BOM Formula", "FORMULA-T575-1", text), ("BOM", new, text)])

	def test_a_submitted_default_that_is_inactive_is_no_default(self):
		# _current_default asks submitted AND active: an inactive default is unticked as at 13.11.2
		store = Store(boms=[bom_row(PLANNING, is_default=1, is_active=0)], item_default=PLANNING)
		new = store.release(formula())["bom"]
		self.assertEqual(store.inserted[0]["is_default"], 1)
		self.assertEqual((store.is_default(PLANNING), store.is_default(new)), (0, 1))
		self.assertEqual(store.items[PRODUCT].default_bom, new)

	def test_a_draft_bom_ticked_default_is_no_default(self):
		# bom.json defaults is_default to 1, so drafts usually carry the flag: only a SUBMITTED default counts
		store = Store(boms=[bom_row("BOM-DRAFT", is_default=1, docstatus=0)], item_default=None)
		result = store.release(formula())
		new = result["bom"]
		self.assertIsNone(result["previous_default"])
		self.assertEqual(store.inserted[0]["is_default"], 1)
		self.assertEqual(store.is_default(new), 1)
		self.assertEqual(store.items[PRODUCT].default_bom, new)
		self.assertEqual(store.comments[0][2], NONE_BEFORE.format("FORMULA-T575-1", new, PRODUCT))

	def test_a_default_of_another_item_is_no_default(self):
		store = Store(boms=[bom_row("BOM-OTHER-001", item=OTHER, is_default=1)], item_default=None)
		store.items[OTHER] = frappe._dict(default_bom="BOM-OTHER-001", stock_uom="Kg")
		result = store.release(formula())
		new = result["bom"]
		self.assertIsNone(result["previous_default"])
		self.assertEqual(store.inserted[0]["is_default"], 1)
		self.assertEqual(store.is_default(new), 1)
		self.assertEqual(store.items[PRODUCT].default_bom, new)
		# the other item is not touched
		self.assertEqual(store.is_default("BOM-OTHER-001"), 1)
		self.assertEqual(store.items[OTHER].default_bom, "BOM-OTHER-001")

	def test_a_non_default_bom_of_the_item_stays_as_it_is(self):
		store = Store(boms=[bom_row("BOM-OLD", is_default=0)])
		new = store.release(formula())["bom"]
		self.assertEqual((store.is_default("BOM-OLD"), store.is_default(new)), (0, 1))

	def test_today_s_check_still_refuses_a_second_default(self):
		def keep_other(store, bom):
			store.boms["BOM-OTHER-DEFAULT"] = bom_row("BOM-OTHER-DEFAULT", is_default=1)

		store = Store(after_submit=keep_other)
		with self.assertRaises(frappe.ValidationError) as cm:
			store.release(formula())
		self.assertEqual(
			str(cm.exception), NOT_ONLY.format(f"BOM-{PRODUCT}-001", PRODUCT, f"BOM-{PRODUCT}-001, BOM-OTHER-DEFAULT")
		)


class TestReusePath(unittest.TestCase):
	def test_a_reusable_bom_is_returned_and_nothing_is_read_or_written_about_defaults(self):
		store = Store(boms=[bom_row(PLANNING, is_default=1), bom_row("BOM-RELEASED", is_default=0)], item_default=PLANNING)
		result = store.release(formula(bom_liberada="BOM-RELEASED"))
		self.assertEqual(result, {"bom": "BOM-RELEASED", "path": "reused"})
		self.assertEqual((store.inserted, store.comments, store.writes), ([], [], []))
		self.assertEqual(store.reads, [("BOM", "BOM-RELEASED", ["docstatus", "is_active"])])
		self.assertEqual((store.is_default(PLANNING), store.is_default("BOM-RELEASED")), (1, 0))

	def test_a_reused_default_bom_stays_the_default(self):
		store = Store(boms=[bom_row("BOM-RELEASED", is_default=1)], item_default="BOM-RELEASED")
		self.assertEqual(store.release(formula(bom_liberada="BOM-RELEASED"))["path"], "reused")
		self.assertEqual(store.writes, [])

	def rebuilt(self, recorded):
		store = Store(boms=[bom_row(PLANNING, is_default=1), recorded], item_default=PLANNING)
		result = store.release(formula(bom_liberada=recorded.name))
		self.assertEqual(result["path"], "built")
		self.assertNotEqual(result["bom"], recorded.name)
		self.assertEqual(store.is_default(result["bom"]), 0)
		self.assertEqual(store.items[PRODUCT].default_bom, PLANNING)

	def test_a_cancelled_recorded_bom_is_built_again_under_the_rule(self):
		self.rebuilt(bom_row("BOM-GONE", is_default=0, docstatus=2))

	def test_an_inactive_submitted_recorded_bom_is_built_again_under_the_rule(self):
		# _reusable asks docstatus 1 AND is_active: a submitted BOM a planner deactivated is not reused
		self.rebuilt(bom_row("BOM-INACTIVE", is_default=0, is_active=0, docstatus=1))


class TestASecondFormulaForTheSameItem(unittest.TestCase):
	def test_with_a_planning_default_neither_release_takes_it(self):
		store = with_planning_default()
		first = store.release(formula("FORMULA-T575-1"))["bom"]
		second = store.release(formula("FORMULA-T575-2"))["bom"]
		self.assertEqual((first, second), (f"BOM-{PRODUCT}-002", f"BOM-{PRODUCT}-003"))
		self.assertEqual([store.is_default(n) for n in (PLANNING, first, second)], [1, 0, 0])
		self.assertEqual(store.items[PRODUCT].default_bom, PLANNING)
		self.assertEqual(store.comments[-1], ("BOM", second, KEPT.format("FORMULA-T575-2", second, PRODUCT, PLANNING)))

	def test_without_one_the_first_release_becomes_the_default_and_the_second_leaves_it(self):
		# the first release found no default and became it; for the second it is the default that stays
		store = Store()
		first = store.release(formula("FORMULA-T575-1"))["bom"]
		second = store.release(formula("FORMULA-T575-2"))["bom"]
		self.assertEqual([store.is_default(n) for n in (first, second)], [1, 0])
		self.assertEqual(store.items[PRODUCT].default_bom, first)
		self.assertEqual(store.comments[-1], ("BOM", second, KEPT.format("FORMULA-T575-2", second, PRODUCT, first)))
		# the kept default is an earlier RELEASE here: the sentence names it without calling it a planning BOM
		self.assertEqual(store.comments[-1][2], (
			"Liberación de FORMULA-T575-2: BOM-TEST-0803-V1-002 es la BOM liberada, pero no es la predeterminada de "
			"TEST-0803-V1; la predeterminada sigue siendo BOM-TEST-0803-V1-001."
		))
		self.assertNotIn("planeación", store.comments[-1][2])


# ---- the draft Mix Work Order takes the released BOM ----


class TestTheMixOrderTakesTheReleasedBom(unittest.TestCase):
	def released(self):
		d = object.__new__(BOMFormula)
		d.__dict__.update(
			doctype="BOM Formula",
			name="FORMULA-T575-1",
			workflow_state="Liberado",
			product_sku=PRODUCT,
			bom_liberada=None,
			batch_size_kg=100,
			sales_order=None,
			work_order=None,
			mix_input_lines=formula().mix_input_lines,
			flags=frappe._dict(),
		)
		d.get_doc_before_save = lambda: frappe._dict(workflow_state="Autorizado")
		return d

	def test_switch_on_the_draft_order_carries_the_released_non_default_bom(self):
		store = with_planning_default()
		site = Site(switch=1)
		d = self.released()
		with (
			mock.patch("amb_w_tds.formulation.release.build_release_bom", side_effect=lambda f: store.release(f)),
			mock.patch.object(mo, "make_mix_order", side_effect=lambda f, bom: site.run(f, bom)),
		):
			d._release_on_transition()
		new = d.bom_liberada
		self.assertEqual(new, f"BOM-{PRODUCT}-002")
		self.assertEqual(store.is_default(new), 0)
		self.assertEqual(store.items[PRODUCT].default_bom, PLANNING)
		self.assertEqual(d.flags.mix_order_result["path"], "created")
		self.assertEqual(site.inserted[0]["bom_no"], new)
		self.assertEqual(site.inserted[0]["production_item"], PRODUCT)
		# the stand-in site answers no Item read: had mix_order looked up the item's default BOM it would have failed
		self.assertNotIn("Item", [c[1] for c in site.calls if c[0] == "get_value"])

	def test_erpnext_s_work_order_check_accepts_a_non_default_bom(self):
		# WorkOrder.validate (work_order.py:192-193) checks only validate_bom_no: active, submitted, of the item
		store = with_planning_default()
		new = store.release(formula())["bom"]
		with store:
			validate_bom_no(PRODUCT, new)  # no default asked: does not raise
			store.boms[new].is_active = 0
			with self.assertRaises(frappe.ValidationError):  # the instrument can say no
				validate_bom_no(PRODUCT, new)

	def test_mix_order_never_reads_an_item_default(self):
		with open(os.path.join(PKG, "formulation", "mix_order.py"), encoding="utf8") as f:
			text = f.read()
		self.assertNotIn("default_bom", text)
		self.assertNotIn("get_default_bom", text)
		self.assertIn('"bom_no": bom,', text)


if __name__ == "__main__":
	unittest.main()
