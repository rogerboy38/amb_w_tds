"""TASKS-438 item E.2 (decision 525), DB-free: the preview of the final approval answers `refused` with the server's
own sentence when the approval would be refused, whoever approves, because no filler is recorded on the certificate
or because no stock Batch is linked to its lot record or below it.

- The server: `release_preview.approval` / `for_action` over a stored certificate of each type (the stand-in of
  `test_final_approval_confirmation_425`), and the approval's own refusal (`refuse_unless_approvable` on the
  stand-in site of `test_identity_share_freeze_387`): the preview's sentence IS the refusal's, from one function.
- The two forms, run under node with a stubbed `frappe` (skipped without node; the runner of
  `test_no_yes_when_preview_refuses_node_433`): the sentence is shown with Close only, and nothing of the lot."""

import csv
import inspect
import os
import re
import shutil
import unittest
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds.api import release_preview as api
from amb_w_tds.tests import test_final_approval_confirmation_425 as confirmation
from amb_w_tds.tests import test_no_yes_when_preview_refuses_node_433 as node433
from amb_w_tds.tests.test_identity_share_freeze_387 import as_sent, site387
from amb_w_tds.tests.test_quality_chain_390 import C, in_review

BOTH = ("COA AMB", "COA AMB2")
NO_FILLER = (
	"cannot be approved: it is not recorded who entered its results (it was filled before this was recorded)"
)
NO_BATCH = "cannot be approved: no stock Batch is linked to lot record LOT-1 or below it: the inspection and non-conformance checks cannot be run."
NO_FIELD = "cannot be approved: on this site Batch has no field custom_batch_amb, so no stock Batch can be linked to lot record LOT-1"


def batches(found, field=True):
	"""The site's stock Batches of the lot: `found` (a list), `field` False when Batch has no lot field."""
	return [
		mock.patch.object(rules, "lot_batches", lambda lot: list(found)),
		mock.patch("frappe.get_meta", lambda dt: mock.Mock(has_field=lambda f: field)),
		mock.patch.object(rules, "_", lambda s: s),  # no site: no translation
	]


def ask(doctype, filled_by="filler.f", found=("BATCH-1",), field=True, lot="LOT-1"):
	"""`for_action(..., "Approve")` on a certificate in Pending Supervisor. -> (the answer, the stand-in)."""
	d = confirmation.pending(doctype, lot=lot)
	d.filled_by = filled_by
	with confirmation.Endpoint(d) as e:
		# the stand-in's linked Batch is taken away: the real `lot_batches_or_reason` reads the site below
		e.patches.pop().stop()
		patches = batches(found, field)
		for p in patches:
			p.start()
		try:
			return api.for_action(doctype, "COA-1", "Approve"), e
		finally:
			for p in patches:
				p.stop()


