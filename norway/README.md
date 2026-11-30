# Norwegian gas review

Current methodology and analyst workflow: [Norwegian review guide](../docs/norwegian-review.md).
Construction-aware field review is the sole active recommendation engine.
Legacy sizing and the experimental selector are retired. Production is the direct
scenario editor; Fields shows its active forecast profile. Nothing is selected on
a new context. Use recommended changes, Fill remainder, Reset and optional Save
draft retain separate analyst intent. See the [field-method guide](../docs/norwegian-field-methods.md).

Using the required workspace interpreter, `-m norway recommend-fields --output
outputs/norway_review/field-workbench_20261030-01` creates all-field ranking/allocation
outputs and the handoff ZIP available from Settings. Normal analyse/simulate/export
commands use the same engine without a method switch. The guide above contains
exact launch, replay and test commands.

The original production layout and the two-column Skarv satellite split are
supported. The split has Alve Nord, Idun Nord and Ørn as separate fields,
GASSCO mcm/d in HP and cached current-month actuals in HR. It is a guarded
compatibility patch, not arbitrary column-insertion support. After changing
the workbook, use **Settings → Reload forecast** to accept the new snapshot;
ordinary refresh keeps the prior forecast pinned. Excel is never modified.

Schema 1.3 uses actual-minus-forecast for the diagnostic discrepancy and exports
compact decision evidence by default (`export --diagnostics` retains the full local
evidence format). The sections below also retain earlier implementation checkpoints.

## November 23 production review checkpoint

The active production workbook's November forecast is **320.204301972 mcm/d**.
The flows workbook's published-input baseline is **324.058912291 mcm/d**. The
dashboard shows each workbook's embedded save time and its local registration
time. **Reload forecast** returns from a manually selected older snapshot to
the verified default workbooks.

