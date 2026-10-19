# Norwegian gas review

## Discovery and integration

`gas-reporting` contains standalone `extract_basis.py` and `extract_eod.py`
scripts, `report_outputs.py`, and tests; no existing `report_data` package,
Streamlit app, project AGENTS.md, or dependency manifest was present.
The workspace AGENTS.md and interpreter apply. The existing index and working
tree contain unrelated Basis/EOD work and must be preserved.

The new backend belongs directly in `norway/`, imported by one
Streamlit entry point, with a `python -m norway` CLI. Local private
state belongs under the existing ignored `outputs/` tree. No separate API,
environment, service, or sibling runtime dependency is needed.

Reusable helpers: `extract_eod.fetch` validates daily dates and supports explicit
Shooju as-of reads; `extract_basis.read` supports archived observations and
metadata; its `market_on_date` identifies delivery contracts and the workbook
NBP conversion (EUR/MWh * GBP/EUR * 100 * 0.0293). `report_outputs.output_path`
provides repository-scoped, non-overwriting JSON outputs.

Read-only reference discovery in `gas_python_dash`: legacy Norway pages
`no_production`, `no_gassco_revision`, `no_gassco_flows`, `norway_maint_vs_flow`,
and the backend Norway API/service counterparts. Monthly destination forecasts
are bcm, not mcm/d. Country FR/BE/NL/DE series are actual-only; combined routes
carry forecasts. Denmark's metadata/forecast semantics need confirmation.
Daily ENTSOG NL entry conversion there is 0.095 bcm/TWh; Germany is gross
Emden+Dornum less aligned NL entry. Monthly maintenance is not proof that an
outage was unplanned. Do not import the sibling dashboard or its caches.

Style references: workspace DASHBOARD_PREFERENCES.md and GasWatch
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

Double-click `launch_norway_review.cmd` from any working directory. It resolves
the repository using `%~dp0`, uses only the workspace interpreter, checks the
existing dependencies, binds to 127.0.0.1 and opens Streamlit. It never installs
packages. Initial analysis takes roughly 15–30 seconds on the reference files.
No input workbook path is embedded in backend code; the UI offers editable
repository-relative defaults and CLI ingestion requires explicit paths.

Run the CLI from `gas-reporting`:

```powershell
$reviewPython = 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:TEMP = Join-Path (Get-Location) '.agent/test-tmp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
& $reviewPython -m norway ingest --production 'excel_files/Norwegian production model MB_COPY.xlsx' --flows 'excel_files/Norwegian flows model MB_COPY.xlsx'
& $reviewPython -m norway validate --month 2026-10
& $reviewPython -m norway analyse --month 2026-10 --as-of 2026-10-19
& $reviewPython -m norway simulate --month 2026-10 --as-of 2026-10-19 --aa -2
& $reviewPython -m norway simulate --month 2026-10 --as-of 2026-10-19 --field L --manual-component 9.3
& $reviewPython -m norway export --month 2026-10 --as-of 2026-10-19 --live
```

Controls are **absolute** values, not deltas. For October, AA=-2 is +1 relative
to the saved -3. `--production-total` is an explicitly provisional flows scenario.
`simulate` saves a proposal ID and run ID, without changing a workbook. Omit
`--live` for entirely workbook-only analysis. `--force-refresh` bypasses source
TTLs; ingestion force-refresh reparses without saving Excel. `--registration`
selects an immutable older input pair. `--state outputs/<local-folder>` precedes
the subcommand when separate review state is needed.

Export writes `outputs/norway_review/exports/<run-id>/review_bundle.json`.
Snapshots, parsed cells, catalogue/price caches and `review.sqlite` remain
under the same ignored state directory. Each workbook pair has a content ID;
every registered source and snapshot is hashed before and after numerical
operations. A changed original is flagged; a changed snapshot is rejected.
Original paths stay in local registration files and are omitted from handoffs.
Do not add source workbooks, private caches or review exports to Git.

The package is offline-capable without the currently uncommitted Basis/EOD
helpers. Optional live mode reuses their read-only functions when available;
missing helpers or credentials produce unavailable evidence. It uses existing
SHOOJU_SERVER/SHOOJU_USER and prefers SHOOJU_READ_ONLY_KEY over SHOOJU_KEY.
Never print tokens or assume a general token is permission to submit data.
This package calls only `get_series`/`scroll` through the read helpers. It has
no submission or workbook-save interface.

## Review and verification

```powershell
& $reviewPython -m norway decision <proposal-id> --status accepted --reason 'Reviewed with analyst'
# After the analyst independently edits and refreshes Excel:
& $reviewPython -m norway decision <proposal-id> --status 'manually applied' --reason 'Analyst edited and refreshed Excel'
# Ingest the refreshed source pair using the ingest command above, then:
& $reviewPython -m norway verify <proposal-id> --record --reason 'Compared refreshed caches with scenario'
# Only after the analyst actually submits outside this tool:
& $reviewPython -m norway decision <proposal-id> --status 'manually submitted' --reason 'Analyst submission attestation'
& $reviewPython -m norway history
```

Accepted/rejected/revised decisions require a reason. Acceptance never implies
application. Verification requires a new workbook hash, the proposed formula or
control, matching predicted cells and reconciled baseline arithmetic. Recording
verified requires an earlier explicit manual-application attestation. Submission
is a separate analyst attestation, never executed by this software.

