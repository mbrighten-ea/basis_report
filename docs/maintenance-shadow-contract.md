# Maintenance research-shadow contract v1

## Standalone maintenance model, provisional contract 0.1

Norway's standalone interface is `norway.maintenance_model.run_model`.
It calls the existing production maintenance engine with one retained notice
month and the parsed production workbook. Pass the actual rows, their existing
diagnostics and the retained forecast evidence together to include the
operational MTD review. Parsing, retrieval, asset topology and workbook
registration stay in existing Norway modules. Source interpretation, hours,
interval merger, binding loss, accounting and the future allowance retain
their accepted implementations. The exported JSON has no dashboard dependency.
See the [maintenance-model roadmap](maintenance-model/ROADMAP.md).

```python
import json
from pathlib import Path

from norway.maintenance_model import run_model, compare_vintages

earlier = run_model(earlier_snapshot, earlier_book, input_references=earlier_inputs)
later = run_model(later_snapshot, later_book, input_references=later_inputs)
revisions = compare_vintages(earlier, later)

# Downstream consumers can instead use the standard library alone.
bundle = json.loads(Path("outputs/norway_review/maintenance-foundation_20261124-verified/model.json").read_text(encoding="utf-8"))
latest = bundle["runs"][1]
assert latest["contract_version"] == "norway-maintenance-model-0.1"
daily_capacity = [r for r in latest["maintenance_capacity"]
                  if r["asset"] == "Dvalin" and r["grain"] == "day"]
```

Each run declares a contract version, engine version, UTC forecast origin,
origin kind, delivery month, day basis and input references. The replay
envelope adds a calculation ID and input and code hashes. Delivery intervals
are start-inclusive and end-exclusive. Read `forecast_origin` separately
from delivery dates, notice `published_at`, provider storage cut-off,
retrieval and workbook registration. In a retained-input replay the origin is
the notice capture's cut-off. Actuals have their own observation cut-off and
retrieval timestamp. A source upload or publication time
with no evidence remains unavailable. A replay of retained sources does not
claim the contract was issued at the source date. Archived provider storage
vintages describe what was stored at a cut-off. A future archived model
forecast should also retain its model issue timestamp and exact delivered rows.

| Dataset | Implemented values | Boundary and unsupported values |
| --- | --- | --- |
| `maintenance_capacity` | Day and month by canonical asset. Reference technical ceiling, announced unavailable and available capacity. Planned/unplanned shares when the binding interval classification is determinate. Archived provider aggregate appears as `provider_unavailable` at its original scope. | Technical capacity is the retained positive-notice reference where assessed. A verified capture with no active restriction can have zero announced unavailable and an unknown technical ceiling. Expected additions or signed forecast revisions and total expected unavailable capacity remain null by asset. |
| `physical_supply_impact` | Conditional maintenance-free Q where a physical calculation uses it. Known production loss by selected contribution, including incremental mapped fields and Nyhamna as applicable. Region key `NO:conditional-production` is a defined model scope. `quantified_subset_loss` retains the supported partial ledger when the whole declared scope is unresolved. | Nationally validated loss, aggregate maintenance-free throughput, dated future losses, total all-maintenance production loss and numeric delivery/rerouting effects remain unavailable. The optional `operational_review` carries the existing separately scoped future-period allowance and conditional MTD-continuation outlook. |
| `maintenance_revisions` | Join matching delivery intervals and statistics across origin pairs for the same delivery month and calendar. Preserve values, coverage and signed changes in rates and volumes. Notice history can identify a publication, a documented dismissal, a revised date or a changed notified range. Where book and notices both change, the replay includes a held-capture workbook sensitivity. | Aggregate vintage pairs carry no asset or event attribution. Leaving the delivery ledger alone does not establish cancellation. Exact early-return or severity attribution needs sufficient timestamp/point provenance. Statistical allowance changes stay distinct from known physical schedule comparisons. |
| `uncertainty_and_scenarios` | Reserved fields, with null quantiles and scenario probabilities. The central physical case is conditional. | Future scenario paths need joint asset/date dependence. Apply nonlinear binding and network constraints inside each path, then compute means or quantiles of the aggregated paths. Summing marginal quantiles is invalid. |

Each output row declares `asset`, infrastructure `stage`, `grain`,
delivery interval, `coverage` and `statistic`. Join to the parent run for
origin and source lineage, then to `assets`, `notices`, `notice_history`
or `capability_sources` for asset provenance. Values sit under
`rates_mcm_d`, `volumes_mcm` and `calendar_exposure_mcm`. The last field
retains the accepted civil-day sum of rates. Elapsed-hour volumes integrate
the mcm/d rate over actual interval hours divided by 24. These can diverge on
23- or 25-hour Oslo days. An archived date label with no verified day boundary
only supports a calendar equivalent. Aggregate future quarterly and seasonal
volumes using complete, disjoint delivery intervals with compatible bases.
For a physical gas-day consumer, re-bin from the hourly source intervals only
after agreeing the actual gas-day boundary. This version exposes Oslo civil
days and does not claim morning-to-morning Gassled settlement days.

