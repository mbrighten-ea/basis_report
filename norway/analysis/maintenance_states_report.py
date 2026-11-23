"""V5 reports and offline interactive charts, rendered only from results.json."""
from __future__ import annotations

from collections import Counter
from html import escape
import json

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs
from plotly.subplots import make_subplots

from norway.analysis.maintenance_states_inputs import OUTPUT, read_json, save
from norway.analysis.maintenance_throughput_report import number, markdown_table, html_table
from norway.analysis.maintenance_coverage_report import LABELS, COLORS, CLASS_COLORS


def selected_monthly(result):
    methods = {row["asset"]: row.get("selected_research_method", "p90_12m") for row in result["assets"]}
    return [row for row in result["monthly_effects"] if row["method"] == methods[row["asset"]]]


def metric_rows(result):
    return [[row["cohort"], row["asset"], LABELS[row["method"]], row["cases"],
             number(row["MAE"]), number(row["RMSE"]), number(row["bias"])] for row in result["evaluation"]["metrics"]]


def coverage_rows(result, active_only=False):
    return [[row["asset"], row["notice_count"], row["classification"], number(row["snapshot_physical_loss_mcm_d"]), row["reason"]]
            for row in result["assets"] if not active_only or row["notice_count"]]


def examples(result):
    binding = next(row for row in result["interval_examples"] if row["asset"] == "Visund" and row["method"] == "p90_12m" and row["kind"] == "binding")
    nonbinding = next(row for row in result["interval_examples"] if row["asset"] == "Troll" and row["method"] == "p90_12m" and row["kind"] == "non_binding")
    return [binding, nonbinding]


def figures(result):
    charts = {}
    coverage = result["coverage"]
    chart = go.Figure()
    for status, color in CLASS_COLORS.items():
        chart.add_bar(name=status, y=["All nodes", "Active nodes", "Positive notices"],
                      x=[coverage["assets_by_classification"].get(status, 0), coverage["active_nodes_by_classification"].get(status, 0), coverage["notices_by_classification"].get(status, 0)],
                      orientation="h", marker_color=color, texttemplate="%{x}", textposition="inside")
    chart.update_layout(barmode="stack", height=250, xaxis_title="Pinned November inventory; conditional estimates remain proposals", yaxis_autorange="reversed")
    charts["coverage"] = chart

    selected = selected_monthly(result)
    chart = go.Figure()
    chart.add_bar(name="Merged unavailable capacity × 80%", x=[row["asset"] for row in selected],
                  y=[.8 * row["monthly_unavailable_capacity_mcm_d"] for row in selected], marker_color="#7C8794")
    chart.add_bar(name="Estimated physical loss", x=[row["asset"] for row in selected], y=[row["monthly_loss_mcm_d"] for row in selected],
                  marker_color="#AC0B3D", text=[number(row["monthly_loss_mcm_d"]) for row in selected], textposition="outside")
    chart.update_layout(barmode="group", height=340, yaxis_title="Full November average loss, mcm/d", yaxis_rangemode="tozero")
    charts["monthly-loss"] = chart

    chart = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=.12,
                          subplot_titles=["Available capacity versus achievable production", "Loss after interval-by-interval capacity limits"])
    buttons = []
    for index, effect in enumerate(selected):
        asset, method = effect["asset"], effect["method"]
        own = [row for row in result["daily_effects"] if row["asset"] == asset and row["method"] == method]
        series = [("Available capacity", "available_capacity_mcm_d", "#50729F", "solid", 1),
                  ("Production without maintenance", "production_without_maintenance_mcm_d", "#0A1728", "dash", 1),
                  ("Production with maintenance", "production_with_maintenance_mcm_d", "#AC0B3D", "solid", 1),
                  ("Physical loss", "physical_loss_mcm_d", "#AC0B3D", "solid", 2),
                  ("Announced merged unavailable capacity", "unavailable_capacity_mcm_d", "#7C8794", "dot", 2)]
        for label, key, color, dash, row_number in series:
            chart.add_scatter(x=[row["date"] for row in own], y=[row[key] for row in own], name=label,
                              mode="lines", line={"color": color, "dash": dash}, visible=index == 0, row=row_number, col=1)
        visible = [False] * (len(selected) * len(series))
        visible[index * len(series):(index + 1) * len(series)] = [True] * len(series)
        buttons.append({"label": asset, "method": "update", "args": [{"visible": visible}, {"title": asset + " — daily calendar averages"}]})
    chart.update_layout(height=580, title=selected[0]["asset"] + " — daily calendar averages",
                        updatemenus=[{"buttons": buttons, "x": 1, "xanchor": "right", "y": 1.22}], legend_orientation="h")
    chart.update_yaxes(title_text="mcm/d", rangemode="tozero")
    charts["daily-mechanism"] = chart

    chart = go.Figure()
    assets = ["Visund", "Oseberg", "Troll", "Common covered cohort"]
    for cohort in ("strict", "research_incomplete_min10"):
        for method, color in zip(LABELS, COLORS):
            own = [next(row for row in result["evaluation"]["metrics"] if row["cohort"] == cohort and row["asset"] == asset and row["method"] == method) for asset in assets]
            chart.add_bar(name=LABELS[method], x=assets, y=[row["MAE"] for row in own], marker_color=color, visible=cohort == "strict")
    chart.update_layout(height=390, barmode="group", yaxis_title="Monthly production-rate MAE, mcm/d", yaxis_rangemode="tozero",
                        updatemenus=[{"buttons": [
                            {"label": "Strict complete windows", "method": "update", "args": [{"visible": [True] * 6 + [False] * 6}]},
                            {"label": "Research incomplete windows", "method": "update", "args": [{"visible": [False] * 6 + [True] * 6}]},
                        ], "x": 1, "xanchor": "right", "y": 1.18}])
    charts["historical-errors"] = chart

    chart = go.Figure()
    releases = result["capacity_release_examples"]
    labels = [row["asset"] + " " + row["event_id"] for row in releases]
    for name, key, color in (("Notified capacity release", None, "#7C8794"),
                              ("Estimated recoverable production", "production_change_mcm_d", "#AC0B3D")):
        values = [row[key] if key else row["available_after_mcm_d"] - row["available_before_mcm_d"] for row in releases]
        chart.add_bar(name=name, x=labels, y=values, marker_color=color)
    chart.update_layout(height=330, barmode="group", yaxis_title="Active-interval change, mcm/d", yaxis_rangemode="tozero")
    charts["capacity-releases"] = chart
    for chart in charts.values():
        chart.update_layout(template="plotly_white", font={"family": "Arial, sans-serif", "size": 13, "color": "#0A1728"},
                            margin={"l": 60, "r": 25, "t": 80, "b": 65}, paper_bgcolor="white", plot_bgcolor="white")
    return charts


