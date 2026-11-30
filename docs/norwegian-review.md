# Norwegian production and flows review

Active Production methodology: [Norway dashboard specification](NORWAY_DASHBOARD_SPEC.md). It supersedes earlier dated-calendar review calculations below; historical evidence remains unchanged.

## Loading performance and batched notice refresh - 26 November 2026

This implements the two optimisations proposed in the next section. The methodology,
waterfall, eligibility and Excel baseline are unchanged. The monthly production SIDs
in the maintenance refresh are now fetched in **one exact-list Shooju request**
instead of 21 sequential ones. In a live read-only check, all 21 series came back in
1.9 s, with points identical to a single-series read; earlier captures took 12–41 s.
The batch is all-or-nothing. Any missing, duplicate, substituted, empty or failed
series falls back to the original per-series requests, and every series keeps the
same validation and receipt, with a `batched_series` count added.

Pure maintenance workflow results are saved in `.state/workflow_cache/`. The key is
the notice snapshot, workbook registration, observed dates, workflow version and a
hash of the `norway` and `norway/analysis` sources. Entries are append-only and
published atomically. A later session or restart with the same inputs takes 0.10 s
instead of a full recalculation. Stubbed, incomplete or unreadable entries are never
trusted. Formula address parsing is memoised. Actuals assembly no longer deep-copies
the field registry. The header now shows the maintenance notice vintage, or that a
retained capture is being used after a failed refresh.

On a lighter host load, the offline cold render fell from 46.7 to 13.9 s, and warm
reruns stay at about 0.4–0.5 s. The field analysis (about 5.5 s) is now the largest
cold stage. It is deliberately not saved to disk: each entry is about 106 MB and
changes with every notice capture, and `st.cache_data` already shares it within a
running server. Current state and limitations: [STATUS.md](../STATUS.md).

## Loading and notice-capture recovery - 26 November 2026

Found an operational cache entry at 14:30 UTC with zero event records, no forecast
month and an `AssertionError` refresh outcome. It had been stored as an available
snapshot despite earlier verified captures containing 135 records. This was a
source/fallback defect, not a numerical loss calculation introduced by the visual
cleanup. Later successful captures are also retained; no historical record was
deleted or rewritten.

The workflow now restores the newest verified capture for the exact cache identity
and selected cutoff, rejects wrong-month/future/empty evidence, and does not cache
an empty refresh as success. Failed refreshes retain original source timestamps and
show the retained-capture qualification. Context version 6 invalidates previously
assembled empty live workflows; explicit historical replay remains unchanged.
Missing notices produce one actionable warning rather than duplicate messages.
Evidence-only field ranges show their basis and scope limitation, not a chain of
internal diagnostics or irrelevant optional Excel-mapping messages. No eligibility
rules, calculation boundaries, JSON scenario semantics or Excel files changed.

Removed a deep copy of the entire field-review bundle during maintenance assembly
and bypassed cache deserialization when field evidence identities already match.
Added stage timing and `norway.analysis.profile_dashboard` for repeatable offline
AppTest profiling; `--cpu` adds a diagnostic profiler and `--sources-only` inspects
existing request receipts without running the dashboard.

Latest non-CPU profile on the active local forecast: **33.8 seconds cold / 0.50
seconds warm** AppTest wall time (dashboard body 31.9 / 0.49 seconds). Cold stages:
field evidence 13.9 seconds, maintenance calculation 8.40 seconds, actuals assembly
4.18 seconds and workbook refresh 2.15 seconds. Notice-cache reading was 0.011
seconds; chart serialization calls were each under 0.01 seconds. Earlier runs
varied with host load; these are diagnostics, not a controlled speedup percentage.
Both latest offline renders had no exceptions or warning messages.

Network is excluded from those measurements. The latest saved successful capture
at 14:45 UTC records **35.0 seconds** of sequential monthly production requests
inside the maintenance refresh alone; other successful captures ranged roughly
12-41 seconds. Thus live-source refresh can dominate initial loading, while field
construction is the largest remaining cached-input computation. The next useful
optimization is batching those exact Shooju SIDs and reusing pure maintenance/field
calculations by semantic input identity across sessions, rather than another visual
redesign. Neither batching nor a new source/cache policy is implemented here.

Validation: 125 focused tests and 51 subtests passed, seven private-reference checks
skipped, and the previously documented missing-target legacy replay deselected.
Nine focused notice-recovery/presentation checks passed after the final message
cleanup. User browser rendering and fresh live-source latency remain unverified.
Restart the dashboard process to load changed modules (file watching is disabled).
Restart point: `fix/norway-independent-adjustments` at `ab57571`; changes are
uncommitted/unpushed and the pre-existing staged index is preserved. No upstream
is configured. Continue with the existing forecast/scenario state; do not reload
or activate another workbook merely to pick up this fix.

## Dashboard simplification — 26 November 2026

Applied the 25 November visual preferences to the existing workbench. Removed the
Flows page and route, retaining its read-only inputs, backend accounting and legacy
history. Reviews now contains only saved production/maintenance scenario loading
and ChatGPT JSON export/upload/import. Manual Excel attestations, decision forms,
proposal/history tables and raw evidence panels are removed from that page; stored
records and exported evidence are preserved. Imported production changes still
populate the shared Production/Fields scenario, never Excel.

Production uses one compact numerical context line instead of four KPI metrics,
unbordered paired charts, the unchanged six-component waterfall and field editor.
Material independent suggestions and active selections receive default focus;
Search and Show all eligible fields expose other choices without clearing hidden
selections. Removed duplicate selected-field lists and routine source narration.
Fields technical evidence, Production sources and historical maintenance displays
now compute only when opened. Reviews assembles its evidence handoff only on export.
Maintenance keeps the daily outlook, restriction allocations, explicit overrides
and save action, without the former forensic tables. Missing-input, conditional
mapping and stale-capture qualifications remain visible where consequential.

Chart inspection checks continuous actuals without ordinary markers, a visible
singleton observation, retained gaps/estimates/scenarios and the future-only unknown
maintenance allowance. Paired plots use the same 340px layout and tighter margins;
display formatting never changes precise signed edits or calculation inputs.

Validation: final focused regression run passed **96 tests and 34 subtests**;
seven absent private-reference benchmarks were skipped and the known older
national-target replay was explicitly deselected. Coverage includes all four
pages, JSON upload/load/export, unchanged workbook hashes, signed-input precision,
reset, hidden selections, working search/show-all, lazy disclosures, retained
maintenance controls and chart/data semantics. Both working-tree and staged
`git diff --check` pass. The broader attempt exposed
12 maintenance replay setup errors from missing
`outputs/norway_review/norway-2026-11_2026-11-12_09-15.json`, plus the existing private
November replay assertion that subtracts from an unavailable national target.
Neither missing evidence nor that older numerical expectation has been fabricated
or relaxed. Browser rendering, legend wrapping and narrow-screen layout await the
analyst's visual review; no browser was launched.

Restart point: branch `fix/norway-independent-adjustments`, HEAD `ab57571`.
Pre-existing staged/unstaged work and the 28-file index are preserved. This cleanup
is unstaged, uncommitted and not pushed; Git author identity remains unconfigured
and no push is authorised. Restart `launch_norway_review.cmd` to reload all changed
modules, then inspect the four-page workflow in the browser.

Dashboard-only JSON scenarios (26 November 2026). The analyst clarified that
imports should map proposed field changes directly throughout the dashboard;
Excel must never be modified. Feedback schema 1.2 accepts exact field identities
and signed net monthly-average `adjustment_mcm_d`, not Excel input cells. The
analysis export includes a context-bound `adjustment_import_template`. Import
validates the entire document before saving proposals, including existing field,
aggregate and physical constraints. Load imported scenario installs that shared
field workspace for Production and Fields. Reset remains reversible.
Calculation reads the immutable dashboard snapshot: original Excel files may be
missing or changed, and are never edited or saved. Saved context/hash checks
still prevent applying the JSON to a different forecast baseline. Legacy cell
imports retain their original input semantics but their freshly verified outputs
now restore dashboard choices without requiring current Excel input recipes.
The reported IndexError was reproduced: an executable net-field scenario may
legitimately have an empty Excel-mapping list. Generic legacy restoration now
skips empty/missing mappings instead of indexing them; imported scenarios use
their verified output/workspace path. No exception masking was added.
Validation: 62 focused tests and 17 subtests passed; seven absent private-reference
benchmarks were skipped. Coverage includes missing/changed original Excel files,
empty/missing Excel recipes, signed/zero field changes, duplicate/unknown fields,
non-finite values, physical bounds, context mismatch and atomic rejection. AppTest
uploads schema 1.2 JSON, loads over a prior scenario, checks Production totals,
tables and waterfall and Fields chart/editor, validates the exported template,
and verifies Reset and unchanged source-workbook hashes. Dashboard-only proposals
cannot attest Excel application or publication. Browser rendering is not checked.
This follow-up remains unstaged on `fix/norway-independent-adjustments`, base
`ab57571`; prior staged and layout-compatibility changes are preserved. No commit
or push, and no original workbook or accepted-live-snapshot write.

Satellite-split layout compatibility (26 November 2026). The new analyst workbook
splits the old Skarv satellite group into Alve Nord (GN), Idun Nord (GO) and Ørn
(GP), shifting the subsequent columns by two. A narrow, header-checked adapter
now supports both this layout and the original pinned snapshots. Production
forecast/volume, cached actual MTD, aggregate discovery, publication arithmetic,
maintenance sensitivities and both input and net-field scenarios use the actual
layout addresses. Forecast HP466 reconciles to 327.6805354839014 mcm/d, not the
unrelated HN y/y cell. Current-month actuals come from HR466. Full field analysis
maps each satellite to its own source identity and unique +1 national coefficient;
each retains conditional net-field scenario accounting. Eirin remains inspect-only
because its existing commissioning/host-scope gates are unresolved, not because
of column placement. The source workbook was verified unchanged. Reload forecast
is still an explicit analyst acceptance; no live state was activated by this fix.
The compatibility guard rejects unrecognised shifted layouts rather than guessing.

Validation: 41 focused layout, dashboard/AppTest, saved-review, import, field-editor
and date-workflow tests passed with 10 subtests. A further 45 calendar, maintenance
and review tests passed; 11 private-reference tests were skipped. The existing
current-analyst-workbook load test passed using disposable copies with networking
disabled, and aggregate/publication caches reconciled. The separate older refresh
AppTest still expects `15.5 mcm/d` instead of the existing `15.50 mcm/d` metric
format; that unrelated assertion is unchanged. Browser rendering was not inspected.

Restart: `fix/norway-independent-adjustments`, base `ab57571`. Prior staged
changes are preserved; this compatibility follow-up is unstaged and uncommitted.
No push is authorised and the previously missing Git author identity is unchanged.

Imported-scenario loading (26 November 2026). Imported proposals previously
retained `kind=imported`, so the saved-review loader neither recalculated them as
production/flows nor populated the shared field draft. Reviews now offers
**Load imported scenario** beside the saved-scenario selector. It revalidates the
original workbook identity, source-file status and supported numeric controls,
then recalculates rather than trusting saved predictions. Production imports
restore signed field choices and selections in their exact saved workbook/date
context; the front Production table, totals, charts and waterfall and Fields
history/editor use that same draft. Loading replaces that context's selected
production scenario, retains the unchanged workbook reference, and stays a
proposal, not acceptance, Excel application or publication. Replay does not
fetch newer actuals. Invalid imports leave the active draft untouched.
No-change imports clear the production selection. Destination imports restore
Flows controls and clear any unrelated provisional supply preview.
The import action now reruns Reviews so newly imported proposals are immediately
available in the Saved scenario selector, without a separate browser refresh.

Loader validation: 72 tests and 10 subtests passed across review persistence,
import validation, workbench state, shared field accounting and AppTest page
navigation. Seven private-reference workbook benchmarks were skipped because
their source files are absent. The UI test imports JSON, loads over a prior
selection, checks the front Production metric/table/waterfall and Fields chart
and editor, preserves the active draft after a failed load, and verifies Reset.
Other checks cover grouped positive/negative/zero changes, no-change imports,
recalculation instead of trusting saved predictions, unchanged proposal status
and source workbooks, stale sources, unverifiable legacy imports, and visible
Flows controls without provisional supply. Browser rendering remains the
analyst's final review. Restart on `fix/norway-independent-adjustments`, base
`ab575716`; the patch remains uncommitted because Git author identity is absent,
with no push or source/forecast publication.

Follow-up: independent suggestions and field sources (26 November 2026). The
analyst approved broadening beyond demonstrable workbook errors to reasonable
evidence-based field adjustments. Suggested change and default draft values now
come only from the field's own judgement, not the national residual. Consistent
reported operating references can support a conservative conditional revision;
the exact rule and retained safeguards are in the dashboard specification.
A separate Residual scenario (optional) table shows target-sized alternatives,
trying larger cases first within existing evidence tiers. Below-0.05 mcm/d changes
are not proposed automatically. Manual edits, selected fields and exclusions
survive refresh; Apply stays unticked for new suggestions. With an unknown
national target, independent corrections and field ranges remain usable;
optional national allocation is unavailable, not invented.

Field actuals previously came from the workbook's `NPD_raw` cache. The new
monthly adapter prefers the existing NPD marketed-gas family through Shooju,
checks definition/units/lifecycle and exact workbook-mapped field/group members,
and replaces only corresponding completed-month history/estimates. Both the
national daily measure and original workbook forecast remain unchanged.
Opening/Refresh actuals loads this evidence once, not on chart/table reruns.
Latest reported field observations, workbook estimates and source fallback are
separately identified. See [field source boundary](norway-production-actuals.md).

The 26 November 10:26 UTC source read returned 139 field identities. Duva's
latest reported month is September (3.4252333333333334 mcm/d via Shooju);
October remains the workbook estimate (3.1535761486627827 mcm/d). The current
accepted workbook and cached field observations yield five executable independent
suggestions: Edvard Grieg -0.7155925323996172, Marulk -0.5800956910288413,
Mikkel -0.16058965675234838, Ivar Aasen +0.057185461121873504 and Duva
+0.2452026138540333 mcm/d. Their aggregate is -1.1538898052049262 mcm/d,
despite the positive national target: they are not residual-matching suggestions.
After selecting those five independent changes, the optional residual scenario
adds ten other fields, taking the combined total
to +4.303739223386856 mcm/d against the previously verified national target
+4.303739223386848. Its numerical residual is below 1e-14 mcm/d, not evidence
that those optional field assumptions are correct. Neither view applies changes automatically.
The optional preview and Fill remainder share the same calculation from current
selected fields/exclusions; unselected independent suggestions are not assumed applied.

Follow-up validation: 189 tests and 41 subtests passed across the new field-source
boundary, source/forecast distinction, actuals refresh/navigation, independent
recommendations in both directions, target invariance, separate optional scenario,
manual/exclusion retention, full-page field controls, recovery and range
accounting, monthly review, maintenance loading and production charts.
Supplementary checks passed: 23 state/materiality/range and exact-notice tests,
then 79 field-source, recommendation, state and table checks including retained
Shooju evidence after a failed refresh. The complete saved-input monthly replay
again returned +4.303739223386848 mcm/d with no unresolved components.
Broader checks retain older mismatches: optional-allocation evidence expects
"Recommendation" rather than "Optional allocation"; a screen test expects four
traces although selected-workbook output makes five; and a cache-identity fixture
omits required workbook sources. No assertions were weakened. The two older
private-replay limits recorded below remain. Browser rendering still requires
the analyst's review.

Dashboard adjustment availability (26 November 2026). Field ranges remain
visible when the monthly adjustment target is unavailable. The Production
table retains conditional scenario endpoints and explicitly labels any
investigative evidence used when a scenario endpoint is absent. Additional
fields without executable national accounting appear in a read-only evidence
table. Selected changes remain usable; an unknown target or residual stays
unavailable and Fill remainder stays disabled. The warning identifies the
actual unresolved input.

The live blocker was Sleipner `2026-379` revision 002, published 24 November
at 19:24:28 CET: 6.1 mcm/d unavailable capacity from 24 November 05:00 UTC
to 26 November 05:00 UTC. The analyst explicitly approved applying the existing
conditional seven-feed D7A assumption at alpha=1.00 to this notice on
26 November. The matcher now admits that exact revision, interval and capacity
triplet alongside the previously approved `2026-378` revision 001. Other
notices, revisions, intervals, capacities or changed feed references remain
blocked. Transit is excluded and confirmed physical attribution remains null.
The workflow context version advances so existing sessions recalculate their
saved notice capture with this approved scope.

Offline verification with the active workbook registration
`c6fdd28145f5546b1709c3c7fd4bfd3058d8f41c87f4628e0e9428740f679cdc`,
actuals through 24 November (retrieved 26 November at 09:51:30 UTC), and notices
retrieved at 09:56:58 UTC produced a complete six-component review. Workbook
forecast 319.7776353053569 mcm/d; current deviation +3.0794480279764116;
known-maintenance contribution +1.4703488206827677; future unknown outages
-0.24605762527233116; adjustment target +4.303739223386848. With no selected
fields the residual equals that target, and the conditional monthly outlook
is 324.08137452874377 mcm/d. No source refresh or workbook edit was needed.
Final browser rendering remains for the analyst to review.

Monthly adjustment blocker (27 November 2026). The adjustment became unavailable
again for three new inputs, none from stale cache or code error:

- Sleipner `2026-379` revision 003 (published 25 November 19:46 CET) extends
  the end of revision 002 by 24 h to 27 November 05:00 UTC. Capacities, asset
  and start are unchanged.
- Troll `2026-380` revision 002 is internally inconsistent: technical 137.3 −
  available 121.3 = 16, while unavailable is 17 mcm/d.
- The 27 November workbook registration (`315b8e26…`) moves Eirin to column GT
  and replaces its hard-coded 1.438 with a depletion formula (1.021715). This
  changes the seven-feed D7A reference from 14.681454 to 14.265169 mcm/d.

The exact-revision, capacity-identity and reference gates block these correctly.
The only implementation defect was that the warning did not name the
unresolved change. The warning now states:

- the revision, interval, capacity and reference differences from the reviewed
  D7A scope;
- the inconsistent capacity values.

Reasons are joined as sentences. No gate or methodology changed.

Robust maintenance adjustment (27 November 2026, later). The analyst authorised
three changes. The calculation is otherwise unchanged:

- Duration-only revisions of reviewed D7A events are admitted automatically, and
  the loss is recalculated.
- The D7A reference is the validated current-workbook seven-feed total.
- Troll `2026-380` provisionally uses the notified 17 mcm/d, with the 16 mcm/d
  sensitivity.

The latest capture gives a target of +1.814801 and an outlook of
324.374020 mcm/d. The 23 and 26 November approved captures are unchanged.
Rules and uncertainty classes are in
[the shadow contract](maintenance-shadow-contract.md); evidence is in `STATUS.md`.

The resolution requires analyst approval; options and quantified exposure are in
`STATUS.md`. If all three items are admitted, the target is +1.819 mcm/d when
Troll uses the notified available capacity, or +1.815 when it uses the notified
unavailable capacity.

Outdated assertions from the 26 November simplification were updated to its
accepted behaviour. This includes the three older mismatches noted above:

- the "Optional allocation" heading;
- the five-trace production chart;
- the cache-identity fixture's workbook sources.

The replay harness now pins notices to the capture cutoff and runs offline.

Validation on branch `fix/norway-independent-adjustments` (base `ab575716`):
68 focused tests and 17 subtests passed across field-range availability,
selection/Reset with an unknown target, monthly accounting, allocation,
maintenance loading, production charts and both approved D7A notices. The
new notice contributes 12.2 mcm over its two-day interval; unrelated stream
ledgers match the prior calculation. Altered notice revisions, intervals,
capacities and additional unreviewed notices are rejected. `git diff --check`
passed. Existing NumPy timedelta deprecation warnings remain.

Two older private-replay assertions still fail: the accepted-forecast test
assumes a numeric target where its saved inputs now yield None, and the Fields
maintenance-control test expects superseded disclosure text. Both failures
were reproduced with the pre-patch Production and allocation code loaded from
the base commit. They are outside this fix; the full repository suite was not
run. Resume from this branch and use the current input checkpoint above for
the analyst's visual review.
The completed patch is staged but uncommitted: Git rejected the commit because
no author identity is configured in this execution context. No identity settings
were changed and nothing was pushed. Restart from base `ab575716` plus the staged
changes on this branch; commit after the approved author identity is available.

Morning checkpoint (23 November 2026). With actuals through 22 November and
the analyst-approved Sleipner D7A assumption for `2026-378` only, the
conditional outlook is **322.799142 mcm/d** against the registered workbook's
**320.204302 mcm/d**. With zero selected field edits, the remaining adjustment
is **+2.594840 mcm/d**. The operator's meter and feed attribution remains open.
Branch `feature/norway-maintenance-waterfall-20261118`, HEAD `c1416a14`,
uncommitted. [Source and physical accounting](maintenance-network-reconciliation.md)
and [conditional replay receipt](../outputs/norway_review/maintenance-workflow_20261118/sleipner-2026-378-approved-waterfall.json).

Recovery on 23 November confirmed the analyst's 11:29 UTC instruction in the
interrupted session. It authorises the 14.681454 mcm/d reference and α=1.00
for conditional decision support on revision 001. The 10:37 and 11:40 UTC
captures each reproduced the receipt's daily profile and all six waterfall
steps exactly. Both workbook hashes, the six implementation hashes in the
receipt and the 29 retained evidence hashes in the 18 November manifest matched.
All 24 focused loading, presentation and Sleipner workflow tests passed, including
AppTest on the 18 and 23 November captures and checks for out-of-scope notices.
The run reported NumPy timedelta deprecation warnings.
Using D7A as confirmed physical attribution still requires operator evidence
identifying the affected meter, feeds and gas-volume basis.

