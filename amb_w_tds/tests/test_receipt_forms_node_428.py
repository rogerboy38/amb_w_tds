"""TASKS-428 item F.6 (certificate part), and the form side of item F.2: the COA AMB2 form, RUN under node with a
stubbed `frappe` (skipped when node is not installed).

- a certificate on a specification of type Receipt shows a permanent line that it does not release the lot; the type
  is the server's answer (`amb_w_tds.receipt.form_specification_type`);
- the lot picker sends the certificate's specification to the server;
- the confirmation of the final approval and the withdrawal dialog speak of the Container for a Receipt certificate;
- every new text has its Spanish (and `receipt_line`'s three texts)."""

import json
import os
import re
import shutil
import subprocess
import unittest
from unittest import mock

import frappe

from amb_w_tds import receipt
from amb_w_tds.tests.test_spanish_of_the_round_433 import spanish

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORM = os.path.join(PKG, "amb_w_tds", "doctype", "coa_amb2", "coa_amb2.js")
BANNER = (
	"This is a Receipt certificate (AFRP-051): it releases or rejects only the Container's move out of Powder "
	"Receiving. It does not release the lot and sets no quality status. Accepted = OK, Rejected = Not OK."
)

# `cfg.run` names a function of the form script and `cfg.args` its arguments after `frm` (or none: called with frm
# only); `frappe.call` answers `cfg.reply`, or nothing (`cfg.fail`). What the form shows is read back.
RUNNER = r"""
const fs = require("fs"), vm = require("vm");
const cfg = JSON.parse(process.argv[1]);
const out = { calls: [], comments: [], queries: {}, result: null, errors: [] };
const loose = () => new Proxy(function () {}, { get: (t, k) => (k === Symbol.toPrimitive ? () => "" : loose()), apply: () => loose() });
const escape_html = (txt) => (!txt ? "" : String(txt).replace(/[&<>"'`=]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;", "`": "&#x60;", "=": "&#x3D;" }[c])));
const frappe = {
  ui: { form: { on() {} } },
  call(opts) {
    out.calls.push({ method: opts.method, args: opts.args, quiet: opts.quiet === true });
    if (cfg.fail) return;
    opts.callback(cfg.reply);
  },
  utils: { escape_html }, db: loose(), model: loose(), provide() {}, require() {}, realtime: loose(), msgprint() {}, listview_settings: {},
};
const ctx = { frappe, __: (s, a) => (a ? s.replace(/\{(\d)\}/g, (m, i) => a[i]) : s), console: { log() {}, warn() {}, error() {} },
              $: loose(), cur_frm: null, setTimeout() {}, setInterval() {}, window: {}, document: loose(), flt: Number, cint: Number };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), ctx);
const frm = { doctype: "COA AMB2", doc: cfg.doc || {},
              dashboard: { add_comment(text, color, permanent) { out.comments.push([text, color, permanent]); }, set_headline_alert() {} },
              set_query(field, fn) { out.queries[field] = fn(); } };
try {
  const args = cfg.args ? cfg.args : [frm];
  out.result = ctx[cfg.run](...args);
} catch (e) { out.errors.push(String(e)); }
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestTheForm(unittest.TestCase):
	def run_js(self, **cfg):
		p = subprocess.run(
			["node", "-e", RUNNER, json.dumps(cfg), FORM], capture_output=True, text=True, timeout=60
		)
		self.assertEqual(p.returncode, 0, p.stderr)
		out = json.loads(p.stdout.strip().splitlines()[-1])
		self.assertEqual(out["errors"], [])
		return out

	def test_a_receipt_certificate_shows_the_permanent_line(self):
		out = self.run_js(
			run="show_receipt_comment", doc={"linked_tds": "SPEC-R"}, reply={"message": "Receipt"}
		)
		self.assertEqual(
			out["calls"],
			[
				{
					"method": "amb_w_tds.receipt.form_specification_type",
					"args": {"specification": "SPEC-R"},
					"quiet": True,
				}
			],
		)
		self.assertEqual(out["comments"], [[BANNER, "blue", True]])

	def test_any_other_answer_shows_nothing(self):
		for cfg in (
			dict(reply={"message": "Analysis"}),
			dict(reply={"message": "receipt"}),
			dict(reply={"message": None}),
			dict(reply={}),
			dict(reply=None),
			dict(fail=True),
		):
			out = self.run_js(run="show_receipt_comment", doc={"linked_tds": "SPEC-A"}, **cfg)
			self.assertEqual(out["comments"], [], cfg)

	def test_no_specification_no_call(self):
		out = self.run_js(run="show_receipt_comment", doc={}, reply={"message": "Receipt"})
		self.assertEqual((out["calls"], out["comments"]), ([], []))

	def test_the_picker_sends_the_specification(self):
		out = self.run_js(run="apply_coa_filters", doc={"linked_tds": "SPEC-R"})
		self.assertEqual(
			out["queries"]["batch_reference"],
			{
				"query": "amb_w_tds.amb_w_tds.api.batch_picker.search_batches",
				"filters": {"linked_tds": "SPEC-R"},
			},
		)
		out = self.run_js(run="apply_coa_filters", doc={})
		self.assertEqual(out["queries"]["batch_reference"]["filters"], {"linked_tds": ""})

	def test_the_approval_confirmation_speaks_of_the_container(self):
		preview = {
			"receipt": True,
			"lot": "CONT-<1>",
			"product": "0303",
			"effect": "Container CONT-1 becomes receivable: <b>",
			"held_rows": [],
			"lot_items": ["0303"],
		}
		out = self.run_js(run="approval_lines", args=["COA AMB2", "COA-R1", preview])
		lines = out["result"]
		self.assertEqual(lines[2], "Container: CONT-&lt;1&gt;")
		self.assertEqual(lines[3], "Container CONT-1 becomes receivable: &lt;b&gt;")
		self.assertEqual(len(lines), 4)
		self.assertFalse([line for line in lines if "will become" in line or line.startswith("Lot")])
		preview.update(held_rows=["Pests"])
		lines = self.run_js(run="approval_lines", args=["COA AMB2", "COA-R1", preview])["result"]
		self.assertIn(
			"Nothing changes on Container CONT-&lt;1&gt;: these rows are graded Held: Pests.", lines[3]
		)

	def test_instrument_an_analysis_confirmation_is_as_before(self):
		preview = {
			"receipt": False,
			"lot": "LOT-1",
			"product": "0303",
			"becomes": "Passed",
			"held_rows": [],
			"lot_items": [],
		}
		lines = self.run_js(run="approval_lines", args=["COA AMB2", "COA-1", preview])["result"]
		self.assertIn("Lot LOT-1 will become Passed.", lines)

	def test_the_withdrawal_dialog_speaks_of_the_container_and_lists_no_lot_record(self):
		preview = {
			"receipt": True,
			"lot": "CONT-1",
			"effect": "it takes back the receipt decision",
			"records": [],
			"available": True,
		}
		lines = self.run_js(run="withdrawal_lines", args=["COA AMB2", "COA-R1", "Reject", preview])["result"]
		self.assertEqual(
			lines,
			[
				'"Reject" on COA AMB2 COA-R1: it takes back the receipt decision.',
				"This is a Receipt certificate: it set no lot status, so no lot record changes. A reason is still required.",
				"Give the reason. It is kept on the certificate.",
			],
		)


class TestTheEndpointAndTheTexts(unittest.TestCase):
	def test_the_forms_endpoint_asks_read_on_the_certificate(self):
		fake = mock.Mock()
		with (
			mock.patch.object(receipt, "frappe", fake),
			mock.patch.object(receipt, "specification_type", lambda s: "Receipt"),
		):
			self.assertEqual(receipt.form_specification_type("SPEC-R"), "Receipt")
		fake.has_permission.assert_called_once_with("COA AMB2", "read", throw=True)
		self.assertIn(receipt.form_specification_type, frappe.whitelisted)

	def test_the_refresh_shows_it(self):
		with open(FORM, encoding="utf-8") as f:
			text = f.read()
		refresh = text[
			text.index("    refresh: function(frm) {") : text.index(
				"\n    },", text.index("    refresh: function(frm) {")
			)
		]
		self.assertIn("show_receipt_comment(frm);", refresh)

	def test_every_new_text_has_its_spanish(self):
		es = spanish()
		with open(FORM, encoding="utf-8") as f:
			text = f.read()
		texts = [
			t
			for t in re.findall(r"""__\((['"])((?:(?!\1).|\\.)*)\1""", text)
			if "Receipt" in t[1] or "Container" in t[1]
		]
		self.assertEqual(len(texts), 4)
		for _quote, source in texts:
			source = source.replace("\\'", "'")
			self.assertTrue(es.get((source, "")), source)
			self.assertEqual(
				sorted(re.findall(r"\{\d\}", source)), sorted(re.findall(r"\{\d\}", es[(source, "")]))
			)
		for source in (
			"Give the reason. It is kept on the certificate.",
			"Receipt: pending",
			"Receipt: OK ({0})",
			"Receipt: rejected ({0})",
		):
			self.assertTrue(es.get((source, "")), source)


if __name__ == "__main__":
	unittest.main()
