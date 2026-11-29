"""TASKS-421 (decision 422): the certificate forms' hand-hold line, RUN under node. `show_lot_hold_line` of
`coa_amb.js` and of `coa_amb2.js` is loaded with a stubbed `frappe` and called with a stubbed endpoint answer; what
it puts on the form's headline is read back. Skipped when node is not installed. Test file only: the two form scripts
and the endpoint are not changed by this task."""

import json
import os
import shutil
import subprocess
import unittest

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The form script runs in a vm context. `frappe.call` answers as the test says: {"reply": <what the callback gets>},
# or {"fail": true} (a failed request: the callback is never called, as Frappe does on an error). `escape_html` is
# Frappe 16.17.5's own rule (`frappe.utils.escape_html` in utils.js: seven characters); `__` fills {0}, {1}.
RUNNER = r"""
const fs = require("fs"), vm = require("vm");
const cfg = JSON.parse(process.argv[1]);
const out = { calls: [], lines: [], errors: [] };
const loose = () => new Proxy(function () {}, { get: (t, k) => (k === Symbol.toPrimitive ? () => "" : loose()), apply: () => loose() });
const escape_html = (txt) => (!txt ? "" : String(txt).replace(/[&<>"'`=]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;", "`": "&#x60;", "=": "&#x3D;" }[c])));
const frappe = {
  ui: { form: { on() {} } },
  call(opts) {
    out.calls.push({ method: opts.method, args: opts.args, quiet: opts.quiet === true });
    if (cfg.fail) return;                       // a failed request: no callback
    opts.callback(cfg.reply);
  },
  utils: { escape_html },
  db: loose(), model: loose(), provide() {}, require() {}, realtime: loose(), msgprint() {}, listview_settings: {},
};
const ctx = { frappe, __: (s, a) => (a ? s.replace(/\{(\d)\}/g, (m, i) => a[i]) : s), console: { log() {}, warn() {}, error() {} },
              $: loose(), cur_frm: null, setTimeout() {}, setInterval() {}, window: {}, document: loose(), flt: Number, cint: Number };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), ctx);
const frm = { doc: cfg.doc, dashboard: { set_headline_alert(text, color) { out.lines.push([text, color]); } } };
try { ctx.show_lot_hold_line(frm); } catch (e) { out.errors.push(String(e)); }
console.log(JSON.stringify(out));
"""

TAIL = (
	" Its stock cannot leave until the hold is lifted. This certificate's state is not changed by the hold."
)
NAMELESS = "This certificate's lot record, or a record above it, is on a hand hold."


class Base:
	"""The same six cases for each certificate form (decision 422)."""

	FOLDER = None

	def run_js(self, lot="LOT-C", **cfg):
		path = os.path.join(PKG, "amb_w_tds", "doctype", self.FOLDER, self.FOLDER + ".js")
		p = subprocess.run(
			["node", "-e", RUNNER, json.dumps(dict(cfg, doc={"batch_reference": lot})), path],
			capture_output=True,
			text=True,
			timeout=60,
		)
		self.assertEqual(p.returncode, 0, p.stderr)
		return json.loads(p.stdout.strip().splitlines()[-1])

	def held(self, **message):
		return self.run_js(reply={"message": message})

	def test_it_asks_the_endpoint_once_quietly_for_the_certificates_lot(self):
		out = self.held(is_held=False, held=None)
		self.assertEqual(
			out["calls"],
			[{"method": "amb_w_tds.api.lot_hold.held_record_of", "args": {"lot": "LOT-C"}, "quiet": True}],
		)

	def test_not_held_no_line(self):
		out = self.held(is_held=False, held=None)
		self.assertEqual((out["lines"], out["errors"]), ([], []))
		# ... also when a name comes with "not held": the flag decides, not the name
		out = self.held(is_held=False, held="LOT-L")
		self.assertEqual((out["lines"], out["errors"]), ([], []))

	def test_held_with_no_name_the_nameless_sentence_with_no_record_name_in_it(self):
		out = self.held(is_held=True, held=None)
		self.assertEqual(out["lines"], [[NAMELESS + TAIL, "orange"]])
		self.assertNotIn("LOT-C", out["lines"][0][0])  # not even the certificate's own lot

	def test_held_by_the_certificates_own_lot_record_the_named_line(self):
		out = self.held(is_held=True, held="LOT-C")
		self.assertEqual(out["lines"], [["Lot record LOT-C is on a hand hold." + TAIL, "orange"]])

	def test_held_by_a_record_above_the_line_names_both_records(self):
		out = self.held(is_held=True, held="LOT-L")
		self.assertEqual(
			out["lines"],
			[
				[
					"Lot record LOT-L, above this certificate's lot record LOT-C, is on a hand hold." + TAIL,
					"orange",
				]
			],
		)

	def test_a_name_carrying_markup_characters_arrives_escaped(self):
		out = self.held(is_held=True, held='<b onclick="x">L&1</b>')
		(line,) = out["lines"]
		self.assertIn("&lt;b onclick&#x3D;&quot;x&quot;&gt;L&amp;1&lt;/b&gt;", line[0])
		self.assertNotIn("<b", line[0])
		# the certificate's own lot name too, in both named lines
		out = self.run_js(lot="<i>C</i>", reply={"message": {"is_held": True, "held": "LOT-L"}})
		self.assertIn("&lt;i&gt;C&lt;/i&gt;", out["lines"][0][0])
		self.assertNotIn("<i>", out["lines"][0][0])
		out = self.run_js(lot="<i>C</i>", reply={"message": {"is_held": True, "held": "<i>C</i>"}})
		self.assertEqual(
			out["lines"], [["Lot record &lt;i&gt;C&lt;/i&gt; is on a hand hold." + TAIL, "orange"]]
		)

	def test_the_call_fails_or_answers_nothing_no_line_and_no_error(self):
		for cfg in (
			dict(fail=True),
			dict(reply={}),
			dict(reply={"message": None}),
			dict(reply={"message": {}}),
		):
			with self.subTest(cfg=cfg):
				out = self.run_js(**cfg)
				self.assertEqual((out["lines"], out["errors"]), ([], []))
				self.assertEqual(len(out["calls"]), 1)

	def test_a_certificate_with_no_lot_asks_nothing(self):
		out = self.run_js(lot=None, reply={"message": {"is_held": True, "held": None}})
		self.assertEqual((out["calls"], out["lines"], out["errors"]), ([], [], []))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmbForm(Base, unittest.TestCase):
	FOLDER = "coa_amb"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmb2Form(Base, unittest.TestCase):
	FOLDER = "coa_amb2"


if __name__ == "__main__":
	unittest.main()