With actuals through 22 November, the conditional monthly outlook is
**322.799142 mcm/d**. With zero selected field edits, the remaining adjustment
is **+2.594840 mcm/d**. For Sleipner notice `2026-378` revision 001 only,
the analyst authorised the local D7A seven-feed reference at α=1.00 for
decision support. The affected meter, feeds and volume basis remain unconfirmed.
[Source trace, approval scope and replay](../docs/maintenance-network-reconciliation.md#23-november-2026-dashboard-follow-up)

## Integration

The backend and dashboard live directly in `norway/`, beside `norway/tests/`.
Basis and EOD have matching top-level workflow folders; `report_outputs.py`
provides readable date/time output names. `basis.extract.market_on_date` and
`eod.extract.fetch` supply the existing read-only pricing and source helpers.
No sibling repository is a runtime dependency. The workspace AGENTS.md and
approved interpreter apply. See [repository layout](../README.md).

Read-only reference discovery in `gas_python_dash`: legacy Norway pages
`no_production`, `no_gassco_revision`, `no_gassco_flows`, `norway_maint_vs_flow`,
and the backend Norway API/service counterparts. Monthly destination forecasts
are bcm, not mcm/d. Country FR/BE/NL/DE series are actual-only; combined routes
carry forecasts. Denmark's metadata/forecast semantics need confirmation.
Daily ENTSOG NL entry conversion there is 0.095 bcm/TWh; Germany is gross
Emden+Dornum less aligned NL entry. Monthly maintenance is not proof that an
outage was unplanned. Do not import the sibling dashboard or its caches.

Style references: workspace VISUAL_DESIGN_PREFERENCES.md and GasWatch
`.streamlit/config.toml`, `scripts/dashboard.py`, and `dashboard_charts.py`:
wide layout, light neutral workspace, white surfaces, navy text, restrained
red, small Plotly charts, native compact controls, no sidebar or KPI grid.

## Model dependency map

Production dates: `Production mcm_d!E`; aggregate field output feeds
`HB:HF -> HG -> HN -> HM` (mcm/d to monthly bcm using column D day count).
HN excludes BC, EB, FD, FF, CK, FS, EQ, CG and EB again. Preserve the duplicate
EB subtraction and report it as an anomaly. `HM3` is a submission formula and
is inspected only as text. `HP` links current-month cached Gassco MTD actuals.
Field metadata is principally row 23, with operating/depletion assumptions in
rows 6:12; colour alone does not establish eligibility.

Flows dates: `Forecasts!D`; production publication is read through
`Gassco_raw!B2 -> Forecasts!E`. Frozen upstream boundaries are H/I (Baltic
allocation), Q (UK regression), X/AD (historical shares), J/R/Z/AF
(maintenance-adjusted route capacities). K/S/AA/AG feed L/T/AB/AH, then
AK/AM/AN/AP, final L/AS/AX/BC and reconciliation BH. AF includes a subtraction
of L, so its base capacity must be recovered before changing K. Initial manual
adjustments occur after MIN capacity checks; the workbook can therefore produce
capacity violations or negative allocations. Reproduce and warn; do not repair.
`SJ upload` maps final rates to monthly bcm and distinguishes individual
actual-only destinations from combined forecast routes. `Tracking` includes
cached daily observations and untimestamped manual price comparisons.

Snapshots retain every cell's formula and cache separately, source expressions,
publication formulas and styles locally. No proprietary fixtures are committed.
The original bytes, rather than a recalculated/saved workbook, define a vintage.

## Run locally

The native top navigation has **Production**, **Fields**, **Maintenance** and
**Reviews**. Open **Settings** for date overrides, workbook paths,
source timestamps/IDs, hashes, cache policies and validation.
Reviews is now only saved-scenario loading and ChatGPT JSON exchange; upload
proposed adjustments, import, select the saved scenario and load it. Inspect the
result on Production or Fields. Excel remains read-only. The former Flows page
is not available; its source readers, calculations and legacy history are retained.
Production focuses on material suggestions and selected fields when present;
search or **Show all eligible fields** reveals other choices without clearing a
selection. Technical and historical evidence is generated only when opened.
Dates normally come from current workbook metadata and complete actuals.
Current-snapshot field screening allows registration after the last observation
date; earlier-date overrides retain the historical workbook-vintage restriction.
Maintenance archive verification retries from month start when a quiet late-month
window has no new event or revision to probe. The forecast keeps its exact
remaining-day horizon, reclassifies saved raw evidence and includes verified
zero-event samples as zero; genuinely missing history remains unresolved.
Missing future maintenance evidence loads once for each selected source/date
context; the first historical capture can take several minutes. Missing evidence
is shown explicitly with **Retry maintenance forecast**. Navigation and scenario
edits do not repeat failed queries. All external operations are reads; changed
Excel contents are checked by SHA-256 on opening, reloading and navigation.
Changed default files in `excel_files/` are captured with the existing immutable
ingestion mechanism and validated together before all pages switch context.
Invalid or incompatible periods retain the last verified snapshot with a warning.
Production/flows supply differences remain visible warnings; Production uses its
own workbook forecast and Flows retains its published-input baseline.
Source changes reset working dates and simulations; unchanged files preserve edits.
Production uses individual Include checkboxes and editable signed additional net field adjustments.
No fields are selected initially; committed edits automatically update the simulation.
Invalid requests retain the last valid whole scenario. Reset clears field choices;
Save draft records exact assumptions locally without writing Excel or approval.
Inspect opens the dedicated Fields page with history, rule evidence and exact retained
sizing inputs. The searchable selector also includes fields without recommendations.
Returning to Production preserves the scenario. Historical ranges are statistical,
not technical capacity; investigation-only fields remain non-executable.
See the [practical workflow](../docs/norwegian-review.md#method-and-normal-workflow)
for Maintenance, Flows, review decisions, ChatGPT exchange and manual verification.
Ordinary interactions compare file metadata and reuse the loaded workbook context.
Startup, navigation, metadata changes and **Settings → Check workbook updates**
always verify content hashes, including replacements with identical metadata.
Parsed data and compatible maintenance/simulation calculations use bounded
Streamlit caches; source/date changes invalidate the applicable keys.
For developer timings, launch with `NORWAY_PROFILE=1`. The latest rerun's records
are in Session State `_performance_timings`, with `_performance_context` identifying
startup, navigation or interaction. No profiling output appears on the dashboard.
For a browser-free cold/warm check against the saved local inputs, run
`& '../.envs/env1.0/python.exe' -B report_outputs.py norway -u -m norway.analysis.profile_dashboard`
from the repository root. This uses offline AppTest: source-request latency and
browser rendering are not included. Add `--cpu` for a slower diagnostic call
profile, not a comparable wall-time benchmark. Stage timings distinguish actuals,
notice-cache reads, maintenance calculation, field construction and chart output.
Failed/empty notice refreshes cannot replace verified notices for the same cache
identity; retained captures keep their actual source cutoff and retrieval time.
Production shows conditional month-end and remaining-days expectations, uncertainty,
and differences from the workbook in mcm/d. Formula references and source detail are retained in field details and
the exported bundle. Historical charts use explicit numeric values and date axes.

The ambiguous dashboard **Force refresh** button has been removed. Settings has
two deliberate data operations:

- **Register new workbook snapshot** reads selected inputs into immutable local
  snapshots and calculates workbook-only evidence. It never updates Excel.
- **Update external data** makes read-only Shooju/price requests for the selected
  snapshot and as-of date, bypasses disk-cache reuse and saves a local run.

**Apply reporting period** calculates workbook-only evidence.
Editing a form alone has no effect. Normal reruns, navigation, expiry, scenario
controls, reset and save check source contents but do not repeat ingestion for
unchanged workbooks or request external data. Initial
display reuses a compatible saved run, or calculates workbook-only evidence once.
Expired external evidence is visibly stale; an old known schedule may be shown
as a saved vintage, never as current operational information.

Scenario drafts survive navigation and are isolated by snapshot/reporting month.
Save production or flow scenarios to **Reviews**, record reasoned decisions there,
and place revised workbooks in `excel_files/` for automatic validation before verification.
**Prepare analysis bundle** saves a separate dated JSON and enables its download;
recommendation import remains proposal-only. Flow comparisons use the same month
and source snapshot. Acceptance never applies or submits anything.

The earlier explicit-registration refresh audit, local writes, external Git provenance
commands and disposable-fixture checks are in [REFRESH_SAFETY.md](REFRESH_SAFETY.md).
That earlier UI checkpoint passed 51 distinct checks across the backend suite and targeted
Streamlit/refresh reruns. Desktop screenshots of all three pages, selected field
history and Settings were reviewed and spacing refined. Calculation modules,
the 51-row flows benchmark, workbook hashes and existing Git staging are unchanged.

Double-click `launch_norway_review.cmd` from any working directory. It resolves
the repository using `%~dp0`, uses only the workspace interpreter, checks the
existing dependencies, binds to 127.0.0.1 and opens Streamlit. It never installs
recommended changes. Initial analysis takes roughly 15–30 seconds on the reference files.
No input workbook path is embedded in backend code; the UI offers editable
repository-relative defaults and CLI ingestion requires explicit paths.

Run the CLI from `gas-reporting`:

```powershell
$reviewPython = 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe'
& $reviewPython -B report_outputs.py norway -m norway ingest --production 'excel_files/Norwegian production model MB_COPY.xlsx' --flows 'excel_files/Norwegian flows model MB_COPY.xlsx'
& $reviewPython -B report_outputs.py norway -m norway validate --month 2026-10
& $reviewPython -B report_outputs.py norway -m norway analyse --month 2026-10 --as-of 2026-10-19
& $reviewPython -B report_outputs.py norway -m norway simulate --month 2026-10 --as-of 2026-10-19 --aa -2
& $reviewPython -B report_outputs.py norway -m norway simulate --month 2026-10 --as-of 2026-10-19 --field L --manual-component 9.3
& $reviewPython -B report_outputs.py norway -m norway export --month 2026-10 --as-of 2026-10-19 --live
```

Controls are **absolute** values, not deltas. For October, AA=-2 is +1 relative
to the saved -3. `--production-total` is an explicitly provisional flows scenario.
`simulate` saves a proposal ID and run ID, without changing a workbook. Omit
`--live` for entirely workbook-only analysis. `--force-refresh` bypasses source
TTLs; ingestion force-refresh reparses without saving Excel. `--registration`
selects an immutable older input pair. `--state outputs/<local-folder>` precedes
the subcommand when separate review state is needed.

Export writes `outputs/norway_review/norway-<month>_<UTC-date>_<UTC-time>.json` directly.
Only the current visible handoff per reporting month is retained; superseded exports
are removed after a successful replacement. Full runs and analyst decisions remain
permanent in `outputs/norway_review/.state/review.sqlite`. Immutable input snapshots
and parsing/source caches also live under `.state/`. No per-run export folder is created. Each workbook pair has a content ID;
every registered source and snapshot is hashed before and after numerical
operations. A changed original is flagged; a changed snapshot is rejected.
Original paths stay in local registration files and are omitted from handoffs.
Do not add source workbooks, private caches or review exports to Git.

The recommendation is offline-capable. Optional live mode reuses the sibling
Basis/EOD workflow modules through their read-only functions;
missing helpers or credentials produce unavailable evidence. It uses existing
SHOOJU_SERVER/SHOOJU_USER and prefers SHOOJU_READ_ONLY_KEY over SHOOJU_KEY.
Never print tokens or assume a general token is permission to submit data.
This recommendation calls only `get_series`/`scroll` through the read helpers. It has
no submission or workbook-save interface.

## Review and verification

```powershell
& $reviewPython -B report_outputs.py norway -m norway decision <proposal-id> --status accepted --reason 'Reviewed with analyst'
# After the analyst independently edits and refreshes Excel:
& $reviewPython -B report_outputs.py norway -m norway decision <proposal-id> --status 'manually applied' --reason 'Analyst edited and refreshed Excel'
# Ingest the refreshed source pair using the ingest command above, then:
& $reviewPython -B report_outputs.py norway -m norway verify <proposal-id> --record --reason 'Compared refreshed caches with scenario'
# Only after the analyst actually submits outside this tool:
& $reviewPython -B report_outputs.py norway -m norway decision <proposal-id> --status 'manually submitted' --reason 'Analyst submission attestation'
& $reviewPython -B report_outputs.py norway -m norway history
```

Accepted/rejected/revised decisions require a reason. Acceptance never implies
application. Verification requires a new workbook hash, the proposed formula or
control, matching predicted cells and reconciled baseline arithmetic. Recording
verified requires an earlier explicit manual-application attestation. Submission
is a separate analyst attestation, never executed by this software.

Fixed intervention thresholds and residual targets are retired. Candidates are
ranked first by credible profile and maintenance corrections, then conservative
balancing flexibility and contribution to the separately estimated residual.
Legacy production proposals receive append-only
invalidation events; immutable audit records remain. `--threshold`, policy approval
controls and wider-residual overrides are removed.

The conditional expectation is `(confirmed daily mcm + remaining daily mcm) /
calendar days`. With 19 confirmed October days, a further 5 mcm/d loss over the
last 12 days reduces the monthly average by **1.935484 mcm/d**. Without an analyst
outlook, the observed MTD rate is an explicitly conditional continuation baseline,
including outages already realised. Workbook maintenance assumptions are reconciled
separately; their existence does not prove an event is in that baseline.
Unknown outage risk is not assumed to be zero;
the uncertainty range stays unavailable until quantified.

Use the native operating-rate/loss controls, or CLI `--forecast-inputs '<JSON>'`, to provide
an auditable remaining outlook. For example (illustrative assumptions, not a recommendation):

```json
{
  "basis": "Analyst operating outlook; normal rate excludes the scheduled loss below",
  "normal_remaining_rate_mcm_d": 340,
  "embedded_daily_production_loss_mcm_d": {"2026-10-20": 5},
  "remaining_production_cap_mcm_d": 335,
  "constraint_evidence": "Analyst verified production limit after shared-facility routing",
  "remaining_rate_range_mcm_d": [325, 335],
  "losses": [{
    "classification": "unplanned",
    "overlap_group": "one net estimate for affected fields and shared plant",
    "included_in_net_baseline": false,
    "physical_impact_evidence": "Analyst assessed lost production after spare capacity and rerouting",
    "daily_production_loss_mcm_d": {"2026-10-21": 3}
  }]
}
```

Alternatively supply `remaining_net_rate_mcm_d`, which already includes scheduled
maintenance and operating constraints; it cannot be combined with gross normal
production or another embedded deduction. Daily maps contain only remaining dates;
omitted dates have zero specified loss. Incremental losses are applied once per
physical overlap group, with an explicit assertion that they are absent from the
baseline. Optional `occurrence_probability` (0–1, default 1) multiplies each loss
profile, with the probability basis recorded in the physical evidence. Expected
loss volume is daily severity × probability summed over the remaining dates.
The range brackets the final remaining net rate and is an analyst scenario
range, not a confidence interval. All confirmed actuals, calendar dates, net baselines,
loss volumes, monthly transformations and range inputs are included in schema 1.3
exports. Forecast assumptions are local drafts isolated by snapshot/month/as-of;
Reviews exports the selected draft. Field suggestions do not alter the expectation.

### Halten Øst regression, October 2026

`Production mcm_d!GK465` selects production month 20 from `Depletion Profiles!G31`,
because `GK6` is March 2025. `GK5` selects `Satellite gas`; `GK12` supplies a scale
of 6.55 (not a verified operating cap). The formula is **0.3058047039327647 × 6.55
+ 4 = 6.003020810759608 mcm/d**. It does not directly repeat October 2025 actuals.
The adjacent factors are G30=0.5799089346472809 and G32=0.5640177585620051.

These profile points are stored constants without contributing-field or historical
outage-filtering formulas. Temporary-downtime contamination is plausible but causal
lineage is unverified. Observed output, including October 2025=0.7986774194 and
July 2026=9.1263225806 mcm/d, is preserved. Field diagnostics separate observed NPD
branches, model outputs, exceptional decline candidates and source/cache differences.
An observed decline alone does not prove maintenance causation.

Two conditional alternatives preserve the scale and existing +4 assumption:
adjacent-factor interpolation gives **7.7463599203 mcm/d**, or using the lower
adjacent factor gives **7.6943163186 mcm/d**. Supported additive manual inputs are
5.7433391095 and 5.6912955078 respectively. Field and downstream arithmetic are
verified; operating availability, forward event matches and shared-facility headroom
remain review requirements. Alternative magnitudes on one field cannot be combined.

Preferred dashboard-only feedback format is **1.2**. The ChatGPT analysis export
includes `adjustment_import_template` with the correct run ID and saved context.
Copy it and fill the field adjustments; names come from its field registry.
Values are signed changes to the net monthly-average field forecast in mcm/d,
not workbook inputs. Group simultaneous field changes in one recommendation.

```json
{"schema_version":"1.2","run_id":"<exported-run-id>",
 "context":{"registration_id":"<exported-registration>","reporting_month":"2026-11",
            "source_hashes":{"production":"<exported-hash>","flows":"<exported-hash>"}},
 "recommendations":[{"reason":"Field operating evidence",
   "field_adjustments":[{"field":"DUVA","adjustment_mcm_d":0.25},
                        {"field":"MARULK","adjustment_mcm_d":-0.1}]}]}
```

Field identity, duplicates, non-finite values, negative resulting forecasts and
existing physical/accounting constraints are checked before any proposal is
saved. An empty adjustment list clears the selection when loaded. Calculation
uses the immutable dashboard snapshot, not live Excel files. Excel is never
opened for editing, modified or saved.

Legacy version 1.0 feedback remains supported (replace the run ID with the exported run):

```json
{"schema_version":"1.0","run_id":"<exported-run-id>","recommendations":[
  {"reason":"Investigate AA cancellation", "decision":"proposed",
   "changes":[{"cell":"Forecasts!AA134","after":-2}]}
]}
```

```powershell
& $reviewPython -B report_outputs.py norway -m norway import recommendations.json --run-id <exported-run-id>
```

Suggested decisions, including accepted/rejected/revised, enter as **new
unverified proposals**, preserving the suggested status. Recalculate changes
locally before deciding or verifying them. Import never attests application or
submission. The dashboard provides the same explicit import and review actions.

To visualise an import, select it in **Reviews → Saved scenario** and click
**Load imported scenario**. The loader
revalidates its saved forecast identity and scenario constraints, recalculates the field
effects, and replaces the selected production draft in that saved workbook/date
context. Production's table, totals, charts and waterfall and the Fields charts
and editors then share those selected changes. Reset clears them normally.
Legacy destination scenarios remain in the backend history, not this dashboard. Loading does not accept the
proposal, modify Excel, publish a forecast or fetch newer actuals; incompatible
sources/controls leave the active draft unchanged. Original Excel files can be
missing or changed: imports stay bound to their saved snapshot and are not
transplanted into another baseline. Only legacy `changes[].after` numbers retain
replacement-input semantics; verified legacy outputs are converted to dashboard
field selections without requiring an Excel input mapping in the current engine.

## Modules and verification evidence

| Module | Responsibility |
| --- | --- |
| `norway/workbooks.py` | OOXML read-only parser, styles/date/shared-formula handling, immutable snapshots, hash guard |
| `norway/formulas.py` | Closed expression interpreter; unsupported functions fail explicitly |
| `norway/flows.py` | Exact conditional rebalancer, stages, capacity and supply checks |
| `norway/production.py`, `policy.py` | mcm/d diagnostics, policy identity, field registry and additive paths |
| `norway/maintenance.py` | Source/model/manual maintenance separation, daily schedules, events and frozen-vintage revision samples |
| `norway/candidates.py` | Evidence-sized directional and combined scenarios, exact maintenance/net/aggregate effects |
| `norway/sources.py` | Complete source-expression/SID inspection, read-only metadata/publication/pricing adapters, TTL cache |
| `norway/history.py` | One SQLite store, immutable runs/proposals, append-only decisions/policy approvals |
| `norway/review.py` | Shared analysis, validation, handoff and manual-change comparison |
| `norway/__main__.py` | CLI |
| `norway/dashboard.py` | Native four-page Streamlit entry point and source-change warnings |
| `norway/production_page.py`, `fields_page.py`, `maintenance_page.py`, `reviews_page.py` | Production workbench, field evidence, maintenance and JSON exchange |
| `norway/ui.py`, `ui_session.py` | Shared styling, Settings and explicit-only UI data operations |

Checked 19 October 2026 against the supplied local reference files:

- All **51 consecutive eligible forecast rows** reconcile, including intermediate
  allocation, rebalancing and final residual, at maximum absolute difference
  **5.684341886080802e-14 mcm/d**, below 1e-8. Historical rows with a different
  actuals branch are deliberately outside this forecast-engine benchmark.
- October AA +1 leaves all final route outputs unchanged. Positive/negative
  residuals, binding capacities, zero allocation, K-dependent route capacity,
  branch changes and conservation identity have offline regression tests.
- Production HN=326.6342372265713, HP/independently summed Tracking daily
  MTD=331.2857894736842 through 19 October (19 days), actual-minus-forecast discrepancy
  +4.6515522471129 mcm/d = +1.6978165701962 bcm/year using a 365-day rate
  equivalent. Full-month equivalent is +0.1441981196605 bcm (31 days).
  Required last-12-day rate to hold the forecast is approximately 319.269280 mcm/d.
- Production aggregates and current-month publication-cell arithmetic reconcile
  to caches. Eight highlighted explicit additive field assumptions have supported
  conditional sensitivities: Troll, Draugen, Fram, Njord, Solveig, Vega, Duva,
  Halten Ost. This is a sensitivity registry, not eight feasible recommendations.
- Live read-only production publication is 10.12566135402371 bcm for October,
  matching the flows input at the recorded query cutoff. 85 exact identifiers
  were found in archived catalogue metadata; one NPD wildcard expression is
  retained as a query requiring separate resolution. Catalogue cutoff is not
  presented as original source-data vintage.
- Original source hashes remain identical. Workbook formulas, including the
  duplicate EB subtraction, were preserved. The supplied workbooks contain
  thousands of cached Excel/Shooju retrieval-error cells and missing caches;
  the tool reports these separately from supported baseline-path reconciliation.
- Current follow-up checks cover 46 distinct Norway tests, including Streamlit
  startup/interactions, policy migration, maintenance links, signs/units, DST,
  incomplete archives, historical cutoffs and the existing flows regressions.
  The source workbooks remain byte-identical. Shared environment recommended changes,
  Basis/EOD code and Git staging were not changed by this task.

Run checks with the approved interpreter:

```powershell
& $reviewPython -m unittest discover -s norway/tests -v
```

Private-workbook tests skip when the reference files are absent. Synthetic
branch/persistence tests still run; fixtures do not embed proprietary data.
Dashboard tests use an isolated output directory and never record test decisions
in the analyst's log. No shared environment recommended changes were changed.

## Known limits and restart point

The engine reproduces downstream mathematics **conditional on cached upstream
boundaries**. It does not independently rebuild UK/Troll regressions, every
decline/depletion history, source-query evaluation, reservoir/regulatory limits,
or future-month propagation of an edited field assumption. Cached values may
be stale even when arithmetic reconciles. Unknown/UDF/error behaviour is
unverified; IFERROR does not mask unsupported calculations in Python.

Production scenario eligibility requires a highlighted explicit manual component,
reconciled field/deduction arithmetic and a reproduced aggregate path. Other
cells remain investigation-only. Scenarios use an isolated generic-profile dip
with explicit adjacent-factor counterfactuals, or a source-versus-effective
maintenance discrepancy. One independent combination
is also shown; magnitudes are not solved from the aggregate gap. Cached monthly
history is not independently verified field actuals, and source alignment is not
proof of deliverability. Every scenario requires operating/regulatory confirmation.

## Maintenance review

The reporting month is selected from dates, not fixed row numbers or old workbook
FILTER controls. The reader inspects `maintenance`, `maintenance_asof`,
`Y+1 maintenance_additions`, `seasonal maintenance`, `UpstreamMaintenance`,
`tech_cap` and the existing maintenance chart sheets. Old fixed filters and
IFERROR archive zeros are explicitly identified and not reused as historical data.

Live mode reuses `norway.sources.connection` (the existing read-only Shooju
connection), with persistent 30-minute operational caches and immutable archived
comparisons. Force refresh never silently falls back to an expired record.
Workbook-only mode shows cached monthly assumptions with unknown source vintage;
it cannot label daily operational information as current.

- Original signed `gassco\unavailability_fields_processing_plants` daily mcm
  is negated and divided by one day. Monthly volume series are divided by calendar
  days; mcm/d rates retain their units and signs. Negative model maintenance credits
  are preserved. Future points are scheduled capacity, not realised observations.
- Field and plant model maintenance rates and upstream route profiles are separate
  overlapping views. They are never summed or automatically applied as production
  losses. Nyhamna dependencies are documented with operator evidence; other routing
  is unknown unless established. The source aggregate's overlap method is unverified.
- Active event identities/classifications use disclosed Gassco metadata. Hourly
  rate intervals are integrated into Oslo calendar-day average capacity, respecting
  23/25-hour DST days. Missing/gapped/ambiguous event records are excluded and flagged;
  excluded events mean incomplete coverage, not zero maintenance.
- Historical samples freeze each previous October on day 19 at 23:59:59 UTC and
  compare with a separately frozen outcome seven days after month end. Only revisions
  to days 20–31 contribute to the remaining-month addition measure. Elapsed-day
  revisions are reported separately. Complete profiles are required; missing archives
  are not zeros. The five same-month years 2021–2025 yield a median **+2.1065 mcm/d**
  monthly equivalent, P10 **−0.2253**, P90 **+7.1345**. These are empirical revisions
  to unavailable capacity, not confidence intervals or incremental lost production.
- Archived aggregate point vintages are available; event-metadata vintages are not
  independently established. Historical new-unplanned versus scheduled-revision
  attribution therefore remains **unknown**. Current planned/unplanned metadata is
  never imposed retrospectively. Fewer than five complete years suppresses summaries.
- Current Y+1 calibration/uplift is already in the formula. Month-end revision
  alternatives remain separate evidence; the tool applies zero extra maintenance.

October regression: Ormen Lange source `maintenance!O96` = **7.910618**;
`Y+1 maintenance_additions!EO27` = **12.296352**; existing **−4** in
`Production mcm_d!BJ465` yields effective **8.296352**, leaving net
`BI465` = **14.581687**. Calibration caches remain explicit boundaries. Dvalin
`maintenance!F96` / `BY465` = **3.177419**, net `BX465` = **5.194952**.
All 16 discovered field deduction/net paths reconcile conditionally to caches.
Troll's maintenance effect inside upstream regression inputs is explicitly unverified.
Gross capacity, calibration history and complete future-month propagation remain
unverified. MIN capacity and MAX zero branches are evaluated exactly in scenarios.

October's forecast is **326.634237**, MTD **331.285789**, and the observed discrepancy
is **+4.651552 mcm/d**. Under MTD continuation it stays +4.651552 before explicit
future changes. A 5 mcm/d remaining-period loss contributes -1.935484 to the monthly
average, leaving +2.716068 before field adjustments. The required remaining rate is
**319.269280 mcm/d**, a benchmark rather than an operating forecast. Field scenarios
change the workbook forecast independently of this physical outlook. No fixed target
or tolerance applies; no change remains available. See the current methodology in
[Norwegian review](../docs/norwegian-review.md).

For explicit maintenance or combined driver scenarios, pass absolute **manual
components**, not effective deductions (PowerShell quoting shown):

```powershell
& $reviewPython -B report_outputs.py norway -m norway simulate --month 2026-10 --as-of 2026-10-19 --field BI --maintenance-offset -4.385733414496252
& $reviewPython -B report_outputs.py norway -m norway export --month 2026-10 --as-of 2026-10-19 --live --force-refresh
```

Review bundle schema **1.1** includes processed daily/monthly source profiles,
identities, retrieval/vintage/unit conversions, events, source/model/manual links,
reproducible historical comparison profiles, net sensitivities and feasibility gates.
The feedback import schema remains 1.0; old-policy run IDs cannot create new proposals.
Flows display the existing maintenance-adjusted destination capacity boundaries
and upstream event evidence. Event-to-destination incremental constraints are
unverified and are not deducted a second time.

The observed flow scope follows `Tracking`: UK, FR/BE, NL/DE and DK/PL. Individual
country actual-only series and SJ upload identifiers are mapped, but the engine
does not invent forecast splits. Comparable October delivery-month forwards were
unavailable in the live price reads. No price timestamp is fabricated from a
query cutoff; no spot/rolled proxy, forward fill, opaque optimiser or hub-spread-only
destination recommendation is used. Tariffs, booked capacity, contracts and
nominations remain unavailable; displayed scenarios are mathematical only.

The review analyser currently needs daily Tracking observations for the chosen
month; validation and the pure flows engine work for other dated forecast rows.
The source cache retains no expired fallback on failure. Historic workbook
snapshots are immutable; live metadata/price/publication data have explicit TTLs.
The JSON handoff is versioned and omits credentials, source paths and unrelated
raw datasets. It contains relevant field cache history and source formulas;
handle it as confidential analytical material.

Layout update: `feature/report-layout` groups each workflow's code, tests and
notes together. Module commands and `run.ps1` work from the repository root;
the double-click launcher uses `norway/dashboard.py`. The existing output data
directories stay in place, with Norway internals moved to `.state/` and obsolete
visible export bundles removed at the user's request. Numerical calculations
and source workbook bytes are unchanged. No upstream publication is authorised.

Layout validation on 19 October 2026: 64 distinct offline tests passed (full
63-test discovery plus the new direct-export persistence check). Module help,
PowerShell entry points and the relocated Streamlit launcher work from the
parent workspace. Original workbook hashes and pre-existing staged blobs are
unchanged. Reorganisation changes remain uncommitted pending the user's choice
about including the earlier staged/unstaged Basis/EOD work; base commit is
`37d46ef`. The pre-move file/index evidence is local under
`outputs/verification/package-relocation_20261019/`.

Maintenance follow-up restart point (19 October 2026): implemented in `norway/`
on `feature/report-layout`, base `37d46ef`. No commit/push or staging action was
performed. Earlier reorganisation changes remain in the working tree; a concurrent
staged `launch_eod.cmd` appeared and was preserved. October's current handoff is
the single dated JSON in `outputs/norway_review/`; old runs remain in local SQLite.

Conditional-production restart point (19 October 2026): branch
`feature/conditional-norway-production`, base `37d46ef`. Fixed-gap policy retired;
schema 1.2 handoff run `dacaeaa3-91a0-4b6c-b93a-67e52208b0d7` is
`outputs/norway_review/norway-2026-10_2026-10-19_20-39.json`. All 59 Norway tests
passed in the final full run, including dashboard draft/export navigation, flows,
formula checks and read-only safety. The final pre-start-zero exclusion also
passed a targeted Halten regression. Python syntax and Git whitespace checks pass.
Both original workbooks remain unchanged. Five read-only historical Shooju samples
reproduce the capacity-revision statistics above; historical event metadata
vintages and production-loss conversion remain unverified. No numerical unplanned
loss is inferred from that aggregate distribution. The provisional remaining-days
net-workbook proxy recorded at that restart point is superseded by observed-MTD
continuation; current calculations and validation are documented in
[Norwegian review](../docs/norwegian-review.md).

No commit, staging or push was performed: this task overlaps the existing
uncommitted reorganisation/Streamlit work and unrelated staged files. Those changes
and staged blobs were preserved. Commit isolation remains outstanding; no upstream
is configured or publication authorised for this branch. Halten correction magnitude,
physical availability and shared-facility feasibility remain analyst review items.

Maintenance forecasting refinement (20 October 2026): the dedicated Maintenance page
uses archived classified event families, minute-anchored hourly integration and a
16-observation seasonal comparison. Same-month mean is selected by rolling RMSE
for new-unplanned capacity exposure. Production shares its loss assumptions and
retains independent field scenarios. See [current methodology and validation](../docs/norwegian-review.md).
Earlier three-page/median-only restart notes below or above are historical records.
