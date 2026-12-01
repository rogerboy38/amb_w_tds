"""TASKS-425 item G.2 (decision 448), DB-free: the certificate's Work Order follows its lot.

When a certificate's lot changes, its Work Order is set from the new lot and EMPTIED when the new lot names none.
Before, a lot without a Work Order left the field as it was, so a certificate whose lot was corrected to a lot
without a Work Order kept the Work Order of the lot it named first (the first case of the rehearsal).

The server rule is `certificate_rules.follow_lot`, run through both controllers' `validate`; the forms' own
`batch_reference` handler is run under node with a stubbed `frappe` (skipped when node is not installed)."""

import json
import os
import shutil
import subprocess
import unittest

from amb_w_tds.tests.test_certificate_links_b2 import Db, cert, save

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOTH = (("COA AMB", "MIX-1"), ("COA AMB2", "POWDER-1"))
OLD, NEW = "LOTE-OLD", "LOTE-NEW"


def lots(product, new_work_order):
	return {
		OLD: {"work_order_ref": "WO-OLD", "item_to_manufacture": product},
		NEW: {"work_order_ref": new_work_order, "item_to_manufacture": product},
	}


def stored_on(doctype, product, lot, **kw):
	"""A stored Draft certificate that named `lot` and carried the Work Order of the old lot."""
	return cert(doctype, product, new=False, before={"batch_reference": lot}, work_order="WO-OLD", **kw)


class TestTheWorkOrderFollowsAChangedLot(unittest.TestCase):
	def test_the_new_lot_names_a_work_order_it_is_set(self):
		for doctype, product in BOTH:
			with self.subTest(doctype=doctype):
				d = stored_on(doctype, product, OLD, batch_reference=NEW)
				self.assertIsNone(save(d, db=Db(lots=lots(product, "WO-NEW")))[0])
				self.assertEqual(d.work_order, "WO-NEW")

	def test_the_new_lot_names_no_work_order_it_is_emptied(self):
		"""The rehearsal's first case: the corrected lot names no Work Order."""
		for doctype, product in BOTH:
			for none in (None, ""):
				with self.subTest(doctype=doctype, none=none):
					d = stored_on(doctype, product, OLD, batch_reference=NEW)
					self.assertIsNone(save(d, db=Db(lots=lots(product, none)))[0])
					self.assertIsNone(d.work_order)

	def test_a_work_order_typed_in_the_save_that_changes_the_lot_does_not_stay(self):
		for doctype, product in BOTH:
			with self.subTest(doctype=doctype):
				d = stored_on(doctype, product, OLD, batch_reference=NEW)
				d.work_order = "TYPED"
				self.assertIsNone(save(d, db=Db(lots=lots(product, None)))[0])
				self.assertIsNone(d.work_order)

	def test_a_lot_where_there_was_none(self):
		for doctype, product in BOTH:
			with self.subTest(doctype=doctype):
				d = stored_on(doctype, product, None, batch_reference=NEW)
				self.assertIsNone(save(d, db=Db(lots=lots(product, None)))[0])
				self.assertIsNone(d.work_order)
				d = stored_on(doctype, product, None, batch_reference=NEW)
				self.assertIsNone(save(d, db=Db(lots=lots(product, "WO-NEW")))[0])
				self.assertEqual(d.work_order, "WO-NEW")

	def test_the_lot_taken_away_empties_it(self):
		for doctype, product in BOTH:
			with self.subTest(doctype=doctype):
				d = stored_on(doctype, product, OLD, batch_reference=None)
				refusal, fake = save(d, db=Db(lots=lots(product, "WO-NEW")))
				self.assertIsNone(refusal)
				self.assertIsNone(d.work_order)
				self.assertNotIn(("Batch AMB", OLD), fake.db.asked)  # the old lot is not read

	def test_a_new_certificate_that_names_a_lot(self):
		"""A copy can carry the Work Order of the certificate it was made from, with another lot."""
		for doctype, product in BOTH:
			with self.subTest(doctype=doctype):
				d = cert(doctype, product, batch_reference=NEW, work_order="WO-OLD")
				self.assertIsNone(save(d, db=Db(lots=lots(product, None)))[0])
				self.assertIsNone(d.work_order)
				d = cert(doctype, product, batch_reference=NEW, work_order="WO-OLD")
				self.assertIsNone(save(d, db=Db(lots=lots(product, "WO-NEW")))[0])
				self.assertEqual(d.work_order, "WO-NEW")