Use stage for filtering and comparing reviewed contributions. Never sum raw
capacity across fields, plants and exits, or add a plant's standalone effect
to an overlapping upstream stream. Use the regional row for reconciled
conditional known loss, joined to its coverage and assumptions. Transport
and route constraints have their own scope and may have null delivery effects
alongside a quantified capacity restriction. The outlook and workbook
forecast are separate values. Applying an output to a balance requires
accounting for any embedded outage once. No production SID or publication
contract is assigned in this milestone.

The [representative replay](../outputs/norway_review/maintenance-foundation_20261124-verified/review.md)
contains the runnable command inputs, worked case, archived comparison,
forecasting experiment design and verification. To regenerate from the retained
local inputs, choose a new evidence directory:

```powershell
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_model_replay --output outputs/norway_review/maintenance-foundation_<new-run>
& '../.envs/env1.0/python.exe' -X utf8 -B -m verification.verify_maintenance_foundation outputs/norway_review/maintenance-foundation_<new-run>
```

## Current Production workflow (18 November 2026)

The user has authorised the existing Production waterfall to consume the
consolidated backend. The v7-v11 contracts and findings below are preserved
historical interfaces; their statements about no dashboard integration describe
those runs. No workbook or published forecast is changed by this workflow.

The current calculation boundaries are:

```python
from norway.maintenance_workflow import calculate
from norway.maintenance_waterfall import workflow_review

maintenance = calculate(snapshot, production_book, observed_dates)
waterfall = workflow_review(maintenance, diagnostics, actual_daily, evidence,
                           field_revision_mcm_d=selected_monthly_field_effect)
```

`calculate` takes validated existing source captures and the parsed workbook;
it performs no retrieval or rendering. The physical core has no UI dependency;
the orchestrator reuses the existing workbook helpers and their caching
infrastructure. Its schema is
`production-maintenance-workflow-1`. It reuses the existing merged-interval
physical, rich-gas conversion, network and accounting helpers. The snapshot
requires its forecast month and independent analysis/retrieval timestamps.
`workflow_review` calls the existing six-component forecast engine; it validates
actual dates, means and denominators before applying the known profile once.

`maintenance_loading.workflow_context` orchestrates the existing read-only source
adapter/cache and pure calculation. It attaches `bundle['maintenance_workflow']`
once per registration, actual snapshot and as-of-day context. Explicit refresh
requests new reads; failed reads retain dated fallback with failure metadata.
Widget edits and navigation reuse the result. Current workbook registration and
actuals continue through the established loaders. Future-unknown historical
inputs remain in `bundle['maintenance']`; they are not the known-loss profile.

For Sleipner `2026-378` revision 001, the analyst approved the local D7A
marketed-feed assumption for the reviewed 22–23 November interval. On
26 November, approval extended to `2026-379` revision 002 for its reviewed
24–26 November interval and 6.1 mcm/d unavailable capacity. On a match, the
notice exposes `conditional_mapping`, `assumed_fields`,
`normal_throughput_mcm_d` and `alpha`. The waterfall carries the assumption
in `material_assumptions`. Use the stream ledger for its conditional loss.
`physical_reason` records the unresolved meter and volume basis, and confirmed
physical attribution stays null. Earlier snapshots retain their original scope.

**Duration-only revisions (27 November decision).** Each reviewed entry is
the anchor of its event. A captured Sleipner restriction keeps the D7A
treatment when all of the following hold:

- it belongs to a reviewed event;
- it has the same affected asset;
- its revision is not earlier than the reviewed one;
- it has the same start;
- its technical, unavailable and available capacities are the same and constant.

Only the end may differ. The interval engine then recalculates the loss from
the notified hours, as for any notice. No new revision entry is added.
Admitted notices expose `d7a_reviewed_revision`, `d7a_reviewed_end_utc` and
`d7a_duration_revised`. Any of the following still leaves Sleipner
unresolved, and the warning names the change against the anchor:

- a different start (a new outage period);
- a capacity change;
- an earlier revision;
- a new event or a missing capacity series.

The rule is all-or-nothing across the node's restrictions, as before. The
merged interval engine applies the lowest available capacity per hour, so
overlapping revisions or sibling notices are never added twice, and only
hours inside the reporting month count.

