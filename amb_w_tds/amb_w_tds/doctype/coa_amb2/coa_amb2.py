# Copyright (c) 2024, AMB and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import nowdate, flt, get_url, cstr, quoted, cint
import json
import re

from amb_w_tds import certificate_rules
from amb_w_tds.certificate_rules import STATE_FIELD

_LEAD_NUM = re.compile(r'[-+]?\d*\.?\d+')


def _num(v):
    """Extract the leading number from a result/spec value.
    '23.5%'->23.5, '<10 CFU/G'->10, 'NMT 100 CFU/G'->100, 'Pass'/'NEGATIVE'->None.

    Mirrors COA AMB's _num. COA AMB2 previously used flt() here, which never
    returns None and never raises: flt('NEGATIVE'), flt('<10 CFU/G') and even
    flt('23.5%') all collapse to 0.0, and that 0.0 was then compared against the
    numeric bounds — so a qualitative result silently scored as zero.
    """
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = _LEAD_NUM.search(str(v).replace(',', ''))
    return float(m.group()) if m else None


# 13.12.8 (TASKS-282, Hugh's ruling 2026-11-03): a COA AMB2 on a pure-powder lot is the analytical
# INPUT of a formulation, not a verdict — a cell that says "not detected" / "not analysed" /
# "not available" is N/A (no data), never a Fail. Exact, case-insensitive, whitespace-collapsed,
# trailing-dot-stripped matches ONLY. '<10', '<0.021 PPM' keep their number.
# TASKS-282a (Hugh, 2026-11-03): a "below the limit" cell WITHOUT a number ('<LOQ', '< LOQ', '<LOD',
# '<MDL', '<DL', 'BLQ', 'BELOW LOQ', 'BELOW DETECTION LIMIT'…) is N/A too — no number, no verdict — the
# same reading the BOM Formula reader gives it (NO DATA). A '<' followed by a digit is never N/A.
_NA_TOKENS = {
    "ND", "N/D", "N.D", "N D", "NOT DETECTED", "NO DETECTADO", "NO DETECTADA", "NOT DETECTABLE", "NO DETECTABLE",
    "NO DISPONIBLE", "NOT AVAILABLE", "NOT ANALYZED", "NOT ANALYSED", "NO ANALIZADO", "NO ANALIZADA", "NOT TESTED",
    "N/A", "N.A", "NA", "-", "—", "–",
    # below-limit spellings that carry no number (282a); any '<…' without a digit is covered by _is_na's rule
    "BLQ", "BLD", "BDL", "BELOW LOQ", "BELOW LOD", "BELOW DL", "BELOW MDL", "BELOW DETECTION LIMIT",
    "BELOW QUANTIFICATION LIMIT", "BELOW LIMIT OF QUANTIFICATION", "BELOW LIMIT OF DETECTION",
    "MENOR A LOQ", "MENOR A LOD", "MENOR AL LIMITE DE DETECCION", "MENOR AL LIMITE DE CUANTIFICACION",
}
_BELOW_PREFIXES = ("<", "≤", "<=")


def _is_na(result):
    """True when the result cell is one of the N/A tokens (see _NA_TOKENS), or a '<' / '≤' cell that
    carries no digit at all ('<LOQ', '< LOD', '<MDL'); '<10', '< 10', '<0.021 PPM' are numbers, not N/A."""
    if result is None:
        return False
    t = " ".join(str(result).upper().split()).rstrip(".")
    if t in _NA_TOKENS:
        return True
    if t.startswith(_BELOW_PREFIXES) and not any(ch.isdigit() for ch in t):
        return True
    return False


# TASKS-335 D-12: an Approved COA AMB2 is still docstatus 0 (13.12.6), and the workflow's `allow_edit` is a client-side
# hint only. From this state the only legitimate save is a workflow transition (Reject -> Draft), which changes
# `workflow_state`; any other save of an Approved certificate is refused on the server.
# TASKS-384 B1: the same lock, by the same functions, holds for COA AMB. What differs between the two types is the
# name of the state field (`STATE_FIELD`) and one move: for COA AMB the workflow's "Submit for Sales Approval" takes
# an Approved certificate to Certificate Shared, which is a submit, and that move passes.
LOCKED_WORKFLOW_STATES = ("Approved",)
# TASKS-361 decision 115: the lock also reaches the certificate's rows. Its child tables are DocTypes of their own,
# and a row saved, inserted or deleted BY ITSELF never passes through the certificate's `validate` above.
LOCKED_PARENT_DOCTYPES = tuple(STATE_FIELD)
# The state an Approved certificate may be SUBMITTED to by its workflow. COA AMB2 has none: nothing of that type is
# submitted (decision 129).
SUBMIT_FROM_APPROVED = {"COA AMB": "Certificate Shared"}


# TASKS-365 decision 128: the two child DocTypes of the certificate. COA AMB, Batch AMB and SPC Batch Record carry
# them too, so a row can be named in another document's table (VM3 D12-4).
LOCKED_CHILD_DOCTYPES = ("COA Quality Test Parameter", "SPC Batch Parameter")


def _is_approved_certificate(doctype, name):
    """True when `name` is a certificate of type `doctype` (COA AMB2 or COA AMB) that is Approved and not submitted,
    read from the database. `doctype` is compared as the database compares it (review of TASKS-433, second read,
    finding 2: a row stored with "coa amb" or "COA AMB " as its parenttype belongs to COA AMB)."""
    doctype = certificate_rules.certificate_type(doctype)
    if not name or not doctype:
        return False
    field = STATE_FIELD[doctype]
    row = frappe.db.get_value(doctype, name, [field, "docstatus"], as_dict=True)
    return bool(row and cint(row.docstatus) == 0 and row.get(field) in LOCKED_WORKFLOW_STATES)


def _approved_parent(doc):
    """The name of the Approved, not submitted certificate this row belongs to, else None.

    A row is judged twice (TASKS-365, VM3 D12-4): by the parent the caller SENDS, and by the parent the row HAS in
    the database. The second is what stops a row from leaving an Approved certificate with `parent` or `parenttype`
    changed in the same save: the caller chooses what is sent, not what is stored."""
    if _is_approved_certificate(doc.get("parenttype"), doc.get("parent")):
        return doc.get("parent")
    if doc.get("name"):
        stored = frappe.db.get_value(doc.doctype, doc.get("name"), ["parent", "parenttype"], as_dict=True)
        if stored and _is_approved_certificate(stored.parenttype, stored.parent):
            return stored.parent
    return None


def refuse_row_of_approved(doc, method=None):
    """doc_events hook on the child DocTypes of the certificates (`before_validate`, which runs for a save and an
    insert even under `ignore_validate`, and `on_trash`): a row of an Approved certificate cannot be changed, added or
    removed on its own. A save of the certificate itself does not come here: Frappe writes the rows of a parent
    without running their events, so the workflow's Reject (Approved -> Draft) and the Approve that reaches Approved
    are untouched."""
    parent = _approved_parent(doc)
    if parent:
        what = _("removed") if method == "on_trash" else (_("added") if doc.is_new() else _("changed"))
        frappe.throw(
            _("COA {0} is Approved: a result row cannot be {1}. A Quality Manager must Reject it to Draft first.").format(parent, what),
            title=_("Approved certificate"),
        )


