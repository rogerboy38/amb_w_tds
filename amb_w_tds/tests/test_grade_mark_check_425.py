"""TASKS-425 item G.1 (decision 448), DB-free: the grade mark of a certificate row is checked by the server.

At Review (the save that takes a certificate into Validated) and at the final approval, on both certificates:
- a Numeric row marked as a grade row is refused, with the rows named;
- each row's grade mark must equal the mark of the same row in the certificate's specification. The same row: the
  certificate row's `parameter_name` is the specification row's `specification` (its parameter); a name that
  stands more than once is matched in its order; title rows are no tests;
- (review of the item) every grade row of the specification must be on the certificate, marked: a grade row
  renamed, left without a name, deleted or turned into a title row is refused with the row named. A row of the
  specification that is NOT a grade row may be omitted, as before.
Other saves are not judged. Also: the one server path that would build certificate rows from a specification (the
block of `sync_from_tds` that does not run today) copies the mark."""

import csv
import inspect
import os
import re
import types
import unittest
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds.amb_w_tds.doctype.coa_amb import coa_amb as amb
from amb_w_tds.amb_w_tds.doctype.coa_amb2 import coa_amb2 as amb2
from amb_w_tds.tests.test_certificate_rules_b1 import row
from amb_w_tds.tests.test_grade_rows_422 import grade_row
from amb_w_tds.tests.test_identity_share_freeze_387 import as_sent, run
from amb_w_tds.tests.test_quality_chain_390 import in_review

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOTH = ("COA AMB", "COA AMB2")
FILLER, APPROVER = "first.a", "third.c"
REVIEW = ("Draft", "Validated", FILLER)
APPROVAL = ("Pending Supervisor", "Approved", APPROVER)
BOTH_MOMENTS = (REVIEW, APPROVAL)


def spec(parameter, grade=0, **kw):
	return frappe._dict(specification=parameter, custom_is_grade_row=grade, **kw)


SPEC = [spec("ph"), spec("seal", 1), spec("label", 1)]


def move(doctype, rows, moment, spec_rows=SPEC, **stored_values):
	"""One workflow step of a stored certificate with `rows`, against a specification with `spec_rows`.
	-> the refusal, or None."""
	state, to, user = moment
	before = in_review(doctype, coa_quality_test_parameter=rows, **stored_values)
	before[rules.STATE_FIELD[doctype]] = state
	return run(as_sent(doctype, before, state=to), user=user, spec_rows=spec_rows)


def as_loaded():
	"""The certificate's rows as the form loads them from SPEC, filled."""
	return [row("ph", "5"), grade_row("seal", "Accepted"), grade_row("label", "Accepted")]


class TestTheMarkMustBeTheSpecifications(unittest.TestCase):
	def test_rows_as_the_form_loaded_them_pass_review_and_the_final_approval(self):
		for doctype in BOTH:
			for moment in BOTH_MOMENTS:
				with self.subTest(doctype=doctype, to=moment[1]):
					self.assertIsNone(move(doctype, as_loaded(), moment))

	def test_a_row_marked_here_and_not_in_the_specification_is_refused_by_name(self):
		for doctype in BOTH:
			for moment in BOTH_MOMENTS:
				with self.subTest(doctype=doctype, to=moment[1]):
					rows = [
						grade_row("ph", "Accepted"),
						grade_row("seal", "Accepted"),
						grade_row("label", "Accepted"),
					]
					self.assertEqual(
						move(doctype, rows, moment),
						f"{doctype} COA-1: the grade mark of these rows is not the one of specification TDS-1: "
						"ph (a grade row here, not in the specification). Nothing was saved. Load the parameters "
						"from the specification again, or correct the specification.",
					)

	def test_a_grade_row_of_the_specification_unmarked_here_is_refused_by_name(self):
		"""Unmarked, the row would be judged by a typed result instead of its grade."""
		for doctype in BOTH:
			for moment in BOTH_MOMENTS:
				with self.subTest(doctype=doctype, to=moment[1]):
					rows = [row("ph", "5"), row("seal", "5"), row("label", "5")]
					refusal = move(doctype, rows, moment) or ""
					self.assertIn(
						"seal (a grade row in the specification, not here); "
						"label (a grade row in the specification, not here)",
						refusal,
					)
					self.assertNotIn("ph (", refusal)

	def test_every_differing_row_is_named_in_the_tables_order(self):
		rows = [grade_row("ph", "Accepted"), row("seal", "5"), grade_row("label", "Accepted")]
		refusal = move("COA AMB2", rows, REVIEW) or ""
		self.assertIn(
			"ph (a grade row here, not in the specification); seal (a grade row in the specification, not here)."
			" Nothing was saved",
			refusal,
		)

	def test_the_specification_read_is_the_certificates(self):
		asked = []
		real = rules.specification_rows

		def reading(specification):
			asked.append(specification)
			return real(specification)

		with mock.patch.object(rules, "specification_rows", reading):
			self.assertIsNone(move("COA AMB2", as_loaded(), REVIEW))
		self.assertEqual(asked, ["TDS-1"])
		source = inspect.getsource(rules.specification_rows)
		for part in (
			'"parent": specification',
			'"parenttype": SPECIFICATION_DOCTYPE',
			'"parentfield": SPECIFICATION_ROWS',
		):
			self.assertIn(part, source)
		self.assertEqual(rules.SPECIFICATION_ROW_DOCTYPE, "Item Quality Inspection Parameter")


