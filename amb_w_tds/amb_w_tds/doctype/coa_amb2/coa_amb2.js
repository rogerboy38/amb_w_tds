// Copyright (c) 2024, AMB and contributors
// For license information, please see license.txt

frappe.ui.form.on('COA AMB2', {
    refresh: function(frm) {
        setup_coa_buttons(frm);
        apply_coa_filters(frm);
        show_coa_indicators(frm);
        show_lot_hold_line(frm);  // TASKS-414 Part B.2 (decision 401)
        show_receipt_comment(frm);  // TASKS-428 item F.6
        hide_rename_and_delete_when_approved(frm);  // TASKS-425 item G.4 (decision 448)
        
        // ============================================================
        // 117A FIX: Ensure save button is always visible and enabled
        // ============================================================
        // Force show primary save button for draft documents
        if (frm.doc.docstatus === 0) {
            frm.page.set_primary_action(__('Save'), () => {
                frm.save();
            }, null, __('Save'));
        }
    },
    
    // TASKS-425 item D: asked before every workflow action; see `release_action_prompt` below
    before_workflow_action: function(frm) {
        return release_action_prompt(frm);
    },

    linked_tds: function(frm) {
        if (frm.doc.linked_tds) {
            // Check if draft TDS is selected (show warning)
            frappe.call({
                method: 'frappe.client.get',
                args: {
                    doctype: 'TDS Product Specification',
                    name: frm.doc.linked_tds,
                    fields: ['docstatus', 'name']
                },
                callback: function(r) {
                    if (r.message && r.message.docstatus === 0) {
                        frappe.msgprint({
                            title: __('⚠️ Warning: Draft TDS'),
                            message: __('TDS "{0}" is in DRAFT status. Only SUBMITTED TDS should be used for final COA certification. Please review and submit the TDS before proceeding.', [frm.doc.linked_tds]),
                            indicator: 'orange'
                        });
                    }
                }
            });
            
            // Fetch TDS details and populate COA
            frappe.call({
                method: 'frappe.client.get',
                args: {
                    doctype: 'TDS Product Specification',
                    name: frm.doc.linked_tds
                },
                callback: function(r) {
                    if (r.message) {
                        // Set product details
                        frm.set_value('product_item', r.message.product_item);
                        frm.set_value('item_name', r.message.item_name);
                        frm.set_value('item_code', r.message.item_code);
                        
                        // Copy specifications to quality parameters
                        if (!frm.doc.coa_quality_test_parameter ||
                            frm.doc.coa_quality_test_parameter.length === 0) {
                            copy_tds_specifications(frm, r.message);
                        }

                        // Task #46 v3 (2026-05-27): preservative clone in-memory for UX.
                        // Mirrors the server-side branch in coa_amb2.py sync_from_tds(). Both
                        // run; Python is the source of truth on persistence, JS makes the
                        // section populate immediately on linked_tds change instead of only
                        // appearing post-save.
                        copy_tds_preservatives(frm, r.message);

                        frappe.show_alert({
                            message: __('TDS specifications loaded'),
                            indicator: 'green'
                        });
                    }
                }
            });
        }
    },
    
    product_item: function(frm) {
        if (frm.doc.product_item) {
            frappe.db.get_value('Item', frm.doc.product_item, 
                ['item_name', 'item_code'], 
                function(r) {
                    if (r) {
                        frm.set_value('item_name', r.item_name);
                        frm.set_value('item_code', r.item_code);
                    }
                }
            );
            // Refresh TDS filter when product changes
            frm.refresh_field('linked_tds');
        }
    },
    
    batch_reference: function(frm) {
        // TASKS-384 B2: this handler set `production_date` and `batch_quantity`, two fields the certificate does
        // not have, and overwrote the product with the lot's item. It now shows the lot's Work Order (the server
        // writes it on save), fills the product only when it is empty, and says so when the two differ.
        // TASKS-425 item G.2: the Work Order follows the lot. A lot that names none, or no lot, empties the field
        // (the server does the same in the save that changes the lot); before, the old lot's Work Order stayed.
        if (!frm.doc.batch_reference) {
            frm.set_value('work_order', null);
            return;
        }
        frappe.db.get_value('Batch AMB', frm.doc.batch_reference, ['item_to_manufacture', 'work_order_ref'], function(r) {
            if (!r) {
                return;
            }
            frm.set_value('work_order', r.work_order_ref || null);
            if (r.item_to_manufacture && !frm.doc.product_item) {
                frm.set_value('product_item', r.item_to_manufacture);
            } else if (r.item_to_manufacture && r.item_to_manufacture !== frm.doc.product_item) {
                frappe.show_alert({
                    message: __('Lot {0} is of item {1}; this certificate is for product {2}. The product was not changed.',
                        [frm.doc.batch_reference, r.item_to_manufacture, frm.doc.product_item]),
                    indicator: 'orange'
                });
            }
        });
    },
    
    // TASKS-384 B1: the approver and the approval date are written by the server when the certificate is
    // approved; both fields are read-only. The handler that set the approver when a date was typed is removed.

    // ============================================================
    // 117K FIX: Dynamic TDS filter based on show_draft_tds checkbox
    // ============================================================
    show_draft_tds: function(frm) {
        // Refresh the TDS link field when checkbox changes
        frm.refresh_field('linked_tds');
        // Also show info message
        if (frm.doc.show_draft_tds) {
            frappe.show_alert({
                message: __('Showing both Draft and Submitted TDS. Draft TDS will have a warning if selected.'),
                indicator: 'blue'
            });
        } else {
            frappe.show_alert({
                message: __('Showing only Submitted TDS. Check "Include Draft TDS" to also see draft versions.'),
                indicator: 'blue'
            });
        }
    },
    
    // ============================================================
    // 117A FIX: Before save - allow partial saves with empty rows
    // ============================================================
    before_save: function(frm) {
        // Allow save even if some rows are empty (no validation on save)
        // The server will skip empty rows in validate_test_parameters()
        return true;
    }
});

