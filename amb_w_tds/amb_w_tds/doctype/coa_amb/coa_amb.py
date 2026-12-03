# Copyright (c) 2024, AMB and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import nowdate, flt, cstr
import json
import re

from amb_w_tds import cancel_role, certificate_rules
from amb_w_tds.amb_w_tds.doctype.coa_amb2.coa_amb2 import ApprovedLock

_LEAD_NUM = re.compile(r'[-+]?\d*\.?\d+')


def _num(v):
    """Extract the leading number from a result/spec value.
    '23.5%'->23.5, '<10 CFU/G'->10, 'NMT 100 CFU/G'->100, 'Pass'/'NEGATIVE'->None."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = _LEAD_NUM.search(str(v).replace(',', ''))
    return float(m.group()) if m else None


class COAAMB(ApprovedLock, Document):
    """
    COA AMB - Certificate of Analysis with enhanced validation and workflow
    """
    def _is_submit_flow(self):
        """Check if we're in submit flow vs normal edit"""
        return getattr(self, '_action', None) == 'submit'

    def before_validate(self):
        """The Approved lock (TASKS-384 B1; the functions are COA AMB2's, see `ApprovedLock`). Runs for a save and
        for a submit, also under `ignore_validate`. The rows taken from another Approved certificate are judged by
        the `before_validate` doc_event registered for COA AMB in hooks.py.

        First: no COA AMB goes from docstatus 0 to 1 unless its stored state is Approved (the workflow's own
        share). It is refused here because the framework runs `before_validate` for every save and submit, also
        when the caller set `flags.ignore_validate`, which skips `validate`."""
        certificate_rules.refuse_submit_unless_approved(self)
        self.refuse_edit_of_approved()
        # TASKS-387: no draft saved into a submitted state; no lot, product or specification changed in Pending
        # Supervisor; the share changes nothing but the state.
        certificate_rules.before_validate(self)

    def validate(self):
        """Draft saves run the light checks and derive the result; the row checks that refuse run at submit."""
        certificate_rules.refuse_submit_unless_approved(self)
        self.refuse_edit_of_approved()

        if self.docstatus == 0 and not self._is_submit_flow():
            self.validate_linked_tds()
            self.validate_batch_reference()
            self.check_mandatory_tds_link()
            # TASKS-384 B1: result and compliance are derived from the rows on EVERY save; a typed value does not
            # survive a save. This branch used to return before the evaluation "to prevent timeout". The
            # evaluation is arithmetic over the rows already in memory and makes no query (a formula row costs one
            # `safe_eval`); the three checks above are where a draft save reads the database (two `exists` and two
            # `get_doc`), and they ran before as well. What still runs at submit only is `validate_test_parameters`,
            # which REFUSES an out-of-range numeric row: on a draft it would stop a failing result from being
            # recorded at all.
            self.evaluate_overall_result()
            # who filled, "may this be approved", approver and date; after the result is derived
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
        # TASKS-384 B2 (decision 312): the customers list is filled on the server when the certificate is made,
        # from the specification's customers, else the Item's. The browser used to be the only one to fill it.
        certificate_rules.fill_customers(self)

    def before_save(self):
        """Before save hook"""
        self.set_coa_number()
        self.set_approval_info()
        #self.calculate_child_table_status()
        # to be reviewed freezed on save COA AMB document

    def on_update(self):
        """TASKS-384 B3: the lot is released when the certificate becomes Approved, and the release is taken back
        when an Approved certificate is rejected to Draft. Decided in `validate`, written here, after the
        certificate's own write and in the same transaction, by amb_w_spc (the only writer of the lot's status)."""
        certificate_rules.write_lot(self)

    def on_submit(self):
        """On submit actions"""
        self.validate_submission_prerequisites()
        self.generate_coa_pdf()
        # TASKS-384 B3: the batch step that stood here (`update_batch_status`) wrote the lot's `quality_status`
        # raw, with the certificate's own word ("Pass"), inside a try/except. It is removed: the lot is written at
        # Approved, through amb_w_spc.
        # TASKS-390 (decision 334): the share's mail is one summary under the rules of a release, sent by amb_w_spc
        # (`certificate_shared`, looked up late; nothing caught around it). The old `notify_quality_team` (every
        # Quality Manager / Inspector / Analyst, sent at once, an Error Log on failure) is deleted.
        certificate_rules.share_summary(self)
        # TASKS-391 (decision 341): `create_quality_audit` and `update_product_quality_status` are no longer called at
        # the share. Each wrote an Error Log at every share (this site has no "Quality Audit" DocType, and Item has no
        # `last_coa_date` column). The methods stay below; they return with decision 299's task (the Lot Release
        # Record and the Item's last-certificate fields).

    def before_cancel(self):
        """TASKS-425 item D (decision 446): the cancel of a COA AMB takes its release away from the lot, so it needs
        a reason; refused here, before anything is written, on every path that cancels (the workflow's Cancel, the
        form, `frappe.client.cancel`). `on_cancel` judges again (`withdraw_on_cancel`): the framework skips
        `before_cancel` when the caller skips validation.

        TASKS-427 item B.3 (decision 463): first, the cancel of a shared customer certificate needs the role Quality
        Manager on every path (`cancel_role`; only the built-in Administrator is exempt)."""
        cancel_role.refuse_unless_quality_manager(self)
        certificate_rules.refuse_withdrawal_without_reason(self, self.get("batch_reference"))
        # TASKS-433 item C.8 (decision 498): a cancel runs no `before_validate`, and the framework writes the rows a
        # cancel carries; the filler rows a caller sent with it are replaced by the stored ones here (an amendment
        # starts from the cancelled certificate's stored rows).
        certificate_rules.keep_stored_fillers(self)

    def on_cancel(self):
        """On cancel actions"""
        # TASKS-427 item B.3 (decision 463): judged again here, as the reason is: the framework skips `before_cancel`
        # when the caller skips validation, so this is the check that every cancel passes.
        cancel_role.refuse_unless_quality_manager(self)
        # TASKS-384 B3: no "COA Cancelled" is written to the lot any more (it is not a lot status); the release is
        # taken back through amb_w_spc, and the lot shows what another standing certificate says, else Pending.
        certificate_rules.withdraw_on_cancel(self)
        # TASKS-425 item G.4 (decision 448): `revert_product_quality_status` is no longer called at the cancel. It
        # wrote an Error Log at every cancel: Item has no `last_coa_date`, `last_coa_result` or `last_coa_reference`
        # column on any site, so its write failed and the failure was logged. The method stays below, as the two
        # after-share steps do (decision 341); it returns with decision 299's task (the Item's last-certificate
        # fields).
        # TASKS-438 item E.5 (decision 528): the alert "COA has been cancelled and batch status updated." is gone: it
        # was shown at every cancel, also when no lot record changed. What the cancel did to the lot is in the
        # certificate's Comment (`certificate_rules.keep_withdrawal_reason`).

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
            # specs store min=0. Only the non-zero side(s) are enforced. This is the
            # same rule check_parameter_compliance applies (task #21, 300ef9a) — the
            # scorer was fixed there and this raiser was not, so a stored max_value
            # of 0.0 rejects every positive result on save:
            #   "Result 10.0 is above maximum value 0.0"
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
            # TASKS-384 B1: compliance and the failing names are derived too; an earlier value does not stay.
            self.overall_result = 'No Tests'
            self.compliance_status = 'Pending'
            self.failed_parameters = ''
            self.pass_percentage = 0
            self.tested_percentage = 0
            return

        failed_tests = []
        passed_tests = []
        pending_tests = []
        held_tests = []      # TASKS-422 item E (decision 432): graded Held, neither passed nor failed
        
        total_tests = 0
        tested_tests = 0

        for param in self.coa_quality_test_parameter:
            if self._is_header_row(param):
                param.status = 'Title'
                continue

            # TASKS-422 item E (decisions 430, 432): a grade row is judged by its grade, never by a result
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

            total_tests += 1
            
            if not param.result:
                pending_tests.append(param.parameter_name)
                # TASKS-384 B1: a row whose result was taken away is Pending again, not what it was scored before
                param.status = 'Pending'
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

        # Calculate percentages
        if total_tests > 0:
            self.pass_percentage = (len(passed_tests) / total_tests) * 100 if tested_tests > 0 else 0
            self.tested_percentage = (tested_tests / total_tests) * 100
        else:
            self.pass_percentage = 0
            self.tested_percentage = 0

        # TASKS-384 B1: written on every evaluation, so a re-score with no failure does not keep an earlier text
        self.failed_parameters = ', '.join(failed_tests)

        # Determine overall result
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
            frappe.log_error(title="COA Compliance Check", message=f"Error checking compliance for parameter {param.parameter_name}: {str(e)}")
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
            frappe.log_error(title="COA Formula Eval", message=f"Formula evaluation error for {param.parameter_name}: {str(e)}")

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
            # Note (2026-05-27): this branch is currently DEAD CODE — `tds.specifications`
            # isn't the real TDS child-table fieldname (the real one is
            # `tds.item_quality_inspection_parameter`), so `hasattr(...) and …`
            # evaluates False and the loop never runs. The browser clone path
            # (coa_amb.js → `copy_tds_specifications`) is what populates the table
            # at runtime. Field copies are extended here in parity with the JS path
            # so that if/when the gate is fixed in a future task, the Python path
            # carries the same field set.
            #
            # Task #60 additions (2026-05-28): `custom_method` (Link → Quality Inspection
            # Method) — the source side has this; pre-fix `test_method` was empty post-
            # clone because it was being copied from a non-existent `spec.test_method`.
            # Also propagate `custom_reconstituted_to_05_total_solids_solution`.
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
            # are v1 Custom Fields) and clones like COA AMB2 (where those fields are
            # deliberately excluded). On a doctype without the fields, skip cleanly
            # rather than crash with "Field preservative_system not found." which is
            # what Hugh hit creating COA2-26-0002 on 2026-05-28.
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
            frappe.log_error(title="COA TDS Sync", message=f"Error syncing from TDS {self.linked_tds}: {str(e)}")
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
            frappe.log_error(title="COA AMB - PDF Generation", message=f"Error generating COA PDF: {str(e)}")
            frappe.msgprint(_("PDF generation encountered an error. The COA was still submitted."), alert=True)

    # TASKS-391 (decision 341): not called (the share no longer runs it); kept, it returns with decision 299's task
    # (the Lot Release Record).
    def create_quality_audit(self):
        """Create audit record for submitted COA"""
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
            frappe.log_error(title="COA AMB - Audit Creation", message=f"Error creating quality audit: {str(e)}")

    # TASKS-391 (decision 341): not called (the share no longer runs it); kept, it returns with decision 299's task
    # (the Item's last-certificate fields).
    def update_product_quality_status(self):
        """Update product master with latest quality status"""
        if not self.product_item:
            return
            
        try:
            # Update item with latest COA information
            frappe.db.set_value('Item', self.product_item, {
                'last_coa_date': nowdate(),
                'last_coa_result': self.overall_result,
                'last_coa_reference': self.name
            })
            
        except Exception as e:
            frappe.log_error(title="COA AMB - Product Update", message=f"Error updating product quality status: {str(e)}")

    # TASKS-425 item G.4 (decision 448): not called (the cancel no longer runs it); kept, it returns with decision
    # 299's task (the Item's last-certificate fields).
    def revert_product_quality_status(self):
        """Revert product quality status on COA cancellation"""
        if not self.product_item:
            return
            
        try:
            # Clear COA references from item
            frappe.db.set_value('Item', self.product_item, {
                'last_coa_date': None,
                'last_coa_result': None,
                'last_coa_reference': None
            })
            
        except Exception as e:
            frappe.log_error(title="COA AMB - Product Revert", message=f"Error reverting product quality status: {str(e)}")

    def calculate_child_table_status(self):
        """Calculate and update status for each test parameter"""
        for param in self.coa_quality_test_parameter:
            if self._is_header_row(param):
                param.status = 'Title'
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
        total = len(non_title)
        passed = len([p for p in non_title if p.status == 'Pass'])
        failed = len([p for p in non_title if p.status == 'Fail'])
        pending = len([p for p in non_title if p.status == 'Pending'])
        
        return {
            'total': total,
            'passed': passed,
            'failed': failed,
            'pending': pending,
            'held': len([p for p in non_title if p.status == 'Held']),   # TASKS-422 item E
            'pass_rate': (passed / total * 100) if total > 0 else 0
        }

