"""TASKS-425 item G.4 (decision 448), DB-free: two display defects.

1. The cancel of a customer certificate (COA AMB) no longer writes an Error Log: `on_cancel` no longer calls
   `revert_product_quality_status`, whose write of three Item fields that exist on no site failed and was logged at
   every cancel. The method stays, as the two after-share steps do (decision 341).
2. On an Approved internal certificate (COA AMB2) the form's menu offers neither "Rename" nor "Delete"; the server's
   refusal of both stays. The form's own function is run under node with a stubbed menu (skipped without node)."""

import inspect
import json
import os
import shutil
import subprocess
import unittest
from unittest import mock

import frappe

from amb_w_tds import cancel_role
from amb_w_tds import certificate_rules as rules
from amb_w_tds.amb_w_tds.doctype.coa_amb import coa_amb as amb
from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2 as amb2

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ITEM_FIELDS = ("last_coa_date", "last_coa_result", "last_coa_reference")


def _throw(msg, *a, **k):
	raise frappe.ValidationError(msg)


class TestTheCancelWritesNoErrorLog(unittest.TestCase):
	def setUp(self):
		# TASKS-427 item B.3 (decision 463): who may cancel is not what this class tests (`test_cancel_role_427`)
		allowed = mock.patch.object(cancel_role, "missing", lambda doc: None)
		allowed.start()
		self.addCleanup(allowed.stop)

	def cancel(self):
		"""`on_cancel` of a COA AMB with the real `revert_product_quality_status` in place, on a site whose Item
		has none of the three fields (the write raises, as the database does for an unknown column)."""
		d = object.__new__(amb.COAAMB)
		d.__dict__.update(
			doctype="COA AMB", name="COA-1", batch_reference="LOT-1", product_item="ITEM-1", docstatus=2
		)
		db = mock.Mock()
		db.set_value.side_effect = Exception("Unknown column 'last_coa_date' in 'field list'")
		with (
			mock.patch.object(rules, "withdraw_on_cancel") as withdraw,
			mock.patch.object(frappe, "log_error") as log_error,
			mock.patch.object(frappe, "db", db),
			mock.patch.object(frappe, "msgprint"),
			mock.patch.object(amb, "_", lambda s: s),
		):
			d.on_cancel()
		return withdraw, log_error, db

	def test_no_error_log_and_no_write_of_the_item(self):
		withdraw, log_error, db = self.cancel()
		log_error.assert_not_called()
		db.set_value.assert_not_called()
		self.assertEqual(withdraw.call_count, 1)  # the release is still taken back

	def test_the_method_was_what_logged_and_it_stays_in_place(self):
		"""Called by hand it still fails and logs, on a site without the fields: it is kept, not repaired."""
		d = object.__new__(amb.COAAMB)
		d.__dict__.update(doctype="COA AMB", name="COA-1", product_item="ITEM-1")
		db = mock.Mock()
		db.set_value.side_effect = Exception("Unknown column 'last_coa_date' in 'field list'")
		with mock.patch.object(frappe, "log_error") as log_error, mock.patch.object(frappe, "db", db):
			d.revert_product_quality_status()
		self.assertEqual(log_error.call_count, 1)
		self.assertEqual(db.set_value.call_args.args[:2], ("Item", "ITEM-1"))
		self.assertEqual(tuple(db.set_value.call_args.args[2]), ITEM_FIELDS)
		self.assertTrue(callable(getattr(amb.COAAMB, "revert_product_quality_status", None)))
		self.assertIn("decision 299", inspect.getsource(amb.COAAMB.on_cancel))

	def test_the_internal_certificates_cancel_is_as_before(self):
		"""COA AMB2's own method writes only the fields the site has, so it never logged; it is still called."""
		d = object.__new__(amb2.COAAMB2)
		d.__dict__.update(doctype="COA AMB2", name="COA2-1", product_item="ITEM-1", docstatus=2)
		db = mock.Mock()
		meta = mock.Mock()
		meta.has_field.return_value = False
		with (
			mock.patch.object(frappe, "log_error") as log_error,
			mock.patch.object(frappe, "db", db),
			mock.patch.object(frappe, "get_meta", return_value=meta),
			mock.patch.object(frappe, "msgprint"),
			mock.patch.object(amb2, "_", lambda s: s),
		):
			d.on_cancel()
		log_error.assert_not_called()
		db.set_value.assert_not_called()
		self.assertEqual([c.args[0] for c in meta.has_field.call_args_list], list(ITEM_FIELDS))