def refuse_taking_rows_of_approved(doc, method=None):
    """`before_validate` of every DocType that carries one of the two child tables (COA AMB2 by its controller; COA
    AMB, Batch AMB and SPC Batch Record by doc_events): a document saved with, in its own table, the NAME of a row
    that belongs to an Approved certificate would take that row away, because Frappe writes a parent's rows by name
    and runs no row event (TASKS-365, VM3 D12-4 a). Refused. Nothing else of those documents is judged: one query per
    such table, and only for rows that carry a name."""
    for df in doc.meta.get_table_fields():
        if df.options not in LOCKED_CHILD_DOCTYPES:
            continue
        names = [row.get("name") for row in (doc.get(df.fieldname) or []) if row.get("name")]
        if not names:
            continue
        stored = frappe.get_all(
            df.options,
            filters={"name": ["in", names], "parenttype": ["in", list(LOCKED_PARENT_DOCTYPES)]},
            fields=["name", "parent", "parenttype"],
        )
        for row in stored:
            if certificate_rules.certificate_type(row.parenttype) == doc.doctype and certificate_rules.folded(
                row.parent
            ) == certificate_rules.folded(doc.name):
                continue  # the certificate's own rows (as the database compares them): its own lock judges that save
            if _is_approved_certificate(row.parenttype, row.parent):
                frappe.throw(
                    _("Row {0} belongs to COA {1}, which is Approved: it cannot be moved to {2} {3}. A Quality Manager must Reject that certificate to Draft first.").format(
                        row.name, row.parent, _(doc.doctype), doc.name or ""
                    ),
                    title=_("Approved certificate"),
                )


class ApprovedLock:
    """The Approved lock of a certificate, shared by COA AMB2 and COA AMB (TASKS-384 B1). The controller that mixes
    it in calls `refuse_edit_of_approved` in `before_validate` and in `validate`."""

    def refuse_edit_of_approved(self):
        """A certificate that was Approved and is still Approved may not be saved again (TASKS-335 D-12).
        A transition changes the state, so Reject (Approved -> Draft) and the Approve that reaches Approved pass."""
        if self.is_new():
            return
        field = STATE_FIELD[self.doctype]
        before = self.get_doc_before_save()
        if not before or cint(before.get("docstatus")) != 0 or before.get(field) not in LOCKED_WORKFLOW_STATES:
            return
        state = self.get(field)
        if cint(self.docstatus) != 0:
            if cint(self.docstatus) == 1 and state == SUBMIT_FROM_APPROVED.get(self.doctype):
                # TASKS-384 B1: the workflow's own move out of Approved by a submit (COA AMB: Certificate Shared).
                return
            # TASKS-365 decision 128 (VM3 D12-6): during a submit the document is already at docstatus 1, and the
            # lock used to return here. Since 13.12.6 no path of the workflow submits a COA AMB2: Approved, at
            # docstatus 0, is its end. So an Approved COA AMB2 is not submitted at all, changed or unchanged, with
            # or without a signature in the call. An Approved COA AMB is submitted by its workflow's move only.
            frappe.throw(
                _("COA {0} is Approved: it cannot be submitted. Quality's approval is the end of this workflow; a Quality Manager can Reject it to Draft.").format(self.name)
                if self.doctype not in SUBMIT_FROM_APPROVED
                else _("COA {0} is Approved: it can be submitted only by its workflow, to {1}; a Quality Manager can Reject it to Draft.").format(
                    self.name, SUBMIT_FROM_APPROVED[self.doctype]
                ),
                title=_("Approved certificate"),
            )
        if state == before.get(field):
            frappe.throw(
                _("COA {0} is {1}: its results cannot be changed. A Quality Manager must Reject it to Draft first.").format(
                    self.name, state
                ),
                title=_("Approved certificate"),
            )

    def before_rename(self, old, new, merge=False):
        """An Approved certificate keeps its number (TASKS-365, VM3 D12-5): no rename, by API or by the form's title,
        and nothing is merged into it. Refused for the Approved one only; `allow_rename` stays on for the type, so a
        Draft is renamed as before."""
        if _is_approved_certificate(self.doctype, old):
            frappe.throw(
                _("COA {0} is Approved: it cannot be renamed. A Quality Manager must Reject it to Draft first.").format(old),
                title=_("Approved certificate"),
            )
        if merge and _is_approved_certificate(self.doctype, new):
            frappe.throw(
                _("COA {0} is Approved: another certificate cannot be merged into it.").format(new),
                title=_("Approved certificate"),
            )

    def on_trash(self):
        """An Approved certificate cannot be deleted (TASKS-361 decision 115, VM3 D12-3): same rule as the edit lock.
        Reject it to Draft first; a Draft can be deleted by whoever holds the right."""
        state = self.get(STATE_FIELD[self.doctype])
        if self.docstatus == 0 and state in LOCKED_WORKFLOW_STATES:
            frappe.throw(
                _("COA {0} is {1}: it cannot be deleted. A Quality Manager must Reject it to Draft first.").format(
                    self.name, state
                ),
                title=_("Approved certificate"),
            )

    def before_cancel(self):
        """TASKS-433 item C.8 (decision 498): a cancel runs no `before_validate`, and the framework writes the child
        rows a cancel carries. The filler rows a caller sent with it are replaced by the stored ones
        (`certificate_rules.keep_stored_fillers`). COA AMB has its own `before_cancel`, which does the same."""
        certificate_rules.keep_stored_fillers(self)

    def before_update_after_submit(self):
        """TASKS-433 item C.8 (decision 498): a save of a submitted certificate runs no `before_validate` either. The
        framework then refuses a table whose NUMBER of rows changed and a row whose fields differ from the stored row
        OF THAT NAME, but not a row of another certificate named in this one's table with that row's own values,
        which the write would move here, off the certificate it belongs to. The filler rows are replaced by this
        certificate's stored ones before that check, so no such row is ever written."""
        certificate_rules.keep_stored_fillers(self)

    def before_discard(self):
        """Review of TASKS-425 item D: the framework's Discard sets docstatus 2 by `db_set` and runs no validate and
        no cancel hook; this is the one event it runs before the write. TASKS-438 item E.5 (decision 528): a
        certificate is discarded only when its STORED state is Draft; any other stored state, or none, is refused
        with one sentence (`certificate_rules.refuse_discard`, judged on the state read from the database, not on
        what the caller sent)."""
        certificate_rules.refuse_discard(self)


