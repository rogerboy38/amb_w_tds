"""TASKS-433 item C.4 (decision 492): a dialog that shows the server's preview offers no way to run an action the
preview already refuses. The two certificate forms are RUN under node with a stubbed `frappe` (skipped when node is
not installed); the workflow action is chosen as the framework does it (`before_workflow_action`), the server's
answer to `release_preview.for_action` is given by the test, and what the form shows and calls is read back.

The dialogs of this app that show a preview before an action are two, in each form script: the confirmation of the
final approval and the reason dialog of a withdrawal (the Reject of an Approved certificate, the Cancel of a shared
one). The share shows no preview. What in the answer means "the server will refuse": `not_allowed`, `refused`, and
for the approval a row graded Held (`held_rows`)."""

import csv
import json
import os
import re
import shutil
import subprocess
import unittest

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORMS = {"coa_amb": "COA AMB", "coa_amb2": "COA AMB2"}

# `frappe.call` answers `for_action` with `cfg.preview`, or fails (`cfg.fail`: the error handler runs, the callback
# does not, as Frappe does); every call is recorded. A Dialog is recorded with what it offers; `cfg.press` presses
# one of its buttons, or answers the confirmation ("yes" / "no").
RUNNER = r"""
const fs = require("fs"), vm = require("vm");
const cfg = JSON.parse(process.argv[1]);
const out = { calls: [], dialogs: [], confirms: [], messages: [], resolved: false, freeze: 0, unfreeze: 0, reloads: 0, errors: [], hidden: null, pressed: null };
const handlers = {};
const loose = () => new Proxy(function () {}, { get: (t, k) => (k === Symbol.toPrimitive ? () => "" : loose()), apply: () => loose() });
const escape_html = (txt) => (!txt ? "" : String(txt).replace(/[&<>"'`=]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;", "`": "&#x60;", "=": "&#x3D;" }[c])));
let answer = null;
class Dialog {
  constructor(opts) {
    this.opts = opts; this.hidden = false; Dialog.last = this;
    out.dialogs.push({ title: opts.title, primary: opts.primary_action_label || null, secondary: opts.secondary_action_label || null,
                       has_secondary_action: typeof opts.secondary_action === "function",
                       fields: (opts.fields || []).map((f) => ({ fieldtype: f.fieldtype, fieldname: f.fieldname, options: f.options || null, reqd: f.reqd || 0 })) });
  }
  show() {} hide() { this.hidden = true; } disable_primary_action() {} enable_primary_action() {}
}
const frappe = {
  ui: { form: { on(doctype, h) { handlers[doctype] = Object.assign(handlers[doctype] || {}, h); } }, Dialog },
  call(opts) {
    out.calls.push(opts.method);
    if (opts.method.endsWith(".for_action")) {
      if (cfg.fail) { opts.error && opts.error(); return; }
      opts.callback({ message: cfg.preview });
      return;
    }
    opts.callback && opts.callback({ message: {} });
  },
  confirm(message, yes, no) { out.confirms.push(message); answer = { yes, no }; },
  dom: { unfreeze() { out.unfreeze += 1; }, freeze() { out.freeze += 1; } },
  msgprint(m) { out.messages.push(m); },
  utils: { escape_html }, db: loose(), model: loose(), provide() {}, require() {}, realtime: loose(), listview_settings: {},
};
const ctx = { frappe, __: (s, a) => (a ? s.replace(/\{(\d)\}/g, (m, i) => a[i]) : s), console: { log() {}, warn() {}, error() {} },
              $: loose(), cur_frm: null, setTimeout() {}, setInterval() {}, window: {}, document: loose(), flt: Number, cint: Number, Promise };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), ctx);
const frm = { doctype: cfg.doctype, doc: { name: "COA-1" }, selected_workflow_action: cfg.action, reload_doc() { out.reloads += 1; } };
(async () => {
  try {
    handlers[cfg.doctype].before_workflow_action(frm).then(() => { out.resolved = true; });
    await new Promise((r) => setImmediate(r));
    if (cfg.press === "primary" && Dialog.last) { Dialog.last.opts.primary_action({ reason: cfg.typed }); out.pressed = "primary"; }
    if (cfg.press === "secondary" && Dialog.last && Dialog.last.opts.secondary_action) { Dialog.last.opts.secondary_action(); out.pressed = "secondary"; }
    if ((cfg.press === "yes" || cfg.press === "no") && answer) { answer[cfg.press](); out.pressed = cfg.press; }
    await new Promise((r) => setImmediate(r));
    out.hidden = Dialog.last ? Dialog.last.hidden : null;
    out.refuses = ctx.preview_refuses(cfg.preview);
  } catch (e) { out.errors.push(String(e)); }
  out.selected = frm.selected_workflow_action;
  console.log(JSON.stringify(out));
})();
"""