# The form script in a vm context. The form's menu is a list of entries; `$` wraps one entry the way the function
# reads it (`find(".menu-item-label").text()`, `remove()`); what is left in the menu is read back.
RUNNER = r"""
const fs = require("fs"), vm = require("vm");
const cfg = JSON.parse(process.argv[1]);
const out = { left: [], errors: [], selectors: [] };
const loose = () => new Proxy(function () {}, { get: (t, k) => (k === Symbol.toPrimitive ? () => "" : loose()), apply: () => loose() });
const frappe = { ui: { form: { on() {} } }, call() {}, utils: loose(), db: loose(), model: loose(), provide() {}, require() {},
                 realtime: loose(), msgprint() {}, listview_settings: {} };
let entries = cfg.menu.map((label) => ({ label, gone: false }));
const wrap = (entry) => ({
  find(selector) { out.selectors.push(selector); return { text: () => (selector === ".menu-item-label" ? "  " + entry.label + " " : "") }; },
  remove() { entry.gone = true; },
});
const $ = (entry) => wrap(entry);
const menu = { find(selector) { out.selectors.push(selector); return { each(fn) { entries.forEach((e) => fn.call(e)); } }; } };
const translations = cfg.translations || {};
const ctx = { frappe, __: (s) => translations[s] || s, console: { log() {}, warn() {}, error() {} }, $, cur_frm: null,
              setTimeout() {}, setInterval() {}, window: {}, document: loose(), flt: Number, cint: (v) => parseInt(v) || 0 };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), ctx);
const frm = { doc: cfg.doc, page: cfg.no_menu ? {} : { menu } };
try { ctx.hide_rename_and_delete_when_approved(frm); } catch (e) { out.errors.push(String(e)); }
out.left = entries.filter((e) => !e.gone).map((e) => e.label);
console.log(JSON.stringify(out));
"""

MENU = ["Print", "Duplicate", "Rename", "Reload", "Delete", "Customize"]


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestTheApprovedInternalCertificatesMenu(unittest.TestCase):
	def menu_after(self, doc, menu=MENU, **cfg):
		path = os.path.join(PKG, "amb_w_tds", "doctype", "coa_amb2", "coa_amb2.js")
		p = subprocess.run(
			["node", "-e", RUNNER, json.dumps(dict(cfg, doc=doc, menu=menu)), path],
			capture_output=True,
			text=True,
			timeout=60,
		)
		self.assertEqual(p.returncode, 0, p.stderr)
		out = json.loads(p.stdout.strip().splitlines()[-1])
		self.assertEqual(out["errors"], [])
		return out["left"]

	def test_approved_rename_and_delete_are_gone_and_nothing_else(self):
		left = self.menu_after({"name": "COA2-1", "docstatus": 0, "workflow_state": "Approved"})
		self.assertEqual(left, ["Print", "Duplicate", "Reload", "Customize"])

	def test_every_other_state_keeps_both(self):
		for state in ("Draft", "Validated", "Pending Supervisor", None):
			with self.subTest(state=state):
				left = self.menu_after({"name": "COA2-1", "docstatus": 0, "workflow_state": state})
				self.assertEqual(left, MENU)

	def test_a_new_certificate_and_a_submitted_one_are_not_touched(self):
		self.assertEqual(
			self.menu_after({"__islocal": 1, "docstatus": 0, "workflow_state": "Approved"}), MENU
		)
		self.assertEqual(self.menu_after({"name": "X", "docstatus": 1, "workflow_state": "Approved"}), MENU)

	def test_the_entries_are_found_by_their_translated_label(self):
		spanish = {"Rename": "Renombrar", "Delete": "Eliminar"}
		menu = ["Imprimir", "Renombrar", "Eliminar", "Rename"]
		left = self.menu_after(
			{"name": "COA2-1", "docstatus": 0, "workflow_state": "Approved"}, menu=menu, translations=spanish
		)
		self.assertEqual(left, ["Imprimir", "Rename"])

	def test_a_form_without_a_menu_raises_nothing(self):
		doc = {"name": "COA2-1", "docstatus": 0, "workflow_state": "Approved"}
		self.assertEqual(self.menu_after(doc, no_menu=True), MENU)

	def test_the_refresh_calls_it_and_the_customer_form_has_none(self):
		with open(
			os.path.join(PKG, "amb_w_tds", "doctype", "coa_amb2", "coa_amb2.js"), encoding="utf-8"
		) as f:
			text = f.read()
		refresh = text[text.index("refresh: function(frm) {") : text.index("linked_tds: function(frm) {")]
		self.assertIn("hide_rename_and_delete_when_approved(frm);", refresh)
		with open(os.path.join(PKG, "amb_w_tds", "doctype", "coa_amb", "coa_amb.js"), encoding="utf-8") as f:
			self.assertNotIn("hide_rename_and_delete_when_approved", f.read())


class TestTheServersRefusalStays(unittest.TestCase):
	def test_rename_and_delete_of_an_approved_internal_certificate_are_still_refused(self):
		d = object.__new__(amb2.COAAMB2)
		d.__dict__.update(doctype="COA AMB2", name="COA2-1", docstatus=0, workflow_state="Approved")
		approved = frappe._dict(workflow_state="Approved", docstatus=0)
		db = mock.Mock()
		db.get_value.return_value = approved
		with (
			mock.patch.object(amb2.frappe, "db", db),
			mock.patch.object(amb2, "_", lambda s: s),
			mock.patch.object(frappe, "throw", _throw),
		):
			with self.assertRaises(frappe.ValidationError) as rename:
				d.before_rename("COA2-1", "COA2-NEW")
			with self.assertRaises(frappe.ValidationError) as delete:
				d.on_trash()
		self.assertIn("cannot be renamed", str(rename.exception))
		self.assertIn("cannot be deleted", str(delete.exception))


if __name__ == "__main__":
	unittest.main()