class COAAMB2(ApprovedLock, Document):
    """
    COA AMB2 - Certificate of Analysis with enhanced validation and workflow
    """
    def _is_submit_flow(self):
        """Check if we're in submit flow vs normal edit"""
        return getattr(self, '_action', None) == 'submit'

    def refuse_submit(self):
        """No COA AMB2 is submitted, in any workflow state (TASKS-366, decision 129; Hugh's ruling of 2026-11-03:
        Quality approval is the end). Refused for every role and every way that takes a certificate from docstatus 0
        to 1: `frappe.client.submit`, the form's Submit, a save or an insert that carries docstatus 1, a bulk submit.
        A certificate that is ALREADY submitted is not touched: its update after submit and its cancel are as before."""
        if cint(self.docstatus) != 1:
            return
        before = None if self.is_new() else self.get_doc_before_save()
        if getattr(self, "_action", None) == "submit" or self.is_new() or (before and cint(before.get("docstatus")) == 0):
            frappe.throw(
                _("COA {0} cannot be submitted: a certificate ends at Quality approval (state Approved); nothing of this type is submitted.").format(self.name or ""),
                title=_("Certificate not submitted"),
            )

    def before_validate(self):
        """Runs for a save and for a submit, also under `ignore_validate` (TASKS-365)."""
        self.refuse_submit()
        self.refuse_edit_of_approved()
        refuse_taking_rows_of_approved(self)
        # TASKS-387: no draft saved into a submitted state; no lot, product or specification changed in Pending
        # Supervisor.
        certificate_rules.before_validate(self)

    def validate(self):
        """Comprehensive validation logic - SKIPS heavy checks for draft"""
        self.refuse_submit()
        self.refuse_edit_of_approved()
        
        # CRITICAL: For draft documents being edited, skip heavy validation to prevent timeout
        # Only run full validation on submit
        if self.docstatus == 0 and not self._is_submit_flow():
            # Lightweight validation for draft editing (saves in <1 second)
            self.validate_linked_tds()
            self.validate_batch_reference()
            self.check_mandatory_tds_link()
            # 13.12.12 (TASKS-291): the totals are refreshed on EVERY save of the parent. A single-cell edit is a
            # save of the parent, and this early return used to skip the evaluation, so the percentages, the
            # overall result, `failed_parameters` and the rows' status stayed as the last "Validate All Tests" left
            # them. The evaluation is arithmetic over the rows (no query), unlike the checks skipped above.
            self.evaluate_overall_result()
            # TASKS-384 B1: who filled, "may this be approved", approver and date; after the result is derived.
            certificate_rules.apply(self)
            return
        
        # FULL VALIDATION (only on submit)
        # Core validation sequence
        self.validate_linked_tds()
        self.validate_batch_reference()
        
        # Enhanced test parameter validation
        self.validate_test_parameters()
        self.evaluate_overall_result()
        certificate_rules.apply(self)
        
        # Additional validations
        self.check_mandatory_tds_link()
        self.validate_signature_on_submit()
        
        # Formula evaluation for parameters
        self.evaluate_formula_parameters()

    def before_insert(self):
        """Before insert — sync from TDS.

        Task #46 v3 (2026-05-27): the previous gate `not self.coa_quality_test_parameter`
        let sync_from_tds() be skipped whenever the form-script JS had already pre-populated
        the basic-param table on linked_tds change. That skip meant the preservative branch
        inside sync_from_tds() never ran, so `preservative_system` / `coa_preservatives` stayed
        empty on every COA created through the UI (basic params worked because JS handled them;
        preservatives broke because only this Python path handled them).

        Fix: always run sync_from_tds() when linked_tds is set. The basic-param block inside
        it is dead anyway (`hasattr(tds, 'specifications')` resolves but `tds.specifications`
        is None — the real field is `tds.item_quality_inspection_parameter`), so removing
        the gate doesn't double-add basic rows. The item-details and preservative blocks
        are idempotent (`self.set('coa_preservatives', [])` clears before re-append).
        """
        if self.linked_tds:
            self.sync_from_tds()
        self.set_default_naming_series()

    def before_save(self):
        """Before save hook"""
        self.set_coa_number()
        self.set_approval_info()
        #self.calculate_child_table_status()
        # to be reviewed freezed on save COA AMB2 document

    def on_update(self):
        """TASKS-384 B3: the lot is released when the certificate becomes Approved, and the release is taken back
        when an Approved certificate is rejected to Draft. Decided in `validate`, written here, after the
        certificate's own write and in the same transaction, by amb_w_spc (the only writer of the lot's status)."""
        certificate_rules.write_lot(self)

    def on_submit(self):
        """On submit actions. No new COA AMB2 reaches this (decision 129); the batch step that stood here was a
        guarded no-op and is removed (TASKS-384 B3).

        TASKS-391 (decision 341), as for COA AMB: `create_quality_audit` and `update_product_quality_status` are no
        longer called here. This changes nothing that runs: `refuse_submit` (in `before_validate` and `validate`,
        which the framework runs before `on_submit` in every submit) refuses every move from docstatus 0 to 1, and
        `on_submit` runs only on that move. The methods stay below; they return with decision 299's task (the Lot
        Release Record and the Item's last-certificate fields)."""
        self.validate_submission_prerequisites()
        self.generate_coa_pdf()
        self.notify_quality_team()

    def on_cancel(self):
        """On cancel actions (only a certificate submitted before 13.12.15 can be cancelled). The lot is not
        touched: such a certificate never released one (TASKS-384 B3)."""
        self.revert_product_quality_status()
        frappe.msgprint(_("COA has been cancelled."), alert=True)

    def on_update_after_submit(self):
        """Actions after amending a submitted document"""
        if self.amended_from:
            self.add_comment('Info', f'Amended from {self.amended_from}')

    # ==================== ENHANCED VALIDATION METHODS ====================

    def validate_linked_tds(self):
        """Ensure linked TDS exists and is approved"""
        if self.linked_tds:
            if not frappe.db.exists('TDS Product Specification', self.linked_tds):
                frappe.throw(_("TDS {0} does not exist").format(self.linked_tds))

            tds = frappe.get_doc('TDS Product Specification', self.linked_tds)
            if tds.docstatus != 1:
                frappe.throw(_("TDS {0} is not approved").format(self.linked_tds))
                
            # Additional check for TDS version compatibility
            self.check_tds_version_compatibility(tds)

    def check_tds_version_compatibility(self, tds):
        """Check if TDS version is compatible with COA requirements"""
        if hasattr(tds, 'tds_version') and tds.tds_version:
            # Add version compatibility logic here if needed
            pass

    def validate_batch_reference(self):
        """Validate batch exists and is not closed"""
        if self.batch_reference:
            if not frappe.db.exists('Batch AMB', self.batch_reference):
                frappe.throw(_("Batch {0} does not exist").format(self.batch_reference))
            
            # Check if batch is already closed
            batch = frappe.get_doc('Batch AMB', self.batch_reference)
            if hasattr(batch, 'status') and batch.status == 'Closed':
                frappe.throw(_("Batch {0} is already closed and cannot be used for COA").format(self.batch_reference))

    def validate_test_parameters(self):
        """Comprehensive validation - SKIPS EMPTY ROWS AND TITLE ROWS"""
        if not self.coa_quality_test_parameter and self.docstatus == 1:
            frappe.throw(_("At least one quality test parameter is required for submission"))
    
        for idx, row in enumerate(self.coa_quality_test_parameter, 1):
            # SKIP TITLE ROWS (BUG 117B)
            if self._is_header_row(row):
                continue
            
            # TASKS-422 item E: a grade row has no result, no limits and no formula to check; at submit it must
            # carry its grade, as another row must carry its result
            if certificate_rules.is_grade_row(row):
                if self.docstatus == 1 and not cstr(row.get(certificate_rules.GRADE_FIELD)).strip():
                    param_name = row.parameter_name or row.specification or f"Row {idx}"
                    frappe.throw(_("Row {0}: a grade is required for parameter '{1}'").format(idx, param_name))
                continue

            # SKIP EMPTY ROWS (BUG 117A) - allow partial saves
            if not row.parameter_name and not row.specification and not row.result:
                continue
                
            # Validate numeric fields
            if row.numeric and row.result:
                self.validate_numeric_result(row, idx)
    
            # Validate formula-based criteria
            if row.formula_based_criteria and row.acceptance_formula:
                self.validate_formula_criteria(row, idx)
    
            # Validate min/max consistency. A 0 on either side means 'no bound'
            # (NLT stores max=0, NMT stores min=0), so there is no inconsistency to
            # check unless BOTH are real bounds. Without this, every NLT row —
            # min=10, max=0 — throws "Minimum value (10) cannot be greater than
            # maximum value (0)". Note this gate is NOT behind the `row.numeric`
            # guard that protects validate_numeric_result, so it fires on every row.
            _mn = flt(row.min_value) if row.get('min_value') not in (None, '') else 0
            _mx = flt(row.max_value) if row.get('max_value') not in (None, '') else 0
            if _mn and _mx and _mn > _mx:
                frappe.throw(_(f"Row {idx}: Minimum value ({row.min_value}) cannot be greater than maximum value ({row.max_value})"))
    
            # Validate mandatory fields for submitted documents
            if self.docstatus == 1 and not row.result:
                param_name = row.parameter_name or row.specification or f"Row {idx}"
                frappe.throw(_(f"Row {idx}: Result is required for parameter '{param_name}'"))


    def validate_numeric_result(self, row, idx):
        """Validate numeric results against min/max values"""
        try:
            result = _num(row.result)
            if result is None:
                return

            # A 0 on either side means 'no bound': NLT specs store max=0 and NMT
            # specs store min=0. Only the non-zero side(s) are enforced. Same rule as
            # COA AMB's check_parameter_compliance (task #21, 300ef9a).
            lo = _num(row.min_value) if row.get('min_value') not in (None, '') else None
            hi = _num(row.max_value) if row.get('max_value') not in (None, '') else None
            lo_b = lo if (lo is not None and lo != 0) else None
            hi_b = hi if (hi is not None and hi != 0) else None

            if lo_b is not None and result < lo_b:
                frappe.throw(_(f"Row {idx}: Result {result} is below minimum value {row.min_value} for parameter '{row.parameter_name}'"))

            if hi_b is not None and result > hi_b:
                frappe.throw(_(f"Row {idx}: Result {result} is above maximum value {row.max_value} for parameter '{row.parameter_name}'"))
                
        except ValueError:
            frappe.throw(_(f"Row {idx}: Invalid numeric result format for parameter '{row.parameter_name}'"))

    def validate_formula_criteria(self, row, idx):
        """Validate formula-based criteria with security measures"""
        if not row.result:
            return
            
        allowed_namespaces = {
            'result': flt(row.result) if row.result else 0,
            'min_value': flt(row.min_value) if row.get('min_value') else None,
            'max_value': flt(row.max_value) if row.get('max_value') else None
        }
        
        try:
            # Use Frappe's safe eval for security
            formula_result = frappe.safe_eval(row.acceptance_formula, allowed_namespaces)
            if not formula_result:
                frappe.throw(_(f"Row {idx}: Formula validation failed for parameter '{row.parameter_name}'"))
        except Exception as e:
            frappe.throw(_(f"Row {idx}: Formula error for parameter '{row.parameter_name}': {str(e)}"))

    def check_mandatory_tds_link(self):
        """Ensure TDS is linked for product-based COAs"""
        if not self.linked_tds and self.product_item and self.docstatus == 0:
            frappe.msgprint(_("Linking a TDS Product Specification is recommended for proper specification mapping"), alert=True)

    def validate_signature_on_submit(self):
        """Validate signature before submission"""
        if self.docstatus == 1 and not self.autorizacion:
            frappe.throw(_("Authorization signature is required before submission"))

    def validate_submission_prerequisites(self):
        """Validate all prerequisites before submission"""
        if not self.coa_quality_test_parameter:
            frappe.throw(_("Cannot submit COA without test parameters"))
        
        if not self.overall_result or self.overall_result == 'Pending':
            frappe.throw(_("Cannot submit COA with pending overall result"))

    # ==================== RESULT EVALUATION METHODS ====================

    def _is_header_row(self, param):
        """Header = explicit flag OR the 'Specification' placeholder acceptance
        (untagged TDS section dividers). Never scored as a test."""
        if param.custom_is_title_row:
            return True
        acc = (param.value or param.specification or "")
        return str(acc).strip().lower() == "specification"

    def evaluate_overall_result(self):
        """Enhanced overall test result evaluation with detailed tracking"""
        if not self.coa_quality_test_parameter:
            self.overall_result = 'No Tests'
            self.failed_parameters = ''
            return

        failed_tests = []
        passed_tests = []
        pending_tests = []
        na_tests = []        # 13.12.8: ND / not analysed / not available — no data, scored by nobody
        held_tests = []      # TASKS-422 item E (decision 432): graded Held, neither passed nor failed

        total_tests = 0
        tested_tests = 0

        for param in self.coa_quality_test_parameter:
            if self._is_header_row(param):
                param.status = 'Title'
                continue

            # TASKS-422 item E (decisions 430, 432): a grade row is judged by its grade, never by a result
            # (before the N/A reading of the result, which a grade row does not have)
            if certificate_rules.is_grade_row(param):
                total_tests += 1
                param.status = certificate_rules.grade_status(param)
                if param.status == certificate_rules.ROW_PENDING:
                    pending_tests.append(param.parameter_name)
                else:
                    tested_tests += 1
                    {certificate_rules.ROW_PASS: passed_tests, certificate_rules.ROW_FAIL: failed_tests,
                     certificate_rules.ROW_HELD: held_tests}[param.status].append(param.parameter_name)
                continue

            # 13.12.8 (TASKS-282): an N/A token is neither Pending (nothing entered) nor a result to
            # judge. It leaves `total` so the percentages speak of the rows that were measured.
            if _is_na(param.result):
                param.status = 'N/A'
                na_tests.append(param.parameter_name)
                continue

            total_tests += 1

            if not param.result:
                pending_tests.append(param.parameter_name)
                continue

            tested_tests += 1
            
            # Check parameter compliance
            is_compliant = self.check_parameter_compliance(param)
            
            if is_compliant:
                passed_tests.append(param.parameter_name)
                param.status = 'Pass'
            else:
                failed_tests.append(param.parameter_name)
                param.status = 'Fail'

        # Calculate percentages (over the rows that can be scored: N/A rows are not in `total`)
        if total_tests > 0:
            self.pass_percentage = (len(passed_tests) / total_tests) * 100 if tested_tests > 0 else 0
            self.tested_percentage = (tested_tests / total_tests) * 100
        else:
            self.pass_percentage = 0
            self.tested_percentage = 0
        self._na_tests = na_tests   # read by get_test_summary / validate_all_tests; no column for it

        # 13.12.12 (TASKS-291): written on EVERY evaluation -- the failing names, or '' when nothing fails -- so a
        # re-score with 0 failures no longer keeps the text of an earlier one.
        self.failed_parameters = ', '.join(failed_tests)

        # Determine overall result. N/A rows never decide: a COA is Fail only for a measured
        # number outside its limit (or a qualitative Fail); all-N/A with nothing measured is Pending.
        if failed_tests:
            self.overall_result = 'Fail'
            self.compliance_status = 'Non-Compliant'
        elif held_tests:
            # TASKS-422 item E (decision 432): nothing failed and a row is Held: the certificate is not decided.
            # "Partial" / "Under Review" are the words both certificates already have for that; the final approval
            # is refused while a row is Held (`certificate_rules.refuse_unless_approvable`).
            self.overall_result = 'Partial'
            self.compliance_status = 'Under Review'
        elif pending_tests and not failed_tests and passed_tests:
            self.overall_result = 'Partial'
            self.compliance_status = 'Under Review'
        elif passed_tests and not pending_tests:
            self.overall_result = 'Pass'
            self.compliance_status = 'Compliant'
        else:
            self.overall_result = 'Pending'
            self.compliance_status = 'Pending'

    def check_parameter_compliance(self, param):
        """Pass/Fail for one parameter. Robust to unit-suffixed results
        ('23.5%', '<10 CFU/G') and qualitative specs ('NEGATIVE', descriptive)."""
        if not param.result:
            return False
        try:
            rnum = _num(param.result)

            # Priority 1: explicit numeric bounds. A 0 on either side means
            # 'no bound' (NLT specs store max=0, NMT specs store min=0), so only
            # the non-zero side(s) are enforced. Fixes NLT (e.g. 'NLT 10%', min=10,
            # max=0) wrongly failing a passing result like 12.
            lo = _num(param.min_value) if param.get('min_value') not in (None, '') else None
            hi = _num(param.max_value) if param.get('max_value') not in (None, '') else None
            lo_b = lo if (lo is not None and lo != 0) else None
            hi_b = hi if (hi is not None and hi != 0) else None
            if (lo_b is not None or hi_b is not None) and rnum is not None:
                if lo_b is not None and rnum < lo_b:
                    return False
                if hi_b is not None and rnum > hi_b:
                    return False
                return True

            # Priority 2: parse specification text
            if param.specification:
                return self.parse_specification_compliance(param.specification, param.result, rnum)

            # Priority 3: formula-based criteria
            if param.formula_based_criteria and param.acceptance_formula:
                return bool(frappe.safe_eval(param.acceptance_formula,
                                             {'result': rnum if rnum is not None else 0}))

            return True
        except Exception as e:
            frappe.log_error(f"Error checking compliance for parameter {param.parameter_name}: {str(e)}", "COA Compliance Check")
            return False

    def parse_specification_compliance(self, spec, result, rnum=None):
        """Compliance against a spec STRING: range, NMT/NLT limits, >=/<=,
        tolerance, qualitative/descriptive and negative-expected."""
        if not spec:
            return True
        s = cstr(spec).strip()
        su = s.upper()
        rtext = cstr(result).strip().upper()
        if rnum is None:
            rnum = _num(result)
        try:
            if 'NEGATIVE' in su or 'ABSENT' in su or su in ('NONE', 'NIL'):
                return ('NEGATIVE' in rtext or 'ABSENT' in rtext or rtext in ('NONE', 'NIL', '0')
                        or (rnum is not None and rnum == 0))

            m = re.search(r'([-+]?\d*\.?\d+)\s*(?:-|to)\s*([-+]?\d*\.?\d+)', s, re.IGNORECASE)
            if m:
                lo, hi = float(m.group(1)), float(m.group(2))
                return rnum is not None and lo <= rnum <= hi

            if 'NMT' in su or su.startswith('MAX') or '<=' in s or ('<' in s and '>' not in s):
                cap = _num(s)
                return rnum is not None and cap is not None and rnum <= cap

            if 'NLT' in su or su.startswith('MIN') or '>=' in s or ('>' in s and '<' not in s):
                floor = _num(s)
                return rnum is not None and floor is not None and rnum >= floor

            mt = re.search(r'([-+]?\d*\.?\d+)\s*\+/?-\s*([-+]?\d*\.?\d+)', s)
            if mt:
                tgt, tol = float(mt.group(1)), float(mt.group(2))
                return rnum is not None and abs(rnum - tgt) <= tol

            snum = _num(s)
            if snum is not None and rnum is not None:
                return abs(rnum - snum) < 0.001

            # Qualitative / descriptive spec: no machine-checkable numeric criterion,
            # so trust the human-entered result unless it is an explicit reject token.
            # (Preserves long-standing Pass behavior for Appearance/Odor/Color/Taste rows.)
            if rtext in ('FAIL', 'REJECT', 'REJECTED', 'OUT OF SPEC', 'OUT OF SPECIFICATION',
                         'NON-CONFORMING', 'NONCONFORMING', 'DOES NOT CONFORM', 'NOT CONFORM',
                         'NON CONFORME', 'RECHAZADO'):
                return False
            return True
        except Exception:
            return True

    def evaluate_formula_parameters(self):
        """Evaluate all formula-based parameters"""
        for param in self.coa_quality_test_parameter:
            if param.formula_based_criteria and param.acceptance_formula and param.result:
                self.validate_formula_criteria_for_row(param)

    def validate_formula_criteria_for_row(self, param):
        """Validate formula for a specific row"""
        try:
            allowed_namespaces = {
                'result': flt(param.result) if param.result else 0,
                'min_value': flt(param.min_value) if param.get('min_value') else None,
                'max_value': flt(param.max_value) if param.get('max_value') else None
            }
            
            formula_result = frappe.safe_eval(param.acceptance_formula, allowed_namespaces)
            if formula_result:
                param.status = 'Pass'
            else:
                param.status = 'Fail'
        except Exception as e:
            frappe.log_error(f"Formula evaluation error for {param.parameter_name}: {str(e)}", "COA Formula Eval")

    # ==================== SYNC & SETUP METHODS ====================

    def sync_from_tds(self):
        """Enhanced sync from linked TDS with better error handling"""
        if not self.linked_tds:
            return

        try:
            tds = frappe.get_doc('TDS Product Specification', self.linked_tds)

            # Copy item details
            self.product_item = tds.product_item
            self.item_name = tds.item_name
            self.item_code = tds.item_code
            
            # Copy additional TDS information
            if hasattr(tds, 'cas_number'):
                self.cas_number = tds.cas_number
            if hasattr(tds, 'inci_name'):
                self.inci_name = tds.inci_name
            if hasattr(tds, 'shelf_life'):
                self.shelf_life = tds.shelf_life
            if hasattr(tds, 'packaging'):
                self.packaging = tds.packaging
            if hasattr(tds, 'storage_and_handling_conditions'):
                self.storage_and_handling_conditions = tds.storage_and_handling_conditions

            # Copy specifications to quality parameters.
            #
            # Note: this branch is currently dead code on COA AMB2 too — mirrors coa_amb.py
            # one-for-one. Task #60 (2026-05-28) extends the dict with `custom_method`
            # and `custom_reconstituted_to_05_total_solids_solution` in parity with the
            # JS path (coa_amb2.js → copy_tds_specifications) which is what actually
            # populates the COA child table at runtime.
            if hasattr(tds, 'specifications') and tds.specifications:
                for spec in tds.specifications:
                    self.append('coa_quality_test_parameter', {
                        'parameter_name': spec.parameter,
                        'specification': spec.specification,
                        'test_method': spec.get('custom_method') or spec.get('test_method'),
                        'custom_method': spec.get('custom_method'),
                        'result': '',
                        'min_value': spec.get('min_value'),
                        'max_value': spec.get('max_value'),
                        'custom_uom': spec.get('custom_uom'),
                        'custom_reconstituted_to_05_total_solids_solution':
                            spec.get('custom_reconstituted_to_05_total_solids_solution') or 0,
                        # TASKS-425 item G.1: a server path that builds rows from a specification copies the grade
                        # mark, as the forms do. This is the only such path, and it does not run (see the note
                        # above): the mark is here for the day the block is revived.
                        'is_grade': 1 if spec.get('custom_is_grade_row') else 0,
                    })

            # Task #46 (2026-05-27) — Clone preservative system + composition from TDS.
            # Mirrors the analysis-table clone above. Read-only on COA side; refresh per
            # COA generation (overwrites any stale prior state).
            #
            # Task #59 follow-up (2026-05-28) — `has_field` guard makes this branch
            # polymorphic across COA AMB (where preservative_system + coa_preservatives
            # are v1 Custom Fields) and COA AMB2 (where they're deliberately excluded).
            # Skip the branch cleanly on COA AMB2 rather than crash with "Field
            # preservative_system not found."
            if (self.meta.has_field('preservative_system')
                    and self.meta.has_field('coa_preservatives')):
                self.preservative_system = tds.get('preservative_system')
                self.set('coa_preservatives', [])
                tds_pres = tds.get('tds_preservatives') or []
                for row in tds_pres:
                    self.append('coa_preservatives', {
                        'compound': row.compound,
                        'percentage': row.percentage,
                        'compound_item': row.get('compound_item'),
                        'e_number': row.get('e_number'),
                        'is_override': row.get('is_override') or 0,
                    })

            frappe.msgprint(_("Successfully synced specifications from TDS: {0}").format(self.linked_tds), alert=True)
            
        except Exception as e:
            frappe.log_error(f"Error syncing from TDS {self.linked_tds}: {str(e)}", "COA TDS Sync")
            frappe.throw(_("Error syncing from TDS: {0}").format(str(e)))

    def set_coa_number(self):
        """COA number mirrors the document name (the naming series is already
        applied to `name`, which is DB-unique), so duplicates are structurally
        impossible. The previous date+sequence fallback was race-prone
        (non-atomic SELECT MAX+1) and is removed.

        TASKS-422 item A: a new amendment takes its own name as its number too (`certificate_rules.set_number`);
        it used to keep the number copied from its cancelled original, which the unique check refused."""
        certificate_rules.set_number(self)

    def set_default_naming_series(self):
        """Set default naming series if not set"""
        if not self.naming_series:
            self.naming_series = "COA-.YY.-.####"

    def set_approval_info(self):
        """Set approval information"""
        if self.docstatus == 1 and not self.approval_date:
            self.approval_date = nowdate()
            if not self.approved_by:
                self.approved_by = frappe.session.user

    # ==================== DOCUMENT ACTION METHODS ====================

    def generate_coa_pdf(self):
        """Generate PDF certificate with error handling"""
        try:
            # This would use Frappe's print format system
            # Log the PDF generation request
            self.add_comment('Info', 'COA PDF generation requested on submission')
            
            # In a real implementation, you might trigger an async PDF generation
            # frappe.enqueue('amb_w_tds.amb_w_tds.doctype.coa_amb.coa_amb.generate_coa_pdf_background', 
            #               coa_name=self.name)
            
        except Exception as e:
            frappe.log_error(f"Error generating COA PDF: {str(e)}", "COA AMB2 - PDF Generation")
            frappe.msgprint(_("PDF generation encountered an error. The COA was still submitted."), alert=True)

    def _form_link(self):
        """The DocType's own route: /app/coa-amb2/<name> (the old mail pointed at /app/coa-amb/, the other DocType)."""
        return get_url(f"/app/{self.doctype.lower().replace(' ', '-')}/{quoted(self.name)}")

    def _notification_recipients(self):
        """Who is told when a COA AMB2 is submitted (TASKS-227 ruling 3): the ENABLED Quality Managers,
        the document owner and `approved_by`. De-duplicated (case-insensitive), in a stable order; never
        Administrator or Guest. No Quality Inspector, no Quality Analyst, no batch production manager."""
        skip = {"Administrator", "Guest"}
        seen, out = set(), []

        def add(email):
            email = (email or "").strip()
            if email and email.lower() not in seen:
                seen.add(email.lower())
                out.append(email)

        for row in frappe.get_all("Has Role", filters={"role": "Quality Manager", "parenttype": "User"},
                                  fields=["parent"], order_by="parent"):
            if row.parent in skip:
                continue
            user = frappe.db.get_value("User", row.parent, ["email", "enabled"], as_dict=True)
            if user and user.enabled:
                add(user.email)
        for uid in (self.owner, self.approved_by):
            if not uid or uid in skip:
                continue
            add(frappe.db.get_value("User", uid, "email") or (uid if "@" in uid else None))
        return out

    def notify_quality_team(self):
        """Send notifications to relevant teams"""
        recipients = self._notification_recipients()

        if recipients:
            try:
                frappe.sendmail(
                    recipients=recipients,
                    subject=f'COA {self.name} - {self.overall_result}',
                    message=f"""
                        <h3>Certificate of Analysis Notification</h3>
                        <p>A new COA has been issued with the following details:</p>
                        <table border="0" cellspacing="0" cellpadding="5" style="border-collapse: collapse;">
                            <tr><td><strong>COA Number:</strong></td><td>{self.coa_number or self.name}</td></tr>
                            <tr><td><strong>Product:</strong></td><td>{self.item_name} ({self.item_code})</td></tr>
                            <tr><td><strong>Batch:</strong></td><td>{self.batch_reference or 'N/A'}</td></tr>
                            <tr><td><strong>Overall Result:</strong></td><td><strong>{self.overall_result}</strong></td></tr>
                            <tr><td><strong>Compliance Status:</strong></td><td>{self.compliance_status}</td></tr>
                            <tr><td><strong>Approval Date:</strong></td><td>{self.approval_date}</td></tr>
                            <tr><td><strong>Approved By:</strong></td><td>{self.approved_by}</td></tr>
                        </table>
                        <br>
                        <p><a href="{self._form_link()}">View Complete COA</a></p>
                        <p><em>This is an automated notification from the Quality Management System.</em></p>
                    """,
                    now=True,
                    delayed=False
                )
                
                # 'Info' (13.12.0): Frappe 16 refuses comment type 'Email'; 'Info' is the type this file already uses
                # for its other system notes, and it shows in the timeline as a note, not as a user comment.
                self.add_comment('Info', f'Notification sent to {len(recipients)} recipient(s)')
                
            except Exception as e:
                frappe.log_error(f"Error sending COA notification: {str(e)}", "COA AMB2 - Notification")

    # TASKS-391 (decision 341): not called (see `on_submit`); kept, it returns with decision 299's task
    # (the Lot Release Record).
    def create_quality_audit(self):
        """Create audit record for submitted COA"""
        # Frappe 16 has no "Quality Audit" DocType and this app adds none: skip the step when it is absent
        # (any other failure below is still logged).
        if not frappe.db.exists('DocType', 'Quality Audit'):
            return
        try:
            audit_doc = frappe.get_doc({
                "doctype": "Quality Audit",
                "coa_reference": self.name,
                "product_item": self.product_item,
                "item_name": self.item_name,
                "batch_reference": self.batch_reference,
                "coa_result": self.overall_result,
                "compliance_status": self.compliance_status,
                "status": "Completed",
                "audit_date": nowdate(),
                "audited_by": self.approved_by or frappe.session.user
            })
            audit_doc.insert(ignore_permissions=True)
            
            self.add_comment('Info', f'Quality audit record created: {audit_doc.name}')
            
        except Exception as e:
            frappe.log_error(f"Error creating quality audit: {str(e)}", "COA AMB2 - Audit Creation")

    ITEM_COA_FIELDS = ('last_coa_date', 'last_coa_result', 'last_coa_reference')

    def _item_coa_fields(self):
        """The Item COA fields this site has. No site has them today, and this app adds none (13.12.0): the
        write below is skipped when a field is absent and works unchanged the day the fields are added."""
        meta = frappe.get_meta('Item')
        return [f for f in self.ITEM_COA_FIELDS if meta.has_field(f)]

    # TASKS-391 (decision 341): not called (see `on_submit`); kept, it returns with decision 299's task
    # (the Item's last-certificate fields).
    def update_product_quality_status(self):
        """Update product master with latest quality status"""
        if not self.product_item:
            return
            
        try:
            # Update item with latest COA information
            values = {'last_coa_date': nowdate(),
                      'last_coa_result': self.overall_result,
                      'last_coa_reference': self.name}
            present = {f: values[f] for f in self._item_coa_fields()}
            if present:
                frappe.db.set_value('Item', self.product_item, present)
            
        except Exception as e:
            frappe.log_error(f"Error updating product quality status: {str(e)}", "COA AMB2 - Product Update")

    def revert_product_quality_status(self):
        """Revert product quality status on COA cancellation"""
        if not self.product_item:
            return
            
        try:
            # Clear COA references from item (only the fields this site has)
            present = {f: None for f in self._item_coa_fields()}
            if present:
                frappe.db.set_value('Item', self.product_item, present)
            
        except Exception as e:
            frappe.log_error(f"Error reverting product quality status: {str(e)}", "COA AMB2 - Product Revert")

    def calculate_child_table_status(self):
        """Calculate and update status for each test parameter"""
        for param in self.coa_quality_test_parameter:
            if self._is_header_row(param):
                param.status = 'Title'
                continue

            if _is_na(param.result):        # 13.12.8: no data, not a verdict
                param.status = 'N/A'
                continue

            if not param.result:
                param.status = 'Pending'
                continue

            # Check compliance
            is_compliant = self.check_parameter_compliance(param)
            param.status = 'Pass' if is_compliant else 'Fail'

    # ==================== HELPER METHODS ====================

    def get_test_summary(self):
        """Get summary of test results"""
        if not self.coa_quality_test_parameter:
            return {}
            
        non_title = [p for p in self.coa_quality_test_parameter if not self._is_header_row(p)]
        na_rows = [p for p in non_title if p.status == 'N/A']      # 13.12.8: counted and named, never scored
        scored = [p for p in non_title if p.status != 'N/A']
        total = len(scored)
        passed = len([p for p in scored if p.status == 'Pass'])
        failed = len([p for p in scored if p.status == 'Fail'])
        pending = len([p for p in scored if p.status == 'Pending'])

        return {
            'total': total,
            'passed': passed,
            'failed': failed,
            'pending': pending,
            'held': len([p for p in non_title if p.status == 'Held']),   # TASKS-422 item E
            'na': len(na_rows),
            'na_parameters': [p.parameter_name for p in na_rows],
            'pass_rate': (passed / total * 100) if total > 0 else 0
        }