**Uncertain duration.** When an active admitted notice's source remark states
an uncertain duration, its central loss uses the notified end. The workflow
adds an `input_sensitivities` entry (`kind: uncertain_duration`). The entry
holds the monthly-loss and adjustment-target change if the same restriction
continued to month end, with every other stream held fixed. This bound is
disclosed; it never replaces the notified end. For a Nyhamna feed, the entry
covers that feed's own stream only.

**Workbook reference.** The D7A reference is the current workbook's
seven-feed total (`SLEIPNER`, `GUNGNE`, `GUDRUN`, `SIGYN`, `GINA KROG`,
`UTGARD`, `EIRIN`), found by the row-23 field names. It has no fixed value or
column. `maintenance_workflow.d7a_reference_issues` requires every feed to:

- be present;
- be a finite, non-negative mcm/d rate for the reporting month;
- come from a distinct column;
- enter the national aggregate formula exactly once (coefficient 1).

Any failure leaves Sleipner unresolved and names the feed. The value was
14.681454 mcm/d at approval (Eirin hard-coded 1.438). In the 27 November
workbook it is 14.265169 mcm/d, because Eirin moved from column GR to GT and
became the depletion formula `INDEX('Depletion Profiles'…)*GT$12`, giving
1.021715 mcm/d. The trace reproduces the formula exactly, and no
maintenance term is neutralised.

**Provisional capacity inconsistency (27 November decision, one notice).**
Troll `2026-380` revision 002 notifies technical 137.3, available 121.3 and
unavailable 17.0 mcm/d (137.3 − 121.3 = 16.0). By explicit analyst decision,
`PROVISIONAL_CAPACITY` admits this event and asset only. All of these must
hold:

- units are mcm/d;
- the timezone is Europe/Oslo;
- hours are aligned across the three series;
- every value is exactly the authorised triplet.

The central basis is the notified unavailable capacity (A = C − U = 120.3).
The notice carries `capacity_status: Provisional: source capacity identity
inconsistent` and a `source_inconsistency` record. A
`kind: source_inconsistency` sensitivity gives the effect of the alternative
16.0 basis. The warning is also carried in `material_assumptions`. This is
not a rule that the larger loss is correct. Any other identity failure, or
changed values for this notice, remains unresolved.

For other single-field production points in the network mapping, the workflow
can use the mapped field's workbook rate or historical capability and the
notified available capacity. Maintenance detail names the proxy and source.
Where one such field feeds a quantified host group, assume their simultaneous
losses overlap and count the larger loss in each interval. Restrictions in
different intervals retain their own losses. Missing capacity, an unavailable
production reference, or shared feeds with no usable incremental estimate
remain visible in the evidence.

| Consumer | Authoritative fields |
| --- | --- |
| Waterfall | `planned_maintenance_effect_mcm_d`, `extra_unplanned_risk_full_month_change_mcm_d`, `remaining_difference_mcm_d`, `proposed_field_revision_mcm_d`, `unexplained_residual_mcm_d`, `waterfall_steps` |
| Monthly outlook | `scenario_outlook.expected_month_end_mcm_d`; diagnostics provide unchanged workbook HN, actual MTD, last complete date and remaining days |
| Known profile | `accounting.daily_loss_mcm_d`, `category_profiles`, `timing`, `streams` and `unresolved` |
| Future detailed analysis | `nodes`, `notices`, `notice_history`, `physical_effects`, `network`, `rich_sensitivities`, `workbook_references`, `historical_references`, `route_risks`, `source_status`, `source_context` |
| Freshness | Per-source `retrieval_outcome`, `retrieved_at`, `analysis_as_of`, `publication_vintage`, `latest_observation_month`, `missing_completed_months`, `observation_comparison` |

All rates are mcm/d. A waterfall contribution is a **full-month-average** change;
the future-unknown conversion first returns a **remaining-period** loss rate.
Unknown production restrictions remain null and prevent a complete target.
Routing attribution and induced gas-lift risks qualify the declared central
scenario without being silently assigned zero production effects. Inactive
points have zero selected schedule contribution only when month coverage is
verified; their counterfactual physical capacity need not be known.

Workbook maintenance-free expected production is primary Q; annual P90 remains
an independent diagnostic or a fallback when no complete workbook group exists.
Oseberg's existing minimum-10-of-12 exception remains Oseberg-only. Rich groups
use alpha=1 centrally with the inherited sensitivity grid. Nyhamna is incremental
after surviving upstream feed. Do not sum node standalone effects independently
or add exit displacement to the selected production profile. There is no
validated national additive maintenance-loss output.