FOR_ACTION = "amb_w_tds.api.release_preview.for_action"
WITHDRAW = "amb_w_tds.api.release_preview.withdraw"
NOT_OFFERED = {
	"approval": "The server would refuse this approval, so it is not offered here. Nothing was changed.",
	"withdrawal": "The server would refuse this action, so it is not offered here. Nothing was changed.",
}
GIVE_THE_REASON = "Give the reason."
LOT_REFUSAL = "Lot record LOT-1 has a Container without barrel serials"


def approval(**kw):
	"""What `for_action` answers for a final approval the server will carry out; `kw` changes it."""
	answer = {
		"kind": "approval",
		"action": "Approve",
		"doctype": "COA AMB",
		"name": "COA-1",
		"product": "ITEM-1",
		"product_name": "Invented product",
		"lot": "LOT-1",
		"lot_items": ["ITEM-1"],
		"held_rows": [],
		"result": "Pass",
		"by_result": "Passed",
		"available": True,
		"refused": None,
		"becomes": "Passed",
		"outcome": "lot record LOT-1 is released (Passed)",
		"records": [],
	}
	answer.update(kw)
	return answer


def withdrawal(**kw):
	answer = {
		"kind": "withdrawal",
		"action": "Reject",
		"not_allowed": None,
		"doctype": "COA AMB",
		"name": "COA-1",
		"lot": "LOT-1",
		"effect": "it takes the release away from lot record LOT-1",
		"released": True,
		"available": True,
		"refused": None,
		"becomes": "Pending",
		"outcome": "lot record LOT-1 is taken back to Pending",
		"records": [{"record": "LOT-1", "level": "1", "from": "Passed", "to": "Pending", "source_to": ""}],
	}
	answer.update(kw)
	return answer