# ==================== WHITELISTED METHODS ====================

@frappe.whitelist()
def create_coa_from_tds(tds_name, batch_name=None):
    """Create COA from TDS template"""
    try:
        coa = frappe.new_doc('COA AMB2')
        coa.linked_tds = tds_name
        
        if batch_name:
            coa.batch_reference = batch_name
            
        coa.insert()
        
        frappe.msgprint(_("COA created successfully: {0}").format(coa.name), alert=True)
        return coa.name
        
    except Exception as e:
        frappe.log_error(f"Error creating COA from TDS: {str(e)}", "COA Creation")
        frappe.throw(_("Error creating COA: {0}").format(str(e)))

@frappe.whitelist()
def get_batch_quality_data(batch_name):
    """Get quality test data for a batch"""
    if not frappe.db.exists('Batch AMB', batch_name):
        return {"error": "Batch not found"}
    
    try:
        # Get COAs for this batch
        coas = frappe.get_all(
            'COA AMB2',
            filters={'batch_reference': batch_name, 'docstatus': 1},
            fields=['name', 'coa_number', 'overall_result', 'approval_date', 'approved_by']
        )
        
        # Get quality inspections if available
        inspections = []
        if frappe.db.exists('DocType', 'Quality Inspection'):
            inspections = frappe.get_all(
                'Quality Inspection',
                filters={'reference_name': batch_name},
                fields=['name', 'inspection_type', 'status', 'report_date', 'inspected_by']
            )
        
        return {
            'coas': coas,
            'inspections': inspections,
            'batch': frappe.get_doc('Batch AMB', batch_name).as_dict()
        }
        
    except Exception as e:
        frappe.log_error(f"Error getting batch quality data: {str(e)}", "Batch Quality Data")
        return {"error": str(e)}

