"""TASKS-428 item F.2 (decisions 474, 476 and 532), DB-free: the Receipt certificate.

A COA AMB2 whose specification is of type Receipt names ONE Container (level 3), carries the checks as grade rows,
follows the workflow and filler rules, is approved only with result Pass or Fail, and writes NO lot status: the lot
app is never called for it, it is never "in force" for a lot (`standing_certificates`), it has no Raven post, and the
previews and the withdrawal texts speak of the Container's receipt state. That state (`receipt_states`,
`receipt_line`) is derived at read time from the Receipt certificates that stand."""

import inspect
import re
import types
import unittest
from contextlib import ExitStack, contextmanager
from unittest import mock

import frappe

from amb_w_tds import certificate_posts, receipt
from amb_w_tds import certificate_rules as rules
from amb_w_tds.amb_w_tds.api import batch_picker
from amb_w_tds.api import certificate as api
from amb_w_tds.api import release_preview

RECEIPT_SPEC, ANALYSIS_SPEC = "SPEC-R", "SPEC-A"
APPROVED_PATH = "amb_w_spc.sfc_manufacturing.lot_quality.certificate_approved"
WITHDRAWN_PATH = "amb_w_spc.sfc_manufacturing.lot_quality.certificate_withdrawn"


def _throw(msg, *a, **k):
	raise frappe.ValidationError(msg)


class Doc(frappe._dict):
	"""A certificate as the rules read it: fields, `is_new`, the stored document."""

	def is_new(self):
		return self.get("_stored") is None

	def get_doc_before_save(self):
		return self.get("_stored")


def grade_row(name, grade="Accepted"):
	return frappe._dict(
		name=name,
		parameter_name=name,
		specification="",
		value=None,
		result="",
		min_value=None,
		max_value=None,
		custom_is_title_row=0,
		numeric=0,
		formula_based_criteria=0,
		acceptance_formula=None,
		is_grade=1,
		grade=grade,
		status=None,
	)


def certificate(
	doctype="COA AMB2",
	state="Draft",
	stored_state="Draft",
	spec=RECEIPT_SPEC,
	stored_spec=None,
	lot="CONT-1",
	stored_lot=None,
	new=False,
	result="Pass",
	rows=None,
	filled_by="filler.a",
):
	field = rules.STATE_FIELD[doctype]
	d = Doc(
		doctype=doctype,
		name="COA-R1",
		docstatus=0,
		linked_tds=spec,
		batch_reference=lot,
		product_item="0303",
		overall_result=result,
		coa_quality_test_parameter=rows
		if rows is not None
		else [grade_row("Raised colour"), grade_row("Pests")],
		filled_by=filled_by,
		fillers=[],
		approved_by=None,
		approval_date=None,
	)
	d[field] = state
	d.add_comment = mock.Mock()
	if not new:
		stored = Doc(d)
		stored.update(
			linked_tds=stored_spec if stored_spec is not None else spec,
			batch_reference=stored_lot if stored_lot is not None else lot,
		)
		stored[field] = stored_state
		stored._stored = None
		d._stored = stored
	return d


