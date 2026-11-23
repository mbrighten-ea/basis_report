# Norwegian production: field-method guide

Active Production methodology: [Norway dashboard specification](NORWAY_DASHBOARD_SPEC.md). It supersedes earlier dated-calendar review calculations below; historical evidence remains unchanged.

**Recorded:** 29 October 2026; implementation status updated 30 October 2026.
**Design authority:** See the canonical implementation decision linked below. Numerical scenarios remain conditional until reviewed.
**Implementation status:** Sole active construction-aware engine in field_construction.py, case_review.py, field_maintenance.py, field_case_adapter.py, field_allocation.py and field_scenarios.py. The legacy engine and selector are retired. Canonical authority: [Norwegian review decision](norwegian-review.md#case-based-field-review-decision--29-october-2026).

## 1. Purpose and authoritative records

Preserve what we learn about each field so that weekly adjustment reviews and later forecast development do not repeatedly rediscover it. Keep stable method knowledge separate from dated observations, proposed experiments and confirmed defects.

Use the existing records rather than duplicate them:

- `field_audit.csv`: generated, snapshot-specific formula and construction evidence.
- `field_review.csv`: generated all-component classification and diagnostic questions.
- `REPORT.md`: evidence and limitations of the 29 October audit.
- `DESIGN_AND_TESTS.md`: proposed calculation sequence and acceptance cases.
- This guide: the meaning of the case families, field-specific cautions and maintenance of that knowledge.
- `FINDINGS_REGISTER.md`: defects, uncertainties and improvement opportunities, separately classified.

These files describe the supplied October workbook, SHA-256 `4a90b6e0a511e6cba6ddc1bfe263c4edbd29e31bff974319959b14d93e956d33`. They are not assertions that an updated workbook still uses the same formulas or values.

For repository integration, Codex should inspect the current documentation first. Merge into an existing equivalent guide/register where present; otherwise `docs/norwegian-field-methods.md` and `docs/norwegian-model-findings.md` are proposed destinations, not existing paths verified here. Record the accepted design once in the existing project decision record and link to it. Do not duplicate the full development playbook or create a new administrative workflow.

## 2. Organising principle

Use a common evidence and calculation sequence, but choose the comparisons according to the field's actual forecast construction and operating circumstances. Do not create one universal statistical target, or an unrelated hard-coded algorithm for every field name.

A review context has three independent classifications:

1. **Forecast construction:** annual net recurrence; explicit underlying rate minus maintenance; generic production-age profile; seasonal historical average; manual assumption; specialised model; unresolved custom formula.
2. **Operating behaviour:** commissioning/ramp-up; recent plateau; persistent decline; seasonal/swing operation; temporary restriction/recovery; structural change; sparse or conflicting evidence.
3. **Maintenance mechanism:** explicit current deduction; historical fallback; current schedule plus historical additions and manual offsets; implicit interruption in a net historical reference; generic template irregularity; unresolved treatment.

These are not mutually exclusive field labels. One field may be declining, use a prior-year reference and have an explicit current deduction. The code must reconcile those features rather than apply three independent additions for the same production gap.

Forecast construction and the active maintenance branch are evaluated for the selected reporting month. Operating behaviour is refreshed from dated observations and structural evidence. A field is not permanently labelled declining or recovering merely because it fitted that description in one review.

## 3. Shared case families

| Case | Comparisons to run | What must not happen |
|---|---|---|
| Prior-year net recurrence | Inspect the actual reference month, decline parameters, manual offsets and possible embedded interruption; compare with recent comparable operation. | Treat every low historical month as maintenance, or add a second full loss to an already net reference. |
| Explicit underlying rate minus maintenance | Reproduce both helpers and the active source branch; test the underlying operating reference and effective loss separately. | Infer that a low net forecast is wrong just because historical raw output is higher. |
| Generic age profile | Separate age factor, scale and manual additions; test isolated core dips and current lifecycle; compare recent level with ramp extrapolation. | Attribute a cohort-template dip to the field's own prior-year outage without evidence. |
| Historical seasonal average | Test comparable operating regimes and seasonality after allowing for trend; retain simple recent-level references. | Allow an older raw seasonal median to override persistent current decline silently. |
| Manual or bespoke growth forecast | Record the assumption, source and intended scope; compare evidence without silently deleting the override. | Treat an undocumented manual judgement as either a verified fact or an automatically removable error. |
| Capacity/annual-programme model | Inspect active regressors, compatible daily constraints, annual volumes and seasonal allocation. | Apply a generic recent median or infer a confidential annual permission as a verified limit. |
| Commissioning or scope conflict | Reconcile dates, new source fields, group membership, host throughput and target-aggregate inclusion before sizing. | Add omitted-looking volumes to both host and satellite, or manufacture a gas rate from total project resources. |
| Unknown construction | Preserve history, identify the unmapped formula and continue useful qualitative diagnostics. | Guess an executable mapping or block unrelated field reviews. |

Physical field facts may justify explicit field-specific configuration, such as a host relationship or special annual-programme treatment. Each such entry needs evidence, applicable dates and a reason. A name-based exception solely designed to obtain a preferred adjustment is not acceptable.

## 4. Initial field notes from the supplied audit

These are dated starting cases, not permanent recommendation rules. Exact values and source cells remain in the audit outputs.

| Field or group | Construction and evidence to retain | Diagnostic treatment | Reopening trigger / important caution |
|---|---|---|---|
| Aasta Hansteen | Explicit underlying helper minus maintenance; October deduction zero. The audited forecast follows decline from the prior-year helper. | Compare recent level/trend first; require evidence before returning to older seasonal output. The audit supports no historical-data-led uplift. | New compression, wells, verified recovery or a materially changed trend. Separate tie-back production from licence-field output. |
| Heidrun | Explicit underlying helper minus maintenance. October selects the current-source branch; the historical fallback is inactive. | Review the current loss assumption and underlying rate independently. | New schedule or formula branch. Do not repeat the earlier mistaken description of this deduction as prior-year fallback. |
| Halten Ost | Generic production-age profile plus a substantial existing manual addition. | Compare the core profile with adjacent core values while preserving their separate manual adjustments; compare recent operating level with ramp-up. | New actuals, changed profile, scale or offsets, and shared-facility evidence. The profile-repair case is conditional, not proof of outage contamination. |
| Ormen Lange | Underlying helper minus a deduction combining maintenance additions and a manual offset. | Reconcile the full effective deduction, then test the underlying rate. | Changes to additions, offsets, compression/regime or schedule. Never release the same allowance twice. |
| Skarv | Underlying helper already contains a negative manual adjustment. | Review the reason for that adjustment separately from recent level and satellite commissioning. | Updated analyst rationale or satellite mapping. Do not put all host/satellite changes into the original field. |
| Skarv satellites | The audit found a start-date/source-production conflict. | Resolve commissioning and source/group mapping before fitting a ramp or proposing gas volumes. | Corrected start date or scope. Field output and host throughput must remain distinct. |
| Gina Krog / Eirin | Audit flags a projected helper detached from field actuals and a host/satellite scope question. | Check source scope and helper re-anchoring before quantifying any correction; permit downward investigations despite a positive national residual. | Scope reconciliation or new helper/actual evidence. Current evidence is not proof of the size of an October cut. |
| Norne / Verdande | Very low underlying Norne helper and separate missing historical component issue. | Test helper anchoring and field/host coverage. | Updated mappings or source observations. Do not substitute facility output for field actuals. |
| Fram | Existing positive manual addition; audited recent actuals/trend do not independently support another generic uplift. | Check whether the earlier correction remains appropriate and investigate genuine recovery evidence. | Operating recovery or shared-facility change. A historical maximum does not establish current deliverability. |
| Duva / Njord | Existing manual additions already re-anchor the forecast substantially. | Evaluate the already-adjusted baseline, not the unadjusted core. | Material new field evidence or altered manual assumptions. |
| Kvitebjorn | Audited forecast is broadly consistent with recent comparable observations. | Retain no-change as a substantive conclusion; allow new contrary evidence to reopen. | Changed trend, outages, wells or scope. |
| Vega / Gudrun | Reference-window or seasonal sensitivity matters. | Compare reasonable references and keep balancing-only flexibility distinct from an independently supported correction. | New comparable data or robust same-direction evidence. |
| Troll | Special active technical-capacity/maintenance model and separate annual-volume considerations. | Preserve bespoke treatment; check active inputs and day-weighted annual accounting. | Changed technical capacity, approved programme, active model or maintenance. Do not treat nearby unused spreadsheet columns as active drivers. |
| Symra / Eirin / Verdande | Raw observations and model start/history treatment require reconciliation. | Run commissioning and source-coverage checks before normal statistical screening. | Verified mapping and date corrections. |
| Sindre / Aerfugl Nord | Sparse/stale or zero-versus-positive-source questions. | Check observation coverage and lifecycle; keep missing and zero distinct. | New reliable observations or operating-status evidence. |
| Gjoa / Visund Sor | Custom manual-growth formula / missing component respectively in the audit. | Use an explicit reviewed calculation adapter for the former and a mapping investigation for the latter. | Changed formula or populated component. Do not silently assign an unrelated family. |

Source: `REPORT.md` sections 3-6 and 8; `field_audit.csv`; `field_review.csv`. Operator and regulator references remain in the original diagnostic recommendation's `EXTERNAL_EVIDENCE.md`. No new external verification was performed when preparing this guide.

## 5. What a durable field record needs

Extend the existing field evidence object or registry; do not create a parallel database solely for this purpose. A small readable mapping or configuration file is sufficient for genuinely curated facts, if the repository lacks one.

Separate three layers:

- **Curated context:** identity/group scope, infrastructure relationships, special methodology, dated structural evidence, analyst rationale and approved exceptions. Include source, applicable date interval, confidence and review trigger.
- **Generated snapshot evidence:** workbook hash, reporting month, source/as-of dates, actual boundary/quality, active formula branch, maintenance treatment, current manual offsets, relevant diagnostics and simulator mapping. Recompute when dependencies change.
- **Decision/evaluation result:** supported explanations, counter-evidence, selected central and conditional cases, suggested change, review range, execution status and reproducible calculation record. It is not a permanent field fact.

An analyst note should record exactly what was learned, why, when it applies and what would invalidate it. 'A matching maintenance notice is not a proven binding constraint' is a reusable principle. 'Always increase Halten' is not.

## 6. Decision outputs and common safeguards

For every relevant field, follow: identify scope; reproduce the baseline; select relevant tests; reconcile maintenance; compare coherent alternatives; check constraints; calculate the combined effect.

Preserve separate outputs for:

- Independent suggested change, including a supported zero or an unestablished value.
- Conditional upper/lower review scenarios, with assumptions.
- Balancing-only opportunities where sensible flexibility exists but no unique field correction is justified.
- Executable input range and mapping.
- Physical maximum only when compatible evidence establishes it.

The national residual must not determine an independent field target. It can inform which cases are worth examining and show the result of the analyst's selected recommendation. Missing evidence is not zero headroom. Conversely, a valid workbook control is not proof of physical availability.

## 7. Refresh, reproducibility and tests

A fresh workbook refreshes values and active branches; it does not silently overwrite curated facts or clear unresolved findings. Changes in formula family, startup timing, group membership, source definitions or relevant external evidence must trigger targeted reclassification. Old snapshots remain immutable.

A test should name the behaviour being protected and the evidence that motivated it. Generalise the material cases: Aasta-like decline versus older seasonality; Heidrun-like active-source versus inactive fallback; Halten-like core dip with unequal manual offsets; Ormen-like already-offset additions; and host/satellite coverage.

Do not encode a field name and desired answer as the only test. Test the inverse case, relevant missing-data cases, changes in reporting month, and invariance to the national residual. Link a fixed defect to its regression test. Do not assert predictive improvement merely because case tests pass.

## 8. Repository implementation boundary

This guide records the accepted design direction. The sole-engine workflow is authorised. Numerical operating assumptions and physical deliverability still need the evidence and review described above. Reuse existing modules and simple domain functions rather than a rule language, scoring framework or class hierarchy.

No extra Reviews-page requirements or manual weekly logging are needed. Relevant context can appear on Fields; the durable guide and separate findings register live in project documentation. Original workbook inputs, maintenance/conversion defaults, protected historical reviews and simulator safeguards remain unchanged.

## Current adjustment workbench

Historical evidence ranges describe net marketed gas. Current explicit deductions
are assessed separately from underlying rates; a raw net history range is not a
gross deliverability range. Heidrun/Kristin and Ormen Lange/Dvalin range regressions
are in `norway/tests/test_current_field_evidence.py`. No band is expanded merely to
make the workbook appear supported. Normalisation needs explicit matched lost gas.

Named possible scenarios identify the replaced assumption and opposing evidence.
A profile-core repair holds the field's own scale and current offset once; an
operating allocation is an explicit one-month manual assumption, not a new depletion
trajectory. A coherent correction remains whole. A separately justified continuous
case may be partially allocated. Ranking reasons and exact simulation results are
exported for all components, including no-change and unresolved fields.

Suitability is lexicographic, without weighted scores or confidence probabilities.
Full cases that do not fit remain inspectable; the rank shown for an allocated
field belongs to the case actually allocated. Fields distinguishes the independent
case, recommendation forecast and selected session profile. Unticked manual values remain
remembered but are not shown as applied. Field source/period/maintenance/calculation
context changes retain earlier drafts separately and start with no selected changes.

Source version and timing, gross/net reconciliation, manual-once, shared constraints,
nonlinear exact allocation, exclusions, pinned Fill remainder and session isolation
are exercised by `test_field_allocation.py`, `test_case_catalogue.py`,
`test_case_integration.py`, `test_candidate_feasibility.py` and `test_workbench_state.py`.


## Current MTD and recovery review (30 October 2026)

The original workbook remains the baseline. September is an estimated actual
where the source has no reported field gas. At most the latest two completed
calendar months enter the effective operating series; reporting-month values
remain forecasts. Original values, formulas and source types are retained.
Annual recurrence is labelled a carried-forward formula, not an independent
confirmation of an outage. Constant analyst inputs have unknown revision times;
profile/maintenance estimates retain their model dependence. Reported sources
replace estimates in the effective series without changing historical reviews.

The operating trace compares reported-only references with references including
estimated actuals. It retains the workbook's field-specific production age,
active depletion parameters, profile, gross/net construction and manual offsets.
Recovery and delayed recovery are separate assumptions. Estimated recovery cannot
validate itself; planned outage ends do not establish restart. A supported
operator recovery update prevents an old reported low from driving a cut.

Fram: August weakness is not extended automatically. September's original
estimate is a recovery assumption; holding that estimate in October is a small
optional reduction. Troll C and Kollsnes are shared infrastructure. Troll-wide
notices cannot be converted into a Fram loss or identified as Troll C outages.
The available evidence does not establish the cause of August weakness.

Solveig: the operator's 29 October Q3 report describes recovery in the Eiga area
after its Q2 turnaround. It supports considering recovery, but its hydrocarbon
figures are not a monthly licence-field gas rate. Earlier low gas references do
not independently justify an October cut.

Draugen: the Q2 report planned September maintenance and power transmission
testing. Testing and the planned end do not confirm restart. September's
formula estimate is not an independent assessment of that outage. Delayed
recovery is an explicit optional sensitivity; the software bound can prevent
reaching its full analytical endpoint.

Vega and Njord retain their existing offsets. They are balancing alternatives
unless a separate error is established; estimated interruptions and host limits
are counter-evidence. Heidrun's current direct manual value is not described as
an old gross-minus-maintenance construction. Ormen Lange, Kristin and Dvalin
keep their active deductions and offsets once. Aasta Hansteen retains an already
declining workbook profile. Halten Øst's profile-factor sensitivity preserves its
current manual addition and remains subject to shared-facility uncertainty.

Each directional case records its unbounded rate, operating limit, software
endpoint, shared restriction and actual limiting factor. A software continuity
bound is not production evidence. Specific assumptions precede optional balancing
flexibility. Named outer sensitivities are separate from a stronger case's scope.
The existing joint simulator verifies every allocation, including partial final
amounts, nonlinear response and bounded alternative searches. An exact target
fill is a scenario reconciliation, not validation of operating output.

Production edits **Your adjustment (mcm/d)**: the signed additional change to
the original full-month net field forecast. The calculated **Your forecast** is
read-only. An existing +0.50 stays included: entering -0.30 changes the verified
control to +0.20 when its mapping is additive. Nonlinear mappings are inverted
through the simulator within their existing bounds. Unticked entries stay in the
session as drafts and do not appear applied on Fields. Invalid applied entries
remain visible while the whole last valid scenario stays active.

New exports declare `signed-net-field-adjustment-v1`, the original baseline and
the signed input. Compatible old absolute drafts use their own original immutable
registration; a different baseline is rejected. Saved reviews are not rewritten.
The chart distinguishes Reported actuals, Estimated actuals and Forecast; selected
and recommended review-month values are separate markers. Later values retain
the workbook trajectory. External readings are explicit and bounded; navigation
and editing only replay captures.

## Recovery decisions and two-sided scenarios (2 November 2026)

The independent view now retains the reproduced workbook when no independent
error is established. A reasonable rebound towards the field's recent reported
operating level is tested separately from persistence of a completed-month
formula estimate. Dated, field-gas-scoped delayed restart, limited recovery or
structural cases, and compatible verified maintenance loss can still change the
central forecast. Planned outage ends and host capacity do not prove a restart
or a quantified field gas loss.

Formula persistence alone is not eligible to fill the national residual. It
remains an analyst sensitivity; automatic slower-recovery allocation requires
dated interruption context and reported weakness, without contradictory recovery
evidence. Recent reported variation may offer modest alternatives on both sides
when the baseline lies inside that range. These are optional operating scenarios,
not production limits. All downward paths use the same recovery eligibility test.

Each component retains target-independent upward and downward scenario endpoints,
the independent case endpoint where present, executable controls, verified
physical limits where known, and binding reasons. Missing remains distinct from
zero. Software safeguards can truncate a continuous scenario but never establish
physical capacity. Suitability discounts dependent estimates; overlapping trend
calculations cannot promote them into independent evidence. Joint allocation
still checks nonlinear and shared limits and reports its optional contribution
and remaining gap.

Fields uses four compact explanations and a dashed reported-to-estimated segment.
Review-month conditional ranges and broader software controls are separate;
coincident forecast markers share hover labels. Later months retain the workbook
trajectory. All source formulas, field variables, maintenance branches and
scenario calculations remain in Technical details and machine-readable exports.
This change used local dated evidence only; no new research or live retrieval.


## Calendar-matched national reconciliation (2 November 2026)

The active default redistributes the workbook monthly forecast using reproduced
net-field daily maintenance formulas. Sixteen direct formula paths and an
indirect Troll regression link are inspectable; overlapping facility and upstream
capacity series are not added. The daily national mean remains the unchanged
workbook forecast. Gross monthly profiles and existing manual terms stay fixed.
Actual days replace forecasts, and the operating deviation is measured against
the same workbook dates. The working default carries that deviation fully and
follows workbook-consistent known recovery; 0%, 50% and 100% sensitivities are
explicit assumptions, not restart confirmation or calibrated probabilities.

Known maintenance is separate from forecast additional maintenance in the main
bridge and exports. The latter retains the historical new-event capacity
estimator and an explicit provisional 50% production-loss assumption on remaining
dates only. Net-revision exposure is an alternative diagnostic, never a second
reserve. Unmatched site throughput/routing remains unresolved rather than zero.

For the registered November snapshot, calendar-matched 1–2 November expectation
is 322.878340 mcm/d against observed 323.500000. Under the working assumptions,
month end is 336.974909 mcm/d and the national adjustment target is -0.899265,
rather than the old -15.895098 MTD-continuation gap. These are conditional
arithmetic results, not an operationally validated production forecast.

Independent field judgements remain separate from directional alternatives and
the jointly simulated package. Credible optional cases have modest interior
suggestions even when not selected. P20/P80 variability cases are screened against
recent reported operating levels. Wider P10/P90 outliers remain investigative;
no universal percentage is treated as physical capacity. The field package is an
explanation/manual implementation of the national target, not an additional
production deduction from the conditional outlook. Excel remains untouched.

Task evidence and restart point: outputs/norway_review/calendar-reconciliation_20261102-01.
Branch feature/norway-field-workbench, base HEAD 37d46ef. No staging, commit or
push. The evidence ZIP records final checks, source identities and limitations.