// Child table events
frappe.ui.form.on('COA Quality Test Parameter', {
    result: function(frm, cdt, cdn) {
        // Validate result against specification
        let row = locals[cdt][cdn];
        if (window.amb_coa) amb_coa.validate_and_paint(frm, cdt, cdn);
    },
    
    custom_is_title_row: function(frm, cdt, cdn) {
        let row = locals[cdt][cdn];
        if (row.custom_is_title_row) {
            // Clear validation fields for title rows
            frappe.model.set_value(cdt, cdn, 'status', 'Title');
            frappe.model.set_value(cdt, cdn, 'result', '');
        }
    }
});

function setup_coa_buttons(frm) {
    if (!frm.doc.__islocal) {
        // Create from TDS button
        if (!frm.doc.linked_tds) {
            frm.add_custom_button(__('Link TDS'), function() {
                let d = new frappe.ui.Dialog({
                    title: __('Select TDS'),
                    fields: [{
                        fieldname: 'tds',
                        fieldtype: 'Link',
                        label: __('TDS Product Specification'),
                        options: 'TDS Product Specification',
                        reqd: 1,
                        get_query: function() {
                            let show_draft = frm.doc.show_draft_tds || 0;
                            return {
                                filters: show_draft ? 
                                    { 'docstatus': ['in', [0, 1]] } : 
                                    { 'docstatus': 1 }
                            };
                        }
                    }],
                    primary_action_label: __('Link'),
                    primary_action: function(values) {
                        frm.set_value('linked_tds', values.tds);
                        d.hide();
                    }
                });
                d.show();
            }, __('Actions'));
        }
        
        // Generate PDF button
        if (frm.doc.docstatus === 1) {
            frm.add_custom_button(__('Generate PDF'), function() {
                frappe.call({
                    method: 'amb_w_tds.amb_w_tds.doctype.coa_amb2.coa_amb2.generate_coa_pdf',
                    args: { coa_name: frm.doc.name },
                    callback: function(r) {
                        if (r.message) {
                            window.open(r.message);
                        }
                    }
                });
            }, __('Actions'));
        }
        
        // View Batch button
        if (frm.doc.batch_reference) {
            frm.add_custom_button(__('View Batch'), function() {
                frappe.set_route('Form', 'Batch AMB', frm.doc.batch_reference);
            }, __('View'));
        }
        
        // T137-b: restore manual "Load TDS Parameters" (re-fetch spec from TDS).
        // linked_tds auto-loads only when the table is empty; this lets users (re)load
        // on an existing COA. Confirms first if results are already entered (data-safe).
        if (frm.doc.linked_tds) {
            frm.add_custom_button(__('Load TDS Parameters'), function() {
                var has_results = (frm.doc.coa_quality_test_parameter || [])
                    .some(function(r){ return !r.custom_is_title_row && r.result; });
                var do_load = function() {
                    frappe.call({
                        method: 'frappe.client.get',
                        args: { doctype: 'TDS Product Specification', name: frm.doc.linked_tds },
                        callback: function(r) {
                            if (r.message) {
                                copy_tds_specifications(frm, r.message);
                                copy_tds_preservatives(frm, r.message);
                            }
                        }
                    });
                };
                if (has_results) {
                    frappe.confirm(
                        __('Reload parameters from {0}? This clears entered results.', [frm.doc.linked_tds]),
                        do_load
                    );
                } else {
                    do_load();
                }
            }, __('Actions'));
        }

        // Validate All Tests button
        if (frm.doc.coa_quality_test_parameter && frm.doc.coa_quality_test_parameter.length > 0) {
            frm.add_custom_button(__('Validate All Tests'), function() {
                var __doval = function() { frappe.call({
                    method: 'amb_w_tds.amb_w_tds.doctype.coa_amb2.coa_amb2.validate_all_tests',
                    args: { coa_name: frm.doc.name },
                    callback: function(r) {
                        if (r.message) {
                            frappe.msgprint(r.message.message);
                            frm.reload_doc();
                        }
                    }
                }); };
                if (frm.is_dirty()) { frm.save().then(__doval); } else { __doval(); }
            }, __('Actions'));
        }
    }
}