@contextmanager
def site(
	levels=None,
	types_of=None,
	has_type_field=True,
	has_level_field=True,
	batches=("B-CONT",),
	standing=(),
	sql_rows=(),
	specifications=(),
	user="approver.b",
	installed=("frappe", "amb_w_tds", "amb_w_spc"),
):
	"""The stand-in site. `levels`: lot record -> level; `types_of`: specification -> stored type (default: SPEC-R is
	Receipt, SPEC-A Analysis); `standing`: certificate rows the standing read finds (each with doctype, state,
	docstatus); `sql_rows`: what the one query of `receipt_states` returns; `specifications`: submitted
	specifications (name, product_item, type) for `make_certificate_for_lot`."""
	levels = {"CONT-1": "3", "LOT-1": "1", "SUB-1": "2", "BELOW-1": "4"} if levels is None else levels
	types_of = {RECEIPT_SPEC: "Receipt", ANALYSIS_SPEC: "Analysis"} if types_of is None else types_of
	reads = []
	spc = {APPROVED_PATH: mock.Mock(name="approved"), WITHDRAWN_PATH: mock.Mock(name="withdrawn")}

	def has_field(dt, f):
		if dt == rules.SPECIFICATION_DOCTYPE:
			return has_type_field and f == rules.SPECIFICATION_TYPE_FIELD
		if dt == rules.LOT_DOCTYPE:
			return has_level_field if f == rules.LOT_LEVEL_FIELD else f == rules.LOT_PARENT_FIELD
		return dt == "Batch"

	def get_all(doctype, filters=None, fields=None, pluck=None, order_by=None, **kw):
		reads.append((doctype, filters))
		if doctype == rules.SPECIFICATION_DOCTYPE and "name" in (filters or {}):
			asked = {rules.folded(n) for n in filters["name"][1]}
			return [
				frappe._dict(name=n, custom_specification_type=t)
				for n, t in types_of.items()
				if rules.folded(n) in asked
			]
		if doctype == rules.SPECIFICATION_DOCTYPE:
			return [
				frappe._dict(name=n, product_item=item, custom_specification_type=t)
				for n, item, t in specifications
				if item in filters["product_item"][1]
			]
		if doctype == rules.LOT_DOCTYPE:
			return []
		if doctype == "Batch":
			return list(batches)
		if doctype in rules.STATE_FIELD:
			field = rules.STATE_FIELD[doctype]
			return [
				frappe._dict(c)
				for c in standing
				if c["doctype"] == doctype
				and c["state"] == filters[field]
				and c["docstatus"] == filters["docstatus"]
				and c["name"] != (filters.get("name") or [None, None])[1]
			]
		return []

	def get_value(doctype, name=None, fields=None, *a, **k):
		if doctype == rules.LOT_DOCTYPE and fields == rules.LOT_LEVEL_FIELD:
			return levels.get(name)
		if doctype == rules.LOT_DOCTYPE and isinstance(fields, list) and fields[0] == rules.LOT_ITEM_FIELD:
			return frappe._dict(item_to_manufacture="0303")
		return None

	def get_attr(path):
		if path not in spc:
			raise AttributeError(path)
		return spc[path]

	sql = mock.Mock(side_effect=lambda query, values=None, as_dict=False: [frappe._dict(r) for r in sql_rows])
	fake = types.SimpleNamespace(
		session=frappe._dict(user=user),
		throw=_throw,
		msgprint=mock.Mock(),
		get_meta=lambda dt: types.SimpleNamespace(has_field=lambda f: has_field(dt, f)),
		get_all=get_all,
		get_attr=get_attr,
		get_installed_apps=lambda: list(installed),
		has_permission=mock.Mock(return_value=True),
		new_doc=None,
		utils=types.SimpleNamespace(escape_html=lambda s: s),
		db=types.SimpleNamespace(exists=lambda *a, **k: False, get_value=get_value, sql=sql),
		reads=reads,
		spc=spc,
		sql=sql,
	)
	with ExitStack() as stack:
		for module in (rules, receipt):
			stack.enter_context(mock.patch.object(module, "frappe", fake))
			stack.enter_context(mock.patch.object(module, "_", lambda s: s))
		stack.enter_context(mock.patch.object(frappe, "throw", _throw))
		yield fake


def refused(function, *args):
	try:
		function(*args)
	except frappe.ValidationError as e:
		return str(e)
	return None