@frappe.whitelist()
def generate_coa_pdf(coa_name):
    """Generate the COA AMB2 PDF via the amb_print pipeline.

    Replaces the old frappe.get_print('Standard', as_pdf=True) path (wrong format,
    WeasyPrint crash on custom formats, returned raw bytes not a URL, never attached)
    — the same replacement made on COA AMB.

    ONE DELIBERATE DIFFERENCE from coa_amb.generate_coa_pdf: COA AMB2 has no print
    format of its own (measured 2026-09-09: zero Print Format rows for the doctype,
    default_print_format is None), so the format is resolved from meta and a missing
    one is REPORTED, never substituted. Do not hardcode "COA AMB FoxPro" here — that
    format is bound to COA AMB and would render an internal lot COA (real values)
    on a customer certificate (authorised values). See RECORD-AUDIT-COA-AMB2 D4/D5.
    """
    from amb_print.amb_print.api import print_document_pdf

    print_format = frappe.get_meta("COA AMB2").default_print_format
    if not print_format:
        frappe.throw(_(
            "COA AMB2 has no print format yet. Set a default print format on COA AMB2 "
            "before generating a PDF — COA AMB's formats are bound to COA AMB and must "
            "not be used for an internal lot COA."
        ))
    try:
        res = print_document_pdf(
            doctype="COA AMB2",
            docname=coa_name,
            print_format=print_format,
            save_attachment=1,
            is_private=0,
        )
        return (res or {}).get("file_url")
    except Exception as e:
        frappe.log_error(f"Error generating COA PDF: {str(e)}", "COA PDF Generation")
        frappe.throw(_("Error generating PDF: {0}").format(str(e)))

