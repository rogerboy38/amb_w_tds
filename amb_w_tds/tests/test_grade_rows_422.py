"""TASKS-422 item E (tds), DB-free: grade rows, decisions 430 and 432.

- A row of the specification can be marked as a grade row (`custom_is_grade_row`); it has no numeric limits.
- On the certificate (both types; the row DocType and the rule are shared) a grade row carries `grade`, one of the
  stored words Accepted / Held / Rejected; the user reads their translation. The server judges: Accepted is Pass,
  Rejected is Fail, Held is "Held" (neither), no grade is Pending.
- While a row is Held the final approval is refused with the rows named; Review and Approve (Quality) pass; the lot
  is not written. The overall result is then Partial / Under Review (Fail when another row fails).
- Numeric rows are judged as before.

The controllers' real `validate` runs on documents built without a database, as in `test_certificate_rules_b1`."""

import csv
import json
import os
import unittest
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds import hooks
from amb_w_tds.tests.test_certificate_rules_b1 import cert, row, save, site, stored
from amb_w_tds.tests.test_identity_share_freeze_387 import APPROVER, FILLER, as_sent, in_review, run

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BOTH = ("COA AMB", "COA AMB2")
SPANISH = {"Accepted": "Aceptado", "Held": "Retenido", "Rejected": "Rechazado"}
HELD_REFUSAL = "these rows are graded Held: "


def grade_row(name, grade=None, **kw):
	"""A grade row as the form sends it: marked, with its grade, no result, no limits."""
	r = row(name, "", spec="")
	r.update(is_grade=1, grade=grade)
	r.update(kw)
	return r


def judged(doctype, rows):
	d = cert(doctype, rows=rows)
	refusal = save(d, user="someone")
	return refusal, d


def _json(*parts):
	with open(os.path.join(PKG, *parts), encoding="utf8") as f:
		return json.load(f)


class TestTheThreeGrades(unittest.TestCase):
	def test_accepted_is_pass_rejected_is_fail_held_is_held_and_no_grade_is_pending(self):
		for doctype in BOTH:
			for grade, status in (
				("Accepted", "Pass"),
				("Rejected", "Fail"),
				("Held", "Held"),
				(None, "Pending"),
				("", "Pending"),
			):
				with self.subTest(doctype=doctype, grade=grade):
					refusal, d = judged(doctype, [grade_row("seal", grade)])
					self.assertIsNone(refusal)
					self.assertEqual(d.coa_quality_test_parameter[0].status, status)

	def test_the_overall_result_of_each_grade(self):
		for doctype in BOTH:
			for grades, expected in (
				(["Accepted", "Accepted"], ("Pass", "Compliant", 100, 100)),
				(["Accepted", "Rejected"], ("Fail", "Non-Compliant", 50, 100)),
				(["Accepted", None], ("Partial", "Under Review", 50, 50)),
				([None, None], ("Pending", "Pending", 0, 0)),
			):
				with self.subTest(doctype=doctype, grades=grades):
					_refusal, d = judged(doctype, [grade_row(f"g{i}", g) for i, g in enumerate(grades)])
					self.assertEqual(
						(d.overall_result, d.compliance_status, d.pass_percentage, d.tested_percentage),
						expected,
					)

	def test_a_grade_row_is_not_judged_by_its_result_or_its_limits(self):
		"""Whatever the row carries besides its grade (a typed result, limits, a specification text) is not read."""
		for doctype in BOTH:
			out_of_range = grade_row("seal", "Accepted", result="50", min_value=1, max_value=10, numeric=1)
			in_range = grade_row(
				"label", "Rejected", result="5", min_value=1, max_value=10, specification="1 - 10"
			)
			not_available = grade_row("pallet", "Accepted", result="N/A")
			_refusal, d = judged(doctype, [out_of_range, in_range, not_available])
			self.assertEqual([r.status for r in d.coa_quality_test_parameter], ["Pass", "Fail", "Pass"])
			self.assertEqual(d.failed_parameters, "label")

	def test_a_word_that_is_no_grade_is_refused(self):
		for doctype in BOTH:
			for word in ("Retenido", "accepted", "2"):
				with self.subTest(doctype=doctype, word=word):
					refusal, _d = judged(doctype, [grade_row("seal", word)])
					self.assertEqual(
						refusal, f"Row seal: {word} is not a grade. Choose one of: Accepted, Held, Rejected."
					)

	def test_a_title_row_marked_as_grade_row_stays_a_title(self):
		for doctype in BOTH:
			_refusal, d = judged(
				doctype, [grade_row("section", "Held", custom_is_title_row=1), row("ph", "5")]
			)
			self.assertEqual([r.status for r in d.coa_quality_test_parameter], ["Title", "Pass"])
			self.assertEqual(rules.held_rows(d), [])