# ---------------------------------------------------------------------------------------------------------------
# (a) the level by the specification's type
# ---------------------------------------------------------------------------------------------------------------
class TestTheLevelByType(unittest.TestCase):
	def test_a_receipt_certificate_names_a_container_and_nothing_else(self):
		with site():
			self.assertIsNone(refused(rules.refuse_lot_level, certificate(new=True, lot="CONT-1")))
			for lot, level in (("LOT-1", "1"), ("SUB-1", "2"), ("BELOW-1", "4")):
				text = refused(rules.refuse_lot_level, certificate(new=True, lot=lot))
				self.assertIn(f"Lot record {lot} is a level {level} record. A Receipt certificate", text)
				self.assertIn("choose the Container", text)

	def test_an_empty_level_is_level_1_and_refused_for_a_receipt(self):
		with site(levels={"CONT-1": ""}):
			self.assertIn("is a level 1 record", refused(rules.refuse_lot_level, certificate(new=True)))

	def test_an_analysis_certificate_keeps_the_lot_and_the_sub_lot_and_is_refused_on_a_container(self):
		with site():
			for lot in ("LOT-1", "SUB-1"):
				self.assertIsNone(
					refused(rules.refuse_lot_level, certificate(new=True, spec=ANALYSIS_SPEC, lot=lot))
				)
			text = refused(rules.refuse_lot_level, certificate(new=True, spec=ANALYSIS_SPEC, lot="CONT-1"))
			self.assertEqual(text, rules.lot_level_refusal("CONT-1", "3"))

	def test_a_receipt_specification_on_a_coa_amb_is_refused(self):
		with site():
			for lot in ("CONT-1", None):
				text = refused(rules.refuse_lot_level, certificate("COA AMB", new=True, lot=lot))
				self.assertIn("specification SPEC-R is of type Receipt", text)
				self.assertIn("is always a COA AMB2", text)

	def test_judged_when_the_specification_changes_with_the_same_lot(self):
		with site():
			# an Analysis certificate on a sub-lot whose specification becomes a Receipt one
			d = certificate(spec=RECEIPT_SPEC, stored_spec=ANALYSIS_SPEC, lot="SUB-1")
			self.assertIn("is a level 2 record", refused(rules.refuse_lot_level, d))
			# ... and the other way round, on a Container
			d = certificate(spec=ANALYSIS_SPEC, stored_spec=RECEIPT_SPEC, lot="CONT-1")
			self.assertEqual(refused(rules.refuse_lot_level, d), rules.lot_level_refusal("CONT-1", "3"))

	def test_not_judged_when_neither_changes_and_judged_again_at_the_final_approval(self):
		with site() as fake:
			d = certificate(spec=ANALYSIS_SPEC, lot="CONT-1")  # stored before the rule
			self.assertIsNone(refused(rules.refuse_lot_level, d))
			self.assertEqual(fake.reads, [])
			d = certificate(
				spec=ANALYSIS_SPEC, lot="CONT-1", state="Approved", stored_state="Pending Supervisor"
			)
			self.assertEqual(refused(rules.refuse_lot_level, d), rules.lot_level_refusal("CONT-1", "3"))
			d = certificate(
				spec=RECEIPT_SPEC, lot="SUB-1", state="Approved", stored_state="Pending Supervisor"
			)
			self.assertIn("is a level 2 record", refused(rules.refuse_lot_level, d))

	def test_a_receipt_certificate_without_a_container_is_saved_and_its_approval_refused(self):
		with site():
			self.assertIsNone(refused(rules.refuse_lot_level, certificate(new=True, lot=None)))
			d = certificate(lot=None, state="Approved", stored_state="Pending Supervisor")
			self.assertIn(
				"it is a Receipt certificate and names no Container", refused(rules.refuse_lot_level, d)
			)

	def test_without_the_level_field_a_receipt_certificate_is_refused_and_an_analysis_one_is_not_judged(self):
		with site(has_level_field=False):
			self.assertIn(
				"the lot records of this site have no level",
				refused(rules.refuse_lot_level, certificate(new=True)),
			)
			self.assertIsNone(refused(rules.refuse_lot_level, certificate(new=True, spec=ANALYSIS_SPEC)))

	def test_without_the_type_field_every_certificate_is_an_analysis_one(self):
		with site(has_type_field=False):
			self.assertEqual(
				refused(rules.refuse_lot_level, certificate(new=True, lot="CONT-1")),
				rules.lot_level_refusal("CONT-1", "3"),
			)
			self.assertIsNone(refused(rules.refuse_lot_level, certificate("COA AMB", new=True, lot="LOT-1")))

	def test_the_receipt_certificate_is_a_coa_amb2_whatever_allow_sales_says(self):
		"""Point 4: `refuse_wrong_type` skips a Receipt certificate; an Analysis one is judged as before."""
		with site(), mock.patch.object(api, "certificate_type_for_item", lambda item: "COA AMB"):
			self.assertIsNone(refused(rules.refuse_wrong_type, certificate(new=True)))
			self.assertIn(
				"Product 0303 takes a COA AMB, not a COA AMB2",
				refused(rules.refuse_wrong_type, certificate(new=True, spec=ANALYSIS_SPEC)),
			)

	def test_apply_runs_the_level_rule(self):
		self.assertIn("refuse_lot_level(doc)", inspect.getsource(rules.apply))


# ---------------------------------------------------------------------------------------------------------------
# approval: Pass or Fail only; grade rows only
# ---------------------------------------------------------------------------------------------------------------
def approving(**kw):
	return certificate(state="Approved", stored_state="Pending Supervisor", **kw)