class TestANumericRowMarkedAsAGradeRow(unittest.TestCase):
	def test_it_is_refused_with_the_rows_named(self):
		for doctype in BOTH:
			for moment in BOTH_MOMENTS:
				with self.subTest(doctype=doctype, to=moment[1]):
					rows = [
						row("ph", "5"),
						grade_row("seal", "Accepted", numeric=1),
						grade_row("label", "Accepted", numeric=1),
					]
					self.assertEqual(
						move(doctype, rows, moment),
						f"{doctype} COA-1: these rows are marked as grade rows and are Numeric: seal, label. A grade "
						"row is judged by its grade only, a Numeric row by its result. Nothing was saved. Load the "
						"parameters from the specification again, or correct these rows.",
					)

	def test_also_when_the_specification_marks_the_row_too(self):
		"""A specification stored before its own rule (no Numeric grade row) may still carry such a row."""
		rows = [row("ph", "5"), grade_row("seal", "Accepted", numeric=1), grade_row("label", "Accepted")]
		marked = [spec("ph"), spec("seal", 1, numeric=1), spec("label", 1)]
		self.assertIn("are Numeric: seal.", move("COA AMB2", rows, REVIEW, spec_rows=marked) or "")

	def test_a_numeric_row_that_is_no_grade_row_and_a_numeric_title_row_are_not_touched(self):
		numeric = row("ph", "5")
		numeric.numeric = 1
		title = grade_row("section", None, custom_is_title_row=1, numeric=1)
		rows = [title, numeric, grade_row("seal", "Accepted"), grade_row("label", "Accepted")]
		for moment in BOTH_MOMENTS:
			self.assertIsNone(move("COA AMB2", rows, moment))