The default threshold (2 bcm/year) and residual range (1–2 bcm/year) remain
provisional. `analyse --threshold <value>` is a one-run, unapproved override.
To deliberately approve a reusable local policy, use:

```powershell
& $reviewPython -m norway approve-policy --threshold 2 --residual-min 1 --residual-max 2 --reason 'Explicit analyst approval of review limits'
```

This appends a separate policy proposal and approval. No policy was approved
during development. Imported files cannot change policies.

Version 1.0 feedback format (replace the run ID with the exported run):

```json
{"schema_version":"1.0","run_id":"<exported-run-id>","recommendations":[
  {"reason":"Investigate AA cancellation", "decision":"proposed",
   "changes":[{"cell":"Forecasts!AA134","after":-2}]}
]}
```

```powershell
& $reviewPython -m norway import recommendations.json --run-id <exported-run-id>
```

Suggested decisions, including accepted/rejected/revised, enter as **new
unverified proposals**, preserving the suggested status. Recalculate changes
locally before deciding or verifying them. Import never attests application or
submission. The dashboard provides the same explicit import and review actions.

## Modules and verification evidence

| Module | Responsibility |
| --- | --- |
| `norway/workbooks.py` | OOXML read-only parser, styles/date/shared-formula handling, immutable snapshots, hash guard |
| `norway/formulas.py` | Closed expression interpreter; unsupported functions fail explicitly |
| `norway/flows.py` | Exact conditional rebalancer, stages, capacity and supply checks |
| `norway/production.py` | Day-count diagnostics, field registry, supported additive paths |
| `norway/sources.py` | Complete source-expression/SID inspection, read-only metadata/publication/pricing adapters, TTL cache |
| `norway/history.py` | One SQLite store, immutable runs/proposals, append-only decisions/policy approvals |
| `norway/review.py` | Shared analysis, validation, handoff and manual-change comparison |
| `norway/__main__.py` | CLI |
| `norway_dashboard.py` | One Streamlit UI with Production, Flows, Review history |

Checked 19 October 2026 against the supplied local reference files:

- All **51 consecutive eligible forecast rows** reconcile, including intermediate
  allocation, rebalancing and final residual, at maximum absolute difference
  **5.684341886080802e-14 mcm/d**, below 1e-8. Historical rows with a different
  actuals branch are deliberately outside this forecast-engine benchmark.
- October AA +1 leaves all final route outputs unchanged. Positive/negative
  residuals, binding capacities, zero allocation, K-dependent route capacity,
  branch changes and conservation identity have offline regression tests.
- Production HN=326.6342372265713, HP/independently summed Tracking daily
  MTD=331.2857894736842 through 19 October (19 days), deviation
  -4.6515522471129 mcm/d = -1.6978165701962 bcm/year using a 365-day rate
  equivalent. Full-month equivalent is -0.1441981196605 bcm (31 days).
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
- 28 offline backend tests passed; Streamlit application startup/interaction
  tests passed. The .cmd launcher was invoked successfully from the parent
  directory and bound only to localhost. Visual inspection remains unavailable
  because this session exposes no browser or native application surface.

Run checks with the approved interpreter:

```powershell
& $reviewPython -m unittest discover -s tests_norway -v
```

Private-workbook tests skip when the reference files are absent. Synthetic
branch/persistence tests still run; fixtures do not embed proprietary data.
Dashboard tests use an isolated output directory and never record test decisions
in the analyst's log. No shared environment packages were changed.

## Known limits and restart point

The engine reproduces downstream mathematics **conditional on cached upstream
boundaries**. It does not independently rebuild UK/Troll regressions, every
decline/depletion history, source-query evaluation, reservoir/regulatory limits,
or future-month propagation of an edited field assumption. Cached values may
be stale even when arithmetic reconciles. Unknown/UDF/error behaviour is
unverified; IFERROR does not mask unsupported calculations in Python.

Production eligibility requires a highlighted field leaf, an explicit terminal
additive assumption, reconciled field arithmetic and a reproduced aggregate
path. Other cells remain investigation-only. Existing assumptions are reviewed
before larger interventions; no field is chosen solely to close the total gap.
Current candidate ranking is based on path support and smaller reversals of
existing assumptions; operational feasibility still requires analyst evidence.

Monthly maintenance assumptions already embedded in the workbook are shown,
with zero automatic additions. Daily remaining-month schedules, disclosure
vintages and a reliable planned/unplanned classification are unavailable here;
no numerical historical unplanned-outage expectation or hindsight backtest is
claimed. New immutable snapshots improve future revision evidence but do not
reconstruct unavailable historic publication dates.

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

Restart on `feature/norwegian-review`. Task-owned files are the modules/table
above, `.streamlit/config.toml`, `requirements-norway.txt`, this document,
`tests_norway/`, launcher, and `excel_files/.gitignore`. Existing Basis/EOD edits
and staged changes were preserved. No upstream publication was authorised for
this branch. The next substantive work requires analyst-supplied event vintages,
operational constraints and delivery-month commercial evidence, not broader
forecast automation.

Git checkpoint: the user authorised reuse of Git identity settings from other
repositories. Use the existing `norway-gas-routing` repository-local author
identity through command-scoped Git settings; no global settings are needed.
Commit only the task-owned paths listed above and preserve the pre-existing
staged Basis/EOD blobs. Do not publish the branch implicitly. Parent commit:
`96597ab`.