class TestTheApproval(unittest.TestCase):
	def test_pass_and_fail_are_approved(self):
		for result in ("Pass", "Fail"):
			with site():
				self.assertIsNone(refused(rules.refuse_unless_approvable, approving(result=result)))

	def test_partial_is_refused_for_a_receipt_certificate_and_not_for_an_analysis_one(self):
		with site():
			text = refused(rules.refuse_unless_approvable, approving(result="Partial"))
			self.assertIn(
				"COA AMB2 COA-R1 cannot be approved: it is a Receipt certificate and its result is Partial",
				text,
			)
			self.assertIn("only with result Pass", text)
			self.assertIsNone(
				refused(
					rules.refuse_unless_approvable,
					approving(result="Partial", spec=ANALYSIS_SPEC, lot="LOT-1"),
				)
			)

	def test_held_is_refused_first_as_for_every_certificate(self):
		with site():
			d = approving(result="Partial", rows=[grade_row("Pests", "Held")])
			self.assertIn("these rows are graded Held: Pests", refused(rules.refuse_unless_approvable, d))
			self.assertIsNone(rules.receipt_result_reason(d))

	def test_the_two_person_rule_and_the_stock_batch_still_hold(self):
		with site(user="filler.a"):
			self.assertIn(
				"another person must approve it", refused(rules.refuse_unless_approvable, approving())
			)
		with site(batches=()):
			self.assertIn(
				"no stock Batch is linked to lot record CONT-1",
				refused(rules.refuse_unless_approvable, approving()),
			)

	def test_the_preview_says_the_partial_refusal(self):
		with site():
			text = rules.approval_refused_for(certificate(result="Partial", state="Pending Supervisor"))
			self.assertIn("it is a Receipt certificate and its result is Partial", text)
			self.assertIsNone(
				rules.approval_refused_for(certificate(result="Pass", state="Pending Supervisor"))
			)

	def test_a_row_that_is_not_a_grade_row_is_refused_at_review_and_approval(self):
		numeric = grade_row("Moisture")
		numeric.update(is_grade=0, numeric=1, result="5")
		rows = [grade_row("Pests"), numeric]
		with site():
			for d in (
				approving(rows=rows),
				certificate(rows=rows, state="Validated", stored_state="Draft"),
			):
				text = refused(rules.refuse_receipt_rows, d)
				self.assertIn("is a Receipt certificate, and these rows are not grade rows: Moisture", text)
			# a Draft save is not judged; an Analysis certificate is not judged
			self.assertIsNone(refused(rules.refuse_receipt_rows, certificate(rows=rows)))
			self.assertIsNone(refused(rules.refuse_receipt_rows, approving(rows=rows, spec=ANALYSIS_SPEC)))
		self.assertIn("refuse_receipt_rows(doc)", inspect.getsource(rules.apply))


