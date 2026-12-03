"""TASKS-444 (decisions 558 to 560), DB-free: the certificates app's part of the fix round of the release previews.

- Item A1 (558): the two release previews (`release_preview.withdrawal`, `approval`) ask read on the lot record. A
  user who may not read it gets one sentence and no lot records, levels or statuses; the certificate's own facts
  are answered as before. A user who may read it gets everything as before. Both actions, both certificate types.
  The two forms, run under node (skipped without node; the runner of `test_no_yes_when_preview_refuses_node_433`),
  show that sentence and the action's buttons as today.
- Item N5 (560): `release_preview._certificate` answers a name the user may not read and a name that does not exist
  the same way: the same exception type and the same sentence, and nothing else in the message log.
  (Item N1 has its own tests: `test_copies_read_their_source_444`.)"""

import inspect
import shutil
import unittest

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds.api import release_preview as api
from amb_w_tds.tests import test_final_approval_confirmation_425 as confirmation
from amb_w_tds.tests import test_no_yes_when_preview_refuses_node_433 as node433
from amb_w_tds.tests import test_withdrawal_reason_425 as item_d
from amb_w_tds.tests.test_grade_rows_422 import grade_row
from amb_w_tds.tests.test_release_at_approved_b3 import row

BOTH = ("COA AMB", "COA AMB2")
NOT_READABLE = "Your user may not read lot record LOT-1, so this dialog cannot show what changes there."
LOT_KEYS = ("records", "becomes", "outcome")


def withdrawal(doctype, lot_read=True, lot="LOT-1"):
	"""`for_action(..., "Reject")` on an Approved certificate whose lot record the user may (not) read."""
	with item_d.Endpoint(item_d.stored(doctype, "Approved", lot=lot), standing=item_d.STANDING) as e:
		e.lot_read = lot_read
		return api.for_action(doctype, "COA-1", "Reject"), e


def approval(doctype, lot_read=True, rows=None):
	"""`for_action(..., "Approve")` on a certificate in Pending Supervisor whose lot the user may (not) read."""
	with confirmation.Endpoint(confirmation.pending(doctype, rows=rows), standing=confirmation.STANDING) as e:
		e.lot_read = lot_read
		return api.for_action(doctype, "COA-1", "Approve"), e