@frappe.whitelist()
def fetch_parameter_details(parameter_name):
    """Fetch parameter details from master data"""
    try:
        # Check if parameter exists in master
        if frappe.db.exists('Quality Inspection Parameter', parameter_name):
            param = frappe.get_doc('Quality Inspection Parameter', parameter_name)
            return {
                'specification': param.specification,
                'test_method': param.test_method,
                'uom': param.uom,
                'min_value': param.min_value,
                'max_value': param.max_value
            }
        return {}
        
    except Exception as e:
        frappe.log_error(f"Error fetching parameter details: {str(e)}", "Parameter Details")
        return {}

@frappe.whitelist()
def validate_all_tests(coa_name):
    """Score every test row and SAVE the certificate; the message says that it was saved (TASKS-384 B1).

    The save is the scoring: `validate` derives the result from the rows on every save. Nothing is caught here: a
    refusal of the save (an Approved certificate, a missing right) reaches the user as the server's own message,
    instead of the `{"error": ...}` the form never showed."""
    coa = frappe.get_doc('COA AMB2', coa_name)
    coa.save()

    summary = coa.get_test_summary()
    na = summary.get('na') or 0
    counts = (f"{summary.get('total', 0)} tests: {summary.get('passed', 0)} passed, {summary.get('failed', 0)} failed, "
              f"{summary.get('pending', 0)} pending"
              + (f", {summary['held']} held" if summary.get('held') else "")
              + (f"; {na} N/A (no data, not scored): {', '.join(summary['na_parameters'])}" if na else ""))
    return {
        'message': _("Certificate {0} was saved. Result: {1}. Validated {2}").format(coa.name, coa.overall_result, counts),
        'saved': 1,
        'summary': summary
    }