# ---------------------------------------------------------------------------------------------------------------
# (b) no lot write, never in force, no post
# ---------------------------------------------------------------------------------------------------------------
class TestNoLotWrite(unittest.TestCase):
	def test_the_approval_does_not_call_the_lot_app(self):
		for result in ("Pass", "Fail"):
			with site() as fake:
				d = approving(result=result)
				d._lot_move = ("approved", "CONT-1")
				rules.write_lot(d)
			fake.spc[APPROVED_PATH].assert_not_called()
			fake.spc[WITHDRAWN_PATH].assert_not_called()

	def test_without_the_lot_app_it_is_still_approved(self):
		with site(installed=("frappe", "amb_w_tds")):
			d = approving()
			d._lot_move = ("approved", "CONT-1")
			rules.write_lot(d)

	def test_instrument_an_analysis_certificate_still_calls_it(self):
		with site() as fake:
			d = approving(spec=ANALYSIS_SPEC, lot="LOT-1")
			d._lot_move = ("approved", "LOT-1")
			rules.write_lot(d)
		fake.spc[APPROVED_PATH].assert_called_once()

	def test_the_withdrawal_needs_its_reason_keeps_it_and_does_not_call_the_lot_app(self):
		d = certificate(state="Draft", stored_state="Approved")
		d._lot_move = ("withdrawn", "CONT-1")
		with site() as fake:
			self.assertIn("this action needs a reason", refused(rules.write_lot, d))
		d._lot_move = ("withdrawn", "CONT-1")
		with site() as fake, rules.withdrawal_reason_given("COA AMB2", "COA-R1", "a dent was missed"):
			rules.write_lot(d)
		fake.spc[WITHDRAWN_PATH].assert_not_called()
		(comment,) = d.add_comment.call_args_list
		self.assertEqual(comment.args[0], "Info")
		self.assertIn(
			"the receipt decision of this Receipt certificate on Container CONT-1 was taken back",
			comment.args[1],
		)
		self.assertIn("Reason: a dent was missed", comment.args[1])

	def test_it_is_never_in_force_for_a_lot(self):
		two = {
			"approved_by": "approver.b",
			"filled_by": "filler.a",
			"approval_date": "2026-12-01",
			"modified": "x",
		}
		standing = [
			dict(
				two,
				doctype="COA AMB2",
				name="COA-R9",
				state="Approved",
				docstatus=0,
				overall_result="Fail",
				linked_tds=RECEIPT_SPEC,
			),
			dict(
				two,
				doctype="COA AMB2",
				name="COA-A9",
				state="Approved",
				docstatus=0,
				overall_result="Pass",
				linked_tds=ANALYSIS_SPEC,
			),
		]
		with site(standing=standing) as fake:
			self.assertEqual(
				rules.standing_certificates("CONT-1", None, None),
				[{"doctype": "COA AMB2", "name": "COA-A9", "result": "Pass"}],
			)
			# one read of the specifications' types for every certificate found
			spec_reads = [r for r in fake.reads if r[0] == rules.SPECIFICATION_DOCTYPE]
			self.assertEqual(
				spec_reads, [(rules.SPECIFICATION_DOCTYPE, {"name": ["in", [RECEIPT_SPEC, ANALYSIS_SPEC]]})]
			)
			self.assertIsNone(rules.standing_certificate("CONT-1", "COA AMB2", "COA-A9"))
		with site(standing=standing, has_type_field=False):
			self.assertEqual(len(rules.standing_certificates("CONT-1", None, None)), 2)

	def test_no_type_read_when_nothing_stands(self):
		with site() as fake:
			self.assertEqual(rules.standing_certificates("CONT-1", "COA AMB2", "COA-R1"), [])
		self.assertNotIn(rules.SPECIFICATION_DOCTYPE, [r[0] for r in fake.reads])

	def test_it_gave_the_lot_record_nothing_and_nothing_is_read_of_it(self):
		with site() as fake:
			# the lot records of this site carry the release fields, so an Analysis certificate's record is read
			fake.get_meta = lambda dt: types.SimpleNamespace(has_field=lambda f: True)
			fake.db.get_value = mock.Mock(side_effect=AssertionError("the lot record is read"))
			self.assertEqual(rules.what_it_gave(certificate(), "CONT-1"), (None, None))
			with self.assertRaises(AssertionError):  # the instrument: an Analysis certificate reads it
				rules.what_it_gave(certificate(spec=ANALYSIS_SPEC), "CONT-1")

	def test_no_post_in_raven(self):
		for d in (approving(), certificate(state="Draft", stored_state="Approved")):
			with site(), mock.patch.object(certificate_posts, "post") as post:
				certificate_posts.on_update(d)
			post.assert_not_called()
		with site(), mock.patch.object(certificate_posts, "post") as post:
			certificate_posts.on_update(approving(spec=ANALYSIS_SPEC, lot="LOT-1"))
		post.assert_called_once()


# ---------------------------------------------------------------------------------------------------------------
# (c) the receipt state, derived at read time
# ---------------------------------------------------------------------------------------------------------------
def receipt_row(
	name,
	container,
	result,
	approval_date="2026-12-01",
	approved_by="approver.b",
	filled_by="filler.a",
	kind="Receipt",
	modified="m",
):
	return dict(
		name=name,
		batch_reference=container,
		overall_result=result,
		approved_by=approved_by,
		filled_by=filled_by,
		approval_date=approval_date,
		modified=modified,
		specification_type=kind,
	)


