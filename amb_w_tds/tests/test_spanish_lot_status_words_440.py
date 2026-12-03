"""TASKS-440 item H.3 (decision 535), DB-free: the Spanish withdrawal posts read fully in Spanish. The lot status values
"Pending" and "Failed" get their Spanish rows ("Pendiente", "Rechazado"), as "Passed" -> "Aprobado" (ERPNext's own
row), but for the lot DocType only: the rows carry the context "Batch AMB", which the post asks
(`certificate_posts.text_of`, `status_word`) and the lot form's Select asks (`__(option, null, df.parent)`), so the
site's other "Pending" and "Failed" (a job, a mail, a payment) are not touched.

The texts are rendered with the framework's REAL translation function (`frappe.utils.translations._`); only the
merged dictionary of the site is a stand-in, built by the framework's own reader of a CSV file
(`frappe.translate.get_translation_dict_from_file`) from this app's es.csv, plus the two framework rows a Spanish
site has for the post ("Passed" from ERPNext, the role's name). The lot codes and certificate codes are invented."""

import csv
import inspect
import json
import os
import re
import unittest
from unittest import mock

import frappe
import frappe.translate
from frappe.utils import translations

from amb_w_tds import certificate_posts as posts
from amb_w_tds import certificate_rules as rules

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ES = os.path.join(PKG, "translations", "es.csv")
FRAMEWORK_ROWS = {"Passed": "Aprobado", "Quality Manager": "Gerente de Calidad"}
SPANISH = {
	rules.RELEASED: "Registro de lote LOT-1: estado de calidad Pendiente, tras retirarse la liberación dada por COA AMB2 "
	"CERT-1. Retirada por el rol Gerente de Calidad.",
	None: "Registro de lote LOT-1: estado de calidad Aprobado; se retiró COA AMB2 CERT-1. No había liberado este "
	"registro de lote, así que esta retirada no cambió su estado. Lo retiró el rol Gerente de Calidad.",
	rules.DECIDED: "Registro de lote LOT-1: estado de calidad Pendiente; se retiró COA AMB2 CERT-1. No había liberado "
	"este registro de lote: se retiró el estado Rechazado que el registro tenía de él. Lo retiró el rol Gerente de "
	"Calidad.",
}
# the lot record's status after each withdrawal (the three cases of the site run of TASKS-438)
STATUS_AFTER = {rules.RELEASED: "Pending", None: "Passed", rules.DECIDED: "Pending"}


def rows():
	with open(ES, encoding="utf-8", newline="") as f:
		return [r for r in csv.reader(f) if r]


def site_dictionary(lang):
	"""What `get_all_translations(lang)` gives a site with this app: the framework's reading of es.csv (a row with a
	context is keyed "source:context") over the two framework rows; nothing for English."""
	if lang != "es":
		return {}
	return {**FRAMEWORK_ROWS, **frappe.translate.get_translation_dict_from_file(ES, "es", "amb_w_tds")}


def withdrawal(gave, lang="es", gave_status="Failed"):
	facts = dict(
		kind=posts.WITHDRAWN,
		doctype="COA AMB2",
		name="CERT-1",
		lot="LOT-1",
		status=STATUS_AFTER[gave],
		role="Quality Manager",
		gave=gave,
		gave_status=gave_status if gave == rules.DECIDED else None,
	)
	with (
		mock.patch.object(frappe.translate, "get_all_translations", site_dictionary),
		mock.patch.object(posts, "_", translations._),
	):
		return posts.text_of(facts, lang)


def real(text, lang="es", context=None):
	with mock.patch.object(frappe.translate, "get_all_translations", site_dictionary):
		return translations._(text, lang, context)


class TestTheThreeWithdrawalPostsInSpanish(unittest.TestCase):
	def test_each_reads_fully_in_spanish(self):
		for gave, text in SPANISH.items():
			with self.subTest(gave=gave):
				self.assertEqual(withdrawal(gave), text)
				self.assertFalse(re.findall(r"\b(Pending|Failed|Passed|Hold)\b", withdrawal(gave)))

	def test_in_english_they_are_as_before(self):
		self.assertEqual(
			withdrawal(rules.DECIDED, lang="en"),
			"Lot record LOT-1: quality status Pending; COA AMB2 CERT-1 was withdrawn. It had not released this lot "
			"record: the status Failed the record had from it was taken away. Withdrawn by the role Quality Manager.",
		)

	def test_the_release_post_says_the_status_in_spanish_too(self):
		facts = dict(
			kind=posts.RELEASED, doctype="COA AMB", name="CERT-1", lot="LOT-1", status="Failed", result="Fail"
		)
		with (
			mock.patch.object(frappe.translate, "get_all_translations", site_dictionary),
			mock.patch.object(posts, "_", translations._),
		):
			self.assertIn("estado de calidad Rechazado,", posts.text_of(facts, "es"))


