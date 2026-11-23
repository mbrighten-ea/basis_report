# Refresh safety audit

## 22 October update: bounded maintenance-context loading

The user's final workflow priority authorises automatic loading of the missing
future maintenance outlook. `maintenance_loading.ensure` attempts a missing
schedule/event/history context once per dashboard session, keyed by selected
registration/month/as-of. It marks the attempt **before** I/O, including failures.
Page navigation and subsequent reruns do not retry. Missing evidence produces a
visible warning and an explicit **Retry maintenance forecast** control. A new
deliberately selected context may make its own bounded attempt.

The loader calls maintenance's existing read-only `get_series`/`scroll` adapters
under their historical cutoffs, reuses successful immutable historical captures,
then recalculates the whole review offline. No ingestion, workbook save,
recalculation, COM, price refresh or Shooju write is involved. The first capture
may take longer while the historical sample is populated. Missing history remains
unresolved; no October constant or zero is fabricated. Full external refresh in
Settings remains explicit. The earlier no-implicit-fetch audit below is a dated
checkpoint; this narrowly scoped maintenance bootstrap is now its documented
exception. Tests cover success, failure, explicit retry, context changes,
month-end, complete evidence and navigation without repeated requests.

Audited 19 October 2026, before changing the dashboard. Calculation engines and
the source-workbook read-only boundary are preserved.

## Removed control: Force refresh

There was no separate callback. In `dashboard.main`, `refresh = st.button(...)`
caused the following branch:

1. `workbooks.opened(state)` selected the latest registration, read parsed JSON
   and SHA-256 checked both snapshots and any accessible originals.
2. `review.analyse(state, month, as_of, live=live, force=True)`:
   - `history.invalidate_legacy`: append policy invalidations to local SQLite.
   - `workbooks.opened`: read the registered snapshot caches; hash-check originals
     and snapshots before/after. No ingestion, Excel launch or workbook save.
   - `validate`, production diagnostics/registry/candidates, maintenance formula
     links and flows scenarios: pure Python arithmetic using explicit cached
     upstream boundaries. Workbook UDF/submission text is never executed.
   - With live reads **disabled**, no external source requests.
   - With live reads **enabled**, `maintenance.analyse` calls `read_many` for
     monthly/daily/prior-day maintenance, `events`, and `historical_additions`.
     `sources.published_production` uses `eod.extract.fetch`;
     `sources.forward_prices` uses `basis.extract.market_on_date/read`;
     `sources.metadata` reads the catalogue. The existing Shooju connection is
     used only through **get_series** and **scroll**. A read-only token is preferred.
   - `sources.cached_read(..., force=True)` bypasses cache reuse, including
     immutable historical-source caches. Successful responses create new local
     timestamped JSON records; failures do not silently serve stale data.
   - `review.code_version` hashes code and runs exactly two read-only external
     Git commands: `rev-parse HEAD` and `status --porcelain` (scoped safe.directory).
3. `history.save_run` writes an immutable run to local SQLite.
4. The resulting bundle/key replace Streamlit session values.

**No** Excel COM, xlwings, macros, Excel executable, source recalculation,
source-workbook write, SJWrite, publication or Shooju write endpoint is present
on this path. It does not call `ingest`, `export`, `st.cache_data.clear` or
`st.cache_resource.clear`. It does not delete caches. Local state initialisation
can create `.gitignore`/directories and migrate known legacy internal paths into
`.state`; the ordinary registered path does not move source workbooks.

The old UI also fetched externally on live-mode/period changes and after the
30-minute display timeout. That implicit retrieval is removed.

## Explicit operations in Settings

- **Register new workbook snapshot**: `ui_session.register_inputs` ->
  `workbooks.ingest(force=False)` -> `unchanged` -> binary read/copy into a
  content-hash snapshot -> OOXML `parse` -> new parsed JSON/registration if absent.
  Then a workbook-only review is calculated and saved. Originals are hashed
  before/after and never opened for writing. Existing snapshots/caches are not
  overwritten. No external reads, Excel launch or publication.
- **Update external data**: `ui_session.update_external` -> the audited
  `review.analyse(live=True, force=True, registration=<selected snapshot>)` path
  above -> immutable local run. Never ingests a changed original. Sources, as-of
  cutoffs, retrieval times, failures and TTLs are available in Settings and export.
- **Apply reporting period**: workbook-only calculation using the selected
  registration. No network or ingestion. Changing form fields alone does nothing.

Normal navigation, number entry, scenario reset/save, and Streamlit reruns never
ingest or request external data. Initial display reuses a matching saved run or
calculates workbook-only evidence once; expiry creates a visible stale-data
notice, not a network request. Scenario/decision saves write local SQLite only.
Review export writes a separate dated JSON and removes superseded visible monthly
exports; immutable runs remain in SQLite. Verification reads/hashes a deliberately
registered new workbook pair and writes a decision only on explicit analyst action.

## Verification

`tests/test_refresh_safety.py` exercises the former force-analysis path against
disposable copies, using a read-only service stub that has no write interface,
denied process/Excel operations, captured Git provenance commands and before/after
SHA-256 comparisons. UI tests verify that only the Settings actions call ingestion
or live analysis, and that navigation/controls preserve drafts without retrieval.
Private files are never test outputs or committed fixtures. All local test state
is isolated under repository outputs and removed after the test.

Final checks: 51 distinct Norway tests passed across the backend suite and
targeted UI/refresh reruns. The interaction test covers native page navigation,
retained flow/field drafts, reset, scenario save, decisions, form drafts and exactly
one dispatch per explicit Settings action. The ingestion/refresh audit additionally
denies COM imports, process launches and writable handles on protected inputs;
an attempted append to a disposable input is rejected before any bytes change.
Original production/flows SHA-256 values and staged Git entries remain identical.
All pre-existing calculation-module hashes are unchanged by this UI task.

Actual Chrome desktop-viewport screenshots were reviewed locally at 1440x1000
and 1366x900. Header overlap and excess vertical spacing were corrected. The
Production baseline fits at 1440x1000; Flows controls/results/actions fit at
1366x900 without scrolling. The selected Ormen Lange chart contains 24 numeric
monthly points with readable date axes. Production, Flows, Reviews, field detail
and Settings captures are private local evidence under `retired artifact desktop-review`.
The screenshot helper used a separate headless browser profile after sandbox GPU
restrictions required narrowly approved execution; no browser security controls
were disabled. No live refresh of actual workbooks was needed for visual review.