def render():
    result = read_json(OUTPUT / "results.json")
    selected = selected_monthly(result)
    active = coverage_rows(result, True)
    strict_counts = {row["asset"]: row["cases"] for row in result["evaluation"]["metrics"] if row["cohort"] == "strict" and row["method"] == "fixed80"}
    strict_metrics = [row for row in result["evaluation"]["metrics"] if row["cohort"] == "strict"]
    broad_metrics = [row for row in result["evaluation"]["metrics"] if row["cohort"] == "research_incomplete_min10"]
    metric = lambda rows, asset, method: next(row for row in rows if row["asset"] == asset and row["method"] == method)
    combined_fixed = metric(strict_metrics, "Common covered cohort", "fixed80")
    combined_physical = metric(strict_metrics, "Common covered cohort", "p90_12m")
    base_exclusions = Counter(row["asset"] for row in result["evaluation"]["base_exclusions"])
    exclusion_rows = [[asset, 24 - base_exclusions[asset], strict_counts[asset],
                       metric(broad_metrics, asset, "fixed80")["cases"], 24 - strict_counts[asset]]
                      for asset in ("Visund", "Oseberg", "Troll")]
    reference_rows = []
    for asset in [row["asset"] for row in selected]:
        own = [row for row in result["operating_references"] if row["asset"] == asset]
        reference_rows.append([asset, *[number(next(row["normal_throughput_mcm_d"] for row in own if row["candidate"] == method))
                                      for method in ("max_6m", "p90_6m", "max_12m", "p90_12m", "p90_12m_min10")]])
    effect_rows = [[row["asset"], row["method"], number(row["normal_throughput_mcm_d"]), number(row["technical_capacity_mcm_d"]),
                    number(row["monthly_unavailable_capacity_mcm_d"]), number(row["monthly_loss_mcm_d"]), number(row["delta_known_mcm_d"])] for row in selected]
    physical_examples = examples(result)
    example_rows = [[row["asset"], row["date"], number(row["normal_throughput_mcm_d"]), number(row["technical_capacity_mcm_d"]),
                     number(row["available_capacity_mcm_d"]), number(row["maintenance_loss_mcm_d"])] for row in physical_examples]
    exception_counts = Counter(row["interpretation_v5"] for row in result["signed_notice_ledger"])
    signed_count = sum(row["is_signed_negative"] for row in result["signed_notice_ledger"])
    release_rows = [[row["event_id"], row["asset"], row["kind"], number(row["available_before_mcm_d"]), number(row["available_after_mcm_d"]),
                    number(row["production_change_mcm_d"]), row["reference_evidence"]] for row in result["capacity_release_examples"]]
    gross_rows = [[row["asset"], number(row["marketed_p90_reference"]["normal_throughput_mcm_d"]), number(row["gross_p90_reference"]["normal_throughput_mcm_d"]),
                  number(row["minimum_notified_availability_mcm_d"]), number(row["inlet_fraction_of_gross_threshold_for_binding"]), row["regime"]]
                 for row in result["gross_definition_diagnostics"] if "gross_p90_reference" in row]
    influence_rows = []
    for cohort in ("strict", "research_incomplete_min10"):
        for asset in ("Visund", "Oseberg", "Troll", "Common covered cohort"):
            diffs = []
            for row in result["evaluation"]["leave_one_pair_out"]:
                if row["cohort"] != cohort or row["asset"] != asset or row["method"] != "p90_12m":
                    continue
                baseline = next(other for other in result["evaluation"]["leave_one_pair_out"] if other["cohort"] == cohort and other["asset"] == asset and other["method"] == "fixed80" and other["removed_asset"] == row["removed_asset"] and other["removed_target"] == row["removed_target"])
                diffs.append(row["MAE"] - baseline["MAE"])
            influence_rows.append([cohort, asset, number(min(diffs)) if diffs else "Not assessed", number(max(diffs)) if diffs else "Not assessed"])
    ledger_rows = [[row["event_id"], row["asset"], row["published_at"], row["start_utc"], row["end_exclusive_utc"],
                    row["workbook_source_cell"], row["workbook_schedule_status"] if "workbook_schedule_status" in row else row.get("reason", "Unknown")]
                   for row in result["notice_ledger"] if row["method"] in ("p90_12m", "unassessed", "p90_12m_min10") and
                   (row["method"] != "p90_12m_min10" or row["asset"] == "Oseberg")]
    workbook_rows = [[row["asset"], row["workbook_source_cell"], number(row["embedded_deduction_mcm_d"]), number(row["physical_loss_mcm_d"]),
                      number(row["deduction_only_workbook_minus_physical_mcm_d"]), number(row["delta_change_relative_to_embedded_profile_mcm_d"])]
                     for row in result["workbook_accounting"]["monthly"] if row["method"] == "p90_12m"]
    review = f"""# Norwegian physical maintenance: v5 capacity states and coverage

Research milestone dated 17 November 2026. No operational methodology is adopted.
The question is whether a compatible capacity restriction binds demonstrated
operating throughput, how much production it can remove or release, and what
coverage the evidence supports. Fixed 80% of merged capacity change is the main
quantitative baseline; persistence is secondary. This is not an MAE optimisation.

## Findings and change from v4

Six of ten active nodes, representing sixteen of twenty-four positive November
notices, now have research estimates: Dvalin is supported physical; Visund,
Ormen Lange, Nyhamna, Troll and Oseberg are conditional. Oseberg's current estimate
additionally requires an unapproved incomplete-window rule. Across all twenty-two
starting workbook/notice nodes, sixteen remain not assessed, including twelve
inactive workbook-only nodes. No unsupported node is assigned zero loss.

The v4 findings remain valid under their strict rules. Oseberg is still missing
a strict reference: its negative May 2026 marketed observation remains invalid.
V5 adds a separately labelled eleven-valid-month scenario, not a corrected datum.
Troll adds a conditional field/node experiment and pre-2026 retrospective comparison;
its accepted workbook regression is unchanged. The four original nodes' strict
daily/monthly and network results reproduce v4. V2's central contribution remains
{result['v2_central_contribution_unchanged']:.12f} mcm/d. Original/v2/v3/v4 outputs are preserved.

On a strict common cohort of {strict_counts['Visund']} Visund, {strict_counts['Oseberg']} Oseberg
and {strict_counts['Troll']} Troll monthly pairs, annual-P90 MAE is
{combined_physical['MAE']:.6f} versus {combined_fixed['MAE']:.6f} mcm/d for fixed80.
This narrow revised-history result supports usefulness, not national superiority.
With the separate incomplete-window rule, Oseberg expands to
{metric(broad_metrics,'Oseberg','fixed80')['cases']} pairs and fixed80 MAE
{metric(broad_metrics,'Oseberg','fixed80')['MAE']:.6f} is better than annual-P90
{metric(broad_metrics,'Oseberg','p90_12m')['MAE']:.6f}. No parameter or exclusion is changed to reverse that finding.

## Physical mechanism and quantity definitions

For comparable standard-volume scope, Q is demonstrated normal capability, C the
identified technical state, and A absolute remaining availability, all in mcm/d:

```
production_without = min(Q, C)
production_with = min(Q, A)
loss = max(0, production_without - production_with)
```

Q is not a verified unconstrained forecast. A capacity cut above Q is non-binding;
a shutdown loses achievable production, not automatically 80% of nameplate.
Source-invalid A>C is rejected; descriptive min(Q,C) bounds the counterfactual,
not the source. Historical Q>C exclusions remain. C from a notice can itself be
a restricted baseline: a signed negative U must never be treated as a new C.

The established `frames()` merger takes original one-hour source intervals,
splits at changes/Oslo midnight, and uses the minimum simultaneous absolute A for
the same node. Intervals are weighted by actual 23/24/25-hour local-day duration;
daily rates are then averaged over all calendar days (November denominator 30).
They are calendar-average mcm/d, not an average of active outage days or an
hourly-volume total. Sparse notice hours mean no notified restriction outside
that schedule under an explicit ceiling, not missing production filled by zero.
Incomplete capacity coverage or unknown scope fails rather than returning loss 0.

Each notice has a standalone estimate and a separate attributable joint share.
Tied minimum-A notices share the merged loss equally as bookkeeping, not causal
field allocation. Standalone notice losses must not be added. For Nyhamna the
existing conditional Ormen/Dvalin/Aasta feed calculation subtracts upstream losses
first, then applies only the extra plant constraint. Plant standalone loss,
incremental plant loss and joint subset loss remain separate. No national total
can be made from these overlapping estimates; rich-gas nodes and exits stay unknown.

## Inventory, mappings and current restrictions

Starting inventory: union of nonblank pinned workbook maintenance assets and all
positive notices in the 16 November capture; one zero triplet is excluded from
the positive count. Multiple notices are not multiple physical facilities.
`asset-coverage.csv` retains fields, dependencies, capacity definitions, workbook
paths and reasons for all nodes. `notice-ledger.csv` retains source IDs, revision,
publication, event dates, full-month denominator, overlap and inclusion status.

{markdown_table(['Node','Positive notices','Research classification','Monthly physical loss mcm/d','Reason'], coverage_rows(result))}

The latest refreshed production tail remains August2026. September is the
reference origin (preceding twelve months Sep 2025–Aug 2026), applied descriptively
to pinned November notices. Retrieval date is retained; a source publication
vintage was not established. This is not a point-in-time November forecast.

{markdown_table(['Node','6m max','6m P90','12m max','12m P90 strict','12m P90 min10'], reference_rows)}

All rates above are mcm/d. Visund and Ormen's references exceed November ceilings;
the current bounded-capacity scenario is explicit. Annual capability can exceed
expected summer production, while six-month references can be depressed by
maintenance. Decline, compression changes and offtake mean neither is automatically
expected monthly production. Existing v4 seasonal/regime diagnostics remain evidence;
there is no fitted seasonal correction. Troll's gas/oil-system scope and downstream
Kollsnes processing basis remain conditional.

## Missing production and the research-only incomplete window

SODIR's own field page repeats Oseberg May 2026 saleable gas -0.007109 bcm.
The refresh confirms the value; no explanation of the accounting/allocation
revision was established. It is not negative physical production or a capacity
upgrade. The whole four-field aggregate month is excluded, rather than adding
the negative value, dropping one component or substituting a fabricated number.

The predefined experimental rule needs at least 10 valid group months in the
preceding 12; it never imputes values. Linear P90 is calculated from those valid
observations. Minimums9,10,11 all produce current Q 25.604774 mcm/d from 11 months;
minimum 12 fails. The resulting November loss is 2.635835 mcm/d. Missingness can be
informative: excluding a very low maintenance month can raise capability. This
rule requires approval and regime review; it is not an accepted quality change.
Earlier invalid June 2023 Oseberg component observations remain excluded in history.

## Unresolved rich-gas and exit scope

Targeted retrieval found field gross-gas observations, but not matching node
inlet or gas injection/fuel/export reconciliation. An older duplicate Åsgard
identity ends in April2026; it is excluded in favour of the later complete
lower-case `asgard` identity, never summed. The diagnostic below uses measured
definitions separately, not a rich-to-dry conversion or a physical loss estimate.

{markdown_table(['Node','Marketed P90','Gross P90','Minimum notified A','A / gross P90','Regime'], gross_rows)}

The final ratio is a threshold: an unknown fraction of gross gas must actually
reach the inlet above that ratio to bind A. It is not an estimated conversion.
Kristin is especially sensitive near this boundary. Gross wellbore gas can
include reinjection/fuel; marketed gas can exclude liquid components or reflect
allocation. Neither guarantees an entry-node counterfactual. Åsgard also has
Halten Øst ramp-up, Kristin hosts Tyrihans/Maria, and Njord hosts Hyme/Bauge/Fenja
after its restart. Zero satellite marketed entries do not prove no physical feed.
These three nodes remain not assessed. St Fergus receives both Norwegian and
British gas; alternative-route spare capacity and dated Norwegian allocation are
missing. A Vesterled connection alone does not turn its restriction into production loss.

## Current daily/monthly accounting and workbook comparison

{markdown_table(['Node','Reference','Q','C','Merged unavailable mean','Physical loss mean','Delta known'], effect_rows)}

All figures are monthly-average mcm/d except Q/C rates. The pinned elapsed cutoff
is 15 completed November days, retained for continuity. Signed effects K_E and K_R
are minus daily loss averaged separately over elapsed/remaining days, and
`delta_known = R/D * (K_R-K_E)`. Positive means recovery from the observed MTD
maintenance conditions. It is not an addition to a workbook-incremental estimate.

{markdown_table(['Node','Interval date','Q','C','A','Loss rate'], example_rows)}

These are real binding/non-binding intervals, not observed causal production losses.
The daily chart shows daily averages of interval minima; averaging A before taking
min(Q,A) can give a different result and is not the calculation used.

{markdown_table(['Node','Workbook input','Embedded deduction','Physical loss','Embedded minus physical','Delta change vs dated Excel profile'], workbook_rows)}

Workbook comparisons are maintenance deduction-only at fixed gross methodology,
not revised operational forecasts. Excel already includes Visund/Ormen/Dvalin
maintenance. Workbook source→deduction→net paths remain in the ledgers; dated
profiles reconcile before schedule comparison. Visund's existing production
clipping diagnostic is retained in the earlier evidence. Oseberg's grouped node
and Troll's regression do not permit a like-for-like field deduction subtraction.
No Excel event identity/vintage is claimed merely from compatible schedule dates.
Future-unplanned maintenance and selected field adjustments remain separate.

Nyhamna's central conditional incremental plant loss remains 0 after upstream
restrictions. This depends on the three-feed, volume-basis scenario: inherited
basis-factor and omitted-feed sensitivities are retained in results.json, not
asserted conversions. No national estimate follows from a non-binding subset.

## Signed capacity evidence, recoveries, tests and upgrades

The exception ledger contains {len(result['signed_notice_ledger'])} records:
{signed_count} have negative unavailable capacity, while the remaining records
have inconsistent positive capacity identities. All original signs, source IDs,
timestamps, descriptions and exclusions are retained. Categories:

{markdown_table(['Interpretation','Records'], list(exception_counts.items()))}

Only identified absolute states are passed to `capacity_transition()`, which calls
the same `throughput_loss()` before and after. A release reduces existing loss
at most; extra availability above achievable throughput creates no gas. A
confirmed technical upgrade may change C at its effective interval, but only
with independent evidence. A temporary test expires; it is not a permanent upgrade.

{markdown_table(['Notice','Node','Type','A before','A after','Interval production change','Reference evidence'], release_rows)}

Oseberg 2024-360 has baseline 20.5 exactly matching concurrent2024-85 at every
release hour, with independent C 27. The release raises A to 26 for one day and
reduces merged September loss from 4.198421 to 4.015087 mcm/d: +0.183333 in the
full-month mean. It modifies the identified parent only; unrelated constraints
remain in the envelope. The signed U=-5.5 is not a negative outage or C20.5.

Ormen 2025-264-A continues the immediately previous A11 baseline and raises it
to 16 within known C 18.6. Only its first 24h are illustrated (+5 active-rate,
+0.166667 full-June mean if that baseline persisted). The next stage A24 exceeds
the independent ceiling and stays unresolved.2025-265 says capacity rises to 31
from 1 July but reports A 32 before that date: neither an invented C 32 nor a
premature 31 is admitted. No validated real permanent-upgrade loss is claimed.

Troll 2023-308-D is explicitly testing/ramp-up. Its 70→75 baseline matches308-C
with C125 for 16h 18m. The final 42m conflict with the successor's changed absolute
state, so remain unresolved. The matched isolated test can release 5 mcm/d,
equivalent to 0.113194 over September if its baseline persisted; this is not a
joint monthly forecast or new accuracy case. Synthetic tests verify non-binding
releases/tests and confirmed upgrades, including no production gain above Q.

## Historical evaluation, baselines and exclusions

Target: monthly marketed production rate in 2024–2025. Prediction equals the prior
observed month plus estimated reduction in maintenance loss. Persistence uses
zero change; fixed80 uses 0.8 times the difference in merged unavailable-capacity
means. Physical candidates use prior-only six/twelve-month max or linear P90,
held constant for both months of each pair. Bias is predicted minus observed.
Production is converted from bcm/month by 1000/calendar days. No target-month
observation enters Q. No Excel historical forecast vintage is suitable, so Excel
remains descriptive. Signed releases, temporary tests and upgrades are not scored.

The original v3 Visund/Oseberg eligibility is retained before adding annual-window
requirements. Troll uses identical original rules: complete six-month history,
valid target/reference, no signed or identity anomaly in either month, a notified
ceiling, monthly ceilings within 5% and prior six-month maximum≤pair C. For each
cohort all four physical candidates also satisfy their window and ceiling gates.
No cap/repair of invalid capacity or negative production occurs. The incomplete
cohort is explicitly additional research, not an approved relaxation. The
`historical-exclusions.csv` and `historical-eligibility.csv` files retain all reasons.

{markdown_table(['Node','Original gates eligible /24','Strict annual common','Research min10 common','Excluded from strict /24'], exclusion_rows)}

All twenty-four original Åsgard pairs remain scope-excluded in the retained v3
evidence. The strict annual ceiling gate still removes Visund's influential
May2024 shutdown. None of this strict cohort's monthly losses exceeds half of
its reference rate: large-shutdown accuracy is not newly established. Real
November shutdown intervals and synthetic full/partial loss constraints are
covered by the calculation/tests. Oseberg August2024 target production exceeds
the notified pair ceiling and is flagged, not capped or filtered after observing
the target. It reinforces the conditional field/node capacity interpretation.

{markdown_table(['Cohort','Node/cohort','Method','Pairs','MAE','RMSE','Bias'], metric_rows(result))}

These compare identical cases within each cohort. The expanded cohort has more
Oseberg pairs; its MAE must not be compared with the strict MAE as a pure method
change. The aggregate is a pool of field-month errors, not a national-production
forecast score; Troll contributes seven of thirteen strict pairs. V3's broader
mixed result remains valid and cannot be replaced by this selected cohort.

{markdown_table(['Cohort','Node/cohort','Min leave-one-out P90 minus fixed80 MAE','Max'], influence_rows)}

Negative differences favour annual P90. Removing individual cases does not reverse
the common-cohort comparison, but field rankings and small samples remain material.
Troll's August 2024 recovery is influential. Recovery/restriction subgroup metrics,
binding/non-binding days, shutdown losses and every monthly prediction/error are
exported for inspection. These are descriptive revised-history comparisons, not
causal attribution or real-time validation: source publication lags, revised
production vintages and origin-known schedules were not reconstructed. The
protected 2026 holdout is excluded from all fitting and scoring.

## Sources, provenance and reproducibility

The authoritative calculation is `norway.analysis.maintenance_states_research`;
both reports read its results.json. Source retrieval is separate in
`maintenance_states_inputs`; rendering never fetches observations or recalculates
physical losses. Raw production refresh/historical and Troll notice captures are
preserved beside the results with exact queries, IDs, retrieval timestamps and
date bounds. Existing pilot/v3/v4 captures retain precedence for scored overlap.
Source metadata checks validate natural_gas/monthly/bcm; invalid observations are
listed in production-exclusions.csv. Captured source warnings remain evidence.

"""
    for source in result["scope_evidence"]:
        review += f"- {source['url']} (checked {source['checked_date']}): {source['finding']} {source['consequence']}\n"
    review += "\nInherited topology sources are retained in scope-evidence.json and the preserved v3/v4 reviews.\n\n"
    review += markdown_table(["Notice", "Node", "Published", "Start UTC", "End exclusive UTC", "Workbook input", "Workbook schedule/evidence status"], ledger_rows)
    review += """

Replay from the repository with the mandated interpreter and existing dependencies:

```powershell
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_states_research
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_states_report
& '../.envs/env1.0/python.exe' -X utf8 -B -m pytest norway/tests/test_maintenance_throughput.py norway/tests/test_maintenance_coverage.py norway/tests/test_maintenance_states.py norway/tests/test_maintenance_impact_reconciliation.py -q -p no:cacheprovider --junitxml=outputs/norway_review/maintenance-states_20261117-v5/tests.xml
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.verify_maintenance_states
```

`--collect` on the inputs module is optional, read-only and skips existing captures;
replay is offline. No dependencies are installed. `manifest.json` records source,
input and output hashes because experimental code is uncommitted. `tests.xml`,
`verification.json` and safety receipts record actual checks and limits. Existing
timedelta deprecation warnings remain in protected interval/adapter code. No
browser, screenshot or PDF verification is performed; final visual acceptance
belongs to the user. Passing tests does not establish operational readiness.

## Code quality and proposed next decision

The existing pure `maintenance_throughput.py` remains the single field/state
calculation boundary. Its default strict results remain unchanged. The optional
incomplete reference and before/after capacity-state comparison are small explicit
extensions; interval-specific C is supported without silently inventing it. No
asset-specific loss engine, fitted coefficient, dependency or framework is added.
Loading/validation, reference estimation, loss, calendar aggregation, evaluation
and rendering remain separate. Simple dictionaries carry rates, units, dates,
source IDs and explanations; no dashboard imports enter the core. The bounded
case-study matching is experimental evidence, not an automatic maintenance loader.

Recommend strict 12-month P90 as the simple provisional capability default, with
max12 and six-month references as regime diagnostics. Do not tune a coefficient
to outperform fixed80. Review the incomplete-window minimum 10 proposal separately;
use unknown when it or physical scope is unapproved. Keep the rich-gas and StFergus
blocks explicit until dated net inlet/export/routing evidence can support them.

The evidence supports a limited, labelled read-only research shadow as a next
approved milestone, not immediate general integration. Dvalin has the strongest
physical basis; Visund/Ormen/Nyhamna retain conditional scope and ceiling sensitivities;
Troll needs scope approval and must coexist with its regression; Oseberg additionally
needs missing-data approval. Before implementation, approve those scope labels,
obtain sufficiently current production and notice refreshes with explicit vintages,
identify signed-state ancestry/effective ceilings and propagate unknowns. No
national additive forecast, production waterfall change, field adjustment,
future-unplanned change or Excel edit is authorised by this result.
"""
    (OUTPUT / "review.md").write_text(review, encoding="utf-8")

    chart_objects = figures(result)
    save("charts.json", {name: json.loads(chart.to_json()) for name, chart in chart_objects.items()})
    def chart(name):
        return f'<div id="{name}" class="chart"></div>'
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Norwegian maintenance v5 — physical coverage and releases</title>
<style>body{{font:16px/1.5 Arial,sans-serif;color:#0A1728;background:#F1F4F6;margin:0}}main{{max-width:1120px;margin:auto;background:white;padding:24px 30px}}h1{{font-size:28px;margin:0 0 10px}}h2{{font-size:21px;margin:30px 0 8px}}p{{margin:8px 0 14px}}a{{color:#AC0B3D}}.chart{{width:100%}}.table-wrap{{overflow:auto}}table{{border-collapse:collapse;width:100%;font-size:14px}}th,td{{text-align:left;vertical-align:top;border-bottom:1px solid #CDD4DB;padding:9px}}details{{margin:18px 0}}summary{{cursor:pointer;font-weight:bold}}.note{{border-left:3px solid #AC0B3D;padding-left:12px}}@media(max-width:650px){{main{{padding:16px}}h1{{font-size:24px}}}}</style></head><body><main>
<h1>Physical coverage expands; capacity released is not always gas recovered</h1>
<p>Norwegian maintenance v5 · research snapshot, November 2026 · no operational adoption.</p>
<p>Six active nodes have physical or conditional estimates, covering sixteen of twenty-four positive notices. Oseberg requires a research-only incomplete window; Troll uses a conditional field/node mapping. Eight notices on four nodes remain <strong>not assessed</strong>.</p>
{chart('coverage')}
<p class="note">Dvalin is the supported physical case. Visund, Ormen Lange, Nyhamna, Oseberg and Troll are conditional. Missing evidence is unknown loss. Twelve workbook-only nodes are inactive in this notice snapshot.</p>
<h2>Available capacity matters only below achievable throughput</h2>
<p>Compare production without maintenance, min(Q,C), with production under the restriction, min(Q,A). Q is demonstrated operating capability; C is technical capacity and A remaining availability, all in mcm/d. Loss is the positive difference. Q uses prior 12-month P90; maximum and six-month references are diagnostics.</p>
{chart('monthly-loss')}
<p>November monthly-average losses are standalone node estimates. Nyhamna adds zero loss in the central conditional network after upstream restrictions. Its omitted-feed and volume-basis sensitivities remain material. Neither these bars nor standalone notices form a national total.</p>
{chart('daily-mechanism')}
<p>Daily values average interval calculations over the Oslo calendar day; monthly losses divide by all 30 days. The selector exposes binding and non-binding periods. Simultaneous notices use the lowest available capacity, avoiding duplicate loss.</p>
{html_table(['Real case','Date','Normal Q','Capacity C','Available A','Estimated loss'],example_rows)}
<details><summary>Reference windows, missing observations and workbook accounting</summary>
<p>Production refreshed on 17 November still ends August 2026. These capability references are descriptive, not point-in-time November forecasts. SODIR confirms Oseberg’s May value of −0.007109 bcm; its accounting cause is unknown and the invalid observation stays excluded. Minimum 10 of 12 valid months is a separate proposal, not an adopted rule.</p>
{html_table(['Node','6m max','6m P90','12m max','Strict 12m P90','Research min10'],reference_rows)}
<p>Oseberg’s minimum 9/10/11 cases use eleven valid months and agree; minimum 12 fails. Decline, compression changes, maintenance and new feeds can make capability differ from expected unconstrained monthly production.</p>
{html_table(['Node','Excel input','Embedded deduction','Physical loss','Embedded minus physical','Schedule delta change'],workbook_rows)}
<p>These compare deductions and dated maintenance profiles, holding gross methodology separate. They are not revised forecasts or extra waterfall contributions. Troll’s regression, Excel, future-unplanned maintenance and field adjustments are preserved.</p></details>
<h2>Recovery and upgrade records need an identified baseline</h2>
<p>The exception ledger retains {signed_count} signed negative-capacity records and eighteen positive identity inconsistencies. A signed negative U can describe a release or test from a restricted baseline; it is not an absolute technical ceiling. Availability above Q creates no automatic gas gain.</p>
{chart('capacity-releases')}
<p>These are estimated state responses, not observed causal production gains. Oseberg’s matched one-day release changes its September monthly mean by +0.183 mcm/d. Ormen’s first release day and Troll’s matched 16h 18m test are isolated comparisons. Later unmatched states remain unresolved; the test does not become a permanent upgrade.</p>
<p>Ormen’s claimed future ceiling of 31 mcm/d conflicts with reported availability of 32 before the effective date. No ceiling or conversion is invented. Non-binding releases and confirmed upgrades are tested with synthetic states; no validated real permanent-upgrade effect is claimed.</p>
<h2>Physical estimates help on the common sample; the evidence remains conditional</h2>
{chart('historical-errors')}
<p>The strict sample has {strict_counts['Visund']} Visund, {strict_counts['Oseberg']} Oseberg and {strict_counts['Troll']} Troll monthly pairs. Every method uses identical eligible cases within the selected cohort. Annual-P90 common MAE is {number(combined_physical['MAE'])} versus {number(combined_fixed['MAE'])} for fixed80. Troll contributes most pairs. This is not a national score.</p>
<p>The experimental incomplete-window cohort adds Oseberg cases; there fixed80 performs slightly better for Oseberg ({number(metric(broad_metrics,'Oseberg','fixed80')['MAE'])} versus {number(metric(broad_metrics,'Oseberg','p90_12m')['MAE'])} mcm/d). Do not compare different cohorts as if only the method changed. V3’s broader mixed result remains valid.</p>
<details><summary>How outcomes were compared, and the limits</summary><p>Predict the target monthly marketed-gas rate from the previous month plus the estimated reduction in maintenance loss. Fixed80 uses 80% of the merged unavailable-capacity change; persistence uses zero change. References use only preceding observations. Original quality gates are retained; the strict cohort also requires complete annual windows and normal rates within the unchanged pair ceiling. The incomplete cohort is separately labelled research. Signed releases, tests and upgrades are not scored.</p>
<p>The annual gate excludes Visund’s influential May 2024 shutdown, so this sample does not newly establish large-shutdown accuracy. An Oseberg target above the notified ceiling remains flagged, not capped or removed after observing the outcome.</p>
<p>These are revised-history retrospective comparisons. Publication lags and origin-known schedules were not reconstructed. No protected 2026 outcome is fitted or scored; no historical Excel forecast vintage is suitable. Leave-one-out checks retain the common-cohort advantage but do not establish wider superiority. Full RMSE, signed bias, individual errors, influential cases and exclusions are in the evidence.</p></details>
<h2>Four active nodes still need a meaningful volume or route basis</h2>
<p>Åsgard, Kristin and Njord have connected-field gross and marketed observations. Gross wellbore gas is not measured rich-gas inlet; marketed dry gas is not silently equated to that inlet. St Fergus combines Norwegian and British flows, with alternative-route availability unresolved.</p>
<details><summary>Every active node and the remaining scope decisions</summary>{html_table(['Node','Notices','Classification','Monthly loss mcm/d','Reason'],active)}
{html_table(['Node','Marketed P90','Gross P90','Minimum A','A/gross threshold','Regime'],gross_rows)}
<p>The threshold is diagnostic: the unknown inlet fraction of gross output must exceed it to bind. It is not a conversion factor or an estimate of dry-gas production lost.</p></details>
<h2>Next decision: approve a limited research shadow scope</h2>
<p>Keep strict 12-month P90 as the simple provisional capability reference, with maximum and shorter-window regime checks. Review Troll scope and Oseberg’s incomplete-window proposal separately. A labelled read-only shadow is a defensible next milestone after approval, current references and notice vintages, identified capacity-state ancestry and explicit unknown handling. Broad national integration remains blocked by rich-gas and route scope.</p>
<p><a href="review.md">Detailed review</a> · <a href="results.json">Authoritative results</a> · <a href="asset-coverage.csv">All nodes</a> · <a href="notice-ledger.csv">Notice reconciliation</a> · <a href="historical-comparisons.csv">Individual comparisons</a> · <a href="signed-notices.csv">Signed and inconsistent capacity evidence</a> · <a href="verification.json">Verification</a></p>
</main><script>{get_plotlyjs()}</script><script>
"""
    for name, figure in chart_objects.items():
        payload = figure.to_json().replace("</", "<\\/")
        html += f"var spec = {payload}; Plotly.newPlot({json.dumps(name)}, spec.data, spec.layout, {{responsive:true,displaylogo:false,modeBarButtonsToRemove:['lasso2d','select2d']}});\n"
    html += "</script></body></html>"
    (OUTPUT / "report.html").write_text(html, encoding="utf-8")
    save("report-tables.json", {"coverage": active, "references": reference_rows, "workbook": workbook_rows,
                                "examples": example_rows, "metrics": metric_rows(result), "gross": gross_rows})


if __name__ == "__main__":
    render()