class TestTheRows(unittest.TestCase):
	def test_the_two_rows_carry_the_lot_doctype_as_context(self):
		found = {(r[0], r[2]): r[1] for r in rows()}
		self.assertEqual(found[("Pending", "Batch AMB")], "Pendiente")
		self.assertEqual(found[("Failed", "Batch AMB")], "Rechazado")
		self.assertEqual(posts.LOT_STATUS_CONTEXT, rules.LOT_DOCTYPE)
		self.assertEqual(rules.LOT_DOCTYPE, "Batch AMB")

	def test_no_plain_row_changes_the_sites_other_pending_and_failed(self):
		self.assertFalse([r for r in rows() if r[0] in ("Pending", "Failed") and not r[2]])
		self.assertEqual(real("Pending"), "Pending")
		self.assertEqual(real("Failed"), "Failed")
		self.assertEqual(real("Pending", context="Email Queue"), "Pending")
		self.assertEqual(
			(real("Pending", context="Batch AMB"), real("Failed", context="Batch AMB")),
			("Pendiente", "Rechazado"),
		)
		# a value without a row of that context falls back to the plain row
		self.assertEqual(real("Passed", context="Batch AMB"), "Aprobado")

	def test_failed_is_the_word_this_app_already_uses_for_the_lot(self):
		"""The approval preview's sentence "Lot {0} will become Failed." is already "El lote {0} pasará a
		Rechazado.": the post uses the same word."""
		found = {r[0]: r[1] for r in rows() if not r[2]}
		self.assertEqual(found["Lot {0} will become Failed."], "El lote {0} pasará a Rechazado.")
		self.assertEqual(found["Lot {0} will become Passed."], "El lote {0} pasará a Aprobado.")

	def test_the_values_are_the_lot_apps_status_values(self):
		try:
			import amb_w_spc

			spc = os.path.dirname(amb_w_spc.__file__)
		except ImportError:
			self.skipTest("the lot app is not on the path")
		path = os.path.join(spc, "sfc_manufacturing", "doctype", "batch_amb", "batch_amb.json")
		with open(path, encoding="utf-8") as f:
			fields = {d["fieldname"]: d for d in json.load(f)["fields"]}
		for fieldname in ("quality_status", "certificate_status"):
			self.assertLessEqual(
				{"Pending", "Failed"}, set(fields[fieldname]["options"].split("\n")), fieldname
			)


class TestHowItIsAsked(unittest.TestCase):
	def test_both_status_values_of_the_post_are_asked_with_the_context(self):
		source = inspect.getsource(posts.text_of)
		self.assertIn("return _(value, lang, LOT_STATUS_CONTEXT)", source)
		self.assertIn('v(status_word(facts.get("status")))', source)
		self.assertIn('v(status_word(facts.get("gave_status") or "Pending"))', source)
		self.assertNotIn('t(facts.get("status"))', source)
		self.assertNotIn('t(facts.get("gave_status")', source)

	def test_the_framework_keys_a_row_with_context_and_falls_back_without(self):
		self.assertIn(
			'key = item[0] + ":" + item[2]',
			inspect.getsource(frappe.translate.get_translation_dict_from_file),
		)
		source = inspect.getsource(translations._)
		self.assertIn('string_key = f"{msg}:{context}"', source)
		self.assertIn("translated_string = all_translations.get(msg)", source)

	def test_the_desk_asks_a_select_option_with_its_doctype_as_context(self):
		path = os.path.join(
			os.path.dirname(frappe.__file__), "public", "js", "frappe", "form", "controls", "select.js"
		)
		with open(path, encoding="utf-8") as f:
			source = f.read()
		self.assertIn("this.df.context || this.df.parent || this.doctype", source)
		self.assertIn("label = __(v, null, doctype);", source)


if __name__ == "__main__":
	unittest.main()
