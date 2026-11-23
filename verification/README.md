# Browser-free interface verification

Run from `gas-reporting` with the mandated workspace interpreter. This is a small
pytest suite, with no application changes, new packages, browser exporters, web
server or browser automation. Existing modelling tests remain authoritative.

```powershell
$runPath = Join-Path (Get-Location) ('outputs/verification/browser-free_' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
New-Item -ItemType Directory -Force $runPath | Out-Null
& 'C:/Users/martell.brighten/Documents/repos/.envs/env1.0/python.exe' -B report_outputs.py verification -m pytest verification norway/tests/test_production_chart.py norway/tests/test_monthly_review.py -q -rs -p no:cacheprovider --verification-artifacts="$runPath" --junitxml="$runPath/pytest.xml"
```

Use `-m pytest verification` alone for just the new interface/report checks.
Keep outputs local: generated evidence includes private saved report content.
Without `--verification-artifacts`, evidence is disposable and is removed by the
output helper when the child exits. General runtime scratch (including AppTest
source generation) stays under `verification/.runtime-*`; explicit review stores
use data-only `outputs/.tmp/` scratch. Retained evidence and ZIPs must never contain
Python source, copied source snapshots or bytecode. Keep only useful final evidence;
the retained 9 November test receipt is identified below.

## What this repository actually runs

* `norway/dashboard.py` is the Streamlit entry point; Production, Fields,
  Maintenance, Flows and Reviews are its registered page scripts. Charts use
  Plotly. Existing tests already use AppTest, often through unittest and some
  through strings that exercise individual components. The new pytest fixtures
  execute the real entry point with the established synthetic OOXML fixtures from
  `norway/tests/test_workbook_refresh.py`, including formula caches. They preserve
  real parsing, calculations and page code, isolating only input paths, provenance
  and optional live-source configuration. Synthetic outputs are not Norway findings.
* `norway/analysis/forecast_decision_validation/exports.py` emits a static HTML
  report with inline SVG, tables and relative links to XLSX/Markdown companions.
  Tests call `export_html` and `daily_svg` directly. They never call the legacy
  optional Chromium renderer or the analysis runner. Input is the existing frozen
  `outputs/norway_review/forecast-decision-validation_20261103-01/analysis.json` and its
  companions. Missing private inputs produce explicit skips, never invented reports.
  This historical analysis has its own methodology; regenerating its presentation
  does not adopt it as the current dashboard methodology.
* Basis (`basis/extract.py`) emits matching JSON, interactive HTML and CSV tables.
  `basis/report.py` renders both companions from that one calculation; focused
  browser-free tests live in `basis/tests/test_report.py`. EOD emits JSON. There
  is no active Basis/EOD Streamlit entry point.
  Scratch scripts and archived reports are not additional application entry points.

## Coverage and limits

| Evidence | What is verified | What it does not establish |
| --- | --- | --- |
| AppTest | Displayed forecast, MTD and deviation, honest unavailable risk, six-component waterfall, five-page navigation, field edits, rejected negative forecast, retained last valid simulation, disabled save, recovery/reset and missing-source retention | Browser DOM, CSS, responsive layout, hover, keyboard access, custom JavaScript or real table-cell clicking |
| Plotly specifications | Trace names/values and six waterfall components emitted by the application | Plotly.js drawing/layout correctness |
| Report HTML | Required sections, key computed values, five tables, balanced important elements, unique IDs, local links/assets, no scripts or non-finite values, exact generated SVG geometry | Browser layout, responsive rendering or JavaScript behavior |
| Calculation tests | Existing monthly-review signs/day weighting/residuals and production-chart missing/duplicate/completed-day handling; saved report volume/mean/package identities checked separately | New production findings, provider freshness, a full model backtest or exhaustive regression coverage |
| `production-traces.png` | Matplotlib Agg preview uses the existing application's Plotly trace objects and preserves gaps, labels, colours and line styles; no calculations are reimplemented | A screenshot or pixel comparison of the Streamlit/Plotly UI; annotations and full Plotly styling are not reproduced |
| `report-chart.svg` | Exact SVG from the existing report generator, with only a standalone namespace added | A raster inspection unless a compatible local renderer is separately used |
| Optional `report-weasyprint.pdf` | A print-layout trial of this genuinely static report, when WeasyPrint and its native libraries are already usable | Browser layout or JavaScript correctness; generating a PDF alone is not visual inspection |

