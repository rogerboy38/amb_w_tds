"""TASKS-425 item F (decision 435), DB-free: the public QR page shows the certificate in force.

An amendment keeps its original's token, so one token can be carried by a cancelled original and its amendments.
`coa_qr.certificate_for_token` chooses the one the scan shows; `www/cv.py` opens a PDF only for a shared
certificate and says "withdrawn" when every certificate of the token is cancelled. The page's own `get_context` and
template are run, with the database and the redirect stood in for."""

import os
import types
import unittest
from unittest import mock

import frappe
import jinja2

from amb_w_tds import coa_qr
from amb_w_tds.www import cv

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "tok-0001"
ORIGINAL, FIRST, SECOND = "COA-26-0007", "COA-26-0007-1", "COA-26-0007-2"


class Redirected(Exception):
	pass


def certificate(name, docstatus, creation, token=TOKEN, amended_from=None):
	return frappe._dict(
		name=name,
		coa_number=name,
		item_name="Invented product",
		docstatus=docstatus,
		amended_from=amended_from,
		creation=creation,
		qr_token=token,
	)


def scan(certificates, token=TOKEN, pdfs=None):
	"""One scan of `token` over the stored `certificates` (given in the order the database happens to return them).
	`pdfs` maps a certificate to its shared PDF. -> (context, the redirect or None, what was asked of the database)."""
	asked = []
	pdfs = pdfs or {}

	def get_all(doctype, filters=None, fields=None, **kw):
		asked.append((doctype, dict(filters)))
		if doctype == "File":
			url = pdfs.get(filters["attached_to_name"])
			return [frappe._dict(file_url=url)] if url else []
		return [frappe._dict(c) for c in certificates if c.qr_token == filters["qr_token"]]

	flags = frappe._dict()
	fake = types.SimpleNamespace(
		get_all=get_all,
		form_dict=frappe._dict(t=token),
		local=types.SimpleNamespace(flags=flags),
		Redirect=Redirected,
		db=types.SimpleNamespace(
			get_value=mock.Mock(side_effect=AssertionError("the token is read by get_all"))
		),
	)
	context, redirect = frappe._dict(), None
	with mock.patch.object(cv, "frappe", fake), mock.patch.object(coa_qr, "frappe", fake):
		try:
			cv.get_context(context)
		except Redirected:
			redirect = flags.redirect_location
	return context, redirect, asked


def page(context):
	"""The page's own template, rendered with the context `get_context` made (the site's base template stood in for)."""
	with open(os.path.join(PKG, "www", "cv.html"), encoding="utf-8") as f:
		source = f.read()
	env = jinja2.Environment(
		loader=jinja2.DictLoader(
			{"cv.html": source, "templates/web.html": "{% block page_content %}{% endblock %}"}
		)
	)
	return env.get_template("cv.html").render(**context)


