"""Review of TASKS-438, finding 1 (decision 528, "withdrawal texts say what really happens"), DB-free: the withdrawal's
Raven post (`certificate_posts`, kind WITHDRAWN) says "after the release by … was withdrawn" only when this
certificate had released that lot record, by the same decision as the withdrawal's other texts (item E.5,
`certificate_rules.what_it_gave`):

- released (the record named this certificate, Passed, as its own certificate or under a hand hold): the text as
  before;
- the record's status came from this certificate but was no release (Failed, or Hold from a Partial result): that
  status was taken away;
- the record did not name this certificate (the shared COA AMB of the TASKS-437 shapes (b) and (x)): the withdrawal
  did not change its status.

The post is built in a job after the commit, and its doc event runs after the lot app wrote the record (which then
no longer names the certificate). So the answer is the one the withdrawal read BEFORE the lot app wrote, kept on the
document by `keep_withdrawal_reason` (the read its Comment uses), and it travels to the job as plain values. The
certificate codes and lot codes are invented."""

import csv
import inspect
import os
import re
import unittest
from unittest import mock

from amb_w_tds import certificate_posts as posts
from amb_w_tds import certificate_rules as rules
from amb_w_tds.tests import test_certificate_posts_427 as item_b6
from amb_w_tds.tests import test_withdrawal_reason_425 as item_d
from amb_w_tds.tests.test_release_at_approved_b3 import APPROVED_PATH, WITHDRAWN_PATH

BOTH = ("COA AMB", "COA AMB2")
RELEASED_TEXT = (
	"Lot record LOT-1: quality status Pending, after the release by {0} CERT-1 was withdrawn. Withdrawn by the role "
	"Quality Manager."
)
NOT_RELEASED_TEXT = (
	"Lot record LOT-1: quality status Passed; {0} CERT-1 was withdrawn. It had not released this lot record, so this "
	"withdrawal did not change its status. Withdrawn by the role Quality Manager."
)
DECIDED_TEXT = (
	"Lot record LOT-1: quality status Pending; {0} CERT-1 was withdrawn. It had not released this lot record: the "
	"status Failed the record had from it was taken away. Withdrawn by the role Quality Manager."
)
NOT_RELEASED = "this withdrawal did not change its status"


def withdrawals(doctype):
	"""The saves that post a withdrawal: the Reject of an Approved certificate, and (COA AMB) the cancel of a shared
	one."""
	found = [("on_update", item_b6.certificate(doctype, state="Draft", before="Approved"))]
	if doctype == "COA AMB":
		found.append(
			("on_cancel", item_b6.certificate(state="Cancelled", before="Certificate Shared", docstatus=2))
		)
	return found


def posted(event, doc, gave, status="Pending", kept=None):
	"""-> the text sent. `gave`: what the record says of the certificate when read in the post's request; `kept`:
	what the withdrawal kept on the document before the lot app wrote (`keep_withdrawal_reason`), if anything."""
	site = item_b6.Site(settings=item_b6.CONFIGURED)
	site.lot_status["LOT-1"] = status
	site.gave = {"LOT-1": gave}
	if kept is not None:
		doc._withdrawal_gave = kept
	sent = site.posted(event, doc)
	return sent[0][2] if sent else None


def english(facts):
	"""`text_of` with the framework's translation function as a site in English gives it (no site here)."""
	with mock.patch.object(posts, "_", lambda text, lang=None, context=None: text):
		return posts.text_of(facts)


