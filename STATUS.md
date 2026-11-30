# Status — Norway Review Dashboard

Updated 27 November 2026. Branch `fix/norway-independent-adjustments`. All changes are
uncommitted and unpushed, and the pre-existing staged index is preserved. File watching
is disabled, so restart the dashboard process to load the changed modules.

## Robust maintenance adjustment (27 Nov) — implemented

The 27 Nov blocker is resolved under the authorised rules below. No other
methodology or aggregation policy changed. An offline replay of the latest
capture through the real dashboard code gives a complete adjustment:

| Latest capture (27 Nov 10:43 UTC; actuals to 26 Nov; workbook `315b8e26…`) | mcm/d |
|---|---|
| Workbook forecast / Actual MTD | 322.559 / 323.363 |
| Adjustment target vs workbook | **+1.815** (+1.814801) |
| Conditional outlook | **324.374** (324.374020) |
| Notice losses (monthly average) | 378 r1: 0.183; 379 r3: 0.610; 380 r2: 0.423 |
| Troll 16 mcm/d sensitivity (target) | +0.0045 |
| Uncertain duration, to month end (target): Sleipner 379 / Dvalin 170-A | −0.762 / −1.02 |

These match option B of the earlier decision table exactly. Restart the
dashboard to load the change; `WORKFLOW_CONTEXT_VERSION` is now
`physical-workflow-7`, so sessions recalculate.

### Accepted decisions as implemented

1. **Sleipner duration-only revisions (no new revision entry).**
   - `REVIEWED_D7A` entries are now event anchors.
   - A Sleipner restriction keeps D7A when its event is reviewed, its revision
     is not earlier than the reviewed one, and its start and constant
     technical/unavailable/available capacities match the anchor.
   - The end may differ; the interval engine recalculates the loss from the
     notified hours.
   - A different start, a capacity change, an earlier revision, a new event or
     a missing series still blocks. The warning names the change.
   - The all-or-nothing rule across Sleipner restrictions is unchanged.
2. **Uncertain duration is preserved, not resolved.**
   - For an active admitted notice whose remark says "uncertain duration",
     `input_sensitivities` gives the monthly-loss and target change if the
     same restriction continued to month end. Every other stream is held fixed.
   - The central value keeps the notified end.
3. **Workbook reference.**
   - The D7A reference is the current workbook's seven-feed total, found by
     field name. The equality check against 14.681454 is removed.
   - `d7a_reference_issues` requires each feed to be present and to be a
     finite, non-negative mcm/d rate for the month, from a distinct column,
     entering the national aggregate exactly once.
   - Verified in both workbooks: all seven feeds have coefficient 1.
   - Eirin is GT466 in the 27 Nov workbook (GR466 before). It is
     `INDEX('Depletion Profiles'!…)*GT$12`, with depletion factor 0.510858 ×
     GT12 2.0 = 1.021715, reproduced exactly. It has no maintenance term,
     unit mcm/d.
   - Reference 14.265169 (was 14.681454). The other six feeds are unchanged.
   - The Sleipner loss is unaffected: 7.1 available is below both references.
4. **Troll 2026-380 rev. 002 (this notice only).**
   - `PROVISIONAL_CAPACITY` admits exactly C 137.3 / A 121.3 / U 17.0 with
     aligned hourly series in mcm/d. The central basis is the notified
     U = 17 (A = 120.3).
   - The notice is flagged "Provisional: source capacity identity
     inconsistent". The 16 ≠ 17 warning is kept in the notice, the
     assumptions and a Production/Maintenance caption.
   - The 16 mcm/d sensitivity is computed by the same engine.
   - Other identity failures, or changed values, stay unresolved. There is no
     larger-loss rule.

### Troll: from a 1 mcm/d discrepancy to +0.0045 in the outlook

1. **Notice window.** It runs 26 Nov 05:00 to 27 Nov 05:00 UTC, which is
   06:00 to 06:00 Oslo. Of the 24 restricted hours, 18 fall on 26 Nov and 6 on
   27 Nov.
2. **Engine loss.** Troll's workbook reference is Q = 132.98 mcm/d, below
   C = 137.3. The engine loss is min(Q, C) − min(Q, A): 12.68 at U = 17 and
   11.68 at U = 16. The difference is exactly 1 mcm/d per restricted hour.
3. **Daily profile differences.** These are 18/24 = 0.75 on 26 Nov and
   6/24 = 0.25 on 27 Nov. The raw monthly average difference is
   1/30 = **0.0333**.
4. **What the outlook adds.** Actuals run to 26 Nov, so 26 Nov is an
   observed day: its loss is already inside the measured MTD. The outlook
   adds only `delta_known = Σ_remaining(elapsed_rate − loss_day) / 30`, so
   both terms shift with U:
   - `elapsed_rate` (mean loss over the 26 observed days) rises by
     0.75/26 = 0.0288. This is credited to each of the 4 remaining days.
   - The 27 Nov loss rises by 0.25.
