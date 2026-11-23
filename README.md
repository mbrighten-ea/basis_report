# gas-reporting

Local, read-only gas reporting tools. Work from this repository; use the approved
workspace Python environment. No package installation or separate web API is needed.

```text
basis/             Basis extractor, report notes and tests
eod/               EOD extractor, source notes and tests
norway/            Norwegian review backend, dashboard, notes and tests
excel_files/       Private source workbooks (never edited or committed)
archive_reports/   Existing reference reports
outputs/           Local generated results, separated by workflow
report_outputs.py  Small shared output-path helper
run.ps1            Command launcher for all three workflows
launch_basis.cmd   Double-click Basis collection with JSON, HTML and CSV output
launch_eod.cmd     Double-click today's EOD collection and JSON output
launch_norway_review.cmd   Double-click dashboard launcher
requirements.txt   Existing environment dependencies; do not install without approval
```

Domain logic and tests belong to their owning top-level package. Norway retains
its existing `analysis/` and `experiments/` subpackages. Shared report checks live
in `verification/`; there is no wrapper `src/` or `report_data/` package.

```powershell
.\run.ps1 basis 2027Q1 --as-of 2026-10-19 --previous-as-of 2026-09-16
.\run.ps1 eod 2026-10-19
.\run.ps1 norway validate --month 2026-10
```

Double-click `launch_norway_review.cmd` to open the local Streamlit dashboard.
Run it again for another instance: Streamlit selects an available port and prints
the running URL. The console shows server output and pauses on startup errors.
For an explicit port, use `.\launch_norway_review.cmd --server.port 8600`;
add `--server.headless true` to run without opening a browser.

Double-click `launch_basis.cmd` for Basis collection: enter the delivery quarter,
an as-of date (Enter uses today) and an optional previous comparison date. It
saves matching JSON, interactive HTML and CSV tables in `outputs/basis/`. See [Basis](basis/README.md)
for noninteractive arguments. `launch_eod.cmd` runs EOD for today.
The launchers resolve the repository directory when started elsewhere.
Direct commands use the same approved interpreter:

```powershell
& 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe' -m basis --help
& 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe' -m eod --help
& 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe' -m norway --help
```

Output names use readable UTC dates and minutes:

- `outputs/basis/basis-2027Q1_2026-10-19_14-35.json`
- `outputs/eod/eod_2026-10-19_14-35.json` and its matching `.snapshot.json`
- `outputs/norway_review/norway-2026-10_2026-10-19_14-35.json`

Basis/EOD keep earlier files. Repeated runs within a minute use `_r2`, `_r3`, etc.
Historical EOD extractions also retain the requested report date in the prefix
when it differs from the extraction day. Exact report dates, data cutoffs and
retrieval times are recorded in the JSON.

Norway keeps **one current export per reporting month**, directly in its output
folder. A successful export replaces the previous visible handoff for that month;
it does not delete the permanent run or analyst decisions. Input snapshots,
parsing/source caches and the append-only review database live in the internal
`outputs/norway_review/.state/` directory. There are no per-run export folders.

See [Basis](basis/README.md), [EOD](eod/README.md) and
[Norwegian review](norway/README.md) for calculations, source evidence and limits.
Shared environment and permission rules are in the workspace `../AGENTS.md`.

Run focused offline checks through the existing output helper:

```powershell
& 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe' -B report_outputs.py basis -m unittest discover -s basis/tests -v
& 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe' -B report_outputs.py eod -m unittest discover -s eod/tests -v
& 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe' -B report_outputs.py verification -m pytest verification -q -p no:cacheprovider
```

Tests requiring private inputs skip explicitly when those inputs are absent.
Live Shooju reads are optional and never part of the offline test run. Workbook
and Shooju writes are unavailable. See [verification](verification/README.md)
for optional retained verification evidence.

## Module outputs and temporary files

`outputs/` is exclusively for generated data, analytical tables, charts, reports
and necessary non-executable supporting evidence. Never create, copy, store or
execute Python source there, including temporary directories, ZIPs, source copies
and bytecode caches. Keep reusable or experimental code in the owning package,
analysis or test directories; delete disposable scripts after use.

