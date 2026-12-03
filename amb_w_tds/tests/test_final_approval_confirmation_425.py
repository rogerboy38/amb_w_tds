"""TASKS-425 item E (decision 447), DB-free: a confirmation in the form before the FINAL approval, and only there.

It shows the certificate's product, its lot, the lot's item or items and what the lot will become (Passed, Failed, or
nothing when a row is Held or no lot is named); Yes or No; no reason. It is a prompt: the server's rules for the
approval are not changed by this item, and nothing here refuses or allows an approval.

- `release_preview.approval` / `for_action`: which workflow action is the final approval (read from the two
  workflow fixtures) and what the form is told (the lot app's `preview_approval`, late-bound; a stand-in with
  exactly the contract's shape).
- The text per case, from the two forms' own `approval_lines`, run under node (skipped without node), and the
  Yes / No flow.
- The two apps together (skipped unless the lot app on the path has `preview_approval`): what the confirmation
  says the lot will become is what the approval then writes."""

import csv
import inspect
import json
import os
import re
import shutil
import subprocess
import unittest
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds.api import release_preview as api
from amb_w_tds.tests import test_lot_release_with_spc as both_apps
from amb_w_tds.tests import test_withdrawal_reason_425 as item_d
from amb_w_tds.tests.test_grade_rows_422 import grade_row
from amb_w_tds.tests.test_release_at_approved_b3 import row

PKG = item_d.PKG
BOTH = ("COA AMB", "COA AMB2")
STANDING = [{"doctype": "COA AMB", "name": "COA-9", "result": "Fail"}]
# what the lot app's `preview_approval` answers, in exactly the shape of the contract
PASSED = {
	"lot": "LOT-1",
	"becomes": "Passed",
	"outcome": "lot record LOT-1 is released (Passed)",
	"records": [
		{"record": "LOT-1", "level": "1", "from": "Pending", "to": "Passed", "source_to": "Own certificate"},
		{"record": "SUB-1", "level": "2", "from": "Pending", "to": "Passed", "source_to": "Inherited"},
	],
}


def pending(doctype, state="Pending Supervisor", lot="LOT-1", result="Pass", rows=None):
	"""A stored certificate in review, with its product, lot, result and rows."""
	d = item_d.stored(doctype, state, lot=lot)
	d.product_item, d.item_name, d.overall_result = "ITEM-1", "Invented product", result
	# TASKS-438 item E.2: a filler is recorded (the preview refuses an approval without one)
	d.filled_by = "filler.f"
	setattr(d, rules.RESULT_TABLE, [row("r1", "5")] if rows is None else rows)
	return d


class Endpoint(item_d.Endpoint):
	def __init__(self, doc, preview=PASSED, lot_app=True, standing=(), lot_items=("ITEM-1",)):
		super().__init__(doc, preview=preview, lot_app=lot_app, standing=standing)
		self.lot_items = None if lot_items is None else list(lot_items)

	def preview_approval(self, certificate_doctype, certificate, lot, result, others=None):
		self.asked.append((certificate_doctype, certificate, lot, result, others))
		if isinstance(self.preview, Exception):
			raise self.preview
		return self.preview

	def __enter__(self):
		super().__enter__()
		extra = mock.patch.object(rules, "lot_items", lambda lot: self.lot_items)
		extra.start()
		self.patches.append(extra)
		# TASKS-438 item E.2: a stock Batch is linked to the lot (the preview refuses an approval without one)
		linked = mock.patch.object(rules, "lot_batches_or_reason", linked_batch)
		linked.start()
		self.patches.append(linked)
		return self


def linked_batch(doc):
	"""`certificate_rules.lot_batches_or_reason` on a site where one stock Batch is linked to the lot."""
	return (["BATCH-1"], None) if doc.get("batch_reference") else ([], None)


