"""TASKS-438 item E.5 (decision 528), DB-free: the withdrawal texts say what really happens to the lot record; the old
alert "COA has been cancelled and batch status updated." is gone; a Discard is refused unless the stored state is
Draft (the Discard rule's own tests are in `test_discard_refused_425`, changed to the new sentence).

"It takes the release away" is said only when THIS certificate released the lot record, as the lot app recorded it
on the record (`released_by_doctype` / `released_by` name it, `certificate_status` Passed, `status_source` "Own
certificate" or "Hold action"). Every place that says it is covered: the server's refusal without a reason, the
Comment that keeps the reason, the preview (`release_preview.withdrawal`: `effect`, `released`) and the dialog of
both forms (run under node, skipped without node). The certificate codes and lot codes are invented."""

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
from amb_w_tds.amb_w_tds.doctype.coa_amb import coa_amb as amb
from amb_w_tds.api import release_preview as api
from amb_w_tds.tests import test_withdrawal_reason_425 as item_d
from amb_w_tds.tests.test_release_at_approved_b3 import site

PKG = item_d.PKG
BOTH = ("COA AMB", "COA AMB2")
REASON = item_d.REASON
TAKES = "it takes the release away from lot record LOTE-1"
TAKEN = "the release was taken away from lot record LOTE-1"
NOT_RELEASED = "this certificate did not release lot record LOTE-1; the lot's status does not change"
HAD_NOT = "this certificate had not released lot record LOTE-1; the lot's status did not change"


def record(doctype="COA AMB", name="COA-1", source="Own certificate", status="Passed"):
	return {
		"status_source": source,
		"released_by_doctype": doctype,
		"released_by": name,
		"certificate_status": status,
	}


def gave(doc, lot_record, lot="LOTE-1"):
	with site(lot_record=lot_record):
		return rules.what_it_gave(doc, lot)


class TestWhatTheCertificateGaveTheRecord(unittest.TestCase):
	def test_released_by_its_own_certificate_or_under_a_hand_hold(self):
		for doctype in BOTH:
			d = item_d.rejected(doctype)
			self.assertEqual(gave(d, record(doctype)), (rules.RELEASED, "Passed"))
			self.assertEqual(gave(d, record(doctype, source="Hold action")), (rules.RELEASED, "Passed"))

	def test_a_status_from_this_certificate_that_is_no_release(self):
		d = item_d.rejected("COA AMB2")
		self.assertEqual(gave(d, record("COA AMB2", status="Failed")), (rules.DECIDED, "Failed"))
		self.assertEqual(gave(d, record("COA AMB2", status="Hold")), (rules.DECIDED, "Hold"))
		self.assertEqual(gave(d, record("COA AMB2", source="Inherited")), (rules.DECIDED, "Passed"))

	def test_a_record_that_does_not_name_this_certificate(self):
		d = item_d.rejected("COA AMB2")
		for other in (
			record("COA AMB2", name="COA-2"),
			record("COA AMB", name="COA-1"),  # the same name, the other type
			{"status_source": "", "released_by_doctype": None, "released_by": None, "certificate_status": ""},
		):
			self.assertEqual(gave(d, other), (None, None), other)

	def test_a_site_whose_lot_records_lack_the_fields_and_a_certificate_without_a_lot(self):
		d = item_d.rejected("COA AMB2")
		self.assertEqual(gave(d, None), (None, None))
		self.assertEqual(gave(d, record("COA AMB2"), lot=None), (None, None))

	def test_it_reads_the_lot_app_s_four_fields_and_writes_nothing(self):
		source = inspect.getsource(rules.what_it_gave)
		self.assertEqual(
			rules.LOT_RELEASE_FIELDS,
			("status_source", "released_by_doctype", "released_by", "certificate_status"),
		)
		for write in ("set_value", "db_set", ".save(", "sql("):
			self.assertNotIn(write, source)

	def test_the_vocabulary_is_the_lot_app_s(self):
		lq = item_d.lq
		if lq is None:
			self.skipTest("the lot app is not on the path")
		self.assertEqual(rules.OWN_CERTIFICATE, lq.OWN_CERTIFICATE)
		self.assertEqual(rules.HOLD_ACTION, lq.HOLD_ACTION)
		self.assertEqual(rules.RELEASED_STATUS, lq.RELEASED_STATUS)
		self.assertTrue(set(rules.LOT_RELEASE_FIELDS) <= set(lq.GUARDED_FIELDS))