class TestTheThreeTexts(unittest.TestCase):
	def test_released_says_the_release_was_withdrawn(self):
		for doctype in BOTH:
			for event, doc in withdrawals(doctype):
				with self.subTest(doctype=doctype, event=event):
					self.assertEqual(
						posted(event, doc, (rules.RELEASED, "Passed")), RELEASED_TEXT.format(doctype)
					)

	def test_not_released_says_the_status_did_not_change(self):
		"""The finding's scenario: a shared COA AMB whose lot record does not name it is cancelled."""
		for doctype in BOTH:
			for event, doc in withdrawals(doctype):
				with self.subTest(doctype=doctype, event=event):
					text = posted(event, doc, (None, None), status="Passed")
					self.assertEqual(text, NOT_RELEASED_TEXT.format(doctype))
					self.assertNotIn("after the release", text)

	def test_a_status_from_this_certificate_that_was_no_release(self):
		for doctype in BOTH:
			for event, doc in withdrawals(doctype):
				with self.subTest(doctype=doctype, event=event):
					text = posted(event, doc, (rules.DECIDED, "Failed"))
					self.assertEqual(text, DECIDED_TEXT.format(doctype))

	def test_values_are_escaped(self):
		text = english(
			dict(
				kind=posts.WITHDRAWN,
				doctype="COA AMB",
				name="C-<1>",
				lot="LOT-1",
				status="Pending",
				role="Quality Manager",
				gave=rules.DECIDED,
				gave_status="<b>Hold</b>",
			)
		)
		self.assertIn("the status &lt;b&gt;Hold&lt;/b&gt; the record", text)
		self.assertIn("COA AMB C-&lt;1&gt; was withdrawn", text)

	def test_a_job_queued_by_the_version_before_keeps_its_text(self):
		"""Its facts carry no `gave`: the text is the one that version would have sent."""
		text = english(
			dict(kind=posts.WITHDRAWN, doctype="COA AMB", name="CERT-1", lot="LOT-1", status="Pending")
		)
		self.assertIn("after the release by COA AMB CERT-1 was withdrawn", text)


class TestDecidedInTheRequestBeforeTheLotAppWrote(unittest.TestCase):
	def test_the_answer_kept_by_the_withdrawal_wins_over_a_read_after_the_lot_app_wrote(self):
		for doctype in BOTH:
			for event, doc in withdrawals(doctype):
				with self.subTest(doctype=doctype, event=event):
					# the lot app reset the record: read now it names nobody; the withdrawal read it before
					text = posted(event, doc, (None, None), kept=("LOT-1", rules.RELEASED, "Passed"))
					self.assertEqual(text, RELEASED_TEXT.format(doctype))
					doc = withdrawals(doctype)[0 if event == "on_update" else 1][1]
					text = posted(
						event, doc, (rules.RELEASED, "Passed"), status="Passed", kept=("LOT-1", None, None)
					)
					self.assertEqual(text, NOT_RELEASED_TEXT.format(doctype))

	def test_an_answer_kept_for_another_lot_record_is_not_used(self):
		doc = item_b6.certificate("COA AMB2", state="Draft", before="Approved")
		text = posted("on_update", doc, (rules.RELEASED, "Passed"), kept=("LOT-9", None, None))
		self.assertEqual(text, RELEASED_TEXT.format("COA AMB2"))

	def test_the_facts_are_plain_values_and_the_job_reads_no_lot_record(self):
		site = item_b6.Site(settings=item_b6.CONFIGURED)
		site.gave = {"LOT-1": (rules.DECIDED, "Hold")}
		site.event("on_update", item_b6.certificate("COA AMB2", state="Draft", before="Approved"))
		site.commit()
		facts = site.jobs[0][2]["facts"]
		self.assertEqual((facts["gave"], facts["gave_status"]), ("decided", "Hold"))
		site.gave = {"LOT-1": (rules.RELEASED, "Passed")}  # what a read in the job would find: not asked
		with mock.patch.object(rules, "what_it_gave", side_effect=AssertionError("read in the job")):
			text = site.work()[0][2]
		self.assertIn("the status Hold the record had from it was taken away", text)

	def test_only_a_withdrawal_carries_the_fact(self):
		site = item_b6.Site(settings=item_b6.CONFIGURED)
		site.event("on_update", item_b6.certificate())
		site.event(
			"on_submit", item_b6.certificate(state="Certificate Shared", before="Approved", docstatus=1)
		)
		site.commit()
		for _method, _queue, kwargs in site.jobs:
			self.assertNotIn("gave", kwargs["facts"])