@frappe.whitelist()
def duplicate_coa(source_coa, new_batch=None):
    """Duplicate an existing COA for a new batch.

    TASKS-444 item N1 (decision 560): the user must be allowed to read the source. The read is checked
    before anything is copied, outside the `try` below, so the refusal reaches the caller as it is (a
    PermissionError, no Error Log) and nothing of the source is returned or inserted.

    TASKS-446 item B.4 (decision 570, N5 for the Duplicate): a source the user may not read and a source that does
    not exist get the same answer: the same PermissionError, the same sentence ("{doctype} {name}: your user may
    not read this certificate, or it does not exist.") and the same message log (that sentence alone). The source is
    read through the release previews' own quiet read (`release_preview._certificate`: the framework's "not found"
    message and every message its permission question prints are taken back, `messages_taken_back`)."""
    from amb_w_tds.api import release_preview

    source = release_preview._certificate('COA AMB2', source_coa)
    try:
        # Create new COA
        new_coa = frappe.new_doc('COA AMB2')
        
        # Copy basic information
        new_coa.linked_tds = source.linked_tds
        new_coa.product_item = source.product_item
        new_coa.item_name = source.item_name
        new_coa.item_code = source.item_code
        
        # Set new batch if provided
        if new_batch:
            new_coa.batch_reference = new_batch
        
        # Copy test parameters
        for param in source.coa_quality_test_parameter:
            new_coa.append('coa_quality_test_parameter', {
                'parameter_name': param.parameter_name,
                'specification': param.specification,
                'test_method': param.test_method,
                'min_value': param.min_value,
                'max_value': param.max_value,
                'custom_uom': param.custom_uom,
                'numeric': param.numeric,
                'formula_based_criteria': param.formula_based_criteria,
                'acceptance_formula': param.acceptance_formula,
                'parameter_group': param.parameter_group,
                'custom_method': param.custom_method,
                'custom_reconstituted_to_05_total_solids_solution': param.custom_reconstituted_to_05_total_solids_solution,
                'custom_is_title_row': param.custom_is_title_row,
                # TASKS-422 item E, review finding 3: a copy keeps the row's grade MARK (so the row stays a grade row,
                # with its dropdown and its Held rule) and starts ungraded: the grade itself is not copied
                'is_grade': param.get('is_grade'),
            })
        
        new_coa.insert()
        
        return {
            'message': _("COA duplicated successfully"),
            'new_coa': new_coa.name
        }
        
    except Exception as e:
        frappe.log_error(f"Error duplicating COA: {str(e)}", "COA Duplication")
        frappe.throw(_("Error duplicating COA: {0}").format(str(e)))