5. **Result.** Δ delta_known = (4 × 0.0288 − 0.25)/30 = **−0.0045**. Using 17
   rather than 16 lowers the target and outlook by about 0.0045 mcm/d.
   Equivalently, 16 raises them by +0.00449, which is the reported
   sensitivity.

In short, most of the extra loss falls on an observed day. That day already
appears in the actuals, and the remaining days are scored against an
elapsed average that already includes it.

### Recommended uncertainty classes

The classes are documented in `docs/maintenance-shadow-contract.md` (input
uncertainty classes):

| Class | Treatment | National adjustment |
|---|---|---|
| **Routine** | Resolved automatically under the accepted method and disclosed: duration-only revisions, identical reissues, validated workbook references. | Shown |
| **Quantifiable inconsistency** | Central value plus bounded sensitivity, with the warning kept: e.g. 2026-380, uncertain duration. | Shown, labelled provisional, with the target sensitivity |
| **Genuinely unresolved** | Unknown stream, start/capacity change outside scope, misaligned/incomplete triplet, feed outside the aggregate, other identity failures. | Withheld (never zero) |

Each source inconsistency still needs a per-notice decision. A general rule
(e.g. a tolerance for a constant identity gap) is a methodology choice not
made here.

### Verification

Offline, read-only checks: `read_policy(False)`, nothing saved, `.state`
untouched.

- **Approved 23 Nov capture.** The result is unchanged. Reference
  14.681454, complete, known +2.371491.
- **26 Nov follow-up (379 rev. 002).** Unchanged: 378 0.1833 and 379 0.4067,
  with no duration flag.
- **Latest 27 Nov capture.** Results as in the table above. The adjustment is
  complete, with no unresolved inputs and no dashboard exceptions.
- **Synthetic cases in `test_maintenance_workflow.py`:**
  - rev. 003 (+24 h, loss 18.3/30);
  - further revisions of +72 h and +192 h. The latter is clipped at the Oslo
    month end, and no bound is reported once the restriction reaches month
    end;
  - an overlapping duration revision of 378, counted once at min-available;
  - the updated workbook reference;
  - invalid references (unit, month, negative, shared column, counted twice);
  - Troll 2026-380 central and sensitivity;
  - other identity failures (U 18, A 120, another event) and misaligned
    hours, which stay unresolved;
  - a start shift, a capacity change, an earlier revision and an unreviewed
    event, which still block.

**Full Norway suite after this change (27 Nov): 904 passed, 22 skipped, 75 subtests
passed, 0 failed** (22 min), with the mandated interpreter and
`-W ignore::DeprecationWarning -p no:cacheprovider`. That is 13 more passing
tests than before: the new D7A, reference, Troll and caption regressions.

### Remaining limitations

- The D7A meter and gas-volume attribution remain conditional.
- The uncertain-duration bound for a Nyhamna feed (Dvalin 2026-170-A) covers
  that feed's own stream only. The incremental plant loss is not recomputed
  for it.
- `PROVISIONAL_CAPACITY` is per-notice and value-specific. A re-revision
  with identical values keeps the provisional basis. A corrected
  (consistent) notice calculates normally. Changed inconsistent values
  become unresolved.
- No browser rendering was checked; see the manual checks below.

## Earlier 27 Nov blocker diagnosis (superseded by the decisions above)

Three inputs blocked the adjustment:

- Sleipner 2026-379 rev. 003 (end +24 h);
- Troll 2026-380 (C − A = 16 ≠ U = 17);
- the 27 Nov workbook's D7A reference (14.265169 vs approved 14.681454).

### Implementation defect fixed

The warning did not name the actual unresolved change, contrary to the 26 Nov
requirement that "the warning identifies the actual unresolved input". It also joined
reasons as ".;". Both are fixed. These changes are diagnostic text only; no gate,
methodology or aggregation changed.

- `maintenance_workflow.d7a_scope_differences` names the revision, interval,
  capacity and reference differences from the reviewed scope.
  `capacity_detail` states the failed C − A = U values. The reviewed D7A scope moved
  to the module constant `REVIEWED_D7A` with the same values.
- `production_page.unresolved_sentences` joins the blocker reasons as sentences.
- Regression tests in `test_maintenance_workflow.py` cover:
  - an extended revision that blocks and names the end change;
  - a changed workbook feed reference that is named with both values;
  - a capacity identity failure that names the inconsistent values.
- `test_production_layout.py` covers the sentence join.

## Reliability and correctness review (27 Nov)

- **Test fixture.** `outputs/norway_review/norway-2026-11_2026-11-12_09-15.json` was
  restored from the user's Downloads. Its hash matches the recorded value, and it
  clears the 12 missing-fixture errors. No data was fabricated or substituted.