// ============================================================
// 117K FIX: Dynamic query for TDS link field
// ============================================================
function apply_coa_filters(frm) {
    // Dynamic TDS filter based on show_draft_tds checkbox
    frm.set_query('linked_tds', function() {
        let show_draft = frm.doc.show_draft_tds || 0;
        let filters = {};
        
        // Docstatus filter
        if (show_draft) {
            filters['docstatus'] = ['in', [0, 1]];  // Show both draft and submitted
        } else {
            filters['docstatus'] = 1;  // Show only submitted
        }
        
        // Product filter (optional - only if product_item has a value)
        if (frm.doc.product_item && frm.doc.product_item !== "") {
            filters['product_item'] = frm.doc.product_item;
        }
        
        return { filters: filters };
    });
    
    // Filter batches: one picker shared with COA AMB (amb_w_tds.amb_w_tds.api.batch_picker)
    // TASKS-428 item F.2: the specification goes with the search; the server decides from its type (Receipt: Containers)
    frm.set_query('batch_reference', function() {
        return {
            query: 'amb_w_tds.amb_w_tds.api.batch_picker.search_batches',
            filters: { linked_tds: frm.doc.linked_tds || '' },
        };
    });
}

function show_coa_indicators(frm) {
    if (frm.doc.overall_result) {
        let color = frm.doc.overall_result === 'Pass' ? 'green' : 
                    frm.doc.overall_result === 'Fail' ? 'red' : 'orange';
        let icon = frm.doc.overall_result === 'Pass' ? '✅' : 
                   frm.doc.overall_result === 'Fail' ? '❌' : '⚠️';
        frm.dashboard.set_headline_alert(
            __('{0} Quality: {1}', [icon, frm.doc.overall_result]),
            color
        );
    }
}