# TASKS-425 item G.1: the specification of the certificates below marks "seal" and "label" as grade rows; at Review
# and at the final approval each certificate row's mark must be the specification's (`test_grade_mark_check_425`).
SPEC = [
	frappe._dict(specification="ph", custom_is_grade_row=0),
	frappe._dict(specification="seal", custom_is_grade_row=1),
	frappe._dict(specification="label", custom_is_grade_row=1),
	frappe._dict(specification="pallet", custom_is_grade_row=1),
]
# Review of TASKS-425 item G.1: every grade row of the specification must be on the certificate, so a certificate
# with fewer rows gets the specification that has just those (ph and seal; ph, seal and label).
SPEC_TWO, SPEC_THREE = SPEC[:2], SPEC[:3]


class TestAHeldRow(unittest.TestCase):
	def test_the_overall_result_and_the_percentages_with_a_held_row(self):
		"""Nothing failed and a row is Held: Partial / Under Review. The Held row counts as tested, not as passed."""
		for doctype in BOTH:
			_refusal, d = judged(
				doctype, [grade_row("a", "Accepted"), grade_row("b", "Accepted"), grade_row("c", "Held")]
			)
			self.assertEqual((d.overall_result, d.compliance_status), ("Partial", "Under Review"))
			self.assertAlmostEqual(d.pass_percentage, 200 / 3)
			self.assertEqual((d.tested_percentage, d.failed_parameters), (100, ""))
			_refusal, only = judged(doctype, [grade_row("c", "Held")])
			self.assertEqual(
				(only.overall_result, only.pass_percentage, only.tested_percentage), ("Partial", 0, 100)
			)

	def test_a_failing_row_beside_a_held_row_is_fail(self):
		for doctype in BOTH:
			_refusal, d = judged(doctype, [grade_row("a", "Rejected"), grade_row("c", "Held")])
			self.assertEqual(
				(d.overall_result, d.compliance_status, d.failed_parameters), ("Fail", "Non-Compliant", "a")
			)

	def test_the_final_approval_is_refused_with_the_rows_named_and_the_lot_is_not_written(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				rows = [
					row("ph", "5"),
					grade_row("seal", "Held"),
					grade_row("label", "Accepted"),
					grade_row("pallet", "Held"),
				]
				before = in_review(doctype, coa_quality_test_parameter=rows)
				d = as_sent(doctype, before, state="Approved")
				refusal = run(d, user=APPROVER, spec_rows=SPEC)
				self.assertEqual(
					refusal,
					f"{doctype} COA-1 cannot be approved: {HELD_REFUSAL}seal, pallet. A row that is Held is neither "
					"accepted nor rejected, so the lot stays Pending. Grade them Accepted or Rejected, then approve.",
				)
				# a Held row without a parameter is named by its place. TASKS-425 item G.1: such a row no longer
				# reaches the approval (a grade row that the specification does not have is refused at Review and
				# here, before this message), so the naming is read from the rule itself.
				nameless = grade_row(None, "Held")
				nameless.idx = 4
				with site():
					self.assertEqual(
						rules.held_rows(frappe._dict(coa_quality_test_parameter=[rows[1], nameless])),
						["seal", "row 4"],
					)
				# nothing was decided for the lot, and nobody is recorded as approver
				self.assertIsNone(getattr(d, "_lot_move", None))
				self.assertEqual((d.approved_by, d.approval_date), (None, None))

	def test_it_is_refused_also_when_another_row_fails(self):
		for doctype in BOTH:
			before = in_review(
				doctype, coa_quality_test_parameter=[row("ph", "50"), grade_row("seal", "Held")]
			)
			self.assertIn(
				HELD_REFUSAL + "seal",
				run(as_sent(doctype, before, state="Approved"), user=APPROVER, spec_rows=SPEC_TWO) or "",
			)

	def test_without_the_held_row_the_same_certificate_is_approved_and_releases_its_lot(self):
		for doctype in BOTH:
			for grades, result in ((("Accepted", "Accepted"), "Pass"), (("Accepted", "Rejected"), "Fail")):
				with self.subTest(doctype=doctype, grades=grades):
					rows = [row("ph", "5"), grade_row("seal", grades[0]), grade_row("label", grades[1])]
					before = in_review(doctype, coa_quality_test_parameter=rows)
					d = as_sent(doctype, before, state="Approved")
					self.assertIsNone(run(d, user=APPROVER, spec_rows=SPEC_THREE))
					self.assertEqual((d.overall_result, d._lot_move), (result, ("approved", "LOT-1")))

	def test_review_and_approve_quality_stay_allowed(self):
		"""Draft -> Validated (Review) and Validated -> Pending Supervisor (Approve (Quality)) with a Held row."""
		for doctype in BOTH:
			for state, to in (("Draft", "Validated"), ("Validated", "Pending Supervisor")):
				with self.subTest(doctype=doctype, to=to):
					before = in_review(
						doctype, coa_quality_test_parameter=[row("ph", "5"), grade_row("seal", "Held")]
					)
					before[rules.STATE_FIELD[doctype]] = state
					d = as_sent(doctype, before, state=to)
					self.assertIsNone(run(d, user=FILLER, spec_rows=SPEC_TWO))
					self.assertEqual(d.coa_quality_test_parameter[1].status, "Held")

	def test_a_change_of_the_grade_makes_its_changer_the_filler(self):
		for doctype in BOTH:
			before = stored(doctype, "Draft", [grade_row("seal", "Held")], filled_by="first")
			d = cert(doctype, rows=[grade_row("seal", "Accepted")], before=before)
			self.assertIsNone(save(d, user="second"))
			self.assertEqual(d.filled_by, "second")


class TestNumericAndGradeRowsTogether(unittest.TestCase):
	def test_a_mixed_certificate(self):
		for doctype in BOTH:
			rows = [
				row("section", "", spec="Specification"),
				row("ph", "5"),
				row("ash", "50"),
				row("colour", ""),
				grade_row("seal", "Accepted"),
				grade_row("label", "Held"),
				grade_row("pallet", None),
			]
			_refusal, d = judged(doctype, rows)
			self.assertEqual(
				[r.status for r in d.coa_quality_test_parameter][:3]
				+ [r.status for r in d.coa_quality_test_parameter][4:],
				["Title", "Pass", "Fail", "Pass", "Held", "Pending"],
			)
			self.assertEqual((d.overall_result, d.failed_parameters), ("Fail", "ash"))
			self.assertAlmostEqual(d.pass_percentage, 200 / 6)
			self.assertAlmostEqual(d.tested_percentage, 400 / 6)
			self.assertEqual(rules.held_rows(d), ["label"])

	def test_a_row_that_is_not_marked_is_judged_as_before_whatever_its_grade_field_holds(self):
		for doctype in BOTH:
			plain = row("ph", "5")
			plain.update(is_grade=0, grade="Held")
			_refusal, d = judged(doctype, [plain, row("ash", "6")])
			self.assertEqual(
				(d.overall_result, [r.status for r in d.coa_quality_test_parameter]),
				("Pass", ["Pass", "Pass"]),
			)
			self.assertEqual(rules.held_rows(d), [])

	def test_at_submit_a_grade_row_needs_its_grade_and_nothing_else(self):
		for doctype in BOTH:
			for grade, refused in ((None, True), ("", True), ("Accepted", False), ("Rejected", False)):
				with self.subTest(doctype=doctype, grade=grade):
					d = cert(
						doctype,
						rows=[grade_row("seal", grade, numeric=1, min_value=5, max_value=1)],
						docstatus=1,
					)
					with site():
						if refused:
							with self.assertRaises(frappe.ValidationError) as e:
								d.validate_test_parameters()
							self.assertIn("Row 1: a grade is required for parameter 'seal'", str(e.exception))
						else:
							d.validate_test_parameters()
			draft = cert(doctype, rows=[grade_row("seal", None)])
			with site():
				draft.validate_test_parameters()

	def test_the_summary_counts_held_rows(self):
		for doctype in BOTH:
			_refusal, d = judged(
				doctype, [row("ph", "5"), grade_row("seal", "Held"), grade_row("label", None)]
			)
			summary = d.get_test_summary()
			self.assertEqual(
				(summary["total"], summary["passed"], summary["failed"], summary["pending"], summary["held"]),
				(3, 1, 0, 1, 1),
			)


def spec_row(place, **kw):
	values = dict(
		idx=place, specification=f"CHECK-{place}", custom_is_grade_row=1, numeric=0, min_value=0, max_value=0
	)
	values.update(formula_based_criteria=0, acceptance_formula=None, custom_is_title_row=0)
	values.update(kw)
	return frappe._dict(values)


class TestAGradeRowOfTheSpecification(unittest.TestCase):
	def check(self, rows):
		with site():
			try:
				rules.refuse_limits_on_grade_rows(frappe._dict(item_quality_inspection_parameter=rows))
			except frappe.ValidationError as e:
				return str(e)
		return None

	def test_a_grade_row_without_limits_passes_and_other_rows_are_not_judged(self):
		limits = spec_row(
			2, custom_is_grade_row=0, numeric=1, min_value=2, max_value=2, acceptance_formula="result > 1"
		)
		self.assertIsNone(self.check([spec_row(1), limits, spec_row(3, min_value=None, max_value="")]))
		self.assertIsNone(self.check([]))

	def test_a_grade_row_with_limits_a_formula_or_a_title_mark_is_refused_by_name(self):
		for values, why in (
			({"numeric": 1}, "it is marked Numeric"),
			({"min_value": 2}, "it has a minimum or a maximum"),
			({"max_value": 2}, "it has a minimum or a maximum"),
			({"formula_based_criteria": 1}, "it has a formula"),
			({"acceptance_formula": "result == 2"}, "it has a formula"),
			({"custom_is_title_row": 1}, "it is a title row"),
		):
			with self.subTest(values=values):
				self.assertEqual(
					self.check([spec_row(1), spec_row(2, **values)]),
					f"Row 2 (CHECK-2) is a grade row, and {why}. A grade row is judged by its grade only "
					"(Accepted / Held / Rejected): remove these from the row, or unmark it.",
				)

	def test_it_is_registered_on_the_specification(self):
		self.assertIn(
			"amb_w_tds.certificate_rules.refuse_limits_on_grade_rows",
			hooks.doc_events["TDS Product Specification"]["validate"],
		)


class TestWhatIsShipped(unittest.TestCase):
	def fields(self):
		doctype = _json(
			"amb_w_tds", "doctype", "coa_quality_test_parameter", "coa_quality_test_parameter.json"
		)
		self.assertEqual(doctype["field_order"], [f["fieldname"] for f in doctype["fields"]])
		return {f["fieldname"]: f for f in doctype["fields"]}

	def test_the_certificate_row_has_the_dropdown_with_the_three_stored_words(self):
		fields = self.fields()
		grade = fields[rules.GRADE_FIELD]
		self.assertEqual((grade["fieldtype"], grade["options"].split("\n")), ("Select", ["", *rules.GRADES]))
		self.assertEqual(grade["depends_on"], "eval:doc.is_grade && !doc.custom_is_title_row")
		mark = fields[rules.GRADE_ROW_FIELD]
		self.assertEqual((mark["fieldtype"], mark["read_only"], mark["default"]), ("Check", 1, "0"))
		self.assertEqual(fields["result"]["depends_on"], "eval:!doc.custom_is_title_row && !doc.is_grade")

	def test_the_row_status_has_held_and_every_status_the_rules_write(self):
		options = self.fields()["status"]["options"].split("\n")
		self.assertEqual(options, ["Pending", "Pass", "Fail", "Held", "N/A", "Title"])
		for status in (rules.ROW_PENDING, *rules.GRADE_TO_ROW_STATUS.values()):
			self.assertIn(status, options)

	def test_the_stored_words_are_not_the_spanish_ones_and_each_has_its_translation(self):
		self.assertEqual(rules.GRADES, ("Accepted", "Held", "Rejected"))
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf8", newline="") as f:
			shipped = {line[0]: line[1] for line in csv.reader(f) if line}
		self.assertEqual({word: shipped.get(word) for word in rules.GRADES}, SPANISH)
		self.assertEqual(set(SPANISH.values()) & set(rules.GRADES), set())

	def test_the_specification_row_has_the_mark_as_a_shipped_custom_field(self):
		name = f"Item Quality Inspection Parameter-{rules.SPECIFICATION_GRADE_ROW_FIELD}"
		shipped = [c for c in _json("fixtures", "custom_field.json") if c["name"] == name]
		self.assertEqual(len(shipped), 1)
		field = shipped[0]
		self.assertEqual(
			(field["dt"], field["fieldname"], field["fieldtype"], field["default"], field["options"]),
			("Item Quality Inspection Parameter", "custom_is_grade_row", "Check", "0", None),
		)
		self.assertIn(name, hooks._AMB_W_TDS_CF_EXCEPTIONS)

	def test_both_forms_copy_the_mark_when_the_parameters_are_loaded(self):
		for folder in ("coa_amb", "coa_amb2"):
			with open(
				os.path.join(PKG, "amb_w_tds", "doctype", folder, f"{folder}.js"), encoding="utf8"
			) as f:
				self.assertIn("row.is_grade = spec.custom_is_grade_row ? 1 : 0;", f.read(), folder)

	def test_the_parent_doctypes_are_not_changed(self):
		"""The overall result keeps its five words: a Held certificate shows Partial."""
		for folder in ("coa_amb", "coa_amb2"):
			fields = {
				f["fieldname"]: f for f in _json("amb_w_tds", "doctype", folder, f"{folder}.json")["fields"]
			}
			self.assertEqual(
				fields["overall_result"]["options"].split("\n"),
				["Pending", "Pass", "Fail", "Partial", "No Tests"],
			)


class TestACopyKeepsTheGradeMark(unittest.TestCase):
	"""Review finding 3: `duplicate_coa` of both controllers builds each copied row from a list of fields. Without
	the mark, the copy's grade rows would be plain rows: no dropdown, no Held rule."""

	def copied_row(self, module, **row_values):
		source_row = frappe._dict(
			dict(
				parameter_name="Seal",
				specification="intact",
				test_method=None,
				result="x",
				numeric=0,
				min_value=None,
				max_value=None,
				uom=None,
				status="Held",
				custom_uom=None,
				custom_method=None,
				custom_reconstituted_to_05_total_solids_solution=0,
				custom_is_title_row=0,
				formula_based_criteria=0,
				acceptance_formula=None,
				parameter_group=None,
				value=None,
				is_grade=1,
				grade="Held",
			),
			**row_values,
		)
		source = mock.MagicMock()
		source.coa_quality_test_parameter = [source_row]
		source.as_dict.return_value = {}
		new = mock.MagicMock()
		appended = []
		new.append.side_effect = lambda table, values: appended.append((table, values))
		f = mock.MagicMock()
		f.get_doc.return_value = source
		f.new_doc.return_value = new
		f.copy_doc.return_value = new
		with (
			mock.patch.object(module, "frappe", f),
			mock.patch.object(module, "_", lambda text, *a, **k: text),
			# TASKS-446 item B.4: the source is read through the release previews' quiet read
			mock.patch("amb_w_tds.api.release_preview._certificate", return_value=source),
		):
			module.duplicate_coa("SRC")
		(row,) = [values for table, values in appended if table == "coa_quality_test_parameter"]
		return row

	def test_the_copied_row_is_still_a_grade_row_and_starts_ungraded(self):
		from amb_w_tds.amb_w_tds.doctype.coa_amb import coa_amb
		from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2

		for module in (coa_amb, coa_amb2):
			with self.subTest(module=module.__name__):
				row = self.copied_row(module)
				self.assertEqual(row.get("is_grade"), 1)
				self.assertNotIn("grade", row)  # the copy is not graded
				plain = self.copied_row(module, is_grade=0, grade=None)
				self.assertFalse(plain.get("is_grade"))


if __name__ == "__main__":
	unittest.main()