class TestHowRowsAreMatched(unittest.TestCase):
	def test_by_the_parameter_not_by_the_place(self):
		shuffled = [grade_row("label", "Accepted"), row("ph", "5"), grade_row("seal", "Accepted")]
		self.assertIsNone(move("COA AMB2", shuffled, REVIEW))

	def test_the_certificate_rows_specification_text_is_not_the_key(self):
		"""A certificate row's `specification` holds the acceptance text; it may equal another parameter's name."""
		rows = [row("ph", "5", spec="seal"), grade_row("seal", "Accepted"), grade_row("label", "Accepted")]
		self.assertIsNone(move("COA AMB2", rows, REVIEW))

	def test_a_name_that_stands_twice_is_matched_in_its_order(self):
		twice = [spec("seal", 1), spec("seal", 0), spec("ph")]
		self.assertIsNone(
			move("COA AMB2", [grade_row("seal", "Accepted"), row("seal", "5"), row("ph", "5")], REVIEW, twice)
		)
		refusal = move(
			"COA AMB2", [row("seal", "5"), grade_row("seal", "Accepted"), row("ph", "5")], REVIEW, twice
		)
		self.assertIn("seal (a grade row in the specification, not here)", refusal or "")
		self.assertIn("seal (a grade row here, not in the specification)", refusal)
		# a third row of that name: the specification has no such row
		rows = [
			grade_row("seal", "Accepted"),
			row("seal", "5"),
			grade_row("seal", "Accepted"),
			row("ph", "5"),
		]
		self.assertIn(
			"seal (a grade row here; the specification has no such row)",
			move("COA AMB2", rows, REVIEW, twice),
		)

	def test_title_rows_are_not_counted_on_either_side(self):
		titled = [spec("Section", 0, custom_is_title_row=1), spec("seal", 1), spec("ph")]
		rows = [row(None, "", spec="Section", title=1), grade_row("seal", "Accepted"), row("ph", "5")]
		self.assertIsNone(move("COA AMB2", rows, REVIEW, titled))
		# a title row of the specification named like a parameter gives that parameter no mark
		titled = [spec("seal", 1, custom_is_title_row=1), spec("seal", 0), spec("ph")]
		self.assertIsNone(move("COA AMB2", [row("seal", "5"), row("ph", "5")], REVIEW, titled))

	def test_a_marked_row_the_specification_does_not_have_is_refused_and_an_unmarked_one_is_not_judged(self):
		rows = [*as_loaded(), row("typed by hand", "5")]
		self.assertIsNone(move("COA AMB2", rows, REVIEW))
		rows = [*as_loaded(), grade_row("typed by hand", "Accepted")]
		self.assertIn(
			"typed by hand (a grade row here; the specification has no such row)",
			move("COA AMB2", rows, REVIEW),
		)
		nameless = grade_row(None, "Accepted")
		nameless.idx = 4
		self.assertIn(
			"row 4 (a grade row here; the specification has no such row)",
			move("COA AMB2", [*as_loaded(), nameless], REVIEW),
		)

	def test_a_numeric_row_of_the_specification_the_certificate_does_not_carry_is_not_judged(self):
		"""Certificates may omit a row of the specification that is not a grade row."""
		for doctype in BOTH:
			for moment in BOTH_MOMENTS:
				with self.subTest(doctype=doctype, to=moment[1]):
					rows = [grade_row("seal", "Accepted"), grade_row("label", "Accepted")]
					self.assertIsNone(move(doctype, rows, moment))

	def test_spaces_around_a_name_do_not_matter(self):
		spaced = [spec(" seal ", 1), spec("ph")]
		self.assertIsNone(move("COA AMB2", [grade_row("seal  ", "Accepted"), row("ph", "5")], REVIEW, spaced))

	def test_a_certificate_without_a_specification(self):
		"""No specification, no mark to equal: a marked row is refused at Review, unmarked rows pass it."""
		refusal = move("COA AMB2", [grade_row("seal", "Accepted")], REVIEW, spec_rows=[], linked_tds=None)
		self.assertIn("is not the one of specification (none linked): seal", refusal or "")
		self.assertIsNone(move("COA AMB2", [row("ph", "5")], REVIEW, spec_rows=[], linked_tds=None))


MISSING = "a grade row of the specification is not on the certificate: "