class TestThePreviewAnswersTheTwoRefusals(unittest.TestCase):
	def test_no_filler_recorded(self):
		for doctype in BOTH:
			for lot in ("LOT-1", None):
				with self.subTest(doctype=doctype, lot=lot):
					answer, e = ask(doctype, filled_by=None, lot=lot)
					self.assertEqual(answer["kind"], "approval")
					self.assertTrue(answer["refused"].startswith(f"{doctype} COA-1 {NO_FILLER}"), answer)
					self.assertEqual(answer["refused_by"], "certificate")
					self.assertEqual(e.asked, [])  # the lot app is not asked
					self.assertIsNone(answer["becomes"])

	def test_no_stock_batch_linked(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				answer, e = ask(doctype, found=())
				self.assertEqual(answer["refused"], f"{doctype} COA-1 {NO_BATCH}")
				self.assertEqual((answer["refused_by"], e.asked), ("certificate", []))

	def test_batch_has_no_lot_field(self):
		for doctype in BOTH:
			answer, _e = ask(doctype, field=False)
			self.assertTrue(answer["refused"].startswith(f"{doctype} COA-1 {NO_FIELD}"), answer["refused"])

	def test_with_both_no_filler_is_said_first_as_the_approval_asks(self):
		for doctype in BOTH:
			answer, _e = ask(doctype, filled_by=None, found=())
			self.assertIn(NO_FILLER, answer["refused"])
			self.assertNotIn("stock Batch", answer["refused"])

	def test_a_filler_and_a_linked_batch_refuse_nothing_and_the_lot_app_is_asked(self):
		for doctype in BOTH:
			answer, e = ask(doctype)
			self.assertEqual((answer["refused"], answer["refused_by"]), (None, None))
			self.assertEqual(answer["becomes"], "Passed")
			self.assertEqual(len(e.asked), 1)

	def test_a_certificate_without_a_lot_and_with_a_filler_reads_no_batch(self):
		for doctype in BOTH:
			with mock.patch.object(rules, "lot_batches", mock.Mock(side_effect=AssertionError("read"))):
				answer, _e = ask(doctype, lot=None, found=())
			self.assertIsNone(answer["refused"])

	def test_the_lot_apps_refusal_is_named_as_the_lot_apps(self):
		d = confirmation.pending("COA AMB2")
		with confirmation.Endpoint(d, preview=frappe.ValidationError("the lot app says no")):
			answer = api.for_action("COA AMB2", "COA-1", "Approve")
		self.assertEqual((answer["refused"], answer["refused_by"]), ("the lot app says no", "lot app"))


class TestTheApprovalRefusesWithTheSameSentence(unittest.TestCase):
	def refusal_and_preview(self, doctype, filled_by, batches_of):
		before = in_review(doctype, filled_by=filled_by, signed_by=C, overall_result="Pass")
		d = as_sent(doctype, before, state="Approved")
		with site387(user=C, batches_of=batches_of):
			preview = rules.approval_refused_for(d)
			with self.assertRaises(frappe.ValidationError) as refused:
				rules.refuse_unless_approvable(d)
		return str(refused.exception), preview

	def test_no_filler(self):
		for doctype in BOTH:
			refusal, preview = self.refusal_and_preview(doctype, None, None)
			self.assertIn(NO_FILLER, refusal)
			self.assertEqual(refusal, preview)

	def test_no_batch(self):
		for doctype in BOTH:
			refusal, preview = self.refusal_and_preview(doctype, "first.a", {})
			self.assertIn("no stock Batch is linked to lot record LOT-1 or below it", refusal)
			self.assertEqual(refusal, preview)

	def test_one_text_one_function(self):
		"""The sentences are written once: the approval and the preview read the same two functions."""
		source = inspect.getsource(rules)
		self.assertEqual(source.count('"it is not recorded who entered its results'), 1)
		self.assertEqual(source.count('"no stock Batch is linked to lot record {0} or below it'), 1)
		self.assertIn("no_filler_reason(doc)", inspect.getsource(rules.refuse_unless_approvable))
		self.assertIn("lot_batches_or_reason(doc)", inspect.getsource(rules.approvable_lot_batches))
		preview = inspect.getsource(rules.approval_refused_for)
		self.assertIn("no_filler_reason(doc)", preview)
		self.assertIn("lot_batches_or_reason(doc)", preview)
		self.assertIn("rules.approval_refused_for(doc)", inspect.getsource(api.approval))
		self.assertNotIn("no stock Batch is linked to lot record {0}", inspect.getsource(api))


SENTENCE = f"COA AMB COA-1 {NO_BATCH}"


class FormChecks:
	FOLDER = None
	form = node433.FormBase.form
	only_close = node433.FormBase.only_close
	nothing_ran = node433.FormBase.nothing_ran

	def test_the_servers_sentence_with_close_only(self):
		preview = node433.approval(refused=SENTENCE, refused_by="certificate", becomes=None, outcome=None)
		for press in (None, "primary", "yes"):
			with self.subTest(press=press):
				out = self.form(preview, press=press)
				text = self.only_close(out, "approval")
				self.assertIn(f"<p>{SENTENCE}</p>", text)
				self.assertNotIn("lot app", text)
				self.assertNotIn("Lot: LOT-1", text)  # nothing of the lot is shown
				self.nothing_ran(out)

	def test_without_a_lot_too(self):
		preview = node433.approval(
			refused=f"COA AMB COA-1 {NO_FILLER}.", refused_by="certificate", lot=None, becomes=None
		)
		text = self.only_close(self.form(preview), "approval")
		self.assertIn(NO_FILLER, text)
		self.assertNotIn("No lot record changes.", text)

	def test_the_sentence_arrives_escaped(self):
		preview = node433.approval(refused="<b>x</b>", refused_by="certificate", becomes=None)
		text = self.only_close(self.form(preview), "approval")
		self.assertIn("&lt;b&gt;x&lt;/b&gt;", text)

	def test_the_lot_apps_refusal_is_said_as_before(self):
		preview = node433.approval(
			refused=node433.LOT_REFUSAL, refused_by="lot app", becomes=None, outcome=None
		)
		text = self.only_close(self.form(preview), "approval")
		self.assertIn(f"the lot app refuses this approval: {node433.LOT_REFUSAL}", text)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmbForm(FormChecks, unittest.TestCase):
	FOLDER = "coa_amb"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmb2Form(FormChecks, unittest.TestCase):
	FOLDER = "coa_amb2"


class TestNoNewText(unittest.TestCase):
	def test_the_form_adds_no_text_to_translate(self):
		"""The forms show the server's sentence as it comes (translated by the server); they add no new text."""
		with open(os.path.join(node433.PKG, "translations", "es.csv"), encoding="utf-8", newline="") as f:
			spanish = {r[0] for r in csv.reader(f) if r}
		for folder in ("coa_amb", "coa_amb2"):
			with open(
				os.path.join(node433.PKG, "amb_w_tds", "doctype", folder, folder + ".js"), encoding="utf-8"
			) as f:
				text = f.read()
			block = text[text.index("function approval_lines(") :].split("\n}\n")[0]
			self.assertIn("preview.refused_by === 'certificate'", block)
			self.assertTrue({"Product: {0}", "Product: {0} ({1})"} <= spanish)


class TestTheSpanishOfTheRefusals(unittest.TestCase):
	"""Review of TASKS-438, finding 5: the sentences the preview now shows (the whole refusal, its two reasons) and
	the title of the approval's refusal have their Spanish row, with the same placeholders, once each."""

	def rows(self):
		with open(os.path.join(node433.PKG, "translations", "es.csv"), encoding="utf-8", newline="") as f:
			return [r for r in csv.reader(f) if r]

	def texts(self):
		found = []
		for fn in (rules.refusal, rules._refuse, rules.no_filler_reason, rules.lot_batches_or_reason):
			found += re.findall(r'_\(\s*"((?:[^"\\]|\\.)*)"\s*\)', inspect.getsource(fn))
		return found

	def test_each_has_its_spanish_with_the_same_placeholders(self):
		texts = self.texts()
		self.assertEqual(len(texts), 5, texts)
		self.assertIn("{0} {1} cannot be approved: {2}", texts)
		self.assertIn("Approval refused", texts)
		spanish = {r[0]: r[1] for r in self.rows() if not r[2]}
		for text in texts:
			with self.subTest(text=text[:40]):
				self.assertTrue(spanish.get(text), text)
				self.assertNotEqual(spanish[text], text)
				self.assertEqual(
					sorted(re.findall(r"\{\d\}", text)), sorted(re.findall(r"\{\d\}", spanish[text]))
				)

	def test_once_each(self):
		keys = [(r[0], r[2]) for r in self.rows()]
		for text in self.texts():
			self.assertEqual(keys.count((text, "")), 1, text)

	def test_the_preview_s_sentence_in_spanish(self):
		spanish = {r[0]: r[1] for r in self.rows() if not r[2]}
		doc = frappe._dict(doctype="COA AMB2", name="COA-1", filled_by=None, batch_reference="LOT-1")
		with mock.patch.object(rules, "_", lambda text: spanish.get(text, text)):
			said = rules.approval_refused_for(doc)
		self.assertTrue(said.startswith("COA AMB2 COA-1 no se puede aprobar: no consta quién ingresó"), said)


if __name__ == "__main__":
	unittest.main()