- **Bridge `target_mcm_d` None and −0.564.**
  - The None target is genuine. The 9 Nov replay has no notice capture for its 6 Nov
    cutoff, so the bridge correctly shows "unavailable".
  - The −0.564 came from the superseded pre-workflow bridge.
  - Tests now assert the unavailable state rather than forcing reconciliation.
- **Replay harness isolation (genuine defect).**
  - `tests/production_ui_replay.py` used today's notices for a 9 Nov replay. It also
    wrote zero-notice entries into the live `.state/workflow_cache`: `11439018…` and
    `ce73013d…` on 27 Nov.
  - The harness now pins notices to the capture cutoff (`manual_override`) and runs
    under the offline read policy.
  - The two leaked entries are content-keyed and harmless. They were left in place
    under the `.state` rule. Deleting them is safe if you want to.
- **Outdated presentation assertions, updated to the accepted 26 Nov simplification:**
  - per-field headline lines were replaced by a sum check;
  - lazy technical-details expanders are opened before reading JSON;
  - Flows navigation was removed;
  - "Retry maintenance forecast" replaces "Refresh maintenance";
  - "Fill remainder" is asserted disabled;
  - the paired chart height is 340 px.
- **Maintenance page:** the notice table has a Notice column (event + revision). The
  D7A assumption captions name every covered notice once.

## Test results

**Full Norway suite (`norway/tests`, 27 Nov): 891 passed, 22 skipped, 75 subtests
passed, 0 failed, 0 errors** (1 h 38 min under host load). It ran with the mandated
interpreter, `-W ignore::DeprecationWarning -p no:cacheprovider`. `git diff --check`
is clean.

Before this work, the suite had 13 failures beyond the 5 known ones. Each was
compared against an exported `HEAD` copy (since deleted):

- 7 also fail at `HEAD`.
- 4 regressed only through the uncommitted 26 Nov redesign.
- 2 depend on fixtures that are skipped at `HEAD`.

None was a runtime defect. Each assertion was updated to the accepted behaviour, with a
comment:

| Test | Cause | Update |
|---|---|---|
| `test_balancing_workflow` ×4 | The chart became three floating bars; the six-step values moved to `meta['review_steps']`. The frozen 4 Nov test charted the stored bridge, which omits outlooks by design (`production_actuals.attach`), while the dashboard charts the live `production_outlook`. | Assert the selected bar, residual, final level and step measures through the chart `meta`. The excluded-risk note is checked via `maintenance_status`. The frozen target is checked via `monthly_review_steps`. |
| `test_workflow_visuals` / `test_daily_maintenance` layered chart | The fixed 224 px area with no autoexpand was retired in the 26 Nov sizing. | The plot area is now 248 px (340 − 16 − 76), consistent with `test_dashboard`. |
| `test_field_evidence_ui` ×3 | Technical details are lazy (`field_evidence` expander). Optional balancing is headed "Optional allocation" (`case_ui.py:104`), as recorded in the docs. | Open the expander. Expect the heading that matches the role. |
| `test_screen_review` | The spec shows "Workbook with selected fields" when a selection changes the total; the required rate is navy at `HEAD` too. | Expect five traces. |
| `test_recovery_context` | The fixture lacked the workbook `sources` that every calculated bundle has (recorded in the docs). | Add sources. |
| `test_maintenance_residual` live horizon | The new `field_actuals.context` read was not isolated, so it hit a placeholder state path. | Stub it. Assert that navigation never forces a field refresh. |

Earlier in the same task:

- `test_maintenance_workflow`: 36/36, including the 3 new blocker regressions.
- Affected presentation and AppTest modules: 80 passed, 1 skipped.
- Offline verification against the live 27 Nov 10:43 UTC capture reproduces the
  warning: it names rev. 003's end change, the 14.265169 reference and Troll's
  16 ≠ 17. No cache was written.

## Limitations and manual checks

- No browser rendering was checked. After a restart, please check:
  - the Production headline;
  - the absence of the "Monthly adjustment unavailable" warning;
  - the provisional, revised-duration and uncertain-duration captions on the
    Production and Maintenance pages;
  - the Maintenance Notice column;
  - the header vintage.
- Two zero-notice cache entries leaked by the old replay harness remain in `.state`
  (see above).
- Earlier limitations still apply:
  - `.state/workflow_cache` has no pruning, and adds about 2.5 MB per capture;
  - the field analysis is the slowest remaining stage (about 5 s cold).

## Next action

Restart the dashboard and check the Production headline: target about +1.81 and
outlook about 324.37 for the 27 Nov capture. Also check the four new captions:
the D7A coverage line, 379's revised end, 379's uncertain duration and Troll's
provisional 17 mcm/d with the +0.0045 sensitivity. Then decide whether to
adopt a general rule for quantifiable source inconsistencies, which is
currently per-notice only.