class TestReceiptStates(unittest.TestCase):
	def test_pass_fail_worst_wins_every_name_answered_in_one_query(self):
		rows = [
			receipt_row("C-1", "CONT-1", "Pass"),
			receipt_row("C-2", "CONT-2", "Pass", "2026-12-01"),
			receipt_row("C-3", "CONT-2", "Fail", "2026-11-30"),
			receipt_row("C-4", "CONT-4", "Pass", "2026-11-01"),
			receipt_row("C-5", "CONT-4", "Pass", "2026-12-02"),
		]
		with site(sql_rows=rows) as fake:
			got = receipt.receipt_states(["CONT-1", "CONT-2", "CONT-3", "CONT-4", "CONT-1"])
		self.assertEqual(
			got,
			{
				"CONT-1": {"state": "receivable", "certificate": "C-1"},
				"CONT-2": {"state": "rejected", "certificate": "C-3"},
				"CONT-3": {"state": "pending", "certificate": None},
				"CONT-4": {"state": "receivable", "certificate": "C-5"},
			},
		)
		self.assertEqual(fake.sql.call_count, 1)
		self.assertEqual(fake.sql.call_args.args[1]["containers"], ("CONT-1", "CONT-2", "CONT-3", "CONT-4"))

	def test_the_query_asks_what_stands(self):
		with site() as fake:
			receipt.receipt_states("CONT-1")
		query, values = fake.sql.call_args.args
		flat = " ".join(query.split())
		for part in (
			"from `tabCOA AMB2` c",
			"inner join `tabTDS Product Specification` s on s.name = c.linked_tds",
			"c.batch_reference in %(containers)s",
			"c.`workflow_state` = %(approved)s",
			"c.docstatus = 0",
			"c.overall_result in %(results)s",
			"s.`custom_specification_type` = %(receipt)s",
		):
			self.assertIn(part, flat)
		self.assertEqual(
			(values["approved"], values["results"], values["receipt"]),
			("Approved", ("Pass", "Fail"), "Receipt"),
		)
		self.assertTrue(fake.sql.call_args.kwargs["as_dict"])

	def test_the_column_the_query_filters_on_is_indexed(self):
		"""Review of TASKS-428, note 11: `receipt_states` filters COA AMB2 on `batch_reference`, a field of the
		DocType JSON, which carries `search_index` (the framework adds the index at migrate)."""
		import json
		import os

		path = os.path.join(
			os.path.dirname(rules.__file__), "amb_w_tds", "doctype", "coa_amb2", "coa_amb2.json"
		)
		with open(path, encoding="utf-8") as f:
			field = {df["fieldname"]: df for df in json.load(f)["fields"]}["batch_reference"]
		self.assertEqual((field["fieldtype"], field.get("search_index")), ("Link", 1))
		with site() as fake:
			receipt.receipt_states("CONT-1")
		self.assertIn("c.batch_reference in %(containers)s", " ".join(fake.sql.call_args.args[0].split()))

	def test_only_a_certificate_approved_by_another_person_and_of_the_exact_type_stands(self):
		for row in (
			receipt_row("C-1", "CONT-1", "Fail", approved_by="filler.a"),
			receipt_row("C-1", "CONT-1", "Fail", approved_by=""),
			receipt_row("C-1", "CONT-1", "Fail", filled_by=None),
			receipt_row("C-1", "CONT-1", "Fail", kind="receipt"),
			receipt_row("C-1", "CONT-1", "Partial"),
		):
			with site(sql_rows=[row]):
				self.assertEqual(receipt.receipt_states(["CONT-1"])["CONT-1"]["state"], "pending", row)

	def test_a_container_name_is_matched_as_the_database_compares_it(self):
		with site(sql_rows=[receipt_row("C-1", "CONT-1", "Pass")]):
			self.assertEqual(receipt.receipt_states(["cont-1"])["cont-1"]["state"], "receivable")

	def test_nothing_asked_or_no_type_field_no_query(self):
		with site(sql_rows=[receipt_row("C-1", "CONT-1", "Fail")]) as fake:
			self.assertEqual(receipt.receipt_states([]), {})
			self.assertEqual(receipt.receipt_states(None), {})
		fake.sql.assert_not_called()
		with site(has_type_field=False, sql_rows=[receipt_row("C-1", "CONT-1", "Fail")]) as fake:
			self.assertEqual(
				receipt.receipt_states(["CONT-1"]), {"CONT-1": {"state": "pending", "certificate": None}}
			)
		fake.sql.assert_not_called()

	def test_a_reject_takes_it_back_by_itself(self):
		"""The state is read, never stored: a certificate that left Approved is not found by the query."""
		with site(sql_rows=[]):
			self.assertEqual(receipt.receipt_states(["CONT-1"])["CONT-1"]["state"], "pending")
		source = inspect.getsource(receipt)
		self.assertNotIn("db.set_value", source)
		self.assertNotIn(".save(", source)

	def test_the_line_for_the_container_form(self):
		with site(sql_rows=[receipt_row("C-1", "CONT-1", "Pass")]) as fake:
			self.assertEqual(
				receipt.receipt_line("CONT-1"),
				{"state": "receivable", "certificate": "C-1", "text": "Receipt: OK (C-1)"},
			)
		fake.has_permission.assert_called_once_with("Batch AMB", "read", "CONT-1", throw=True)
		with site(sql_rows=[receipt_row("C-3", "CONT-1", "Fail")]):
			self.assertEqual(receipt.receipt_line("CONT-1")["text"], "Receipt: rejected (C-3)")
		with site():
			self.assertEqual(receipt.receipt_line("CONT-1")["text"], "Receipt: pending")
			self.assertIn("Name a Container", refused(receipt.receipt_line, ""))
		self.assertIn(receipt.receipt_line, frappe.whitelisted)
		self.assertNotIn(receipt.receipt_states, frappe.whitelisted)

	def test_a_user_who_may_not_read_the_container_gets_nothing(self):
		with site() as fake:
			fake.has_permission.side_effect = frappe.PermissionError("no")
			with self.assertRaises(frappe.PermissionError):
				receipt.receipt_line("CONT-1")
		fake.sql.assert_not_called()