class TestWhichActionIsTheFinalApproval(unittest.TestCase):
	def test_exactly_one_action_of_each_workflow_fixture(self):
		found = []
		for doctype, flow in item_d.workflows().items():
			docstatus_of = {s["state"]: int(s["doc_status"]) for s in flow["states"]}
			for state, action in sorted({(t["state"], t["action"]) for t in flow["transitions"]}):
				with Endpoint(pending(doctype, state)) as e:
					e.doc.docstatus = docstatus_of[state]
					if api.approves(e.doc, action):
						found.append((doctype, state, action))
		self.assertEqual(
			found,
			[("COA AMB2", "Pending Supervisor", "Approve"), ("COA AMB", "Pending Supervisor", "Approve")],
		)

	def test_review_and_approve_quality_get_no_confirmation(self):
		for doctype in BOTH:
			for state, action in (
				("Draft", "Review"),
				("Validated", "Approve (Quality)"),
				("Validated", "Submit for Supervisor Approval"),
				("Pending Supervisor", "Return for correction"),
				("Pending Supervisor", "Reject"),
			):
				with self.subTest(doctype=doctype, action=action), Endpoint(pending(doctype, state)) as e:
					self.assertEqual(
						api.for_action(doctype, "COA-1", action), {"kind": None, "action": action}
					)
					self.assertEqual(e.asked, [])

	def test_the_endpoint_and_the_rules_mean_the_same_save(self):
		"""`becomes_approved` is the server's own definition of the final approval."""
		from amb_w_tds.tests.test_release_at_approved_b3 import cert

		for doctype in BOTH:
			self.assertTrue(rules.becomes_approved(cert(doctype, "Approved", "Pending Supervisor")))
			self.assertFalse(rules.becomes_approved(cert(doctype, "Pending Supervisor", "Validated")))