function copy_tds_specifications(frm, tds) {
    // Use the correct field: item_quality_inspection_parameter
    let specifications = tds.item_quality_inspection_parameter || tds.specifications || [];
    
    if (specifications.length === 0) {
        frappe.msgprint({
            title: __('No Specifications'),
            message: __('No quality test parameters found in the selected TDS.'),
            indicator: 'orange'
        });
        return;
    }
    
    frm.clear_table('coa_quality_test_parameter');
    
    specifications.forEach(function(spec) {
        let row = frm.add_child('coa_quality_test_parameter');
        
        // Check if this is a title row
        let is_title = spec.is_title || spec.custom_is_title_row || 0;
        
        if (is_title) {
            row.custom_is_title_row = 1;
            row.parameter_name = null;
            row.specification = spec.title_text || spec.specification || 'Section Header';
            row.status = 'N/A';
        } else {
            row.custom_is_title_row = 0;
            row.parameter_name = spec.parameter_name || spec.parameter || spec.specification;
            row.specification = spec.value || spec.specification || '';
            // Task #60 (2026-05-28) — mirror of coa_amb.js. TDS IQI carries
            // `custom_method` (Link); pre-fix only `test_method` was set from
            // a non-existent `spec.test_method`, leaving Test Method column empty.
            row.custom_method = spec.custom_method || null;
            row.test_method = spec.custom_method || spec.test_method || '';
            row.custom_uom = spec.custom_uom || null;
            row.min_value = spec.min_value;
            row.max_value = spec.max_value;
            row.numeric = spec.numeric || 0;
            row.formula_based_criteria = spec.formula_based_criteria || 0;
            row.acceptance_formula = spec.acceptance_formula || '';
            row.parameter_group = spec.parameter_group;
            row.acceptance_choice = spec.acceptance_choice || null;
            // TASKS-422 item E: a grade row of the specification is a grade row of the certificate
            row.is_grade = spec.custom_is_grade_row ? 1 : 0;
            row.custom_reconstituted_to_05_total_solids_solution =
                spec.custom_reconstituted_to_05_total_solids_solution ? 1 : 0;
            row.status = 'Pending';
        }
    });
    
    frm.refresh_field('coa_quality_test_parameter');

    frappe.show_alert({
        message: __('Copied {0} parameters from TDS', [specifications.length]),
        indicator: 'green'
    });
}

// Task #46 v3 (2026-05-27): mirror the Python sync_from_tds preservative branch in JS so
// the COA's preservative section populates immediately on linked_tds change (UX), not just
// after save. Python remains source of truth for persistence; JS is for the in-memory render.
//
// Task #59 follow-up (2026-05-28): `frm.meta.fields.some(...)` guard makes this polymorphic
// across COA AMB (has preservative Custom Fields) and COA AMB2 (doesn't). Skip cleanly on
// COA AMB2 rather than no-op-or-throw depending on Frappe version.
function copy_tds_preservatives(frm, tds) {
    const hasPresFields = (frm.meta.fields || []).some(f => f.fieldname === 'preservative_system')
                       && (frm.meta.fields || []).some(f => f.fieldname === 'coa_preservatives');
    if (!hasPresFields) return;

    const presSystem = tds.preservative_system || null;
    const presRows = tds.tds_preservatives || [];

    frm.set_value('preservative_system', presSystem);

    frm.clear_table('coa_preservatives');
    presRows.forEach(function(row) {
        const r = frm.add_child('coa_preservatives');
        r.compound = row.compound;
        r.percentage = row.percentage;
        r.compound_item = row.compound_item;
        r.e_number = row.e_number;
        r.is_override = row.is_override ? 1 : 0;
    });
    frm.refresh_field('coa_preservatives');
    frm.refresh_field('preservative_system');

    if (presRows.length > 0) {
        frappe.show_alert({
            message: __('Cloned preservative system "{0}" ({1} composition row(s))',
                        [presSystem || '—', presRows.length]),
            indicator: 'green'
        });
    }
}

function validate_test_result(frm, row) {
    if (!row.result || !row.specification || row.custom_is_title_row) return;
    
    // Simple validation - can be enhanced with complex logic
    let result = parseFloat(row.result);
    if (!isNaN(result)) {
        // Extract min/max from specification if formatted like "10-20"
        let match = row.specification.match(/(\d+\.?\d*)\s*-\s*(\d+\.?\d*)/);
        if (match) {
            let min = parseFloat(match[1]);
            let max = parseFloat(match[2]);
            
            if (result < min || result > max) {
                frappe.msgprint({
                    title: __('Result Out of Specification'),
                    message: __('{0}: Result {1} is outside specification {2}', 
                        [row.parameter_name, result, row.specification]),
                    indicator: 'orange'
                });
            }
        }
    }
}