# ---------------------------------------------------------------------------------------------------------------
# the texts and the previews
# ---------------------------------------------------------------------------------------------------------------
class TestTextsAndPreviews(unittest.TestCase):
	def test_the_withdrawal_effect_speaks_of_the_container(self):
		other = receipt_row("C-OTHER", "CONT-1", "Fail")
		mine = receipt_row("COA-R1", "CONT-1", "Pass")
		with site(sql_rows=[mine, other]):
			before = rules.withdrawal_effect(certificate(), "CONT-1")
			done = rules.withdrawal_effect(certificate(), "CONT-1", done=True)
		self.assertIn(
			"it takes back the receipt decision of this Receipt certificate on Container CONT-1", before
		)
		self.assertIn("so no lot record's status changes", before)
		self.assertIn("the Container then reads: Receipt: rejected (C-OTHER)", before)
		self.assertIn("the Container now reads: Receipt: rejected (C-OTHER)", done)
		with site(sql_rows=[mine]):
			self.assertIn("then reads: Receipt: pending", rules.withdrawal_effect(certificate(), "CONT-1"))

	def preview(self, function, d, **kw):
		with (
			site(**kw),
			mock.patch.object(release_preview, "_certificate", lambda doctype, name: d),
			mock.patch.object(release_preview, "_lot_preview") as lot_app,
			mock.patch.object(release_preview, "product_name", lambda doc: "Powder"),
		):
			answer = function("COA AMB2", "COA-R1")
		return answer, lot_app

	def test_the_withdrawal_preview_asks_no_lot_app(self):
		answer, lot_app = self.preview(
			release_preview.withdrawal, certificate(state="Approved", stored_state="Approved")
		)
		lot_app.assert_not_called()
		self.assertEqual((answer["records"], answer["released"], answer["receipt"]), ([], False, True))
		self.assertIn("Container CONT-1", answer["effect"])

	def test_the_approval_preview_says_the_receipt_state(self):
		for result, words in (
			("Pass", "Container CONT-1 becomes receivable"),
			("Fail", "Container CONT-1 becomes rejected"),
		):
			answer, lot_app = self.preview(
				release_preview.approval, certificate(state="Pending Supervisor", result=result)
			)
			lot_app.assert_not_called()
			self.assertIn(words, answer["effect"])
			self.assertIn("sets no quality status", answer["effect"])
			self.assertEqual((answer["becomes"], answer["by_result"], answer["receipt"]), (None, None, True))
		answer, _lot_app = self.preview(
			release_preview.approval,
			certificate(state="Pending Supervisor", result="Pass"),
			sql_rows=[receipt_row("C-OTHER", "CONT-1", "Fail")],
		)
		self.assertIn("Container CONT-1 stays rejected: Receipt certificate C-OTHER", answer["effect"])

	def test_the_approval_preview_refuses_partial_as_the_certificates_refusal(self):
		answer, lot_app = self.preview(
			release_preview.approval, certificate(state="Pending Supervisor", result="Partial")
		)
		lot_app.assert_not_called()
		self.assertEqual(answer["refused_by"], "certificate")
		self.assertIn("its result is Partial", answer["refused"])
		self.assertIsNone(answer["effect"])

	def test_instrument_an_analysis_certificate_asks_the_lot_app(self):
		answer, lot_app = self.preview(
			release_preview.approval, certificate(state="Pending Supervisor", spec=ANALYSIS_SPEC, lot="LOT-1")
		)
		lot_app.assert_called_once()
		self.assertEqual((answer["receipt"], answer["effect"]), (False, None))


# ---------------------------------------------------------------------------------------------------------------
# making it from the Container, and the picker
# ---------------------------------------------------------------------------------------------------------------
class Lot(frappe._dict):
	def __init__(self, **kw):
		super().__init__(name="CONT-1", work_order_ref="WO-1", custom_batch_level="3", **kw)
		self.check_permission = mock.Mock()