For actual MTD mean M, unchanged workbook F, calendar D and remaining r:
`P=r/D*(L_MTD-L_remaining)`, `U=-r/D*U_remaining`, `T=M-F+P+U`, `R=T-S`.
Neither Excel's maintenance deduction nor a legacy known adjustment is applied
alongside P. A legacy headroom screen may supply incremental **unknown** loss;
its separate known-schedule component is explicitly discarded. Field revisions
change S and R, not the physical outlook F+T. Missing components remain visible.

Saved interface and evidence:
[results](../outputs/norway_review/maintenance-workflow_20261118/results.json),
[review](../outputs/norway_review/maintenance-workflow_20261118/review.md),
[verification](../outputs/norway_review/maintenance-workflow_20261118/verification.json).
Saved schema: `norway-production-maintenance-workflow-1`; `maintenance` and
`waterfall` are the two complementary views. Reports/CSVs use that same result.
No automatic forecast persistence or new Maintenance page was added.

## Preserved v7 contract

V7 adds a consumer boundary around the unchanged v6 physical calculation. It
does not change the live forecast, six-component waterfall, field adjustments,
future-unplanned estimator, workbook or dashboard. All methods remain research
outputs; conditional scopes and reserve fallback eligibility are proposals.

## Consume a dated file

Read `dashboard-shadow.json` in a completed, verified versioned run. Require
`schema_version == "norway-maintenance-shadow-contract-v1"`, `research_only == true`
and the adjacent `verification.json` status `Passed`. Select individual entries
in `nodes` by `node`. Do not sum them. There is no live pointer or automatic
loader. `results.json["contract"]` must equal this exported file exactly.

```python
import json
from pathlib import Path

run = Path("outputs/norway_review/maintenance-tiers_20261117-v7")
contract = json.loads((run / "dashboard-shadow.json").read_text(encoding="utf-8"))
assert contract["schema_version"] == "norway-maintenance-shadow-contract-v1"
assert contract["research_only"] is True
visund = next(node for node in contract["nodes"] if node["node"] == "Visund")
loss = visund["monthly"]["estimated_loss_mcm_d"]  # Preserve None as unknown.
```

This is the proposed read-only dashboard consumption interface. No dashboard
code has been added. A consumer need not import experimental runners, report
code, Plotly or the physical core. Future additions may be optional; changes to
meaning, required fields or units need a new contract version and review.

## Selection policy

| `method` | Meaning | Selected `estimated_loss_mcm_d` |
| --- | --- | --- |
| `physical` | Supported compatible production stream and physical calculation | Physical loss |
| `conditional_physical` | Calculated with retained, explicit scope assumptions | Conditional physical loss |
| `fixed80_fallback` | Reviewed direct-stream scope, missing throughput, validated absolute capacity and complete schedule | Eligible fixed80 fallback |
| `unknown` | Active effect cannot be assessed, or month/activity unverified | `null` |
| `inactive` | No positive/unresolved notice in verified captured month | `null` production effect; zero capacity benchmark |

Physical and conditional physical estimates take precedence. `scope_classification`
is the existing asset mapping; `assessment_status` describes current input
availability. These need not match: a supported field can have missing inputs.
`active` is true, false or null for unverified maintenance month coverage.

Only **Dvalin** is reserve-fallback scope eligible in v7. Its dedicated module,
identifiable Dvalin stream and standard-volume marketed-gas proxy support the
research assumption of 80% loss when throughput is unavailable. Eligibility is
encoded with the exact existing field mapping and classification. It does not
establish an observed binding response or accuracy. The current physical estimate
is available, so fallback is not selected. No previously unknown November node
becomes covered. A benchmark at an incompatible node is never a fallback.

### Input uncertainty classes (27 November recommendation)

Notice and workbook inputs fall into three classes. The national monthly
adjustment behaves as follows in each:

| Class | Examples | Treatment | National adjustment |
| --- | --- | --- | --- |
| Routine, resolved under the accepted method | Duration-only revision of a reviewed event; reissue with identical content; workbook reference recalculated from the validated named feeds | Automatic; disclosed on the notice (`d7a_duration_revised`, reference value and source cells) | Shown normally |
| Quantifiable source inconsistency | `2026-380`: C − A ≠ U with constant, aligned values; an "uncertain duration" remark on an admitted notice | Central value plus a bounded sensitivity in `input_sensitivities`, with the warning retained. A central basis for an inconsistent notice needs an explicit per-notice decision (`PROVISIONAL_CAPACITY`) | Shown, labelled provisional, with the sensitivity of the target |
| Genuinely unresolved | Unknown production stream; start or capacity change outside a reviewed scope; incomplete or misaligned triplet; feed reference missing or outside the aggregate; other identity failures | Node `unknown` with the named input | Target, outlook and residual withheld; never zero |