class TestTheServersTexts(unittest.TestCase):
	def test_the_refusal_without_a_reason(self):
		cases = (
			(record, TAKES),
			(lambda dt: record(dt, name="COA-2"), NOT_RELEASED),
			(
				lambda dt: record(dt, status="Failed"),
				"this certificate did not release lot record LOTE-1; it takes away the status Failed the record has "
				"from this certificate",
			),
		)
		for doctype in BOTH:
			for lot_record, text in cases:
				with self.subTest(doctype=doctype, text=text):
					refusal, _fake = item_d.run(
						item_d.rejected(doctype), item_d.SAVE, lot_record=lot_record(doctype)
					)
					self.assertIn(item_d.NEEDS, refusal or "")
					self.assertIn(f": {text}. Nothing was changed.", refusal)
		refusal, _fake = item_d.run(item_d.cancelled(), item_d.CANCEL, lot_record=record(name="COA-2"))
		self.assertIn(NOT_RELEASED, refusal or "")
		self.assertNotIn("takes the release away", refusal)

	def test_the_comment_that_keeps_the_reason(self):
		for doctype in BOTH:
			for lot_record, text in (
				(record(doctype), TAKEN),
				(record(doctype, name="COA-2"), HAD_NOT),
				(
					record(doctype, status="Hold"),
					"this certificate had not released lot record LOTE-1; the status Hold the record had from this "
					"certificate was taken away",
				),
			):
				with self.subTest(doctype=doctype, text=text):
					d = item_d.rejected(doctype)
					refusal, fake = item_d.run(d, item_d.SAVE, reason=REASON, lot_record=lot_record)
					self.assertIsNone(refusal)
					d.add_comment.assert_called_once_with(
						"Info", f"{doctype} COA-1: {text}. Reason: {REASON}"
					)
					fake.withdrawn.assert_called_once()  # the lot app is still called: it writes what it writes
		d = item_d.cancelled()
		item_d.run(d, item_d.CANCEL, reason=REASON, lot_record=record(name="COA-2"))
		d.add_comment.assert_called_once_with("Info", f"COA AMB COA-1: {HAD_NOT}. Reason: {REASON}")

	def test_without_a_lot_as_before(self):
		with site():
			d = item_d.rejected("COA AMB2", lot=None, before_lot=None)
			self.assertEqual(
				rules.withdrawal_effect(d, None),
				"it withdraws the approval of a certificate that names no lot record (no lot record changes)",
			)
			self.assertEqual(
				rules.withdrawal_effect(d, None, done=True),
				"the approval was withdrawn; the certificate names no lot record, so no lot record changed",
			)

	def test_the_record_is_read_before_the_lot_app_writes_it(self):
		"""The Comment is written before the withdrawal's call of the lot app, on both paths."""
		for function in (rules.write_lot, rules.withdraw_on_cancel):
			source = inspect.getsource(function)
			self.assertLess(source.index("keep_withdrawal_reason("), source.index("_withdraw("), function)

	def test_the_endpoint_s_reason_text_claims_no_release(self):
		with item_d.Endpoint(item_d.stored("COA AMB2", "Approved")):
			with self.assertRaises(frappe.ValidationError) as refused:
				api.withdraw("COA AMB2", "COA-1", "Reject", reason=" ")
		self.assertEqual(str(refused.exception), "A reason is required to withdraw COA AMB2 COA-1.")


class TestThePreview(unittest.TestCase):
	def answer(self, given, doctype="COA AMB2"):
		with item_d.Endpoint(item_d.stored(doctype, "Approved")) as e:
			e.gave = given  # what the stand-in's lot record says of this certificate (`what_it_gave`)
			return api.for_action(doctype, "COA-1", "Reject")

	def test_effect_and_released(self):
		for doctype in BOTH:
			answer = self.answer((rules.RELEASED, "Passed"), doctype)
			self.assertEqual(
				(answer["effect"], answer["released"]),
				("it takes the release away from lot record LOT-1", True),
			)
			answer = self.answer((None, None), doctype)
			self.assertEqual(
				(answer["effect"], answer["released"]),
				(
					"this certificate did not release lot record LOT-1; the lot's status does not change",
					False,
				),
			)
			answer = self.answer((rules.DECIDED, "Failed"), doctype)
			self.assertFalse(answer["released"])
			self.assertIn("takes away the status Failed", answer["effect"])

	def test_it_is_the_server_s_own_function(self):
		source = inspect.getsource(api.withdrawal)
		self.assertIn("rules.withdrawal_effect(doc, lot)", source)
		self.assertIn("rules.what_it_gave(doc, lot)", source)