class TestWhatTheConfirmationIsTold(unittest.TestCase):
	def ask(self, doctype="COA AMB2", **kw):
		site_kw = {k: kw.pop(k) for k in ("preview", "lot_app", "standing", "lot_items") if k in kw}
		with Endpoint(pending(doctype, **kw), **site_kw) as e:
			return api.for_action(doctype, "COA-1", "Approve"), e

	def test_product_lot_items_and_what_the_lot_becomes(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				answer, e = self.ask(doctype, standing=STANDING)
				self.assertEqual(e.asked, [(doctype, "COA-1", "LOT-1", "Pass", STANDING)])
				self.assertEqual(
					{
						k: answer[k]
						for k in ("kind", "product", "product_name", "lot", "lot_items", "held_rows")
					},
					{
						"kind": "approval",
						"product": "ITEM-1",
						"product_name": "Invented product",
						"lot": "LOT-1",
						"lot_items": ["ITEM-1"],
						"held_rows": [],
					},
				)
				self.assertEqual((answer["becomes"], answer["outcome"]), ("Passed", PASSED["outcome"]))
				self.assertEqual(answer["records"], PASSED["records"])
				# TASKS-444 items N5 and A1: read is asked of the certificate (without a message) and of its lot
				self.assertEqual((e.doc.messages, e.lots_asked), ([], ["LOT-1"]))

	def named(self, doctype, items, item_name="", product="ITEM-1"):
		"""The answer's `product_name` for a certificate of `product` whose own `item_name` is `item_name`, on a
		site whose Items are `items` (code -> name)."""
		doc = pending(doctype)
		doc.product_item, doc.item_name = product, item_name
		with Endpoint(doc) as e:
			e.items = dict(items)
			return api.for_action(doctype, "COA-1", "Approve")["product_name"]

	def test_the_products_name_is_read_from_the_item(self):
		"""TASKS-426 item H.1. The TASKS-425 site run: the certificates carried no `item_name` (it is fetched from
		the specification, which had none), so the confirmation could show only the code."""
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				for empty in ("", None):
					self.assertEqual(
						self.named(doctype, {"ITEM-1": "Invented powder"}, item_name=empty), "Invented powder"
					)
				# the Item's name, not the copy the certificate keeps from its specification
				self.assertEqual(
					self.named(doctype, {"ITEM-1": "Invented powder"}, item_name="An older name"),
					"Invented powder",
				)
				# the name of the certificate's product, not of another Item
				self.assertEqual(
					self.named(doctype, {"ITEM-1": "Invented powder", "ITEM-2": "Another"}, product="ITEM-2"),
					"Another",
				)

	def test_an_item_without_a_name_and_a_certificate_without_a_product(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				# no such Item, or an Item without a name: the certificate's own copy, when it has one
				self.assertEqual(self.named(doctype, {}, item_name="Invented product"), "Invented product")
				self.assertEqual(
					self.named(doctype, {"ITEM-1": ""}, item_name="Invented product"), "Invented product"
				)
				self.assertIsNone(self.named(doctype, {}))
				# no product on the certificate: no Item is read
				self.assertIsNone(self.named(doctype, {None: "never read", "": "never read"}, product=None))
				self.assertIsNone(self.named(doctype, {"": "never read"}, product=""))

	def test_the_name_is_read_and_nothing_is_written(self):
		doc = pending("COA AMB")
		with Endpoint(doc) as e:
			e.items = {"ITEM-1": "Invented powder"}
			read = []
			keep = e.fake.db.get_value
			e.fake.db.get_value = lambda dt, filters, field: read.append((dt, filters, field)) or keep(
				dt, filters, field
			)
			api.approval("COA AMB", "COA-1")
		self.assertIn(("Item", "ITEM-1", "item_name"), read)
		self.assertEqual([r for r in read if r[0] == "Item"], [("Item", "ITEM-1", "item_name")])
		self.assertEqual(vars(e.fake.db).keys(), {"get_value"})  # the stand-in database can only read

	def test_both_items_of_a_lot_record_are_told(self):
		answer, _e = self.ask(lot_items=("ITEM-CURRENT", "ITEM-WO"))
		self.assertEqual(answer["lot_items"], ["ITEM-CURRENT", "ITEM-WO"])
		answer, _e = self.ask(lot_items=None)  # the lot record cannot be read
		self.assertEqual(answer["lot_items"], [])

	def test_no_lot_nothing_and_the_lot_app_is_not_asked(self):
		answer, e = self.ask(lot=None)
		self.assertEqual(e.asked, [])
		self.assertEqual((answer["lot"], answer["becomes"], answer["lot_items"]), (None, None, []))
		self.assertIsNone(answer["by_result"])

	def test_a_held_row_nothing_and_the_lot_app_is_not_asked(self):
		for result in ("Partial", "Fail"):  # Held alone, and Held beside a failing row (decision 436)
			with self.subTest(result=result):
				rows = [row("r1", "5"), grade_row("Appearance", rules.GRADE_HELD)]
				answer, e = self.ask(result=result, rows=rows)
				self.assertEqual(e.asked, [])
				self.assertEqual((answer["held_rows"], answer["becomes"]), (["Appearance"], None))
				self.assertIsNone(answer["by_result"])

	def test_a_result_that_maps_to_no_lot_status_is_not_sent_to_the_lot_app(self):
		"""The lot app's preview refuses such a result, as its real call does."""
		for result in ("Pending", "No Tests", None, ""):
			with self.subTest(result=result):
				answer, e = self.ask(result=result)
				self.assertEqual(e.asked, [])
				self.assertEqual((answer["becomes"], answer["by_result"]), (None, None))

	def test_a_refusal_of_the_lot_app_is_told_not_raised(self):
		answer, e = self.ask(preview=frappe.ValidationError("Lot record LOT-1 is a container"))
		self.assertEqual((answer["refused"], answer["becomes"]), ("Lot record LOT-1 is a container", None))

	def test_any_other_fault_of_the_lot_apps_preview_is_logged_and_the_confirmation_is_still_asked(self):
		"""Review of items D and E: such a fault used to stop every final approval from the form."""
		for fault in (KeyError("level"), TypeError("unsupported operand"), frappe.PermissionError("no read")):
			for doctype in item_d.BOTH:
				with self.subTest(fault=type(fault).__name__, doctype=doctype):
					answer, e = self.ask(doctype, preview=fault)
					self.assertEqual(
						(
							answer["kind"],
							answer["available"],
							answer["refused"],
							answer["becomes"],
							answer["by_result"],
						),
						("approval", False, None, None, "Passed"),
					)
					self.assertEqual((answer["product"], answer["lot"]), ("ITEM-1", "LOT-1"))
					e.fake.log_error.assert_called_once()
					logged = e.fake.log_error.call_args.kwargs
					self.assertEqual(logged["title"], api.PREVIEW_FAULT_TITLE)
					self.assertIn("preview_approval", logged["message"])

	def test_a_lot_app_without_the_preview_is_said_with_what_the_result_alone_maps_to(self):
		for result, status in (("Pass", "Passed"), ("Fail", "Failed"), ("Partial", "Hold")):
			with self.subTest(result=result):
				answer, _e = self.ask(result=result, lot_app=False)
				self.assertEqual(
					(answer["available"], answer["becomes"], answer["by_result"]), (False, None, status)
				)

	def test_it_reads_and_writes_nothing_and_decides_no_rule(self):
		source = inspect.getsource(api.approval) + inspect.getsource(api.approves)
		for word in ("throw", ".save(", ".insert(", "set_value", "db_set", "apply_workflow"):
			self.assertNotIn(word, source, word)
		self.assertIn("@frappe.whitelist()\ndef approval(", inspect.getsource(api))


# ---------------------------------------------------------------------------------------------------------------
# the two forms, under node
# ---------------------------------------------------------------------------------------------------------------
RUNNER = r"""
const fs = require("fs"), vm = require("vm");
const cfg = JSON.parse(process.argv[1]);
const out = { calls: [], confirms: [], dialogs: 0, resolved: false, unfreeze: 0, freeze: 0, errors: [] };
const handlers = {};
const loose = () => new Proxy(function () {}, { get: (t, k) => (k === Symbol.toPrimitive ? () => "" : loose()), apply: () => loose() });
const escape_html = (txt) => (!txt ? "" : String(txt).replace(/[&<>"'`=]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;", "`": "&#x60;", "=": "&#x3D;" }[c])));
let answer = null;
const frappe = {
  ui: { form: { on(doctype, h) { handlers[doctype] = Object.assign(handlers[doctype] || {}, h); } }, Dialog: class { constructor() { out.dialogs += 1; } show() {} hide() {} } },
  call(opts) { out.calls.push({ method: opts.method, args: opts.args }); if (opts.method.endsWith(".for_action")) opts.callback({ message: cfg.preview }); },
  confirm(message, yes, no) { out.confirms.push(message); answer = { yes, no }; },
  dom: { unfreeze() { out.unfreeze += 1; }, freeze() { out.freeze += 1; } },
  msgprint() {}, utils: { escape_html }, db: loose(), model: loose(), provide() {}, require() {}, realtime: loose(), listview_settings: {},
};
const ctx = { frappe, __: (s, a) => (a ? s.replace(/\{(\d)\}/g, (m, i) => a[i]) : s), console: { log() {}, warn() {}, error() {} },
              $: loose(), cur_frm: null, setTimeout() {}, setInterval() {}, window: {}, document: loose(), flt: Number, cint: Number, Promise };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), ctx);
const frm = { doctype: cfg.doctype, doc: { name: "COA-1" }, selected_workflow_action: cfg.action || "Approve", reload_doc() {} };
(async () => {
  try {
    if (cfg.flow) {
      handlers[cfg.doctype].before_workflow_action(frm).then(() => { out.resolved = true; });
      await new Promise((r) => setImmediate(r));
      out.asked = out.confirms.length;
      if (answer && cfg.press) answer[cfg.press]();
      await new Promise((r) => setImmediate(r));
    }
    out.lines = ctx.approval_lines(cfg.doctype, "COA-1", cfg.preview);
  } catch (e) { out.errors.push(String(e)); }
  out.selected = frm.selected_workflow_action;
  console.log(JSON.stringify(out));
})();
"""


def told(**kw):
	"""What `release_preview.for_action` answers for a final approval; `kw` changes it."""
	base = {
		"kind": "approval",
		"doctype": "COA AMB2",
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
		**PASSED,
	}
	base.update(kw)
	return base


NOTHING = {"becomes": None, "outcome": None, "records": []}


class FormBase:
	FOLDER = DOCTYPE = None

	def form(self, preview, **cfg):
		path = os.path.join(PKG, "amb_w_tds", "doctype", self.FOLDER, self.FOLDER + ".js")
		cfg = dict(cfg, preview=preview, doctype=self.DOCTYPE)
		p = subprocess.run(
			["node", "-e", RUNNER, json.dumps(cfg), path], capture_output=True, text=True, timeout=60
		)
		self.assertEqual(p.returncode, 0, p.stderr)
		out = json.loads(p.stdout.strip().splitlines()[-1])
		self.assertEqual(out["errors"], [])
		return out

	def lines(self, **kw):
		return self.form(told(**kw))["lines"]

	def head(self):
		return [
			f"Final approval of {self.DOCTYPE} COA-1.",
			"Product: ITEM-1 (Invented product)",
			"Lot: LOT-1",
			"Item of the lot: ITEM-1",
		]

	def test_the_lot_will_become_passed(self):
		self.assertEqual(
			self.lines(),
			[
				*self.head(),
				"Lot LOT-1 will become Passed.",
				"In the words of the lot app: lot record LOT-1 is released (Passed).",
			],
		)

	def test_the_lot_will_become_failed(self):
		lines = self.lines(result="Fail", becomes="Failed", outcome="lot record LOT-1 is Failed")
		self.assertEqual(
			lines[4:],
			["Lot LOT-1 will become Failed.", "In the words of the lot app: lot record LOT-1 is Failed."],
		)

	def test_a_worse_certificate_that_stands_decides_and_the_text_follows_the_server(self):
		"""This certificate passes, another that stands fails: the lot app says Failed, and so does the text."""
		lines = self.lines(result="Pass", becomes="Failed", outcome="lot record LOT-1 is unchanged (Failed)")
		self.assertEqual(lines[4], "Lot LOT-1 will become Failed.")
		self.assertNotIn("Passed", " ".join(lines[4:]))

	def test_a_partial_result_or_a_hand_hold_says_hold(self):
		lines = self.lines(
			result="Partial", becomes="Hold", outcome="lot record LOT-1 is on Hold by a certificate's result"
		)
		self.assertEqual(lines[4], "Lot LOT-1 will be Hold.")

	def test_a_held_row_nothing_changes_and_the_rows_are_named(self):
		lines = self.lines(held_rows=["Appearance", "Odour"], result="Partial", by_result=None, **NOTHING)
		self.assertEqual(
			lines,
			[
				*self.head(),
				"Nothing changes on lot LOT-1: these rows are graded Held: Appearance, Odour. The approval is refused while a row is Held, and the lot stays as it is.",
			],
		)

	def test_no_lot_nothing_changes(self):
		lines = self.lines(lot=None, lot_items=[], by_result=None, **NOTHING)
		self.assertEqual(
			lines,
			[
				f"Final approval of {self.DOCTYPE} COA-1.",
				"Product: ITEM-1 (Invented product)",
				"Lot: none. This certificate names no lot record.",
				"No lot record changes.",
			],
		)

	def test_a_result_that_maps_to_nothing(self):
		lines = self.lines(result="Pending", by_result=None, **NOTHING)
		self.assertEqual(
			lines[4:],
			[
				"Nothing changes on lot LOT-1: the result of this certificate is Pending, which releases and fails no lot."
			],
		)

	def test_the_lots_two_items_and_a_lot_without_an_item(self):
		self.assertEqual(self.lines(lot_items=["ITEM-A", "ITEM-B"])[3], "Items of the lot: ITEM-A, ITEM-B")
		self.assertEqual(self.lines(lot_items=[])[3], "Item of the lot: none is named on the lot record.")

	def test_the_products_name_stands_beside_its_code(self):
		"""TASKS-426 item H.1: the name the server reads from the Item is printed with the code, escaped."""
		self.assertEqual(
			self.lines(product="9907", product_name="Invented powder")[1], "Product: 9907 (Invented powder)"
		)
		self.assertEqual(
			self.lines(product="9907", product_name="Powder <b>200:1</b>")[1],
			"Product: 9907 (Powder &lt;b&gt;200:1&lt;/b&gt;)",
		)

	def test_the_product_without_a_name_and_no_product(self):
		self.assertEqual(self.lines(product_name=None)[1], "Product: ITEM-1")
		self.assertEqual(self.lines(product_name="ITEM-1")[1], "Product: ITEM-1")
		self.assertEqual(self.lines(product=None, product_name=None)[1], "Product: none")

	def test_a_lot_app_without_the_preview_says_what_the_result_alone_gives_and_what_is_not_counted(self):
		lines = self.lines(available=False, by_result="Failed", result="Fail", **NOTHING)
		self.assertEqual(
			lines[4:],
			[
				"By the result of this certificate alone, lot LOT-1 would become Failed. Other certificates of the lot and a hand hold are not counted here, because the lot app on this site does not provide the preview."
			],
		)

	def test_a_refusal_of_the_lot_app(self):
		lines = self.lines(refused="Lot record LOT-1 does not exist", **NOTHING)
		self.assertEqual(
			lines[4:],
			[
				"Nothing changes on lot LOT-1: the lot app refuses this approval: Lot record LOT-1 does not exist"
			],
		)

	def test_names_arrive_escaped(self):
		lines = self.lines(product="<b>P</b>", lot="<i>L</i>", lot_items=["<u>I</u>"], outcome="<s>o</s>")
		text = " ".join(lines)
		for raw in ("<b>", "<i>", "<u>", "<s>"):
			self.assertNotIn(raw, text)
		self.assertIn("&lt;i&gt;L&lt;/i&gt;", text)

	def test_yes_goes_on_with_the_frameworks_own_action(self):
		out = self.form(told(), flow=True, press="yes")
		self.assertEqual((out["asked"], out["resolved"], out["dialogs"]), (1, True, 0))
		self.assertEqual(
			(out["unfreeze"], out["freeze"]), (1, 1)
		)  # the freeze the framework lifts afterwards
		self.assertEqual(out["selected"], "Approve")
		self.assertEqual([c["method"] for c in out["calls"]], ["amb_w_tds.api.release_preview.for_action"])
		self.assertEqual(
			out["confirms"][0], "".join(f"<p>{line}</p>" for line in [*out["lines"], "Approve it?"])
		)

	def test_no_runs_nothing(self):
		out = self.form(told(), flow=True, press="no")
		self.assertEqual((out["asked"], out["resolved"], out["freeze"]), (1, False, 0))
		self.assertIsNone(out["selected"])
		self.assertEqual(len(out["calls"]), 1)

	def test_no_answer_runs_nothing(self):
		out = self.form(told(), flow=True)
		self.assertEqual((out["asked"], out["resolved"]), (1, False))

	def test_no_reason_is_asked(self):
		out = self.form(told(), flow=True, press="yes")
		self.assertEqual(out["dialogs"], 0)
		self.assertNotIn("reason", out["confirms"][0].lower())

	def test_every_other_action_is_not_confirmed(self):
		for action in ("Review", "Approve (Quality)", "Return for correction"):
			with self.subTest(action=action):
				out = self.form({"kind": None, "action": action}, flow=True, action=action)
				self.assertEqual((out["asked"], out["resolved"], out["unfreeze"]), (0, True, 0))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmbForm(FormBase, unittest.TestCase):
	FOLDER, DOCTYPE = "coa_amb", "COA AMB"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmb2Form(FormBase, unittest.TestCase):
	FOLDER, DOCTYPE = "coa_amb2", "COA AMB2"


class TestSpanishByTranslation(unittest.TestCase):
	def test_every_text_of_the_confirmation_has_its_spanish(self):
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf8", newline="") as f:
			spanish = {r[0]: r[1] for r in csv.reader(f) if r}
		for folder in ("coa_amb", "coa_amb2"):
			with open(
				os.path.join(PKG, "amb_w_tds", "doctype", folder, folder + ".js"), encoding="utf-8"
			) as f:
				text = f.read()
			block = text[
				text.index("// TASKS-425 item E (decision 447): a confirmation before the FINAL approval") :
			]
			if "\n// TASKS-425 item " in block[10:]:
				block = block[: block.index("\n// TASKS-425 item ", 10)]
			texts = re.findall(r"__\('((?:[^'\\]|\\.)*)'[,)]", block)
			self.assertGreaterEqual(len(texts), 17, folder)
			for source in texts:
				self.assertTrue(spanish.get(source), (folder, source))
				self.assertEqual(
					sorted(re.findall(r"\{\d\}", source)), sorted(re.findall(r"\{\d\}", spanish[source]))
				)


# ---------------------------------------------------------------------------------------------------------------
# the two apps together
# ---------------------------------------------------------------------------------------------------------------
lq = both_apps.lq
HAS_PREVIEW = bool(lq is not None and callable(getattr(lq, "preview_approval", None)))


@unittest.skipUnless(HAS_PREVIEW, "the lot app on the path is older than TASKS-425 (no `preview_approval`)")
class TestTheConfirmationSaysWhatTheApprovalThenWrites(unittest.TestCase):
	def confirm_then_approve(self, result, standing_result=None):
		table = both_apps.Table().add("LOT", "1").add("SUB", "2", "LOT").add("CONT", "3", "SUB")
		live = both_apps.Site(table)
		if standing_result:
			live.approve("COA AMB", "COA-9", "LOT", result=standing_result)
		certificate = pending("COA AMB2", lot="LOT", result=result, rows=[])
		certificate.name = "COA2-1"
		with (
			live.running(both_apps.APPROVER),
			mock.patch.object(api, "_certificate", lambda dt, n: certificate),
			# TASKS-444 item A1: the approver may read the lot record (the read has its own tests: test_previews_read_the_lot_444)
			mock.patch.object(api, "lot_not_readable", lambda lot: None),
			mock.patch.object(rules, "lot_items", lambda lot: ["ITEM-1"]),
			mock.patch.object(rules, "lot_batches_or_reason", linked_batch),
			# TASKS-426 item H.1: the Item is not read here (no site); the product's name is not this test's subject
			mock.patch.object(api, "product_name", lambda doc: doc.get("item_name")),
		):
			answer = api.approval("COA AMB2", "COA2-1")
		live.approve("COA AMB2", "COA2-1", "LOT", result=result)
		return answer, table

	def test_passed_failed_and_hold(self):
		for result, status in (("Pass", "Passed"), ("Fail", "Failed"), ("Partial", "Hold")):
			with self.subTest(result=result):
				answer, table = self.confirm_then_approve(result)
				self.assertEqual((answer["becomes"], table.state("LOT")[0]), (status, status))
				for line in answer["records"]:
					self.assertEqual(table.state(line["record"])[:2], (line["to"], line["source_to"]), line)

	def test_a_worse_certificate_that_stands_decides_in_both(self):
		answer, table = self.confirm_then_approve("Pass", standing_result="Fail")
		self.assertEqual((answer["becomes"], table.state("LOT")[0]), ("Failed", "Failed"))


if __name__ == "__main__":
	unittest.main()