A general rule for the second class remains a methodology decision. An example
would be "always take the notified unavailable capacity when a constant
identity gap is at most X". No such rule is implemented, and each
inconsistent notice still needs its own decision. The existing aggregation
policy is unchanged: any unresolved active production restriction withholds
the national target.

An unresolved capacity record, wrong month, invalid C/A envelope, incompatible
production metadata or failed calculation with throughput still present prevents
fallback. Missing historical observations stay missing. Strict prior annual P90
remains the physical reference. Only Oseberg retains the existing labelled
minimum-ten-valid-month research scenario; May 2026 is excluded without imputation.

## Node fields and units

All rates are **mcm/d** on the retained volume-basis assumptions. Capacity is
not lost production. Positive losses are reductions in achievable throughput;
they are not additional forecast deductions.

| Field | Meaning |
| --- | --- |
| `node`, `connected_fields`, `dependencies`, `notice_ids` | Existing node/field and infrastructure mapping, source notice lineage |
| `method`, `assessment_status`, `reason` | Selected tier, current assessment and explanation |
| `capacity_definition`, `volume_basis`, `material_assumptions`, `required_inputs` | Scope compatibility and limitations |
| `normal_throughput_mcm_d`, `normal_throughput_reference` | Demonstrated operating capability; window, valid/excluded months, method and age; not an unconstrained forecast |
| `feed_references` | Conditional processing-feed references; raw and bounded feed rates also appear in `network` |
| `physical_method_available` | A physical monthly value is available, including an assessed zero |
| `fallback.scope_eligible` | Reviewed reserve scope, independent of current reference availability |
| `fallback.available` | Reserve gates pass and fallback is selected |
| `daily` | Each Oslo calendar date exactly once, capacity state means, physical/selected/benchmark rates, binding fraction/status |
| `monthly` | Full-calendar-month means and signed elapsed/remaining accounting |
| `excel_comparison` | Compatible embedded deduction, differences, cell, registration date and explanation |
| `production_source_ids`, `freshness_warnings` | Join to source records; observation lag, fallback and publication-vintage warnings |
| `accounting_basis`, `aggregation_allowed` | Standalone node or processing envelope; aggregation is always false |
| `operational_adjustment_eligible` | Always false; research availability is not operational approval |

`monthly` and each `daily` item expose `technical_capacity_mcm_d`,
`available_capacity_mcm_d`, `physical_loss_mcm_d`, `fixed80_benchmark_mcm_d`,
`fallback_estimate_mcm_d` and `estimated_loss_mcm_d`. Daily rows also expose
normal throughput, production with/without maintenance and binding fraction.
Technical capacity is the unchanged v6 node reference ceiling. Daily availability
is the duration-weighted effective envelope, not the minimum capacity all day.
Non-linear physical loss is calculated at intervals **before** daily averaging.

`fallback_estimate_mcm_d` is null unless selected. The raw physical value stays
null in a fallback scenario. Inactive nodes retain null capacities/production
where no counterfactual is established. Unknown and zero must display differently.
`binding_status == "binding"` means some part of that day binds, as quantified by
`binding_fraction`; `unknown` is retained without a physical assessment.

## Denominators, notices and networks

Intervals retain v6's hourly source handling, Oslo midnight boundaries and
23/25-hour DST day weights. Monthly mean is sum of calendar-day means / all
calendar days, including zero-effect dates outside an explicit schedule. Missing
source observations are never padded as production or used to infer an outage.
`monthly.denominator_calendar_days` makes the denominator explicit.

`K_elapsed_mcm_d` and `K_remaining_mcm_d` are **negative** mean losses on completed
Oslo dates and remaining dates. `delta_known_mcm_d = R/D * (K_remaining-K_elapsed)`
is the full-month contribution from changed maintenance conditions. Positive
means relief; negative means deterioration. It is undefined at a month boundary
or with unknown daily effects. This is calendar accounting, not actual-production
MTD coverage or total expected production.

`notice_benchmarks` includes all selected notices. Isolated fixed80 uses each
notice's own maximum technical capacity after resolved release overlays, applies
only its positive absolute restriction intervals and uses the whole-month
denominator. Node fixed80 uses v6's common node ceiling and merged lowest
availability. The two measures can differ and must not be summed. Signed
release/test rows retain their status, dates and reference notice; their isolated
benchmark is null. A uniquely matched parent's absolute state is changed, never
the sign of unavailable capacity. Raw records and the v6 notice ledger remain
in the same run for inspection.