The tests block provider connections, application socket connections and process
launches. Windows asyncio's own `socketpair` handshake is allowed only within
that interpreter IPC operation; this does not launch a Streamlit server. Review
state is disposable and remains under `outputs/`, preserving the application's
path restriction. The source-file deletion test affects only a generated fixture.

## Dependencies and optional evidence

The inspected shared environment has Streamlit 1.65.0, pytest 9.1.1, Plotly 7.1.0
and Matplotlib 3.11.2. WeasyPrint and Kaleido are absent. No packages were installed
and `requirements.txt` was left unchanged. Matplotlib is optional to the test
suite and skips explicitly if absent; WeasyPrint is also optional and skips when
absent. If WeasyPrint is present but native libraries/rendering fail, the trial
fails visibly rather than disguising the problem as a pass.

Do not substitute Plotly `write_image`/Kaleido: current exporters may launch
Chrome. The preview uses Matplotlib's noninteractive Agg canvas directly.

## Recommendation

Use this as the default first verification step for functional dashboard changes
and static report changes. It exercises real application code in the existing
sandbox with modest test-only complexity. Keep private-report skips visible, and
retain the relevant calculation tests alongside it. This is not a complete visual
acceptance gate. For material Streamlit layout, responsive behaviour or browser
interactions, use the shared inspector selectively where appropriate. HTML report
browser inspection requires an explicit user request; the user performs final
visual review. Follow the authoritative
[workspace visual design preferences](../../VISUAL_DESIGN_PREFERENCES.md) for the common
verification policy.

## Local trial, 9 November 2026

Final focused run: **30 passed, 1 skipped, 17 subtests passed in 15.96 seconds**.
No failures remain. The preceding focused run also passed (24.52 seconds, before
the additional malformed-HTML case). The skip is WeasyPrint being absent; no PDF
was generated. One existing Shooju import emits a datetime deprecation warning.
The full repository suite and live provider reads were not run.

The final test receipt is retained at
`outputs/verification/browser-free-verification_20261109-01-pytest.xml`. Reproducible
report copies, chart previews and intermediate captures were removed during cleanup.
The original analytical report and inputs remain in
`outputs/norway_review/forecast-decision-validation_20261103-01/`; current checks
regenerate presentation in isolated scratch. The original trial checked preview
legibility and SVG geometry/content, without testing browser layout, responsiveness
or JavaScript interactions. No browser or Streamlit server was launched.

Git provenance: `feature/browser-free-verification`, based on `37d46ef` with the
pre-existing dirty working tree and staged changes retained. Only `verification/`
belongs to this task; the checks target the current working application, which
itself includes pre-existing uncommitted source files. No upstream is configured
for this feature branch and publication is not authorised, so nothing is pushed.

## Final native Streamlit experiment, 9 November 2026

The final experiment was **inconclusive for native browser feasibility**. Chrome
was installed but never launched: AppTest warm-up failed at `norway/ui.py:112`
with `AttributeError: 'NoneType' object has no attribute 'metric'`, before server
readiness. Source files changed concurrently; no rerun was made. Two approvals
were required (experiment and cleanup); this was not a permissions block. No
populated screenshot or repeat capture was produced, and no reusable browser
command was established. The existing
[outcome and adjacent logs](../outputs/verification/final-native-streamlit_20261109-140627-491707-outcome.json)
remain experiment evidence, not an operational Streamlit inspection method.