The subsequent field-estimation update admits single mapped production fields
using workbook or historical rates and records the assumed feed in Maintenance.
One field within a quantified host contributes only its additional interval loss.
The 18 and 23 November dashboard replays retain their respective waterfall values.
All 29 focused loading, ledger and presentation checks passed. The approved
November D7A estimate remains sufficient for forecast review.

Production display follow-up (23 November, 14:27 UTC). The same Shooju
Tracking series revised 22 November from 281.30 to 313.19 mcm/d. MTD rose
from 320.621818 to 322.071364 mcm/d over the same 22 dates. With the latest
cached Gassco notices and the existing D7A assumption, the maintenance-implied
outlook is 324.248688 mcm/d against the 320.204302 mcm/d workbook forecast.
At zero selected field changes the gap is +4.044386 mcm/d. Production shows
the workbook, maintenance-implied outlook and selected-field scenario
separately. Use recommended changes applies independent field recommendations.
Fill remainder tries optional allocations while retaining selected fields
and exclusions. A same-window actuals revision retains the notice capture.
After the restart, the 16 focused maintenance loading and presentation checks
passed, including both captured November AppTest replays and the revised
actuals path. An additional 49 focused checks and four offline interface
checks passed before the restart. The three screenshots were unavailable.

Implementation checkpoint (18 November 2026): the user-authorised
workbook-reference maintenance workflow is connected to the existing Production
waterfall. [Evidence](../outputs/norway_review/maintenance-workflow_20261118/review.md)
and [backend contract](maintenance-shadow-contract.md). The final dated checkpoint
below records exact results and verification. Earlier no-integration statements
remain historical. Workbook/published forecasts are unchanged; field edits remain
analyst scenarios. This completes the existing integration milestone and adds no
new estimator-research milestone or Maintenance page.

Current local restart point (30 October 2026): `feature/norway-field-workbench`,
base `37d46ef056c950cb2c9c9054aea8ea93c5ceea65`, uncommitted. MTD/recovery and signed
editing evidence: [report](../outputs/norway_review/recovery_20261030/REPORT.md) and
[compact handoff](../outputs/norway_review/recovery_20261030/recovery-handoff.zip).
Source workbooks and the pre-existing index are preserved. Browser visual QA is
outstanding because Chrome inspection was denied; regression/skip details are in
the report. Earlier dated checkpoints below remain historical context.

Repository cleanup checkpoint (10 November 2026): retained investigations now live
directly under `outputs/norway_review/<investigation>_<date>/`; handoff discovery
and fixture references follow those locations. Live `.state/` metadata and all
operational JSON hashes match the pre-cleanup baseline. Focused cleanup checks:
221 passed, 9 expected skips; one existing display test still expects a 320-pixel
production chart while current code and retained pre-cleanup Plotly evidence use
340. Its presentation behaviour and assertion were left unchanged. Branch
`feature/basis-final-validation`, HEAD `c1416a1`; index preserved, no commit/push.

Source/results separation (10 November 2026): Python files, source snapshots
and bytecode are excluded from outputs, including temporary folders and handoff
ZIPs. Existing source copies now resolve through `code-provenance.json` to their
repository source or unique recovery material under owning analysis directories.
Runtime source generated by AppTest stays in disposable test-owned `.runtime-*`
directories; explicit data scratch remains under `outputs/.tmp/`. Both handoff
builders now export revision/hash metadata instead of Python files. Verification:
94 passed, 1 optional WeasyPrint skip, 21 subtests; direct AppTest source-location
check passed. Protected state fingerprint, operational data, index and HEAD are
unchanged. No commit/push.

## Method and normal workflow

Open `launch_norway_review.cmd`. Navigation is **Production | Fields | Maintenance |
Flows | Reviews**. The dashboard reads Excel; it never launches Excel, recalculates
its formulas, changes source files or publishes forecasts.

### Production: understand the position, then test assumptions

1. Check the reporting month, as-of date and compact source status. The current
   files in `excel_files/` load automatically, including same-name replacements.
   Updated sources reset incompatible working dates and scenarios. Unchanged
   sources preserve intentional selections. **Settings** provides date overrides,
   source detail and **Check workbook updates** for an already-open page.
2. Compare **Original workbook forecast**, **Actual MTD production** and
   **Observed discrepancy**. Discrepancy is actual minus forecast, in mcm/d;
   it is not a verified forecast error. Tracking observations are exit-nomination
   proxies. Specific date/revision differences are explained in source information.
3. Read the production and maintenance charts together. The **Required
   remaining-day average** is the accounting rate needed to reach the original
   workbook monthly forecast, not a prediction. **Illustrative month-end average**
   continues the selected operating and incremental gas-loss assumptions; it is
   not an independently verified central forecast. Maintenance capacity is not
   lost gas production. **Adjust assumption** opens Maintenance.
4. Inspect the **Forecast discrepancy waterfall** before changing fields. It
   reconciles initial discrepancy, selected incremental production effects,
   residual before fields, active field adjustments and final unexplained residual.
   It retains the existing sign conventions and monthly accounting.
5. In **Field adjustments**, tick **Include** to apply a row.
   **Your adjustment (mcm/d)** is the signed additional change to the original
   full-month net field forecast. For workbook 2.36 and entry -0.30,
   **Your forecast** is 2.06. Existing manual inputs stay included once.
   Calculations retain full precision. Commit a numeric edit with Enter or by leaving
   the cell; the simulation updates automatically. There is no Apply button.
6. Untick a field to remove its effect; its entered value is retained for reticking.
   No fields are selected on a new source context. **Alternative options**
   contains distinct additional fields. Investigation-only rows can be inspected
   but have no executable checkbox or forecast input.
7. Verified control bounds, remaining-period checks and joint capacity constraints
   still apply. Invalid inputs are not clamped or partly applied: the error names
   the problem and the last valid whole simulation remains active. Passing these
   checks establishes workbook arithmetic, not physical deliverability.
8. **Reset** clears field selections and restores suggested draft values. It
   leaves Maintenance assumptions in place. **Save draft** records the exact
   selected fields, unrounded forecasts, workbook controls and current maintenance
   context locally in Reviews. It does not approve a forecast or update Excel.

### Fields: investigate the evidence

Use **Inspect** on a Production row to open that field directly, or use the
searchable **Field** selector to inspect any field with available history.
Inspection and scenario selection are separate. **Return to Production** retains
the active scenario, including manual values and temporarily unticked drafts.

The main chart distinguishes **Reported actuals**, completed-month **Estimated
actuals**, and the original workbook **Forecast**. **Recommended forecast** and
**Your forecast** are shown for the review month where relevant. Remembered
unticked edits are not applied. Only the review month changes; later months
remain the workbook trajectory. The operating explanation compares the recent
sequence with maintenance and recovery assumptions. No aggregate delivery series
is presented as daily field production.

One supporting chart adapts to profile anomalies, operating flexibility or
maintenance comparisons. Historical bands are statistical screening ranges, not
technical capacity. Capacity assumptions and workbook production deductions have
separate labels. Maintenance comparison does not establish automatic recovery.
The evidence reference chart uses a numeric **Production rate (mcm/d)** axis:
workbook, historical benchmark, screening endpoint, conservative evidence point,
then suggested forecast. These points are references, not cumulative contributions.

**Why was this adjustment suggested?** identifies the binding sizing fraction
when the retained trace supports it. **How the suggestion was sized** groups
every calculation row into historical evidence, evidence/feasible range,
adjustment sizing and workbook application. It traces the retained workbook value, evidence
anchor, control endpoint, preferred sizing fraction, aggregate discrepancy budget
and final simulated assumption where available. Reconstructed fractions are
labelled. Missing nonlinear iteration details are disclosed. A small suggestion
can be limited by the aggregate residual rather than by the wider field screening
range; that allocation is not independent proof of a field forecast error.
Conditional evidence and control eligibility are separate labels. Aasta Hansteen
and other investigation-only fields remain non-executable when no safe control
is available. Fields never changes the active simulation. Raw evidence and
methodology are expandable.

### Maintenance and Flows

**Maintenance** retains the existing standard forecast, model comparisons and
advanced assumption controls. New unplanned unavailable capacity, total maintenance
exposure and assumed effective incremental gas loss are different quantities.
Changes here affect the conditional production outlook, not original workbook
field forecasts. **Save maintenance draft** records those assumptions locally.

Maintenance cards show **mcm/d averaged over remaining days**. The reconciliation
line separately shows **mcm total estimated gas loss** and its signed **mcm/d
full-month average effect**. The same lost volume is divided by remaining days
for the first rate and calendar-month days for the second. The optional production
loss override is a remaining-days average rate; **Reset to automatic** restores
the existing standard assumption. Signed net maintenance revisions and the separate
new-unplanned risk envelope overlap and are never simply added. A provisional
50% effective-loss assumption is not a validated physical conversion.

The operational calendar-date policy includes all reported observations through
the last available production date, including values labelled Unverified. Future
production and maintenance charts start on the next date. For the saved 26 October
case, MTD includes 1–26 October and the forecast covers 27–31 October. Arithmetic
coverage does not verify source finality or gas-day alignment. If the maintenance
capture is later than the last production date, capacity cards use the existing
reconciled production window rather than the capture's shorter source window.

The former **Flows** page has been removed. Backend flow accounting, the workbook
supply baseline, immutable source snapshots and legacy scenario history remain
unchanged. The flows workbook is still a read-only actuals/input source.

### Reviews, decisions and Excel

**Reviews** contains saved production/maintenance drafts and JSON exchange only.
**Open saved review and scenario** reopens the saved source/date context and
revalidates its controls. A historical field scenario that cannot be represented
safely by current evidence remains readable and is not silently activated.

- **Load imported scenario** loads checked field changes into the shared dashboard
  scenario. **Open saved review and scenario** also restores saved maintenance
  assumptions where applicable. Loading is not acceptance or publication.
- **Export analysis for ChatGPT** prepares a downloadable JSON evidence handoff,
  including active simulation, selected maintenance assumptions, workbook identity
  and previous decisions. It saves a new local evidence run, preserving old runs.
- **Proposed adjustments file → Import as new proposals** checks JSON against reporting period,
  workbook hashes and permitted inputs, then saves new proposals in Reviews.
  Importing is not application, approval or publication.
- Decision forms, manual Excel attestations, verification controls and review
  history tables are no longer shown. Stored history is preserved in the export.
  All adjustments remain dashboard-only. **Settings → Reload forecast** explicitly
  accepts a changed read-only workbook baseline; page visits never replace it.

If a workbook is missing, incomplete or incompatible, the dashboard labels the
last verified context and identifies the failed activation. A production/flows
baseline supply difference is allowed with visible source information; incompatible
reporting periods or invalid calculations are not partially activated. Source
hashes are checked on startup, reload, navigation, metadata changes and explicit
refresh. Ordinary interactions reuse parsed sources and compatible cached evidence.

## Methodology and historical implementation notes

The sections below retain dated evidence and implementation checkpoints. Example
values describe their saved vintages; the workflow above describes current controls.

## Total-month maintenance and broader field review (22 October 2026)

This section supersedes earlier descriptions of additional capacity as a total
maintenance forecast. The prior **1.071111 mcm/d** estimate is a **newly announced
unplanned event-family capacity envelope**, net of already-known same-asset
restrictions. It is not all further revisions and is not a forecast of final total
maintenance. Its current fit is the median of five October samples (2021–2025),
selected through the existing rolling comparisons. Planned changes, existing-event
extensions/upward revisions, cancellations/reductions and unresolved additions
retain separate event classifications. They are not summed across overlapping assets.

The existing signed aggregate-revision estimator is a different target. For the
same nine-day horizon it currently forecasts **+10.977778 mcm/d** (five same-month
samples, median). Both forecasts condition on calendar month/season and remaining
days; neither previously fitted current realised and announced maintenance levels.
Source outcome vintages are seven days after month end, not immutable final truth.

### Capacity accounting and method comparison

`total_maintenance.py` now provides the principal monthly capacity accounting:

| October 22 component | Unavailable-capacity exposure, mcm | Rate basis |
|---|---:|---|
| Realised through October 22 | 755.27 | 34.330455 mcm/d over 22 elapsed days |
| Announced for October 23–31 | 252.90 | 28.10 mcm/d over nine remaining days |
| Expected further signed net change | +98.80 | +10.977778 mcm/d over nine remaining days |
| Expected final month | 1,106.97 | 35.708710 mcm/d averaged over October |

The identity is realised + announced future + further net changes = expected total.
Exposure is the integral of unavailable capacity, **not lost gas volume**. Negative
net changes remain cancellations/downward revisions; a physical floor prevents
cancelling more than the announced future exposure. Missing daily coverage remains
missing. The separate new-unplanned envelope is **9.64 mcm exposure** at full
precision and is **not added again** to the +98.80 mcm signed forecast.

Method A forecasts the final remaining-period capacity level from the median of
three nearest historical origin states, matched on realised-MTD and announced-future
rates using MAD-scaled distances within the same season/horizon. It needs at least
six training cases and refuses extrapolation outside their observed covariate range.
Its monthly forecast adds the current frozen realised exposure. This is a simple
conditional comparator, not an unconditional average of historical monthly totals.

Method B retains the existing direct signed-revision forecast and derives a total
by adding it to today's known exposure. A and B are tested on common rolling-origin
holdouts using only outcomes available before each historical review. A is selected
only when it improves net-exposure MAE on at least three common holdouts and supports
the current conditioning state. Explicit advanced estimator choices retain method B.

Current evidence favours **B**: seven common holdouts give net-exposure MAE
**87.510758 mcm** for B versus **150.482286 mcm** for A; corresponding full-month
rate MAE is **2.878240** versus **4.967374 mcm/d**. These two error metrics share the
same numerator and are not independent validation. Retrospective elapsed-day
revisions are retained separately and cannot masquerade as future losses. The total
shown is explicitly **derived from known exposure plus direct revisions**.

The monthly-capacity forecast remains separate from production-loss conversion.
Verified headroom is preferred, followed by credible historical site replay/validated
responses, then the provisional heuristic. Neither signed revisions nor unavailable
capacity are automatically lost gas. Current quantified gas risk still uses the
new-unplanned envelope: **0.535556 mcm/d** at 50%, **4.82 mcm** lost gas and
**−0.155484 mcm/d** on October's average. Known/revised site losses remain unresolved;
the simple daily gas-loss override is preserved and cannot alter capacity forecasts.

### Expanded historical delivery audit

The earlier empty aggregate-entry/exit queries did **not** establish that Norwegian
delivery history was absent. The audit now follows nine exact Gassco SIDs extracted
from the registered flows workbook's Tracking definitions. Eight contain data;
seven return **2,121 daily observations** over January 2021–October 22, 2026, and
Nybro returns **1,485**. The legacy `St_Fergus` alias is empty; populated `StFergus`
is retained separately. Missing alias/history days are not fabricated zeros.

Queries explicitly use the workbook's Oslo-local `@A:d` daily mean operator.
Metadata is actual-labelled intraday `mcm`; there is no intraday SUM or invented
energy conversion. These are workbook-convention delivery rates, not independent
field production or unconstrained site throughput. Aliases and source identity are
preserved rather than naively aggregating overlapping series. Monthly field actuals
continue to require NPD_raw volume/day reconciliation and source-branch validation.

Three material archived periods (September 2024, October 2023 and September 2025)
now retain 15 new-event investigations and 96 complete pre/during/post route
comparisons. Seven complete calendar days are required on each side; medians are
used, and full archived concurrent-event flags are retained where available.
Technical/available/unavailable capacity triplets were also captured: 14 matched
event triplets validate; one September 2025 triplet fails capacity identity/interval
alignment and is excluded. Routing, linepack, coincident outages and the distinction
between delivery timing and production prevent causal attribution. No calibrated
loss coefficient is claimed and the provisional fallback is not replaced.

Research captures are bounded and explicit. Normal offline calculations/navigation
replay exact cached identities; missing delivery research can be obtained through
the existing explicit external-data refresh. Coverage/research are not predictors
using current-vintage data in historical forecasts. The bounded pure comparison cache
includes exact arrays, reporting month, cutoff and horizon and returns independent
copies; source or date changes cannot reuse stale estimates.

### Analytical field discovery versus executable controls

The previous candidate generator evaluated profile/history diagnostics but gated
proposals on a reconciled highlighted additive field input or maintenance offset.
Consequently most producing fields never reached the table. `field_review.py` now
screens analytical concerns independently of that implementation restriction:
profile extrema, trend/season-adjusted operating ranges, maintenance differences
and conservative observed flexibility. Nonproducing/non-numeric and structurally
coupled components cannot become independent adjustment opportunities.

Current screening covers **131 model components**, including **66 positive independent
components**, with **nine verified controls**. There are four scenario-capable
conditional candidates and **30 additional distinct analytical investigations**.
No new Excel control has been invented. Unsupported fields receive conditional
monthly ranges, rule IDs, source metrics and hypothetical downstream boundary
sensitivities, **not manual changes or executable scenarios**. They cannot join
recommended changes, simulated coverage, approved forecasts or publication. Verified binding
constraints restrict a range or retain a contradicted diagnostic with zero change.

Examples beyond the four existing scenario fields:

| Investigation | Current mcm/d | Conditional revised mcm/d | Change mcm/d | Mechanical basis |
|---|---:|---:|---:|---|
| Aasta Hansteen | 16.24 | 20.04 | +3.80 | Below trend-adjusted observed operating range; Excel mapping unverified |
| Skarv | 12.02 | 14.28 | +2.25 | Below trend-adjusted observed operating range; Excel mapping unverified |
| Kvitebjørn | 5.25 | 5.92 | +0.66 | Conditional historical-range correction; Excel mapping unverified |

Historical records are not guaranteed deliverability. Non-profile analytical steps
are half moves toward the evidence anchor capped by 25% month-to-month continuity;
historical maximum output is never the operating target. Explicit current deductions
are removed when comparing historical ranges on a net basis. No current-month field
actuals, remaining-day deliverability or safe implementation is fabricated.

**Recommended adjustments** and **More adjustment options** retain the five-column
format and are disjoint by normalised field identity. Broad-recommendation endpoints can
no longer duplicate recommended fields in More options. Investigation-only fields
can be inspected through their chart but have no executable input or Apply action.
Labels distinguish **Original workbook forecast**, **Simulated workbook forecast**,
the required remaining-rate benchmark and the illustrative physical outlook.

Executable coverage is unchanged: three optional recommended changes, **0.00 mcm/d supported**,
**2.485425 mcm/d including conditional scenario-capable fields**, and **1.108615 mcm/d**
shortfall against the current **3.594040 mcm/d** maintenance-conditioned discrepancy.
The 30 investigations are not summed to manufacture coverage. No zero-residual
target is introduced. Remaining uncertainty stays with the analyst.

Restart/evidence: `outputs/norway_review/maintenance-source-research_20261023/total-maintenance-before.json`,
`outputs/verification/legacy-checks_20261019-30/workbook-flow-audit.json`, `outputs/norway_review/maintenance-source-research_20261023/individual-event-response-audit.json`,
`outputs/norway_review/maintenance-source-research_20261023/total-options-verification.json` and `retired artifact total-options-final-tests.log`.
The existing feature branch, source snapshots, scenario history, launcher and
unrelated Git index/work are preserved. No workbook recalculation, COM, macros,
Shooju writes, commit or push is part of this work.

Validation completed: **203 tests passed**, no failures/errors, including all **51
flows reconciliation cases**, formula-preserving scenarios, historical cutoffs,
January/summer/autumn/December horizons, positive/negative revisions, missing data,
shared/binding constraints and no-change outcomes. The native four-page workflow
passed. A separate native October 22 check verified disjoint candidate tables,
read-only inspection of Aasta Hansteen, disabled unsafe Apply controls, zero source
requests during navigation, and unchanged capacity forecasts under a daily gas-loss
override. The latter still produces 329.06 mcm/d remaining and 329.82 monthly.

Saved table/trace previews in `retired artifact total-options-visual` were viewed and inspected.
They are **Matplotlib previews of actual table/trace data, not browser screenshots**;
browser layout/keyboard validation was unavailable. The updated compact handoff is
identified by `outputs/norway_review/workflow-evaluation_20261022/workflow-bundle.json`. `outputs/norway_review/maintenance-source-research_20261023/total-options-guards.json`
confirms unchanged hashes for all four original Excel files and all five snapshots,
unchanged existing review/proposal/decision rows, launcher/theme, flow/formula engines,
Basis/EOD files and pre-existing Git index. Branch remains
`feature/general-field-candidates`, HEAD `37d46ef056c950cb2c9c9054aea8ea93c5ceea65`;
changes remain uncommitted and unpushed.

## Daily maintenance production impacts (22 October 2026)

The normal Maintenance view reports **known future unavailable capacity**, **expected
additional unavailable capacity**, and **estimated incremental production loss**, all
in mcm/d over the remaining calendar days. The secondary caption gives lost volume
and the signed full-month-average effect. There is one **Adjust maintenance impact**
expander with an optional total daily gas-loss override and **Reset to automatic**.
The override replaces automatic known/unplanned maintenance deductions, retains
separate operating changes, survives navigation, and is saved with its source/date
context. Legacy methods, percentage/headroom controls, operating assumptions and
historical comparison remain in the collapsed advanced section. Missing evidence
is never displayed as verified zero loss.

Production retains its chart and now has four compact figures beneath it: actual
MTD average, forecast remaining-days production, required remaining-day average,
and illustrative month-end average. The forward rate is the selected operating
baseline less incremental future gas losses, defaulting explicitly to conditional
MTD continuation. The original workbook target and red required-rate benchmark
remain independent of maintenance assumptions and hypothetical workbook revisions.
The bridge uses **Expected maintenance impact (full-month average)**; hover gives
the daily rate and lost volume. Unknown future outage timing is a flat statistical
allowance; confirmed schedules retain their hourly timing and daily variation.

### Source audit and limits

