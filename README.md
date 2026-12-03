# AMB W TDS

[![Version](https://img.shields.io/badge/version-v14.0.0-blue.svg)](https://github.com/rogerboy38/amb_w_tds/releases/tag/v14.0.0)
[![Frappe](https://img.shields.io/badge/frappe-v16.17.5-orange.svg)](https://github.com/frappe/frappe/tree/v16.17.5)
[![Python](https://img.shields.io/badge/python-3.14-blue.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](license.txt)

> Frappe / ERPNext app for AMB-Wellness: Technical Data Sheets (TDS), Certificates of
> Analysis (COA), BOM Formula and formulation, Sample Requests, Quotation AMB and the
> selling-side customizations that go with them.

---

## Current status (2026-10-06)

| Line | Commit | Date | What it is |
|------|--------|------|------------|
| `main` | `ceffabe` | 2026-08-16 | Trunk. CI runs on every push and pull request to `main`. |
| Production | `646ba26` (tag `prod-pin-646ba26`, "t9a") | 2026-09-10 | What production runs. Built from Phase E/F work plus the role home-page hotfix; not yet merged to `main`. |
| In flight | `phase-g/*` branches | 2026-09-08 → 09-11 | BOM Formula FoxPro-parity tabs and COA AMB2 compliance port. See [Work in progress](#work-in-progress-not-yet-on-main). |

**Version numbering.** The latest release tag is **v14.0.0** (the same commit as v13.8.1).
From **13.9.0** the package version in `amb_w_tds/__init__.py` and `version.txt` agree again;
13.9.0 is the next free minor on the 13.x line (`v13.8.0` is taken). See `CHANGELOG.md`.

---

## Relationship with `amb_w_spc` (required)

AMB-Wellness runs two companion apps on the same site. **`amb_w_spc` must be installed
alongside `amb_w_tds`.** Several features here call into DocTypes and controllers that
live there.

| App | Owns |
|-----|------|
| **amb_w_tds** (this repo) | TDS, COA, BOM / BOM Formula, Formulation, Quotation, Sales, Customer, CRM, HR-light and Logistics DocTypes and customizations |
| **amb_w_spc** | QC, Manufacturing, SPC, Stock, Warehouse and Work Order DocTypes, including the **Batch AMB** controller and **Plant Configuration** |

Rules of thumb:

- A DocType override for anything migrated to `amb_w_spc` (Batch AMB, etc.) belongs in
  `amb_w_spc/hooks.py`, not here. `override_doctype_class` in this app is intentionally empty.
- Fixtures are filtered by DocType, not by module, using `_AMB_W_TDS_DOCTYPES` in
  `amb_w_tds/hooks.py`. Shared ERPNext DocTypes go to whichever app has the dominant use.
- Sample Request AMB callers that need Batch AMB data are routed to `amb_w_spc`.

---

## Functional areas

The app defines **49 DocTypes** in the `Amb W Tds` module (`amb_w_tds/amb_w_tds/doctype/`).

### Technical Data Sheets
- **TDS Product Specification** and **TDS Product Specification V2**, with **TDS Settings**,
  **TDS Default Parameter**, **TDS Preservative**.
- Server-side FoxPro-style TDS PDF generation.
- Shelf-life auto-fill gated by substrate, so powder specs never take liquid text (T62).
- Quality Inspection Parameter picker with a 3-level family / sub-group / parameter tree
  (Phase 1C tab).

### Certificates of Analysis
- **COA AMB** and **COA AMB2**, with **COA Quality Test Parameter** and **COA Preservative**.
- Numeric and qualitative compliance scoring; a bound of `0` means "no bound", so NLT / NMT
  specs score correctly.
- COA workflow with a Reopen path, corrected parameter table and muted workflow emails.
- Governance rules: no self-approval, explicit Reject, AMB2 mirroring.
- FoxPro-format COA PDF via the print pipeline; COA numbers derived from the unique name.

### BOM Formula and formulation
- **BOM Formula** with child tables for amino acids, juice inputs, mix inputs and predicted
  analytics; **BOM Template**, **BOM Version**, **BOM Enhancement**.
- Formulation engine (`amb_w_tds/formulation/engine.py`) driving the Mix and Juice tabs,
  with calibrated coefficients and scrap parameters.
- **Formulation** workspace and Frappe v16 sidebar for the BOM Formula lane.

### Sales and sampling
- **Quotation AMB** and **Quotation AMB Sales Partner**.
- **Sample Request AMB** with net / tare / gross weight model, AMB control numbers,
  golden-number auto-fetch from the linked COA, COA and TDS print buttons, and a 4-role
  permission model encoded in the DocType.
- **AMB Pack Plan Item** child table on Quotation and Sales Order
  (`amb_w_tds/selling_edge/pack_plan.py`).
- Proforma print format **proforma_amb_26**.

### Cost and KPI
- **Amb KPI Factors**, **AMB Cost Factors**, **KPI Cost Breakdown**.
- **AMB Cost & KPI Dashboard** desk page (`amb_cost_dashboard`).

### R&D, regulatory and market
- **Product Development Project**, **Animal Trial**, **Product Compliance**,
  **Country Regulation**, **Certification Document**, **Market Research**,
  **Market Entry Plan**, **Distribution Organization** / **Distribution Contact**,
  **Preservative System** / **Preservative Composition**.

### Containers and lots
- **Barrel**, **Container Selection**, **Container Type Rule**, **Container Sync Log**,
  **Lote AMB**, **Production Plant AMB**, **Juice Conversion Config**.

---

## Work in progress (not yet on `main`)

These lines are newer than `main`. Some of them already run in production through the
prod pins listed below.

### Production pins (tags)

| Tag | Production date | Contents |
|-----|-----------------|----------|
| `prod-pin-6da3edd` | 2026-09-06 | t7: E-1 Sprint 1.1 content (MEMCAL coefficients, FMIX L1 proposal) and E-3 Mix Input native fields |
| `prod-pin-a4cd188` | 2026-09-07 | t8: F-L1 RND Manager DocPerm on BOM Formula; F-L2 retire stale AmbAgent adapters |
| `prod-pin-deb28f0` | 2026-09-08 | t9: E-4 Producción rulings (line_class, pH mass-average, RC 0.85, shelf life 730 days) |
| `prod-pin-646ba26` | 2026-09-11 | t9a: clear nine pre-v16 `Role.home_page` routes that 404 at the site root |

### Open branches

| Branch | Tip | Topic |
|--------|-----|-------|
| `phase-g/g1a-tabs` | `4ad591a` (2026-09-09) | G-1a: BOM Formula FoxPro-parity tabs, controller re-pointed to native tables, 16 predicted analytic rows, blend engine locked to the EXAMPLE CUSTOMER A F-2886-26 reference arithmetic |
| `phase-g/g0b1-coa-amb2-port` | `03a4400` (2026-09-09) | Port COA AMB's fixed compliance methods to COA AMB2, with scorer tests |
| `phase-g/g0b-2a` | `a2b6d8c` (2026-09-11) | Cut 2 of t10: resolve a Mix line to its lot's COA, real cost gate, plus G-0b-1 and the role home-page fix folded in |

Also carried on these branches and not yet on `main`:

- **bug208** (2026-08-20 → 21): customs value, weight and UoM on one valuation contract;
  currency bound to the field; zero-bag shipment warning.
- **loop1** (2026-08-24): `amb_lot_identity`, a single lot-identity resolver.

---

## Installation

### Prerequisites

| Component | Version |
|-----------|---------|
| Frappe Framework | v16.17.5 (what production runs) |
| ERPNext | v16 (this app customizes BOM, Quotation, Sales Order, Customer and other ERPNext DocTypes) |
| `amb_w_spc` | required, install first |
| Python | 3.14 (Frappe v16.17.5 requires `>=3.14,<3.15`) |
| Node.js | 24 or later |
| MariaDB | with `utf8mb4` / `utf8mb4_unicode_ci` |

### Install

```bash
# Companion app first
bench get-app https://github.com/rogerboy38/amb_w_spc.git
bench --site your-site.com install-app amb_w_spc

# This app
bench get-app https://github.com/rogerboy38/amb_w_tds.git --branch main
bench --site your-site.com install-app amb_w_tds

bench --site your-site.com migrate
bench build --app amb_w_tds
bench --site your-site.com clear-cache
bench restart
```

`migrate` runs the patches in `amb_w_tds/patches.txt`. Some of them are fail-closed and
abort rather than leave a site half-migrated; read the comment above a patch before
forcing it.

---

## Development

### Tests

```bash
bench --site your-site.com set-config allow_tests true
bench --site your-site.com run-tests --app amb_w_tds
```

### Continuous integration

| Workflow | What it does |
|----------|--------------|
| `ci.yml` | Builds a bench on Frappe v16.17.5, Python 3.14, Node 24 and MariaDB, installs the app on a fresh site and runs the server tests. Triggers on push and pull request to `main`. |
| `linter.yml` | Semgrep with the Frappe rule set, plus Python correctness rules. |
| `repo-hygiene.yml` | Fails on self-referential symlinks and module-name casing drift (the module is always `Amb W Tds`). |

### Fixtures

Export with `bench export-fixtures --app amb_w_tds`. The fixture list in `hooks.py`
covers Custom Fields, Property Setters, Client and Server Scripts, Workflows, Roles,
Print Formats, Reports, Workspaces and more, filtered by the DocTypes this app owns.

The two certificate workflows, of COA AMB and of COA AMB2, belong to this app: they are
shipped in `amb_w_tds/fixtures/workflow.json` and imported again at every `bench migrate`.
A change made to either of them on a site (a state, a transition, a role, a condition) is
lost at the next migrate, without a warning. A change to a certificate workflow therefore
goes through a ruling and a new version of this app, never through the Workflow form of a
site. The server rules of the certificates read the roles of the transitions from the
active workflow, so a site's edit would also change who may do what until the migrate
takes it back.

---

## Project structure

```
amb_w_tds/
├── amb_w_tds/
│   ├── amb_w_tds/            # Module "Amb W Tds"
│   │   ├── doctype/          # 49 DocTypes
│   │   ├── page/             # amb_cost_dashboard
│   │   ├── print_format/     # proforma_amb_26
│   │   └── workspace/        # Formulation
│   ├── api/                  # Whitelisted endpoints (batch, BOM, containers, quotation, picker, validate)
│   ├── formulation/          # Formulation / blend engine
│   ├── selling_edge/         # Pack Plan on Quotation and Sales Order
│   ├── services/             # BOM and cost-calculation services
│   ├── raven/                # Raven chat-agent commands
│   ├── fixtures/             # Exported customizations
│   ├── patches/              # Migration patches (see patches.txt)
│   ├── public/               # JS / CSS assets
│   ├── templates/, www/      # Web templates and pages
│   ├── workspace/            # ERPNext workspace overrides
│   └── hooks.py
├── docs/                     # SOPs, phase handouts, V13.5.0 reports
├── scripts/                  # Maintenance scripts
├── .github/workflows/        # CI, linter, repo hygiene
└── pyproject.toml
```

---

## Raven AI agent

The `amb_w_tds/raven/` module still provides `serial …` and `bom …` chat commands for
the Raven agent. The command reference lives in
[`amb_w_tds/raven/RAVEN_COMMANDS_HELP.md`](amb_w_tds/raven/RAVEN_COMMANDS_HELP.md).
The older HTTP agent twins under `api/agent*` that minted Batch AMB were deleted on
`main` in August 2026, and the dormant AmbAgent v14 adapters are retired on the
Phase F line.

---

## Release history

| Version | Date | Highlights |
|---------|------|------------|
| 13.12.43 | 2026-12 | TASKS-448 item C.5: a user who may not read the lot record, refused a withdrawal without a reason, is told that a reason is required. No migrate: restart and clear-cache |
| 13.12.42 | 2026-12 | TASKS-447 items J.1, J.2, J.3: the field-order Property Setters of COA AMB and COA AMB2 are no longer shipped and a post_model_sync patch deletes their stored copies, so the DocType JSON decides the form's layout and a layout saved with Customize Form survives later migrates; COA Filler's file stamp. Needs `bench migrate` (one post_model_sync patch, three DocType files) |
| 13.12.41 | 2026-12 | TASKS-446 items B.4, B.6, B.7: `duplicate_coa` answers an unreadable source as a missing one; a user who may not read the lot record is told only that the approval or the withdrawal is refused for a reason on that record; the two batch-announcement methods list only lot records the user may read. No migrate: restart and clear-cache |
| 13.12.40 | 2026-12 | TASKS-444 items A1, A2, N1, N5: the release previews show nothing of a lot record the user may not read, and say so; the log_error title lint test passes; `duplicate_coa` checks read on its source; an unreadable and a missing certificate name get the same answer. No migrate: restart and clear-cache |
| 13.12.38 | 2026-12 | TASKS-438 items E.1, E.2, E.5, E.6: a pre_model_sync patch sets every certificate's state, with a Comment, before the workflow import; the final approval's preview says when no filler is recorded or no stock Batch is linked; withdrawal texts say "takes the release away" only when the certificate released the lot, and a Discard is refused unless the certificate is in Draft; the share post gives the release date; the COA Filler role description. Needs `bench migrate` (one pre_model_sync patch, one DocType description) |
| 13.12.37 | 2026-12 | TASKS-437 item D.2: a new row of "Filled By (all)" records every role of the certificate's workflow that the user held at the first fill, in the workflow's order, joined by ", " (cut with ", …" at the column's 140 characters); rows already written keep what they hold. No migrate |
| 13.12.36 | 2026-12 | TASKS-433 items C.4, C.6, C.7, C.8, C.10: no "Yes" when the server's preview already refuses; a Sales Manager or Marketing Manager without a Quality role of the workflow may only share a customer certificate; the Raven bot and channels are three fields of TDS Settings (the site_config keys are no longer read); "Filled By (all)" is a table of users, the old text field hidden and moved by a patch; the two certificate workflows belong to the app. Needs `bench migrate` (one new child DocType, fields, one patch) |
| 13.12.35 | 2026-12 | TASKS-427 items B.1 to B.7: the share is refused to the certificate's fillers and asks no signer; the share row of the COA AMB workflow goes to Sales Manager, Marketing Manager and Quality Manager; Quality Manager on every cancel path; no result row without a parameter; three last-certificate fields on Item; Raven posts at the share, each lot release and each withdrawal; the filler list one id per line. Needs `bench migrate` (fixtures and one patch) |
| 13.12.34 | 2026-12 | TASKS-426 items A, F, H.1: the public QR page says nothing about the approver; Quality Manager holds Cancel on COA AMB and a missing right is named before a reason is asked; the approval confirmation shows the product's name from the Item. Needs `bench migrate` (one permission row) |
| 13.12.33 | 2026-11 | Fixes after the review of TASKS-425: an Approved certificate (and one in the approval chain) is not discarded; every grade row of the specification must be on the certificate; the withdrawal dialog keeps the typed reason at a refusal and a fault of the lot preview no longer stops the action; the guest page escapes what it prints; no migrate. |
| 13.12.32 | 2026-11 | The grade mark of a certificate row is checked by the server at Review and at the final approval against the specification (TASKS-425, decision 448); no migrate. |
| 13.12.31 | 2026-11 | Second round after the TEST rehearsal (TASKS-425): the QR scan shows the certificate in force (decision 435); the Work Order follows the lot; no Error Log at the cancel, no Rename / Delete in the menu of an Approved COA AMB2; a mandatory reason before a release is withdrawn (decisions 442, 446); a confirmation before the final approval (decision 447); no migrate. |
| 13.12.30 | 2026-11 | Grade rows (decisions 430, 432): a specification row can be a grade row; the certificate row gets a dropdown Accepted / Held / Rejected (Spanish labels by translation); a Held row blocks the final approval. Migrate. |
| 13.12.29 | 2026-11 | Findings of the TEST rehearsal (TASKS-422): the amendment of a cancelled certificate can be saved (its own number, no copied signature or approval, first workflow state); a certificate is refused on a lot of another product (decision 431); no empty version line for the TDS sequence; no migrate. |
| 13.12.28 | 2026-11 | The hand-hold line says "held" without a name when the user may not read the held record (decision 417); no migrate. |
| 13.12.27 | 2026-11 | A read-only "lot is on a hand hold" line on both certificate forms (decision 401); no migrate. |
| 13.12.26 | 2026-11 | No Duplicate on the certificate forms ("Hide Copy", decision 352); the filler description and the 13.12.25 changelog line fixed (decision 354). Migrate. |
| 13.12.25 | 2026-11 | Both certificates: an Amend starts "Filled By (all)" with its original's stored list and stored filler (read from the database; an unreadable original refuses the save), so the original filler cannot approve the amendment; a Duplicate starts empty (decision 349). Item: a new variant takes its template's "Allow Sales" once, on insert only (new `before_insert` hook, `item_variant_sales`), on or off the Item Variant Settings copy list, which is not changed (decision 350). **No migrate**: restart + clear-cache. TASKS-397. |
| 13.12.24 | 2026-11 | Both certificates: `fillers_since_draft` is never emptied for the certificate's whole life (entering Draft no longer resets it; an amendment starts its own); its label is now "Filled By (all)" and the refusal no longer says "since Draft" (decision 340). COA AMB's share no longer calls `create_quality_audit` and `update_product_quality_status` (an Error Log each at every share); both kept for decision 299's task; COA AMB2's `on_submit` drops them too, never reached (decision 341). Label change: **`bench migrate`**; same amb_w_spc as 13.12.23. TASKS-391. |
| 13.12.23 | 2026-11 | Both certificates: the approval is refused when no stock Batch is linked to the lot record or below it, or when `Batch` has no lot field (decision 335); new field `fillers_since_draft`: no one who changed results, customers or identity since Draft may approve (decision 337); every other standing certificate is passed to amb_w_spc so the worst result wins (decision 338); COA AMB's share calls amb_w_spc's `certificate_shared` instead of the old team mail (decision 334). New field: **`bench migrate`**; needs the amb_w_spc of TASKS-390. TASKS-390. |
| 13.12.22 | 2026-11 | Both certificate workflows: Quality Manager may edit in Pending Supervisor beside Quality User (a second state row, decision 330); a save that makes someone the filler empties COA AMB's signature and signer and says so (decision 331); the save from Approved back to a docstatus-0 state (the Reject) changes nothing but the state, any other difference refused by name, the lot withdrawn as before (decision 332). Workflow fixture: **`bench migrate`**. TASKS-388. |
| 13.12.21 | 2026-11 | Both certificates: the lot, product and specification are refused in Pending Supervisor, and the new workflow action "Return for correction" (Pending Supervisor → Draft, Quality User and Quality Manager) is the way back; a change of them in Draft / Validated, and of COA AMB's customers list in any editable state, names the changer as `filled_by`; COA AMB's new field `signed_by` names who drew the signature and only that user may approve; the share changes nothing but the state and keeps the stored Work Order; no draft is saved into a submitted state; the approval reads the Batches of the lot and of every record below it (decisions 321–323). New field and workflow fixture: **`bench migrate`**. TASKS-387. |
| 13.12.20 | 2026-11 | The certificate type follows the Item's own "Allow Sales" check (decision 320): on → COA AMB, off → COA AMB2; the empty Item Group table is removed (TASKS-385). No migrate. |
| 13.12.19 | 2026-11 | Review of 13.12.16–13.12.18: a COA AMB is submitted only from the stored state Approved (every other submit refused in `before_validate`, for every role); a new certificate carries no approver; a certificate stands for its lot only when approver and filler are recorded and differ; a change of any field of a test row that the evaluation reads, and a row added or removed, counts as a change of the results; no certificate for a lot record below level 2 (creation, `validate`, lot picker); a test that runs this app's lot call against amb_w_spc's real functions. Two DocType JSONs (`no_copy`); **`bench migrate`**. TASKS-384 review. |
| 13.12.18 | 2026-11 | Both certificates: the lot is released when the state becomes Approved and the release is taken back at Reject and at the Cancel of a shared COA AMB, through amb_w_spc (the only writer; no try/except); the raw lot writes of both controllers are removed; the lot picker also offers an Inherited record. Code only; **deploy with the amb_w_spc version that has `lot_quality.py`**. TASKS-384 B3. |
| 13.12.17 | 2026-11 | Both certificates: `work_order` written by the server from the lot; one function from the product to the certificate type (its table ships empty: no item is classed yet); `make_certificate_for_lot` for the lot and Work Order forms; the customers list of a COA AMB filled on the server at creation; the lot-change handler and the Client Script that emptied the series repaired. **Needs `bench migrate`**, restart + clear-cache. TASKS-384 B2. |
| 13.12.16 | 2026-11 | Both certificates: COA AMB derives result and compliance on every save and has the Approved lock of COA AMB2 (same functions); `filled_by` set by the server; "may this be approved" at the Approve, approver and date written by the server; one vocabulary module. **Needs `bench migrate`** (new field `filled_by`), restart + clear-cache. TASKS-384 B1. |
| 13.12.15 | 2026-11 | Code only (`coa_amb2.py`): an Approved COA AMB2 cannot be saved again until a Quality Manager rejects it to Draft. No migrate: restart + clear-cache. TASKS-335 D-12. |
| 13.12.14 | 2026-11 | Code only (`propuestas.py`): the Propuesta's Acemannan column prefers the TDS row named NMR over the other Acemannan rows; no NMR row = unchanged. No migrate: restart + clear-cache. TASKS-335 D-11. |
| 13.12.13 | 2026-11 | Code only (`bom_formula.py`, `propuestas.py`): the Propuestas report files a COA row by `parameter_name` and shows `result` before `value` (the reader's own functions); the reader's QIP fallback compares names case-sensitively. No migrate: restart + clear-cache. TASKS-298. |
| 13.12.12 | 2026-11 | Code only (`coa_amb2.py`): a COA AMB2 Draft recomputes its totals, result and `failed_parameters` on every save (not only at the button/submit), and `failed_parameters` is cleared when 0 rows fail. Scoring unchanged. No migrate: restart + clear-cache. TASKS-291. |
| 13.12.11 | 2026-11 | Code only (`bom_formula.py`): the BOM Formula blend files a COA row under `parameter_name` (fallback `specification` only when it names a parameter), so real COA AMB2 rows (acceptance text in `specification`) give their measured number instead of NO DATA. No migrate: restart + clear-cache. TASKS-289. |
| 13.12.10 | 2026-11 | Data only (`fixtures/property_setter.json`, one record): `Sales Invoice-main-field_order` carries prod's 273-entry field order (sha256 `55195716…17b65`), so a migrate no longer puts the 231-entry list of April back over Customize Form's. The other 328 records are unchanged. TASKS-287 Part A. |
| 13.12.9 | 2026-11 | Code only (`formulation/engine.py`, `bom_formula.py`): the BOM Formula blend reads the MEASURED number — `_build_lots` takes the leading number of `result` first, then `value` only as a pure non-zero number (its acceptance text is never read as a measurement), by the parameter's own kind (numeric / qualitative / descriptive); a lot with no usable number is NO DATA (left out of the average, named with its mass in the result and the row note), never 0; a lot whose own number is over its limit still enters the blend — only the blend is judged (`_within_spec`). Qualitative all-pass parameters keep the per-lot rejection. TASKS-281. **Plus** (TASKS-282 Part B) the Select `missing_data_policy` on BOM Formula — "No data" (default) or "TDS upper limit" (a lot without a number is assumed at the limit on its own COA row and the result says so) — a DocType field: `bench migrate`, `clear-cache`, restart. |
| 13.12.8 | 2026-11 | Code only (`coa_amb2.py`): a COA AMB2 result that says ND / not detected / not analysed / not available / N/A / "-" scores **N/A** (no data) — never Fail, never Pass; N/A rows leave the total and the percentages, are counted and named by *Validate All Tests*; the COA is Fail only for a measured number outside its limit or a qualitative Fail; blank stays Pending; `<10` keeps its number while `<LOQ` / `<LOD` / `BLQ` (no number) are N/A (282a); the submit guard and COA AMB (v1) untouched. TASKS-282 Part A. |
| 13.12.6 | 2026-11 | Fixture only: the COA AMB2 workflow (`submit_and_start_workflow`) ends at Quality's **Approve** — `Approved` stays docstatus 0 and is the final state; the two `Submit for Sales Approval` transitions, the `Certificate Shared` state (docstatus 1) and, with it, the 13.12.4.1 `Cancel → Cancelled` pair are removed; the Reject paths stay. No guard change: `validate_numeric_result` still refuses an out-of-limit result on submit, and nothing submits any more, so a COA with a real out-of-limit value reaches `Approved` with the value stored (row Fail / overall Fail after *Validate All Tests*). The BOM Formula reader (`_build_lots`, `value` before `result`) is NOT changed — a separate task. |
| 13.12.5 | 2026-11 | Fixture only: Custom DocPerm TDS Product Specification · Quality Manager · level 0 · every permission (Cancel / Amend / Submit on a TDS), as saved in Role Permission Manager on prod 2026-11-02. |
| 13.12.4.1 | 2026-11 | Fixtures only: `property_setter.json` is prod's own export (329 records; keeps the 10-28/10-30 Customize Form values; the four Sales Invoice rounded-total values still revert via mexico_einvoice and are re-applied by hand); the three workflows (TDS Approval Workflow, COA AMB2 `submit_and_start_workflow`, COA AMB `submit_and_start_workflow_1`) gain a `Cancelled` state and one `Cancel` transition (Quality Manager), as Desk 2026-11-02, with the two masters and filter names. |
| 13.12.4 | 2026-11 | TDS form: the four dead `your_app.*` calls and their two buttons removed (C18); the *TDS Version* Client Script never writes TDS Settings and *Generate Version* sets `custom_version` (fixture — needs `bench migrate`); the two production-only DocTypes are out of the fixture export filter; 13.12.3 wording corrected (gunicorn `limit_request_line`, not nginx). Sub-lot title stability (G1) ships in amb_w_spc. |
| 13.12.3 | 2026-11 | TDS Parameter Selection picker: the Customer-Specific Specification lookup is a POST that no longer carries the whole parameter catalog in the query string, so the tab loads on TDS documents that have a TDS Customers row (gunicorn's 4,094-byte `limit_request_line` returned 400 on the ~8 KB GET and the picker timed out). Code only. |
| 13.12.2 | 2026-10 | One Batch Reference picker for COA AMB and COA AMB2 (status terms: not Cancelled, quality Pending/Hold/unset; no item filter, the batch's item is shown on each line), replacing the COA AMB2 `docstatus = 1` filter that listed nothing; the BOM Formula gate counts only a submitted COA AMB at step 3 (a COA AMB2 only through the explicit line link). Code and docs only. |
| 13.12.1 | 2026-10 | COA AMB2 Cut 2a: a submit with a batch reference no longer writes the "Batch Update" Error Log row (the Batch AMB link to COA AMB2 does not exist yet; one Info comment says so); the CHANGELOG/docs wording of the six permission rows is corrected. No patch, no schema change. |
| 13.12.0 | 2026-10 | COA AMB2 Cut 1: permissions mirrored from COA AMB (six roles; Quality Engineer reads, writes, creates, reports, prints), Quality Manager may press Submit for Sales Approval, the submit email links the right DocType and tells only enabled Quality Managers plus owner and approver, the three Error Log rows written on every COA AMB2 submit are gone, and a Mix line skipped for want of a COA is named in a visible warning. No patch. |
| 13.11.3 | 2026-10 | The FMIX/MEMCAL sample formula fixtures no longer ship: a fresh install/migrate creates no demo formulas (prod gets no demo data). Pre-existing samples on a test site remain as orphans, no longer re-imported or reset. See `CHANGELOG.md` |
| 13.11.2 | 2026-10 | Liberar no longer crashes on BOM naming (BOM-<item>-NNN counting amendments; BOM autoname hook for every path); BOM amendments use Amend Counter; the released BOM becomes the item's default, demotion logged. See `CHANGELOG.md` |
| 13.11.1 | 2026-10 | BOM Formula form shows the approval state badge and a "Siguiente acción" line; transitions are in the Acciones menu. See `CHANGELOG.md` |
| 13.11.0 | 2026-10 | BOM Formula approval workflow (Borrador → En Revisión → Autorizado → Liberado / Rechazado); Liberar builds a submitted standard BOM (`BOM.bom_formula` filled) for the Work Order. See `CHANGELOG.md` |
| 13.10.0 | 2026-10 | BOM Formula Propuesta actions (Generar PDF y Excel, Compartir, Enviar a Dirección); Formulation Settings "Destinatarios de Dirección"; Quality Manager/Engineer prepare and authorize on BOM Formula (cost visible); report access for the Manufacturing and RND roles; authorization stamp. See `CHANGELOG.md` |
| 13.9.1 | 2026-10 | Propuestas de Formulación: each proposal is judged against its own Target TDS when no TDS filter is given (report + PDF), so the verdict resolves on production data. See `CHANGELOG.md` |
| 13.9.0 | 2026-10 | BOM Formula formulation form (phase-g `a2b6d8c`) onto `main`, COA AMB2 port, lot identity resolver, BUG208 customs valuation, role home-page cleanup, report "Propuestas de Formulación" (PDF/Excel). Requires `bench migrate`. See `CHANGELOG.md` |
| main (untagged) | 2026-05 → 08 | Sample Request AMB documents and permissions, COA compliance fixes, Pack Plan, Formulation workspace and Mix / Juice tabs, Cost & KPI dashboard, module-name cleanup, CI repaired and pinned to Frappe v16.17.5, agent twins removed |
| v14.0.0 | 2026-05-01 | Same commit as v13.8.1 |
| v13.8.1 | 2026-05-01 | Batch AMB dashboard override removed; `amb_w_spc` owns it |
| v13.8.0 | 2026-05-01 | Fixtures shipped, dashboard module |
| v13.7.0 | 2026-04-30 | Release bump to 13.7.0 |
| v13.6.0 | 2026-04-24 | Kill-patch for migrated Server Scripts |
| v13.5.0 | 2026-04-23 | Fixtures phase P2 certified |
| v10.0.0 | 2026-03-27 | — |
| v9.1.0 | 2026-02 | BOM hierarchy and Raven AI agent |
| v9.0.0 | 2026-01 | BOM Status Manager |

Older release notes: [`v8.6.0`](v8.6.0_RELEASE_NOTES.md), [`v8.7.0`](v8.7.0_RELEASE_NOTES.md),
[`v9.1.0`](v9.1.0_RELEASE_NOTES.md).

---

## License

MIT. See [license.txt](license.txt).

**Maintained by** the AMB-Wellness team · support@amb-wellness.com