class TestWithdrawalPreviewReadsTheLot(unittest.TestCase):
	def test_no_read_on_the_lot_no_lot_data(self):
		for doctype in BOTH:
			for lot_read in (False, item_d.MISSING):
				with self.subTest(doctype=doctype, lot_read=lot_read):
					answer, e = withdrawal(doctype, lot_read)
					self.assertEqual(answer["lot_not_readable"], NOT_READABLE)
					self.assertEqual(e.asked, [])  # the lot app is not asked
					self.assertEqual(
						(answer["records"], answer["becomes"], answer["outcome"]), ([], None, None)
					)
					# `effect` and `released` are read from the lot record's own release fields
					self.assertEqual((answer["effect"], answer["released"]), (None, None))
					self.assertEqual(
						(answer["kind"], answer["lot"], answer["refused"]), ("withdrawal", "LOT-1", None)
					)
					self.assertEqual(e.lots_asked, ["LOT-1"])
					self.assertEqual(e.doc.messages, [])  # no "not found" and no permission message

	def test_read_on_the_lot_everything_as_before(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				answer, e = withdrawal(doctype)
				self.assertIsNone(answer["lot_not_readable"])
				self.assertEqual(e.asked, [(doctype, "COA-1", "LOT-1", item_d.STANDING)])
				self.assertEqual(answer["records"], item_d.PREVIEW["records"])
				self.assertEqual(
					(answer["becomes"], answer["outcome"], answer["released"]),
					("Pending", item_d.PREVIEW["outcome"], True),
				)
				self.assertEqual(answer["effect"], "it takes the release away from lot record LOT-1")

	def test_no_lot_asks_no_read(self):
		answer, e = withdrawal("COA AMB2", lot_read=False, lot=None)
		self.assertEqual((answer["lot_not_readable"], e.lots_asked, e.asked), (None, [], []))

	def test_the_servers_refusal_of_the_action_is_unchanged(self):
		"""The missing right is judged first, as before: the lot is not asked about at all then."""
		with item_d.Endpoint(item_d.stored("COA AMB", "Approved"), roles=("Quality User",)) as e:
			e.lot_read = False
			e.doc.permissions = {"read"}
			answer = api.for_action("COA AMB", "COA-1", "Reject")
		self.assertTrue(answer["not_allowed"])
		self.assertNotIn("lot_not_readable", answer)
		self.assertEqual(e.lots_asked, [])


class TestApprovalPreviewReadsTheLot(unittest.TestCase):
	def test_no_read_on_the_lot_no_lot_data_and_the_certificates_own_facts(self):
		for doctype in BOTH:
			for lot_read in (False, item_d.MISSING):
				with self.subTest(doctype=doctype, lot_read=lot_read):
					answer, e = approval(doctype, lot_read)
					self.assertEqual(answer["lot_not_readable"], NOT_READABLE)
					self.assertEqual(e.asked, [])
					self.assertEqual(
						{
							k: answer[k]
							for k in (*LOT_KEYS, "lot_items", "by_result", "refused", "refused_by")
						},
						{
							"records": [],
							"becomes": None,
							"outcome": None,
							"lot_items": [],
							"by_result": None,
							"refused": None,
							"refused_by": None,
						},
					)
					self.assertEqual(
						(
							answer["kind"],
							answer["lot"],
							answer["result"],
							answer["product"],
							answer["held_rows"],
						),
						("approval", "LOT-1", "Pass", "ITEM-1", []),
					)
					self.assertEqual(e.doc.messages, [])

	def test_held_rows_and_the_certificates_own_refusal_are_still_answered(self):
		for doctype in BOTH:
			rows = [row("r1", "5"), grade_row("Appearance", rules.GRADE_HELD)]
			answer, _e = approval(doctype, False, rows=rows)
			self.assertEqual(
				(answer["held_rows"], answer["lot_not_readable"]), (["Appearance"], NOT_READABLE)
			)
			d = confirmation.pending(doctype)
			d.filled_by = None
			with confirmation.Endpoint(d) as e:
				e.lot_read = False
				answer = api.for_action(doctype, "COA-1", "Approve")
			self.assertIn("it is not recorded who entered its results", answer["refused"])
			self.assertEqual(answer["refused_by"], "certificate")

	def test_read_on_the_lot_everything_as_before(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				answer, e = approval(doctype)
				self.assertIsNone(answer["lot_not_readable"])
				self.assertEqual(e.asked, [(doctype, "COA-1", "LOT-1", "Pass", confirmation.STANDING)])
				self.assertEqual(
					(answer["becomes"], answer["records"], answer["lot_items"], answer["by_result"]),
					("Passed", confirmation.PASSED["records"], ["ITEM-1"], "Passed"),
				)


class TestCertificateNameAnswersAlike(unittest.TestCase):
	"""Item N5: a name the user may not read and a name that does not exist get the same answer."""

	def refusal(self, doctype, missing):
		with item_d.Endpoint(item_d.stored(doctype, "Approved")) as e:
			if missing:

				def not_found(dt, name):
					e.doc.messages.append({"message": f"{dt} {name} not found"})
					raise frappe.DoesNotExistError(f"{dt} {name} not found")

				e.fake.get_doc.side_effect = not_found
			else:
				e.doc.permissions = {"write", "cancel"}  # every right but read
			with self.assertRaises(Exception) as caught:
				api.withdrawal(doctype, "COA-1")
		return type(caught.exception), str(caught.exception), list(e.doc.messages), e

	def test_same_type_and_sentence(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				unreadable = self.refusal(doctype, missing=False)
				missing = self.refusal(doctype, missing=True)
				self.assertEqual(unreadable[:3], missing[:3])
				self.assertIs(unreadable[0], frappe.PermissionError)
				self.assertEqual(
					unreadable[1],
					f"{doctype} COA-1: your user may not read this certificate, or it does not exist.",
				)
				self.assertEqual(unreadable[2], [])
				for e in (unreadable[3], missing[3]):
					self.assertEqual((e.asked, e.lots_asked), ([], []))

	def test_every_endpoint_goes_through_it(self):
		for fn in (api.for_action, api.withdrawal, api.approval, api.withdraw):
			self.assertIn("_certificate(doctype, name)", inspect.getsource(fn))

	def test_the_name_is_escaped(self):
		with item_d.Endpoint(item_d.stored("COA AMB", "Approved")) as e:
			e.doc.permissions = set()
			with self.assertRaises(frappe.PermissionError) as caught:
				api.withdrawal("COA AMB", "<b>x</b>")
		self.assertIn("&lt;b&gt;x&lt;/b&gt;", str(caught.exception))


class FormsBase:
	"""What the two forms show for a lot record the user may not read: the sentence, and the buttons as today.
	The runner and its two readers are the ones of TASKS-433 (not its tests)."""

	form = node433.FormBase.form
	only_close = node433.FormBase.only_close

	def test_withdrawal_the_sentence_and_the_reason_dialog(self):
		preview = node433.withdrawal(
			lot_not_readable=NOT_READABLE, effect=None, released=None, records=[], becomes=None, outcome=None
		)
		out = self.form(preview, action="Reject", press="primary", typed="the wrong lot was chosen")
		self.assertEqual(len(out["dialogs"]), 1)
		dialog = out["dialogs"][0]
		self.assertEqual((dialog["primary"], dialog["secondary"]), ("Reject", "Do not withdraw"))
		self.assertEqual([f["fieldname"] for f in dialog["fields"]], ["what", "reason"])
		text = dialog["fields"][0]["options"]
		self.assertEqual(
			text,
			f'<p>"Reject" on {self.DOCTYPE} COA-1.</p><p>{NOT_READABLE}</p>'
			"<p>Give the reason. It is kept on the certificate and written into the history of each lot record "
			"that changes.</p>",
		)
		self.assertEqual(out["calls"], [node433.FOR_ACTION, node433.WITHDRAW])

	def test_approval_the_sentence_and_yes_no(self):
		preview = node433.approval(
			lot_not_readable=NOT_READABLE, lot_items=[], becomes=None, outcome=None, by_result=None
		)
		out = self.form(preview, press="yes")
		self.assertEqual((len(out["confirms"]), out["dialogs"]), (1, []))
		self.assertEqual(
			out["confirms"][0],
			f"<p>Final approval of {self.DOCTYPE} COA-1.</p><p>Product: ITEM-1 (Invented product)</p>"
			f"<p>Lot: LOT-1</p><p>{NOT_READABLE}</p><p>Approve it?</p>",
		)
		self.assertEqual((out["resolved"], out["selected"]), (True, "Approve"))

	def test_approval_with_a_held_row_close_only_as_today(self):
		preview = node433.approval(
			lot_not_readable=NOT_READABLE,
			lot_items=[],
			held_rows=["Appearance"],
			becomes=None,
			by_result=None,
		)
		out = self.form(preview)
		text = self.only_close(out, "approval")
		self.assertIn(NOT_READABLE, text)
		self.assertIn("these rows are graded Held: Appearance", text)

	def test_the_sentence_arrives_escaped(self):
		preview = node433.approval(lot_not_readable="<b>x</b>", lot_items=[], becomes=None, by_result=None)
		out = self.form(preview)
		self.assertIn("<p>&lt;b&gt;x&lt;/b&gt;</p>", out["confirms"][0])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmbForm(FormsBase, unittest.TestCase):
	FOLDER, DOCTYPE = "coa_amb", "COA AMB"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestCoaAmb2Form(FormsBase, unittest.TestCase):
	FOLDER, DOCTYPE = "coa_amb2", "COA AMB2"