class TestWhatDoesNotChange(unittest.TestCase):
	def test_a_save_that_does_not_change_the_lot_keeps_a_stored_work_order(self):
		"""Narrowest form: a stored value is emptied only by a save that changes the lot."""
		for doctype, product in BOTH:
			with self.subTest(doctype=doctype):
				d = stored_on(doctype, product, NEW, batch_reference=NEW)
				self.assertIsNone(save(d, db=Db(lots=lots(product, None)))[0])
				self.assertEqual(d.work_order, "WO-OLD")

	def test_an_unchanged_lot_that_names_a_work_order_still_writes_it(self):
		for doctype, product in BOTH:
			with self.subTest(doctype=doctype):
				d = stored_on(doctype, product, NEW, batch_reference=NEW)
				self.assertIsNone(save(d, db=Db(lots=lots(product, "WO-NEW")))[0])
				self.assertEqual(d.work_order, "WO-NEW")


# The form script in a vm context: `frappe.ui.form.on` keeps the handlers, `frappe.db.get_value` answers with the lot
# record the test gives (or nothing), and every `frm.set_value` is read back.
RUNNER = r"""
const fs = require("fs"), vm = require("vm");
const cfg = JSON.parse(process.argv[1]);
const out = { set: [], read: [], alerts: [], errors: [] };
const handlers = {};
const loose = () => new Proxy(function () {}, { get: (t, k) => (k === Symbol.toPrimitive ? () => "" : loose()), apply: () => loose() });
const frappe = {
  ui: { form: { on(doctype, h) { handlers[doctype] = Object.assign(handlers[doctype] || {}, h); } } },
  db: { get_value(doctype, name, fields, callback) { out.read.push([doctype, name, fields]); callback(cfg.lot_record); } },
  show_alert(a) { out.alerts.push(a.message); },
  call() {}, utils: loose(), model: loose(), provide() {}, require() {}, realtime: loose(), msgprint() {}, listview_settings: {},
};
const ctx = { frappe, __: (s, a) => (a ? s.replace(/\{(\d)\}/g, (m, i) => a[i]) : s), console: { log() {}, warn() {}, error() {} },
              $: loose(), cur_frm: null, setTimeout() {}, setInterval() {}, window: {}, document: loose(), flt: Number, cint: Number };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), ctx);
const frm = { doc: cfg.doc, set_value(field, value) { out.set.push([field, value]); frm.doc[field] = value; } };
try { handlers[cfg.doctype].batch_reference(frm); } catch (e) { out.errors.push(String(e)); }
console.log(JSON.stringify(out));
"""


class FormBase:
	FOLDER = DOCTYPE = None

	def change_lot(self, doc, lot_record):
		path = os.path.join(PKG, "amb_w_tds", "doctype", self.FOLDER, self.FOLDER + ".js")
		cfg = {"doc": doc, "lot_record": lot_record, "doctype": self.DOCTYPE}
		p = subprocess.run(
			["node", "-e", RUNNER, json.dumps(cfg), path], capture_output=True, text=True, timeout=60
		)
		self.assertEqual(p.returncode, 0, p.stderr)
		out = json.loads(p.stdout.strip().splitlines()[-1])
		self.assertEqual(out["errors"], [])
		return out

	def test_a_lot_with_a_work_order_shows_it(self):
		out = self.change_lot(
			{"batch_reference": NEW, "work_order": "WO-OLD", "product_item": "P"},
			{"item_to_manufacture": "P", "work_order_ref": "WO-NEW"},
		)
		self.assertEqual(out["set"], [["work_order", "WO-NEW"]])

	def test_a_lot_without_a_work_order_empties_the_field(self):
		for none in (None, ""):
			with self.subTest(none=none):
				out = self.change_lot(
					{"batch_reference": NEW, "work_order": "WO-OLD", "product_item": "P"},
					{"item_to_manufacture": "P", "work_order_ref": none},
				)
				self.assertEqual(out["set"], [["work_order", None]])

	def test_the_lot_taken_away_empties_the_field_and_reads_nothing(self):
		out = self.change_lot({"batch_reference": None, "work_order": "WO-OLD", "product_item": "P"}, None)
		self.assertEqual((out["set"], out["read"]), ([["work_order", None]], []))

	def test_a_lot_that_cannot_be_read_changes_nothing(self):
		out = self.change_lot({"batch_reference": NEW, "work_order": "WO-OLD", "product_item": "P"}, None)
		self.assertEqual(out["set"], [])

	def test_the_product_is_still_filled_only_when_empty(self):
		out = self.change_lot(
			{"batch_reference": NEW, "work_order": None, "product_item": None},
			{"item_to_manufacture": "P", "work_order_ref": None},
		)
		self.assertEqual(out["set"], [["work_order", None], ["product_item", "P"]])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmbForm(FormBase, unittest.TestCase):
	FOLDER, DOCTYPE = "coa_amb", "COA AMB"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmb2Form(FormBase, unittest.TestCase):
	FOLDER, DOCTYPE = "coa_amb2", "COA AMB2"


if __name__ == "__main__":
	unittest.main()