`network` contains the conditional connected-subset joint loss, upstream losses
plus **incremental** Nyhamna processing loss, daily values and notice allocation.
It replaces the corresponding standalone effects when inspecting that subset;
never add it to standalone nodes or to other overlapping streams. Nyhamna's node
monthly incremental value is clearly separate from its standalone envelope.
`national_additive_loss_mcm_d` is always null. No total production effect is
asserted for incompatible rich-gas, satellite or exit scopes.

`route_exit_items` retains Dornum separately from the 22 mapped nodes. Its
November C=A=68 and zero benchmark do not establish a production estimate.

## Workbook and source time

Only Dvalin, Visund and Ormen Lange have like-for-like workbook deduction
comparisons. `embedded_minus_physical_mcm_d` and `embedded_minus_estimated_mcm_d`
are differences between monthly deduction measures, not forecast revisions.
Oseberg licence-versus-node scope, Troll's regression and shared plants/exits stay
incomparable. Never add shadow losses or differences to Excel automatically.

`as_of` is analysis time, not retrieval or publication time. `source_status`
retains the original capture's maintenance/source-storage-as-of dates, production
retrieval outcomes, retrieval dates, latest observation months, missing completed
months and publication-vintage evidence. Its summary distinguishes successful
unchanged retrievals from failures with dated fallback. V7 execution is explicitly
offline and does not claim new retrievals. Full provider response hashes and
attempt metadata remain in the raw snapshot and authoritative calculation.

## Reproduction and checks

From repository root, select a new output directory; existing runs are refused:

```powershell
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_tiers_research --output outputs/norway_review/maintenance-tiers_<new-version>
```

Defaults replay the successful v6 refresh and preserved v6 refresh-offline run.
`--source-run` and `--preserved-replay` accept other captured v6 run directories;
their results must reproduce exactly excluding execution metadata. To obtain new
inputs, separately use the existing authorised v6 fresh runner; v7 is an offline
consumer, not a second ingestion framework.

Run focused tests to `tests.xml`, then use
`python -m norway.analysis.verify_maintenance_tiers <new-output>` with the mandated
workspace interpreter. The verifier checks exact replays, response hashes,
independent arithmetic, JSON/CSV/report/chart agreement, relative assets and
protected hashes. The current receipt also records regression evidence for the
earlier pinned replay, unchanged v2–v6 files and core tests. Passing these checks
does not approve operational use. Analyst visual acceptance and explicit approval
remain prerequisites before a read-only dashboard integration.

## V8 coverage extension — proposed research contract v2

The bounded coverage study is preserved in
[`maintenance-universe_20261117-v8`](../outputs/norway_review/maintenance-universe_20261117-v8/review.md).
Its `dashboard-shadow.json` uses
`norway-maintenance-shadow-contract-v2-research`. This is a proposed file
boundary for review; v1 and every earlier run remain unchanged. No dashboard
consumer, live pointer or operational method has been changed.

V2-research retains v1's daily/monthly physical values, fixed80 benchmarks,
normal references, source-status metadata and network accounting. `nodes` now
contains all 33 discovered maintenance points, rather than assuming a fixed
22-node universe. `scope_review_v8` records node type, current and historical
notice identities, connected fields, mapping completeness, evidence references,
scope blockers, workbook references and next required inputs. Original notice
details remain in the adjacent ledger. `forecast_treatment` additionally
distinguishes `retain_existing_forecast_assumption` from `unknown`; neither
populates `estimated_loss_mcm_d`, `physical_loss_mcm_d` or a fallback with an
Excel deduction. The `method` field retains its v1 meanings.

Coverage is 6/10 positive active points and 17/25 positive notices, unchanged
from v7. Dvalin is supported; Visund, Ormen Lange, Nyhamna, Troll and Oseberg
remain conditional. Åsgard and Kristin retain existing workbook assumptions
without a physical replacement; Njord and St Fergus remain unknown. Dvalin
alone retains reserve fixed80 eligibility, with no fallback selected. Dornum
2026-136 is a zero-unavailability route item, not zero production loss. The
dismissed `Troll to Area G` transfer is distinct from Troll production.

`results.json` additionally separates rich-gas binding-threshold diagnostics,
saturated own-basis capacity envelopes and St Fergus/Vesterled nomination-route
sensitivities. These are **not selectable production estimates**. The transport
terms define field-specific rich/dry factors, but no numerical reconciliation
was obtained. Vesterled is distinct from FLAGS/SEGAL; dated alternate-route
spare capacity and upstream attribution remain missing. Never add these
diagnostics, workbook assumptions, standalone nodes and the Nyhamna subset.