class FormBase:
	FOLDER = None

	def form(self, preview, action="Approve", **cfg):
		path = os.path.join(PKG, "amb_w_tds", "doctype", self.FOLDER, self.FOLDER + ".js")
		cfg = dict(cfg, preview=preview, action=action, doctype=FORMS[self.FOLDER])
		p = subprocess.run(
			["node", "-e", RUNNER, json.dumps(cfg), path], capture_output=True, text=True, timeout=60
		)
		self.assertEqual(p.returncode, 0, p.stderr)
		out = json.loads(p.stdout.strip().splitlines()[-1])
		self.assertEqual(out["errors"], [])
		return out

	def only_close(self, out, kind):
		"""The one dialog of `out` shows the refusal and offers only Close. -> its text."""
		self.assertEqual(out["confirms"], [])  # no question with a Yes
		self.assertEqual(len(out["dialogs"]), 1)
		dialog = out["dialogs"][0]
		self.assertEqual(
			(dialog["primary"], dialog["secondary"], dialog["has_secondary_action"]), ("Close", None, False)
		)
		self.assertEqual([f["fieldtype"] for f in dialog["fields"]], ["HTML"])  # no reason is asked
		text = dialog["fields"][0]["options"]
		self.assertTrue(text.endswith(f"<p>{NOT_OFFERED[kind]}</p>"), text)
		self.assertNotIn("Approve it?", text)
		self.assertNotIn(GIVE_THE_REASON, text)
		self.assertTrue(out["refuses"])
		return text

	def nothing_ran(self, out):
		self.assertEqual(out["calls"], [FOR_ACTION])  # the preview, and no other call
		self.assertEqual((out["resolved"], out["reloads"], out["freeze"]), (False, 0, 0))
		self.assertIsNone(out["selected"])  # the action is dropped
		self.assertEqual(out["unfreeze"], 1)  # the page is given back

	# --- the final approval -------------------------------------------------------------------------------------

	def test_approval_a_held_row_only_close(self):
		preview = approval(held_rows=["Appearance", "Odour"], result="Partial", becomes=None, outcome=None)
		for press in (None, "primary"):
			with self.subTest(press=press):
				out = self.form(preview, press=press)
				text = self.only_close(out, "approval")
				self.assertIn("these rows are graded Held: Appearance, Odour", text)
				self.nothing_ran(out)
				self.assertEqual(out["hidden"], press == "primary")  # Close closes, and does nothing else
		self.assertEqual(self.form(preview)["dialogs"][0]["title"], "Final approval")

	def test_approval_the_lot_app_refuses_only_close(self):
		preview = approval(refused=LOT_REFUSAL, becomes=None, outcome=None)
		for press in (None, "primary", "yes", "secondary"):
			with self.subTest(press=press):
				out = self.form(preview, press=press)
				text = self.only_close(out, "approval")
				self.assertIn(f"the lot app refuses this approval: {LOT_REFUSAL}", text)
				self.nothing_ran(out)
				# there is no Yes and no second button to press
				self.assertEqual(out["pressed"], "primary" if press == "primary" else None)

	def test_approval_a_missing_right_only_close(self):
		"""`for_action` sends `not_allowed` with a withdrawal today; were it sent with an approval, it refuses too."""
		out = self.form(approval(not_allowed="COA AMB COA-1: your user may not approve."), press="primary")
		self.only_close(out, "approval")
		self.nothing_ran(out)

	def test_approval_the_refusal_text_arrives_escaped(self):
		out = self.form(approval(refused="<b onclick=x>no</b>", lot="<i>L</i>", becomes=None))
		text = self.only_close(out, "approval")
		self.assertIn("&lt;b onclick&#x3D;x&gt;no&lt;/b&gt;", text)
		for raw in ("<b", "<i>"):
			self.assertNotIn(raw, text)

	def test_approval_allowed_the_confirmation_is_offered_as_before(self):
		for preview in (
			approval(),
			approval(result="Fail", becomes="Failed", outcome="lot record LOT-1 is Failed"),
			approval(lot=None, lot_items=[], becomes=None, outcome=None, by_result=None),  # no lot: no change
			approval(
				result="Pending", becomes=None, outcome=None, by_result=None
			),  # a result that maps to nothing
			approval(available=False, becomes=None, outcome=None),  # a lot app without the preview
			approval(held_rows=None, refused=""),
		):
			with self.subTest(preview=preview):
				out = self.form(preview, press="yes")
				self.assertEqual((len(out["confirms"]), out["dialogs"]), (1, []))
				self.assertTrue(out["confirms"][0].endswith("<p>Approve it?</p>"))
				self.assertNotIn(NOT_OFFERED["approval"], out["confirms"][0])
				self.assertFalse(out["refuses"])
				# Yes goes on with the framework's own action
				self.assertEqual((out["resolved"], out["freeze"], out["selected"]), (True, 1, "Approve"))
				self.assertEqual(out["calls"], [FOR_ACTION])
		out = self.form(approval(), press="no")
		self.assertEqual((out["resolved"], out["selected"]), (False, None))

	# --- the withdrawal -----------------------------------------------------------------------------------------

	def test_withdrawal_the_lot_app_refuses_only_close(self):
		for action in ("Reject", "Cancel"):
			preview = withdrawal(action=action, refused=LOT_REFUSAL, becomes=None, outcome=None, records=[])
			for press in (None, "primary", "secondary"):
				with self.subTest(action=action, press=press):
					out = self.form(preview, action=action, press=press, typed="a reason typed anyway")
					text = self.only_close(out, "withdrawal")
					self.assertIn(
						f"The lot app refuses this action for lot record LOT-1: {LOT_REFUSAL}", text
					)
					self.nothing_ran(out)
					self.assertNotIn(WITHDRAW, out["calls"])
					self.assertEqual(out["dialogs"][0]["title"], "Withdraw the approval")
					self.assertEqual(out["hidden"], press == "primary")

	def test_withdrawal_a_missing_right_is_a_message_without_a_button_as_before(self):
		sentence = "COA AMB COA-1: your user holds the role Sales Manager and may only share."
		out = self.form(withdrawal(not_allowed=sentence), action="Reject", press="primary", typed="a reason")
		self.assertEqual((out["dialogs"], out["confirms"]), ([], []))
		self.assertEqual(
			out["messages"], [{"title": "Not permitted", "indicator": "red", "message": sentence}]
		)
		self.nothing_ran(out)
		self.assertTrue(out["refuses"])

	def test_withdrawal_allowed_the_reason_is_asked_as_before(self):
		for preview in (
			withdrawal(),
			withdrawal(lot=None, records=[], becomes=None, outcome=None),
			withdrawal(
				available=False, records=[], becomes=None, outcome=None
			),  # a lot app without the preview
		):
			with self.subTest(preview=preview):
				out = self.form(preview, action="Reject", press="primary", typed="the wrong lot was chosen")
				self.assertEqual(len(out["dialogs"]), 1)
				dialog = out["dialogs"][0]
				self.assertEqual(
					(dialog["primary"], dialog["secondary"], dialog["has_secondary_action"]),
					("Reject", "Do not withdraw", True),
				)
				self.assertEqual([f["fieldname"] for f in dialog["fields"]], ["what", "reason"])
				self.assertIn(GIVE_THE_REASON, dialog["fields"][0]["options"])
				self.assertNotIn(NOT_OFFERED["withdrawal"], dialog["fields"][0]["options"])
				self.assertFalse(out["refuses"])
				self.assertEqual(out["calls"], [FOR_ACTION, WITHDRAW])
				self.assertEqual((out["hidden"], out["reloads"]), (True, 1))

	def test_held_rows_refuse_an_approval_only(self):
		"""Review of TASKS-433, finding 15: `preview_refuses` reads `held_rows` for the final approval and for no
		other kind. A withdrawal's answer carries none today; one that did (a Reject of a certificate with a row
		graded Held is a withdrawal the server carries out) must still be asked its reason."""
		held = ["Appearance", "Odour"]
		out = self.form(withdrawal(held_rows=held), action="Reject", press="primary", typed="the wrong lot")
		self.assertFalse(out["refuses"])
		self.assertEqual(len(out["dialogs"]), 1)
		dialog = out["dialogs"][0]
		self.assertEqual((dialog["primary"], dialog["secondary"]), ("Reject", "Do not withdraw"))
		self.assertEqual([f["fieldname"] for f in dialog["fields"]], ["what", "reason"])
		self.assertIn(GIVE_THE_REASON, dialog["fields"][0]["options"])
		self.assertNotIn(NOT_OFFERED["withdrawal"], dialog["fields"][0]["options"])
		self.assertEqual(out["calls"], [FOR_ACTION, WITHDRAW])
		# an action without a preview that carried the key goes on
		out = self.form({"kind": None, "action": "Review", "held_rows": held}, action="Review")
		self.assertEqual((out["resolved"], out["dialogs"], out["refuses"]), (True, [], False))
		# and the same rows on an approval do refuse it
		out = self.form(approval(held_rows=held, becomes=None, outcome=None))
		self.assertTrue(out["refuses"])
		self.only_close(out, "approval")

	# --- every other action, and a preview that cannot be read -------------------------------------------------

	def test_an_action_without_a_preview_goes_on_as_before(self):
		for action in ("Review", "Submit for Sales Approval", "Return for correction"):
			out = self.form({"kind": None, "action": action}, action=action)
			self.assertEqual((out["resolved"], out["dialogs"], out["confirms"]), (True, [], []), action)
			self.assertEqual((out["selected"], out["refuses"]), (action, False))

	def test_the_preview_call_fails_the_action_is_not_run_and_nothing_is_offered(self):
		"""As before this item: the framework shows the failed call's own error; the form shows no dialog and no
		question, gives the page back and drops the action."""
		for action in ("Approve", "Reject"):
			out = self.form(None, action=action, fail=True, press="primary")
			self.assertEqual((out["dialogs"], out["confirms"], out["messages"]), ([], [], []), action)
			self.nothing_ran(out)

	# --- the source ---------------------------------------------------------------------------------------------

	def source(self):
		path = os.path.join(PKG, "amb_w_tds", "doctype", self.FOLDER, self.FOLDER + ".js")
		with open(path, encoding="utf-8") as f:
			return f.read()

	def function(self, name):
		text = self.source()
		block = text[text.index(f"function {name}(") :]
		return block[: block.index("\n}\n")]

	def test_the_refusal_dialog_can_call_nothing(self):
		block = self.function("show_preview_refusal")
		for word in ("frappe.call", "go_on", "resolve", "secondary_action", "apply_workflow", "frm.save"):
			self.assertNotIn(word, block, word)
		self.assertIn("primary_action: () => refusal.hide()", block)
		self.assertIn("frm.selected_workflow_action = null;", block)

	def test_both_dialogs_ask_the_same_question_before_they_offer_anything(self):
		for name, offer in (
			("confirm_final_approval", "frappe.confirm("),
			("ask_withdrawal_reason", "new frappe.ui.Dialog("),
		):
			block = self.function(name)
			self.assertLess(block.index("if (preview_refuses(preview)) {"), block.index(offer), name)
			self.assertLess(block.index("show_preview_refusal("), block.index(offer), name)
		# and these are all the callers of the server's preview in the form script
		self.assertEqual(self.source().count("release_preview.for_action"), 2)  # a comment and the call
		self.assertEqual(
			len(re.findall(r"method: 'amb_w_tds\.api\.release_preview\.for_action'", self.source())), 1
		)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmbForm(FormBase, unittest.TestCase):
	FOLDER = "coa_amb"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmb2Form(FormBase, unittest.TestCase):
	FOLDER = "coa_amb2"