# ────────────────────────────────────────────────────────────────────────────
# SC4 — Customer-Specific Specification validation hook (wired in hooks.py doc_events)
# ────────────────────────────────────────────────────────────────────────────

def validate_css_on_submit(doc, method=None):
    """On COA AMB2 submit, cross-reference each measured parameter row against
    approved Customer-Specific Specification records for every customer in custom_coa_customers.

    Behavior controlled by TDS Settings.css_block_on_mismatch (Check):
      0 (default) — warn-only: shows frappe.msgprint for each mismatch
      1           — block:     raises frappe.throw with the full mismatch list

    Skips silently if:
      - No customers in custom_coa_customers (no customer context)
      - No coa_quality_test_parameter rows (no measurements)
      - No matching CSS found for a (param, customer) pair (no expectation to validate against)
    """
    if not doc.get('custom_coa_customers'):
        return

    customers = [c.customer for c in doc.custom_coa_customers if c.customer]
    if not customers:
        return

    errors = []
    warnings = []

    for row in (doc.coa_quality_test_parameter or []):
        param = row.parameter_name
        if not param:
            continue

        for customer in customers:
            css_records = frappe.db.get_list(
                'Customer-Specific Specification',
                filters={
                    'parameter': param,
                    'customer': customer,
                    'status': 'Approved',
                    'is_active': 1,
                    'effective_from': ['<=', frappe.utils.today()],
                },
                fields=[
                    'name', 'value_type', 'value_text', 'value_min', 'value_max',
                    'unit_of_measurement', 'regulatory_reference', 'effective_to',
                ],
                order_by='effective_from DESC',
            )

            for css in css_records:
                if css.get('effective_to') and css['effective_to'] < frappe.utils.today():
                    continue

                if _row_value_matches_css(row, css):
                    continue

                expected = (
                    css.get('value_text')
                    or f"{css.get('value_min')}-{css.get('value_max')}"
                )
                ref = f" [ref: {css['regulatory_reference']}]" if css.get('regulatory_reference') else ''
                msg = _(
                    "Row {idx} (parameter {param!r}, value {val!r}): "
                    "does not match Customer-Specific Specification <a href=\"/app/customer-specific-specification/{css}\">{css}</a> "
                    "for {customer} (expected: {expected}){ref}"
                ).format(
                    idx=row.idx, param=param, val=row.value,
                    css=css['name'], customer=customer, expected=expected, ref=ref,
                )

                if frappe.db.get_single_value('TDS Settings', 'css_block_on_mismatch'):
                    errors.append(msg)
                else:
                    warnings.append(msg)

    if errors:
        frappe.throw('<br>'.join(errors), title=_('CSS Validation Failed'))

    if warnings:
        for w in warnings:
            frappe.msgprint(w, indicator='orange', alert=True, title=_('CSS Warning'))


def _row_value_matches_css(row, css):
    """True if a COA Quality Test Parameter row's value satisfies the CSS expectation."""
    vt = css.get('value_type')

    if vt == 'Choice':
        return (row.value or '').strip().upper() == (css.get('value_text') or '').strip().upper()

    if vt == 'Numeric Range':
        try:
            v = float(row.value)
            vmin = css.get('value_min')
            vmax = css.get('value_max')
            if vmin is None and vmax is None:
                return True
            if vmin is not None and v < vmin:
                return False
            if vmax is not None and v > vmax:
                return False
            return True
        except (ValueError, TypeError):
            return False

    if vt == 'Both':
        return (
            _row_value_matches_css(row, {**css, 'value_type': 'Choice'})
            or _row_value_matches_css(row, {**css, 'value_type': 'Numeric Range'})
        )

    return True