class TestEveryGradeRowOfTheSpecificationIsOnTheCertificate(unittest.TestCase):
	"""Review of item G.1: the check could be sidestepped by taking the row out of its reach. Unmarked rows with
	no row of their name in the specification were not judged, and rows of the specification the certificate
	did not carry were not judged either."""

	def refusal(self, rows, moment=REVIEW, doctype="COA AMB2", spec_rows=SPEC):
		return move(doctype, rows, moment, spec_rows) or ""

	def test_a_deleted_grade_row_is_refused_naming_it(self):
		for doctype in BOTH:
			for moment in BOTH_MOMENTS:
				with self.subTest(doctype=doctype, to=moment[1]):
					rows = [row("ph", "5"), grade_row("seal", "Accepted")]
					self.assertEqual(
						move(doctype, rows, moment),
						f"{doctype} COA-1: the grade mark of these rows is not the one of specification TDS-1: "
						f"{MISSING}label. Nothing was saved. Load the parameters from the specification again, "
						"or correct the specification.",
					)

	def test_a_renamed_grade_row_is_refused_naming_it(self):
		# renamed and unmarked: it would be judged by a typed result, and its name is in no specification
		rows = [row("ph", "5"), grade_row("seal", "Accepted"), row("label b", "5")]
		for moment in BOTH_MOMENTS:
			refusal = self.refusal(rows, moment)
			self.assertIn(MISSING + "label.", refusal)
			self.assertNotIn("label b", refusal)
		# renamed and still marked: both are told
		rows = [row("ph", "5"), grade_row("seal", "Accepted"), grade_row("label b", "Accepted")]
		self.assertIn(
			f"label b (a grade row here; the specification has no such row); {MISSING}label.",
			self.refusal(rows),
		)

	def test_a_grade_row_left_without_a_name_is_refused_naming_it(self):
		for emptied in (row(None, "5"), row("  ", "5"), grade_row(None, "Accepted")):
			emptied.idx = 3
			with self.subTest(marked=rules.is_grade_row(emptied)):
				refusal = self.refusal([row("ph", "5"), grade_row("seal", "Accepted"), emptied])
				self.assertIn(MISSING + "label.", refusal)

	def test_a_grade_row_turned_into_a_title_row_is_refused_naming_it(self):
		for title in (
			grade_row("label", "Accepted", custom_is_title_row=1),
			row("label", "", title=1),
			grade_row("label", "Accepted", value="Specification"),
		):
			with self.subTest(title=dict(title)):
				self.assertTrue(rules._is_header_row(title))
				for moment in BOTH_MOMENTS:
					refusal = self.refusal([row("ph", "5"), grade_row("seal", "Accepted"), title], moment)
					self.assertIn(MISSING + "label.", refusal)

	def test_every_missing_one_is_named_in_the_specifications_order(self):
		self.assertIn(MISSING + "seal, label.", self.refusal([row("ph", "5")]))
		self.assertIn(MISSING + "seal, label.", self.refusal([]))

	def test_a_name_that_stands_twice_as_a_grade_row_must_stand_twice_marked(self):
		twice = [spec("seal", 1), spec("ph"), spec("seal", 1)]
		both = [grade_row("seal", "Accepted"), row("ph", "5"), grade_row("seal", "Accepted")]
		self.assertEqual(self.refusal(both, spec_rows=twice), "")
		self.assertIn(MISSING + "seal.", self.refusal(both[:2], spec_rows=twice))
		self.assertIn(MISSING + "seal, seal.", self.refusal([row("ph", "5")], spec_rows=twice))
		# an unmarked row of that name does not stand for the grade row: only marked rows are counted
		mixed = [spec("seal", 0), spec("seal", 1)]
		self.assertIn(MISSING + "seal.", self.refusal([row("seal", "5")], spec_rows=mixed))
		self.assertEqual(self.refusal([row("seal", "5"), grade_row("seal", "Held")], spec_rows=mixed), "")

	def test_a_row_that_is_there_unmarked_is_told_once_not_also_as_missing(self):
		refusal = self.refusal([row("ph", "5"), row("seal", "5"), grade_row("label", "Accepted")])
		self.assertIn("seal (a grade row in the specification, not here). Nothing was saved", refusal)
		self.assertNotIn(MISSING, refusal)

	def test_a_title_row_or_a_nameless_row_of_the_specification_asks_for_nothing(self):
		titled = [spec("Section", 1, custom_is_title_row=1), spec("", 1), spec("seal", 1), spec("ph")]
		self.assertEqual(self.refusal([grade_row("seal", "Accepted")], spec_rows=titled), "")

	def test_other_saves_are_not_judged(self):
		"""A Draft with a grade row missing can be saved while it is corrected."""
		for state, to in (("Draft", "Draft"), ("Validated", "Pending Supervisor")):
			self.assertIsNone(move("COA AMB2", [row("ph", "5")], (state, to, FILLER)))


class TestWhenItIsJudged(unittest.TestCase):
	WRONG = staticmethod(
		lambda: [grade_row("ph", "Accepted", numeric=1), row("seal", "5"), row("label", "5")]
	)

	def test_only_at_review_and_at_the_final_approval(self):
		for doctype in BOTH:
			for state, to, user in (
				("Draft", "Draft", FILLER),
				("Validated", "Validated", FILLER),
				("Validated", "Pending Supervisor", FILLER),  # Approve (Quality)
				("Pending Supervisor", "Pending Supervisor", FILLER),
				("Pending Supervisor", "Draft", FILLER),  # Return for correction
			):
				with self.subTest(doctype=doctype, state=state, to=to):
					self.assertIsNone(move(doctype, self.WRONG(), (state, to, user)))
			for moment in BOTH_MOMENTS:
				with self.subTest(doctype=doctype, to=moment[1]):
					self.assertIn("are Numeric: ph", move(doctype, self.WRONG(), moment) or "")

	def test_the_definition_of_the_two_moments(self):
		from amb_w_tds.tests.test_release_at_approved_b3 import cert

		for doctype in BOTH:
			self.assertTrue(rules.enters_review_or_approval(cert(doctype, "Validated", "Draft")))
			self.assertTrue(rules.enters_review_or_approval(cert(doctype, "Approved", "Pending Supervisor")))
			self.assertFalse(rules.enters_review_or_approval(cert(doctype, "Validated", "Validated")))
			self.assertFalse(
				rules.enters_review_or_approval(cert(doctype, "Pending Supervisor", "Validated"))
			)
			self.assertFalse(rules.enters_review_or_approval(cert(doctype, "Draft", "Approved")))
			self.assertFalse(rules.enters_review_or_approval(cert(doctype, "Approved", "Approved")))

	def test_it_comes_before_the_approvals_own_refusals(self):
		"""A wrong mark is told first: with it, the Held rule and the result would be judged on the wrong rows."""
		rows = [row("ph", "5"), row("seal", "5"), grade_row("label", "Held")]
		refusal = move("COA AMB2", rows, APPROVAL) or ""
		self.assertIn("seal (a grade row in the specification, not here)", refusal)
		self.assertNotIn("cannot be approved", refusal)

	def test_no_role_is_exempt(self):
		source = inspect.getsource(rules.refuse_grade_marks_that_differ) + inspect.getsource(
			rules.grade_mark_differences
		)
		for word in ("session", "get_roles", "Administrator", "flags"):
			self.assertNotIn(word, source, word)