Keep operational reports directly in `outputs/basis/`, `outputs/eod/` and
`outputs/norway_review/`. Basis selects previous vintages nonrecursively; EOD JSON
and its `.snapshot.json` stay together. Norway monthly naming, discovery and the
persistent `.state/` store are unchanged. Never clean or relocate that live store.

Legacy Norway verification containers are grouped in
`outputs/norway/<investigation>_<date>/`, replacing the old top-level `norway_*`
folders. Their retained contents are unchanged. Current reports, analytical
evidence and handoff discovery continue to use `outputs/norway_review/`.

Keep outputs shallow. A substantial investigation uses one descriptive folder
`outputs/<module>/<investigation>_<date>/` (Norway uses `norway_review`), containing
its final `report.html`, `review.md` and necessary numerical/source evidence.
Simple one- or two-file results can live directly in the module folder with clear
names. Shared verification follows the same pattern under `outputs/verification/`.
Do not add `studies/`, `experiments/`, `archive/`, separate date/run layers or empty
standard folders. Extra nesting is reserved for a concrete existing asset need.

Historical investigations and their fixtures now use these flat module locations,
including `outputs/norway_review/forecast-decision-validation_20261103-01/` and
`outputs/norway_review/screen-review_20261102-01/`. Distinct input vintages and
meaningful comparisons remain separate. Reproducible dashboard sandbox stores,
intermediate pins, duplicate source copies and obsolete helper scripts were
removed; final reports, essential captures and unique recovery patches remain.
Historical Python copies have been separated from results: each affected
investigation records `code-provenance.json`, referencing identical repository/Git
code or unique recovery material in the owning analysis directory. Evidence ZIPs
contain results and provenance, never Python source.
Original safety manifests retain the original run's paths and hashes as historical
provenance. Active runners, fixture paths and report links use the retained locations.

Verification previews are disposable unless they preserve a specific useful
finding. Retain the final result and necessary evidence, rather than every test
run, screenshot or intermediate preview. Record the code revision and hashes,
input provenance and parameters alongside results; do not duplicate source code.
Promote useful scripts into the owning source/analysis/tests and delete disposable
scripts after use.

`run.ps1` and the three launchers use `report_outputs.py` to run from this
repository. General child-process temporary files go under
`<module>/tests/.runtime-*/` (or `verification/.runtime-*/`) because libraries such
as AppTest generate executable source there. TEMP, TMP and TMPDIR change only in
the child process; runtime scratch is removed when it exits, including failures.
No user-level environment is changed. Python bytecode writes are disabled.

Explicit data-only scratch and isolated review stores still use
`temporary_directory(module)` under `outputs/.tmp/<module>/run-*/`, as a context
manager or with `cleanup` registered immediately via `addCleanup`. Never put code
in these data directories. Forced termination can leave scratch behind: remove
only confirmed disposable, inactive leftovers.

`.agent/` is retired: no dashboard, scraper or supported command depends on it.
Never create or execute project code there or write test state or evidence there.
Its worthwhile non-browser evidence has moved to module outputs; obsolete helpers
and duplicates have been removed. Browser profiles excluded from this cleanup
remain for manual review; the legacy Norway output containers are grouped under
`outputs/norway/`. Do not recreate `.agent/` for development or reporting. Delete
only confirmed disposable, inactive artifacts.
Published reports, source vintages and analyst decisions have no blanket age-based
deletion policy.

## Adding a module

Add a top-level Python package with its domain tests and source-specific handling.
Use `outputs/<module>/` for operational reports, one `<investigation>_<date>/`
folder directly below it for substantial research, and
`outputs/.tmp/<module>/<unique-run>/` for disposable work. No `studies/` layer.
Reuse `report_outputs.py` and genuinely shared checks in `verification/`; do not
import another module's internal scripts or consume its generated outputs as
infrastructure. Integrate with `run.ps1` when useful, extending its module list;
add a dedicated launcher only when it helps users. Preserve Norway's existing
`norway_review` operational name. No example package or empty folder tree is needed.