class TestBothFormsAndTheirSpanish(unittest.TestCase):
	def blocks(self):
		found = {}
		for folder in FORMS:
			with open(
				os.path.join(PKG, "amb_w_tds", "doctype", folder, folder + ".js"), encoding="utf-8"
			) as f:
				text = f.read()
			found[folder] = "".join(
				text[text.index(f"function {name}(") :].split("\n}\n")[0]
				for name in (
					"preview_refuses",
					"show_preview_refusal",
					"ask_withdrawal_reason",
					"confirm_final_approval",
				)
			)
		return found

	def test_the_two_form_scripts_carry_the_same_code(self):
		blocks = self.blocks()
		self.assertEqual(blocks["coa_amb"], blocks["coa_amb2"])

	def test_no_other_script_of_the_app_asks_the_servers_preview(self):
		callers = []
		for folder, _dirs, files in os.walk(PKG):
			if "node_modules" in folder:
				continue
			for name in files:
				if name.endswith((".js", ".html", ".vue", ".ts")):
					with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as f:
						if "release_preview" in f.read():
							callers.append(name)
		self.assertEqual(sorted(callers), ["coa_amb.js", "coa_amb2.js"])

	def test_the_new_texts_have_their_spanish(self):
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf-8", newline="") as f:
			spanish = {r[0]: r[1] for r in csv.reader(f) if r}
		block = self.blocks()["coa_amb"]
		for source in (*NOT_OFFERED.values(), "Close", "Final approval", "Withdraw the approval"):
			self.assertIn(f"__('{source}')", block, source)
			self.assertTrue(spanish.get(source), source)
			self.assertNotEqual(spanish[source], source)


if __name__ == "__main__":
	unittest.main()