// TASKS-414 Part B.2 (decision 401): a read-only line when the certificate's lot record, or a record above it, is
// on a hand hold. The hold changes only the lot record; this certificate's state, approval and sharing are unchanged.
function show_lot_hold_line(frm) {
    if (!frm.doc.batch_reference) return;
    frappe.call({
        method: "amb_w_tds.api.lot_hold.held_record_of",
        args: { lot: frm.doc.batch_reference },
        quiet: true,
        callback: (r) => {
            const line = r.message || {};
            if (!line.is_held) return;
            const tail = __("Its stock cannot leave until the hold is lifted. This certificate's state is not changed by the hold.");
            let text;
            if (!line.held) {
                // TASKS-419 (decision 417): held, but the user may not read the held record: no name
                text = __("This certificate's lot record, or a record above it, is on a hand hold.");
            } else if (line.held === frm.doc.batch_reference) {
                text = __("Lot record {0} is on a hand hold.", [frappe.utils.escape_html(line.held)]);
            } else {
                text = __("Lot record {0}, above this certificate's lot record {1}, is on a hand hold.", [frappe.utils.escape_html(line.held), frappe.utils.escape_html(frm.doc.batch_reference)]);
            }
            frm.dashboard.set_headline_alert(text + " " + tail, "orange");
        },
    });
}

// TASKS-428 item F.6 (decisions 474, 476): a certificate on a specification of type Receipt (AFRP-051) says plainly, in
// a permanent line, that it does not release the lot. The type is decided by the server
// (`amb_w_tds.receipt.form_specification_type`: "Receipt" only for the exact word), asked once per refresh.
function show_receipt_comment(frm) {
    if (!frm.doc.linked_tds) return;
    frappe.call({
        method: "amb_w_tds.receipt.form_specification_type",
        args: { specification: frm.doc.linked_tds },
        quiet: true,
        callback: (r) => {
            if (!r || r.message !== "Receipt") return;
            frm.dashboard.add_comment(
                __("This is a Receipt certificate (AFRP-051): it releases or rejects only the Container's move out of Powder Receiving. It does not release the lot and sets no quality status. Accepted = OK, Rejected = Not OK."),
                "blue",
                true
            );
        },
    });
}

// ============================================================
// TASKS-425 item D (decisions 442, 446): a warning with a mandatory reason before a release is withdrawn
// ============================================================
// When a workflow action is chosen the server is asked what it will do (`release_preview.for_action`: the kind is
// decided there, from the stored certificate and its workflow). For an action that takes a release away from a lot
// the dialog shows the certificate, the lot records that will change and what each becomes (the lot app's preview,
// as the server sends it) and asks a reason. With a reason the action is run by `release_preview.withdraw`, which
// carries it; the framework's own call is not made (it cannot carry a reason, and the server refuses a withdrawal
// without one on every path). Every other action goes on as before.
function release_action_prompt(frm) {
    const action = frm.selected_workflow_action;
    return new Promise((resolve) => {
        frappe.call({
            method: 'amb_w_tds.api.release_preview.for_action',
            args: { doctype: frm.doctype, name: frm.doc.name, action: action },
            callback: (r) => {
                const preview = r.message || {};
                if (preview.kind === 'withdrawal') {
                    // this dialog takes the action over: the promise is left unsettled, so the framework's call
                    // (`apply_workflow`, without a reason) is never made
                    frappe.dom.unfreeze();
                    frm.selected_workflow_action = null;
                    if (preview.not_allowed) {
                        // TASKS-426 item F.3 (decision 455): the user lacks the workflow's role or the permission
                        // the action needs. The server's sentence names the right; no reason is asked and nothing
                        // is run (the server would refuse it with the same sentence).
                        frappe.msgprint({ title: __('Not permitted'), indicator: 'red', message: frappe.utils.escape_html(preview.not_allowed) });
                        return;
                    }
                    ask_withdrawal_reason(frm, action, preview);
                    return;
                }
                if (preview.kind === 'approval') {
                    // TASKS-425 item E (decision 447): the final approval is confirmed first; Yes goes on
                    frappe.dom.unfreeze();
                    confirm_final_approval(frm, preview, resolve);
                    return;
                }
                resolve();
            },
            error: () => {
                // what the action does could not be read: it is not run
                frappe.dom.unfreeze();
                frm.selected_workflow_action = null;
            },
        });
    });
}

