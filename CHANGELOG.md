# Changelog

## 13.12.43 — 2026-12

**No migrate: no patch, no DocType, no fixture changed.** A backend restart (web + workers: Python code changed) and `bench --site <site> clear-cache` (the Spanish translations changed). No JavaScript changed, so no build. TASKS-448, item C.5 of the certificates app; commit `eabf2942`.

### Item C.5: the withdrawal sentence for a user who may not read the lot record says a reason is required (decision 582 a)
The refusal of a withdrawal without a reason (the save of a Reject and the cancel, on every path) tells a user who may not read the certificate's lot record, or when that record does not exist, "{0} {1} cannot be withdrawn without a reason. A reason is required, and the lot record {2} cannot be shown to your user." instead of 13.12.41's "{0} {1} cannot be withdrawn for a reason on lot record {2}, which your user may not read.", which said that a reason was needed only in its title. It is still the only message, with no fact of the lot record and no framework message beside it; the title stays "Reason required". A user who may read the lot record gets the full sentence, as before. The Spanish row replaces the old one. Tests: `tests/test_withdrawal_sentence_says_reason_448.py`.

### Item L.1 (TASKS-449): the Property Setter export filter leaves out the certificates' saved layouts (decision 588)
`hooks.py`'s Property Setter fixture filter gains `["name", "not in", _JSON_DECIDES_FIELD_ORDER_SETTERS]`: the field-order setters of COA AMB, COA AMB2 and TDS Product Specification, the DocTypes whose layout this app's JSON decides. A future `bench export-fixtures` on a site where someone saved one of those layouts cannot ship it again. The guard is by name, not on the property, so the field-order setters shipped for Frappe/ERPNext DocTypes stay exportable (decision 587). Nothing to install: it only changes what an export writes. Tests: `tests/test_export_filter_guard_449.py`.

## 13.12.42 — 2026-12

**`bench --site <site> migrate`, once.** The model sync re-imports COA AMB, COA AMB2 and COA Filler (their JSON changed: the two certificates' `field_order` now names every field, and three file stamps; no column, label or property changes). Then the one new `[post_model_sync]` patch, `amb_w_tds.patches.t447_drop_shipped_field_order_setters`, deletes the stored Property Setters `COA AMB-main-field_order` and `COA AMB2-main-field_order` if they exist and clears the two DocTypes' cache; it prints each deleted setter with the list it held, or "nothing to delete", and a second run deletes nothing. The fixture sync runs after it (`frappe/migrate.py`: `run_schema_updates`, then `post_schema_updates` with `sync_fixtures`) and no longer holds those two setters, so nothing writes them back. No Python code other than the patch, no JavaScript and no translation changed: no restart or build is needed for this version, and migrate clears the cache itself. TASKS-447, items J.1, J.2 and J.3; commits `8ea6e77` (J.1), `1baa3b0` (J.2), `3285bce` (J.3).

### Items J.1 and J.2: the certificates' layout is decided by their DocType JSON (decision 575)
The Property Setter fixture no longer ships `COA AMB-main-field_order` and `COA AMB2-main-field_order`. Their lists left out fields the certificates have since gained (`work_order`, `filled_by`, `fillers_since_draft`, `fillers`, and on COA AMB `signed_by`), and the fixture sync wrote them, by name, over a layout saved on the site with "Customize Form" at every migrate. `coa_amb.json` and `coa_amb2.json` now name every field in `field_order` (the six SPC fields were missing there, though already last in `fields`); "Filled By (all)" stands beside "Filled By" in Product Information. A layout saved with "Customize Form" from now on is the site's own setter, which no fixture holds, so later migrates keep it. Tests: `tests/test_drop_field_order_setters_patch_447.py`.

### Item J.3: COA Filler's file stamp
`coa_filler.json` carries the time of its last real change (2026-12-02 18:50:37) instead of a later one.

## 13.12.41 — 2026-12

**No migrate: no patch, no DocType, no fixture changed.** A backend restart (web + workers: Python code changed) and `bench --site <site> clear-cache` (the Spanish translations changed). No JavaScript changed, so no build. TASKS-446, items B.4, B.6 and B.7 of the certificates app; commits `838a4060` (B.4), `20b0e9de` (B.6), `2d6e8b03` (B.7).

### Item B.4: an unreadable source of a Duplicate answers as a missing one (decision 570)
`duplicate_coa` of COA AMB and COA AMB2 reads its source through the release previews' quiet read (`release_preview._certificate`). A source the user may not read and a source that does not exist get the same answer: a permission refusal with "{0} {1}: your user may not read this certificate, or it does not exist.", and nothing else in the response's message log. Nothing is copied, inserted or logged; a reader copies as before. Tests: `tests/test_duplicate_n5_real_framework_446.py`.

### Item B.6: the generic sentence for a user who may not read the lot record (decision 572)
The final approval's refusal for want of stock Batches (the approval itself and the preview's `refused`) and the refusal of a withdrawal without a reason (the save of a Reject and the cancel, on every path) tell a user who may not read the certificate's lot record, or when that record does not exist, only "{0} {1} cannot be approved for a reason on lot record {2}, which your user may not read." or "{0} {1} cannot be withdrawn for a reason on lot record {2}, which your user may not read.", with no fact of the lot record and no framework message beside it. A user who may read the lot record gets the full sentence, as before. Spanish rows. Tests: `tests/test_generic_refusals_for_non_readers_446.py`.

### Item B.7: the batch announcements list only lot records the user may read (decision 573 a)
`amb_w_tds.api.batch_api.get_running_batch_announcements` reads the lot records with the framework's permission-aware list query (`frappe.get_list`) instead of `frappe.get_all`; a user who may read no lot record gets an empty answer, with no message and no Error Log. `amb_w_tds.amb_w_tds.api.batch_api.get_running_batch_announcements` keeps an announcement that names a lot record only when the user may read that record. Nothing else in either answer changes. Neither method has a caller in this app's code; the Production Monitor widget calls the lot app's own method. Tests: `tests/test_widget_lists_only_readable_lots_446.py`.

## 13.12.40 — 2026-12

**No migrate: no patch, no DocType, no fixture changed.** A backend restart (web + workers: Python code changed) and `bench --site <site> clear-cache` (the two certificate form scripts and the Spanish translations changed). There is no 13.12.39 entry here: that number belongs to another branch (TASKS-428). TASKS-444, items A1, A2, N1 and N5; commits `4babfc44` (A2), `85dc2ae9` (N1), `9d4ad7e0` (A1 and N5), `d0abdb84` (A1 and N5, after the second read).

### Item A1: the release previews check read on the lot (decision 558)
The previews of a withdrawal and of the final approval (`release_preview.withdrawal`, `approval`) ask whether the user may read the lot record (`frappe.has_permission("Batch AMB", "read", lot)`). When the user may not, the answer carries one sentence, "Your user may not read lot record {0}, so this dialog cannot show what changes there.", and nothing read from the lot: no lot records, levels or statuses, no items of the lot, and the lot app is not asked. The certificate's own facts (its product, result, Held rows and its own refusal) are answered as before, and the server's refusals of the actions are unchanged. A lot record that does not exist gets the same sentence. The answer carries no framework message either: the permission message the framework prints for a user without role read on lot records, and the "not found" of a missing one, are taken back. Both forms show the sentence: the withdrawal dialog with the reason, the action's button and "Do not withdraw" as before; the final approval's question with Yes and No as before (Close only when a row is Held, as before). Spanish rows. Tests: `tests/test_previews_read_the_lot_444.py`, `tests/test_permission_messages_taken_back_444.py`.

### Item A2: the log_error title lint test passes again (decision 559)
The Error Log title of a failed preview is written as a literal (the one `PREVIEW_FAULT_TITLE` names), and the known-debt baseline of `coa_amb2.py` is lowered from 15 to 13, the count the scan measures. Test: `amb_w_tds/test_log_error_title.py`.

### Item N1: a copy checks read on its source (decision 560)
`duplicate_coa` of COA AMB and COA AMB2 asks read on the source certificate before anything is copied. A user who may not read it gets the framework's permission refusal, and nothing is returned, inserted or logged. Tests: `tests/test_copies_read_their_source_444.py`.

### Item N5: permission before "does not exist" (decision 560)
The four certificate calls of `release_preview` (`for_action`, `withdrawal`, `approval`, `withdraw`) answer a certificate name the user may not read and a name that does not exist the same way: a permission refusal with "{0} {1}: your user may not read this certificate, or it does not exist.", and nothing else in the response's message log (the framework's permission message and its "not found" are taken back; a message the response held before is kept). Spanish row. Tests: `tests/test_previews_read_the_lot_444.py`, `tests/test_permission_messages_taken_back_444.py`.

## 13.12.38 — 2026-12

**`bench --site <site> migrate`, once.** Frappe runs the `[pre_model_sync]` patches first, then the model sync, then the `[post_model_sync]` patches, and imports the fixtures only after that (`frappe/migrate.py`: `run_schema_updates`, then `post_schema_updates` with `sync_fixtures`). So the one new patch, `amb_w_tds.patches.t438_certificate_states` (in `[pre_model_sync]`), runs on the site's OLD schema before the DocType sync and before the certificate workflows are imported: it sets every certificate's state as ruled, each with one Comment, before the framework's `update_default_workflow_status` would set the empty ones silently at the workflow import. It prints its count query and its lists (certificate names only) first; with a count of 0 it writes nothing, and a second run finds 0. The model sync then writes the one DocType change of this version (the description of `COA Filler.role`; no column changes). No fixture record changed. Then a backend restart (web + workers: Python code changed) and `clear-cache` (the two certificate form scripts and the Spanish translations changed). TASKS-438, items E.1, E.2, E.5 and E.6; one commit each.

### Item E.1: the certificate states are set before the workflow import (decision 523)
The patch writes the state field only (`workflow_state_1` of COA AMB, `workflow_state` of COA AMB2), by an UPDATE that repeats its group's condition, and adds one Info Comment to each certificate it changes: "State set from <old> to <new> at the install (TASKS-438, decision 523); no release, no approval." (`(none)` for an empty state). `modified` is not moved, no Version is written, no lot record is read or written. The groups: a submitted COA AMB with no state, or with a state other than Certificate Shared, becomes Certificate Shared; a draft COA AMB marked Certificate Shared or Cancelled becomes Draft; a cancelled COA AMB with a state other than Cancelled (or none) becomes Cancelled; a draft COA AMB or COA AMB2 with no state becomes Draft. Two groups are listed only and not changed: a COA AMB2 Approved with no filler or no approver, and a COA AMB Certificate Shared with no filler or no approver. Every table and column is looked up first: on a site without `filled_by` (or `approved_by`) nothing of it was recorded, so the column is read as empty and every certificate of that type counts as having none; a site without a certificate table, or its state column, is not read for that type. The count query is in the patch's text, as a reader can run it read-only. Tests: `tests/test_certificate_states_patch_438.py`.

### Item E.2: the preview of the final approval says the two refusals (decision 525)
When the final approval would be refused whoever approves, because no filler is recorded on the certificate or because no stock Batch is linked to its lot record or below it (or Batch has no lot field), the preview answers with the server's own sentence and both forms show it with Close only (decision 492), and nothing of the lot. The sentence comes from the functions the approval itself reads (`no_filler_reason`, `lot_batches_or_reason`): one text. Tests: `tests/test_preview_learns_two_refusals_438.py`.

### Item E.5: truthful withdrawal texts; Discard only from Draft (decision 528)
A withdrawal (the Reject of an Approved certificate, the cancel of a shared COA AMB) says "it takes the release away from lot record …" only when this certificate released that record, as the lot app recorded it on the record (it names this certificate as the deciding one, with the status Passed, as its own certificate or under a hand hold). Otherwise it says that this certificate did not release the record and that the lot's status does not change, or names the status the record has from this certificate. The same function gives the refusal without a reason, the Comment that keeps the reason, the preview and the first line of the dialog on both forms; the dialog's title is now "Withdraw the approval", and the reason-required text of the withdrawal call names the certificate only. The alert "COA has been cancelled and batch status updated." is gone. **A Discard of a COA AMB or COA AMB2 is refused unless its stored state is Draft**, with one sentence (before, a draft in "Saved", "Auto Approved", a submitted state or no state could be discarded). Spanish rows for every new or changed sentence. Tests: `tests/test_truthful_withdrawal_texts_438.py`, `tests/test_discard_refused_425.py`.

### Item E.6: the release date in the share post; the role description (decisions 522, 529)
The app's share post gets a fifth paragraph, "Release date: …" ("Fecha de liberación: …"), the certificate's approval date in the site's date format, or "not recorded" when the certificate has none. The lot release and withdrawal posts get no date (the withdrawal post's own text was corrected by the review fix below). A site's own Raven share template is changed by hand (a site step). The description of `COA Filler.role` now reads "Every role this user held, at the first fill, of those the certificate's workflow names. Kept as text: it records that moment and exempts no one." Tests: `tests/test_release_date_and_role_description_438.py`, `tests/test_certificate_posts_427.py`.