The existing pure loss/interval core is reused. Offline execution is
`python -m norway.analysis.maintenance_universe_research --output <new-flat-run>`
with the mandated workspace interpreter and copied captured inputs described
in `review.md`. The source collector is a separate explicit read-only action;
ordinary replay makes no requests. Validate the proposed boundary using
`validate_universe_contract`, and inspect the adjacent passed receipt. Keep
unknowns null, conditional scopes and source ages visible. A national additive
loss remains unavailable. Methodology and contract approval, then explicit
authorisation, are still required before dashboard integration.


## V9 assumptions extension - proposed research contract v3

The versioned experiment is
[`maintenance-assumptions_20261117-v9`](../outputs/norway_review/maintenance-assumptions_20261117-v9/review.md).
Its file schema is `norway-maintenance-shadow-contract-v3-assumptions-research`.
This extends the experimental file boundary only; no live consumer is changed.

All 33 v8 nodes and their original fields, daily/monthly quantities, physical
values, forecast treatments, fixed80 benchmarks, Excel comparisons and nulls are
preserved exactly. Original `coverage` is unchanged and also copied under
`coverage_v8_preserved`. `coverage_assumptions_v9` separately reports 9/10
production estimates-or-scenarios (23/25 positive notices), or 10/10 including
routing (25/25). Physical coverage remains 6/10 and 17/25.

Each node adds:

- `assumption_scenarios_v9`: complete rich-group scenario records, with alpha,
  group/source reference, assumed inlet capability, inlet loss, marketed-equivalent
  loss, daily and monthly values, binding status, notice allocation and timing.
  Alpha=1.00 is the neutral volume-equivalence scenario. Values 0.90, 1.10 and
  1.20 stress that assumption; the separate actual binding-threshold scenarios
  are not silently included in the stress-grid range. These are not verified
  conversion factors, confidence intervals or physical bounds.
- `routing_scenarios_v9`: Vesterled reference, initial displacement, assumed
  rerouting fraction, rerouted amount and potential lost Norwegian deliveries.
  These are route quantities, not Norwegian production losses.
- `estimation_rule_v9`: reusable method family, required inputs, field boundaries,
  activity and network/accounting constraints for every discovered point.

The common calculation is Qin=alpha*Qdry,
Lin=max(0,min(Qin,C)-min(Qin,A)), Ldry=Lin/alpha. Losses and capability are mcm/d;
calendar-equivalent mcm is explicitly labelled. Daily means use the unchanged
Oslo-day hour/overlap engine. Rerouting fractions act on initially displaced route
volume only. They do not assert spare capacity or upstream production recovery.

Every new scenario retains `physical_production_loss_mcm_d=null`,
`aggregation_allowed=false` and `operational_adjustment_eligible=false`.
Original unknown `physical_loss_mcm_d` and `estimated_loss_mcm_d` stay null even
when an assumed scenario is positive or non-binding zero. Current workbook field
deductions remain comparators, not calibrators or extra deductions. Shared
processors require surviving-feed incremental accounting; Asgard gas lift and
routing prevent unqualified cross-node sums. A national additive loss is null.

`validate_assumption_contract` restores v8 exactly after removing only the v9
additions, and validates scenario calendars, conversions and delivery identities.
The browser-free verifier independently integrates raw hourly states and checks
all exports, embedded charts, pre-2026 evaluation and protected hashes. Replay
uses the pinned v8 inputs and saved targeted historical capture; no live refresh
is claimed by offline calculation. The historical eligible rich-group cohort is
empty, so the wider coverage must not be described as improved forecast accuracy.

This proposed method and file contract require analyst review before any separate
forecast-accounting integration task. Njord is a candidate labelled scenario;
Asgard/Kristin need the full sensitivity range; St Fergus remains route risk.
No forecast adjustment or operational adoption is performed here.


## V10 forecast-accounting proposal (research only)

[Run and methodology](../outputs/norway_review/maintenance-accounting_20261118-v10/review.md).
No existing v9 file or live consumer contract changes. The additional experimental
results schema is `norway-maintenance-accounting-v10`. It references the pinned
v9 inputs and preserves their estimates, assumptions, route scenarios and nulls.

The proposed consumption boundary is results.json:

- `workbook_trace`, `workbook_sources`, `frozen_current_dashboard` and
  `older_dashboard_replay` keep formula/actual/cutoff vintages separate.
- `substitutions` and `substitution_subset` are full-month loss-input replacements,
  evaluated through existing clipped net and aggregate formulas. These keep Excel
  gross rates and manual terms. Only Dvalin, Ormen Lange and Visund qualify under
  the retained scope decisions; their existing physical/conditional labels travel
  with the values. Their hypothetical joint HN is 324.175439144 mcm/d.