class TestServerPathsThatBuildRowsFromASpecification(unittest.TestCase):
	def build(self, module, cls):
		"""`sync_from_tds` with a specification object that HAS the attribute the block reads (`specifications`;
		no specification of this app has it today, so the block does not run on a site)."""
		tds = types.SimpleNamespace(
			product_item="ITEM-1",
			item_name="Invented product",
			item_code="ITEM-1",
			specifications=[
				frappe._dict(parameter="ph", specification="1 - 10", custom_is_grade_row=0),
				frappe._dict(parameter="seal", specification="", custom_is_grade_row=1),
				frappe._dict(parameter="label", specification=""),
			],
			get=lambda field: None,
		)
		built = []
		d = object.__new__(cls)
		d.__dict__.update(linked_tds="TDS-1", meta=types.SimpleNamespace(has_field=lambda f: False))
		d.append = lambda table, values: built.append((table, values))
		with (
			mock.patch.object(module.frappe, "get_doc", lambda doctype, name: tds),
			mock.patch.object(module.frappe, "msgprint", mock.Mock()),
			mock.patch.object(module, "_", lambda s: s),
		):
			d.sync_from_tds()
		return built

	def test_the_block_of_sync_from_tds_copies_the_mark_on_both_certificates(self):
		for module, cls in ((amb, amb.COAAMB), (amb2, amb2.COAAMB2)):
			with self.subTest(cls=cls.__name__):
				built = self.build(module, cls)
				self.assertEqual([table for table, _v in built], [rules.RESULT_TABLE] * 3)
				self.assertEqual(
					[(v["parameter_name"], v["is_grade"]) for _t, v in built],
					[("ph", 0), ("seal", 1), ("label", 0)],
				)

	def test_it_is_the_only_server_code_that_appends_rows_from_a_specification(self):
		"""Every `append` to the result table in this app's code, outside tests: the two `sync_from_tds` blocks
		(from a specification), the two `duplicate_coa` (from a certificate; the mark is kept there since
		TASKS-422) and a legacy import script (from old readings; its certificates name no specification).
		Another one would have to copy the mark too."""
		found = []
		for folder, _dirs, files in os.walk(PKG):
			if os.sep + "tests" in folder or "__pycache__" in folder:
				continue
			for name in files:
				if not name.endswith(".py") or name.startswith("test_"):
					continue
				with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as f:
					text = f.read()
				count = len(re.findall(r"append\(\s*['\"]coa_quality_test_parameter['\"]", text))
				if count:
					found.append((os.path.relpath(os.path.join(folder, name), PKG), count))
		self.assertEqual(
			sorted(found),
			[
				(os.path.join("amb_w_tds", "doctype", "coa_amb", "coa_amb.py"), 2),
				(os.path.join("amb_w_tds", "doctype", "coa_amb2", "coa_amb2.py"), 2),
				# a legacy import script: its rows come from old readings, not from a specification (no mark)
				("migrate_coa_data.py", 2),
			],
		)
		with open(os.path.join(PKG, "migrate_coa_data.py"), encoding="utf-8", errors="replace") as f:
			legacy = f.read()
		self.assertNotIn("item_quality_inspection_parameter", legacy)
		self.assertNotIn("linked_tds", legacy)
		for module in (amb, amb2):
			self.assertIn("'is_grade': param.get('is_grade')", inspect.getsource(module.duplicate_coa))


class TestSpanishByTranslation(unittest.TestCase):
	def test_every_text_of_the_rule_has_its_spanish(self):
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf8", newline="") as f:
			spanish = {r[0]: r[1] for r in csv.reader(f) if r}
		source = "".join(
			inspect.getsource(fn)
			for fn in (rules.refuse_grade_marks_that_differ, rules.grade_mark_differences, rules._row_label)
		)
		texts = re.findall(r'_\(\s*"((?:[^"\\]|\\.)*)"\s*\)', source)
		self.assertGreaterEqual(len(texts), 8)
		for text in texts:
			self.assertTrue(spanish.get(text), text)
			self.assertEqual(
				sorted(re.findall(r"\{\d\}", text)), sorted(re.findall(r"\{\d\}", spanish[text]))
			)


if __name__ == "__main__":
	unittest.main()
