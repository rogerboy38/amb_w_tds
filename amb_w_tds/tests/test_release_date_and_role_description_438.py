"""TASKS-438 item E.6, DB-free: the release date in the share post (decision 522) and the description of
`COA Filler.role` (decision 529, point 9).

The share post (`certificate_posts.text_of`, kind SHARED) gets one more paragraph, "Release date: <the certificate's
approval date in the site's date format>", "Fecha de liberación: …" in Spanish, and "not recorded" when the
certificate records no approval date. The lot release and withdrawal posts get no date. The date format is the
framework's (`frappe.utils.formatdate`); here a stand-in for a site whose format is dd/mm/yyyy."""

import csv
import datetime
import json
import os
import unittest
from unittest import mock

import frappe
import frappe.utils

from amb_w_tds import certificate_posts as posts
from amb_w_tds.tests import test_certificate_posts_427 as item_b6

PKG = item_b6.PKG
FACTS = dict(
	doctype="COA AMB", name="CERT-1", product="P-0307", product_name="Powder", lot="LOT-1", result="Pass"
)
DESCRIPTION = (
	"Every role this user held, at the first fill, of those the certificate's workflow names. Kept as text: it "
	"records that moment and exempts no one."
)


def spanish():
	with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf8", newline="") as f:
		return {line[0]: line[1] for line in csv.reader(f) if len(line) > 1}


def text(kind, lang=None, **facts):
	es = spanish()
	with (
		mock.patch.object(posts, "_", lambda s, lang=None, context=None: es.get(s, s) if lang == "es" else s),
		mock.patch.object(posts, "formatdate", item_b6.site_date),
	):
		return posts.text_of(dict(FACTS, kind=kind, **facts), lang)


class TestTheShareText(unittest.TestCase):
	def test_the_release_date_is_the_fifth_paragraph(self):
		self.assertEqual(
			text(posts.SHARED, approval_date="2026-11-30"),
			"<p>Certificate shared: COA AMB CERT-1</p><p>Product: P-0307 (Powder)</p><p>Lot record: LOT-1</p>"
			"<p>Result: Pass</p><p>Release date: 30/11/2026</p>",
		)

	def test_in_spanish(self):
		self.assertTrue(
			text(posts.SHARED, "es", approval_date="2026-11-30").endswith(
				"<p>Fecha de liberación: 30/11/2026</p>"
			)
		)

	def test_without_an_approval_date(self):
		for empty in (None, ""):
			self.assertTrue(
				text(posts.SHARED, approval_date=empty).endswith("<p>Release date: not recorded</p>")
			)
			self.assertTrue(
				text(posts.SHARED, "es", approval_date=empty).endswith(
					"<p>Fecha de liberación: no registrada</p>"
				)
			)

	def test_the_date_is_in_the_sites_format_by_the_framework(self):
		self.assertIs(posts.formatdate, frappe.utils.formatdate)
		with (
			mock.patch.object(posts, "_", lambda s, lang=None, context=None: s),
			mock.patch.object(posts, "formatdate", mock.Mock(return_value="<30.11.2026>")) as formatted,
		):
			shown = posts.text_of(dict(FACTS, kind=posts.SHARED, approval_date="2026-11-30"))
		formatted.assert_called_once_with("2026-11-30")
		self.assertTrue(shown.endswith("<p>Release date: &lt;30.11.2026&gt;</p>"))  # escaped as every value

	def test_the_lot_posts_get_no_date(self):
		for kind in (posts.RELEASED, posts.WITHDRAWN):
			shown = text(kind, approval_date="2026-11-30", status="Passed", role="Quality Manager")
			self.assertNotIn("Release date", shown)
			self.assertNotIn("30/11/2026", shown)

	def test_the_fact_travels_as_text(self):
		site = item_b6.Site(settings=item_b6.CONFIGURED)
		share = item_b6.certificate(
			state="Certificate Shared",
			before="Approved",
			docstatus=1,
			approval_date=datetime.date(2026, 11, 30),
		)
		with site.running():
			facts = posts.facts_of(posts.SHARED, share)
		self.assertEqual(facts["approval_date"], "2026-11-30")
		json.dumps(facts)  # a job's arguments
		share = item_b6.certificate(
			state="Certificate Shared", before="Approved", docstatus=1, approval_date=None
		)
		with site.running():
			self.assertIsNone(posts.facts_of(posts.SHARED, share)["approval_date"])

	def test_the_new_texts_have_their_spanish(self):
		es = spanish()
		self.assertEqual(es["Release date: {0}"], "Fecha de liberación: {0}")
		self.assertTrue(es.get("not recorded"))


class TestTheRoleDescription(unittest.TestCase):
	def doctype(self):
		with open(
			os.path.join(PKG, "amb_w_tds", "doctype", "coa_filler", "coa_filler.json"), encoding="utf8"
		) as f:
			return json.load(f)

	def test_the_description_as_ruled(self):
		(role,) = [f for f in self.doctype()["fields"] if f["fieldname"] == "role"]
		self.assertEqual(role["description"], DESCRIPTION)
		self.assertEqual((role["fieldtype"], role["read_only"]), ("Data", 1))  # nothing else of it changed

	def test_the_doctype_is_newer_than_its_last_version(self):
		self.assertGreater(self.doctype()["modified"], "2026-12-02 12:00:00.000000")

	def test_its_spanish_row_is_replaced(self):
		es = spanish()
		self.assertTrue(es.get(DESCRIPTION))
		self.assertTrue(es[DESCRIPTION].startswith("Cada rol que este usuario tenía"))
		self.assertFalse([k for k in es if k.startswith("The first role this user held")])


if __name__ == "__main__":
	unittest.main()