class TestTheWithdrawalKeepsWhatItFound(unittest.TestCase):
	"""`keep_withdrawal_reason` reads the record once, before the lot app writes it, for the Comment and for the
	post; run through both paths of the certificate (Reject, cancel) in the stand-in site of item E.5."""

	def run_it(self, doc, steps, lot_record):
		reads = []

		def gave(d, lot, real=rules.what_it_gave):
			reads.append(lot)
			return real(d, lot)

		def lot_app_writes(*a, **k):
			lot_record.update(
				released_by_doctype=None, released_by=None, status_source="", certificate_status=""
			)

		spc = {
			APPROVED_PATH: mock.Mock(name="approved"),
			WITHDRAWN_PATH: mock.Mock(side_effect=lot_app_writes),
		}
		with mock.patch.object(rules, "what_it_gave", gave):
			refusal, fake = item_d.run(doc, steps, reason=item_d.REASON, lot_record=lot_record, spc=spc)
		self.assertIsNone(refusal)
		fake.withdrawn.assert_called_once()
		return reads

	def test_kept_on_the_document_from_one_read(self):
		for doctype in BOTH:
			for lot_record, kept in (
				(item_d.released_by(item_d.rejected(doctype)), ("LOTE-1", rules.RELEASED, "Passed")),
				(
					dict(item_d.released_by(item_d.rejected(doctype)), released_by="COA-2"),
					("LOTE-1", None, None),
				),
				(
					dict(item_d.released_by(item_d.rejected(doctype)), certificate_status="Failed"),
					("LOTE-1", rules.DECIDED, "Failed"),
				),
			):
				with self.subTest(doctype=doctype, kept=kept):
					d = item_d.rejected(doctype)
					self.assertEqual(self.run_it(d, item_d.SAVE, dict(lot_record)), ["LOTE-1"])
					self.assertEqual(d._withdrawal_gave, kept)
		d = item_d.cancelled()
		self.run_it(d, item_d.CANCEL, item_d.released_by(d))
		self.assertEqual(d._withdrawal_gave, ("LOTE-1", rules.RELEASED, "Passed"))

	def test_the_post_after_the_lot_app_wrote_still_says_the_release_was_withdrawn(self):
		"""The two modules together: the record no longer names the certificate when the post's doc event runs."""
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				d = item_d.rejected(doctype)
				lot_record = item_d.released_by(d)
				self.run_it(d, item_d.SAVE, lot_record)
				self.assertEqual(lot_record["released_by"], None)  # the lot app wrote it
				site = item_b6.Site(settings=item_b6.CONFIGURED)
				site.lot_status["LOTE-1"] = "Pending"
				site.gave = {"LOTE-1": (None, None)}  # what a read now would find
				sent = site.posted("on_update", d)
				self.assertEqual(
					sent[0][2],
					f"Lot record LOTE-1: quality status Pending, after the release by {doctype} COA-1 was withdrawn. "
					"Withdrawn by the role Quality Manager.",
				)


class TestSpanish(unittest.TestCase):
	def spanish(self):
		with open(os.path.join(item_b6.PKG, "translations", "es.csv"), encoding="utf8", newline="") as f:
			return {line[0]: line[1] for line in csv.reader(f) if len(line) > 1}

	def test_the_two_new_texts_have_their_spanish_with_the_same_placeholders(self):
		spanish = self.spanish()
		texts = re.findall(r'"(Lot record \{0\}: quality status \{1\}; [^"]*)"', inspect.getsource(posts))
		self.assertEqual(len(texts), 2)
		for text in texts:
			self.assertTrue(spanish.get(text), text)
			self.assertNotEqual(spanish[text], text)
			self.assertEqual(
				sorted(re.findall(r"\{\d\}", text)), sorted(re.findall(r"\{\d\}", spanish[text]))
			)

	def test_in_spanish(self):
		spanish = self.spanish()
		with mock.patch.object(posts, "_", lambda s, lang=None, context=None: spanish.get(s, s)):
			text = posts.text_of(
				dict(
					kind=posts.WITHDRAWN,
					doctype="COA AMB",
					name="CERT-1",
					lot="LOT-1",
					status="Passed",
					role="Quality Manager",
					gave=None,
				),
				"es",
			)
		self.assertEqual(
			text,
			"Registro de lote LOT-1: estado de calidad Passed; se retiró COA AMB CERT-1. No había liberado este "
			"registro de lote, así que esta retirada no cambió su estado. Lo retiró el rol Quality Manager.",
		)