### Review fixes
- Finding 1 (E.5, decision 528): the withdrawal's Raven post says "after the release by … was withdrawn" only when this certificate had released the lot record; otherwise "… was withdrawn. It had not released this lot record, so this withdrawal did not change its status." or, when the record's status came from this certificate without a release, "… the status <status> the record had from it was taken away." Decided by the same read as the Comment (`what_it_gave`, before the lot app writes; kept on the document by `keep_withdrawal_reason`) and sent to the job as plain values (`gave`, `gave_status`). Spanish rows. Tests: `tests/test_withdrawal_post_says_what_happened_438.py`.
- Finding 2 (E.1): a test now pins that a certificate type whose table has no state column is not read (the patch would otherwise stop the migrate with "Unknown column"); no code change. Tests: `tests/test_certificate_states_patch_438.py`.
- Finding 4 (E.1): the patch adds the Comment and counts a certificate as changed only when its UPDATE changed the row (the cursor's `rowcount`); a certificate changed or deleted between the select and the UPDATE gets no Comment and is printed as "not written". The docstring says so. Tests: `tests/test_certificate_states_patch_438.py`.
- Finding 5 (E.2): Spanish rows for the sentences the preview now shows: "{0} {1} cannot be approved: {2}", the no-filler reason, the two no-Batch reasons, and the title "Approval refused". Tests: `tests/test_preview_learns_two_refusals_438.py`.
- Finding 8: the `before_discard` docstring of the certificates (`coa_amb2.py`, `ApprovedLock`) states the rule of item E.5 (only a stored Draft is discarded); text only.

## 13.12.37 — 2026-12

**No migrate is needed for item D.2 alone:** no DocType, fixture or patch changed. Then a backend restart (web + workers: Python code changed). No form script or translation changed, so no `clear-cache` for this item. TASKS-437, item D.2; one commit.

### Item D.2: every workflow role held, on the filler row (decision 515)
A new row of "Filled By (all)" records in `role` every role the user held at the first fill, of those the certificate type's active workflow names, each once, in the order of the workflow's transition rows (not the order of the user's roles), joined by ", "; it stays empty when the user holds none of them. With the shipped workflows that order is Quality User, Quality Manager, Sales Manager, Marketing Manager on COA AMB (longest value "Quality User, Quality Manager, Sales Manager, Marketing Manager", 63 characters) and Quality User, Quality Manager on COA AMB2 (29 characters). The column holds 140 characters (a Data field without a length of its own); a value that would be longer, possible only with a site's own workflow that names many roles, is cut after the last whole role that fits and ends with ", …", so a fill never fails on it. Rows already written keep what they hold (one role, or none), and the patch `t433_fillers_to_rows` is unchanged (it writes no role). It is still a record: the rule stays per person, and a role in a row exempts nobody. The field's description on the form still says "The first role"; it is corrected with the next DocType change. Tests: `tests/test_filler_roles_all_437.py`, `tests/test_filler_table_433.py`.

## 13.12.36 — 2026-12

**`bench --site <site> migrate`, once:** it creates one new child DocType (`COA Filler`), adds two Table fields (`fillers`, on COA AMB and on COA AMB2) and four fields on TDS Settings (a section and three Data fields), and runs one patch (`amb_w_tds.patches.t433_fillers_to_rows`; its count query is in the patch's text, it prints the count first and with a count of 0 it writes nothing; on a site without the old columns it reads nothing and writes nothing). Then a backend restart (web + workers: new doc events in `hooks.py`, and the workers run the post job) and `clear-cache` (the two certificate form scripts and the Spanish translations changed). No fixture record changed. Install the code and the migrate together: until the migrate has run, a result or customers row saved by itself fails, because the row table does not exist yet. TASKS-433, items C.4, C.6, C.7, C.8 and C.10; each is one commit or a few.

### Item C.4: no "Yes" when the preview refuses (decision 492)
On both certificate forms, when the server's preview already refuses a final approval (a row graded Held, or the lot app's refusal) or a withdrawal, the dialog shows the refusal and one Close button: no Yes, and no reason is asked. The server's check stays the guard. Tests: `tests/test_no_yes_when_preview_refuses_node_433.py`.

### Item C.6: a Sales user may only share (decision 494)
A user who holds Sales Manager or Marketing Manager and none of the roles that the active COA AMB workflow gives a transition other than the share may do one thing to a customer certificate: share an Approved one, unchanged. Insert, amend, every other save, cancel, delete, discard and rename are refused, with this rule's one sentence wherever the framework's own permission check or an earlier rule of the certificate does not refuse first, and so is every write of one of the certificate's rows by itself; the workflow itself offers such a user no other action. The roles are read from the workflow at each judgement, not from a list in code. The built-in Administrator is exempt; a user who holds Sales Manager and System Manager but no Quality role is restricted. The rights themselves (Read, Write and Submit on COA AMB for the two roles) are a site step. Tests: `tests/test_sales_only_shares_433.py`, `tests/test_row_alone_sales_only_433.py`.

### Item C.7: the Raven settings are in TDS Settings (decision 495)
The Raven bot and the two channels of the certificates' posts are three fields of TDS Settings, in the section "Raven posts of the certificates": Raven Bot, Quality Channel and Share Channel (Data fields, so that the settings also work on a site without Raven; a channel is named by its ID, or by its channel name when one channel has it). **The three site_config keys `coa_raven_bot`, `coa_quality_raven_channel` and `coa_share_raven_channel` are no longer read:** a site that had set them types the same values into the three fields of TDS Settings, which carry the same names. A field left empty is still taken from the site's Raven Document Notification of COA AMB on Submit. A field that is filled with a value that names no bot or no channel gives no post and one log line that says so. Tests: `tests/test_certificate_posts_427.py`.

### Item C.8: the fillers are a table of users (decision 498)
"Filled By (all)" is now a read-only table on both certificates: one row per user, written at that user's first fill, with the first role the user held at that moment of those the workflow names, and the time. The rule stays per person: a user in the table, or the last filler, may not give the final approval or share, whatever roles the user holds; a role recorded in a row exempts nobody. The old text field `fillers_since_draft` is hidden and read-only, is never written again, and its stored ids are moved into rows by the patch `t433_fillers_to_rows`; an id that is still only in the old text keeps counting, by whole words. The table cannot be written by a caller: every save puts the stored rows back, and a row cannot be written by itself. A User who ever filled a certificate can no longer be deleted, only disabled (the framework refuses the delete because a row links to the User); a rename of the User renames the rows. Tests: `tests/test_filler_table_433.py`, `tests/test_filler_table_doctype_433.py`, `tests/test_fillers_to_rows_patch_433.py`, `tests/test_filler_list_census_433.py`.

### Item C.10: the workflows belong to the app (decision 497)
The README says that the two certificate workflows are shipped by the app and imported again at every migrate: a site's edit of them is lost at the next migrate, and a change goes through a ruling and a new version.

### Fixes after the review of TASKS-433
A row of a customer certificate saved, inserted, deleted, renamed, submitted, cancelled or discarded by itself is refused to the user who may only share, on every child table (the rule was asked on the certificate only). Nobody writes a row of a shared or cancelled certificate by itself, on either certificate type (saved by itself, a submitted row could be moved to another certificate or re-ordered, and rewritten by a cancel; the other path, a save of another document that names the row, is closed by the second fix below); a filler row is refused every such write in any state. A row saved by itself reads the stored filler rows under a lock, so two first fills at once no longer write two rows for one user. The patch never stops a migrate: a piece of an old list longer than 140 characters is not made a row and its certificate is named on a line of its own, and an amendment skips such a word of its original's old list; an id that differs from a User only in case is written with the User's own spelling and no longer listed as "no User of this site"; a text with "|" between ids is split there. The log line of a Raven field whose value names nothing says so and names the field, and such a value does not fall back to the site's notification. Spanish rows for the descriptions of the table, of its row and of the old field. Tests: `tests/test_row_alone_sales_only_433.py`, `tests/test_row_alone_once_settled_433.py`, `tests/test_filler_rows_read_under_lock_433.py`, `tests/test_spanish_of_the_round_433.py`.

After the second read: a save of any document never takes over a stored row of a COA AMB or COA AMB2, in any state of the certificate and for every user (a draft certificate, a Batch AMB, an SPC Batch Record, an Item, a specification or a Promotional Scheme saved with the name of a certificate's row in its own table moved that row out of the certificate); refused at a save, a submit, a save after submit and a cancel of those seven DocTypes, with one query per row DocType for named rows only. A row whose parenttype names a certificate in another case, with trailing spaces or an accent ("coa amb", "COA AMB "), which the database files under that certificate, is refused when sent by itself and judged as that certificate's row when stored. So a row cannot be moved to another document by either path; the one exception is server code that cancels or updates a submitted COA AMB, COA AMB2, SPC Batch Record or specification with `flags.ignore_validate` set, where the framework runs no event of the document before it writes the rows (a caller of the API cannot set that flag). Tests: `tests/test_parent_takes_no_certificate_row_433.py`, `tests/test_parenttype_as_the_database_compares_433.py`.

## 13.12.35 — 2026-12

**`bench --site <site> migrate`:** it imports the fixtures (the COA AMB workflow record, four Custom Fields on Item) and runs one patch (`amb_w_tds.patches.t427_fillers_one_per_line`; its count query is in the patch's text, and with a count of 0 it writes nothing). No DocType change. A backend restart (web + workers) and `clear-cache` (new doc events in `hooks.py`, new Spanish translations); no form script changed. TASKS-427, items B.1 to B.7; each is one commit or two. On a site that keeps custom permission rows for COA AMB, the roles that share need Read, Write and Submit there, given by hand in Role Permission Manager: the app ships no custom row.

### Item B.1: who shares (decisions 467, 478)
The share of a customer certificate (Approved, then "Submit for Sales Approval") no longer asks who drew the signature; that check stays on Quality's final approval. The server refuses the share to every user who filled the certificate (its last filler, or anyone on "Filled By (all)"), on every path that submits and for every role, the built-in Administrator included; the refusal names the share. Tests: `tests/test_who_shares_427.py`.

### Item B.2: both workflows shipped (decisions 481, 478)
`fixtures/workflow.json` carries the workflows of COA AMB and COA AMB2 as ruled. One row differed: the share now belongs to Sales Manager, Marketing Manager and Quality Manager (it was Quality User). A migrate replaces the site's workflow record of the same name whole, so a site's own edit of it does not survive the next migrate. Tests: `tests/test_workflow_fixtures_427.py`.

### Item B.3: Quality Manager on every cancel path (decision 463)
The cancel of a shared customer certificate needs the role Quality Manager whether or not it comes through the workflow: the workflow's Cancel, the reason call with or without an action, a plain cancel over the API, a bulk cancel, server code. Only the built-in Administrator (the user, not the role, and not System Manager) is exempt; the reason stays mandatory for everybody. Tests: `tests/test_cancel_role_427.py`.

### Item B.4: no result row without a parameter (decision 468)
A save of either certificate with a result row that has no parameter is refused with one sentence that names the rows by number; a row saved by itself is refused too. Title rows, the share and the Reject of an Approved certificate are not judged. Tests: `tests/test_result_rows_427.py`.

### Item B.5: the Item's last-certificate fields (decision 469)
Item gets a collapsed section with three read-only fields: the date, the result and the name of the customer certificate approved last for it. The final approval writes them; a Reject or a cancel puts back the newest other approved certificate of that Item, or empties them. The write saves no Item: no Version row, the Item's timestamp does not move, and no Error Log at a cancel. Tests: `tests/test_item_last_certificate_427.py`.

The four entries (the section and the three fields) are shipped twice: in `fixtures/custom_field.json` and in a file of their own, `fixtures/custom_field_item_last_coa.json`. A migrate gives up `custom_field.json` whole at its first entry whose DocType the site lacks (its log then says "Skipping fixture syncing from the file custom_field.json. Reason: DocType … not found"), and the four entries are its last ones; the small file names only Item and COA AMB, so they arrive on every site. `bench export-fixtures` rewrites `custom_field.json` (the four entries with it) and never writes or deletes the small file. After the migrate, check read-only that the four fields exist: ``select fieldname from `tabCustom Field` where dt = 'Item' and fieldname like 'last_coa%'`` returns 4 rows (`last_coa_section`, `last_coa_date`, `last_coa_result`, `last_coa_reference`); with fewer, item B.5 does nothing on that site and says nothing. Tests: `tests/test_item_fields_own_fixture_427.py`.

### Item B.6: Raven posts (decision 470)
The share post shows the certificate, the product's code and name, the lot record and the result. A short post follows each lot release and each withdrawal by a certificate: the lot, its new status, the certificate and who acted as a role, never a name. The bot and the channels come from the site's configuration keys (`coa_raven_bot`, `coa_quality_raven_channel`, `coa_share_raven_channel`; read until 13.12.36, which reads three fields of TDS Settings instead) or from the site's own Raven notification of COA AMB; none is typed into code. While that notification is enabled the app sends no share post of its own. A post is queued after the commit and never blocks a release; a site without Raven sends nothing. Tests: `tests/test_certificate_posts_427.py`.

### Item B.7: two small fixes (decision 471)
"Filled By (all)" is stored one user id per line at every write; the patch splits stored values that hold two ids on one line, against the site's users and never by guessing, and names the certificates it leaves. A save that skips validation no longer writes the version line "TDS Sequence number from 1 to 1". Tests: `tests/test_fillers_one_per_line_427.py`, `tests/test_no_version_row_without_change_427.py`.

### Fixes after the review of TASKS-427
A save of an Item never changes its three last-certificate fields (a new `before_validate` doc event of Item puts the stored values back, so a form opened before an approval or a cancel cannot save the old ones); the final approval reads the filler list as the share does (another case, a "|" or two ids run together no longer let a filler approve); the `on_trash` event of item B.5 is removed, since an Approved certificate cannot be deleted; the patch's summary says which values its count does not see; one description corrected.

### Fixes after the site run of TASKS-427
The share's check against the customers' specifications no longer asks the sharer for Read on Customer-Specific Specification (a Sales Manager or Marketing Manager with Read, Write and Submit on COA AMB can share); the Item's four last-certificate entries also ship in a fixture file of their own (see item B.5 for the check after the migrate); the log line of a Raven post that is not sent is written at the default log level (in `logs/amb_w_tds.certificate_posts.log`, as an ERROR line; no Error Log row).

## 13.12.34 — 2026-12

**One DocType permission row changed (COA AMB): `bench --site <site> migrate`.** No patch, no fixture record, no schema change. A backend restart (web + workers), `clear-cache`, and the assets (the two certificate form scripts and the Spanish translations changed). TASKS-426, items A, F and H.1; each is one commit. Item A (the public page) and item H.1 need no migrate and can be installed without the others.

### Item A: the public QR page says nothing about the approver (decision 449)
- The "released" block of `/cv` ended with a fixed approver line. It now ends at the status: the heading, the product's name, the certificate number and "Status: Released", then the note about the PDF. No name, no title and no role of whoever approved is printed, and the token lookup reads no such field.
- No other block of the page named a person. The lines that name the company (the heading of the released block and the two lines of the "no matching certificate" block) are not ruled and are unchanged.
- Tests: `tests/test_qr_lookup_425.py`.

### Item F: who cancels a shared customer certificate (decision 455)
- **Quality Manager holds Cancel on COA AMB** in the DocType's own permissions, so the workflow's "Cancel" (given to Quality Manager) and the permission agree. Nothing else of the three rows changed.
- **What this reaches:** a site where COA AMB has no custom permission rows gets the right at migrate. **What it does not reach:** a site whose Role Permission Manager holds custom rows for COA AMB; they replace the DocType's rows there, and the app ships no custom row for COA AMB (one shipped row would, on a site without rows of its own, become the certificate's only permission). On such a site the right is given by hand in Role Permission Manager: role Quality Manager, level 0, Cancel.
- **The reason stays mandatory** (decision 446): with the right, a cancel without a reason is refused as before.
- **A missing right is named, not a bare permission error.** `release_preview.for_action` now answers, for an action that takes a release away, `not_allowed`: nothing, or one sentence that names the right the user lacks: the workflow's role ("... the workflow gives the action Cancel to the role Quality Manager, and your user does not hold it ...") or the permission of the certificate type ("... your user does not hold the Cancel permission on COA AMB, which this action needs ... A System Manager can give it to your role in Role Permission Manager."). The forms of COA AMB and COA AMB2 then show the sentence and open no reason dialog. `release_preview.withdraw` refuses with the same sentence, before a reason is judged. For the Reject of an Approved certificate the permission asked is Write.
- It gives no right and takes none: the framework's own checks run as before.
- Tests: `tests/test_who_cancels_shared_certificate_426.py`.

### Item H.1: the approval confirmation shows the product's name
- `release_preview.approval` answered `product_name` from the certificate's own `item_name`, a copy fetched from its specification, which is empty where the specification carries none; the confirmation then showed the code only. The name is now read from the Item of the certificate's product (`Item.item_name`); the certificate's copy is used only when the Item gives none. The forms print "Product: code (name)" as before.
- Tests: `tests/test_final_approval_confirmation_425.py`.

### Fixes after the review of TASKS-426 (no version change)
Code and tests only: no DocType change, no patch, no fixture; the install steps of 13.12.34 above are unchanged. Three commits (item F, the plain cancel, the page's tests).
- **Item F, a cancel needs Write and then Cancel.** The framework's cancel is a save: it asks Write first, then Cancel. `release_preview.not_allowed` asked Cancel only, so a user with Cancel and without Write saw the reason dialog, typed a reason and was then refused by the framework's own message. It now asks both, in the framework's order, for the workflow's Cancel and for a plain cancel, and names the first one missing. The Reject of an Approved certificate asks Write, as before.
- **Item F, the right is judged before the lot preview.** For a user who is refused, `for_action` answers the certificate's type and name, the kind, the action and the sentence; the lot app's preview is not run and no lot record is listed.
- **Item F, the thrown sentence is escaped** in `release_preview.withdraw` (the forms escape the answer of `for_action` themselves).
- **The plain cancel (13.12.33, `withdraw` without an action) sets the workflow's cancelled state before the cancel**, not by a second write after it: the cancel's own update writes the state, the cancel's Version shows it beside the docstatus, and a "Workflow" comment with the state follows, as after the workflow's own Cancel. Nothing is set where the workflow has several cancelled states or none, where the state is already right, or where the certificate type has no state field. Who may cancel is not changed: a plain cancel still asks no workflow role (not ruled).
- **Tests added:** a System Manager alone is told the workflow's role by `for_action` (Cancel, and the Reject on both types); the three permission rows of COA AMB compared whole; the role matched for the stored state only; the order of the plain cancel; all the text of each block of `/cv`.

### Fix after the scratch-site run of TASKS-426 (no version change)
Code and tests only; the install steps of 13.12.34 above are unchanged (a backend restart is enough for this fix; no asset changed).
- **Item F, the "Not permitted" sentence is now seen.** In a browser the sentence never showed: a box titled "Message" with nothing in it took its place. `release_preview.not_allowed` asked the right with the document's own `has_permission`, and for a user who is refused the framework then adds a message of its own to the answer (an empty one here); the desk shows the server's messages after the form's call and empties the message box first, so the form's sentence was lost. The right is now asked of the same framework function without its message (`frappe.permissions.has_permission(..., print_logs=False)`, in `release_preview.holds`): the same role permissions, owner rule, user permissions and shares, the same answer. `for_action` answers with no server message; the refusal of `withdraw` carries its one sentence and no empty message beside it. The read check of the two calls is the framework's own, as before.
- Tests: `tests/test_who_cancels_shared_certificate_426.py` (the stand-in now prints as the framework does; the forms' message box under node).

### The withdrawn page names no issuer by name (TASKS-425 item F, after its scratch-site run)
- The "withdrawn" block of `/cv` ends with "Ask the issuer for the certificate in force." The earlier sentence named the company there. This change was made after 13.12.33 and had no changelog line and no test until now.
- Tests: `tests/test_qr_lookup_425.py` now compares all the text of each of the page's four blocks (released, withdrawn, not yet released, no match), tags taken out.

## 13.12.33 — 2026-11

**Code only; no DocType change, no patch, no fixture, no migrate.** A backend restart (web + workers), `bench --site <site> clear-cache`, and the assets (the two certificate form scripts changed). Fixes after the review of TASKS-425; each is one commit and names the item of 13.12.31 or 13.12.32 it belongs to. The fix of item G.1 needs 13.12.32; the others apply on 13.12.31 without it.

### Item D (13.12.31): an Approved certificate is not discarded
- The framework's Discard (the form's "Discard", `frappe.desk.form.save.discard`, `Document.discard`) sets docstatus 2 by a direct write on a docstatus-0 document and runs `before_discard` and `on_discard` only: no validate, no cancel hook. An Approved certificate is at docstatus 0 on both types, so anyone with write could discard it: no reason, the lot's release not withdrawn, the Approved lock not asked, and the certificate then deletable.
- Now refused in `before_discard` of both certificates (`certificate_rules.refuse_discard`), judged on the stored state, for every role: **Approved** ("... is Approved: it cannot be discarded. A Quality Manager must Reject it to Draft first, with a reason."), and **Validated** and **Pending Supervisor** (the approval chain: the workflow's way back to Draft is role-checked, the Discard is not).
- **Discarded as before:** a Draft, a certificate without a state, and the two states no transition enters (Saved, Auto Approved). Nothing was released or approved there.
- Tests: `tests/test_discard_refused_425.py`.

### Item G.1 (13.12.32): every grade row of the specification must be on the certificate
- The check could be sidestepped: an unmarked certificate row with no row of its name in the specification was not judged, and a row of the specification that the certificate did not carry was not judged. So a grade row renamed, left without a name, deleted or turned into a title row passed Review and the final approval.
- Now a name that stands N times as a grade row in the specification must stand N times as a marked test row on the certificate; each one that lacks is told in the same refusal: "a grade row of the specification is not on the certificate: <names>". A row that is there unmarked is told once, as before.
- **Unchanged:** a row of the specification that is NOT a grade row may be omitted on the certificate. Other saves than Review and the final approval are not judged.
- **For ruling:** whether a certificate may omit a grade row of its specification. Built: refused. A certificate stored before this version that lacks one is refused at its next Review or final approval; "Load TDS Parameters" brings the rows back (it clears entered results).
- This replaces the sentence of 13.12.32 "A row of the specification that the certificate does not carry is not judged by this rule": it now holds for rows that are not grade rows only.
- Tests: `tests/test_grade_mark_check_425.py`.

### Items D and E (13.12.31): two points of the forms
- **The typed reason is not lost.** The withdrawal dialog was closed before the server answered, so a refusal lost the reason. It is now closed only when the withdrawal was carried out; on a refusal it stays open with the reason as typed. The reason field carries the server's limit (500), and a longer reason is said in the dialog instead of being sent.
- **A fault of the lot app's preview does not stop the action.** `release_preview` caught a refusal of the lot app only; any other fault of its preview stopped every final approval and every Reject from the form. Such a fault is now written to the Error Log under the title "Certificate release preview failed" and the dialog is told that there is no preview: it says that the records cannot be listed and still asks the reason, or the confirmation. The server's rules are unchanged: a withdrawal without a reason is refused as before.
- Tests: `tests/test_withdrawal_reason_425.py`, `tests/test_final_approval_confirmation_425.py`.

### Item F (13.12.31): the guest page escapes what it prints
- `/cv` is open to guests and the framework's templates do not escape by themselves. The number printed by the "withdrawn" block, and the number and the product name printed by the other blocks, are now escaped. The line of the "released" block that names a fixed approver is not changed (not in this task).
- Tests: `tests/test_qr_lookup_425.py`.
- **Item D, from the scratch-site run:** `release_preview.withdraw` without an action (a plain cancel of a shared customer certificate, with its reason) now also writes the workflow's cancelled state, so the cancelled certificate no longer reads "Certificate Shared"; who may cancel is unchanged. The Discard refusal of a certificate in the approval chain names the real way back (Return for correction from Pending Supervisor; a Validated certificate goes on first).

## 13.12.32 — 2026-11

**Code only; no DocType change, no patch, no fixture, no migrate.** A backend restart (web + workers) and `bench --site <site> clear-cache`. On top of the grade rows of 13.12.30; on its own commit, so it can be held back: 13.12.31 can be installed without it.

### Item G.1: the grade mark is checked by the server (TASKS-425, decision 448)
- **At Review (the save that takes a certificate into Validated) and at the final approval**, on COA AMB and COA AMB2 (`certificate_rules.refuse_grade_marks_that_differ`): a Numeric row marked as a grade row is refused, with the rows named; and each row's grade mark must equal the mark of the same row in the certificate's specification, else the save is refused with the rows named and what differs. Other saves are not judged, so a Draft can be saved while it is corrected.
- **The same row:** the certificate row's `parameter_name` is the specification row's `specification` (its parameter), as the forms copy it. A name that stands more than once is matched in its order. Title rows are no tests. A certificate row that the specification does not have: marked as a grade row it is refused, unmarked it is not judged. A row of the specification that the certificate does not carry is not judged by this rule.
- **A certificate stored before this version** with a mark that differs is refused at its next Review or final approval; "Load TDS Parameters" on the form brings the marks back (it clears entered results).
- **Server paths that build certificate rows from a specification:** none runs. The one block that would (`sync_from_tds` of both certificates, which reads an attribute no specification has) now copies the mark, for the day it is revived. `duplicate_coa` copies from a certificate and keeps the mark (13.12.30).
- Tests: `tests/test_grade_mark_check_425.py`.

## 13.12.31 — 2026-11

**Code only; no DocType change, no patch, no fixture, no migrate.** A backend restart (web + workers), `bench --site <site> clear-cache`, and the assets (the two certificate form scripts changed). Second round after the TEST rehearsal (TASKS-425); each item is one commit and can be held back, except that item E needs item D. Items D and E go with amb_w_spc of the same task (its `preview_withdrawal`, `preview_approval` and the `reason` of `certificate_withdrawn`); with an older amb_w_spc they still work, as said below.

### Item F: the QR scan shows the certificate in force (TASKS-425, decision 435)
- An amendment keeps its original's token, so one token can be carried by a cancelled original and its amendments. The public page `/cv` used to take whichever row the database returned first, and to open its shared PDF whatever its docstatus.
- Now (`coa_qr.certificate_for_token`): the certificate that is not cancelled; of several, a shared one before a draft, then the newest (the newest amendment). **A PDF is opened for a shared certificate only.**
- **When every certificate of the token is cancelled** the page says "Certificate withdrawn", names the number and opens no PDF (the safer of the two; before, the PDF of a cancelled certificate opened like that of one in force). An amendment still in Draft shows "not yet released".
- Tests: `tests/test_qr_lookup_425.py`.

### Item G.2: the Work Order follows the lot (TASKS-425, decision 448)
- When a certificate's lot changes (another lot, a lot where there was none, a new certificate that names a lot, or the lot taken away), its Work Order is set from the new lot and **emptied when the new lot names none** (`certificate_rules.follow_lot`; the forms' `batch_reference` handler does the same before the save). Before, a lot without a Work Order left the field as it was.
- A save that does not change the lot does not empty a stored Work Order. A certificate stored before this version with the Work Order of a lot it no longer names keeps it until its lot is changed again.
- Tests: `tests/test_work_order_follows_lot_425.py`.

### Item G.4: two display defects (TASKS-425, decision 448)
- The cancel of a COA AMB no longer writes an Error Log: `on_cancel` no longer calls `revert_product_quality_status`, whose write of three Item fields that exist on no site failed at every cancel. The method stays (as the two after-share steps, decision 341).
- On an Approved COA AMB2 the form's menu no longer offers "Rename" and "Delete". The server's refusal of both stays the rule (a rename by the title's pencil, the list view, a shortcut or the API is still refused there).
- Tests: `tests/test_cancel_log_and_approved_menu_425.py`.

### Item D: a warning with a mandatory reason before a release is withdrawn (TASKS-425, decisions 442 and 446)
- **The actions that take a release away from a lot:** "Reject" from Approved on COA AMB2; "Reject" from Approved on COA AMB; "Cancel" from Certificate Shared on COA AMB (and a plain cancel of a submitted COA AMB); and any plain save that takes an Approved certificate to another state without submitting it.
- **The server refuses each of them without a reason**, for every role, on every path: the form, the workflow's endpoint called directly, a plain save, a save that skips `validate`, a cancel. Also when the certificate names no lot (no lot record changes; the text says so).
- **How the reason reaches the server:** it is no field of the certificate. It is given for one certificate for one call by the new whitelisted `amb_w_tds.api.release_preview.withdraw(doctype, name, action, reason)`, which runs the framework's own workflow action (same role and transition checks). The two forms call it; code and API callers call it too.
- **Where it is kept:** on the certificate as an Info Comment in its timeline, and in the history row of each lot record the withdrawal writes (passed to amb_w_spc as `reason=`). One line, at most 500 characters (longer is refused, not cut).
- **The dialog:** the certificate, the lot records that will change and what each becomes, as amb_w_spc's `preview_withdrawal` answers, then the reason (mandatory). English, with Spanish in `translations/es.csv`.
- **With an amb_w_spc older than this task:** the dialog says that the records cannot be listed and still asks the reason; the withdrawal is carried out; the reason is kept on the certificate and an orange notice says that the lot's history does not carry it.
- Tests: `tests/test_withdrawal_reason_425.py`.

### Item E: a confirmation before the final approval (TASKS-425, decision 447)
- Only at the final approval (the action that takes a certificate to Approved), on both certificates: the product, the lot, the lot's item or items, and what the lot will become (Passed, Failed, Hold; nothing when a row is Held, the result maps to no lot status, or no lot is named), from amb_w_spc's `preview_approval`. Yes or No; no reason.
- A prompt only: the server's rules for the approval are unchanged.
- With an amb_w_spc older than this task the text says what this certificate's result alone would give, and that other certificates and a hand hold are not counted.
- Tests: `tests/test_final_approval_confirmation_425.py`.

## 13.12.30 — 2026-11

**One DocType JSON (`coa_quality_test_parameter.json`), one Custom Field in the fixture, one new hook, one new translations file.** **`bench migrate` is needed**: it adds two columns to the certificate row table (`grade`, `is_grade`) and one to the specification row table (`custom_is_grade_row`, a Custom Field on ERPNext's `Item Quality Inspection Parameter`). No data patch: no stored row is changed, every stored row has `is_grade` 0 and is judged as before. Then a backend restart and `bench --site <site> clear-cache`. On its own commits: 13.12.29 can be installed without it.

### Item E: grade rows (TASKS-422, decisions 430 and 432)
- **A row of the specification can be marked "Grade Row"** (`custom_is_grade_row`). Such a row has no numeric limits: a save of the specification with a grade row that is Numeric, has a minimum, a maximum or a formula, or is a title row, is refused with the row named (`certificate_rules.refuse_limits_on_grade_rows`, a `validate` doc_event). Other rows and specifications without grade rows are not judged.
- **On the certificate a grade row shows a dropdown "Grade"** instead of "Actual Result". Stored: `Accepted`, `Held`, `Rejected`. Shown in Spanish as "Aceptado", "Retenido", "Rechazado" through the app's new `translations/es.csv`; no rule reads a translated word. The mark is copied from the specification row when the parameters are loaded (both forms).
- **Judged on the server** (`certificate_rules.grade_status`, both controllers): Accepted is Pass, Rejected is Fail, Held gives the row the new status "Held", no grade is Pending (not tested). The row's limits and anything in its result are not read. A change of a grade is a change of the results (its changer becomes the filler).
- **While a row is Held (decision 432):** the final approval is refused with the rows named; Review and Approve (Quality) pass; nothing is written to the lot, which stays Pending. The overall result shows Fail when another row fails, else **Partial** with compliance **Under Review**; the pass percentage counts a Held row as tested and not as passed.
- **Both certificate types**, because they share the row DocType and the rule: a specification with grade rows is judged the same way on either. The print formats are not changed (they belong to another app): a grade row prints with an empty result until they read `grade`.
- At the share of a COA AMB a grade row must carry its grade, as another row must carry its result.
- Not run on a form: the dropdown's place in the grid and the per-row `depends_on` were read, not seen.
- Tests: `tests/test_grade_rows_422.py`.
- `duplicate_coa` (both certificates) keeps a copied row's grade mark and copies no grade: the copy's grade rows stay grade rows and start ungraded (review of TASKS-422, finding 3).

## 13.12.29 — 2026-11

**Code only; no DocType change, no patch, no fixture, no migrate.** A backend restart (web + workers) and `bench --site <site> clear-cache`. Findings of the TEST rehearsal (TASKS-422); each item is one commit and can be held back.

### Item A: the amendment of a cancelled certificate can be saved (TASKS-422)
- **Its own number.** A certificate made by Amend takes its number from its own name (`<original>-1`), whatever the copy carried (`certificate_rules.set_number`, called by `set_coa_number` of COA AMB and COA AMB2). Before, an amendment was the one case that kept the copied number, and the unique check on "COA Number" refused the save. The framework's Amend copies every field, "no copy" ones included, so the mark on the field changed nothing. A stored certificate keeps its number; a new certificate that is no amendment keeps the number it was sent with, else takes its name (as before).
- **It starts unapproved.** On a new amendment the signature (`autorizacion`), "Approved By", the approval date and (COA AMB) the signer are emptied on the server (`certificate_rules.start_amendment`, in `before_validate`, so also when `validate` is skipped). The approver of the amendment draws the signature again.
- **It starts in the workflow's first state.** The copy also carries the state of the cancelled original ("Cancelled"); the framework's workflow check refuses a new document in that state as soon as the number no longer stops the save. The state is emptied on a new amendment and the framework writes the first state (Draft). Read in the framework's code and run in a DB-free test with the two workflow fixtures; **not run on a site**.
- **The fillers list is as ruled (decision 349):** an amendment starts from its original's stored list; whoever filled the original cannot give the final approval of the amendment.
- COA AMB2: the same rules (the functions are shared). An amend path exists for it only from a certificate that was submitted before 13.12.15 and then cancelled; nothing of that type has been submitted since (decision 129).
- Not changed: the amendment of a COA AMB still carries its original's `qr_token` (see the task's reply).
- Tests: `tests/test_amendment_of_cancelled_422.py`.

### Item C: lot and product must agree (TASKS-422, decision 431)
- **A certificate names a lot only when the lot's item is the certificate's product or of the same template** (the same Item; one the template of the other; both variants of one template: Item `variant_of`). Otherwise the save is refused, with the lot, its item and the product named (`certificate_rules.refuse_lot_of_another_product`, COA AMB and COA AMB2). Before, a difference was only shown, and the approval of a certificate of one item released a lot of another.
- **Every save, so every workflow step:** Review, Approve (Quality), the final approval and the share are saves, so a certificate stored before this version cannot go on on a lot of another product. One save is not judged: the one that takes a stored certificate back to Draft (Reject, Return for correction, Reopen), which is the way to withdraw a release and to reach the state where lot and product can be corrected.
- **The lot's item** is read from BOTH of the lot record's item fields: `current_item_code` (what the lot app reads first) and `item_to_manufacture` (the production item of its Work Order, fetched again on every save of the record; what the lot picker shows). Either one alone is the lot's item; a record whose two items are not of one template is refused, naming both fields (it is not guessed which is its item); a record with neither is refused. The record's `item_code` ("Item Code" in its specification section) is not read: it is fetched from the record's specification and is empty on a record without one.
- **A lot record that names no item is refused** (the safer of the two: allowed, any product could be certified on it and released by its approval).
- The orange "Lot and product differ" notice stays for two items of one template.
- Tests: `tests/test_lot_and_product_agree_422.py`; `tests/test_certificate_links_b2.py` (two tests now use two variants of one template; the stand-in lots carry an item).

### Item D1: no version line "TDS Sequence number from 1 to 1" on a save that changes nothing (TASKS-422)
- Cause: on both certificates `tds_sequence` is a Data field fetched from the specification's `tds_sequence`, an Int. On every save of a draft the framework fetches it again and leaves the integer on the document, over the stored text; its version comparison finds the text "1" and the integer 1 unequal and records a change. (Both certificate types, not only the internal one.)
- Fix: in `validate`, a number in a fetched text field of the certificate becomes its text, which is what the database stores (`certificate_rules.keep_fetched_text_as_text`). No DocType change: the field stays Data. Version lines already written stay.
- Tests: `tests/test_no_version_row_without_change_422.py` (the framework's own `get_diff` run on the saved values).

## 13.12.28 — 2026-11

**One endpoint and two form scripts; no DocType change, no migrate.** Restart, `bench --site <site> clear-cache`, assets.

### Decision 417 (TASKS-419)
- `amb_w_tds.api.lot_hold.held_record_of(lot)` now answers `{"is_held", "held"}`: it always says whether the certificate's lot record (or a record above it) is on a hand hold, and names the held record only when the user may read that record. amb_w_spc's `lot_quality.hold_line` decides, record by record; this endpoint no longer gates on reading the lot, and never raises a permission error. With an amb_w_spc from before TASKS-419 it falls back to `held_record` (a name or nothing). The two certificate forms show a nameless line ("This certificate's lot record, or a record above it, is on a hand hold.") when there is no name. **Goes with amb_w_spc of the same task** (an older form script reads the old answer shape).
- Tests: `tests/test_lot_hold_line_414.py`.

## 13.12.27 — 2026-11

**Form scripts and one read-only endpoint; no DocType change, no migrate.** A backend restart and `bench --site <site> clear-cache` (and the assets, for the two form scripts).

### Decision 401 (TASKS-414 Part B.2)
- **"Lot is on a hand hold" on COA AMB and COA AMB2.** When the certificate's lot record, or a record above it, is on a hand hold (amb_w_spc's Quality Hold), the form shows a read-only orange line naming the held record and saying that the certificate's state is not changed by the hold. New whitelisted `amb_w_tds.api.lot_hold.held_record_of(lot)`: it asks amb_w_spc's `lot_quality.held_record`, looked up when called, and answers nothing when amb_w_spc is not installed (or has no such function) or the user may not read the lot record. Writes nothing.
- Tests: `tests/test_lot_hold_line_414.py`.

## 13.12.26 — 2026-11

**Two DocType JSONs (`coa_amb.json`, `coa_amb2.json`).** **`bench migrate` is needed** (the two DocTypes are synced; no new column), then a backend restart and `bench --site <site> clear-cache`.

### Decisions 352 and 354 (TASKS-398)
- **No Duplicate on the certificate forms (decision 352).** Both DocTypes set "Hide Copy" (`allow_copy` 1), so the form's Duplicate menu item (Shift+D) is gone. A correction goes through Amend (decision 349), which is a separate action and is unaffected. The whitelisted `duplicate_coa` of each controller is not called by any form script; a caller of it over the API is accepted as known.
- **Text fixed (decision 354).** The description of "Filled By (all)" says an amendment starts from its original's stored list and filler and a duplicate starts empty. The 13.12.25 line on `amended_from` now says what the code does.
- Tests: `tests/test_amend_keeps_fillers_and_variant_sales_397.py` (the two settings and the description pinned).
## 13.12.25 — 2026-11

**Code and one new hook (Item `before_insert`).** **No `bench migrate`** (no DocType, field, patch or fixture changed): a backend restart (web + workers, so the new hook is loaded) and `bench --site <site> clear-cache`. Same amb_w_spc as 13.12.23; this version asks nothing new of it. Item Variant Settings is not changed.

### An Amend keeps the filler list (TASKS-397, decision 349; amends 340)
- A certificate made by **Amend** (`amended_from` set; COA AMB and COA AMB2) now starts "Filled By (all)" (`fillers_since_draft`) with its original's stored list, with the original's stored `filled_by` added; then its maker is added when the insert fills it (it carries test rows), as for any new certificate. So whoever entered the original's values stays barred from approving the amendment (337 / 340), and the list keeps growing as before. Before, an amendment started empty, and the original filler could approve the amended certificate once another person had amended it.
- The original is read from the database (`frappe.db.get_value` of the same DocType, the two fields as stored), never from the form, so a copied or typed value is replaced. When the original cannot be read the save is refused ("… is an amendment of …, which cannot be read, so it is not known who filled it"), rather than start an empty list.
- `amended_from` is the framework's field (read-only, no copy, set by Amend); the framework refuses in the same insert an amendment whose original is not cancelled. The framework does not check that the cancelled certificate named is the one being amended (read-only holds in the form only): an insert over the API naming an unrelated cancelled certificate starts from that one's fillers, so it is no weaker than a Duplicate (which starts empty), and the new certificate is named as an amendment of the certificate it names. A stored amendment does not read its original again.
- A **Duplicate** (no `amended_from`) is a new certificate and keeps the empty start.
- The field's description in both DocTypes still says "an amendment starts its own": not changed here (fixed in 13.12.26) (no DocType JSON change in this task; changing it needs a migrate).

### A new variant takes its template's Allow Sales once (TASKS-397, decision 350; prepares 347)
- New module `amb_w_tds/item_variant_sales.py`, wired as the Item's `before_insert` doc_event (and nowhere else): an Item inserted with `variant_of` set takes its template's stored `is_sales_item` ("Allow Sales"), read from the database. It runs once, on insert: never on a later save of the variant, never on a save of the template (ERPNext's `update_variants` saves the existing variants, which is no insert).
- ERPNext 16.17.0's `create_variant` (also `create_multiple_variants` and the Item quick entry) copies the template's fields on Item Variant Settings' copy list in memory, then the insert runs `before_insert` after the defaults (`is_sales_item` defaults to on) and before `validate`; Item's `validate` does not write the field. So the hook is the last writer, and the value is the template's whether or not `is_sales_item` is still on the copy list. A variant made by hand (a new Item with `variant_of` typed in, which ERPNext copies nothing to) gets it too. A non-variant Item keeps its default or the value sent. A template that cannot be read changes nothing.
- Tests: `tests/test_amend_keeps_fillers_and_variant_sales_397.py` (new: amend then a filler of the original approves, refused; amend by someone who never filled, then the original filler approves, refused, also for an original from before the list; a third person approves; the list keeps growing; read from the database not the form; the maker only when the insert fills; an unreadable original refused for every user; a Duplicate starts empty and reads no original; a stored amendment is not read again; a forged `amended_from` only adds names; `amended_from` is the framework's read-only no-copy field; ERPNext's own `create_variant` with the field on and off the copy list, template on and off; a hand-made variant; a template change does not touch an existing variant off the copy list; a non-variant Item keeps its default; the hook wired on Item `before_insert` only; no code or fixture writes the copy list); `tests/test_filler_list_and_share_391.py` (its amendment test is now the Duplicate's); the B1 stand-in site holds the readable original the older amendment tests name.

## 13.12.24 — 2026-11

**Code and two DocType JSONs (`coa_amb.json`, `coa_amb2.json`: the label and description of `fillers_since_draft`; no new column).** **`bench migrate` is needed** (both DocTypes are synced so the form shows the new label), then a backend restart (web + workers) and `bench --site <site> clear-cache`. No patch, no fixture change, no new hook. Same amb_w_spc as 13.12.23 (the one of TASKS-390); this version asks nothing new of it.

### The filler list is never emptied (TASKS-391, decision 340; amends 337)
- `fillers_since_draft` now keeps every user who changed the results, the customers list or the lot, product or specification for the certificate's **whole life**. Entering Draft again (Return for correction, the Reject from Approved, a Reopen) **no longer empties it** (`enters_draft` is removed from `certificate_rules`). Before, the original filler could clear his own name with his own "Return for correction" (or a Reject for a filler who was not the last), let another person change a value and set it back, and approve.
- An amendment (or a Duplicate) is a new certificate and starts its own list: the field is `no_copy`, and a new certificate never reads a copied value (as in 13.12.23).
- The fieldname is kept (a rename would only rename a column); its label is now **"Filled By (all)"** and its description says every user who changed the results, customers list, lot, product or specification of the certificate, never emptied.
- The refusal now reads "you changed its results, customers list, lot, product or specification; a person who changed none of them must approve it" (no "since it last entered Draft").

### The two after-share steps are skipped until the Lot Release Record task (TASKS-391, decision 341)
- COA AMB's `on_submit` (the share) no longer calls `create_quality_audit` (no "Quality Audit" DocType on the site) nor `update_product_quality_status` (Item has no `last_coa_date` column): each wrote an Error Log at every share. Both methods stay, with a comment: they return with decision 299's task (the Lot Release Record and the Item's last-certificate fields). The share is now: prerequisites, PDF, the summary through amb_w_spc.
- COA AMB2's `on_submit` drops the same two calls (it keeps `notify_quality_team`). This changes nothing that runs: no COA AMB2 is submitted (decision 129), `refuse_submit` in `before_validate` and `validate` refuses every move from docstatus 0 to 1, and `on_submit` runs only on that move. Its methods stay too.
- Tests: `tests/test_filler_list_and_share_391.py` (new: the finding-1 path refused; a Reject from Approved, a Return for correction and every way into Draft keep the list; an amendment starts empty; the label, description and refusal text; the share calls neither and writes no Error Log with the real methods in place; the order pinned; the methods still exist; COA AMB2's `on_submit` and why it is never reached); `tests/test_quality_chain_390.py` (the two reset tests now expect the list kept; the share's order without the two steps), `tests/test_lot_release_with_spc.py` (the share's steps through both apps).

- **Review of 13.12.24, findings 1 and 6.** The stored `filled_by` is kept in "Filled By (all)" on every save and on a row saved by itself, so a certificate stored before the list existed keeps its filler barred after another user changes a value and sets it back (decision 340). The row hooks read the stored list under a row lock.

## 13.12.23 — 2026-11

**Code and two DocType JSONs (`coa_amb.json`, `coa_amb2.json`: new field `fillers_since_draft`).** **`bench migrate` is needed** (both DocTypes are synced and get a new column), then a backend restart (web + workers) and `bench --site <site> clear-cache`. No patch, no fixture change, no new hook. **Deploy with the amb_w_spc of TASKS-390** (its `certificate_approved` takes `others`, its `certificate_withdrawn` takes a `standing` list, and it has `certificate_shared`): with an older amb_w_spc every approval, Reject and Cancel of a certificate that names a lot is refused with a readable message (the function is not available, or the lot app is older than this version); the share stands and says its summary was not sent.

### The share mails like a release (TASKS-390, decision 334)
- COA AMB's `on_submit` no longer runs `notify_quality_team` (every Quality Manager / Inspector / Analyst, the owner, the approver, `now=True`, an Error Log when it failed); **its body is deleted** from COA AMB (COA AMB2's own copy is untouched: no COA AMB2 is submitted). In its place `certificate_rules.share_summary` calls amb_w_spc's `certificate_shared(certificate_doctype, certificate, lot)` when the certificate names a lot, looked up late with the same absence handling as the two lot writes, nothing caught around it. The summary (recipients, queueing, muted mail, the note on the lot's history) is amb_w_spc's. `create_quality_audit` and `update_product_quality_status` are as they were.

### Review of TASKS-390, findings 2 and 4
- **The summary never fails the share.** When amb_w_spc is not installed, or the installed one does not provide `certificate_shared` (no such function, or no `lot_quality` module), `share_summary` no longer refuses: the share stands, the user gets an orange notice and the certificate an Info Comment, both saying "the share stands; its summary was not sent: the lot app does not provide it on this site". Any other ImportError of amb_w_spc's module, and any error raised inside `certificate_shared`, still fails the share (nothing caught around the call). The approval, Reject and Cancel keep their refusal through `_spc`, unchanged.
- **An older amb_w_spc is refused readably, not with a TypeError.** Before the call, the approval checks (`inspect.signature`) that `certificate_approved` takes `others` (a parameter of that name or `**kwargs`); else it is refused: "the lot app on this site is older than this version: install amb_w_spc's matching version first". A withdrawal (Reject or Cancel) with a non-empty `standing` list is refused the same way unless `certificate_approved` takes `others`: a signature cannot show that `standing` accepts a list (the older version has the same `standing=None` and reads one dict), and the list came with the same amb_w_spc change as `others`. An empty list is passed on either version.
- Tests: `test_quality_chain_390.py` (the share stands with a notice and a comment; an ImportError of the other app's own module still fails it; the two lot writes still refuse; an older amb_w_spc refused readably at approval, Reject and Cancel; the keyword check); `test_lot_release_with_spc.py`: the share's mail test now runs UNMUTED and asserts exactly one `sendmail` to the filler, the user who shared and the Work Order's owner, and that this app reads no "Has Role" and sends nothing (before, `call_count <= 1` passed with nothing sent); every other test of that file runs muted on purpose (`are_emails_muted` set True, listed at the top of the file), and none claims mail was sent.

### The approval checks fail closed (decision 335)
- A certificate that names a lot record is refused at approval, every role, with its own message, when the site's `Batch` has no `custom_batch_amb` field, or when **no stock Batch is linked to the lot record or to any record below it** ("no stock Batch is linked to lot record … or below it: the inspection and non-conformance checks cannot be run"). Before, both cases read an empty list and the Rejected-inspection and open-Non-Conformance checks passed.
- **Effect to know:** a certificate on a lot that has no stock yet cannot be approved until a Batch names the lot or a record below it. A certificate that names no lot is not judged by this (it releases no lot).

### Every filler since Draft is barred (decision 337)
- New field **`fillers_since_draft`** (Small Text, read-only, no copy, after `filled_by`) on both certificates: every user who changed the results, the customers list or the lot, product or specification since the certificate last entered Draft, one per line, written by the server (a value sent is replaced). The approval is refused, with its own message, for any of them, besides the last filler (`filled_by`, as before). So changing one value and setting it back no longer lets the person who entered every value approve.
- Entering Draft again (Return for correction, the Reject, Reopen) starts a new list; the one who returns or rejects changes nothing and is not added for that. `filled_by` is kept as stored there, so the last filler stays barred until another person fills.
- A result row or a customers row saved by itself adds its user to the stored list, in the same write as `filled_by`.
- Certificates from before this version have no list: their stored `filled_by` is what counts, as before.
- The refusal for a certificate whose filler was never recorded no longer says "change it, save, set it back, save": a person other than the approver must re-enter or confirm a result, and that person cannot approve it.

### Worst result wins: every standing certificate is passed (decision 338)
- New `standing_certificates(lot, doctype, name)`: every OTHER certificate of the lot record that stands (the definition of `standing_certificate`, unchanged; the one approved last first). Passed to amb_w_spc as `others` at an approval and as the `standing` list at a Reject or a Cancel; amb_w_spc gives the record the worst (Failed over Hold over Passed). `standing_certificate` returns the first of them, as before.
- Tests: `tests/test_quality_chain_390.py` (new); `tests/test_lot_release_with_spc.py` (stock Batches, the worst result through both apps, the share; skipped with its reason against an amb_w_spc older than TASKS-390); `tests/test_certificate_rules_b1.py`, `tests/test_release_at_approved_b3.py` (the pin of `notify_quality_team`'s call removed), `tests/test_identity_share_freeze_387.py`, `tests/test_review_signature_reject_388.py` (stand-in sites carry a Batch and the new list).
## 13.12.22 — 2026-11

**Code and the workflow fixture (`workflow.json`: one new state row in each certificate's workflow).** **`bench migrate` is needed** (the two workflows are imported from the fixture), then a backend restart (web + workers) and `bench --site <site> clear-cache` (the form reads the workflow from its cache). No DocType JSON, no patch, no data change, no new hook. Deploy with amb_w_spc as before (its two functions are called with the same arguments).

### Quality Manager may edit in Pending Supervisor (TASKS-388, decision 330)
- **Representation.** Frappe stores one edit role per state row (`Workflow Document State.allow_edit`, a single Link to Role). The right is given by a **second row for the same state**, Pending Supervisor, `allow_edit` Quality Manager, docstatus 0, every other column as the existing Quality User row, placed right after it; in both certificate workflows (`submit_and_start_workflow_1` for COA AMB, `submit_and_start_workflow` for COA AMB2). The TDS workflow already carries two rows for its "Pending Director" state the same way. Only the two workflows' `modified` stamps change besides; no transition, no other state.
- **What Frappe 16.17.5 does with it.** The form (`frappe.workflow.get_document_state_roles` / `is_read_only`) takes the roles of **every** row of the state, so a Quality Manager who does not hold Quality User now has an editable form in Pending Supervisor (before, read-only: they could not draw their own signature, so could not approve a COA AMB from the form). The server never reads `allow_edit`. `Workflow.validate_docstatus` (run by the fixture import), `apply_workflow` (next-state settings), `validate_workflow` and `set_workflow_state_on_action` take the **first** row of a state; both rows share docstatus and update field, so nothing they decide changes. `get_transitions` reads only transitions: unchanged. The Workflow Builder would show the state twice, as it does for the TDS workflow.
- The rules are unchanged: a Quality Manager who changes results or the customers list there becomes the filler as anyone else; the lot, product and specification stay refused there.

### A change clears the signature (decision 331)
- A save of a stored COA AMB that makes someone the filler (a change of the results, of the customers list, or of the lot, product or specification) also **empties `autorizacion` and `signed_by` in that save**, and the user gets a message (`frappe.msgprint`, not a refusal) that the signature was cleared and must be drawn again by the approver. It runs after `set_signed_by`, so a signature drawn in the same save is cleared too. A save that only draws the signature, or changes nothing, clears nothing. A result row or a customers row saved by itself that makes someone the filler empties the certificate's stored signature and signer the same way.
- Not judged: a new certificate (it never carries a signer, decision 321) and COA AMB2 (not signed for its approval, decision 312; its `autorizacion` is left as it is).
- **Effect to know:** after "Return for correction" and any correction, the approver signs again before approving.

### The Reject from Approved changes only the state (decision 332)
- The save that takes a certificate from the stored state Approved (docstatus 0) to another state at docstatus 0 (the workflow's Reject, or a plain save that sends another state) is compared with the stored certificate by the share's comparison: every parent field and every row of every table; the first difference is refused by name ("field batch_reference", "table custom_coa_customers: …", "field autorizacion"), nothing is saved and nothing is withdrawn. Both certificates, every role and path, in `before_validate`. Corrections are made afterwards, in Draft.
- Not compared, as at the share: the state field, `docstatus`, the modification stamps and the framework's metadata columns, the five result fields and each test row's `status`, `filled_by` and `signed_by` (kept as stored), `approved_by` and `approval_date` (emptied by `set_approval`). Also not compared, because the framework writes them before any rule runs in a docstatus-0 save (it does not at the share): the fields it always fetches from the specification (`product_item`, `item_name`, `item_code`, `tds_*`) and the customers row's re-fetched customer name; a "fetch if empty" field (`cas_number`, …) only when it was empty and now holds exactly what the framework fetches into it.
- The Reject keeps the stored `work_order` (the lot is not followed in that save; the next Draft save follows it). The lot is withdrawn exactly as before (the lot it named when it was approved).
- Tests: `tests/test_review_signature_reject_388.py` (new; Frappe's own workflow functions run on the fixture); `tests/test_lot_release_with_spc.py` (the Reject through both apps with `before_validate`); `tests/test_13_12_6.py`, `tests/test_coa_amb2_cut1.py` (the new state row); `tests/test_certificate_rules_b1.py` (its stand-in site takes a message).
## 13.12.21 — 2026-11

**Code, one DocType JSON (`coa_amb.json`: new field `signed_by`), the workflow fixture (`workflow.json`: one new transition in each certificate's workflow), one Workflow Action Master fixture row and its name in the `hooks.py` fixture filter, and one new `doc_events` entry (`Customer Item`).** **`bench migrate` is needed** (the DocType is synced and gets a new column; the two workflows and the new action are imported from the fixtures), then a backend restart (web + workers) and `bench --site <site> clear-cache`. No patch, no data change. Deploy with amb_w_spc as before (its two functions are called with the same arguments).

### Identity locked from Pending Supervisor, a way back, the signature tied to the approver (TASKS-387, decision 321)
- **Lot, product, specification** (`batch_reference`, `product_item`, `linked_tds`), both certificates. In Draft and Validated they can be changed and the changer becomes `filled_by` (so cannot approve). In **Pending Supervisor they are refused**, for every user and on every path (the form, `frappe.client.save`, `submit`, `set_value`), with a message that names "Return for correction". What decides is the **stored** state: a plain save from Pending Supervisor that sends Approved (or Draft) with a new lot in the same call is refused too. Approved: locked, as before. Judged in `before_validate`, so a save that skips `validate` meets it. The product that the framework itself fetches from an unchanged specification (`fetch_from: linked_tds.product_item`, on every draft save) is not a change of the user's.
- **"Return for correction"**: new transition Pending Supervisor → Draft in both workflows (`submit_and_start_workflow_1` for COA AMB, `submit_and_start_workflow` for COA AMB2), one row for Quality User and one for Quality Manager, `allow_self_approval` 1 (the owner may return their own certificate; Frappe checks that rule only inside the form's workflow action). Every row and result is kept; approver and date are empty there already. It writes no lot record (nothing was released). The new action has its Workflow Action Master row and is in the fixture filter of `hooks.py`.
- **Customers list (COA AMB)**: editable in Draft, Validated and Pending Supervisor; any change (a row added or removed, any field of a row) names the changer as `filled_by`. Their order is not a change. A customers row saved, inserted or deleted by itself is handled by a new `doc_events` hook on `Customer Item` (`certificate_rules.note_customer_row`): refused when its certificate is Approved, else it names the user as the certificate's filler; rows of an Item or a specification are not judged. At creation the rule is unchanged: the maker is the filler when the new certificate carries test rows (the customers the server fills in at creation do not name anyone by themselves).
- **Signature (COA AMB)**: new field **`signed_by`** (Link → User, read-only, no copy), written by the server with the user who last drew or changed `autorizacion` in a save of the stored certificate (emptied with the signature; a value sent by the caller is replaced). A **new certificate carries no signer**, signature or not (the form's Amend and Duplicate copy the signature). Drawing the signature does not make anyone the filler. **The approval is refused unless `signed_by` is the approving user**, after the existing "not signed" refusal, with its own message: sign it yourself as approver; a signature drawn before this field existed (or copied into a new certificate) has no signer and must be drawn again by the approver. **Effect to know:** every COA AMB now in Pending Supervisor needs its approver to draw the signature again before approving.
- The refusal for the filler now says that a change of the customers list, lot, product or specification counts as well.

### The share freezes the whole certificate (decision 322)
- In the save that takes a COA AMB from the stored state Approved (docstatus 0) to docstatus 1, every parent field and every row of every child table (all fields of each row; rows matched by name in their place; their number) is compared with the stored certificate, and the first difference is refused by name ("field …", "table …, row …"). Not compared: the state field, `docstatus`, `modified`, `modified_by`; the framework's `_user_tags`, `_comments`, `_assign`, `_liked_by`, `_seen`; what the save derives or writes from the stored certificate whatever is sent: the five result fields and each test row's `status`, `filled_by`, `approved_by`, `approval_date`, `signed_by`. The QR token and the shared PDF are written in `on_submit`, after the comparison: the token must be sent as stored. In `before_validate`; a change of an evaluated field of a test row keeps its own message. The form's share (which reloads the certificate) passes.
- In that save the **stored `work_order`** is kept: the lot is not followed.
- **No save at docstatus 0 goes into a state whose workflow docstatus is 1** (COA AMB: Certificate Shared), on both certificates; the state's docstatus is read from the active workflow. Such a save used to withdraw the lot and leave a draft in a submitted state.

### The lot certificate's checks read below (decision 323)
- `lot_batches(lot)`: the Batches whose `custom_batch_amb` is the lot record **or any record below it** (`lot_records`: `parent_batch_amb` read level by level, at most four levels below, a record met twice is not read again). So the refusals for a submitted rejected Quality Inspection and an open Non Conformance can now fire for a certificate on a lot (level 1). A site without `Batch.custom_batch_amb` reads nothing, as before; one without `parent_batch_amb` reads the record alone. Non Conformance: unchanged.
- Tests: `tests/test_identity_share_freeze_387.py` (new); `tests/test_certificate_rules_b1.py`, `tests/test_release_at_approved_b3.py`, `tests/test_lot_release_with_spc.py` (stored documents now carry the specification, customers and signature the tests send; two new cross-app tests), `tests/test_coa_amb2_approved_lock.py`, `tests/test_13_12_6.py`, `tests/test_coa_amb2_cut1.py` (the new transition).
- **Review of 13.12.21, finding 1.** A customers row field the framework re-fetches on every draft save (`fetch_from`, not "fetch if empty"; the shipped `Customer Item.custom_customer_name`) is not a change of the customers list: a renamed Customer no longer makes the approver the filler and blocks the approval. A field the user types still counts.
## 13.12.20 — 2026-11

**Code only (`api/certificate.py`, `certificate_rules.py`).** No DocType JSON, fixture, patch or hook: **no `bench migrate` for this version by itself**; backend restart (web + workers) + `bench clear-cache`. Deploy with 13.12.16–13.12.19 and amb_w_spc's pair, as before.

### The certificate type follows the Item's "Allow Sales" check (TASKS-385, decision 320)
- **The rule.** `certificate_type_for_item(item)` reads the Item's own `is_sales_item` (label "Allow Sales"): on → COA AMB (customer certificate), off → COA AMB2 (internal certificate). It reads that Item's row only, so a variant's own value decides, not its template's. No item, or an Item that does not exist → no type, as before.
- **Removed.** `CERTIFICATE_TYPE_BY_ITEM_GROUP` (it shipped empty) and the walk up the Item Groups. The function keeps its name and place; its three callers are unchanged.
- **Messages.** The "Certificate" action refuses only a product that is not an Item, and says so: the type follows the "Allow Sales" check on the Item. The wrong-type refusal names the check and its value on that Item, so the user knows where to look.
- **When the type is judged is unchanged:** on a new certificate and in the save that changes its product. A stored certificate whose product stays is not judged again; changing the check on an Item later does not stop the workflow of certificates already made.
- Tests: `tests/test_certificate_links_b2.py` (the tests that pinned the empty table are replaced; a test reads ERPNext's own Item DocType for the label).
## 13.12.19 — 2026-11

**Code and two DocType JSONs (`coa_amb.json`, `coa_amb2.json`: `approved_by` and `approval_date` marked "no copy").** **`bench migrate` is needed** (the two DocTypes are synced; no new column), then a backend restart (web + workers) and `bench --site <site> clear-cache`. No workflow fixture, no fixture, no patch, no data change. Deploy with amb_w_spc, as 13.12.18.

### Findings of the review of 13.12.16–13.12.18 (TASKS-384 review, findings 1, 2, 4, 6 and the missing test)
- **A COA AMB is submitted only from the stored state Approved (finding 1, blocker).** A Draft, Validated or Pending Supervisor COA AMB could be submitted directly (the form's Submit, `frappe.client.submit`, a save carrying docstatus 1): the lock looked only at certificates that were Approved, and the framework named the submitted document by the first submitted state of the workflow, "Certificate Shared". Such a certificate then stood for its lot, so one Quality Manager could make a second certificate, submit it alone, Reject the properly approved certificate of a Failed lot, and the lot became Passed. Now every move of a COA AMB from docstatus 0 to 1 is refused unless the state **in the database** is Approved (the workflow's own "Submit for Sales Approval"), for every role, with its own message, in `before_validate` (which the framework runs also for a save that skips `validate`) and again in `validate`. A new document is never inserted as submitted. A certificate that is already submitted is not touched. COA AMB2 is unchanged (nothing of that type is submitted).
- **A new certificate carries no approver.** On a new certificate that is not becoming Approved the server empties `approved_by` and `approval_date`, whatever the caller sent; `approved_by`, `approval_date` (and, already, `filled_by`) are marked "no copy", so a Duplicate does not carry them. The form's **Amend copies every field, the "no copy" ones included**, so for an amendment it is the server that empties them. The amendment of a cancelled COA AMB is a new draft: no approver, its amender as `filled_by` (the rows are inserted by that person), approval by another person, and only then the share.
- **Which certificate still stands for a lot.** When a certificate is rejected or cancelled, another certificate of the lot counts only if, beside its state, docstatus and result, it records who approved it and who filled it and the two differ. **Effect to know:** a certificate approved or shared before 13.12.16 has no `filled_by` and does not stand; when the other certificate of its lot is taken back, the lot goes to Pending and not to that older certificate's status.
- **What counts as a change of the results (finding 2).** `filled_by` followed the `result` cell only, so an approver could change a limit, approve the certificate as Pass and not be its filler. A change of any field of a test row that the evaluation reads now counts: `result`, `specification`, `value`, `min_value`, `max_value`, `numeric`, `formula_based_criteria`, `acceptance_formula`, `custom_is_title_row`, `parameter_name`; so does a row added or removed, with or without a result. The same rule holds for a row saved, inserted or deleted by itself, and for the share of an Approved COA AMB (nothing of this may change in that save). The same row read from the database and sent back by the form is not a change (text without the spaces around it, the limits as numbers, the checks as 0/1). **Effect to know:** whoever makes a certificate with rows is its `filled_by` from the first save, results or not; whoever fills the results after that replaces it.
- **No certificate for a record below the sub-lot (finding 6).** `make_certificate_for_lot` and the `validate` of both certificates (in the save that sets or changes the lot) refuse a lot record whose level is not 1 or 2, with a message that says to choose the lot or the sub-lot; an empty level is level 1. Both sets of the lot picker carry the same term. On a site whose Batch AMB has no `custom_batch_level` field nothing is read, refused or filtered. A stored certificate that already names a container is not judged again by its saves; its approval is refused by amb_w_spc, as before.
- **The refusal for a certificate with no recorded filler says what to do (finding 4, wording only).** A certificate filled before 13.12.16 has no `filled_by` and cannot be approved. The message now says so and says what works: saving it again unchanged records nobody; whoever fills the certificate changes a result and saves (to keep the same value: change it, save, set it back, save again); then another person approves. **No backfill and no bypass were added**; certificates already Approved before 13.12.18 still do not release their lot (a ruling is needed).
- **A test across the two apps.** `tests/test_lot_release_with_spc.py` runs this app's real path from a certificate's save to the lot against amb_w_spc's real `certificate_approved` and `certificate_withdrawn`, over a lot table in memory (amb_w_spc's own seam): an approval writes the lot, its sub-lot and its container; a Reject returns them to Pending; a Reject with a certificate that still stands gives them that one's status; a certificate no second person approved does not stand. Skipped when amb_w_spc is not importable; run with both apps on `PYTHONPATH`.
- Not changed: the classification table of `api/certificate.py` (still empty); how amb_w_spc is called and what happens when it is absent (finding 5: deploy the two apps together); the workflow fixtures.
- Tests: `tests/test_certificate_rules_b1.py` (the test that pinned the direct submit as allowed is replaced), `tests/test_certificate_links_b2.py`, `tests/test_release_at_approved_b3.py`, `tests/test_batch_picker_13_12_2.py`, `tests/test_lot_release_with_spc.py` (new).
## 13.12.18 — 2026-11

**Code only (`certificate_rules.py`, both controllers, `batch_picker.py`).** No DocType JSON, fixture, patch or hook of this app: **no `bench migrate` for this version by itself**; backend restart (web + workers) + `bench --site <site> clear-cache`. **It must be deployed together with the amb_w_spc version that has `amb_w_spc/sfc_manufacturing/lot_quality.py`** (`certificate_approved`, `certificate_withdrawn`): from this version on, the approval of a certificate that names a lot calls that module, and fails with a message when it is not there.

### The lot is released at "Approved" (TASKS-384 B3; decisions 303, 315)
- **Approved → the lot is written.** When the state of a COA AMB or a COA AMB2 becomes Approved, this app calls amb_w_spc's `certificate_approved(doctype, name, lot, result)` with the result derived in that save (Pass, Fail or Partial). amb_w_spc maps it and is the only writer of the lot's status.
- **Reject and Cancel → the release is taken back.** When an Approved certificate goes back to Draft, or a shared COA AMB is cancelled, this app calls `certificate_withdrawn(doctype, name, lot, standing)`. `standing` is another certificate of the same lot record, of either type, that still stands (Approved and not submitted, or a COA AMB that is Certificate Shared and not cancelled, with a result that maps); when several stand, the one approved last. With none, the lot goes back to Pending.
- **How.** Decided in `validate` (the state before the save against the state now), carried out in `on_update` (the cancel: `on_cancel`), after the certificate's own write and in the same transaction. **Nothing is caught around the call**: if the lot cannot be written, the approval fails and the user sees why. The other app is looked up at the moment of the call; this app still imports without it. A certificate that names no lot calls nothing.
- **Removed.** COA AMB's `update_batch_status`: at submit it wrote the certificate's own word ("Pass") into the lot's `quality_status`, with `coa_reference`, `coa_generated`, `last_coa_date` and `coa_details`, and at cancel "COA Cancelled", all inside a `try/except` that logged and went on. COA AMB2's `update_batch_status`, a guarded no-op, with `_batch_link_holds_this_doctype`, `BATCH_COA_FIELD` and their comments. This app writes no field of a lot any more.
- **Not changed, and said here on purpose:** the other three after-submit steps of COA AMB (`notify_quality_team`, `create_quality_audit`, `update_product_quality_status`) are exactly as they were and fail as before; they are a later task.
- **The lot picker of both certificate forms** also offers a record whose `status_source` is "Inherited" (a sub-lot under a released lot can still get its own certificate), beside Pending, Hold and not yet set. On a site whose Batch AMB has no `status_source` field the picker is what it was.
- Tests: `tests/test_release_at_approved_b3.py`; `tests/test_coa_amb2_cut2a.py` lost the eleven tests of the removed no-op and pins its absence; `tests/test_batch_picker_13_12_2.py` runs its cases as a site without the new field.
## 13.12.17 — 2026-11

**Code, two DocType JSONs (`coa_amb.json`, `coa_amb2.json`: new field `work_order`) and one fixture (`client_script.json`, one Client Script disabled).** **`bench migrate` is needed** (one new column on each certificate; the fixture), then a backend restart (web + workers) and `bench --site <site> clear-cache`. No workflow fixture, no patch, no data change. The other halves of this item are in amb_w_spc (the lot's `coa_amb2` field and the "Certificate" action on the lot) and in rnd_warehouse_management (the action on the Work Order).

### Certificate ↔ Work Order ↔ lot, and creation from a lot (TASKS-384 B2; decisions 312, 317)
- **`work_order`** (new, Link → Work Order, both certificates): written by the server on every save from the lot's `work_order_ref`; a lot without a Work Order leaves the field as it is. Read-only on the form once it has a value.
- **The product decides the type.** `amb_w_tds/api/certificate.py` has one function, `certificate_type_for_item`, with its classification table at the top: an item takes the certificate type of the nearest Item Group of its ancestry that the table names. **The table ships empty**: no rule separating finished from semi-finished products could be read from the code or the fixtures (the Item Groups named there class a product by its form, and a powder is both sold and used as an input). With the table empty every item is unclassed and nothing below refuses.
- **The wrong type is refused** by the certificate's `validate`, when the certificate is made and when its product changes, for a classed product only. A stored certificate whose product stays is not judged again.
- **`make_certificate_for_lot(lot)`** (whitelisted; called by the lot form and, through the lot, by the Work Order form): inserts a Draft certificate of the product's type with lot, Work Order, product and specification filled, and returns its DocType and name. The product is the specification's product when the lot names a specification, else the lot's item. An unclassed product is refused with a message; so is a lot with neither.
- **The customers list of a COA AMB is filled on the server** when the certificate is created (`before_insert`, any creation path), from the specification's customers table, else the Item's. A list that already has rows is left alone. The browser's own prefill is unchanged.
- **Repaired on the way.** The lot-change handler of both forms set two fields the certificate does not have (`production_date`, `batch_quantity`) and overwrote the product with the lot's item: it now shows the lot's Work Order, fills the product only when it is empty and says so when the two differ. On the server a difference between the lot's item and the product is shown once, not refused (the two sit at different levels of the Item tree on purpose). The Client Script `custom_naming_series`, which emptied the naming series of a new COA AMB, is disabled and its body removed.
- Not changed: the workflow fixtures; the lot picker; `sync_from_tds`.
- Tests: `tests/test_certificate_links_b2.py`.
## 13.12.16 — 2026-11

**Code, hooks and two DocType JSONs (`coa_amb.json`, `coa_amb2.json`: new field `filled_by`; `approved_by` and `approval_date` read-only).** **`bench migrate` is needed** (one new column on each certificate), then a backend restart (web + workers) and `bench --site <site> clear-cache` (the hooks are read from the cache). No workflow fixture, no patch, no data change.

### Lock and derive, on both certificates (TASKS-384 B1; decisions 303, 312, 313)
- **One vocabulary.** `amb_w_tds/quality_vocabulary.py` holds the lot status list, the certificate result list, the map Pass → Passed, Fail → Failed, Partial → Hold, and the status sources. `tests/test_quality_vocabulary.py` fails when a list drifts from the option lists of this app's DocTypes, and compares with amb_w_spc's module when that app can be imported.
- **COA AMB derives on every save.** Its `validate` returned before the evaluation for a Draft, so a typed result and compliance stayed. It now derives result, compliance, percentages, the failing names and each row's status from the rows on every save, as COA AMB2 does since 13.12.12; a row whose result was removed is Pending again; no rows gives "No Tests" with compliance Pending. The old comment feared a timeout: the evaluation is arithmetic over rows already in memory and makes no query. The row checks that refuse an out-of-range numeric result still run at submit only.
- **"Validate All Tests" says that it saved** (both certificates) and no longer catches the server's error: a refused save reaches the user as the server's message, instead of an `{"error": …}` the form never showed.
- **COA AMB has the Approved lock of COA AMB2, by the same functions** (`ApprovedLock` and the three module functions in `coa_amb2.py`, over the state field of each type). An Approved COA AMB cannot be saved, renamed, merged into or deleted, by any role; its rows cannot be changed, added, removed or taken by another document. The workflow's own moves pass: Reject (to Draft) and, for COA AMB, "Submit for Sales Approval" (to Certificate Shared, a submit) — in which the results may not change. Every other submit of an Approved COA AMB is refused. COA AMB2 is unchanged: nothing of that type is submitted.
- **`filled_by`** (new, read-only, both certificates): the user who last changed a test result, written by the server on a save of the certificate and on a save, insert or delete of a result row by itself. A value sent by the caller is not kept.
- **"May this be approved"** runs when the state becomes Approved, each refusal with its own message: a specification is linked; test rows exist; the result is Pass, Fail or Partial; it is recorded who filled; the approver is not that person; for COA AMB a signature and at least one customer; no submitted Quality Inspection with status Rejected on the lot's Batches; no Non Conformance of those Batches that is not closed. No role and no user is exempt. On approval the server writes `approved_by` and `approval_date` (now read-only); a Reject empties them; any other save keeps the stored values.
- **Removed:** the early return of COA AMB's `validate` for a Draft; the form script (both certificates) that set the approver when a date was typed; the `try/except` of both `validate_all_tests`.
- **Effect to know before deploying:** a certificate whose results were entered before this version has no `filled_by`, and cannot be approved until a result is saved once more by whoever fills it. The Quality Manager signs a COA AMB **before** pressing Approve (sign, save, approve).
- Not changed: the workflow fixtures and who may press each transition; the scoring of a row; COA AMB's four after-submit steps; `set_approval_info` (it still fills an empty approver at a submit).
- Tests: `tests/test_certificate_rules_b1.py`, `tests/test_quality_vocabulary.py`; `tests/test_coa_amb2_approved_lock.py` and `tests/test_13_12_12.py` adjusted for the shared lock.
## 13.12.15 — 2026-11

**Code, hooks and one DocType JSON (`coa_quality_test_parameter.json`, round 9c).** The lock itself is code and hooks: it is in force after a backend restart (web + workers) **and** `bench --site <site> clear-cache` (not optional: the hooks are read from the cache). **`bench migrate` is needed for one thing only, the `_seen` repair below**; without it the lock is complete and the old database error on a result row saved by itself stays.

### An Approved COA AMB2 cannot be saved again (TASKS-335 D-12)
- All six states of the COA AMB2 workflow are docstatus 0 and the state's `allow_edit` is applied by the browser only, so an Approved certificate kept its Save button and accepted writes. `validate` now refuses a save of a document that was Approved before the save and still is. A workflow transition changes the state, so Approve and Reject (Approved → Draft) still pass. **Effect:** an Approved certificate cannot be saved again, including by "Validate All Tests", until a Quality Manager rejects it to Draft.
- Not changed: who may press each transition, the workflow fixture, scoring.
- Tests: `tests/test_coa_amb2_approved_lock.py`.

### The lock reaches the certificate's rows, and deletion (TASKS-361 decision 115)
- A result row of an Approved certificate saved, inserted or deleted **by itself** never passed through the certificate's `validate`, so `frappe.client.save` of one row changed it. Both child tables of COA AMB2 (`COA Quality Test Parameter`, `SPC Batch Parameter`) now carry a `doc_events` hook (`before_validate`, `on_trash`) that refuses when the row's parent is an Approved, not submitted COA AMB2. Rows of any other parent are not judged. A save of the certificate itself (the workflow's Reject and Approve) does not run row events and is unchanged.
- An Approved certificate cannot be deleted (`COAAMB2.on_trash`); a Draft can.
- **Still code and hooks only: no `bench migrate`; restart + `clear-cache`** (the hooks are read from the cache).
- Not changed: the "Auto Approved" state stays unlocked (pending list); `db_set` and SQL run no event.

### The lock also refuses a submit, a row taken away and a rename (TASKS-365 decision 128)
- **Submit (VM3 D12-6).** During a submit the document is already at docstatus 1 and the lock returned at once, so `frappe.client.submit` with a signature in the call changed an Approved certificate in place and submitted it. Since 13.12.6 no path of the workflow submits a COA AMB2 (Approved, at docstatus 0, is its end), so **an Approved certificate is not submitted at all**, changed or not, with or without a signature. The lock now also runs in `before_validate` (it runs under `ignore_validate` too). A submit from any other state is outside this lock and as it was.
- **A row taken away (VM3 D12-4).** A row is judged by the parent it **has in the database** as well as by the parent the caller sends: `parent` or `parenttype` changed in the same save no longer takes it out of an Approved certificate, for any role. And a document saved with the **name** of such a row in its own table is refused in its `before_validate`: another COA AMB2 by its controller, and COA AMB, Batch AMB and SPC Batch Record (the other DocTypes that carry `COA Quality Test Parameter` / `SPC Batch Parameter`) by `doc_events` registered here. Nothing else of those documents is judged; rows under any other parent are not judged.
- **Rename (VM3 D12-5).** `COAAMB2.before_rename` refuses the rename of an Approved certificate (API and the form's title) and a merge of another certificate into it. `allow_rename` stays on for the type: a Draft is renamed as before.
- Not changed: who may press each transition; "Auto Approved"; `db_set` and SQL run no event.

### No COA AMB2 is submitted, in any state (TASKS-366 decision 129)
- Round 9c refused the submit of an Approved certificate only; a Draft, Validated or Pending Supervisor one could still be submitted directly by a role that holds submit, past the workflow. `COAAMB2.refuse_submit` (first in `before_validate`, which runs under `ignore_validate` too, and in `validate`) now refuses every move of a certificate from docstatus 0 to 1, for every role, with one message: the certificate ends at Quality approval.
- A certificate that is already submitted on a site is not touched: update after submit, cancel and its print code behave as before. An amended copy of a cancelled one is a new draft and, like any draft, cannot be submitted.
- Not changed: the fixture's permission rows (two roles still hold the submit right, now without effect); the submit-time code in the controller, which no new document can reach any more.
- **Code only: no `bench migrate` added by this change;** restart + `clear-cache`.

### The result-row DocType no longer declares "track seen" (TASKS-365, T-1) — **this part needs `bench migrate`**
- `COA Quality Test Parameter` had `track_seen` = 1 and its table has no `_seen` column, so every save of an existing result row by itself ended in a database error (HTTP 500) before any handler ran. `track_seen` has no meaning for a child table and is removed from the DocType JSON. No column is added or dropped; the migrate only re-reads the DocType. After it, a result row of a Draft certificate can be saved by itself, and a result row of an Approved one is refused by the lock (which is why this repair comes after the lock on moved rows).
## 13.12.14 — 2026-11

**Code only — `amb_w_tds/formulation/propuestas.py` (`pick_headline`, new `_SPECIFIC_TOKENS`).** No DocType JSON, fixture, patch or hook: **no `bench migrate`**; backend restart (web + workers) + `bench --site <site> clear-cache`.

### The Propuesta's Acemannan column reads the NMR row when the TDS has one (TASKS-335 D-11)
- `pick_headline` chose the Acemannan column by a substring match on the TDS parameter names and then the first match in TDS order; with several Acemannan rows (O-acetyl method, NMR, ortho-acetyl) the first one won, not the NMR value Calidad uses. A name carrying `nmr` now wins inside the Acemannan family, before the "total / content" preference; a TDS without such a row keeps the old first-match behaviour. The column label and the Aloína and Arsénico columns are unchanged.
- Not changed: how a range or an ND is read (the engine's `_lead_num`), the other headline columns, any choice of parameter per proposal (waits for Calidad).
- Tests: three new cases in `tests/test_propuestas_formulacion.py`.

## 13.12.13 — 2026-11

**Code only — `amb_w_tds/doctype/bom_formula/bom_formula.py` (`_row_key`, new `_raw_text`) and `amb_w_tds/formulation/propuestas.py` (`_coa_values`).** No DocType JSON, fixture, patch or hook: **no `bench migrate`**; backend restart (web + workers) + `bench --site <site> clear-cache`.

### The Propuestas report reads a COA row the way the BOM Formula reader does (TASKS-298)
- `propuestas._coa_values` filtered `specification in (…)`, returned `{specification: …}` and read `value` before `result`. On real COA rows `specification` and `value` hold the acceptance text, so the report showed the limit's text ("NMT 100 CFU/ML", "3.5-5.0") as the lot's value, or nothing. It now files a row through the reader's `_row_key` (`parameter_name` first, `specification` only when it names a parameter) and reads the cell with the reader's `_raw_text` (`result` first, else `value`): one definition each, imported, not copied. The first row of a parameter still wins. The report and the print format only read; nothing is saved.
- **Blank rule for the cell (TASKS-301, Hugh's ruling):** a lot's cell is `result` when it is not empty; when `result` is empty it is `value` only if `value` is a pure non-zero number (the reader's own float-strict `_num`, imported as `_reader_num`), otherwise empty (`None`). The acceptance text that old-shape rows keep in `value` ("NMT 8%", "3.5 - 5.0", "FINE HOMOGENEOUS POWDER") is never shown as a lot's value. Report only: `_raw_text`, `_build_lots`, `_lot_value` and every saved prediction are unchanged.
### The reader's QIP fallback is case-sensitive (TASKS-298)
- `_row_key` asked `frappe.db.exists("Quality Inspection Parameter", spec)`, which MariaDB's collation answers case-insensitively (the literal `NONE` found the parameter `None`) and answers with the STORED name. The fallback now takes `specification` only when the stored name equals it exactly; still one query per distinct specification (cached). Acceptance text that equals a parameter name only by case is not taken as that parameter.
- Tests: `tests/test_13_12_13.py`; two existing mocks (`test_13_12_7`, `test_coa_amb2_cut1`) now answer `exists` with the name, as frappe does.

## 13.12.12 — 2026-11

**Code only — `amb_w_tds/doctype/coa_amb2/coa_amb2.py`.** No DocType JSON, fixture or patch: **no `bench migrate`**; backend restart (web + workers) + `bench --site <site> clear-cache`.

### COA AMB2: the totals follow the rows, and an empty failure list is written (TASKS-291)
- **A.** `validate()` returned early for a Draft, before `evaluate_overall_result`, so a single-cell edit (a save of the parent) left `pass_percentage`, `tested_percentage`, `overall_result`, `compliance_status`, `failed_parameters` and the rows' `status` as the last "Validate All Tests" left them. A Draft save now runs the evaluation after its three light checks. Nothing else of the Draft path changes; the submit path is untouched.
- **B.** `failed_parameters` was written only when something failed, so a re-score with 0 failures kept the old text (COA2-26-0004: Pass / 100 % with the names of an earlier Fail). It is now written on every evaluation: the failing parameters' names, or empty.
- Not changed: the scoring of a row (13.12.8: ND and "<"/LOQ without a number = N/A), who may edit a cell and when, the workflow, the BOM Formula reader, `missing_data_policy`.
- Tests: `tests/test_13_12_12.py`.

## 13.12.11 — 2026-11

**Code only — `amb_w_tds/doctype/bom_formula/bom_formula.py` (`_build_lots` + a new helper `_row_key`).** No DocType JSON, fixture or patch changes, so **no `bench migrate`**: backend restart (web and workers) + `bench --site <site> clear-cache`.

### The BOM Formula blend reads real COA rows (TASKS-289)
- `_build_lots` filed every COA row under `specification` and typed it by `kinds.get(specification)`. On real COA AMB2 documents `specification` holds the **acceptance text** ('NMT 40%', '3.5 - 5.0', 'NONE') and the parameter is in `parameter_name` (a Link to Quality Inspection Parameter), so the measured pH of the real submitted COAs read NO DATA and the blend was empty. The rows built in the sandbox for 1.96 and 2.584 had the name in `specification`, which is why they passed.
- Now the row is filed under `parameter_name` whenever it is set (it wins even if `specification` happens to be another parameter's name); only when `parameter_name` is blank is `specification` taken, and only if it names a parameter (one the TDS defines or an existing Quality Inspection Parameter). Acceptance text with a blank `parameter_name` stays unkeyed: NO DATA, never guessed. `kinds` and the limits copied for the "TDS upper limit" policy are keyed the same way. The query also fetches `parameter_name` (a column of `COA Quality Test Parameter`, shared by COA AMB and COA AMB2).
- Kept: the measured number from `result` first; NO DATA is never 0; both `missing_data_policy` values; the output keys `no_data`, `assumed_at_limit`, `missing_data_policy`. COA AMB (v1) scoring and the docstatus-1 guard are untouched.
- Tests: `tests/test_13_12_11.py`; the source pin in `test_13_12_6` follows the renamed call.

## 13.12.10 — 2026-11

**Data only — `fixtures/property_setter.json`, one record. No code, no patch, no schema change.** Needs `bench migrate` (fixture sync) and `bench --site <site> clear-cache`; no restart beyond the migrate's own.

### The Sales Invoice field order stops reverting at migrate (TASKS-287, Part A)
- `Sales Invoice-main-field_order` now carries **prod's 273-entry list** (stored text 5,622 B, `json.dumps` default separators, no trailing newline, sha256 `55195716b2fd7b23b13c88234f0eb7b150cbb60ee05e5194d0aa95eaddb17b65`) instead of the 231-entry list of 2026-04-20. The record's own `modified` is prod's current stamp for the row (`2026-11-02 17:31:32.188396`, the Customize Form save), so the imported row equals prod's. This fixture is the **only writer** of that row at a migrate; before this, every migrate put 231 entries back and Customize Form's 273 were lost. The 224 names common to both lists keep their relative order; 49 names are new (31 core ERPNext 16.17 fields, 18 ERPNext Mexico Compliance custom fields), 7 stale names dropped.
- The other 328 records of the file are byte-identical to 13.12.9. The four rounded-total records already carry `1` and are right; they lost at migrate only because the Mexico-EInvoice fork's `custom/sales_invoice.json` is applied after every fixture (its four values are fixed in the fork, TASKS-287 Part B).
- Tests: `tests/test_13_12_10.py`.

## 13.12.9 — 2026-11 (built as 13.12.7; renumbered after 13.12.8 shipped first)

**Code + one DocType field** (`BOM Formula.missing_data_policy`, TASKS-282 Part B — a schema change): needs **`bench migrate`**, then `bench --site <site> clear-cache` and a restart of the web/worker processes.

### BOM Formula: missing-data policy — "No data" (default) or "TDS upper limit" (TASKS-282 Part B)
- New Select **`missing_data_policy`** on BOM Formula (after Target TDS): **"No data"** (default — what TASKS-281 built: a lot without a usable number is left out of that parameter's estimate and named with its mass) or **"TDS upper limit"**: for every NUMERIC parameter, a lot with no usable number (blank, ND, text) is **assumed at the limit copied onto its own COA row** — `max_value` for a parameter the TDS caps (NMT), `min_value` for one it floors (NLT) — so the estimate is conservative, and the result says so: `simulate_blend` returns `assumed_at_limit` = {parameter: {value, bound, lots, mass_kg}} (one entry per assumed value, `parameter@value` when lots carry different limits) and `missing_data_policy`; the row note carries "ASSUMED at TDS limit 3 (max on the COA row) for X (300 kg) — policy …"; `no_data` stays empty for those lots. Never assumed, kept NO DATA and still named: a row without the needed bound, a two-sided TDS range (the engine does not know which side is worse), every qualitative (all_pass) parameter; pH (`hplus_avg`) and worst-case parameters follow the same rule without exception paths.
- `engine.py`: `Lot.limits` {specification: (min, max)}; `assume_at_limit(lots, parameters)`; constants `MISSING_NO_DATA` / `MISSING_TDS_LIMIT`. `bom_formula.py`: `_build_lots` reads `min_value` / `max_value` with each COA row and fills `Lot.limits`; `simulate_blend` applies the policy between `_build_lots` and `engine.blend`. Tests: `tests/test_13_12_7_missing_data_policy.py` (Hugh's 1.7 + blank under both policies: 1.7 with the blank lot named, or (100·1.7 + 300·3.0)/400 = 2.675 with the note).

### BOM Formula: the blend uses the measured number; no number is not 0 (TASKS-281)
- **Why.** `_build_lots` read a COA row as `float(value)` first and fell back to the Pass-token test of `result`: on the sandbox not one of 514 COA AMB rows delivered a number that way (every `value` string fails `float()`), 466 became `False` and averaged as **0**, and a measured `2.22` never reached a blend (REPLY-TASKS-280 A3). Hugh's two rulings (2026-11-03): (1) a lot whose OWN number is over its limit still enters a blend — only the blend is judged; (2) a lot with no usable number is **NO DATA**, never 0.
- **`bom_formula.py`** — `_lead_num` (the leading number, as `coa_amb2._num` reads it: `'<10 CFU/G'` → 10, `'23.5%'` → 23.5, `ND`/`<LOQ`/text → none); `_lot_value(row, kind)`: by the parameter's kind from the engine's own `Parameter` (`_parameter_kinds`: all_pass → qualitative, `numeric` → numeric, else descriptive) — numeric: `result`'s leading number, else `value` only when it is a **pure non-zero number** (`float()` strict — on COA AMB rows `value` carries the acceptance text, `NMT 1 PPM` / `3.5 - 5.0` / `Specification`, whose digits are a limit, never a measurement; the form fills "0" by default, so 0 there is unset), else NO DATA; qualitative: the Pass-token test of `result` (ND / free text is not a pass — today's per-lot rejection stays), an empty result is NO DATA; descriptive: nothing (the words stay in `_raw_by_lot`). `_build_lots(params=None)` takes the parameters; `simulate_blend` builds them first and passes them (direct callers without params get content-typed rows as before). Class-1 rows with no number anywhere read **NO DATA** (status "", neither Pass nor Fail; `predicted_value` stays the column's 0 and is never read); the row note names the lots left out and their mass; the return carries `no_data` ({parameter: lots, mass_kg, lots_used, mass_used_kg}) and `no_data_estimate`.
- **`formulation/engine.py`** — `Lot.values` may hold `None`/absent = NO DATA; `_mass_avg`, `_ph_hplus`, `_worst_case` read only the lots with a real number (`_is_number`: never a bool), `_all_pass` only the lots with a bool; `_within_spec(None, …)` → None; `BlendResult` gains `lots_used`, `lots_no_data`, `mass_used_kg`, `mass_no_data_kg`, and its note names the lots without data. The arithmetic for lots that have data is unchanged (the EXAMPLE CUSTOMER A F-2886-26 lock and the self-test values hold).
- **Not changed:** the qualitative per-lot rule, `_per_lot_pass` / `_all_pass_state` / `_descriptive_text`, `_num` (float-strict, still used by `_descriptive_text` and `_release_from_measured`), the form, the solver, the Raven reader, `coa_amb2.py` scoring, ND semantics (TASKS-282), the COA AMB2 workflow. `propuestas._coa_values` (the report's per-lot cell) still reads `value` before `result` — reported, not touched.
- Tests: `tests/test_13_12_7.py` (Hugh's 1.7/2.22 → 1.96 example against NMT 3 and NMT 2, 70/30 masses, over-limit blend, NO DATA naming, pH/worst-case with a lot without data, qualitative unchanged, the reader's precedence table, the preview's return shape).
## 13.12.8 — 2026-11

**Code only — no fixture, no patch, no schema change.** `bench --site <site> clear-cache` and a restart; no `migrate`. (Branched from main after 13.12.6; `version.txt` / `__init__.py` will conflict trivially with 13.12.7's bump when the second of the two PRs is merged — take the higher number.)

### COA AMB2: ND / "not analysed" is N/A, never Fail (TASKS-282 Part A)
- **Why.** A COA AMB2 on a pure-powder lot is the analytical INPUT of a formulation, not a verdict against a TDS (Hugh, 2026-11-03): the verdict belongs to the new mix. Today `ND` scored Fail against any NMT / range / NEGATIVE specification (`check_parameter_compliance` → `_num("ND")` is None → False), and a lot with 34 ND cells read "Quality: Fail".
- **`coa_amb2.py`** — `_NA_TOKENS` / `_is_na()`: a result that is exactly (case-insensitive, whitespace-collapsed, trailing dot stripped) one of `ND`, `N/D`, `N.D`, `N D`, `NOT DETECTED`, `NO DETECTADO/A`, `NOT DETECTABLE`, `NO DETECTABLE`, `NO DISPONIBLE`, `NOT AVAILABLE`, `NOT ANALYZED`, `NOT ANALYSED`, `NO ANALIZADO/A`, `NOT TESTED`, `N/A`, `N.A`, `NA`, `-`, `—`, `–` → row `status` **N/A**. `evaluate_overall_result`: N/A rows are set before the Pending test and leave `total`, so `pass_percentage` / `tested_percentage` speak of the rows that can be scored (all-N/A → 0 / 0, overall **Pending**); Fail only for a measured number outside its non-zero bound or a qualitative Fail; scored rows all Pass with N/A rows beside them → **Pass / Compliant**; Pending rows (blank) with passes and no fails → **Partial / Under Review** as before, N/A rows not counted as pending. `get_test_summary` adds `na` and `na_parameters` (`total` excludes N/A); *Validate All Tests* says "… ; n N/A (no data, not scored): names". `calculate_child_table_status` mirrors the rule.
- **TASKS-282a (Hugh, 2026-11-03):** a "below the limit" cell that carries **no number** — `<LOQ`, `< LOQ`, `<LOD`, `<MDL`, `<DL`, `≤LOQ`, `BLQ`, `BDL`, `BELOW LOQ` / `LOD` / `DETECTION LIMIT` / `QUANTIFICATION LIMIT`, their Spanish spellings — is **N/A** too (rule: starts with `<` / `≤` and holds no digit, or is one of the listed words); the BOM Formula reader already read them as NO DATA, so the two agree. A `<` followed by a digit is never N/A.
- **Unchanged:** `<10`, `< 10`, `<10 CFU/G`, `<0.021 PPM` keep their number (Pass vs NMT 100 as today); NEGATIVE / NONE / descriptive text against presence or qualitative specifications keep today's result; `validate_numeric_result` / `validate_test_parameters` (the submit-time guard) untouched; COA AMB (v1) untouched — its own `_num` / `check_parameter_compliance` are a separate copy. No patch rewrites stored statuses: a Draft is re-scored by *Validate All Tests* as before.
- Tests: `tests/test_13_12_8.py`.

## 13.12.6 — 2026-11

**Fixture only — no code, no patch, no schema change.** Needs `bench migrate` (fixture sync re-imports the Workflow record); `clear-cache` as before (the Workflow is cached with the DocType meta).

### COA AMB2: Quality's approval is the end of the workflow (TASKS-280 / 280c)
- A COA AMB2 carrying a real out-of-limit result could never finish: the last step, *Submit for Sales Approval → Certificate Shared*, submits the document, and `validate_numeric_result` (correctly) refuses an out-of-limit value on submit — so Quality's only way out was to falsify the number or leave the certificate open. Hugh's ruling (REPLY-TASKS-280, 2026-11-03): Quality approval is the end; the measured value is kept as measured.
- `fixtures/workflow.json`, record `submit_and_start_workflow` (COA AMB2) only: the two **`Submit for Sales Approval`** transitions (Quality User, Quality Manager), the **`Certificate Shared`** state (docstatus 1) and — because only that state could reach it (Frappe refuses a draft → cancelled transition) — the 13.12.4.1 **`Cancel`** transition and the **`Cancelled`** state (docstatus 2) are removed. **`Approved` stays docstatus 0 and is the final state**; *Approve* (Quality Manager, no self-approval) is the last forward transition; both *Reject* rows stay. Six states, seven transitions, every state docstatus 0. Texts, roles and flags of every remaining row unchanged; the COA AMB twin (`submit_and_start_workflow_1`), the TDS and BOM Formula workflows, `workflow_state.json`, `workflow_action_master.json` and the hooks filter untouched (other workflows still link `Certificate Shared`, `Cancel` and `Cancelled`).
- **No guard change, no code change.** The out-of-limit guard, the result evaluator and the BOM Formula reader are as in 13.12.5. Row Pass/Fail and `overall_result` are computed by *Actions → Validate All Tests* (`validate_all_tests`) at docstatus 0 — the workflow itself does not evaluate; a result edited after the button is pressed is stale until it is pressed again.
- **Cost of docstatus 0 as the end:** nothing a submit used to do happens at Approved — no `on_submit` (PDF, batch status, quality e-mail, audit row, Item quality status), no `approval_date` / `approved_by` (set only at docstatus 1), no signature requirement, no Cancel/Amend (Frappe cancels submitted documents only — Reject → Draft is the correction path). `get_batch_quality_data` (`docstatus: 1`, no caller in any app) keeps returning no COA AMB2. A document already in `Certificate Shared` or `Cancelled` would be refused on its next save ("not a valid Workflow State") — none exists on prod per TASKS-280c (COA2-26-0001 Draft, 0002 Approved, 0003 Draft); check before the cut: `SELECT name, workflow_state, docstatus FROM \`tabCOA AMB2\` WHERE workflow_state IN ('Certificate Shared','Cancelled') OR docstatus != 0`.
- **Open Workflow Action rows:** the fixture import deletes and re-inserts the Workflow; the Open row a document holds for its current state is untouched and stays Open (Frappe closes it only on the next state change, Reject here). On prod the Open `Approved` row of COA2-26-0002 remains; its only live action is Reject.
- **Rollback** (older image + migrate): the previous fixture re-imports the eight states / ten transitions; a COA left in `Approved` is still `Approved` and may then be pushed to `Certificate Shared` again — subject to the submit guard.
- **Not in this release — task (c):** the BOM Formula reader change (`_build_lots` reading `result` before `value`), without which the measured number never reaches a blend. Tests: `tests/test_13_12_6.py` (fixture shape, Frappe's own transition rules, nothing else moved, no code rode along); `test_coa_amb2_cut1.py` updated to the seven rows / six states.

## 13.12.5 — 2026-11

**Fixture only — no code, no patch.** Needs `bench migrate` (fixture sync).

### Quality Manager may cancel and amend a TDS (TASKS-270b)
- `fixtures/custom_docperm.json`: Custom DocPerm **TDS Product Specification · Quality Manager · level 0 · every permission** (select, read, write, create, delete, submit, cancel, amend, report, export, import, share, print, email, mask; `if_owner` 0) — the row Hugh saved in Role Permission Manager on prod on 2026-11-02, so that after 13.12.4.1's `Approved → Cancel → Cancelled` a Quality Manager also gets Frappe's **Amend** on the cancelled TDS (the role had `amend` 0 / `cancel` 0 / `submit` 0 there). Name `tds-l0-quality-mgr` (explicit, as the BOM Formula rows); the name joins the hooks export filter.
- **Read before the cut:** prod's Desk-made row carries its own hash name. Fixture sync upserts by `name` and never deletes, so this row lands **beside** prod's (two identical rows for the same DocType / role / level; permissions are the union, so nothing changes functionally) until the fixture carries prod's name — then they are one. The 13.12.4 / 13.12.4.1 migrates carry no TDS Custom DocPerm row at all (filter: BOM Formula rows + six COA AMB2 rows by name) and therefore cannot touch prod's Desk-made row.

## 13.12.4.1 — 2026-11

**Fixtures only — no code, no patch, no schema change.** Needs `bench migrate` (fixture sync) like 13.12.4; `clear-cache` as before.

### `fixtures/property_setter.json` is prod's own export (TASKS-270 item 1)
- The 13.12.4 migrate would have re-imported the file's 300 Property Setters over the 81 rows a System Manager saved in Customize Form on 2026-10-28/10-30 (Item, 8 transaction DocTypes, 5 stock DocTypes), setting 32 values back: `base_rounded_total-hidden`, `rounded_total-hidden`, `rounded_total-print_hide`, `disable_rounded_total-default` 1 → 0 on Delivery Note, Purchase Invoice, Purchase Order, Purchase Receipt, Quotation, Sales Invoice, Sales Order, Supplier Quotation. The file is now prod's export of 2026-11-02 (Frappe's own serialisation, main's filter; REPLY-TASKS-269a, sha256 `c1fe57b8…2b31` before the repo's trailing newline): **329 records** = main's 300 + 29 prod UI customisations made after the last export, 102 records updated (the 32 values, 60 `module`, 11 `is_system_generated`, `modified` on 102).
- **Caveat (Hugh's default, not solved here):** the four **Sales Invoice** rounded-total values are also shipped by mexico_einvoice's `custom/sales_invoice.json` with value 0, and `sync_customizations` runs after `sync_fixtures`, so they revert on the cut and are re-applied in Customize Form afterwards. The 43 exported rows that other apps also ship (42 mexico_einvoice, 1 erpnext_mexico_compliance) were already in the file and stay as they are.

### Three workflows: `Cancelled` state + `Cancel` transition (Quality Manager), as Desk 2026-11-02 (TASKS-270 / 270a item 2)
- An approved TDS (or a shared COA) could not be corrected: none of the three workflows had a transition to a docstatus-2 state, so Frappe hid Cancel/Amend. `fixtures/workflow.json` now carries, exactly as saved in Desk on prod on 2026-11-02, one state **Cancelled** (doc_status 2, allow_edit Quality Manager) and one transition to it, allowed **Quality Manager** only, on each of: *TDS Approval Workflow* (TDS Product Specification: **Approved → Cancel → Cancelled**; 8 states / 7 transitions), *submit_and_start_workflow* (COA AMB2: **Certificate Shared → Cancel → Cancelled**; 8 / 10), *submit_and_start_workflow_1* (COA AMB: **Certificate Shared → Cancel → Cancelled**; 8 / 9). No other row changes; no System Manager row, no Amended state, no Reopen from Cancelled.
- The state and action are Links; a fresh site has neither master, so `Cancelled` joins `workflow_state.json` and `Cancel` joins `workflow_action_master.json`, and both names join the hooks export filter (the hooks block's own rule since 2026-08-06).

## 13.12.4 — 2026-11

**Needs `bench migrate`** (fixture sync: one Client Script record changes; no patch, no schema change). Also one form script, so `bench --site <site> clear-cache` after the image swap as in 13.12.3.

### TDS form: the dead `your_app.*` calls are gone (C18, TASKS-266 item 1)
- **Fixed: every Item change on a TDS raised red dialogs.** `tds_product_specification.js` called `your_app.quality.doctype.tds_product_specification.tds_product_specification.get_item_details` / `get_latest_tds_version` (and `create_new_version` behind *Create New Version*, `get_latest_tds_version` again behind *Copy from Latest*) — a module that was never part of this app; each answered HTTP 417 "App your_app is not installed" and the callbacks never ran. The four functions and the two buttons that only reached them are removed; nothing is resurrected. `item_code` is still set on Item change by the *TDS Version* Client Script; the naming-series rewrite rule (`update_naming_series`) is unchanged.
- **Not changed here:** four scripts that 404 on every desk page (`warehouse_temperature.js`, `sales_order_upload.js`, `sales_invoice_upload.js`, `documents_panel.js`) are `app_include_js` entries of **other apps** (`raven_ai_agent/hooks.py:13-15`, written as `raven_ai_agent/public/js/…` instead of `/assets/raven_ai_agent/js/…`, one file missing; `rnd_warehouse_management/hooks.py:38`, file missing) — not amb_w_tds's to fix.

### *TDS Version* Client Script: never writes TDS Settings; *Generate Version* sets `custom_version` (TASKS-266 item 2)
- **Fixed: the second red dialog on every Item change and on every new TDS** ("Naming series must start with the prefix: TDS-SET"). The script tried to keep one TDS Settings record per item (`frappe.client.get_list` by `item_code`, then `frappe.client.insert` / `set_value` of `last_sequence_used`) — but TDS Settings is a **Single**, the server refused every insert and nothing was ever written. The script no longer touches TDS Settings; the sequence suggestion now reads the highest `tds_sequence` among the same item's TDS records and fills `tds_sequence` only when it is empty.
- **Fixed: `custom_version` was never updated by anything.** *Generate Version* now writes the generated string (`V1.<item>-Date:yy/mm/dd*NNNN`) into `custom_version`, and still into `tds_version` as before (so the naming-series rewrite keeps behaving as it did).
- Fixture record only (`fixtures/client_script.json`): **this is what makes the cut need `bench migrate`.**

### Fixture export filter + 13.12.3 wording (TASKS-266 item 3)
- `AMB Cost Factors` and `Quotation Item Escalated` (custom DocTypes that exist only on production) are out of `_AMB_W_TDS_DOCTYPES` (new `_PRODUCTION_ONLY_DOCTYPES`, import-time assert). Measured on the sandbox: `bench export-fixtures` on main pulled 5 of their records into the base files (1 Custom Field, 1 Property Setter, 2 Client Scripts, 1 Server Script); on this branch 0.
- The 13.12.3 entry, README row and the comment above `sc5v2_fetchCAVMap` said nginx answered the long request line; measured on prod (REPLY-263) it is gunicorn's default `limit_request_line` (4,094 bytes) — corrected.

### Sub-lot titles (G1, TASKS-266 item 4)
- `auto_set_title` lives in **amb_w_spc** (`sfc_manufacturing/doctype/batch_amb/batch_amb.py`), not in this app, so the fix is an amb_w_spc change delivered as its own branch/PR (`fix/g1-sublot-title-stable`: the stored title of a level-2/3/4 sub-lot stays unless the record is new, has no title, or its parent/level changed; no data patch, existing titles untouched). This entry only records that the two ship together as 13.12.4.

## 13.12.3 — 2026-11

**Code only** (no patch, no fixture, no DocType JSON change, nothing `bench migrate` would write). The file is a `doctype_js` script: Frappe hands it to the browser inside the DocType meta (`getdoctype` → `__js`), and that meta is cached server-side, so the change takes effect with the new image, a container recreate **and `bench --site <site> clear-cache`** (no `bench build`; a browser hard reload alone is not enough while the old meta is cached — measured in the sandbox).

### TDS "Parameter Selection" picker: the Customer-Specific Specification lookup no longer times out (TASKS-261)
- **Fixed: on every TDS that has a TDS Customers row the tab showed "Catalog load timed out (10s)" on load and on *Reload picker*.** `sc5v2_fetchCAVMap` in `phase_1c_tab_v2.js` asked for the customers' Customer-Specific Specification rows with `frappe.db.get_list`, which Frappe sends as a **GET** with the filters in the query string, and that filter carried **every parameter name the picker renders** (`parameter in [...]`, 174 names for a powder item, ~4.4 KB of query string in the sandbox, ~8 KB measured on prod). on prod, gunicorn refuses a request line longer than its default `limit_request_line` (4,094 bytes) with a 400 before Frappe sees it — nginx/traefik only relay that page (wording corrected in 13.12.4; measured on prod, REPLY-263); the picker awaited that promise and the watchdog fired. A TDS with no customer row never made the call, which is why the tab worked there.
- **Now:** the same lookup is one **POST** (`frappe.call` → `frappe.client.get_list`, the arguments travel in the body) that asks only for `customer in [...]`, `status = Approved`, `is_active = 1`, same fields, `limit_page_length = 0`; the rows are then matched against the rendered parameter names in the browser (a `Set`). Same map comes out, so the 🎯 CSS badges, the header count and *Add Selected* behave as before. The query string of the request is now 0 bytes regardless of catalog size.
- **Not changed:** the per-selection lookup inside *Add Selected* (one parameter name per request, ~530 bytes, well under the limit) is still a GET; `api/picker.py`; everything else in the file. The `your_app.*` calls in `tds_product_specification.js` are reported separately, not touched.

## 13.12.2 — 2026-10

**Code and docs only** (no patch, no fixture, no DocType JSON change, nothing `bench migrate` would write; the change takes effect with the new image and a container recreate plus a cache clear, because it is a Python module and two form scripts).

### One Batch Reference picker for COA AMB and COA AMB2 (TASKS-238/239)
- **Fixed: the COA AMB2 Batch Reference dropdown listed nothing.** It asked `docstatus = 1`, but Batch AMB is not submittable (its rows are always `docstatus 0`), so no batch could ever match; the COA AMB copy had been relaxed in June and the COA AMB2 copy was never updated. Both forms now call **one** whitelisted query, `amb_w_tds.amb_w_tds.api.batch_picker.search_batches`; neither carries a filter of its own any more (a unit test fails if one comes back).
- **The rule:** every Batch AMB whose `batch_status` is not Cancelled and whose `quality_status` is Pending, Hold or not yet set. **No item filter**: the product on a COA and the item on a batch sit at different levels of the Item tree, so each dropdown line shows the batch id, the batch's item and `quality status / batch status`, and the person chooses. Search text matches the batch id, title, golden number and item; newest first; paged; the user's Batch AMB read permission applies as for any Link search.
- **Fixed: the BOM Formula gate no longer takes a COA AMB2 for a batch's certificate through `batch_reference` alone.** `BOMFormula._resolve_coa` step 3 now counts only a submitted COA AMB. Nothing compared a COA AMB2's product with the batch's item, so with the picker open a COA AMB2 linked to the wrong batch would have satisfied the gate for that batch, and a newer one would have beaten an older correct COA AMB. **Accepted trade-off, until Cut 2b: a COA AMB2 satisfies the gate only through the explicit line link (`source_coa_amb2` + `source_coa_doctype`), not through the batch.** No existing result changes: there is no submitted COA AMB2 on the sandbox, and prod has one draft, none used.
- **Finding, not changed: `Formulation Settings.default_coa_source` is read by no code.** It is only stored (two patches write it, the Select defines it); the gate behaves the same under "COA AMB" and "COA AMB2". Whether it should work is a separate ruling.
- **Not changed:** COA AMB's submit and cancel (their invalid `quality_status` writes and Error Log rows stay as reported in REPLY-TASKS-237), `coa_amb.py`, `coa_amb2.py`, the Cut 2a guard, the item match, every Cut 2b item.

## 13.12.1 — 2026-10

**Requires `bench migrate`** (no patch, no schema change; the change is code only).

### COA AMB2, Cut 2a (TASKS-233)
- **Fixed: a COA AMB2 submit that carries a `batch_reference` still wrote one Error Log row, "COA AMB2 - Batch Update".**
  `update_batch_status` handed the COA AMB2 name to `Batch AMB.coa_reference`, a Link to COA AMB, so Frappe's link
  validation refused it (and `quality_status` was set to "Pass", which is not one of its options Pending / Passed /
  Failed / Hold). That update has never succeeded, so skipping it changes no data. Now the Batch AMB write is skipped
  when the field cannot hold a COA AMB2 name (read from the meta, so the same code writes once Cut 2b makes the field
  point at COA AMB2), `quality_status` is no longer written, and one Info comment on the COA AMB2 says "Batch not
  updated: link to COA AMB2 not available yet". Any other failure of the batch step is still logged.
- **Fixed: the same for the cancel.** Cancelling a batch-linked COA AMB2 wrote `quality_status = "COA Cancelled"`
  (not one of the field's options) and logged one more Error Log row, and because the batch was saved, the Batch AMB
  controller (`amb_w_spc`) also tried to announce a quality-status change that could never stick (a second row where
  the outgoing mail account fails, and a real e-mail where it works). The cancel now uses the same guard: when the
  Link cannot hold a COA AMB2 name the batch is not touched and one Info comment on the COA AMB2 says "Batch not updated
  on cancel: link to COA AMB2 not available yet"; when it can (Cut 2b), `quality_status` is still never written, a note
  is left on the batch and nothing is saved. What a cancelled COA should do to a batch is Cut 2b. `coa_amb.py` and every
  other DocType are untouched.
- **Corrected the 13.12.0 wording of the six new permission rows** (CHANGELOG, `docs/coa-amb2-cut1.md`): each row is
  now listed as shipped. The rows themselves did not change, and a test now compares the table in the docs with the
  rows in `fixtures/custom_docperm.json`.

## 13.12.0 — 2026-10

**Requires `bench migrate`** (no patch; the new permission rows and the workflow row arrive through the existing fixture sync).

### COA AMB2, Cut 1 (TASKS-227)
- **Permissions mirrored from COA AMB.** COA AMB2 gains six Custom DocPerm rows, one per role, exactly as follows
  (every flag not named is 0): **Quality Engineer** read / write / create / report / print;
  **Quality User** read / write / create / delete / submit / report / export / print / email / share;
  **RND Manager** all twelve (read, write, create, delete, submit, cancel, amend, report, export, print, email, share);
  **Manufacturing User**, **Sales Manager CRM** and **Stock User** read / report / export / print / email / share.
  Quality Inspector, Quality Manager and System Manager keep the rows they have; COA AMB's duplicate rows are not copied (a role with two differing rows becomes one row holding
  their union). Marketing Manager is not added: COA AMB has no row for it. The rows ship in
  `fixtures/custom_docperm.json`; the `hooks.py` Custom DocPerm fixture entry now also names the six COA AMB2 rows, besides
  `BOM Formula`, selecting the six COA AMB2 rows by name, so a re-export keeps them and drags in nothing else. No patch, no data change.
  Why a fixture: COA AMB2 already runs on Custom DocPerm rows on every site, and a standard DocType's JSON
  permissions are not applied while Custom DocPerm rows exist, so editing `coa_amb2.json` would change nothing.
- **Workflow.** Quality Manager may now press "Submit for Sales Approval" (Approved -> Certificate Shared, the real
  submit) on COA AMB2's workflow `submit_and_start_workflow`; Quality User stays allowed. One transition row is added to
  `fixtures/workflow.json`; the other seven transitions, the states and the COA AMB twin workflow are unchanged. The
  workflow is delivered by the fixture (every migrate re-imports it), so no patch is needed. A user who holds both
  roles sees the action twice in the Actions menu (Frappe lists one entry per allowed role); both do the same thing.
- **Submit email.** `notify_quality_team` now links to `/app/coa-amb2/<name>` (it pointed at `/app/coa-amb/`, the other
  DocType) and tells only the enabled Quality Managers plus the owner and `approved_by` (de-duplicated; never
  Administrator or Guest). Quality Inspector, Quality Analyst and the batch production manager are no longer notified.
- **Three Error Log rows no longer written on every COA AMB2 submit** (COA AMB2 only; `coa_amb.py` is untouched):
  the product update and its revert write the Item fields `last_coa_date`, `last_coa_result`, `last_coa_reference`
  only when the site has them (no site does, and no field is added); the quality-audit step is skipped when the
  `Quality Audit` DocType is absent (Frappe 16 has none, and none is added); the "Notification sent" note is added as
  comment type `Info` (Frappe 16 refuses `Email`), still after the mail has gone. Any other failure still goes to `log_error`.
- **Gate warning.** `BOM Formula.simulate_blend` still builds the blend from the lines that resolve a COA, and the
  acceptance rule is unchanged. A line skipped because it has no COA is now named (row number and item code) in an
  orange message and in two new result fields, `skipped_no_coa` and `warning`. No computed number changes.
- Not in this release: `Formulation Settings.default_coa_source` (stays COA AMB), any patch, the real/authorized pair,
  remark field, Batch AMB link, creation path and labels (Cut 2).

## 13.11.3 — 2026-10

**Requires `bench migrate`** (no patch; the change is what a migrate no longer does).

### Removed: the FMIX/MEMCAL sample formula fixtures
- Remove the FMIX/MEMCAL sample formula fixtures so a fresh install/migrate creates **no demo
  formulas** (prod stays clean). The file `amb_w_tds/fixtures/bom_formula.json` shipped seven
  sample BOM Formula records (`MEMCAL-T1` … `MEMCAL-T6` and `FMIX-0307-STEP1` with its four Mix
  Input lines). It was never listed under `fixtures` in `hooks.py`; Frappe imported it only because
  it sat in the fixtures folder, and re-imported it on every migrate.
- **Existing sample records on systems that already have them are left in place (no deletion);
  they are simply no longer re-imported or reset.** No patch touches them and no Workflow Action
  is generated for them.
- No code, schema, workflow, role, report, Print Format or release-logic change. The fixture
  mechanism for the real doctypes (Custom Fields, Custom DocPerms, Workflow, Mixing Equipment,
  Formulation Settings defaults, Print Format) is unchanged.
- Nothing in code, reports, Print Formats, JS or tests referenced the samples by name.

## 13.11.2 — 2026-10

**Requires `bench migrate`** (one patch; a BOM hook).

### Fixed: "Liberar a producción" crashed with "Duplicate Name: BOM BOM-0307-006 already exists"
- **Cause:** ERPNext's `BOM.autoname` picks the next `BOM-<item>-NNN` while **skipping amended
  BOMs**. On this site, amendments are named "Default Naming", so they take plain numbers
  (e.g. `BOM-0307-006` is an amendment of `-005`). The picker therefore re-proposes an existing
  name.
- **Release:** the release now names its BOM explicitly, **`BOM-<item>-NNN` counting amended BOMs**
  (here `BOM-0307-007`), with one retry. There is no new prefix: the released BOM is identified by
  `bom_formula`.
- **Every BOM creation path, including the manual "New BOM" dialog:** a BOM `autoname` hook runs
  after ERPNext's and moves the name to the next free number **only when the proposed name already
  exists**. Names that would not collide are untouched, and no existing BOM is renamed.

### BOM amendments use "Amend Counter"
- Patch `v13_11_2_bom_amend_counter`: in Document Naming Settings it sets **only** the BOM
  amendment override to **Amend Counter**. The global setting and all other rows are untouched,
  and it is idempotent.
- **Future** BOM amendments are named `BOM-<item>-NNN-1` instead of taking the next plain number.
  It renames nothing.
- ⚠ Amending one of the **existing** amendments that already took a plain number (e.g.
  `BOM-0307-006`) gives Frappe's counter name `BOM-0307-7`. This is Frappe's Amend Counter
  rule; the BOM hook above still keeps new BOMs collision-free.

### Liberar makes the released BOM the item's default ("first plan")
- **Changes the 13.11.0 behaviour (`is_default = 0`).** The released BOM is created with
  `is_default = 1`, and ERPNext's own `manage_default_bom` unticks the previous default on submit.
  Exactly one default remains, which is asserted.
- **The demotion is logged** as a comment on the BOM Formula and on the new BOM, naming the
  previous default, so a planner can tick it back.
- **A re-release (reuse of "BOM liberada") never touches defaults.** Existing Work Orders keep
  their own BOM.

## 13.11.1 — 2026-10

**Requires `bench migrate`** (the workflow fixture changed). No data or schema change.

### Fixed: the approval workflow was hard to see on the BOM Formula form
- The workflow state badge did not show, because the workflow had `override_status` = 1
  ("Don't Override Status"), which keeps Frappe from using the workflow state as the form's
  indicator. It is now 0, so the badge shows Borrador, En Revisión, Autorizado, Liberado or
  Rechazado.
- Every state stays at docstatus 0, so BOM Formula remains non-submittable and the migrate
  changes no document.
- The role-gated transitions were always offered, in Frappe's **Acciones** menu. The
  "Propuesta" buttons did not suppress them.
- **New line at the top of the form:** "Estado: <estado> · Siguiente acción: <acciones>
  (menú Acciones)", or "Sin acción disponible para su rol". It is built from the same
  transitions Frappe offers the user, so the next step is obvious.

## 13.11.0 — 2026-10

**Requires `bench migrate`.** After it, verify that the workflow "BOM Formula Aprobación"
imported and that each role can make its transitions.

### BOM Formula approval workflow
- Workflow **"BOM Formula Aprobación"** on BOM Formula: Borrador → En Revisión →
  Autorizado → **Liberado** / Rechazado. It ships as a fixture, together with its 5
  Workflow States and 6 Actions.
- **BOM Formula stays non-submittable.** The workflow runs on a new `workflow_state`
  field, and every state is a draft (docstatus 0).
- Transitions, each limited to one role:

  | from | action | to | role |
  |---|---|---|---|
  | Borrador | Enviar a revisión | En Revisión | Quality Engineer |
  | En Revisión | Autorizar | Autorizado | Quality Manager |
  | En Revisión | Devolver | Borrador | Quality Manager |
  | Autorizado | Liberar a producción | Liberado | Marketing Manager (Dirección) |
  | Autorizado | Rechazar | Rechazado | Marketing Manager |
  | Autorizado | Devolver a Calidad | Borrador | Marketing Manager |

- Who can edit in each state:
  - **Borrador:** Quality Engineer, Quality Manager, RND Manager, Manufacturing Manager,
    Manufacturing User, System Manager;
  - **En Revisión:** Quality Manager;
  - **Autorizado, Liberado, Rechazado:** Marketing Manager.
- **The state drives `cost_approval`**, so the two never disagree: Autorizado and Liberado
  mean approved, Rechazado means rejected, En Revisión means requested, and returning to
  Borrador withdraws an approval or rejection.
  - The 13.10.0 stamps follow: *Autorizado por* is the user who authorized, and *Fecha de
    autorización* is when.
  - With the workflow active, cost authorization is given by the "Autorizar" transition,
    not by setting the field by hand.
- **Existing records** without a state are set to Borrador when the workflow is installed,
  by Frappe's own workflow default.

### Liberar a producción builds a standard BOM
- New `amb_w_tds/formulation/release.py`, a small builder on ERPNext's native BOM. It does
  not reuse `BOMService.create_standard_bom` (an MRP-BOM copy tied to a Batch AMB, with
  `is_default` forced to 1 and its own commit).
- The BOM is built for the formula's product:
  - `quantity` = the Mix Input total (kg);
  - one item per Mix Input row: the row's Item (else its Batch AMB sublot's item), with
    qty = kg and uom Kg;
  - `bom_formula` = the source formula;
  - `is_active` 1, **submitted**, so a Work Order can use it.
- **Nothing is written unless every row resolves.** The release fails if any Mix Input row
  has no resolvable Item or a kg ≤ 0, or if the product's stock UOM is not Kg, and the
  message names the rows.
- **Default BOM:** `is_default` is requested as 0. ERPNext still makes the BOM the item's
  default when the item has no default BOM at all; it never takes the default away from an
  existing BOM.
- **Back-reference:** a new read-only **"BOM liberada"** field on BOM Formula.
- **Idempotent on that field:** if the released BOM is still submitted and active, it is
  reused. Other BOMs that merely carry `bom_formula` (some were tagged by hand) are never
  searched or touched.
- The BOM is built server-side, bypassing permission checks only on the Autorizado →
  Liberado transition. **No role gets a general right to create or submit BOMs.**

### Access
- **Marketing Manager** (Dirección): read, write and report on BOM Formula (level 0), and
  access to the "Propuestas de Formulación" report.

### Note
- The 7 fixture sample formulas (`FMIX-*`, `MEMCAL-*`) are re-created at every migrate, so
  they return to Borrador each time. They are not meant to be released.

## 13.10.0 — 2026-10

**Requires `bench migrate`** (doctype and Custom DocPerm changes).

### BOM Formula: Propuesta actions on the form
- A **"Propuesta"** button group on BOM Formula (`bom_formula.js`), shown only to users
  who can run the "Propuestas de Formulación" report:
  - **Generar PDF y Excel** renders the Propuestas PDF (the Print Format) and Excel (the
    report's own export) for the record's product and Sales Order, and attaches both to
    the record as private files.
  - **Compartir** opens Frappe's share dialog, for users with the share right.
  - **Enviar a Dirección** is a supporting action. It asks for confirmation, then emails
    both files to the configured Dirección recipients. With none configured it sends
    nothing and says where to set them.
- Server methods are in `amb_w_tds/formulation/propuesta_actions.py`. Each call is checked
  against the report's own rule: its roles, plus the "report" right on BOM Formula, plus
  read on the record. Recipients never come from the caller.

### Formulation Settings: "Destinatarios de Dirección"
- A table of Users who receive "Enviar a Dirección", empty by default. The administrator
  fills it in on each site; no address ships in the app.

### Permissions on BOM Formula (cost stays visible to Calidad)
- **Quality Manager** and **Quality Engineer**: read, write, create, report, print, email
  and export, at permission level 0. Calidad prepares and authorizes, and sees cost. No
  delete, submit or cancel: release to production stays with the existing authority.
- **report = 1** for Manufacturing Manager, Manufacturing User and RND Manager.
  Previously only System Manager could run reports on BOM Formula, so these roles hit
  "You don't have permission to get a report on: BOM Formula".
- "Propuestas de Formulación" report roles gain Quality Manager and Quality Engineer.

### Calidad authorization
- Recorded in the existing fields: **Autorización de Costo** (`cost_approval` =
  approved) and **Autorizado por** (`cost_approved_by`).
- `cost_approved_by` was read-only and nothing ever set it. It is now stamped with the
  user, together with a new read-only **Fecha de autorización** (`cost_approved_on`),
  when the approval becomes "approved", and both are cleared when it is withdrawn.
- `cost_approved_on` is the only new field; no change history was kept on BOM Formula.
- The formal approval Workflow (Borrador → Autorizado Calidad → Dirección → Liberado)
  is a separate, later task.

## 13.9.1 — 2026-10

**Requires `bench migrate`** (the Print Format fixture changed).

### Fixed: Propuestas de Formulación judged nothing on real data
- Without a TDS filter, the report looked the TDS up by an exact match of
  `TDS Product Specification.product_item` to the proposal's `product_sku`. Production
  TDS name a longer descriptive Item, so every proposal showed "SIN TDS".
- Now, per proposal: the explicit TDS filter if given, else **the proposal's own
  `target_tds`**, else "SIN TDS". The Item-name lookup is gone.
- A draft TDS judges, as the gate's Simular already does, but every verdict on it is
  labelled "TDS en borrador" and counted apart. A cancelled or missing TDS is refused
  ("TDS CANCELADA" / "TDS NO EXISTE"), with no pass/fail.
- Report, Excel and PDF use the one resolution. The "PDF para Dirección" button now passes
  the report's `tds` and `pedido` filters; an empty Pedido means all orders. Before, the
  PDF could judge and scope differently from the screen.
- Each verdict shows its basis:
  - a "TDS aplicada" column in the report and Excel;
  - "TDS aplicada" and the bounds per proposal in the PDF;
  - one spec header only when every proposal used the same TDS with the same status.
- The headline columns (Acemannan, Aloína, Arsénico) take each proposal's own parameter
  from its own TDS. A column carries a UOM in its header only when all proposals agree;
  otherwise each value names its parameter and UOM.
- The report's TDS filter offers any approved or draft TDS. It used to offer only TDS of
  the product's exact Item, the same miss.

## 13.9.0 — 2026-10

**Requires `bench migrate` on every site.**

### BOM Formula formulation form onto `main` (phase-g `a2b6d8c`)
- `phase-g/g0b-2a` (`a2b6d8c`) merged into `main` with no conflicts. `main`'s own
  work since `3a8d1c5` (CI, README, the COA AMB `log_error` fix and its test) is kept.
- BOM Formula: 104 fields, 10 Tab Breaks (Pedido, Base, Selección de lotes, Mix,
  Predicción y puerta, Costo y autorización, Memoria de Cálculo, Ejecución, Juice,
  Trazabilidad). Mix and Juice are exclusive by `formula_type`, so a document shows 9.
- The `simulate_blend` gate (estimate → lab measures → release on the measured value),
  with COA resolution per Mix line.
- Child doctypes: BOM Formula Authorized Value, Candidate Lot, Memoria Line, Spec Filter;
  Formulation Settings; Mixing Equipment. Print Format "Materiales para formulación".
- Existing BOM Formula records keep their data: every field of the previous form
  survives with the same type; `formula_type` gains the option `Base`.

### Also carried by the phase-g line
- COA AMB2: COA AMB's fixed compliance methods ported.
- LOOP-1 lot identity resolver (`amb_lot_identity`).
- BUG208 customs valuation (`valuation.py`, `valuation_jinja.py`).
- Role home-page cleanup (`clear_stale_role_home_page`).

### New: report "Propuestas de Formulación"
- Script Report (BOM Formula) for one product and optionally one Sales Order. It lists
  the draft Mix proposals and, per proposal, shows the lot lines, the gate's weighted
  TOTAL and the compliance of that total against the product's TDS. A comparison row per
  proposal comes first. Export: Excel/CSV.
- Print Format "Propuestas de Formulación" (BOM Formula, Jinja), with a TDS header box,
  per-proposal tables, the comparison and Dirección's decision and signature block.
  Exports to PDF. The report's "PDF para Dirección" button opens it.
- The Script Report ships as a standard module file
  (`report/propuestas_de_formulación/`); a standard Report without a module file is
  deleted by `remove_orphan_entities()` at every migrate. The Print Format ships as a
  name-filtered fixture. Read-only: the report writes nothing.

### Transport note
- The migrate runs two patches new to production (`g1a_formulation_settings_defaults`,
  `g0b2a_source_coa_doctype`).
- Production's orphan table `tabBOM Formula Item` (3 rows, its DocType long deleted)
  is not touched by a migrate. Export it before the production migrate.