The read-only source audit matched 27 technical/available/unavailable-capacity
records for nine continuing events on six assets: Åsgard, Troll, Ormen Lange,
Nyhamna, Kårstø and Oseberg. Event IDs, revisions, classifications, revision
publication timestamps, operational reasons and hourly intervals are available.
Start/end dates are reconstructed from those intervals; a separate revision-time
field was not established. The matched triplets share event, asset, revision,
publication, units and intervals and satisfy technical = available + unavailable.
Events disclosed after the selected cutoff are excluded.

These definitions follow [Gassco's publication principles](https://gassco.eu/wp-content/uploads/2023/04/principles-for-publication_rev-01.12.2020.pdf).
Technical capacity is a normal long-duration maximum, not an observed throughput;
available capacity and unavailable capacity describe restrictions, not lost gas.
Gassco's entry aggregate accounts for upstream/processing dependencies. Asset
capacity envelopes are retained alongside that aggregate as diagnostics, without
adding overlapping restrictions or promoting capacity to production loss.

The October 22 aggregate known future restriction averages **28.10 mcm/d**.
Matching unconstrained throughput, effective routing and attribution to the MTD
baseline could not be established at these event boundaries. The captured
non-event Gassco catalogue provides system/exit-route series, rather than matching
site throughput histories; the existing aggregate response study has no usable
observations. Monthly model output is not substituted for site actuals. Consequently
the known-site incremental gas impact is **unresolved, not assumed zero**. The site
table shows published available-capacity ranges and the missing evidence explicitly.

`site_impacts.py` calculates site headroom when comparable effective capacity,
contemporaneous throughput, baseline, routing and physical overlap groups are
explicitly verified. It screens hourly intervals before averaging, handles partial
days/DST, uses the maximum loss on a reconciled serial gas route and adds only
independent groups. Known losses are incremental relative to the observed-MTD
restriction baseline; recoveries are signed negative losses. A custom net operating
baseline or separate scheduled/headroom input prevents a second automatic site
deduction. Incomplete site coverage is a limitation, not an extrapolated gas loss.

For additional unannounced outages, automatic selection first considers historical
site replay with origin-vintage operating evidence and netted overlap groups, then
verified headroom or a validated comparable response, then the configured **50%**
heuristic. All fitted samples need compatible historical evidence; current site data
cannot fill historical gaps. That replay evidence is not available in the captured
sources, so the provisional heuristic remains active. It is not calibrated or an
approved EA forecast; unknown outages are not assigned to named sites.

### October 22 accounting and reproducibility

There are nine remaining days, October 23–31. One daily profile determines all
three quantities: `lost volume = sum(daily gas losses)`, `remaining daily loss =
volume / remaining days`, `monthly effect = -volume / calendar days`.

| Assumption | Additional capacity mcm/d | Daily gas loss mcm/d | Lost volume mcm | October effect mcm/d | Forward production mcm/d | Illustrative month end mcm/d |
|---|---:|---:|---:|---:|---:|---:|
| Automatic provisional 50% | 1.071111 | 0.535556 | 4.820 | -0.155484 | 329.593081 | 329.973152 |
| Analyst daily override | 1.071111 | 1.070000 | 9.630 | -0.310645 | 329.058636 | 329.817991 |

The rounded 1.07 capacity example gives 0.535 daily loss, 4.815 mcm and -0.155323
monthly at 50%; displayed values agree. Full-precision frozen evidence produces
the first row. Actual MTD is 330.128636 mcm/d, original workbook forecast
326.379112 mcm/d, and required remaining average is approximately 317.21 mcm/d.
Field revisions change the workbook comparison separately from physical outputs.

Exact-cutoff site records share the bounded maintenance loader: one attempt per
source/month/date/session and explicit retry when absent. Navigation does not
refresh sources. Code fingerprints and source-cache inventory invalidate derived
runs, while dated drafts prevent cross-date override transfers. Existing snapshots,
reviews, launcher, flow allocation and read-only safeguards are preserved.

Audit/restart evidence: `outputs/norway_review/maintenance-source-research_20261023/daily-maintenance-before.json`,
`outputs/norway_review/maintenance-source-research_20261023/site-capacity-records.json`, `outputs/norway_review/maintenance-source-research_20261023/site-throughput-catalogue.json`,
`outputs/norway_review/maintenance-source-research_20261023/daily-maintenance-verification.json` and `retired artifact daily-maintenance-tests.log`.
The compact analysis export includes the selected daily profile, gas volume,
monthly effect, site evidence and conditional-versus-verified interpretation.

Validation: the full suite passed **192 tests**, including all **51 flows rows**.
After final recovery attribution, disclosure-cutoff and override refinements,
**50 targeted tests passed**. Synthetic cases cover January/summer/autumn/December,
early/mid/late and final-day horizons, missing actuals, hourly/variable schedules,
binding/non-binding/shared restrictions, embedded restrictions, exact volume units,
save/restore/reset and independently simulated workbook targets. Native Streamlit
checks against the frozen October 22 review verified both pages, override persistence
across navigation and reset, with zero source requests during navigation.

Saved Production and Maintenance previews in `retired artifact daily-maintenance-visual`
were viewed and inspected. These render actual Plotly traces and current metrics
through Matplotlib; **they are not browser screenshots**. Browser visual validation
was unavailable. The latest compact handoff is
`outputs/norway_review/norway-2026-10_2026-10-22_12-12.json`.

Final guards confirm all four source workbook hashes, all five registered snapshot
hashes, launcher/theme, pre-existing SQLite review/scenario/decision rows and Git
index are unchanged. The active source hashes remain production
`5b53707774bbed3b19b70bb6325c81ff73af676fe88c1e350867832e7c455566`
and flows `741f4f3620788a1483f2b3a5cde43513b7aff369a9040bcfce740dc782759feb`.
Candidate rules, exact simulator, flow engine and unrelated Basis/EOD code are
unchanged from the task baseline. Restart on `feature/general-field-candidates`,
HEAD `37d46ef056c950cb2c9c9054aea8ea93c5ceea65`; changes remain uncommitted,
with no push. No Excel recalculation/COM/macros or Shooju writes occurred.

## Production chart and month-end labels (22 October 2026)

The existing Production outlook chart now shows actual daily production in navy,
a solid blue expanding MTD average, the original workbook monthly forecast in
dotted blue, and a separate solid red required remaining-day average. The MTD
series uses the same canonical validated observations and `sum / valid day count`
as the MTD KPI, starting at month start and ending at the active cutoff. Missing
days remain gaps, incomplete/non-numeric observations are not zero, and duplicate
confirmed days are rejected. Source/month/date changes recalculate the series;
there is no separate chart cache or source read.

The red accounting benchmark is `(calendar days × original workbook target −
confirmed MTD volume) / remaining days`. It starts the day after the cutoff,
finishes on the last calendar day, and never joins the observed series. Its
tooltip explains convergence to the original monthly target. Maintenance and field
simulations cannot move this target; it is not an expected operating trajectory.
It disappears at month-end and is unavailable with incomplete actual coverage.

The compact chart summary shows **Current MTD average**, **Required remaining-day
average** and **Illustrative month-end average**. The latter replaces “Conditional
month end”, retaining the existing confirmed-volume/selected-remaining-assumption
calculation. The default caption is “MTD operating pace continued, adjusted for
selected future production losses.” An explicit operating-rate override gets a
corresponding caption; selected net remaining assumptions are available in the
metric help and on Maintenance. Unavailable capacity is not automatically gas loss,
embedded maintenance is not deducted again, and no independent central forecast
is claimed. Field simulations change the workbook comparison separately.

For the immutable 19 October reference, MTD is **331.285789 mcm/d**, the original
workbook target is **326.634237 mcm/d**, and the required remaining average is
**319.269280 mcm/d** over 12 days. An explicitly selected 1.44 mcm/d incremental
remaining loss yields **330.728370 mcm/d**, displayed as **330.73**. Earlier October
cutoffs and synthetic January, July, December and leap-February cases cover date,
missing/duplicate data, final-day, maintenance and simulated-target invariants.

PNG previews saved under `retired artifact mtd-chart-visual/production-chart-{660,750}.png`
were visually inspected. They render the actual Plotly trace data/styles through
Matplotlib; they are **not browser screenshots**. Browser capture was blocked by
the sandbox GPU process, and its escalation request was interrupted. No browser
security settings were weakened. The source, snapshot, index and regression checks
are recorded in `outputs/norway_review/mtd-chart_20261020/mtd-chart-verification.json`.
Validation passed: **31 focused chart/presentation tests and 25 integration tests**,
including real October cutoffs, synthetic calendar/data-quality cases, maintenance
and field-scenario independence, four-page navigation and reset to workbook dates.
The separate benchmark guard verifies all **51 flows rows**. Source workbooks,
snapshots, forecasting/maintenance/candidate engines, launcher and Git staging are
unchanged by this presentation task. Changes remain uncommitted and unpushed on
`feature/general-field-candidates`, base HEAD `37d46ef`.

## Maintenance loading correction (22 October 2026)

The active review now loads missing maintenance evidence once per
**registration/reporting month/as-of** context when opened or deliberately changed.
`norway/maintenance_loading.py` retrieves only maintenance: the known daily/monthly
schedule, publication-filtered events and historical samples with the exact
remaining-day horizon. It then recalculates the entire review offline, including
the production bridge, candidates and alternative recommended changes. Source captures and
run provenance remain immutable. Workbook registration and source adoption are
still explicit; this loader never ingests a workbook or refreshes prices.

Previously, an uncached date left the future outlook unresolved until the analyst
found **Update external data** in Settings. This was a loading-policy gap, in
addition to the cached-replay/date-state defects described below. The dashboard
now displays a loading indicator. An attempted context, including a failed one,
is remembered for the session, so page navigation, scenario edits, failures and
ordinary reruns cannot produce a request loop. Missing coverage is clearly marked
at the top of every page with **Retry maintenance forecast**. The full external
refresh remains in Settings. Successful timeless historical captures are reused;
there is no periodic background refresh and no claim that saved evidence is live.

A missing elapsed source point no longer suppresses a complete future schedule:
the remaining-period mean requires every **future** day; the full-month mean
separately requires every day. Missing future days remain unavailable rather than
zero. Maintenance's assumed production-effect metric also says **Unresolved**
when no supported loss assumption exists.

An intentional read-only source check on 22 October returned all 31 daily schedule
points, including all nine future days. The known remaining schedule averages
**28.10 mcm/d unavailable capacity**, not lost gas. All 16 seasonal source samples
loaded with no missing months. Rolling validation selected the median of five
same-month samples: **1.071111 mcm/d** additional unplanned capacity exposure over
the nine remaining days. The provisional 50% effective-loss assumption gives
**0.535556 mcm/d** remaining gas-loss rate, or **−0.155484 mcm/d** full-month effect.
The pre-field residual is **+3.594040 mcm/d**. These are distinct quantities;
scheduled unavailable capacity is not automatically deducted as production loss.
No source workbook, Shooju series, saved scenario or active registration was
changed by this check.

Real-source **headless** checks passed for all four pages in disposable state,
including the future schedule/allowance chart and matching page metrics. The
59-case final maintenance/workflow/dashboard/read-only/benchmark suite passed,
including five new loading cases. The earlier broader validation plus these new
cases covers 166 distinct tests across runs; no single 166-case run is claimed.
The final guard separately checks all 51 flows rows, source hashes, immutable
history and the unchanged Git index. Browser visual inspection remains unavailable.
Evidence is retained in `outputs/norway_review/maintenance-source-research_20261023/maintenance-live-check.json`,
`outputs/norway_review/maintenance-source-research_20261023/maintenance-pages.json` and `retired artifact maintenance-final-tests.log`.
The first uncached historical capture took 372 seconds; subsequent calculations
reuse those exact captures. Failed retrieval never becomes a zero-risk forecast.

## Weekly workflow and broader options (22 October 2026)

This section describes the current workflow; the dated audit below preserves earlier
checkpoints. The four pages remain **Production | Maintenance | Flows | Reviews**.
Start with **Settings → Register new workbook snapshot** after refreshing Excel
manually. The default paths are now repository-relative:

- `excel_files/Norwegian production model.xlsx`
- `excel_files/Norwegian flows model.xlsx`

Alternative paths and previous immutable registrations remain available in Settings.
Changed originals produce a warning; navigation never adopts their contents. Only
explicit registration copies bytes to a content-hashed snapshot. The launcher,
formula-preserving simulator, flow rebalancer and existing scenario history remain
intact. There are no Excel saves, recalculations, COM/macro calls or Shooju writes.
CLI `ingest` uses the same default paths; `--month`/`--as-of` are optional overrides.

### Automatic dates and observation validation

`norway/reporting.py` validates the saved **values**, labels and dated forecast rows
at `Production mcm_d!E18`, `Forecasts!B3` and `Cover!A1`. These agree on October 2026
in the inspected new files. The cached formulas happen to use `TODAY()`; Python
never executes them or derives the reporting period from today's date/filenames.
Conflicting or incompatible metadata stops a combined review with a clear error.

The data cutoff is the last consecutive complete daily Tracking observation from
month start. Every destination requires numeric raw inputs, reconciled destination
groups and a reconciled raw total. Missing tail observations are excluded; a gap
prevents later observations from extending the complete cutoff. The resulting MTD
rate is cross-checked against the production MTD cache when available. This verifies
completeness of cached destination observations, not independent 24-hour source
publication/finality. The inspected new files reconcile through **22 October 2026**
(MTD **330.128636 mcm/d**). Their `asof` tabs contain archived forecast series, not
the current actual-observation cutoff.

Registration/selection initialises all four pages to these workbook dates. Settings
allows explicit overrides and **Reset to workbook dates**. Overrides must match an
available reporting row, be within the reporting month and not exceed the complete
actual cutoff. The header identifies overrides. Reporting period, observation
cutoff, source registration/vintage and review-generation timestamp are separate
export fields. Selecting an earlier cutoff removes later observations; it does
**not** reconstruct an older production-forecast workbook vintage.

### As-of defect, source replay and state isolation

Two defects caused inconsistent date changes. `change_period` requested an offline
review, but `review.analyse` gated maintenance source/history processing entirely on
`live=True`: it discarded even available cached evidence. Separately, field/flow
drafts and their widgets were scoped by source/month while maintenance controls were
dated, allowing a field simulation to survive into a different review date.

The orchestrator now always evaluates maintenance dependencies under an explicit
source-access policy. Offline calculation can replay only saved source identities
for the requested cutoff; it cannot invoke a loader, obtain a connection, write a
source cache or substitute another review date. Expired saved evidence is explicitly
labelled **frozen replay**, not fresh operational data. Online TTL/error behaviour
remains unchanged for **Update external data**. Operational event-cache identities
use a stable requested review day; the actual within-day query cutoff is retained
in the response. Historical queries retain their precise origin/outcome timestamps.

Maintenance schedules, publication-filtered events, historical comparisons with the
actual remaining-day horizon, estimator selection and monthly loss weighting are
recomputed on every new date review. Missing identities trigger the bounded
maintenance loader described above; retry is explicit after failure. Missing history is never replaced
with October's estimate or cached error zeros. Same-month samples and seasonal
fallbacks retain sample sizes, ranges and rolling-origin cutoffs. Unclassified net
capacity revisions remain distinct from newly announced unplanned event exposure.
The hierarchy of verified headroom, supported historical response and provisional
**50% heuristic effective loss** remains unchanged. That share cannot create an
unplanned forecast when the classified capacity estimate is missing.

No derived maintenance estimate is cached across review dates. Candidate presentation
caching uses immutable run ID, registration, month, as-of, residual and rule version;
source/operating-evidence changes require a new run. Method/scope/loss controls feed
the shared reconciliation immediately. Identical scenario simulations within one
candidate calculation are reused only inside that immutable calculation. All
backend rules remain independent of Streamlit.

Returning to an already calculated date may reuse its exact immutable calculation
run. Reuse requires the same registration, reporting month, selected cutoff,
workflow/code fingerprint and source-capture inventory (relative capture names,
sizes and modification times). New/edited source captures, changed methods/code or
another cutoff invalidate reuse. Derived analysis exports are excluded, so an
exported analyst scenario cannot replace the standard calculation. This also fixes
an AppTest timeout on Reset to workbook dates, which previously repeated the
expensive complete-field calculation despite unchanged frozen inputs.

All draft state, including field and flow controls, is now isolated by
**registration/month/as-of**. Returning to a date restores its own local draft;
changing dates does not transfer another date's assumptions. Saved drafts include
snapshot hashes and selected/observed dates. Reviews offers an explicit **Open saved
review and scenario** action, recalculating the original context and manual changes;
incompatible maintenance reuse remains rejected. Old runs and proposals are not
rewritten. A compatible initial run is reused only for the detected context and
current code fingerprint.

### Discovery, ranges and optional recommended changes

**field-rules-3** adds `norway/candidate_options.py`. It evaluates the entire
formula-discovered universe, retaining all diagnostics and exclusions. The inspected
October regression has **131 field components and nine safe independent controls**:
eight highlighted additive field inputs and one verified maintenance-offset input.
Other highlighted inputs (percentage expressions, formulas without an explicit
manual constant, dependent net calculations and blanks) were inspected; their colour
does not justify treating them as additional safe independent controls.

Profile/maintenance/observed-range corrections retain priority over balancing.
Discovery no longer discards a balancing alternative because a presumed recommendation of
corrections has already used some residual. One preferred action per physical field
is shown; competing diagnostics remain in its backend audit. Evidence type and
supported/conditional/contradicted feasibility are independent classifications.
Unknown headroom qualifies a concern; verified binding bounds limit its range.

For balancing, a stable recent observed median still supplies the primary anchor.
Its full range is bounded by a **25% continuity convention** and positive model-scale
headroom where applicable. If that median opposes the required direction, a modest
alternative may use the **recent six-normal-observation interquartile range
intersected with the existing trend/seasonal screening band**. No historical maximum
is used as guaranteed deliverability. The suggested point is conservative (normally
a half step); the broader endpoint is separately retained. These are conditional
screening conventions, not verified technical operating limits. Strong transitions,
stale/insufficient observations and unsupported manual controls remain unsuitable.

Ranges retain minimum/maximum field and manual-input changes, endpoint and half-step
aggregate effects, evidence and rule IDs. Verified limits and shared response
coefficients bound them. Independently known daily field actuals, where supplied,
also constrain the monthly envelope using remaining-day rate limits; otherwise no
verified remaining-day field rate is claimed. Routine workbook monthly model outputs
never become field actuals. All table reasons are deterministic numeric templates.

Three ranked comparisons are generated where evidence permits:

- **Evidence-led:** identified corrections at conservative suggested magnitudes.
- **Balanced:** those corrections plus smaller independent balancing alternatives.
- **Broad-coverage:** wider evidence endpoints as a feasibility comparison.

Unique controls prevent double-counting. Verified shared headroom is allocated
conservatively, including partial remaining headroom; every joint combination is
recalculated with the unchanged validated aggregate simulator. Interaction effects
are exported. The first two illustrative recommended changes retain the existing partial
residual exposure convention (75% maximum); discovery ranges and broad coverage are
not capped at that budget. Broad coverage has **no residual target**, can exceed a
small discrepancy, and is never automatically selected. No change remains default;
the analyst can edit inputs or construct another combination.

Production retains the five-column white table, shows up to six initial rows and
offers **More adjustment options** for wider endpoints. Its compact coverage summary
separates supported coverage from conditional opportunities and reports shortfall.
Selecting a recommendation immediately updates the **local hypothetical simulation**, field
chart, manual-input table and bridge; it does not approve or implement a forecast.
Custom edits use the existing Apply to simulation/Save draft workflow. Additional
range is a jointly simulated comparison with the broad recommendation, not a promise that
arbitrary custom edits can be extended without another capacity review.

### October evidence and limitations

The immutable 19 October reference has raw discrepancy **+4.651552**, heuristic
maintenance monthly effect **−0.556277**, and pre-field residual **+4.095275 mcm/d**.
The reference's required remaining rate is **319.269280 mcm/d**. Its five proposals
are all **conditional**, not approved executable deliverability:

| Field | Suggested change | Directional endpoint | Mechanical evidence |
| --- | ---: | ---: | --- |
| Halten Øst | +1.743339 | +1.743339 | October forecast 23% below maintenance/seasonality-adjusted adjacent months; shared-facility headroom requires review. |
| Ormen Lange | +0.385733 | +0.385733 | Effective model deduction exceeds its source-linked assumption; physical comparability remains conditional. |
| Duva | +0.423212 | +0.538394 | Recent observed median, model scale and conservative continuity envelope. |
| Fram | +0.063641 | +0.127282 | Recent observed IQR and trend/seasonal screening support a modest conditional alternative. |
| Vega | +0.038205 | +0.076410 | Same reusable IQR/range test; no invented operating catalyst. |

| Saved-input comparison | Evidence-led | Balanced | Broad coverage | Remaining gap after broad |
| --- | ---: | ---: | ---: | ---: |
| 19 October immutable reference | +2.129073 | +2.654130 | +2.871159 | +1.224116 |
| 22 October new default files, missing maintenance history | +1.743339 | +2.268397 | +2.485425 | +1.264099 |
| 22 October after read-only maintenance capture | +1.743339 | +2.268397 | +2.485425 | +1.108615 |

Supported-only adjustment coverage is **0.00** in these cases; all displayed capacity
is conditional. The second row has four candidates: the current Ormen Lange
source/model difference no longer triggers. Its raw provisional discrepancy is
**+3.749524**; at that pre-loading checkpoint its maintenance forecast was unresolved,
**not zero expected risk**. The final row shows the resolved source capture and
−0.155484 monthly maintenance allowance. Its four conditional candidates and three
recommended changes remain available; additional supported field capacity has not been invented.
Validation registrations of the new originals used disposable state. The review
store also contains an existing registration of both new default files at
**22 October 09:03 UTC** (`8d43919ef95e…`), newer than the early baseline's mixed
pair (`3ea0703ef089…`, 08:57 UTC). That newer registration is preserved; no source
selection is restored or silently replaced by the regression reference. The final
bundle uses the current registered pair and its detected 22 October cutoff, while
the fixed 19 October source remains a separately labelled comparison.
Additional options cannot credibly
close either gap using the current safe controls/evidence. Missing field-meter
actuals, verified headroom and source publication histories limit stronger claims.

The 15 October observation comparison reconstructs MTD **330.217333**, 16 remaining
days and required rate **323.275085** from the immutable reference, but has no saved
maintenance catalogue/history for that cutoff. Its workbook registration postdates
the review, so automatic historical-vintage proposals are withheld (all 131 fields
still screened). This is an explicit coverage limitation, not a genuine historical
forecast replay. By contrast, 19 October replays 16 historical source samples and
selects five same-month samples for **2.8741 mcm/d** new-unplanned capacity exposure.
Paired historical workbook forecast vintages remain insufficient for a claim that
the new candidate ranking improves out-of-sample forecast accuracy.

Synthetic integration fixtures exercise January, July, October and December with
multiple cutoffs, publication-filtered known events, different remaining horizons,
recomputed historical estimates, 50% loss weighting, candidate recommended changes, residuals,
exports and return-to-date reproducibility. They are explicitly **synthetic**, not
invented historical observations. Existing physical-headroom, seasonal/ramp,
negative-residual, nonlinear interaction, unsafe-input, read-only and 51-row flows
regressions remain required. Browser surfaces were unavailable; four-page validation
uses Streamlit AppTest and is not a visual inspection.

The new source hashes, checked before and after implementation, are:

- Production: `5b53707774bbed3b19b70bb6325c81ff73af676fe88c1e350867832e7c455566`
- Flows: `741f4f3620788a1483f2b3a5cde43513b7aff369a9040bcfce740dc782759feb`

The previous `_COPY` originals and all existing immutable snapshot hashes are
checked independently. Restart point: branch `feature/general-field-candidates`,
base HEAD `37d46ef056c950cb2c9c9054aea8ea93c5ceea65`; task changes remain uncommitted
and unpushed. Existing staged changes and Basis/EOD code are preserved. Detailed
verification is in `outputs/norway_review/workflow-evaluation_20261022/workflow-verification.json`; the current compact handoff
is recorded in `outputs/norway_review/workflow-evaluation_20261022/workflow-bundle.json`.

Validation: the 159-case regression run passed 158 cases and exposed the date-reset
AppTest timeout described above. After fixing exact-context reuse, the final **14-case
targeted suite passed**, including that complete four-page test and two additional
reuse/error cases: **161 distinct tests validated across the runs**. The focused
36-case candidate suite also passed. All 51 flows rows and source/history/index
guards are checked separately by the final verification script. No unresolved test
failure is being carried forward; this is not a claim that a single 161-case run
was performed.

## Prior field-selection audit (21 October 2026; historical checkpoint)

At this checkpoint `norway/candidate_rules.py` and `norway/candidates.py` implemented **field-rules-2**.
Selection is pure local calculation: no LLM, API request, workbook recalculation,
macro, Excel COM or Shooju submission. The four pages, maintenance methodology,
flow engine, white candidate table and analyst-controlled simulation are retained.

The feasibility refinement separates **Stage A: identify forecast concerns** from
**Stage B: assess operating feasibility and size**. The previous implementation
excluded every upward field proposal with any matching event (`Known operating
restriction; upward field headroom unverified`) and excluded balancing proposals
when events or coverage warnings existed. Those blanket vetoes did not establish
binding production constraints and have been removed for every field.

Stage B retains three outcomes in backend/export evidence: **Adjustment supported**
(no known material obstacle), **Conditional candidate** (impact/headroom or operating
coverage unresolved), and **Adjustment contradicted** (a verified constraint prevents
the proposed direction). These are review classifications, never forecast approval.
Strong concerns remain in the five-column table even when contradicted; in that
case the constrained change is zero and no input-changing recommendation is offered
in the scenario selector. Conditional candidates remain available for simulation.
Only the reason text qualifies the table; there is no permanent status column.

Verified field limits can bound a proposal. Shared-facility bounds require an
explicit `shared_facility_capacity` assessment with evidence, `verified=true`,
matching `month`, `unit=mcm/d`, `rate_basis=monthly_average`, effective capacity
**after** restrictions, expected throughput including baseline field production,
and a verified `field_response_mcm_d_per_mcm_d`. Known publication/availability
cutoffs are respected. Permitted field increase is
`max(0, effective_capacity - expected_throughput) / field_response`.
Unknown impact, incompatible periods/units, an unverified response, or an unavailable
assessment remains conditional and supplies no binding ceiling. Announced unavailable
capacity is never substituted for capacity headroom or lost production. Joint
correction/combination checks prevent multiple fields spending the same verified
headroom twice. Original evidence endpoints, bounded ranges and assessment inputs
are retained independently of the forecast diagnostic.

For the saved 19 October catalogue, the Kårstø restriction is a shared-infrastructure
match for Halten Øst via Åsgard B. It reports unavailable capacity, not verified
effective capacity, expected plant throughput, field curtailment or lost production.
Neither the field's row-12 scale nor the route-flow forecasts establish that missing
headroom. The October profile concern therefore remains **conditional**, not
contradicted: existing **6.0030**, adjacent alternative **7.7464**, proposed field and
aggregate change **+1.7433 mcm/d**, manual component **+4 → +5.7433391095** at the
date-discovered `Production mcm_d!GK465` reference. The lower adjacent-profile
alternative remains approximately **7.6943**, or **+1.6913 mcm/d**. The reason now
states that October is 23% below the adjusted adjacent months and that the upward
adjustment requires shared-facility capacity review. Historical maintenance
contamination of the generic profile remains unverified. No field-name exemption
or preferred-field list was introduced.

Constraint-filter refinement validation: **99 regression tests passed**, including
the existing four-page Streamlit interaction test, candidate/forecast/maintenance
checks and workbook/flows benchmarks. **30 final rule tests passed** after retaining
diagnostic ranking independently of constrained magnitudes. Coverage includes
unknown overlap, incomplete data, non-binding capacity, positive and zero verified
headroom, unit/period/response incompatibility, other fields/months and joint shared
headroom. The actual saved Kårstø overlap regression verifies the five-column
Halten row, +1.7433 scenario and exact manual input. Source workbooks, snapshots,
staging, Git HEAD, maintenance engine, scenario simulator and flow engine are checked
against this refinement's baseline in `outputs/norway_review/field-selection_20261026/constraint-filter-verification.json`.

### Audit of the preceding implementation

The original engine was already **dynamic**, not a named-field shortlist. It
walked production aggregate formulas, verified highlighted additive manual inputs,
traced depletion-profile lookups, reproduced maintenance deductions and sized
balancing hypotheses halfway to a recent three-observation median. Halten Øst,
Ormen Lange and Duva were consequences of these rules, not name checks. Their
magnitudes were calculated, not stored constants.

Existing named physical routing evidence for Halten Øst (Åsgard/Kårstø) and Duva
(Gjøa/FLAGS) is preserved in `maintenance.py`, with its cited source URLs and
publication dates. These are shared-infrastructure constraints, not preferred-field
recommendations. Ormen Lange uses the general source/formula maintenance mapping.

Its limitations were fixed generic reason sentences, dip-only checks on one
depletion formula structure, upward-only maintenance comparisons, incomplete
residual-direction filtering (profile corrections could survive an opposing gap),
and no consistent export of ranges or unselected-field diagnostic dispositions.
Profile alternatives could be repeated for a field. Raw monthly observations had
an incomplete per-point cutoff check. Forecast-source publication timing was not
available for honest historical accuracy evaluation.

### Universe and eligibility

Dates resolve through the existing unique date-to-row lookup. The registry follows
`HG` and `HN` aggregate references into their field components, including components
excluded from Gassco. Existing validated aggregate boundary columns are workbook
schema, not preferred fields. Field names/metadata are read from row 23, operating
assumptions from rows 6–12, and current/adjacent dates, formulas and caches from the
selected reporting row. NPD field headers and dated raw rows are discovered from
the parsed sheet rather than a fixed column/row limit.

An independently adjustable field must have a highlighted, explicit numeric
additive manual component and reconciled field and downstream arithmetic. Colour
alone is insufficient. A separately verified highlighted maintenance offset is
also supported. Formulas are changed only hypothetically by replacing that numeric
component; the formula structure is preserved. Unsupported inputs, unresolved or
coupled same-month field dependencies (including intermediate helpers), duplicate
shared maintenance drivers, zero aggregate effects and unreconciled baselines are
excluded from automatic proposals. Every field retains its exclusion and tests.
The workbook's duplicate EB subtraction is preserved as an accounting warning;
selection does not silently repair the model.

### Diagnostics and conditional ranges

| Rule | Test and evidence | Evidence endpoint |
| --- | --- | --- |
| `PROFILE_EXTREMUM` | Current local dip **or spike** at least 20% from adjacent-month interpolation after explicit maintenance differences. Skip pre-start/early ramp months, large adjacent transitions and monotone depletion. Two prior observed seasonal triples can explain a recurring calendar pattern. Preserve the original depletion lookup trace. | Maintenance-adjusted adjacent interpolation, adjusted for supported recurring seasonality. A reason to investigate, not proof of an error. |
| `OBSERVED_RANGE` | At least three recent source-reconciled observations; exclude exceptional lows below half the recent median. Median pairwise trend is projected to the review month, or use a same-calendar-month median with at least two observations. Range half-width is max(2 × MAD, 20% of anchor). Evidence older than six months is unsuitable. | Halfway toward the robust anchor. A correction requires verified publication availability; undated workbook actuals support conditional screening only. |
| `MAINTENANCE_COMPARISON` | Reproduced effective deduction minus the same-period source-linked workbook assumption, both positive monthly-average unavailable-capacity mcm/d. Check source mapping and manual offset. Both excess and insufficient deductions are tested. | Align the deduction with the source assumption. Capacity/calibration versus actual production-loss comparability remains conditional; this is not an independently verified operating error. |
| `OPERATING_FLEXIBILITY` | Recent operating observations, robust trend, model-scale headroom, known event/shared-facility restrictions and continuity. Missing operating coverage or an uncertain event impact makes the proposal conditional. | Halfway to the recent three-observation median, bounded by positive model-scale headroom where applicable and a 25% current-rate continuity convention. Strong ramps are excluded. |

Row 12 model scale is **not** a verified technical capacity. Verified operating
limits, when supplied with evidence, bound proposals; independently observed daily
field actuals also screen the implied remaining-day rate against these limits.
Unknown shared-facility headroom stays an explicit operational limitation. Current
workbooks do not provide a verified daily field-meter series or general technical
capacity catalogue. No operating explanation is invented.

For each action the backend retains current and proposed field rates, conditional
minimum/maximum changes and forecasts, manual-input bounds, proposed exact manual
component, endpoint and half-step aggregate effects, rule metrics and calculation.
The conditional range spans unchanged output to the evidence endpoint, after
supported constraints. It is a sensitivity range, not a deliverability confidence
interval. Aggregate effects are simulated, never assumed one-for-one. Nonlinear
maintenance floors and combined aggregate interactions are recalculated explicitly.

### Ranking, residual and reasons

Ranking priority 1 contains evidence-supported investigations: profile, maintenance and
publication-verified operating-range discrepancies, in that transparent order.
Ranking priority 2 contains conservative balancing alternatives. These priorities
are separate from diagnostic/feasibility stages A/B. Within a rule, sort by
absolute simulated aggregate effect of the original diagnostic endpoint, then field
label. Feasibility bounds do not reduce the priority of a strong concern. One preferred action per
physical field is shown; alternative diagnostics remain in the backend. Balancing
is withheld if the strongest independent corrections leave no compatible residual.

Only changes that improve the **maintenance-conditioned** residual are proposed.
Upward/downward refers to the actual aggregate response, which is separately
verified. Proposed magnitude starts at the evidence endpoint and is capped at
75% of the residual as a conservative exposure convention, not a residual target
or equal allocation. Exact zero reconciliation is never selected automatically.
No fixed acceptable residual is imposed. The 0.01 mcm/d minimum effect is numerical
and display precision, not an acceptable forecast-error threshold. Zero residual,
completed months, insufficient evidence or an unavailable directional outlook can
produce no proposals. Optional combinations require unique controls and an actual
joint downstream simulation; their interaction versus summed single effects is
exported. No change remains the analyst's default.

Reason text comes from rule-specific templates populated by the month, measured
percentage/difference/range and conditional status. Each reason retains its rule
ID, calculation and source metrics. No names, October row or October magnitudes
enter the rules. The default table keeps its five existing columns; **Inspect
field** provides the wider eligible universe. Scores, rule IDs and formulas stay
out of the main interface.

Monthly changes are not remaining-day deliverability claims. A field remainder is
calculated only from explicitly independent, available daily field observations
covering every day through the review date. Otherwise it is unavailable and the
monthly proposal remains conditional. The aggregate remainder is separately
labelled as an accounting equivalent. Cached model output never becomes actuals.

### Generalisation and historical evaluation

The same inputs/configuration yield the same scenarios and ordering. All fields
retain `candidate_diagnostics`; the compact ChatGPT bundle adds a considered-field
index with eligibility, triggered rules and proposal dispositions. Selected-field
metrics and ranges are retained; full diagnostics remain in the immutable run and
optional diagnostics export. A known snapshot registered after a review cutoff
cannot produce a historical-vintage proposal. Per-observation publication metadata,
when available, excludes not-yet-published values. Unknown publication timestamps
are disclosed; these caches cannot establish historical predictive skill.

Frozen-workbook rule exercises (synthetic aggregate residuals and day coverage,
**not historical replays**) evaluate 131 components in January, July, October and
December, with review days 2/15/27 and both residual signs. January and July have no
safe manual forecast inputs in this vintage's realised-source rows. October has
nine eligible field/maintenance inputs; December has six. In the earlier v1 exercise,
offline December produced no proposals partly because missing event coverage vetoed
balancing. Under v2, plausible historical flexibility remains available conditionally
when operating coverage is incomplete. The original v1 results below are retained
as an implementation checkpoint, not a statement of the current shortlist.

| Frozen snapshot exercise | Selected examples | Mechanical reason |
| --- | --- | --- |
| October, +5 mcm/d residual, 15 October | Halten Øst +1.7433; Ormen Lange +0.3857 | Forecast 23% below maintenance-adjusted adjacent months; model deduction exceeds comparable source-linked assumption by 0.39 mcm/d. |
| October, −5 mcm/d residual, 15 October | Njord −2.6557 | Forecast is 83% above adjacent months after seasonal and maintenance adjustments; upward October corrections are withheld. |
| December, ±5 mcm/d residual, 15 December | No proposals | Six eligible controls evaluated; no useful directional reason with the available offline evidence. October examples are not carried forward automatically. |

The October Duva regression uses the same flexibility rule with recorded monthly
field observations; an explicitly synthetic empty-event coverage fixture isolates
the rule without claiming a historical absence of restrictions. The refreshed
October handoff uses its existing saved event catalogue and retains physical
shared-processing caveats.
In that saved catalogue Halten's Kårstø restriction overlaps the remaining October
period. Under v2 the +1.7433 proposal is retained in the dashboard as conditional.
The generic rules also retain Ormen Lange (+0.3857) and Duva (+0.4232), with an
optional combined +2.5523 mcm/d scenario. This does not assert a binding restriction,
proved maintenance contamination, or verified current field deliverability.

Parameterised synthetic fixtures cover January/summer/autumn/year-end/leap-year,
early/mid/late reviews, both signs, scheduled deduction changes, remaining days,
actual versus forecast-only data, new/unsafe/coupled inputs, recurring seasonality,
depletion/ramp-up, capacity bounds, independent daily actuals, nonlinear sensitivity,
multiple changes and no-change outcomes. These test rule mechanics and false-flag
controls; they are not historical accuracy scores.

The available reference history has no paired timestamped pre-outcome field
forecast vintages and field publication vintages. Historical detection rates,
false-positive rates, weekly selection stability and improvements/worsening of
realised forecast accuracy therefore **cannot be estimated honestly**. No ranking
was fitted to October. Evidence is recorded in
`outputs/norway_review/field-selection_20261026/field-selection-evaluation.json`; genuine evaluation requires those missing
vintages rather than treating today's observed-source rows as old forecasts.

The mutable production original had already changed before this task (last write
21 October 09:40), while the active 19 October snapshot still has its original
hash. Fixed-value October tests now explicitly use that immutable reference and
disposable copied review state, rather than ingesting mutable originals into the
shared review store. Both registered snapshots and current original-file hashes
are checked separately; the source-vintage mismatch is retained as a warning.

Validation: the full Norway suite passed **136 tests**. The seasonal-history
extension was then checked with 38 focused profile/forecast tests and **22 final
candidate tests**, all passing. Existing four-page Streamlit interactions and all
**51 flows regression rows** passed. Desktop screenshot inspection was unavailable
because the computer/browser tool inventory exposed no connected surfaces; styling
and layout code were preserved. Final hash/index evidence and test summaries are in
`outputs/norway_review/field-selection_20261026/field-selection-verification.json`, with detailed logs alongside it.

Restart/provenance: `feature/general-field-candidates`, base HEAD
`37d46ef056c950cb2c9c9054aea8ea93c5ceea65`; no commit or push. Pre-existing staged
changes, Basis/EOD work, launcher, source adapters, immutable snapshots, maintenance
engine, saved scenarios and exact flow rebalancer are preserved. The refreshed
October ChatGPT handoff is in `outputs/norway_review/`; it remains bound to its
19 October input snapshot and saved source catalogue, with a visible original-file
version warning. Restart the launcher to load the implementation.

## Conditional outlook, units and uncertainty

Without independent future operating evidence, the default is an **observed MTD
continuation scenario**. The remaining baseline is the actual MTD average, including
outages already realised. It is not an approved central forecast or a normal operating
rate. The workbook monthly forecast is never silently used as a daily operating
baseline. Unknown additional production losses remain unknown, even when the
analyst's loss input is zero.

The bridge starts at `actual MTD - workbook forecast`. An explicit difference between
the remaining operating baseline and MTD contributes `(remaining rate - MTD) ×
remaining days / month days`. Each incremental loss contributes negative lost volume
divided by month days. No automatic -1.80 mcm/d workbook-continuation contribution
is included. The expected monthly average is calculated independently of workbook
adjustments. The final residual is `expected monthly average - simulated workbook
forecast`; a field adjustment never changes both sides of that equation implicitly.

Native operating-rate and production-loss inputs provide the normal interface.
Detailed profile/loss-unit inputs remain available in the backend and CLI:

- A constant net remaining rate, or `remaining_daily_net_production_mcm_d` with
  every remaining date, or a gross normal rate with explicit embedded daily losses.
- Production constraints with evidence; an infrastructure capacity figure alone
  does not qualify as a production cap.
- Incremental planned, unplanned or operational losses, each with a unique physical
  overlap group, physical-impact evidence and `included_in_net_baseline: false`.
- Exactly one loss unit per record: `daily_production_loss_mcm_d`,
  `total_lost_volume_mcm`, or `full_month_average_loss_mcm_d`.
  A monthly equivalent becomes volume by multiplying by calendar days, **not**
  remaining days. Without explicit daily timing, the volume is spread uniformly over
  the remaining dates and that scenario assumption is recorded.
- Optional explicit occurrence probabilities and final net remaining-mean scenario
  bounds. These bounds are analyst assumptions, not calibrated confidence intervals
  or pointwise daily uncertainty bands.

With 19 October days observed and 12 remaining, 5 mcm/d additional production loss
means 60 mcm, or **1.935484 mcm/d** on the monthly average. A 2 mcm/d loss means
24 mcm, or **0.774194 mcm/d**. Positive loss quantities reduce production; an upward
forecast revision has a positive sign. Unknown outage risk is not assumed to be zero.

## Practical production-risk screening

The automatic hierarchy is verified asset headroom, validated historical production
response, then a configured heuristic. Configuration is centralised in
`norway/policy.py: MAINTENANCE_IMPACT`. The provisional fallback is **50% effective
loss share**: a working assumption, **not empirically calibrated or an approved EA
forecast**. Stronger verified evidence replaces the heuristic, including a headroom
estimate of zero when known capacity absorbs the additional exposure.

Automatic headroom evidence must identify the asset, comparable effective capacity
and throughput, relevant review month/as-of, source provenance and reconciled
baseline/shared-facility overlap. A historical response must additionally be
validated/backtested against the new-unplanned-envelope target. Future or incomplete
evidence is not promoted to a verified estimate. Current October sources do not
satisfy either stronger branch, so the configured heuristic applies. Missing
capacity history is explicit: the share remains recorded but is not applied to an
invented exposure; a direct analyst loss override is available. At month-end no
future allowance is applied. Explicit unplanned losses already in operating inputs
prevent a second generic allowance.

The selected standard is initialised once within each source/month/as-of scope.
Navigation and reruns preserve analyst overrides. **Adjust assumption** on Production
opens Maintenance's controls; **Reset to standard** reselects the current standard
without changing field simulations or the independent operating baseline. Drafts
and exports retain the standard's configuration/provenance, active controls,
selection mode, analyst differences and original operating inputs. Reopening an
export does not deduct its already-calculated allowance a second time.

Use one effective asset or shared bottleneck with comparable units and scope:

`Available capacity = max(0, effective capacity - known unavailable capacity)`

`Potential loss = max(0, normal throughput - available capacity)`

The additional unplanned loss is potential loss **after** the new exposure minus
potential loss from the already-known restriction. With capacity 100, throughput
75 and known unavailability 20 mcm/d, available capacity is 80 and the existing
restriction does not bind. An extra 10 reduces capacity to 70 and adds **5 mcm/d**
loss. Already-binding restrictions are not deducted again.

Headroom inputs separately describe restrictions already reflected in the MTD
operating baseline and known restrictions during the remaining period. Their
difference yields incremental scheduled loss or a positive recovery. Headroom
replaces the separate scheduled-loss input, preventing the same schedule being
applied twice. The analyst specifies the share of the aggregate new-event envelope
assigned to this asset. Do not add overlapping field and processing constraints;
use the effective bottleneck and include routing alternatives in its definition.

Where the selected historical sample retains daily new-event envelopes, screen
each observed day before averaging, then apply the selected mean/median across
historical samples. This captures intermittent binding outages that a harmless
remaining-period mean could conceal. Lower/higher cases use the observed 10th/90th
percentiles of screened loss samples. The transfer of historical envelopes to the
chosen asset remains an analyst assumption, not an empirical causal calibration.
With incomplete daily envelopes, use a clearly labelled remaining-mean screen;
its timing limitation remains visible. No future event dates are invented.

Current saved sources contain event unavailable capacity and modelled field
deductions, but do not pair current effective technical capacity with comparable
asset throughput. The headroom form therefore requires analyst-provided capacity,
throughput, baseline/future restrictions, allocation share and their source or
operating basis. No workbook forecast or depletion scale is promoted to observed
asset throughput. Throughput/known restrictions above capacity are rejected; combined
exposure is capped at zero available capacity and flagged for overlap review.

When headroom inputs are unavailable, choose an editable **Effective loss share**
of the forecast envelope, or **Direct production loss**. Direct loss works without
comparable capacity history. All methods accept useful approximate judgement without
claiming empirical verification. **No loss selected** means unresolved risk, not no
loss expected. Lower/central/higher cases are conditional alternatives, not approved
conversion factors or calibrated confidence bounds.

The central expected outage loss and extra downside stance remain separate.
A higher case **replaces** central exposure; only `higher loss - central loss` is
the additional **Outage downside allowance**. Never deduct the mean and then the
whole higher case. The separate **Other operating loss** input is for a different
incremental operating cause, not a second buffer for the same maintenance. An analyst
may leave a positive residual; no fixed acceptable gap or zero-gap optimiser exists.

The current provisional **50%** heuristic applied to the October distribution gives
the central standard below; lower/higher cases are optional analyst overrides:

| Case | Unplanned gas loss, remaining mcm/d | Monthly gas-loss effect, mcm/d | Residual before fields, mcm/d |
| --- | ---: | ---: | ---: |
| Lower | 0.41 | -0.16 | +4.49 |
| Central | 1.44 | -0.56 | +4.10 |
| Higher | 2.98 | -1.15 | +3.50 |

The higher effect comprises the central 0.56 plus a 0.60 monthly downside increment,
once. These are not approved October losses. The default central allowance is
**1.43705 mcm/d remaining / 0.556277 mcm/d monthly**, giving **330.729512 mcm/d**
conditional month-end production and **+4.095275 mcm/d** before field changes.
The original observed discrepancy remains +4.651552 and the required remaining
benchmark remains 319.269280. Disabling loss assumptions restores the unadjusted
MTD-continuation result. A directly assumed 5 mcm/d remaining loss still
means 1.935484 monthly impact and +2.716068 before field changes.

## Historical maintenance forecast

The estimator uses **16 September–November observations**, 2021–2025
plus completed September 2026. Each has exactly 12 remaining calendar days: the
review is the 19th in 31-day months and the 18th in 30-day months. Origin snapshots
are frozen at review end-of-day; outcomes are frozen seven days after month-end.
An outcome can enter training only after it was available. The workbook's
`maintenance_asof`, `Y+1 maintenance_additions` and `seasonal maintenance` remain
source/model evidence; cached IFERROR-to-zero values are not historical observations.

Classified Shooju event history **can isolate genuinely new unplanned families**.
The archive check finds no metadata-only record for the Norne event before its
26 October 2025 disclosure, finds it in the outcome vintage, and observes revision
and publication metadata changes for existing events between snapshots. Every
sample also validates disclosure dates, capacity type, units, complete interval
coverage and event-family membership across all capacity types and dates. Unrelated
metadata defects are recorded; any ambiguity involving a potentially new unplanned
family makes that sample's classified target unavailable, never zero.

A parser correction recovers valid hourly events anchored at minutes such as
08:14 or 08:30. Each one-hour rate interval is split across Oslo midnight and
divided by the actual 23/24/25-hour day length. Duplicate timestamps and genuine
sampling gaps remain invalid. The final point represents one interval, consistent
with the existing hourly adapter; this timing convention is retained in provenance.

Numeric revision ordering and letter-suffix family identities prevent extensions
or revised records from becoming new outages. Elapsed/inactive historical records
are retained; dismissed restrictions are excluded from capacity exposure. New
unplanned families are separate from planned changes, existing unplanned revisions,
cancellations and unknown classifications. Known same-asset future restrictions
are netted before new-event exposure is calculated.

The primary unplanned target is a **daily asset-capacity envelope**: take each
asset's maximum new restriction and then the maximum across assets, rather than
adding potentially overlapping field and processing restrictions. Its remaining
mean describes reported new-event risk; it is **not an exact system-capacity sum**.
A sum of asset maxima is retained only as an upper aggregation sensitivity, not
as additional production. Unknown physical routing prevents stronger attribution.

Four estimators are compared: same-month/seasonal mean and median. Rolling-origin
validation uses seven common holdouts, with at least three earlier completed
observations per training pool. No leave-one-out split trains on later years.
Unplanned expected exposure is selected by RMSE; signed net revisions by MAE.
The production discrepancy does not enter estimation or method selection.

For October, the selected unplanned estimator is **same month mean**:

- **2.874100 mcm/d remaining-day capacity envelope**, or
  **1.112555 mcm/d full-month equivalent**; 5 Octobers.
- New families occur in 100% of fitted Octobers, averaging
  3.0 families and 5.0 exposed calendar days.
- Observed remaining-mean range **0.803333 to
  6.610083 mcm/d**. Empirical 10–90% bounds are
  0.815333 to 5.959717.
- The cross-asset sum sensitivity is **3.174933 mcm/d remaining**. It is not added
  to the primary envelope or aggregate net-revision forecast.

| Target and estimator | Rolling MAE | Rolling RMSE | Bias | Reference-range coverage |
| --- | ---: | ---: | ---: | ---: |
| Unplanned envelope: month mean | 3.562325 | 4.339386 | -1.437528 | 3/7 |
| Unplanned envelope: month median | 3.690217 | 4.513220 | -2.397902 | 3/7 |
| Unplanned envelope: seasonal mean | 3.540169 | 4.481528 | -1.383348 | 4/7 |
| Unplanned envelope: seasonal median | 3.430435 | 4.542318 | -1.912941 | 4/7 |
| Net revisions: month mean | 3.784239 | 4.922317 | +1.488779 | 4/7 |
| Net revisions: month median | 5.133851 | 5.434033 | -1.574958 | 4/7 |

Errors are mcm/d over the remaining horizon. Seasonal median has lower unplanned
MAE, but month mean has lower RMSE, the declared expected-exposure objective.
Reference ranges are descriptive training quantiles, not calibrated confidence
intervals; their weak held-out coverage is explicit. Seven overlapping seasonal
holdouts and five fitted Octobers are a small sample, not independent large-sample
validation or a final untouched model-selection holdout.

Recent 2024–2025 unplanned envelopes average 3.061875 mcm/d versus 2.748917 in
2021–2023. Net-revision averages differ more (4.010917 versus 10.116667). Both
comparisons are exported. The same source/season/horizon are comparable, but field
configuration and reporting-regime stability are not proven. Broader seasonal
pooling did not improve the declared unplanned RMSE or net-revision MAE.

The selected aggregate net-revision comparison is **7.674367
mcm/d remaining**, or **2.970723 monthly equivalent**.
The earlier October median remains a reference: 5.441667 remaining / 2.106452
monthly equivalent. Neither aggregate figure is an unplanned-event forecast or
verified production loss. Planned/cancelled changes and unresolved physical overlap
prevent an exact additive partition between aggregate and event-level measures.
Known remaining unavailable capacity averages **25.133333 mcm/d**.

## Production-impact investigation

Ten historical probes (entry and exit for October 2021–2025) found metadata for
`gassco\Aggregated_Entry_Flow` and `gassco\Aggregated_Exit_Flow`, described as actual
intraday pipeline rates in mcm/d, but returned **zero points** at the declared
outcome vintages. Two current-vintage presence checks over 2021–2026 also returned
zero points. Workbook Tracking contains no aggregate daily observations for those
historical Octobers. Five archived Emden destination-energy series do have 31 daily
points each, but partial-route kWh/day cannot identify total Norwegian production.

No causal production-loss coefficient is fitted. Binding utilisation, gas-day
alignment, substitution/rerouting, facility dependencies, simultaneous outages and
recoveries remain necessary. The forecasted unavailable capacity stays separate
from **unknown independently estimated gas loss** and the **analyst-selected loss**.
The default zero applied loss is an explicit continuation scenario, not a zero-risk
estimate. Production and maintenance quantities are never added together.

## October 2026 regression evidence

The supplied immutable workbook pair gives:

| Quantity | mcm/d |
| --- | ---: |
| Workbook Gassco forecast | 326.634237 |
| Tracking actual MTD, 1–19 October | 331.285789 |
| Observed discrepancy, actual minus forecast | +4.651552 |
| Continuation remaining rate, observed MTD | 331.285789 |
| Continuation month-end average, no future change | 331.285789 |
| Continuation month-end discrepancy | +4.651552 |
| Required remaining rate to meet workbook forecast | 319.269280 |

The actual sum is 6,294.43 mcm. The default remaining volume is 3,975.429474 mcm.
There is no independently supported production uncertainty interval or quantified
incremental unplanned production-loss forecast. The required remaining rate is a
benchmark, not evidence that that rate will occur. Month-end has no remaining-rate
benchmark; incomplete daily observations suppress the volume reconciliation.

### Halten Øst

`Production mcm_d!GK465` uses `Satellite gas`, the March 2025 start date and age
month 20, selecting the stored constant `Depletion Profiles!G31`:
`0.3058047039327647 × 6.55 + 4 = 6.003020810759608 mcm/d`.
Adjacent factors G30/G32 are 0.5799089346472809/0.5640177585620051.
The profile's field-count cache is three, but their identities, contributing
observations, weights and outage treatment are not recorded. No formula, pivot-cache
or external-link lineage establishes the constant's construction in this supplied
file. **Exceptional 2025 downtime contaminating the profile remains a hypothesis.**
There is no demonstrated direct copy or verified indirect dependency on October 2025
Halten production. Do not change historical actuals, profile constants or formulas.

Source-reconciled field observations are October 2025 **0.7986774194 mcm/d** and
July 2026 **9.1263225806 mcm/d**. The current workbook's monthly field feed ends in
July; August onward are forecasts. Formula text alone is insufficient to classify
an observation: a dated raw source volume and a matching days-to-rate conversion
are required. Publication/retrieval timestamps remain unknown, so these caches
cannot establish a historical as-of backtest. The independently inspected
[NOD Halten field table](https://factpages.sodir.no/en/field/pageview/producing/42148955)
also ends at July 2026 and reports 0.024759 bcm for October 2025 and 0.282916 bcm for
July 2026 (reviewed 19 October 2026). Aggregate NOD preliminary releases have a
different boundary and must not extend field observations.

Two conditional counterfactuals retain the scale, +4 existing assumption and
neighbouring depletion shape while removing only the isolated generic-profile dip:

| Alternative | Field output | Manual additive input | Field/Gassco revision |
| --- | ---: | ---: | ---: |
| Lower adjacent factor | 7.694316319 | +5.691295508 | +1.691295508 |
| Interpolated adjacent factors | 7.746359920 | +5.743339110 | +1.743339110 |

All values are mcm/d. Both paths preserve the formula prefix and reproduce downstream
Gassco arithmetic; they are mutually exclusive scenarios. They do not assert an
independently verified normal October rate. The aggregate remaining-day rates implied
by these revised monthly totals are approximately 323.638460 and 323.772906 mcm/d.
No current field daily actual series is verified, so field remaining-day rates cannot
be calculated from these monthly revisions.

[Equinor's project statement](https://www.equinor.com/news/20250314-gas-to-europe-from-halten-east)
establishes Halten's Åsgard B → Kårstø dependency. The saved October event vintage
contained Åsgard unplanned restrictions through 31 October and Kårstø planned work
through 26 October. A subsequent read on 19 October retained Kårstø but no longer
returned that Åsgard event. Historical event-status metadata are not verified; this
does not prove that the restriction disappeared or never existed. Both vintages remain
in the local immutable evidence. These are relevant to feasibility; the generic
formula contains no explicit event deduction and embedded effects through calibration
are unverified. Quantifying a field production loss, netting overlapping restrictions
and selecting any correction magnitude still require analyst operating evidence.

Ormen Lange's alternative aligns a reproduced maintenance deduction with its source
assumption, a difference of approximately **0.39 mcm/d** for the same month and
units. The source is a model assumption, not metered production loss. Historical
calibration uplift and manual offsets may be justified; the
difference alone does not prove excess deduction. It is ranked below the isolated
profile anomaly, and is a conditional sensitivity, not an automatic correction.
Offsetting aggregate errors do not invalidate a field investigation.

Balancing assumptions form a separate, weaker tier. Screening uses three confirmed
monthly field observations, a verified manual sensitivity and no matched remaining
field/shared-facility event in the saved catalogue. Sizing moves halfway towards the
recent median, conservatively bounded by the workbook scale when appropriate. This
halfway convention is an analyst sensitivity, not an estimated expected outcome;
the model scale is not represented as independently verified physical capacity.
Only changes that improve the declared month-end residual enter a combination.
The current-month input is changed in Python only; later-period formula propagation
and facility headroom remain review gates. There is no fixed acceptable residual.

In the reference replay, Duva's balancing assumption changes **2.153576 → 2.576788
mcm/d** (**+0.423212**). The [NOD Duva description](https://factpages.sodir.no/en/field/PageView/OrderedBy/ByDateUpdatedMax/34833026)
establishes Gjøa processing and FLAGS export, and links gas deliverability to platform
capacity and oil-producer performance (description dated 20 February 2026; reviewed
20 October). Those are constraints, not a newly observed operating catalyst. Matching
Gjøa/FLAGS restrictions veto automatic balancing suggestions; absent matches do not
prove headroom. No new field observations were imported from that page.
Halten interpolation, Ormen Lange and Duva together change Gassco by **+2.552284
mcm/d**. Under MTD continuation with no future change, the residual is
**+2.099268 mcm/d**; with a separately assumed 5 mcm/d remaining-period loss, it is
**+0.163784 mcm/d**. These results are conditional, not targets.

## Dashboard, export and safety

Production is the review home: current position, side-by-side 360px production and
maintenance charts (55/45 desktop split) in matching stretch-height white panels,
discrepancy bridge, final residual and a white five-column field table. Its maintenance
panel has only scheduled/unplanned capacity, effective gas loss, a short method label
and **Adjust assumption**. Production has no permanent method, case, share or other
loss controls. Charts stack on narrow screens. Maintenance retains historical
context and validation; estimator/sample, operating-rate and production-loss controls
are grouped in its collapsed **Adjust forecast assumptions** section. These controls
update the shared physical outlook and residual immediately.
No navigation or widget change requests source data.

The red Production-chart line is **Required remaining rate**, calculated as
`(workbook monthly forecast × calendar days − confirmed production volume) /
remaining days`. For 1–19 October 2026 actuals it is **319.27 mcm/d** over 20–31
October. This is an accounting requirement, not an operational prediction. The
326.63 mcm/d workbook monthly forecast remains a separate dotted reference.
The required rate does not move when an extra-loss sensitivity is changed.
An independently estimated daily outlook is shown separately only when supported
by evidence; missing operating rates or incremental maintenance-loss conversions
are stated rather than replaced by a flat workbook-average daily forecast.

Both pages reuse the same maintenance chart: navy reported capacity, red known
future schedule and a blue incremental unplanned allowance above that schedule.
This layered total is an **illustrative capacity scenario**, not a verified net
system sum: the allowance is a remaining-period mean, its daily timing is unknown,
and further cross-asset overlap is unresolved. It is never passed directly to gas
production. Maintenance also compares completed archived new-event envelopes by
calendar month, with individual historical points, a box distribution and the
selected forecast/observed range. Only outcomes completed before the review cutoff
with the same remaining-day horizon are shown; absent months are not zero. Current
archive coverage is autumn only. A different review month or horizon may therefore
have insufficient comparable history, which is displayed explicitly.

Four concise metrics show schedule, new unplanned capacity, selected monthly gas
effect and the conditional residual before fields. Optional event/history tables
and rolling backtests stay below the main workspace. Existing workbook deductions and offsets remain separate evidence;
they do not prove an event is embedded in the MTD operating baseline. Outages already
realised, active continuations, future work and recoveries are labelled explicitly.

The bridge uses **Initial discrepancy → Scheduled maintenance → Additional unplanned
maintenance → Other operating changes / recoveries → Residual before field changes
→ Field adjustments → Final unexplained residual**. A selected higher-case increment
appears separately as **Outage downside allowance**. Each effect appears once.
Unchanged intermediate subtotals are omitted; the start and final result remain
visible. Unknown maintenance gas effects say "No loss selected", rather than implying
that a numerical zero is an expected loss estimate. Every future daily loss is converted through
volume into its full-month equivalent. Field revisions change the hypothetical
workbook forecast; they are not added again to independently expected physical
production. Its controls recalculate Python scenarios only. For the reference case:

| Extra remaining-day production loss | Conditional month end | Difference from workbook |
| ---: | ---: | ---: |
| 0 mcm/d | 331.29 mcm/d | +4.65 mcm/d |
| 2 mcm/d | 330.51 mcm/d | +3.88 mcm/d |
| 5 mcm/d | 329.35 mcm/d | +2.72 mcm/d |

These are illustrative sensitivities, not estimated expected losses or residual
targets. Unknown risk remains unknown when the extra-loss control is zero. Loss
drafts survive navigation and are included in Reviews exports as explicit scenario
assumptions, with a replayable bridge. A concise field candidate table and
field/scenario inspection follow the bridge.

The production-impact method and outage case are shared immediately between pages.
The maintenance chart retains the capacity layer and annotates selected incremental
gas loss separately. Saved drafts retain method, case, headroom/impact inputs, central
outlook, selected physical effects and source identity. Older share-based drafts
retain their assumptions; drafts without a loss selection remain unresolved.

Flows adds a compact comparison of registered/scenario allocations and actual MTD
deliveries above the existing route-headroom table. Its exact nonlinear calculation
and four manual controls are unchanged.
Field inspection has confirmed history, a continuous workbook forecast and a red
dotted proposed forecast. The review-month input changes; later displayed forecast
points are explicitly held at workbook values, not recalculated. Current/proposed
output, total forecast and remaining residual update without changing the physical
outlook. The exact manual-input comparison shows field, Excel cell and old/new
manual values. Formulas, full provenance and model counterfactuals remain in the
backend/export or Settings. All four normal pages show no raw JSON or formulas.
Flows and Reviews retain their existing scenario, decision, import and verification
functions. Maintenance drafts save source identity, as-of date, chosen estimator,
loss assumptions and calculated effects. Accepting or reusing a matching maintenance
draft updates review assumptions only; it does not change field inputs. Source,
period and as-of mismatches are rejected. Maintenance records cannot attest Excel
application or publication. Production drafts include both maintenance assumptions
and field simulation for combined comparisons. Forecast drafts survive navigation and are isolated by snapshot/month/as-of.

Schema **1.3** exports compact decision evidence by default. Sources/hashes/version,
actuals/cutoffs, all outlook replay inputs, loss transformations, material field
counterfactuals, maintenance reconciliation, model sensitivities, constraints,
relevant decisions and unresolved questions are included. Confirmed observations,
model outputs, scenario assumptions and analyst interpretations are labelled.
Exhaustive arrays/catalogues/traces stay in the immutable local SQLite run and
content-hash snapshots. CLI `export --diagnostics` optionally exports full evidence.
An exported dashboard draft receives a new immutable run linked to its source run.

Refresh remains explicit in Settings: **Register new workbook snapshot**, **Update
external data**, and **Apply reporting period**. Scenario recalculation uses Python
only. Navigation and widgets never ingest, recalculate Excel or request external data.
No workbook save, Excel COM, macro, Excel recalculation or Shooju publication path
exists. Registration/external refresh are tested using disposable workbook copies,
read-only stubs, denied write/process operations and before/after SHA-256 checks.

## Validation and restart record

Maintenance-model refinement, 20 October 2026: **89 tests passed**, no failures,
errors or skips. Coverage includes frozen as-of training, planned/unplanned/family
classification, numeric revisions, same/shared-asset overlap envelopes, cancellations,
minute-anchored intervals and DST, rolling mean/median reproducibility, capacity
versus production, shared four-page state, approval/restoration of maintenance
drafts, source-bound imports, field scenario independence, required-rate accounting,
one starting bridge discrepancy, no raw JSON, read-only refresh and **51 flows rows**.
Maximum flows regression error remains 5.684341886080802e-14 mcm/d. Targeted checks
were repeated after the final event-family and presentation refinements. Local
evidence: `retired artifact final-refinement-tests.log`, `retired artifact maintenance-model-study.log`,
`outputs/norway_review/maintenance-source-research_20261023/maintenance-model-verification.json` and the source caches.

Production, Maintenance, Flows and Reviews were inspected in a disposable localhost
Chrome preview at 1512 × 1100, with current-source evidence copied into an isolated
review store. The preview blocks source requests and uses its own browser profile.
Charts/legends, native controls, white field-table rows, continuous field scenarios,
the default and 5 mcm/d loss bridges and saved drafts were reviewed. No user browser
or analyst application process was stopped. Screenshots are in
`retired artifact dashboard-inspection`.

The compact October handoff is regenerated from frozen historical source vintages
and the declared 19 October review cutoff. It includes both maintenance targets,
source coverage, replayable scalar samples, rolling predictions/scores, operational
constraints and conditional production scenarios. It is analytical evidence, not a
publication or a new independent physical production forecast. Full interval arrays,
catalogues and earlier runs remain in the immutable local store. Optional diagnostics
export retains full traces. July remains the verified monthly field-actual boundary;
Halten's generic-profile causal lineage and current deliverability remain unresolved.

Original production/flows workbook hashes, Windows launcher, shared theme and
pre-existing Git staging are unchanged. Work remains on
`feature/conditional-norway-production`, base `37d46ef`; no commit or push was made.
Unrelated Basis/EOD changes are preserved. Restart the Norway launcher to load the
new page/modules. Saved maintenance drafts are available in Reviews; source-version,
period and as-of checks prevent reusing them against another snapshot.

Workflow/visual refinement, 20 October 2026: **95 full-suite tests passed**, no
failures, errors or skips, including the existing production formulas, all 51 flows
regression rows, source hashes and refresh safety. The additional native loss-share
widget test passed separately, including removal/recreation across views and
clearing stale widget values. Targeted workflow tests cover optional versus unknown
gas-loss shares, separate weighted bridge buckets, independent field simulation,
legacy saved drafts, negative residuals, completed months and historical chart
cutoffs/horizons. The historical estimator and exact flow engine are unchanged.

Desktop inspection used an isolated headless Chrome profile and disposable copied
review store at 1512 × 1100. Production/Maintenance charts, historical distributions,
white field tables, field inspection, Flows and Reviews were inspected. The combined
50% unplanned gas-loss-share sensitivity, 2 mcm/d extra loss and Halten interpolation
scenario showed separate monthly contributions of −0.56, −0.77 and −1.74 mcm/d,
ending at **+1.58 mcm/d**. These inputs are illustrative assumptions, not approved
maintenance losses. The default remains **+4.65**, and a 5 mcm/d extra-loss scenario
remains **+2.72** before fields. The capacity forecast stays **2.8741 mcm/d remaining /
1.112555 mcm/d monthly equivalent**; no empirical gas-loss factor was introduced.

Task audit: `outputs/norway_review/workflow-evaluation_20261022/workflow-visuals-verification.json`, source baseline
`outputs/norway_review/workflow-evaluation_20261022/workflow-visuals-before.json`, tests in `retired artifact final-refinement-tests.log`,
and screenshots in `retired artifact dashboard-inspection`. Original workbook hashes,
Windows launcher, shared theme and the entire pre-existing Git index are unchanged.
Branch remains `feature/conditional-norway-production`, HEAD `37d46ef`; no commit
or push. Local implementation changes and regenerated October evidence are retained.

Practical-maintenance refinement, 20 October 2026: **105 tests passed**, with no
failures, errors or skips. New coverage includes non-binding/binding headroom,
incrementality against already-known restrictions, scheduled recoveries, screening
intermittent daily envelopes before averaging, higher-case replacement rather than
mean-plus-higher double-counting, direct-loss fallback without history, native form
controls, leap-year/30/31-day weighting, source-bound draft replay and independent
field scenarios. Existing production formulas, all 51 flows regressions, hash and
refresh-safety checks passed. The historical estimator, read-only source adapters,
maintenance reconstruction, exact flow engine, launcher, shared theme and original
workbooks are unchanged from this task's baseline. Git staging is unchanged.

Production and Maintenance were inspected at 1512 × 1100 in the isolated localhost
preview, including the capacity overlay/gas-loss annotation, higher-case bridge,
headroom scenario and continuous Halten field simulation. The illustrative 50% higher
case shows −0.56 monthly central loss, −0.60 extra downside, +3.50 before fields and
+1.75 after the +1.74 Halten interpolation. No scenario was applied to Excel or
published. Default loss selection remains unresolved; no conversion factor or
residual target was approved. Evidence and restart state are recorded in
`outputs/norway_review/maintenance-source-research_20261023/practical-risk-before.json`, `outputs/norway_review/maintenance-source-research_20261023/practical-risk-verification.json`,
`retired artifact final-refinement-tests.log` and `retired artifact dashboard-inspection`. The regenerated
compact October handoff includes clearly labelled lower/central/higher sensitivities,
their inputs and monthly reconciliation, alongside unchanged historical evidence.

Automatic-standard/control refinement, 20 October 2026 (**v1.8.0**): the full suite
passed **113 tests**, no failures, errors or skips, including the production formulas,
51-row flows regression, four-page interaction test and explicit-only refresh safety.
After the final review-refresh lifecycle check was added, **25 targeted automatic,
practical and shared-control tests passed**. A new evidence run upgrades the active
standard when stronger verified information arrives; an explicit analyst override
is retained. Stale control widgets are cleared only when the standard changes.

Production and Maintenance were inspected at 1512 × 1100 in the disposable localhost
Chrome preview. The two Production panels share aligned borders and 360px charts.
Production shows schedule 25.13, new unplanned capacity 2.87 and effective gas loss
1.44 mcm/d, with one **Adjust assumption** action. Maintenance initially hides all
configuration in **Adjust forecast assumptions**; override/headroom views and the
field simulation were also inspected. The opening bridge is +4.65 → −0.56 → +4.10
before fields. This is the configured working risk allowance, not an approved
EA forecast or a fixed residual target.

The compact October export now records the standard-selection hierarchy, configured
50% fallback, active method, analyst differences, source provenance and raw operating
assumptions separately from the adjusted physical outlook. Exact replay confirms
330.729512 mcm/d month end, +4.095275 residual and unchanged 319.269280 required rate.
Original production/flows workbook hashes, launcher, shared theme, source clients,
historical estimator, exact flow engine and pre-existing Git index remain unchanged.
Audit/restart files: `outputs/norway_review/maintenance-source-research_20261023/automatic-maintenance-before.json`,
`outputs/norway_review/maintenance-source-research_20261023/automatic-maintenance-verification.json`, `retired artifact final-refinement-tests.log`
and `retired artifact dashboard-inspection`. Work remains uncommitted on
`feature/conditional-norway-production`, HEAD `37d46ef`; nothing pushed.
# Case-based field-review decision — 29 October 2026

**Updated and authorised 30 October 2026:** construction-aware review is the sole
active field adjustment engine. Legacy recommendation algorithms, residual buffers,
halfway sizing, recommendation selectors and the experimental method selector are retired.
This supersedes the earlier recommendation/sizing checkpoints in this document.
Historical recommendations remain immutable readable records, without a legacy
calculator. Explicit reapplication checks original source/date evidence and current
compatible controls; it does not promote an old recommendation to a current target.

The sequence is field construction and maintenance comparison → independent cases
→ deterministic suitability ordering → directional executable scope → exact joint
allocation → analyst scenario. Workbook-defined profiles, production ages, starts,
scales, decline assumptions and existing manual offsets remain authoritative.
The original forecast is retained. Historical net references are not underlying
gross rates and do not have current maintenance deducted from them a second time.

Suitability uses four explicit categories: a correctable forecast assumption,
supported operating adjustment, an operating case needing verification, and
balancing flexibility. Within categories, assumption clarity, appropriate-reference
agreement, counter-evidence, source recency and existing manual inputs determine a
lexicographic order with stable field/case tie-breaks. Size does not rank a case.
Independent cases do not change with the national residual. The residual determines
direction and allocation: conditional expected full-month production minus the
original pipeline forecast. Whole corrections are indivisible. Continuous scenarios
use a bounded monotonic search through the unchanged simulator. Verified shared
limits are checked jointly, with a small explicit alternative-combination retry.
Unfilled scope remains visible; no 75% buffer or control relaxation is used.

Production keeps direct checkbox and signed **Your adjustment (mcm/d)** editing. Nothing is
initially selected. **Use recommended changes**, **Fill remainder** and **Reset**
are explicit actions. Fill preserves pinned manual inputs and explicit exclusions.
Session drafts, including unticked values, survive page navigation. Source, period,
maintenance evidence and calculation/configuration identities isolate incompatible
contexts and retain old drafts separately. Save draft remains optional.

Fields remains investigative and displays actual history, the workbook profile,
the independent case, recommended recommendation and active analyst profile. Only the
review month is revised; subsequent months remain displayed workbook values unless
a dependency calculation establishes propagation. Physical capacity, evidence
ranges, possible scenarios and software bounds remain different quantities.

Maintenance uses existing workbook mappings and immutable source adapters. The
bounded field refresh reads at most 40 mapped monthly series, the disclosed event
catalogue and missing sibling capacity records at the review cutoff. Normal
navigation does not repeat requests. A monthly model revision is a named source
replacement experiment; allocation requires remaining-period attribution and
aggregate overlap reconciliation. Capacity announcements alone are not lost gas.
The estimator, accepted conversion, quality policy, flow allocator and original
workbooks are unchanged.

The [field-method guide](norwegian-field-methods.md) separates curated facts,
generated evidence and decisions. [Findings N-001–N-010](norwegian-model-findings.md)
remain separate; source defects are not silently repaired. Passing software tests
does not establish better forecasting. Implementation/run evidence is in
`outputs/norway_review/field-workbench_20261030-01/run-report.md`. The earlier 29 October
comparison remains frozen in `outputs/norway_review/case-review_20261029-01`.

From the repository root, using the required workspace interpreter:

```powershell
& '../.envs/env1.0/python.exe' -m streamlit run norway/dashboard.py --server.address 127.0.0.1 --browser.gatherUsageStats false
& '../.envs/env1.0/python.exe' -m norway recommend-fields --output outputs/norway_review/field-workbench_20261030-01
& '../.envs/env1.0/python.exe' -m norway recommend-fields --registration 927689ced154e6c8d36038f7be82b556ae36ecc2ad0789ee7b745538a1ce732a --replay --output outputs/norway_review/field-workbench_20261030-replay
& '../.envs/env1.0/python.exe' -m unittest discover -s norway/tests -t . -p 'test_*.py' -q
```

The existing launcher remains available. CLI analyse/simulate/export use the sole
method automatically. `recommend-fields --refresh-maintenance` is an explicit
bounded read-only refresh; omission replays cached evidence. Settings offers
**Refresh field maintenance** and **Download field-review handoff**. Download the
compact ZIP and attach it to ChatGPT; a local path alone does not transfer evidence.


## 2 November 2026: maintenance-aware conditional outlook

Restart point: `feature/norway-field-workbench`, HEAD `37d46ef056c950cb2c9c9054aea8ea93c5ceea65`; no task commit/push. Existing staged and unrelated changes are preserved. Evidence and exact calculation/source identities: [November report](../outputs/norway_review/november-outlook_20261102-01/report.md), with a compact `november-outlook-evidence.zip` downloadable through Settings ? Download field-review handoff for the matching source/date/method context.

November uses registration `4a34f6cd68350ce4d5918c93a1a0b99525a1274fd63fdf5c17261ef11cf3699b`, row 466 and actuals 322/325. The default remains a conditional MTD continuation: 321.979075347 mcm/d month end, gap ?15.895097959, separate extra unplanned-risk effect ?1.520924653. Known-event recovery/loss is **unknown**, not zero. Weak balancing recommendations are withheld until a reconciled gas assumption is explicitly selected; independent field concerns and optional ranges remain inspectable. A dated signed gas scenario on Maintenance is reversible and cannot combine with a second form of baseline/maintenance relief. No capacity conversion was invented.

Schedule coverage is separate from site impact: five matched triplets, two future St Fergus and four elapsed triplets missing, eight unresolved site attributions. The capacity reader now respects exit-terminal tables and reuses legacy captures; navigation makes no implicit provider requests. Controls are eight, including existing nonyellow Gudrun/Hanz inputs; eight negative-age exact MATCH/IFERROR reconstructions now reproduce zero. Missing commissioning dates remain unresolved. Recommended/applied Production overlays use the joint simulator, with EA colours and combined coincident lines.

Validation: 349 tests run, zero failures/errors, five private-fixture skips; fixed 51/51 and current 50/50 flows benchmarks pass. Offline AppTest covers selection/edit/untick/retick/reset/navigation, maintenance persistence and matching chart/export values. Browser visual/keyboard checks were unavailable (Playwright absent, browser host unavailable); no user Chrome access requested. Workbook bytes, original review exports and the Git index are unchanged. All task reads used local evidence; no new live retrieval.

Next analytical action: reconcile site throughput, routes and embedded workbook maintenance, or document a selected dated gas effect. Forecast methodology remains conditional and has not been operationally validated.


## 2 November 2026: net-field scenarios and two maintenance cases

Restart point: `feature/norway-field-workbench`, unchanged HEAD `37d46ef056c950cb2c9c9054aea8ea93c5ceea65`; no staging/commit/push. Latest task evidence and limitations: [framework report](../outputs/norway_review/field-framework_20261102-01/report.md). Settings offers the matching `field-framework-evidence.zip` download.

The active framework now permits 93 verified net-field scenarios independently of optional Excel mappings; 49 fields have two-sided conditional alternatives. Independent judgement is separate from optional balancing and signed analyst selections. Duva has an independent conditional +0.245203 profile case; default optional balancing is zero while known-event recovery is unresolved. Original workbook 337.874173, two-day MTD 323.5, conditional month end 321.979075 and gap -15.895098 are unchanged; this is not a mandatory field cut.

Waterfall, Production/Maintenance, drafts and exports carry separate planned/known announced events and additional unknown unplanned risk. Announced unplanned outages belong to the known case. Known gas impact stays Unknown; the default extra unknown-risk effect is -1.520925 full-month mcm/d. A combined override has an unresolved split. No capacity-to-production coefficient was invented.

Validation: 372 dashboard tests, 2 failure(s)/0 errors, five private-fixture skips in the broad run; implementation/cache identity changed during UI navigation and the original five-match coverage assertion met a newer 11-match saved capture. Both affected tests and 12 related fixed-source checks subsequently pass with zero failures/errors; 51 frozen and 50 current flows cases pass. Seven real-page AppTest workflow groups pass, including saved cases and exact overlays; no provider calls. Browser/Playwright inspection unavailable. A separate historical experiment has three absent-October-fixture errors; no matched outcome/vintage validation is claimed. Protected source inputs, original saved reviews and index remain unchanged; see integrity receipt.

Next action belongs to analyst evidence: reconcile site production impacts or select documented dated gas assumptions. Legacy engine stays retired; full workbooks are never edited.

## 16 November 2026: maintenance research reconciliation v2

Research only; no live method is adopted. The [v2 review](../outputs/norway_review/maintenance-impact-reconciliation_20261116-v2/review.md)
and [interactive report](../outputs/norway_review/maintenance-impact-reconciliation_20261116-v2/report.html)
preserve the original pilot. Sparse notice-date means caused inflated event figures:
Kristin is 0.746667 and Njord 0.120000 full-month mcm/d. All merged asset estimates
and the selected central contribution of -1.878313 remain unchanged. Nyhamna's
non-binding result is conditional on corresponding node/field scope and plant volume basis.

Twelve negative-capacity notices have explicit relative recovery/increase semantics;
two Nyhamna capacity-identity failures remain unresolved. All remain excluded from
the absolute outage engine. A restricted retrospective comparison admits seven
Visund pairs and no Ormen pairs; it is not real-time or national forecast validation.
The protected 2026 holdout is excluded from fitting/scoring. Review node normal
flow, plant scope and the proposed evaluation design before implementation.

Restart: branch `research/norway-maintenance-impact-20261116`, HEAD
`c1416a14fceeee9944411be3be2ab0f9afaa4f60`; no staging, commit or push.
Task source is `norway/analysis/maintenance_impact_reconciliation.py`,
`maintenance_reconciliation_report.py`, `verify_maintenance_reconciliation.py`
and `norway/tests/test_maintenance_impact_reconciliation.py`. Test and preservation
receipts are in the versioned output. Existing unrelated tree/index changes remain separate.

## 16 November 2026: physical throughput extension v3

Research only; no candidate or new scope is adopted. The
[v3 technical review](../outputs/norway_review/maintenance-throughput_20261116-v3/review.md)
and [offline interactive report](../outputs/norway_review/maintenance-throughput_20261116-v3/report.html)
compare persistence, fixed 80%, and physical loss using the maximum or P90 of
exactly six preceding monthly production observations. V2 quality exclusions,
its seven Visund maximum-candidate errors and central contribution are unchanged.

Visund MAE is 1.104 (maximum), 1.083 (P90), 1.474 (fixed80), 2.916 (persistence)
on seven pairs. On eleven conditional Oseberg-group pairs, fixed80 wins:
0.777 versus 0.822 (maximum), 0.839 (P90), 1.709 (persistence). The Oseberg
marketed-equivalent group includes Oseberg, Oseberg Sør, Oseberg Øst and Tune;
this is a declared research assumption, not verified node metering or an accepted
production mapping. Åsgard has no physical score because satellite scope and
rich-gas/marketed-gas volume definitions remain unreconciled. No national sum
or additional plant/route deduction is calculated. Troll's active regression
and its unused Kollsnes helper were traced read-only and preserved.

Results are conditional revised-history monthly-change comparisons, not real-time
forecast validation. Monthly publication lags and origin-known notice vintages
are not reconstructed. The protected 2026 holdout is excluded from fitting/scoring.
Two target rates slightly exceed their notified pair ceiling, reinforcing the
conditional scope/ceiling interpretation; neither is capped or outcome-filtered.
The original/v2 outputs, workbook, live model and future-unplanned estimator are
preserved. Final tests and direct numerical/report/hash checks are recorded in
the versioned output's `tests.xml`, `verification.json` and `manifest.json`.

Restart: branch `research/norway-maintenance-throughput-20261116`, HEAD
`c1416a14fceeee9944411be3be2ab0f9afaa4f60`; no staging, commit or push.
Experimental source: `norway/analysis/maintenance_throughput.py` (pure physical
boundary), `maintenance_throughput_inputs.py`, `maintenance_throughput_research.py`,
`maintenance_throughput_report.py`, `verify_maintenance_throughput.py`; tests:
`norway/tests/test_maintenance_throughput.py`. Replay commands are in the review.
Next decision: review the Oseberg scope and mixed evidence before approving
further validation; obtain a compatible dated Åsgard node-flow basis first.
No dashboard/production implementation is authorised by these findings.

## 17 November 2026: physical maintenance coverage v4

Milestone: bounded research calculations and evidence complete; methodological
review remains pending. No operating reference, scope mapping or live model is
adopted. The [v4 technical review](../outputs/norway_review/maintenance-coverage_20261117-v4/review.md),
[standalone interactive report](../outputs/norway_review/maintenance-coverage_20261117-v4/report.html)
and [verification receipt](../outputs/norway_review/maintenance-coverage_20261117-v4/verification.json)
use the same authoritative results and retain the original/v2/v3 runs.

The complete pinned November inventory has 22 distinct maintenance nodes and
24 positive notices on ten nodes. Dvalin supports one physical research estimate;
Visund, Ormen Lange and Nyhamna support conditional estimates. Together these
cover seven notices. Eighteen assets and seventeen notices remain unassessed;
twelve of those assets have no positive notice/absolute ceiling in the snapshot.
Missing or incompatible inputs remain null. No national additive total is made.

The experiment compares six- and twelve-month maximum/P90 references, with a
prior-year same-month diagnostic. A 12-month P90 capability reference is proposed
for review on physical/stability grounds, not selected by retrospective MAE.
The current captured production tail ends August 2026 and is descriptive only.
Visund and Ormen achieved references exceed current notice ceilings: the
descriptive min(Q,C) scenario is explicit, while historical Q>C exclusions remain.
Dvalin's annual-P90 November loss is 0.176600462 mcm/d versus 0.164359140 with
six-month P90 and 0.280000000 embedded in Excel. Those are alternative deduction
comparisons, not additional forecast contributions. Nyhamna's central three-feed
case is non-binding, but inherited basis/omitted-feed sensitivities can bind.

The current Oseberg group is **not assessed**: its pinned OSEBERG May 2026 value
is -0.007109 bcm, invalidating all required current windows before aggregation.
No repair, substitution or quality-gate relaxation was used. Åsgard/Kristin/Njord
need compatible connected-feed and rich-gas/marketed-gas bases; St Fergus needs
dated Norwegian feed and alternative-route allocation. Troll regression is preserved.

On the common historical cohort there are only two Visund and four Oseberg pairs.
MAEs (monthly mcm/d), ordered persistence/fixed80/max6/P90-6/max12/P90-12, are
Visund 0.992939/0.170789/0.112983/0.161067/0.112983/0.133741 and Oseberg
2.648431/1.004495/0.851939/0.896038/0.753727/0.840278. The annual maximum
gate excludes Visund's influential May 2024 shutdown; annual Oseberg windows also
lose invalid-component and ceiling-breach cases. V3's full-cohort mixed finding
remains valid. These revised-history results do not establish wider superiority;
origin-known publication lags/schedules are unreconstructed. No protected 2026
outcome was fitted or scored, and Excel gross assumptions remain descriptive.

Verification: 55 tests plus four subtests pass; all eighteen CSV exports, five
interactive chart specifications, HTML tables/assets/links and daily/monthly/
notice/network/MTD identities reconcile. The entire v3 evaluate() result reproduces
exactly in memory; the v2 central contribution is unchanged. All 176 protected
files, earlier outputs, workbook/operational source hashes, HEAD and index are
unchanged. Existing timedelta deprecation warnings remain; final rendered visual
acceptance belongs to the user. No browser, installation, staging, commit or push.

Restart: branch `research/norway-maintenance-coverage-v4-20261117`, unchanged HEAD
`c1416a14fceeee9944411be3be2ab0f9afaa4f60`. The pure calculation core remains
`norway/analysis/maintenance_throughput.py` with backward-compatible annual-window
and seasonal diagnostic additions. V4 loading/scopes, experiment, rendering and
verification are `maintenance_coverage_inputs.py`, `maintenance_coverage_scopes.py`,
`maintenance_coverage_research.py`, `maintenance_coverage_report.py` and
`verify_maintenance_coverage.py`; tests are `norway/tests/test_maintenance_coverage.py`.
Replay commands and exact hashes are in the review and manifest. Pre-existing
staged/unstaged/untracked work remains separate and preserved.

Next decision: review the proposed annual-P90 capability reference and conditional
scope classifications, resolve the Oseberg negative component, and obtain compatible
node-flow bases for remaining material restrictions. A read-only dashboard shadow
would additionally need current operating references, approved scope labels and
explicit unknown propagation; it is not authorised by this research milestone.

## 17 November 2026: physical maintenance states and coverage v5

Milestone: bounded research and experimental implementation verified; scope and
missing-data proposals remain unapproved. See the
[v5 technical review](../outputs/norway_review/maintenance-states_20261117-v5/review.md),
[interactive report](../outputs/norway_review/maintenance-states_20261117-v5/report.html),
[authoritative results](../outputs/norway_review/maintenance-states_20261117-v5/results.json)
and [verification](../outputs/norway_review/maintenance-states_20261117-v5/verification.json).
This checkpoint is the existing project milestone record; no separate roadmap
or status file is introduced.

Coverage increases from four to six of ten active nodes, and seven to sixteen
of twenty-four positive notices. Dvalin supports a physical research estimate;
Visund, Ormen Lange, Nyhamna, Troll and Oseberg are conditional. Oseberg additionally
requires the research-only incomplete-window proposal. Across all twenty-two
starting nodes, sixteen remain not assessed, including twelve inactive workbook
assets. Åsgard, Kristin and Njord still lack a compatible net inlet/export basis;
retrieved gross-wellbore observations do not establish rich-gas node throughput.
St Fergus needs dated Norwegian flow and alternative-route attribution. Unknowns
stay null; no national additive total is made.

The production refresh still ends August 2026. SODIR itself confirms Oseberg's
May 2026 saleable gas of -0.007109 bcm; no accounting explanation was established.
The invalid component month remains excluded. The separately predefined proposal
requires at least ten valid group months within twelve, with nine/eleven/twelve
as sensitivities and no imputation. Oseberg has eleven valid months: annual P90
25.604774 mcm/d and November physical loss 2.635835 mcm/d. Minimum twelve still
fails. Troll's conditional annual-P90 loss is 0.099074 mcm/d; most current
restrictions are non-binding at its operating reference. Its existing workbook
regression is preserved. Original v4 field/network outputs remain reproducible.

The capacity exception ledger preserves 31 signed negative-U notices and eighteen
positive identity inconsistencies. Oseberg 2024-360 matches a contemporaneous
20.5 baseline in 2024-85, releases availability to 26 within C=27 and reduces
the full-September merged loss by 0.183333 mcm/d. Ormen 2025-264-A's first day
and Troll 2023-308-D's matched 16h18m test are isolated state examples; their
unmatched later intervals remain unresolved. Ormen's claimed future C=31 and
reported A=32 before that effective date are not repaired or fitted. A release
only reduces a binding loss; neither a test nor extra capacity automatically
produces gas. No validated real permanent-upgrade impact is claimed.

On the common strict revised-history cohort (two Visund, four Oseberg and seven
Troll pairs), annual-P90 MAE/RMSE/bias are 1.620805/2.730537/+0.865899 mcm/d,
versus fixed80 2.017851/3.588524/+1.154049 and persistence
4.213857/6.297299/+2.004412. All candidates use identical eligible pairs within
each cohort. With the separate incomplete-window cohort, Oseberg expands to nine
pairs and fixed80 MAE 0.907231 beats annual-P90 0.962360. V3's broader mixed
finding remains valid. Results are not national forecasting superiority or
point-in-time validation: publication lags and origin-known schedules are not
reconstructed. Protected 2026 outcomes are never fitted or scored.

Verification: 62 tests pass, seventeen CSV exports and five interactive chart
specifications reconcile directly with results. Full v2 central, v3 evaluate()
and v4 historical/network calculations reproduce in memory; earlier runs are not
rewritten. All 213 protected files, including Excel, operational source paths,
earlier outputs and Git index, remain unchanged; HEAD is unchanged. Existing
timedelta deprecation warnings remain in protected adapters. No browser,
installation, staging, commit, push or live integration. Final visual acceptance
belongs to the user. Exact receipts/hashes and replay commands are in the run.

Restart: branch `research/norway-maintenance-states-v5-20261117`, HEAD
`c1416a14fceeee9944411be3be2ab0f9afaa4f60`. Pure calculation extensions remain
in `norway/analysis/maintenance_throughput.py`; v5 inputs, research, reporting
and verification are `maintenance_states_inputs.py`, `maintenance_states_research.py`,
`maintenance_states_report.py` and `verify_maintenance_states.py`; tests are in
`norway/tests/test_maintenance_states.py`. Pre-existing staged/unstaged/untracked
work is preserved. The manifest identifies uncommitted source exactly.

Next proposed milestone: user review of strict annual-P90 capability as the
simple reference, conditional scope labels, and the separate incomplete-window
proposal. Evidence supports a limited labelled read-only research shadow after
approval, sufficiently current reference/notice vintages, identified signed-state
ancestry and unknown propagation. It does not support a general national
calculation or adoption into the dashboard, workbook, waterfall, field adjustments
or future-unplanned estimator. No production methodology is approved here.

## 17 November 2026: on-demand physical maintenance shadow v6

Milestone: user-authorised, read-only research shadow implemented and verified.
This advances the existing milestone record; it does not approve an operational
method or dashboard integration. The Oseberg-only minimum ten valid months out
of twelve exception is authorised for this shadow; the strict default and all
other scope decisions remain unchanged.

Final current capture and evidence:
[report](../outputs/norway_review/maintenance-shadow_20261117-v6-current/report.html),
[review](../outputs/norway_review/maintenance-shadow_20261117-v6-current/review.md),
[results](../outputs/norway_review/maintenance-shadow_20261117-v6-current/results.json),
[verification](../outputs/norway_review/maintenance-shadow_20261117-v6-current/verification.json).
The separate
[pinned v5 replay](../outputs/norway_review/maintenance-shadow_20261117-v6-replay/review.md)
reproduces all six selected v5 snapshot losses and its coverage. The initial
`maintenance-shadow_20261117-v6-fresh` capture is retained as a dated fallback
exercise: a production query date-format error was corrected before the final
current capture. It is not the current source recommendation.

One command, from repository root, supports replay and fresh capture:

```powershell
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_shadow --mode replay --output outputs/norway_review/maintenance-shadow_<new-version>-replay
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_shadow --mode fresh --as-of <ISO-timestamp-with-offset> --month YYYY-MM --output outputs/norway_review/maintenance-shadow_<new-version>-current
```

`--snapshot <run>/raw-snapshot.json` replays any captured inputs offline, or
supplies the last verifiable fallback in fresh mode. Existing destinations are
refused. Fresh mode requires explicit month and timezone-aware as-of. Replay
inherits its captured dates and cannot relabel them. Source failures preserve
actual old retrieval times; a wrong-month maintenance fallback leaves activity
and losses unknown. No operational source cache is read or written by the runner.

Final as-of is `2026-11-17T14:14:16.640055+00:00`, forecast month November 2026.
Maintenance refreshed at 14:14:21 UTC; all twenty-one production series refreshed
between 14:14:22 and 14:15:03 UTC, without fallback. Latest selected notice
publication remains 15 November. All production series still end August 2026:
references are 78 days old, missing September and October. Retrieval, observation,
notice publication and source storage-as-of are recorded independently. Original
production publication vintages remain unverified. The registered 16 November
workbook bytes were verified unchanged; this is not a newer workbook vintage.

All twenty-two mapped nodes and twenty-five source notices are retained. Ten
nodes have positive restrictions; six have physical/conditional estimates,
covering sixteen of twenty-four positive notices. The additional Dornum notice
has zero unavailable capacity and is retained outside the established mappings.
Dvalin remains physical; Visund, Ormen Lange, Nyhamna, Troll and Oseberg remain
conditional. Åsgard, Kristin, Njord and St Fergus remain active and unassessed,
with null physical losses. Twelve inactive mapped nodes remain distinct.

November monthly-average physical loss / independent fixed80 benchmark, mcm/d:
Dvalin 0.176600 / 0.224000; Visund 11.584373 / 9.267498; Ormen Lange 6.000000 /
4.800000; Oseberg 2.635835 / 2.402000; Troll 0.099074 / 2.075111; standalone
Nyhamna 0 / 13.332000. These reproduce the selected v5 monthly estimates; no
accuracy exercise or holdout scoring was performed. Signed schedule changes now
use sixteen completed Oslo calendar days: Visund -1.413674, Dvalin -0.176600,
Oseberg +2.306356, Troll +0.086690, Ormen/Nyhamna zero. This is a change in
maintenance conditions, not actual-production MTD coverage or an Excel revision.

Nyhamna incremental loss remains zero after upstream restrictions, with the
conditional three-feed subset loss 6.176600 mcm/d. Standalone nodes, notice
attributions and joint network contributions remain separate. No national total
is calculated. Like-for-like Excel deduction minus physical loss is +0.103400
for Dvalin, +0.013127 for Visund and zero for Ormen Lange. Oseberg licence/group,
Troll regression and processing/exit scopes remain incomparable.

New modules are `maintenance_shadow_inputs.py` (capture/provenance),
`maintenance_shadow.py` (orchestration/CLI), `maintenance_shadow_report.py`
(rendering) and `verify_maintenance_shadow.py` (independent accounting/export
checks), under `norway/analysis/`. Tests are
`norway/tests/test_maintenance_shadow.py`. The existing pure physical core,
interval merger and network calculations are reused unchanged. A matched full
capacity release retains its independently established ceiling; unmatched or
invalid newer records block the affected node instead of using an older valid
notice. No new dependency, alternate physical engine or dashboard interface.

Verification: 92 tests pass (83 core/coverage/states/shadow plus nine v2 tests),
with no failures, errors or skips. Real refreshed raw inputs replay offline.
Six CSV exports, three interactive chart specifications, HTML/Markdown tables,
relative assets, daily/monthly/notice/network accounting, signed period changes,
DST and partial-month cases reconcile. All 255 protected files, including v2–v5
evidence/code, operational inputs, workbook and Git index, remain unchanged;
HEAD and branch are unchanged. Existing timestamp/timedelta deprecation warnings
remain; no browser, installations, staging, commit, push or operational integration.
Final rendered visual acceptance belongs to the user.

Next decision: analyst review of this on-demand research shadow. Before dashboard
integration, approve conditional scope presentation, a policy for lagged operating
references and the Oseberg exception; resolve rich-gas inlet/marketed-volume and
St Fergus routing blockers if broader coverage is required. Signed-state ancestry
and explicit unknown propagation remain necessary. No operational adoption,
national total, waterfall, future-unplanned estimator or field-adjustment change
is authorised by this milestone.

Restart: branch `research/norway-maintenance-states-v5-20261117`, HEAD
`c1416a14fceeee9944411be3be2ab0f9afaa4f60`. No new commit or push. Earlier
staged, unstaged and untracked work is preserved; manifests identify uncommitted
source and capture hashes exactly.

## 17 November 2026: v6 production refresh diagnosis and verified rerun

Bounded retrieval correction and verification, with no physical-method change.
New evidence:
[fresh report](../outputs/norway_review/maintenance-shadow_20261117-v6-refresh-fresh/report.html),
[review](../outputs/norway_review/maintenance-shadow_20261117-v6-refresh-fresh/review.md),
[actual provider controls](../outputs/norway_review/maintenance-shadow_20261117-v6-refresh-fresh/refresh-investigation.json),
[numerical reconciliation](../outputs/norway_review/maintenance-shadow_20261117-v6-refresh-fresh/refresh-reconciliation.json),
[verification](../outputs/norway_review/maintenance-shadow_20261117-v6-refresh-fresh/verification.json),
and [offline replay](../outputs/norway_review/maintenance-shadow_20261117-v6-refresh-offline/review.md).
All original v6 and earlier outputs are preserved unchanged.

The two original fresh-mode runs must be distinguished. `v6-fresh` at 14:12 UTC
records twenty-one failed production attempts (`ShoojuApiError`) and twenty-one
dated fallbacks. The later `v6-current` at 14:14 UTC records twenty-one successful
retrievals and no fallback. Both end August 2026. The earlier completion summary
referred to `v6-current`; it does not establish success for `v6-fresh`.

An actual controlled provider request reproduced the shared date-format defect:
`dt=2026-10-31T23:59:59+00:00` fails with a date-parser `invalid literal for int()`
error, while the identical source/query/as-of/df/adapter request with
`dt=2026-10-31T23:59:59` succeeds. The offset-free UTC correction was already in
the runner at task start and is retained. Original failure bodies were not
saved, so the new controls are identified as newly observed evidence rather than
reconstructed original responses. Safe parser excerpts, error fingerprints and
the actual successful response are retained with the new run.

The local correction adds per-source request windows, start/completion times,
response record/point counts and hashes, explicit success/fallback outcomes,
returned-point comparisons, latest observation months and missing completed
months. Failed attempts retain the actual fallback retrieval timestamp and source
storage-as-of separately from the new attempt. Production publication vintages
remain unverified. Wrong returned source identifiers fail validation. Completion
JSON and both reports derive counts from these outcomes; unchanged observations
are not classified as failures. Replay identifies its execution as offline and
does not describe the original capture's successes as new requests.

The one new bounded capture has analysis as-of
`2026-11-17T17:16:57.806228+00:00`. Maintenance retrieved at 17:17:26 UTC;
all twenty-one production series retrieved between 17:17:27 and 17:17:38 UTC.
Production: **21 successful, 0 failed, 0 fallback**, all twenty-one latest months
unchanged and all returned points identical to `v6-current`. Latest observations
remain August 2026, 78 days old; September and October are unavailable. A recent
retrieval does not make the operating observations current.

Maintenance has changed since `v6-current`: Nyhamna 2026-93 revision 6 ends
23 November 05:00 UTC instead of 26 November 05:00 UTC, with A=60 mcm/d
unchanged. Its merged fixed80 comparator falls 1.584, from 13.332 to 11.748
monthly-average mcm/d. New Troll 2026-374 covers fourteen hours with notified
C=136, A=131, U=5. Its physical loss is zero at Q=124.266664 mcm/d. The unchanged
merged comparator convention uses the common Troll ceiling 137.3, hence a 6.3
capacity gap over those hours; fixed80 increases 0.098, from 2.075111 to 2.173111.
This is not a new conversion or production deduction. All physical monthly losses,
operating references and signed period effects remain unchanged versus the
original same-day `v6-current` results. Differences from the previous-day pinned
replay's signed effects follow its different completed-day denominator.

Coverage is still six of ten active mapped nodes, now seventeen of twenty-five
positive notices because the new Troll notice is conditionally assessed and
non-binding. All twenty-two mapped nodes remain. Dornum 2026-136 is explicitly
route/exit-capacity evidence requiring upstream and alternative-route attribution;
its C=A=68 and U=0 do not establish a production-loss estimate. Its physical loss
stays null and it is listed separately from unmapped production nodes. No national
additive total, node promotion, workbook change or conditional-scope relaxation.

Verification: 42 focused shadow/retrieval tests passed with no failures or skips.
Actual captured responses support the source-success findings; simulated unit
responses are only failure/regression tests. The fresh capture replays exactly
offline with both socket connection methods blocked. Seven CSVs, three interactive
chart specifications, report/source tables, response hashes, original-v6 numerical
comparisons and calendar/notice/network identities reconcile directly. All 312
protected files, including original v6/v2-v5 outputs, core, operational inputs,
Excel and index, remain unchanged; HEAD and branch are unchanged. Existing
timestamp/timedelta deprecation warnings remain. No installation, credential,
provider, permission, operational-setting, scheduled-job or dashboard changes.

Touched shadow input/orchestration/report/verifier modules and focused tests;
`maintenance_refresh_evidence.py` owns only the bounded provider control and
original-output comparison. The physical core, provisional strict annual P90,
Oseberg-only research exception and unknown propagation are unchanged. Next
decision remains analyst review of the read-only shadow and its dated references;
no operational integration is approved. Branch and HEAD remain
`research/norway-maintenance-states-v5-20261117` / `c1416a1`; no commit or push.

## 17 November 2026: tiered maintenance shadow v7

Research-shadow output and proposed consumer boundary, with no operational
adoption or dashboard integration. Evidence:
[human report](../outputs/norway_review/maintenance-tiers_20261117-v7/report.html),
[technical review](../outputs/norway_review/maintenance-tiers_20261117-v7/review.md),
[authoritative results](../outputs/norway_review/maintenance-tiers_20261117-v7/results.json),
[consumer JSON](../outputs/norway_review/maintenance-tiers_20261117-v7/dashboard-shadow.json),
[verification](../outputs/norway_review/maintenance-tiers_20261117-v7/verification.json).
[Contract documentation](maintenance-shadow-contract.md) records field meanings,
null rules, scope restrictions, dates and reproduction commands. This advances
the existing shadow milestone; methodology proposals remain unapproved.

All 22 mapped nodes have explicit estimation tiers and fallback reasons.
Dvalin uses physical estimation; Visund, Ormen Lange, Nyhamna, Troll and Oseberg
remain conditional. Åsgard, Kristin, Njord and St Fergus remain active unknowns;
12 nodes are inactive. Coverage remains six of ten active nodes and 17 of 25
positive notices. Dornum 2026-136 remains separately attributed route/exit
evidence, with null production loss and zero capacity benchmark. There is no
national additive loss.

The hierarchy is supported physical, conditional physical, separately eligible
fixed80 fallback, then unknown. **Dvalin alone is proposed as reserve-fallback
scope eligible**, on its dedicated standard-volume production-stream basis.
Its physical reference is present, so no fallback is selected. No previously
unassessed active November node becomes covered. Missing throughput can invoke
this reserve only with verified month coverage and valid absolute capacity;
unresolved capacity, incompatible production metadata or a calculation failure
with throughput still present cannot invoke it. Fixed80 remains an independent
capacity benchmark at the other nodes, not an eligible production estimate.

`norway/analysis/maintenance_tiers.py` selects and validates tiers around the
unchanged v6 calculation. The separate runner exports dated evidence offline;
rendering and verification are separate modules. The pure physical core,
strict prior 12-month P90, Oseberg-only minimum10/12 exception, scopes, interval
handling and Excel comparability remain unchanged. All current physical losses,
fixed80 benchmarks, elapsed/remaining effects and network quantities reproduce
v6 exactly. The consumer interface is the versioned static
`dashboard-shadow.json` (`norway-maintenance-shadow-contract-v1`), read by node;
it requires no dashboard imports or speculative integration API. Daily/monthly
physical, benchmark and selected fallback values are separate. Unknown effects
remain null; standalone nodes and incremental network effects cannot be summed.

The latest successful v6 refresh and its preserved refresh-offline replay both
reproduce exactly excluding execution-only metadata, with network connection
methods blocked. The earlier pinned replay's node, daily, reference and network
calculations also reproduce in regression tests; its older source/Dornum
metadata is not falsely described as identical to the corrected v6 metadata.
V7 makes no source requests. It retains analysis as-of
`2026-11-17T17:16:57.806228+00:00`, maintenance retrieval at 17:17:26 UTC and
21 successful production retrievals at 17:17:27–38 UTC, with no failures or
fallbacks. Returned production points are unchanged, ending August 2026;
references are 78 days old and September/October are missing. Retrieval dates,
observation dates and unverified publication vintages remain distinct.

Verification: 119 focused tier/v6 retrieval/core/state/coverage tests pass.
Direct checks reconcile eight CSV exports, JSON, report tables, two interactive
Plotly specifications, source-response hashes, isolated notice benchmarks and
daily/monthly/elapsed/network identities. The real Oseberg :36 notice retains
the 36 minutes of a prior-month-starting hour that fall inside November; DST
and partial-day tests retain calendar denominators. All 507 protected files,
including prior runs, core, workbook, dashboard, operational inputs and Git
index, remain unchanged. No new historical fitting/scoring, holdout use for
scoring, browser inspection or dependency changes. Final visual acceptance is
the analyst's responsibility.

Next decision: review the contract and Dvalin reserve assumption before an
explicitly labelled read-only node display. Conditional field/volume mappings,
stale observations, rich-gas/exit unknowns and source-refresh ownership still
need visible handling; this does not authorise automatic forecast adjustments
or a national total. Dashboard work stops here. Branch/HEAD remain
`research/norway-maintenance-states-v5-20261117` / `c1416a1`; no commit or push,
and pre-existing staged/unstaged changes are preserved.

## 17 November 2026: comprehensive maintenance-point coverage v8

Research-shadow milestone, without operational adoption. Evidence:
[technical review](../outputs/norway_review/maintenance-universe_20261117-v8/review.md),
[interactive report](../outputs/norway_review/maintenance-universe_20261117-v8/report.html),
[results](../outputs/norway_review/maintenance-universe_20261117-v8/results.json),
[point ledger](../outputs/norway_review/maintenance-universe_20261117-v8/point-inventory.csv),
[verification](../outputs/norway_review/maintenance-universe_20261117-v8/verification.json).
The existing [contract guide](maintenance-shadow-contract.md) describes the
proposed v2 research boundary; the accepted physical core and v1 remain unchanged.

The union of bounded 2023–2025 and 2026 maintenance metadata, all pinned November
notices and workbook mappings contains **33 points**, eleven beyond v7. There
are 31 points with non-dismissed catalogue identities; Martin Linge and the new
Troll-to-Area-G transfer have only dismissed evidence. Capacity-kind records are
deduplicated into event/node identities. Separate field and pipeline/route
inventories prevent inflated coverage denominators. Discovery retrieved 4,503
pre-2026 metadata series, 1,257 current-year metadata series and 27 Gassco
flow/nomination identities; no 2026 outcomes were used for scoring.

All 26 pinned November notices remain visible, including 25 positive notices on
ten nodes and zero-unavailability Dornum 2026-136. Production point coverage is
**unchanged: 6/10 active nodes, 17/25 positive notices**. Dvalin is supported;
Visund, Ormen Lange, Nyhamna, Troll and Oseberg remain conditional. No new active
node or fixed80 fallback qualifies. Åsgard and Kristin retain their existing
Excel field assumptions as a distinct treatment, not independently validated
physical coverage. Njord and St Fergus have no directly mapped field deduction
and remain unknown. No national additive total is created.

Targeted operator/SODIR evidence establishes the rich-gas host groups:
Åsgard/Mikkel/Morvin/Trestakk/Halten Øst; Kristin/Tyrihans/Maria; and
Njord/Hyme/Bauge/Fenja. Strict annual marketed-gas P90 references ending August
are 22.716, 11.135 and 6.066 mcm/d. Gassco's terms define field-specific rich-gas
factors, but no numerical factors or comparable inlet meter series were found
in the bounded catalogue/retrieval. Binding thresholds A/Qdry are approximately
0.995–1.096 for Åsgard, 1.078 for Kristin and 0.659 for Njord. These expose
material scope sensitivity without inventing conversion factors or physical
point estimates. Gross withdrawals are not treated as export rich-gas meters.

St Fergus is now explicitly separated into Vesterled, FUKA and distinct
FLAGS/SEGAL boundaries. One nonempty Vesterled nomination alias has a complete
prior-year daily date series; two aliases are empty and not summed. Annual
monthly P90 is 12.596 mcm/d, below November availability (22.5/24.0), producing
zero displaced route throughput under that proxy. The highest daily nomination
(28.9) yields a 0.376667 monthly-average mcm/d no-rerouting scenario; the
full-rerouting endpoint is zero. These are route sensitivities, not assessed
Norwegian production losses. The alternate Statpipe path is established;
dated spare capacity and upstream allocation are not. The 138 zero source days
and large nomination-regime variation remain visible.

A conditional Aasta Hansteen historical extension retains source, ceiling and
downstream Nyhamna exclusions: only January 2024 survives out of 24 pairs.
Physical annual-P90 MAE/RMSE is 0.295838, fixed80 0.493548 and persistence
1.679097 mcm/d on that identical single pair; all biases are positive. Removing
the pair leaves no score. This is insufficient for a wider accuracy claim.
The original mixed strict-cohort results remain inherited and are not pooled
with the new mapping. No 2026 holdout fitting/scoring, publication-lag
reconstruction or real-time validation claim is made.

Implementation uses a small scope registry, source-only collector, serialisable
diagnostics, offline orchestration, reporting and verification around the same
loss/interval engine. Current physical, fixed80, timing, Excel and network
quantities reproduce v7 exactly. Proposed `scope_review_v8` and
`forecast_treatment` fields extend the dated JSON contract; no shared live
consumer is altered. Existing annual-P90/Oseberg exception, release handling,
Nyhamna non-additivity and Troll regression are preserved.

Verified checks: 159 focused tests pass with no skips/failures. Independent
raw-hour/day arithmetic, group-P90/threshold calculations, 15 CSV exports,
five actual embedded interactive Plotly specifications, report tables and
relative links reconcile. All 529 pre-existing protected files remain unchanged;
the receipt separately identifies the authorised extension to the newly created
v8 collector included by its initial broad hash glob. Existing timedelta
deprecation warnings remain; no dependencies or protected core code were changed
to silence them. The pinned 21 production retrievals remain genuine successful
unchanged responses through August, with missing September/October and 78-day
reference age; v8's five source captures have separate timestamps. Replay does
not claim a fresh production request.

**Next milestone / pending decisions:** Review the proposed coverage contract
and scope diagnostics. Obtain dated rich/dry factors or matched node flow for
the three host groups and alternative-route capacity for St Fergus. Preserve
existing Excel assumptions for unsupported scopes. Before any dashboard work,
reconcile dated workbook deductions and known-maintenance timing on a
non-overlapping stream ledger; distinguish physical loss, timing change and
workbook-incremental accounting. No automatic loading, forecast update, national
sum or dashboard integration is authorised. Branch/HEAD remain
`research/norway-maintenance-states-v5-20261117` / `c1416a1`; no commit or push.


## 17 November 2026: assumption-led maintenance scenarios v9

Research milestone complete; operational adoption remains outside scope. Evidence:
[interactive report](../outputs/norway_review/maintenance-assumptions_20261117-v9/report.html),
[technical review](../outputs/norway_review/maintenance-assumptions_20261117-v9/review.md),
[authoritative results](../outputs/norway_review/maintenance-assumptions_20261117-v9/results.json),
[monthly node scenarios](../outputs/norway_review/maintenance-assumptions_20261117-v9/node-scenarios-monthly.csv),
[assumptions ledger](../outputs/norway_review/maintenance-assumptions_20261117-v9/assumptions-ledger.csv),
[verification](../outputs/norway_review/maintenance-assumptions_20261117-v9/verification.json).

V9 retains all 33 points, all six assessed physical nodes and every original
physical/null value. Complete-group assumed production coverage rises to 9/10
active nodes and 23/25 positive notices; a separate St Fergus routing scenario
addresses the tenth node and remaining two notices. This adds three assumed
group estimates and one routing estimate, not new verified physical estimates.
Inactive points retain family rules and required inputs without invented outages.

The single existing loss equation is applied to Qin=alpha*Qdry, followed by
Ldry=Lin/alpha using the same constant ratio. Alpha=1.00 is neutral standard-volume
equivalence, not a verified factor. The exploratory 0.90, 1.00, 1.10, 1.20 grid
is not a confidence interval or physical bound. All six v8 binding thresholds
are separately evaluated; Njord's 0.659397 threshold lies outside the stress grid.
Exact v8 strict annual P90 complete groups and signed/overlap interval logic are
retained. No factor is fitted to protected 2026 outcomes or workbook deductions.

Full-November marketed-equivalent losses at alpha=1.00, with stress-grid ranges,
are Asgard 0.007703 [0, 0.838923], Kristin 0 [0, 0.189140] and Njord 0.057393
[0.045047, 0.075912] mcm/d. The ledgers separately retain inlet loss, daily
availability, binding fractions, monthly notice allocation and schedule timing.
Asgard/Kristin binding depends strongly on alpha, while Njord remains binding
throughout the grid. Existing Excel deductions of 2.54 and 0.933333 mcm/d retain
their field-scope warnings; differences are comparisons, not forecast adjustments.
Asgard gas lift to Tyrihans/Kristin and shared processing prevent cross-node sums.

St Fergus uses only the established Norwegian Vesterled nomination stream,
separate from FUKA and FLAGS/SEGAL. Annual monthly P90 12.595644 mcm/d gives zero
displacement. The historical daily-maximum stress reference 28.9 mcm/d gives
0.376667 mcm/d initially displaced, with potential delivery loss 0.376667,
0.188333 or zero for assumed rerouting of 0%, 50% or 100%. These remain routing
risks, never measured Norwegian production losses or additions to Oseberg loss.

The historical protocol was saved before scoring. A bounded Python refresh of
567 copied catalogue SIDs captures only 2023-2025 Kristin/Njord/Karsto capacity;
no broad discovery or current production refresh is repeated. No new isolated
rich-group pair survives: Asgard has no complete prior-year group reference;
otherwise structurally usable Kristin/Njord pairs overlap downstream or gas-lift
restrictions/invalid states. All 72 candidate group/month pairs are accounted
for in exclusions. Every candidate and benchmark uses the same empty eligible
cohort; no new rich-group error is asserted. Inherited strict v5 errors (13 pairs,
physical annual-P90 MAE 1.620805 vs fixed80 2.017851 vs persistence 4.213857 mcm/d)
and Aasta's single v8 pair remain separately labelled. Wider numerical coverage
is demonstrated; broad accuracy superiority remains unproven.

The proposed file contract is
`norway-maintenance-shadow-contract-v3-assumptions-research`. Additive
`assumption_scenarios_v9`, `routing_scenarios_v9` and `estimation_rule_v9` fields
leave original physical/estimated/fallback nulls untouched. No live consumer,
.state pointer, workbook, forecast or dashboard is changed. The national loss
and aggregate adjustment remain null.

Validation: 188 focused tests pass without skips/failures. Independent raw-hour
Oslo-day arithmetic reconciles all 720 daily scenario rows, notice allocations,
conversion/fixed80 identities and routing endpoints. Fourteen CSV exports,
five actual embedded interactive Plotly charts, tables, content and local links
agree. All 570 protected files, including v7/v8 evidence, operational code/data
and the Git index, remain unchanged. Existing timedelta deprecation warnings
remain. Final rendered visual inspection belongs to the analyst. Current
capability still ends August 2026 (78 days old at the pinned as-of); missing
September/October is not imputed. Historical evaluation is revised history,
not publication-vintage or real-time validation.

Recommendation: keep one common capability/availability engine with explicit
conversion and rerouting assumptions. Propose Njord only as a separately labelled
accounting scenario after matching its stream and observed-baseline timing.
Keep full sensitivities for Asgard/Kristin rather than replacing Excel with the
neutral point. Keep exits/transfers, including St Fergus, as route-risk indicators.
Next decision is analyst review of those scenarios and non-overlapping workbook
accounting; no operational adoption is authorised by this research result.

Restart from `norway.analysis.maintenance_assumptions_research`; the technical
review gives the mandated-interpreter replay, focused-test and verification
commands. Passed runs are preserved; replay into a new flat run with the two
saved historical/protocol inputs. Source modules/tests are under norway/analysis
and norway/tests, never outputs. Branch:
`research/norway-maintenance-assumptions-v9-20261117`; HEAD
`c1416a14fceeee9944411be3be2ab0f9afaa4f60`. No commit or push; all pre-existing
staged, modified, deleted and untracked work is preserved.


## 18 November 2026: maintenance forecast accounting v10

Research accounting milestone; no methodology adoption or live integration.
Evidence: [technical review](../outputs/norway_review/maintenance-accounting_20261118-v10/review.md),
[interactive report](../outputs/norway_review/maintenance-accounting_20261118-v10/report.html),
[authoritative results](../outputs/norway_review/maintenance-accounting_20261118-v10/results.json),
[accounting ledger](../outputs/norway_review/maintenance-accounting_20261118-v10/accounting-ledger.csv),
[notice intervals](../outputs/norway_review/maintenance-accounting_20261118-v10/notice-accounting.csv),
[verification](../outputs/norway_review/maintenance-accounting_20261118-v10/verification.json).

The experiment preserves v9's estimator, references, alpha scenarios, routing,
physical classifications and all 33 nodes/26 notices. It traces sixteen direct
workbook deductions, Troll's regression, aggregate exclusions and the repeated
EB subtraction through the real November row 466. HN reproduces 324.0589122914134
mcm/d; HP 328.02 is a frozen actual cache. The registered frozen dashboard has
six Tracking dates and no complete outlook. A separate older export reproduces
319.75558886903303 with eleven actual dates; it is not mixed into the current
workbook reference. The accepted pilot actual capture contains fifteen contiguous
dates through 15 November, MTD 328.4286666666667. V9's calendar-only sixteen-date
schedule diagnostic is not used as actual coverage. No new retrieval is claimed.

A: replace compatible monthly deduction inputs exactly once, retaining Excel
gross assumptions, manual terms, clipping and original aggregate formulas.
Dvalin changes HN by +0.103399538, Ormen Lange by zero and Visund by +0.013127315.
Joint hypothetical HN is 324.175439144, a +0.116526852 mcm/d change. Dvalin retains
its supported classification; Ormen Lange/Visund remain conditional. Capability
is not substituted for gross production. Visund's daily clipping diagnostic is
0.073333333 mcm/d above its monthly net formula, so a redistributed deduction
calendar is not presented as an authoritative daily Excel forecast.

B: the existing monthly-review equation is observed MTD continuation plus signed
changes in maintenance conditions and future unplanned risk. Using fifteen
observed and fifteen future dates, the same non-overlapping three-stream subset
contributes -1.792227777 mcm/d: Dvalin -0.176600462, Ormen Lange zero and Visund
-1.615627315. This gives 326.636438889 before future unplanned maintenance, or
+2.577526598 versus HN before that unknown component. No saved matching-horizon
unplanned sample is available; the older nineteen-day risk is not reused or
assigned zero. Complete outlook, adjustment target and unexplained residual
remain null. A and B are alternative bases and are never added.

Nyhamna is incremental only and zero under the retained conditional feed mapping.
Oseberg's group cannot replace its licence deduction; Troll retains regression.
Asgard/Kristin/Njord retain complete-group alpha=1 and 0.9/1.0/1.1/1.2 sensitivities,
not field allocations. Njord's elapsed event implies recovery timing, not a new
whole-month future deduction. Asgard gas lift and shared facilities remain overlap
warnings. St Fergus/Dornum remain route items, with no national production total.
The field-marketed-to-pipeline-actual timing approximation is explicit and conditional.

Implementation: pure accounting helpers in norway/analysis/maintenance_accounting.py;
pinned loading/workbook traces, research orchestration, rendering and independent
verification are separate adjacent modules. Existing physical and forecast engines
are called unchanged. No new dependencies, operational source writes, workbook,
forecast, field-selection or dashboard edits. Regression evidence records 284
passed tests plus 20 subtests and three existing private-Halten-fixture skips;
final v10 focused rerun has 34 passes. The final verification/offline receipts
record raw-XLSX checks, byte-identical offline reports/CSV replay, chart/table
reconciliation and pre-existing file/HEAD/index protection. Existing timedelta
deprecation warnings remain; analyst performs final visual acceptance.

Next decision: review the three compatible hypothetical substitutions and partial
MTD accounting boundary. Obtain matching-cutoff future-unplanned evidence through
the existing approved path, and resolve group allocation/physical timing before a
complete alternative outlook. Read-only partial presentation is technically
prepared but still requires review/authorisation; dashboard integration and
operational adoption are not performed. Do not mark the proposed accounting
method or output interface as accepted.

Restart: norway.analysis.maintenance_accounting_research; replay and verification
commands are in the technical review. Branch research/norway-maintenance-accounting-v10-20261118;
HEAD c1416a14fceeee9944411be3be2ab0f9afaa4f60. No commit or push. All pre-existing
staged, modified, deleted and untracked work remains outside this task's ownership.


## 18 November 2026 - v11 authoritative backend proposal

Research/backend verification complete; operational replacement and a Maintenance
page remain subject to analyst approval. Evidence:
[review](../outputs/norway_review/maintenance-backend_20261118-v11/review.md),
[report](../outputs/norway_review/maintenance-backend_20261118-v11/report.html),
[results](../outputs/norway_review/maintenance-backend_20261118-v11/results.json),
[stream ledger](../outputs/norway_review/maintenance-backend_20261118-v11/stream-accounting.csv),
[verification](../outputs/norway_review/maintenance-backend_20261118-v11/verification.json).

The backend reuses the existing physical/interval/conversion/network engines,
with optional interval evidence leaving default outputs unchanged. Pure accounting
is in norway/maintenance_backend.py; norway/maintenance_waterfall.py calls the
existing monthly review with the replacement known profile once. Neither is wired
to operational consumers. All 33 nodes and 26 notices remain visible.

Exact v10 regressions retain +0.11652685244922001 full-month substitution,
-1.7922277771804063 three-node timing and fifteen actual dates through 15 November.
These are alternative accounting bases. Proposed conditional MTD additions are
Oseberg group +2.6358354838709674 and Troll +0.03302467037890421 on distinct streams.
With the original streams and zero incremental Nyhamna, the subset contributes
+0.8766323770694658 mcm/d. Its 329.30529904373617 MTD-continuation subtotal is before
future unknown and unresolved effects, not a national forecast. Oseberg cannot
replace the licence deduction; Troll regression is preserved. This inclusion is
a proposal, not approved methodology.

National planned bar, target, residual and outlook remain null. Asgard/Kristin/Njord
lack joint corridor/gas-lift attribution; St Fergus lacks alternative-route and
upstream-production attribution. The matching fifteen-day future-unknown allowance
is unavailable. Scheduled/known-unplanned categories share already-merged losses
for bookkeeping, not causal inference. Other waterfall components are unchanged.
Future months require a dated compatible baseline and effective embedded losses;
no actual December baseline/schedule exists. Strict annual P90, the Oseberg-only
exception and alpha=1 plus inherited sensitivities remain research assumptions.
No retrieval is claimed; references end August, September/October missing.

325 tests and 20 subtests passed; three inherited private-Halten-fixture skips.
Existing timedelta warnings remain. Independent verification passed for 5,412
intervals, offline byte-exact CSV/report replay, 14 CSVs, four interactive chart
specifications and links. 2,453 pre-existing files remain unchanged; only two
intended backward-compatible source extensions differ. HEAD/index preserved.
Final visual acceptance belongs to the analyst.

Next: review Oseberg/Troll timing and rich-corridor/export attribution; obtain the
matching-cutoff future-unknown evidence. No complete operational replacement is
ready. Restart: norway.analysis.maintenance_backend_research and
norway.analysis.verify_maintenance_backend (commands in review).
Branch research/norway-maintenance-backend-v11-20261118; HEAD
c1416a14fceeee9944411be3be2ab0f9afaa4f60. No commit or push; pre-existing work preserved.

## 18 November 2026 - completed Production maintenance waterfall

The latest task explicitly authorises the backend-to-dashboard decision-support
workflow. This completes the existing implementation milestone, superseding the
earlier no-integration boundary for the Production view. It does not approve an
automatic workbook revision, publish a forecast, or build a dedicated Maintenance
page. The six-component waterfall and field scenario controls are preserved.

Evidence:
[review](../outputs/norway_review/maintenance-workflow_20261118/review.md),
[interactive report](../outputs/norway_review/maintenance-workflow_20261118/report.html),
[results](../outputs/norway_review/maintenance-workflow_20261118/results.json),
[verification](../outputs/norway_review/maintenance-workflow_20261118/verification.json),
[offline replay](../outputs/norway_review/maintenance-workflow_20261118/offline-replay.json).

Fresh approved actuals retrieval advanced the complete cutoff to **17 November**:
MTD **327.853529412 mcm/d**, versus unchanged workbook HN **324.058912291**.
Current deviation **+3.794617120**, known-maintenance timing **+1.778744252**,
future unknown allowance **-0.390993056**: conditional full-month outlook
**329.241280608**, target/residual before selected fields **+5.182368317**.
The remaining horizon is thirteen dates, not calendar days since retrieval.
Analyst field changes reduce the residual once and leave the physical outlook
unchanged. Select/edit/remove/reset/navigation are verified in AppTest.

The single interval engine now uses maintenance-free workbook production as Q
where a complete group can be established. Separate deductions and Troll's active
regression maintenance term are neutralised through existing formula paths,
preserving non-maintenance caps, manual inputs and depletion. Historical P90 is
retained independently; Oseberg alone retains its authorised incomplete-window
exception because workbook group coverage is incomplete. No new fitting or
holdout scoring is performed.

All 33 points and 26 current notices remain visible. Eight disjoint own-production
groups plus incremental Nyhamna enter the declared central scenario. Asgard,
Kristin and Njord use the existing alpha=1 assumption and sensitivity grid.
Induced gas-lift/corridor losses and export attribution remain material separate
risks, not certified zero effects. St Fergus and Dornum remain routing items.
No validated additive national maintenance-loss total is claimed. Unsupported
new production restrictions or missing unknown-outage evidence remain null and
prevent a falsely complete outlook.

All 21 production retrievals succeeded with unchanged returned points/latest
August observations; September/October capability observations remain missing.
Gassco retrieval succeeded, retaining dismissed/revised states and the full
elapsed/future month. Normalised active notice capacity states match v11.
The exact thirteen-day historical unknown-outage refresh succeeded; the existing
same-month Mean and 50% loss conversion are retained. A deterministic same-season
daily-exposure fallback is tested but not used in this capture. Registered current
workbook bytes match the pinned snapshots and predate the refreshed actuals and
notices; retrieval and publication dates are not conflated.

Focused suite: **320 passed and 21 subtests**, no failures or skips; inherited
pandas/timedelta warnings remain. The verification receipt records independent
checks of 2,291 physical intervals, 720 network intervals, 15 CSV exports, four
interactive charts, source hashes, waterfall/residual arithmetic, byte-identical
network-blocked replay, and preservation against 4,492 pre-existing files.
Only intended task source/docs differ; all protected data, earlier outputs,
workbooks, original .state, HEAD and index are unchanged. Final rendered visual
acceptance remains with the user; no browser/screenshots/PDF were used.

Exact v10 +0.11652685244922001 substitution, -1.7922277771804063 three-node
timing and fifteen-date cutoff remain regression evidence. V11 reproduces
exactly excluding creation timestamp. Its original P90 subset +0.876632377 is
not added to this waterfall. On the original same fifteen dates/notices, the new
workbook-reference expanded scenario is +1.692847054; the source/reference/scope
changes and advanced actual cutoff explain the fresh +1.778744252 result.

Restart: open `launch_norway_review.cmd`; backend boundaries are
`maintenance_workflow.calculate` and `maintenance_waterfall.workflow_review`,
loaded by `maintenance_loading.workflow_context`. Evidence replay:
`../.envs/env1.0/python.exe -X utf8 -B -m norway.analysis.maintenance_workflow_run replay --output <new empty folder>`;
verification: `-m norway.analysis.verify_maintenance_workflow` using the same
interpreter. Contract/model guide now distinguish the active workflow from
preserved research definitions. Next action: analyst review of the qualified
outlook and any manual Excel changes; no automatic application/persistence.

Git: `feature/norway-maintenance-waterfall-20261118`, HEAD
`c1416a14fceeee9944411be3be2ab0f9afaa4f60`. No commit, push, staging or upstream
change. Extensive pre-existing staged/unstaged/untracked work remains preserved.
