# Norway forecast decision validation

Read-only investigation of the **2 November 2026 handoff**. This is not a dashboard
implementation or a replacement forecast model. Existing Excel, reviews, caches,
settings, provider adapters and Git index are never written by these scripts.

From `C:/Users/martell.brighten/Documents/repos/gas-reporting`, use only:

```powershell
& 'C:/Users/martell.brighten/Documents/repos/.envs/env1.0/python.exe' -B norway/analysis/forecast_decision_validation/run.py --new-run
```

The command creates a unique directory under
`outputs/norway_review/forecast-decision-validation_<UTC-date-time>/`, records safety hashes, loads the
registered hash-named OOXML parses and checks their original workbook identities,
reconstructs the calendar and unknown-risk estimator through existing functions,
simulates field packages exactly, exports HTML/XLSX, runs focused tests and creates
a compact results-only ZIP. Source remains in this analysis package; the manifest
records the Git commit, script paths and hashes instead of bundling Python files. All numbers flow through `results.json` → `analysis.json` → exports.
`findings.py` holds explicit evidence judgements; `exports.py` only presents them.
No formulas execute in the audit XLSX. No dependency installation is required.

The fixed origin is registration
`4a34f6cd68350ce4d5918c93a1a0b99525a1274fd63fdf5c17261ef11cf3699b`
and `outputs/norway_review/screen-review_20261102-01/final-bundle.json`.
The source is not inferred from the latest active registration. Cache reads select
the exact identity **and a capture no later than the handoff timestamp**
`2026-11-02T18:10:25.193831+00:00`; later-cutoff captures are comparison evidence
only. Missing captures remain missing. Refresh loaders and provider connections
are blocked. Source vintage/publication gaps are explicit, not backfilled.

For the delivered run:

```powershell
& 'C:/Users/martell.brighten/Documents/repos/.envs/env1.0/python.exe' -B norway/analysis/forecast_decision_validation/test_validation.py --output outputs/norway_review/forecast-decision-validation_20261103-01
```

The 14 tests cover calendar anchors, volume weighting, recovery/loss sensitivities,
known/future overlap, time exclusion, the unrounded 0.05 action threshold, signed
joint allocation accounting, Draugen provenance, and matching HTML/XLSX values.
Existing dashboard and protected flows tests are not changed or rerun.

The current national October snapshot has no complete matched 31-day outcome, and
no matched original historical field forecast/final outcome pair was established.
Capacity archive scores are conditional retrospective as-of tests, not production
accuracy validation. The 50% factor and workbook recovery remain scenarios.

Optional standalone HTML rendering uses an existing headless Chromium Edge with a
new isolated profile, never the user's browser. In this run it failed with a GPU
sandbox process error, so visual QA is **not performed** and no screenshots are
claimed. OpenXML reload and HTML structural checks passed. Browser profiles/logs
are not analytical inputs; profiles are excluded from the ZIP.

The safety receipt records 114 cache additions and a changed review database from
a concurrent external refresh. The analysis neither invoked nor wrote that state.
Original workbook hashes, JSON reviews, dashboard/protected code and Git index
matched the start receipt. Inspect `safety-after.json` before drawing a broader
whole-state integrity conclusion. No source changes are reverted.

To regenerate presentation only from this run's computed results, use
`run.py --export-run <run-directory>`; after tests/safety receipts, use
`run.py --finalize <run-directory>`. These write only that analysis run's artifacts.
Use `--new-run` for a fresh calculation rather than overwriting an earlier run.