class FormChecks:
	DOCTYPE = None
	form = item_d.FormBase.form

	def preview(self, **kw):
		return {"kind": "withdrawal", "available": True, "refused": None, **item_d.PREVIEW, **kw}

	def test_the_dialog_says_what_the_server_says(self):
		for effect in (
			"it takes the release away from lot record LOT-1",
			"this certificate did not release lot record LOT-1; the lot's status does not change",
		):
			out = self.form(self.preview(effect=effect, released="takes" in effect), lines=True)
			# as the form escapes it (the apostrophe too)
			shown = effect.replace("'", "&#39;")
			self.assertEqual(out["lines"][0], f'"Reject" on {self.DOCTYPE} COA-1: {shown}.')
			self.assertEqual(out["dialogs"][0]["title"], "Withdraw the approval")
			for line in out["lines"]:
				self.assertNotIn("takes its release away", line)

	def test_the_effect_arrives_escaped(self):
		out = self.form(self.preview(effect="<b>x</b>"), lines=True)
		self.assertEqual(out["lines"][0], f'"Reject" on {self.DOCTYPE} COA-1: &lt;b&gt;x&lt;/b&gt;.')


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmbForm(FormChecks, unittest.TestCase):
	DOCTYPE = "COA AMB"
	FOLDER = "coa_amb"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmb2Form(FormChecks, unittest.TestCase):
	DOCTYPE = "COA AMB2"
	FOLDER = "coa_amb2"


class TestTheOldAlertAndTheOldTexts(unittest.TestCase):
	def test_the_cancel_shows_no_alert_about_a_batch(self):
		source = inspect.getsource(amb.COAAMB.on_cancel)
		self.assertNotIn("msgprint", source)
		d = item_d.cancelled()
		with mock.patch.object(amb.frappe, "msgprint") as shown:
			refusal, _fake = item_d.run(d, item_d.CANCEL, reason=REASON)
		self.assertIsNone(refusal)
		for call in shown.call_args_list:
			self.assertNotIn("batch status updated", str(call))

	def test_no_code_of_the_app_says_the_old_texts(self):
		old = (
			'_("COA has been cancelled and batch status updated.")',
			"takes its release away from the lot.",
			"Withdraw the release",
			"A reason is required to take the release of",
		)
		for folder, _dirs, files in os.walk(PKG):
			if os.sep + "tests" in folder or "node_modules" in folder:
				continue
			for name in files:
				if name.endswith((".py", ".js", ".csv", ".json", ".html")):
					with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as f:
						text = f.read()
					for words in old:
						self.assertNotIn(words, text, os.path.join(folder, name))

	def test_every_new_or_changed_sentence_has_its_spanish(self):
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf-8", newline="") as f:
			spanish = {r[0]: r[1] for r in csv.reader(f) if r}
		texts = [
			"this certificate did not release lot record {0}; the lot's status does not change",
			"this certificate had not released lot record {0}; the lot's status did not change",
			"this certificate did not release lot record {0}; it takes away the status {1} the record has from this certificate",
			"this certificate had not released lot record {0}; the status {1} the record had from this certificate was taken away",
			"A reason is required to withdraw {0} {1}.",
			'"{0}" on {1} {2}: {3}.',
			"Withdraw the approval",
			"{0} {1} cannot be discarded: its stored state is {2}, and only a certificate in Draft can be discarded.",
			"Discard refused",
		]
		code = inspect.getsource(rules) + inspect.getsource(api)
		for folder in ("coa_amb", "coa_amb2"):
			with open(
				os.path.join(PKG, "amb_w_tds", "doctype", folder, folder + ".js"), encoding="utf-8"
			) as f:
				code += f.read()
		for text in texts:
			with self.subTest(text=text):
				self.assertIn(text, code)
				self.assertTrue(spanish.get(text), text)
				self.assertNotEqual(spanish[text], text)
				self.assertEqual(
					sorted(re.findall(r"\{\d\}", text)), sorted(re.findall(r"\{\d\}", spanish[text]))
				)


class TestTheDiscardCannotBeRunAround(unittest.TestCase):
	"""The rule is `before_discard`; Frappe 16.17.5 runs it on every path that discards (read as text)."""

	def source(self, path):
		with open(os.path.join(os.path.dirname(frappe.__file__), path), encoding="utf8") as f:
			return f.read()

	def test_run_method_always_calls_the_controllers_method(self):
		document = self.source(os.path.join("model", "document.py"))
		run_method = document[document.index("	def run_method(self, method") :].split("\n	def ")[0]
		self.assertIn("out = Document.hook(fn)(self, *args, **kwargs)", run_method)
		self.assertNotIn("flags", run_method.split("fn.__name__")[0])

	def test_run_doc_method_and_the_form_call_the_documents_discard(self):
		handler = self.source("handler.py")
		self.assertIn("response = doc.run_method(method)", handler)
		self.assertIn("doc.discard()", self.source(os.path.join("desk", "form", "save.py")))

	def test_the_state_is_read_from_the_database(self):
		self.assertIn(
			"frappe.db.get_value(doc.doctype, doc.name, [field", inspect.getsource(rules.refuse_discard)
		)


if __name__ == "__main__":
	unittest.main()