# ==================== WHITELISTED METHODS ====================

@frappe.whitelist()
def create_coa_from_tds(tds_name, batch_name=None):
    """Create COA from TDS template"""
    try:
        coa = frappe.new_doc('COA AMB')
        coa.linked_tds = tds_name
        
        if batch_name:
            coa.batch_reference = batch_name
            
        coa.insert()
        
        frappe.msgprint(_("COA created successfully: {0}").format(coa.name), alert=True)
        return coa.name
        
    except Exception as e:
        frappe.log_error(title="COA Creation", message=f"Error creating COA from TDS: {str(e)}")
        frappe.throw(_("Error creating COA: {0}").format(str(e)))

@frappe.whitelist()
def get_batch_quality_data(batch_name):
    """Get quality test data for a batch"""
    if not frappe.db.exists('Batch AMB', batch_name):
        return {"error": "Batch not found"}
    
    try:
        # Get COAs for this batch
        coas = frappe.get_all(
            'COA AMB',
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
        frappe.log_error(title="Batch Quality Data", message=f"Error getting batch quality data: {str(e)}")
        return {"error": str(e)}

def _attach_file_url_to(file_url, doctype, name):
    """#37 Attach an already-generated PDF to another document (e.g. the Sample Request
    the user printed from). save_attachment=1 only attaches to the printed doc (COA/TDS),
    so this mirrors the file onto the SR. No-op if already attached (no duplicate rows)."""
    if not (file_url and doctype and name):
        return
    if frappe.db.exists("File", {"file_url": file_url, "attached_to_doctype": doctype, "attached_to_name": name}):
        return
    frappe.get_doc({
        "doctype": "File",
        "file_name": file_url.split("/")[-1],
        "file_url": file_url,
        "attached_to_doctype": doctype,
        "attached_to_name": name,
        "is_private": 0,
    }).insert(ignore_permissions=True)


@frappe.whitelist()
def generate_coa_pdf(coa_name, attach_to_doctype=None, attach_to_name=None):
    """Generate the COA AMB FoxPro PDF via the amb_print pipeline and attach it.
    Returns the file_url so the Generate PDF button can open/download it. Replaces
    the old frappe.get_print('Standard', as_pdf=True) path (wrong format, WeasyPrint
    crash on custom formats, returned raw bytes not a URL, never attached).
    #37: when called from a Sample Request, also attach the PDF to that SR."""
    from amb_print.amb_print.api import print_document_pdf
    try:
        res = print_document_pdf(
            doctype="COA AMB",
            docname=coa_name,
            print_format="COA AMB FoxPro",
            save_attachment=1,
            is_private=0,
        )
        file_url = (res or {}).get("file_url")
        _attach_file_url_to(file_url, attach_to_doctype, attach_to_name)
        return file_url
    except Exception as e:
        frappe.log_error(title="COA PDF Generation", message=f"Error generating COA PDF: {str(e)}")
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
        frappe.log_error(title="Parameter Details", message=f"Error fetching parameter details: {str(e)}")
        return {}

@frappe.whitelist()
def validate_all_tests(coa_name):
    """Score every test row and SAVE the certificate; the message says that it was saved (TASKS-384 B1).

    The save is the scoring: `validate` derives the result from the rows on every save. Nothing is caught here: a
    refusal of the save (an Approved certificate, a missing right) reaches the user as the server's own message,
    instead of the `{"error": ...}` the form never showed."""
    coa = frappe.get_doc('COA AMB', coa_name)
    coa.save()

    summary = coa.get_test_summary()
    counts = (f"{summary.get('total', 0)} tests: {summary.get('passed', 0)} passed, {summary.get('failed', 0)} failed, "
              f"{summary.get('pending', 0)} pending"
              + (f", {summary['held']} held" if summary.get('held') else ""))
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

    source = release_preview._certificate('COA AMB', source_coa)
    try:
        # Create new COA
        new_coa = frappe.new_doc('COA AMB')
        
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
        frappe.log_error(title="COA Duplication", message=f"Error duplicating COA: {str(e)}")
        frappe.throw(_("Error duplicating COA: {0}").format(str(e)))


# ────────────────────────────────────────────────────────────────────────────
# SC4 — Customer-Specific Specification validation hook (wired in hooks.py doc_events)
# ────────────────────────────────────────────────────────────────────────────

def validate_css_on_submit(doc, method=None):
    """On COA AMB submit, cross-reference each measured parameter row against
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
            # TASKS-427 site defect 1: `frappe.get_all`, which does not ask the acting user's permission. This is
            # the server's own validation of the share, not a listing shown to the user: with `frappe.db.get_list`
            # a sharer who holds rights on COA AMB only (Sales Manager, Marketing Manager) was refused with
            # "Insufficient Permission for Customer-Specific Specification", and a user restricted to some
            # customers would have had the specifications of the others left out of the check. Same DocType,
            # filters, fields and order; no limit in either call.
            css_records = frappe.get_all(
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