class TestTheCertificateInForce(unittest.TestCase):
	def test_original_cancelled_and_amendment_shared_opens_the_amendments_pdf(self):
		stored = [
			certificate(ORIGINAL, 2, "2026-11-01 10:00:00"),
			certificate(FIRST, 1, "2026-11-20 10:00:00", amended_from=ORIGINAL),
		]
		pdfs = {ORIGINAL: "/files/original.pdf", FIRST: "/files/amendment.pdf"}
		for order in (stored, stored[::-1]):  # whichever row the database returns first
			with self.subTest(first=order[0].name):
				context, redirect, _asked = scan(order, pdfs=pdfs)
				self.assertEqual(redirect, "/files/amendment.pdf")

	def test_the_amendment_shared_without_a_pdf_yet_shows_the_amendment_as_released(self):
		stored = [
			certificate(ORIGINAL, 2, "2026-11-01 10:00:00"),
			certificate(FIRST, 1, "2026-11-20 10:00:00", amended_from=ORIGINAL),
		]
		context, redirect, _asked = scan(stored, pdfs={ORIGINAL: "/files/original.pdf"})
		self.assertIsNone(redirect)  # never the cancelled original's PDF
		self.assertEqual((context.coa.name, context.released, context.withdrawn), (FIRST, True, False))
		html = page(context)
		self.assertIn("Authentic AMB certificate", html)
		self.assertIn(FIRST, html)

	def test_every_certificate_cancelled_says_withdrawn_and_opens_no_pdf(self):
		stored = [
			certificate(ORIGINAL, 2, "2026-11-01 10:00:00"),
			certificate(FIRST, 2, "2026-11-20 10:00:00", amended_from=ORIGINAL),
		]
		pdfs = {ORIGINAL: "/files/original.pdf", FIRST: "/files/amendment.pdf"}
		for order in (stored, stored[::-1]):
			with self.subTest(first=order[0].name):
				context, redirect, asked = scan(order, pdfs=pdfs)
				self.assertIsNone(redirect)
				self.assertNotIn("File", [doctype for doctype, _f in asked])  # its PDF is not even looked up
				self.assertEqual(
					(context.coa.name, context.released, context.withdrawn), (FIRST, False, True)
				)
				html = page(context)
				self.assertIn("Certificate withdrawn", html)
				self.assertNotIn("Authentic AMB certificate", html)
				self.assertNotIn("not yet released", html)

	def test_one_cancelled_certificate_alone_says_withdrawn(self):
		context, redirect, _asked = scan(
			[certificate(ORIGINAL, 2, "2026-11-01 10:00:00")], pdfs={ORIGINAL: "/files/original.pdf"}
		)
		self.assertIsNone(redirect)
		self.assertTrue(context.withdrawn)
		self.assertIn("Certificate withdrawn", page(context))

	def test_one_certificate_only_as_before(self):
		shared = [certificate(ORIGINAL, 1, "2026-11-01 10:00:00")]
		_context, redirect, _asked = scan(shared, pdfs={ORIGINAL: "/files/original.pdf"})
		self.assertEqual(redirect, "/files/original.pdf")
		context, redirect, _asked = scan(shared)
		self.assertIsNone(redirect)
		self.assertEqual((context.released, context.withdrawn), (True, False))
		self.assertIn("Authentic AMB certificate", page(context))

	def test_original_cancelled_and_amendment_still_a_draft_is_not_yet_released(self):
		stored = [
			certificate(ORIGINAL, 2, "2026-11-01 10:00:00"),
			certificate(FIRST, 0, "2026-11-20 10:00:00", amended_from=ORIGINAL),
		]
		pdfs = {ORIGINAL: "/files/original.pdf", FIRST: "/files/typed-by-hand.pdf"}
		context, redirect, _asked = scan(stored, pdfs=pdfs)
		self.assertIsNone(redirect)  # a PDF is opened for a shared certificate only
		self.assertEqual((context.coa.name, context.released, context.withdrawn), (FIRST, False, False))
		html = page(context)
		self.assertIn("not yet released", html)
		self.assertNotIn("Certificate withdrawn", html)

	def test_several_not_cancelled_the_shared_one_first_then_the_newest(self):
		first = certificate(FIRST, 1, "2026-11-20 10:00:00", amended_from=ORIGINAL)
		second = certificate(SECOND, 1, "2026-11-25 10:00:00", amended_from=FIRST)
		draft = certificate("COA-26-0007-3", 0, "2026-11-28 10:00:00", amended_from=SECOND)
		cancelled = certificate(ORIGINAL, 2, "2026-11-01 10:00:00")
		for order in ([cancelled, first, second], [second, first, cancelled], [first, cancelled, second]):
			with self.subTest(order=[c.name for c in order]):
				with mock.patch.object(
					coa_qr, "frappe", types.SimpleNamespace(get_all=lambda *a, **k: order)
				):
					self.assertEqual(coa_qr.certificate_for_token(TOKEN).name, SECOND)  # the newest amendment
		with mock.patch.object(
			coa_qr, "frappe", types.SimpleNamespace(get_all=lambda *a, **k: [draft, first, cancelled])
		):
			# a newer draft does not hide the certificate in force
			self.assertEqual(coa_qr.certificate_for_token(TOKEN).name, FIRST)
		with mock.patch.object(
			coa_qr, "frappe", types.SimpleNamespace(get_all=lambda *a, **k: [cancelled, draft])
		):
			self.assertEqual(coa_qr.certificate_for_token(TOKEN).name, draft.name)

	def test_same_creation_the_name_decides(self):
		a = certificate("COA-26-0009", 1, "2026-11-20 10:00:00")
		b = certificate("COA-26-0009-1", 1, "2026-11-20 10:00:00")
		for order in ([a, b], [b, a]):
			with mock.patch.object(coa_qr, "frappe", types.SimpleNamespace(get_all=lambda *a_, **k: order)):
				self.assertEqual(coa_qr.certificate_for_token(TOKEN).name, "COA-26-0009-1")

	def test_a_token_no_certificate_carries_and_no_token(self):
		context, redirect, asked = scan([certificate(ORIGINAL, 1, "2026-11-01 10:00:00")], token="another")
		self.assertIsNone(redirect)
		self.assertIsNone(context.coa)
		self.assertEqual((context.released, context.withdrawn), (False, False))
		self.assertIn("No matching certificate", page(context))
		context, redirect, asked = scan([certificate(ORIGINAL, 1, "2026-11-01 10:00:00")], token="  ")
		self.assertEqual((context.coa, redirect, asked), (None, None, []))

	def test_the_lookup_reads_by_the_token_only(self):
		_context, _redirect, asked = scan([certificate(ORIGINAL, 1, "2026-11-01 10:00:00")])
		self.assertEqual(asked[0], ("COA AMB", {"qr_token": TOKEN}))


class TestAnAmendmentKeepsItsOriginalsToken(unittest.TestCase):
	def test_a_token_that_is_there_is_kept_at_the_share(self):
		"""`get_or_create_token` (run at every share): the amendment arrives with its original's token, copied by
		the form's Amend, and keeps it; only a certificate without a token gets a new one."""
		written = []
		fake = types.SimpleNamespace(
			db=types.SimpleNamespace(
				get_value=lambda doctype, name, field: {FIRST: TOKEN}.get(name),
				set_value=lambda *a, **k: written.append(a),
			),
			generate_hash=lambda length: "new-token",
		)
		with mock.patch.object(coa_qr, "frappe", fake):
			self.assertEqual(coa_qr.get_or_create_token(frappe._dict(name=FIRST)), TOKEN)
			self.assertEqual(written, [])
			self.assertEqual(coa_qr.get_or_create_token(frappe._dict(name="COA-26-0008")), "new-token")
		self.assertEqual(len(written), 1)


if __name__ == "__main__":
	unittest.main()