- `node_ledger` includes all 33 nodes, connected fields and workbook components,
  scope, quantity role, notice references, replacement eligibility, old input
  deductions, daily profiles and observed-date timing. `notice_ledger` retains
  all 26 intervals, publication/retrieval/source identifiers and MTD intersection.
  Nyhamna is explicitly incremental downstream; route/transfer quantities remain
  separate. Notice standalone, asset and network effects must never be summed.
- `mtd_subset` uses the actual fifteen represented dates through 15 November,
  not the maintenance as-of date. It reports the three-stream -1.792227777 mcm/d
  timing change, 326.636438889 subtotal before future-unplanned risk, and null
  complete outlook/target. It is a partial subset, not national maintenance.
- `rich_scenario_accounting` preserves every v9 group scenario and alpha threshold,
  with timing at the actual cutoff. Its whole-group scenarios have null like-for-
  like workbook deltas and cannot be added to the selected subset. St Fergus
  `routing_scenarios_preserved` is delivery displacement, never production loss.

The accounting identity for B is MTD + (remaining_days/month_days) *
(loss_in_observed_conditions - loss_in_remaining_conditions) + future_unplanned.
Approach A and B are alternative accounting bases, not additive waterfall terms.
Observed MTD already contains realised maintenance. Missing compatible profiles,
cutoff evidence or future-unplanned risk stay unknown. No stale risk or assumed
zero completes an outlook. A saved deduction calendar is not a daily Excel
production forecast; Visund's nonlinear clipping difference is exported explicitly.

All rates identify daily, period-average or full-month-average mcm/d; volume
sums identify mcm. Actuals are the accepted pipeline measure, not independently
measured field attribution; same-month physical transfer/gas-day alignment remains
conditional. No national additive maintenance loss is supplied. Full adoption,
shared-interface changes and dashboard integration still require review and a
separate authorised task. The immediate proposal is partial read-only accounting,
with missing current-cutoff future-unplanned evidence prominently exposed.


## V11 backend contract proposal - not operationally adopted

[Evidence/reproduction](../outputs/norway_review/maintenance-backend_20261118-v11/review.md).
Additional research schema: norway-maintenance-backend-v11; no live contract
changes. The runner enforces pinned v10 regressions, not generic fresh retrieval.

Two complementary views share authoritative calculations:

- waterfall (also waterfall.json): forecast basis/month, actual cutoff/represented
  dates, reference forecast and MTD, complete planned effect or null, quantified
  subset, scheduled/known-unplanned summaries, drivers, unchanged future-unknown
  and selected-field components, six steps, assumptions and limitations.
  Consumers must check complete; a subset never fills a null national bar.
- maintenance: original nodes/fields/classifications, all notices, source dates
  and status, interval/daily/monthly loss, normal references, standalone versus
  incremental effects, attribution, rich alpha scenarios, routes, benchmarks,
  historical comparisons and unresolved contributions. accounting_v11 records
  proposed MTD eligibility separately from original labels. Do not sum standalone,
  network and route estimates.

Python boundary: maintenance_backend.attributed_profiles attributes existing merged
losses; summarize_streams validates field disjointness, incremental prerequisites
and active-node visibility; maintenance_waterfall.monthly_review calls the unchanged
forecast engine with the replacement known profile once. Dashboards must not
recalculate physical losses. Optional include_intervals evidence on field_month_effects
and converted_effect leaves their default behaviour unchanged.

Losses are positive daily-average mcm/d; changes gain-positive monthly-average
mcm/d. MTD uses actual represented dates and remaining_days/calendar_days times the
difference between observed/remaining loss rates. Full-month substitution is an
alternative basis. Missing observations/scope/attribution remain unknown.
Tied notice allocation is bookkeeping; future-unknown methodology is unchanged.

Pinned conditional subset +0.8766323770694658 mcm/d; complete national effect null.
Full-month replacement remains Dvalin, Ormen Lange and Visund only. Oseberg licence,
Troll regression and Nyhamna incremental treatment are preserved. Rich groups and
route scenarios remain isolated. Oseberg/Troll MTD inclusion requires review.

future_month_account requires a dated compatible same-scope marketed-volume
baseline, source_id/scope, mcm/d units, effective_output_loss semantics and complete
baseline/embedded-loss/new-loss profiles. It applies baseline + old loss - new loss
once, without MTD correction. Wrong units, raw deduction semantics, duplicate
application and impossible negative output fail. A maintenance-free baseline
requires explicit zero old loss. No real December result exists in this run.

Consumers retain research_only, operationally_applied=False, source dates,
conditional labels and nulls. This is a proposed contract. No operational consumer
or Maintenance page was changed; analyst approval and separate integration
authorisation are required.