class TestMakeItFromTheContainer(unittest.TestCase):
	def make(self, lot, **kw):
		made = types.SimpleNamespace(insert=mock.Mock(), name="NEW-1", doctype=None)

		def new_doc(doctype):
			made.doctype = doctype
			return made

		with site(**kw) as fake:
			fake.new_doc = new_doc
			fake.get_doc = lambda doctype, name: lot
			with mock.patch.object(api, "frappe", fake), mock.patch.object(api, "_", lambda s: s):
				try:
					return api.make_certificate_for_lot("CONT-1"), made, fake
				except frappe.ValidationError as e:
					return str(e), made, fake

	def test_the_newest_receipt_specification_of_the_containers_item(self):
		out, made, fake = self.make(
			Lot(), specifications=[("SPEC-R2", "0303", "Receipt"), ("SPEC-R1", "0303", "Receipt")]
		)
		self.assertEqual(out, {"doctype": "COA AMB2", "name": "NEW-1"})
		self.assertEqual(
			(made.batch_reference, made.work_order, made.product_item, made.linked_tds),
			("CONT-1", "WO-1", "0303", "SPEC-R2"),
		)
		made.insert.assert_called_once_with()
		(read,) = [r for r in fake.reads if r[0] == rules.SPECIFICATION_DOCTYPE]
		self.assertEqual(
			read[1],
			{"product_item": ["in", ["0303"]], "docstatus": 1, "custom_specification_type": "Receipt"},
		)

	def test_without_one_it_is_refused_and_nothing_is_inserted(self):
		for kw in (
			dict(specifications=[]),
			dict(specifications=[("SPEC-X", "0303", "receipt")]),
			dict(has_type_field=False),
		):
			out, made, _fake = self.make(Lot(), **kw)
			self.assertIn(
				"Container CONT-1 is of item 0303, and no submitted specification of type Receipt exists", out
			)
			made.insert.assert_not_called()

	def test_the_reader_is_asked_by_the_api_for_a_level_3_record_only(self):
		source = inspect.getsource(api.make_certificate_for_lot)
		self.assertIn("if level == CONTAINER_LEVEL:", source)
		self.assertLess(
			source.index('lot_doc.check_permission("read")'),
			source.index("receipt.make_receipt_certificate(lot_doc)"),
		)


class TestThePicker(unittest.TestCase):
	def search(self, filters, level_field=True):
		calls = []

		def get_list(doctype, **kw):
			calls.append(kw)
			return []

		meta = types.SimpleNamespace(has_field=lambda f: level_field)
		fake = types.SimpleNamespace(get_list=get_list, get_meta=lambda dt: meta)
		with site(), mock.patch.object(batch_picker, "frappe", fake):
			batch_picker.search_batches("Batch AMB", "", None, 0, 20, filters)
		return calls

	def test_a_receipt_specification_offers_containers_only_whatever_their_status(self):
		for filters in ({"linked_tds": RECEIPT_SPEC}, '{"linked_tds": "SPEC-R"}'):
			(call,) = self.search(filters)
			self.assertEqual(
				call["filters"],
				[
					["Batch AMB", "batch_status", "!=", "Cancelled"],
					["Batch AMB", "custom_batch_level", "in", ["3"]],
				],
			)

	def test_another_specification_or_none_keeps_the_two_sets(self):
		for filters in ({"linked_tds": ANALYSIS_SPEC}, None, {}, "not json", {"linked_tds": ["x"]}):
			calls = self.search(filters)
			self.assertEqual(len(calls), 2, filters)
			for call in calls:
				self.assertIn(["Batch AMB", "custom_batch_level", "in", ["1", "2", ""]], call["filters"])

	def test_without_the_level_field_a_receipt_certificate_is_offered_nothing(self):
		self.assertEqual(self.search({"linked_tds": RECEIPT_SPEC}, level_field=False), [])


class TestLateBoundNames(unittest.TestCase):
	def test_the_interface_signatures(self):
		self.assertEqual(list(inspect.signature(receipt.specification_type).parameters), ["spec_name"])
		self.assertEqual(list(inspect.signature(receipt.receipt_states).parameters), ["container_names"])
		self.assertEqual(list(inspect.signature(receipt.receipt_line).parameters), ["container"])

	def test_the_lot_app_is_never_imported(self):
		source = inspect.getsource(receipt)
		self.assertIsNone(re.search(r"^\s*(from|import)\s+amb_w_spc", source, re.M))


if __name__ == "__main__":
	unittest.main()