// "Passed", or "Passed (Inherited)" when the lot app names where the status comes from
function lot_status_text(status, source) {
    const esc = frappe.utils.escape_html;
    const text = esc(__(status || 'Pending'));
    return source ? text + ' (' + esc(__(source)) + ')' : text;
}

// The lines of the withdrawal dialog, as text (every name escaped). One line per lot record, in the order and with
// the values of the server's preview.
function withdrawal_lines(doctype, name, action, preview) {
    const esc = frappe.utils.escape_html;
    // TASKS-438 item E.5 (decision 528): what the action does to the lot record, in the server's words
    // (`certificate_rules.withdrawal_effect`): "takes the release away" only when this certificate released it
    const lines = [__('"{0}" on {1} {2}: {3}.', [__(action), __(doctype), esc(name), esc(preview.effect)])];
    const records = preview.records || [];
    if (preview.receipt) {
        // TASKS-428 item F.6: a Receipt certificate set no lot status; the effect above speaks of the Container
        lines.push(__('This is a Receipt certificate: it set no lot status, so no lot record changes. A reason is still required.'));
        if (!preview_refuses(preview)) {
            lines.push(__('Give the reason. It is kept on the certificate.'));
        }
        return lines;
    }
    if (!preview.lot) {
        lines.push(__('This certificate names no lot record: no lot record changes. A reason is still required.'));
    } else if (preview.refused) {
        lines.push(__('The lot app refuses this action for lot record {0}: {1}', [esc(preview.lot), esc(preview.refused)]));
    } else if (!preview.available) {
        lines.push(__('Lot record {0}: the records that will change cannot be listed here, because the lot app on this site does not provide the preview. The action itself is not changed by that.', [esc(preview.lot)]));
    } else {
        if (!records.length) {
            lines.push(__('No lot record changes.'));
        } else {
            lines.push(__('Lot records that will change:'));
        }
        records.forEach((row) => {
            if (row.from === row.to) {
                lines.push(__('Lot record {0} (level {1}): stays {2}; only what it records about this certificate is written.', [esc(row.record), esc(row.level), lot_status_text(row.to, row.source_to)]));
            } else {
                lines.push(__('Lot record {0} (level {1}): {2} becomes {3}.', [esc(row.record), esc(row.level), esc(__(row.from || 'Pending')), lot_status_text(row.to, row.source_to)]));
            }
        });
        if (preview.outcome) {
            lines.push(__('For the lot of this certificate: {0}.', [esc(preview.outcome)]));
        }
    }
    if (!preview_refuses(preview)) {
        lines.push(__('Give the reason. It is kept on the certificate and written into the history of each lot record that changes.'));
    }
    return lines;
}

// TASKS-433 item C.4 (decision 492): does the server's preview already say that the server will refuse the action?
// `not_allowed`: the user lacks the workflow's role, a permission or the right of a rule (`release_preview.not_allowed`);
// `refused`: the lot app refuses what the real call would refuse; `held_rows` (the final approval only): a row graded
// Held refuses the approval. Nothing else in the answer is a refusal: a lot app without the preview (`available`
// false) and a lot that does not change (`becomes` empty) leave the action possible.
function preview_refuses(preview) {
    if (!preview) return false;
    if (preview.not_allowed || preview.refused) return true;
    return preview.kind === 'approval' && (preview.held_rows || []).length > 0;
}

// What the preview says, and one button that closes it. No button of this dialog runs the action or calls the
// server; the action is dropped (the framework's own call is never made). The server's check stays the guard for
// every other way to ask.
function show_preview_refusal(frm, title, lines) {
    frm.selected_workflow_action = null;
    const refusal = new frappe.ui.Dialog({
        title: title,
        fields: [{ fieldtype: 'HTML', fieldname: 'what', options: lines.map((line) => '<p>' + line + '</p>').join('') }],
        primary_action_label: __('Close'),
        primary_action: () => refusal.hide(),
    });
    refusal.show();
}

// The longest reason the server takes (`certificate_rules.WITHDRAWAL_REASON_MAX`; it refuses a longer one, it does
// not cut it). A Small Text does not stop the typing at its `length`, so the dialog also says it before sending.
const WITHDRAWAL_REASON_MAX = 500;

// Review of TASKS-425 item D: the dialog is closed only when the server has carried the withdrawal out. When the
// server refuses (or cannot be reached) the dialog stays open with the reason as typed, and its button is given
// back. The page's freeze is the call's own (`freeze: true`): the framework sets and lifts it once per call,
// whether the call succeeds or fails.
function ask_withdrawal_reason(frm, action, preview) {
    const lines = withdrawal_lines(frm.doctype, frm.doc.name, action, preview);
    if (preview_refuses(preview)) {
        // TASKS-433 item C.4 (decision 492): no reason is asked and no button runs an action the server would refuse
        lines.push(__('The server would refuse this action, so it is not offered here. Nothing was changed.'));
        show_preview_refusal(frm, __('Withdraw the approval'), lines);
        return;
    }
    const d = new frappe.ui.Dialog({
        title: __('Withdraw the approval'),
        fields: [
            { fieldtype: 'HTML', fieldname: 'what', options: lines.map((line) => '<p>' + line + '</p>').join('') },
            { fieldtype: 'Small Text', fieldname: 'reason', label: __('Reason for the withdrawal'), reqd: 1, length: WITHDRAWAL_REASON_MAX },
        ],
        primary_action_label: __(action),
        primary_action: (values) => {
            const reason = ((values && values.reason) || '').trim();
            if (!reason) {
                frappe.msgprint(__('A reason is required.'));
                return;
            }
            // counted as the server keeps it: one line, the white space inside it collapsed
            const kept = reason.replace(/\s+/g, ' ');
            if (kept.length > WITHDRAWAL_REASON_MAX) {
                frappe.msgprint(__('The reason has {0} characters; at most {1} fit. Shorten the reason.', [kept.length, WITHDRAWAL_REASON_MAX]));
                return;
            }
            d.disable_primary_action();
            frappe.call({
                method: 'amb_w_tds.api.release_preview.withdraw',
                args: { doctype: frm.doctype, name: frm.doc.name, action: action, reason: reason },
                freeze: true,
                callback: () => {
                    d.hide();
                    frm.reload_doc();
                },
                // refused, or not reached: the dialog stays, with the reason as typed
                error: () => d.enable_primary_action(),
            });
        },
        secondary_action_label: __('Do not withdraw'),
        secondary_action: () => d.hide(),
    });
    d.show();
}

// ============================================================
// TASKS-425 item E (decision 447): a confirmation before the FINAL approval, and only there
// ============================================================
// The lines of the confirmation, as text (every name escaped): the certificate's product, its lot, the lot's item or
// items, and what the lot will become, all as the server sends them (`release_preview.approval`). A prompt only:
// the server's rules for the approval are what they were, and it may still refuse.
function approval_lines(doctype, name, preview) {
    const esc = frappe.utils.escape_html;
    const lines = [__('Final approval of {0} {1}.', [__(doctype), esc(name)])];
    if (preview.product && preview.product_name && preview.product_name !== preview.product) {
        lines.push(__('Product: {0} ({1})', [esc(preview.product), esc(preview.product_name)]));
    } else {
        lines.push(__('Product: {0}', [esc(preview.product || __('none'))]));
    }
    if (preview.refused && preview.refused_by === 'certificate') {
        // TASKS-438 item E.2 (decision 525): the server's own sentence (no filler recorded, or no stock Batch linked
        // to the lot record or below it); the approval is refused whoever approves, so nothing of the lot is shown
        lines.push(esc(preview.refused));
        return lines;
    }
    const held = preview.held_rows || [];
    const items = preview.lot_items || [];
    if (preview.receipt) {
        // TASKS-428 item F.6: a Receipt certificate sets no lot status; the server says what it does to the Container
        lines.push(__('Container: {0}', [esc(preview.lot || __('none'))]));
        if (held.length) {
            lines.push(__('Nothing changes on Container {0}: these rows are graded Held: {1}. The approval is refused while a row is Held.', [esc(preview.lot || ''), held.map(esc).join(', ')]));
        } else if (preview.effect) {
            lines.push(esc(preview.effect));
        }
        return lines;
    }
    if (!preview.lot) {
        lines.push(__('Lot: none. This certificate names no lot record.'));
        lines.push(__('No lot record changes.'));
        return lines;
    }
    lines.push(__('Lot: {0}', [esc(preview.lot)]));
    if (!items.length) {
        lines.push(__('Item of the lot: none is named on the lot record.'));
    } else if (items.length === 1) {
        lines.push(__('Item of the lot: {0}', [esc(items[0])]));
    } else {
        lines.push(__('Items of the lot: {0}', [items.map(esc).join(', ')]));
    }
    if (held.length) {
        lines.push(__('Nothing changes on lot {0}: these rows are graded Held: {1}. The approval is refused while a row is Held, and the lot stays as it is.', [esc(preview.lot), held.map(esc).join(', ')]));
    } else if (preview.refused) {
        lines.push(__('Nothing changes on lot {0}: the lot app refuses this approval: {1}', [esc(preview.lot), esc(preview.refused)]));
    } else if (!preview.available && preview.by_result) {
        lines.push(__('By the result of this certificate alone, lot {0} would become {1}. Other certificates of the lot and a hand hold are not counted here, because the lot app on this site does not provide the preview.', [esc(preview.lot), esc(__(preview.by_result))]));
    } else if (!preview.becomes) {
        lines.push(__('Nothing changes on lot {0}: the result of this certificate is {1}, which releases and fails no lot.', [esc(preview.lot), esc(__(preview.result || 'empty'))]));
    } else if (preview.becomes === 'Passed') {
        lines.push(__('Lot {0} will become Passed.', [esc(preview.lot)]));
    } else if (preview.becomes === 'Failed') {
        lines.push(__('Lot {0} will become Failed.', [esc(preview.lot)]));
    } else {
        lines.push(__('Lot {0} will be {1}.', [esc(preview.lot), esc(__(preview.becomes))]));
    }
    if (!held.length && preview.outcome && preview.becomes) {
        lines.push(__('In the words of the lot app: {0}.', [esc(preview.outcome)]));
    }
    return lines;
}

// Yes goes on with the framework's own action; No (or closing the question) runs nothing. No reason is asked.
// When the preview already refuses the approval (a row graded Held, or the lot app's refusal), the lines are shown
// with one button that closes them, and no Yes (TASKS-433 item C.4, decision 492).
function confirm_final_approval(frm, preview, go_on) {
    const lines = approval_lines(frm.doctype, frm.doc.name, preview);
    if (preview_refuses(preview)) {
        // TASKS-433 item C.4 (decision 492): no "Yes" for an approval the server would refuse; `go_on` is never called
        lines.push(__('The server would refuse this approval, so it is not offered here. Nothing was changed.'));
        show_preview_refusal(frm, __('Final approval'), lines);
        return;
    }
    lines.push(__('Approve it?'));
    frappe.confirm(
        lines.map((line) => '<p>' + line + '</p>').join(''),
        () => {
            frappe.dom.freeze();
            go_on();
        },
        () => {
            frm.selected_workflow_action = null;
        }
    );
}

// TASKS-425 item G.4 (decision 448): an Approved internal certificate cannot be renamed or deleted (the server
// refuses both: `ApprovedLock.before_rename`, `ApprovedLock.on_trash`), so the form's menu does not offer them. Only
// the two menu entries are taken out, on each refresh; the framework builds the menu again on the next refresh, so
// they are back once the certificate is rejected to Draft. The server's refusal stays the rule: a rename or a delete
// asked another way (the list view, the title's pencil, a keyboard shortcut, the API) is still refused there.
function hide_rename_and_delete_when_approved(frm) {
    if (frm.doc.__islocal || cint(frm.doc.docstatus) !== 0 || frm.doc.workflow_state !== 'Approved') {
        return;
    }
    if (!frm.page || !frm.page.menu) {
        return;
    }
    const hidden = [__('Rename'), __('Delete')];
    frm.page.menu.find('li').each(function() {
        const label = ($(this).find('.menu-item-label').text() || '').trim();
        if (hidden.includes(label)) {
            $(this).remove();
        }
    });
}
