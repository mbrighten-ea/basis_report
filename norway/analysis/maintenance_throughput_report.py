"""Render the v3 research result; no source requests or physical calculations."""
from __future__ import annotations

from html import escape
import json

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs
from plotly.subplots import make_subplots

from norway.analysis.maintenance_throughput_inputs import OUTPUT, read_json, write_json

METHOD_LABELS = {
    "persistence": "Persistence", "fixed80": "Fixed 80%",
    "rolling_max": "Physical: six-month max", "p90": "Physical: six-month P90",
}
COLOURS = ["#687582", "#A61F3F", "#50729F", "#7AA64E"]


def number(value):
    return "Not assessed" if value is None else f"{value:.3g}"


def markdown_table(headers, rows):
    def cell(value):
        return str(value).replace("|", " / ").replace("\n", " ")
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    lines.extend("| " + " | ".join(cell(value) for value in row) + " |" for row in rows)
    return "\n".join(lines)


def html_table(headers, rows):
    head = "".join(f"<th>{escape(str(value))}</th>" for value in headers)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(value))}</td>" for value in row) + "</tr>" for row in rows)
    return f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def selected_examples(result):
    examples = result["evaluation"]["interval_examples"]
    binding = max((row for row in examples if row["method"] == "rolling_max" and row["asset"] == "Visund"), key=lambda row: row["maintenance_loss_mcm_d"])
    nonbinding = next(row for row in examples if row["kind"] == "non_binding")
    return [binding, nonbinding]


def metric(result, asset, method, subset="all eligible"):
    return next(row for row in result["evaluation"]["metrics"] if row["asset"] == asset and row["method"] == method and row["subset"] == subset)


def figures(result):
    evaluation = result["evaluation"]
    assets = ["Visund", "Oseberg"]
    metrics = make_subplots(rows=1, cols=2, subplot_titles=["Mean absolute error", "Root mean squared error"])
    errors = make_subplots(rows=2, cols=1, subplot_titles=["Visund", "Oseberg group"], vertical_spacing=0.15)
    normals = make_subplots(rows=2, cols=1, subplot_titles=["Visund", "Oseberg group"], vertical_spacing=0.15)
    for index, (method, label) in enumerate(METHOD_LABELS.items()):
        own_metrics = [next(row for row in evaluation["metrics"] if row["asset"] == asset and row["subset"] == "all eligible" and row["method"] == method) for asset in assets]
        for col, key in enumerate(("MAE", "RMSE"), start=1):
            metrics.add_trace(go.Bar(name=label, x=["Visund", "Oseberg group"], y=[row[key] for row in own_metrics],
                                     marker_color=COLOURS[index], legendgroup=method, showlegend=col == 1,
                                     text=[number(row[key]) for row in own_metrics], textposition="outside"), row=1, col=col)
        for row_number, asset in enumerate(assets, start=1):
            own = [row for row in evaluation["comparisons"] if row["asset"] == asset]
            errors.add_trace(go.Scatter(name=label, x=[row["target"] for row in own], y=[row[method + "_error_mcm_d"] for row in own],
                                        mode="markers", marker={"color": COLOURS[index], "symbol": ["circle", "square", "diamond", "x"][index], "size": 9},
                                        legendgroup=method, showlegend=row_number == 1), row=row_number, col=1)
    for row_number, asset in enumerate(assets, start=1):
        own = [row for row in evaluation["comparisons"] if row["asset"] == asset]
        # Only evaluated origins are plotted; gaps are visible, never interpolated.
        for name, key, colour in [("Observed target", "target_observed_mcm_d", "#0A1728"),
                                  ("Six-month max", "rolling_max_normal_mcm_d", COLOURS[2]),
                                  ("Six-month P90", "p90_normal_mcm_d", COLOURS[3]),
                                  ("Notified pair ceiling", "technical_capacity_mcm_d", COLOURS[1])]:
            normals.add_trace(go.Scatter(name=name, x=[row["target"] for row in own], y=[row[key] for row in own], mode="markers",
                                         marker={"color": colour, "size": 8}, showlegend=row_number == 1), row=row_number, col=1)
        errors.add_hline(y=0, line_color="#CDD4DB", row=row_number, col=1)
    mechanism = go.Figure()
    examples = selected_examples(result)
    labels = [f'{row["asset"]} · {row["date"]}<br>{"max" if row["method"] == "rolling_max" else "P90"} candidate' for row in examples]
    for name, key, colour in [("Normal throughput proxy", "normal_throughput_mcm_d", COLOURS[2]),
                              ("Restricted available capacity", "available_capacity_mcm_d", COLOURS[1]),
                              ("Estimated production with restriction", "production_with_maintenance_mcm_d", COLOURS[3])]:
        mechanism.add_trace(go.Bar(name=name, x=labels, y=[row[key] for row in examples], marker_color=colour,
                                   text=[number(row[key]) for row in examples], textposition="outside"))
    output = {"error-metrics": metrics, "pair-errors": errors, "normal-throughput": normals, "binding-examples": mechanism}
    for identifier, figure in output.items():
        figure.update_layout(template="plotly_white", font={"family": "Arial, sans-serif", "color": "#0A1728", "size": 13},
                             margin={"l": 58, "r": 24, "t": 54, "b": 80}, height=470 if identifier in ("error-metrics", "binding-examples") else 620,
                             legend={"orientation": "h", "y": -0.19}, barmode="group", hovermode="closest")
        figure.update_yaxes(title_text="mcm/d", rangemode="tozero" if identifier != "pair-errors" else "normal")
        if identifier in ("normal-throughput", "pair-errors"):
            figure.update_xaxes(type="date", tickformat="%b %Y")
    return {identifier: json.loads(figure.to_json()) for identifier, figure in output.items()}


def review(result):
    evaluation = result["evaluation"]
    metric_rows = [[row["asset"], METHOD_LABELS[row["method"]], row["cases"], number(row["MAE"]), number(row["RMSE"]), number(row["bias"])]
                   for row in evaluation["metrics"] if row["subset"] == "all eligible"]
    example_rows = [[row["asset"], row["date"], row["target_origin"], row["method"], ", ".join(row["notice_ids"]),
                     number(row["technical_capacity_mcm_d"]), number(row["normal_throughput_mcm_d"]), number(row["available_capacity_mcm_d"]),
                     number(row["maintenance_loss_mcm_d"])] for row in selected_examples(result)]
    pair = next(row for row in evaluation["comparisons"] if row["asset"] == "Visund" and row["target"] == "2024-05")
    exclusions = [[row["asset"], row["target"], "; ".join(row["reasons"])] for row in evaluation["exclusions"]]
    sources = result["primary_sources"]
    visund = {method: metric(result, "Visund", method) for method in METHOD_LABELS}
    oseberg = {method: metric(result, "Oseberg", method) for method in METHOD_LABELS}
    lines = ["# Maintenance throughput research v3 — 16 November 2026", "",
        "## Finding and decision", "",
        f"The extension does **not** establish general superiority of physical throughput estimates. On {visund['p90']['cases']} unchanged Visund pairs, P90 MAE is {number(visund['p90']['MAE'])} mcm/d and maximum MAE is {number(visund['rolling_max']['MAE'])}, versus {number(visund['fixed80']['MAE'])} for fixed 80% and {number(visund['persistence']['MAE'])} for persistence. On {oseberg['fixed80']['cases']} conditional Oseberg-group pairs, fixed 80% is better: MAE {number(oseberg['fixed80']['MAE'])} versus {number(oseberg['rolling_max']['MAE'])} (maximum) and {number(oseberg['p90']['MAE'])} (P90). Åsgard is not assessed because node/field volume scope is incompatible without further reconciliation.", "",
        "These are revised-history, conditional monthly-change comparisons, **not real-time forecast validation**, causal outage-impact observations or national forecast scores. No physical candidate is selected for operational adoption. The bounded Oseberg group is an explicit research assumption. No national effect or unsupported processing deduction is added.", "",
        "Recommended next decision: retain the reusable physical boundary as experimental; approve or reject the Oseberg marketed-equivalent scope before further validation. Obtain a dated, compatible Åsgard entry-flow/feed basis before assessing that field. Neither candidate currently warrants wider production integration.", "",
        "## Test, baseline and protected boundary", "",
        "Question: does estimating achievable normal throughput distinguish binding restrictions sufficiently well to improve monthly production-change estimates beyond Visund? Targets are January 2024–December 2025. Four predefined methods are compared on exactly the same eligible pairs per field. The candidate definitions and exclusions are saved in `evaluation-protocol.json` before scoring. Nothing is tuned on the protected 2026 holdout; it is excluded before numeric conversion. Current November 2026 Excel cells are read only for the separately labelled descriptive comparison.", "",
        "The accepted v2 denominator and accounting findings are inherited, not reopened. Its seven Visund maximum-candidate errors and selected November contribution remain identical. The original pilot and every v2 artifact, workbook, operational forecast, dashboard, field adjustments and future-unplanned estimator are protected by file hashes. See `safety-before.json`, `safety-after.json`, `tests.xml`, `verification.json` and `manifest.json`.", "",
        "## Physical mechanism and accounting", "",
        "All throughput/capacity/loss rates are mcm/d. Q is an estimated achievable normal rate, C is a notified pair ceiling (not independently verified nameplate capacity), and A is effective available capacity in an interval:", "",
        "```text\nwithout = min(Q, C)\nwith = min(Q, A)\nloss = max(0, without - with)\n```", "",
        "A restriction is non-binding when A ≥ min(Q,C). The zero loss then follows from the physical equation, with a diagnostic; it is never a substitute for missing scope. Invalid C/A/U triplets retain existing source rejection. Q>C is mathematically handled by the equation but remains excluded from historical scoring under the stricter v2 policy, for every candidate including P90.", "",
        "The existing unmodified v2 `frames()` merger splits source-hour intervals at every change and Oslo midnight, uses the minimum active absolute A per asset, and does not sum overlapping notices. The pair ceiling is the larger notified monthly ceiling; >5% month-to-month mismatch is excluded. If only one month supplies a ceiling, it is explicitly inherited for the other month. Outside captured notice intervals the schedule asserts no additional known restriction; that does not prove absence of all maintenance. Invalid/missing source records are not filled with zero.", "",
        "Daily loss is the weighted mean of interval rates using fractions of the actual 23/24/25-hour Oslo day. Monthly loss is the sum of daily means divided by all calendar days. This preserves v2's calendar-day convention, including DST; it is not an independent elapsed-hour monthly-volume convention. Sparse/partial-hour notices keep their actual duration. Available-capacity loss uses C−A on the same merged schedule and denominator.", "",
        "`monthly-effects.csv` preserves merged standalone field losses and monthly contributions allocated among the notices tied at minimum A. Equal allocation is an accounting convention, not a causal identification of each notice's impact. Contributions sum to merged field loss. They must not be added to standalone effects. No downstream plant effects are calculated here; field/node outputs cannot be summed into a national adjustment. `daily-effects.csv` repeats a reference month under different target origins/Q values: group by asset, target_origin, method and effect_month, never sum across forecast origins.", "",
        "For each historical target t, the prediction is Y(t−1)+L(t−1;Q_t)−L(t;Q_t), using the same origin-specific Q_t and C for both months. Persistence sets the change to zero (it keeps the prior production pace/known-loss state). Fixed 80% substitutes 0.8×[merged unavailable capacity(t−1)−merged unavailable capacity(t)]. Physical candidates substitute their estimated loss difference. Positive change means recovery. A signed negative-capacity recovery notice remains excluded evidence, whereas recovery when an ordinary positive outage ends is captured by this difference.", "",
        "This evaluates a month-on-month production-change mechanism, not the within-month MTD formula or the full Excel forecast. For eventual MTD use, daily signed known effects K=−loss would enter R/D×(K_R−K_E), separately from workbook-incremental maintenance and future unplanned risk. No live waterfall is changed or reconstructed by this experiment.", "",
        "## Normal throughput, timing and regimes", "",
        "Maximum and P90 use exactly the six observation months preceding nominal target-month start. With six equally weighted observations, linearly interpolated P90 is the mean of the highest two. Target-month production never estimates Q. No longer-window candidate is introduced. `normal-proxies.csv` records every contributing month/rate, months setting the maximum, the maximum-to-second-highest gap and the last-three/first-three median ratio. These diagnostics expose decline, step changes and sensitivity to one high month without fitting a correction.", "",
        "Monthly production rates are derived from the established NPD marketed natural-gas bcm series: bcm×1000/calendar days. Observed maxima are proxies for achieved monthly throughput, not verified unconstrained capacity or within-day peaks. Maintenance in prior months can bias either candidate downward; maximum can lag decline and P90 can suppress a genuine new operating regime. Historical production is revised current data, and original monthly publication lags are not reconstructed. In particular the preceding month's final observation need not have been available on day one. The nominal origin is an alignment device, not a point-in-time forecast claim.", "",
        "Across eligible origins, the ratio of the last three to first three input-month medians ranges from 0.573 to 4.14 for Visund and 0.772 to 1.68 for the Oseberg group. The maximum minus second-highest input gap ranges from 0.0840 to 1.99 mcm/d and 0.170 to 1.07 respectively. These are substantial operating changes, influenced by maintenance as well as regime; neither rolling candidate removes that ambiguity. A longer window is not tuned to improve scores.", "",
        "Gassco historical notices are captured as held at 31 December 2025, not at each target origin; schedules can contain revisions and unplanned events published later than that origin. Results are conditional on the eventual recorded known schedule and cannot prove advance forecasting skill.", "",
        "## Physical scope and source suitability", "",
        markdown_table(["Scope", "Counterfactual", "Evidence and limitation"], [[asset, ", ".join(scope["fields"]), scope["explanation"]] for asset, scope in result["scope_assumptions"].items()]), "",
        "Visund continues the v2 conditional single-field correspondence. Kollsnes and other simultaneous network effects have not been independently screened; monthly errors also reflect non-maintenance changes. Oseberg's four-field marketed-equivalent group is supported by field-centre links and Tune's injection/export-rights arrangement; it is not direct entry-node metering. Production allocation, injection, equivalent sales rights and bypass/routing can still differ from Gassco capacity scope. The group assumption is provisional, not an accepted production-method change.", "",
        "Oseberg is not assumed to follow monotonic depletion: increasing gas offtake, dedicated gas wells from 2023 and Tune restarting in 2024 can change the regime. Åsgard additionally has Mikkel/Morvin/other satellite feeds and rich-gas transport to Kårstø before NGL removal. A sum of licence marketed gas without a reconciled volume basis is insufficient. Halten East appears during 2025; absent earlier observations are not silently zero-filled. No fixed-80 result is substituted and called physical. Collected component series are descriptive evidence only for this unresolved scope.", "",
        "All scored normal windows have at least one catalogued restriction; none demonstrates six proven unconstrained months. Missing downstream coverage, incomplete capture beyond the selected nodes and monthly smoothing limit attribution. No source clipping or threshold relaxation is used.", "",
        "## Results and errors", "",
        "Error = prediction − observed target; positive bias means overprediction. MAE is mean absolute error; RMSE penalises large misses more heavily. All errors are monthly-average mcm/d. Samples overlap in time and rolling inputs, so they are not independent statistical trials.", "",
        markdown_table(["Field/scope", "Method", "Eligible pairs", "MAE", "RMSE", "Signed bias"], metric_rows), "",
        "The fixed80 comparator is only a baseline; it is not adopted as a gas-loss conversion. No pooled national metric is reported, because pooling conditional scopes and correlated monthly pairs could conceal the Oseberg result.", "",
        "Two eligible target observations exceed the notified pair ceiling: Visund April 2025 is 15.1926 versus C=15.0 (+1.28%); Oseberg group August 2024 is 27.2078 versus C=26.5 (+2.67%). This challenges treating the notice ceiling as a permanent technical maximum and supports conditional, rather than verified, node compatibility. Both cases remain scored: excluding them using the target outcome would alter the accepted protocol. No capacity or observation is capped to remove the discrepancy.", "",
        "### Large shutdowns, recoveries and influence", "",
    ]
    for asset, summary in result["diagnostics"].items():
        lines.append(f"**{asset}:** {summary['eligible']} eligible / {summary['excluded']} excluded of 24; change types {summary['change_types']}. Target observations above the pair ceiling: {summary['target_observation_above_ceiling'] or 'none'}. Reason counts are non-exclusive: {summary['exclusion_reason_counts_nonexclusive']}.")
        lines.append("")
        for candidate, rows in summary["leave_one_pair_out_candidate_minus_fixed80_MAE"].items():
            if rows:
                low = min(rows, key=lambda row: row["MAE_difference_from_fixed80"])
                high = max(rows, key=lambda row: row["MAE_difference_from_fixed80"])
                lines.append(f"- {METHOD_LABELS[candidate]} minus fixed80 MAE after removing one pair: {number(low['MAE_difference_from_fixed80'])} (remove {low['removed_target']}) to {number(high['MAE_difference_from_fixed80'])} (remove {high['removed_target']}) mcm/d; negative favours the physical candidate.")
        lines.append("")
    subset_rows = [[row["asset"], row["subset"], METHOD_LABELS[row["method"]], row["cases"], number(row["MAE"]), number(row["RMSE"]), number(row["bias"])]
                   for row in evaluation["metrics"] if row["subset"] in ("shutdown-heavy", "other eligible") and row["cases"]]
    lines += [markdown_table(["Field", "Subset", "Method", "Pairs", "MAE", "RMSE", "Bias"], subset_rows), "",
        "Shutdown-heavy is a descriptive split: reference or target maximum-candidate monthly loss is at least half Q. Visund May 2024 is the only such pair; removing it materially reduces the apparent advantage. All eligible pairs have a nonzero capacity change, so the nonzero subset duplicates the complete scored sample. Recoveries are common; no eligible shutdown-heavy Oseberg pair survives the retained gates. These results do not support claims about large Oseberg shutdowns or Åsgard recoveries.", "",
        "### Real binding and non-binding examples", "",
        markdown_table(["Node", "Interval date", "Target origin", "Method", "Notice", "C", "Q", "A", "Loss"], example_rows), "",
        "These are actual captured intervals (mcm/d rates), not whole-day assumptions. Each row's exact fraction of day is in `interval-examples.csv`; complete daily and monthly aggregation is retained separately. The Oseberg 13 December 2023 restriction is non-binding under P90 Q=23.4306 and A=23.5, giving zero loss. Maximum Q=23.6050 instead implies a small 0.1050 interval loss. This is a real schedule example whose non-binding conclusion is candidate-dependent; it does not independently observe zero production impact.", "",
        f"**Worked monthly example — Visund May 2024:** six prior observations (November–April) give maximum Q={pair['rolling_max_normal_mcm_d']:.6f}, C={pair['technical_capacity_mcm_d']:.6f}. April mean estimated loss is {pair['rolling_max_reference_loss_mcm_d']:.6f}; May loss is {pair['rolling_max_target_loss_mcm_d']:.6f}. April observed production {pair['reference_observed_mcm_d']:.6f} plus loss change {pair['rolling_max_change_mcm_d']:.6f} predicts {pair['rolling_max_prediction_mcm_d']:.6f}; actual May is {pair['target_observed_mcm_d']:.6f}. Signed error is {pair['rolling_max_error_mcm_d']:.6f}, versus {pair['fixed80_error_mcm_d']:.6f} fixed80 and {pair['persistence_error_mcm_d']:.6f} persistence. The loss difference is a mechanism estimate; residual error is not necessarily misestimated maintenance.", "",
        "## Exclusions and unresolved evidence", "",
        "The v2 gates remain unchanged: signed recoveries/unresolved absolute records touching reference or target; absent notified pair ceiling; >5% notified monthly ceiling change; prior maximum above common ceiling. P90 cannot rescue a pair rejected for maximum>C. The scope gate excludes all 24 Åsgard targets before comparing methods. The table lists all failed pairs; no cases are dropped because errors were unfavourable.", "",
        markdown_table(["Field", "Target", "Reason(s)"], exclusions), "",
        "One newly captured NPD OSEBERG June 2023 observation is −0.009033 bcm. It is retained raw and excluded as an operating-rate observation, without repair. It lies outside every six-month input window of the 2024–25 evaluation and does not change scores. `excluded_production_observations` records the identifier/value/reason. Source accounting revisions may produce such values; this experiment makes no claim that it is a physical negative flow.", "",
        "Additional Oseberg/Åsgard notices retain the same source gates. No exhaustive audit was attempted. Seven Åsgard identity failures include small 0.1 mcm/d inconsistencies and a 3 mcm/d failure; none is silently rounded into validity. One signed negative Åsgard notice has a valid algebraic identity but insufficient recovery wording: it is labelled unresolved signed semantics, while preserving the inherited v2 label separately. No admission rule changes.", "",
        markdown_table(["Asset", "Event", "Classification", "Max |C−A−U|"], [[row["asset"], row["event_id"], row["classification"], number(row["max_identity_error"])] for row in result["source_quality"]["anomalies"] if row["asset"] in ("Oseberg", "Åsgard")]), "",
        "Original Visund/Ormen/Nyhamna anomalies and conditional Ormen Lange, Dvalin and Nyhamna scope sensitivities remain as in the [v2 review](../maintenance-impact-reconciliation_20261116-v2/review.md). Nyhamna non-binding is still conditional; no plant/route estimate is extended or added here.", "",
        "## Excel gross comparison and Troll", "",
        "The registered current workbook is descriptive only. No genuinely suitable pre-2026 forecast vintage was established; current cached model rows are not origin-known forecasts, so Excel is excluded from historical scores. Current November 2026 gross assumptions (different period from evaluation) are:", "",
        markdown_table(["Field", "Gross cell", "mcm/d"], [[row["field"], row["gross_cell"], number(row["gross_rate_mcm_d"])] for row in result["workbook"]["gross"]]), "",
        "For pre-2026 descriptive six-observation proxies see `descriptive_normals` in results; these licence-level rates are not assumed to correspond to each entry node. Do not infer current forecast error from this cross-period comparison.", "",
        "Troll is investigated separately and unchanged. `regression_Troll inputs!I75 = $L$42+$L$43*$C75+$L$44*$D75`. Cached C75=137.3 (technical capacity), D75=2.446666667 (Troll maintenance); L42=−2.274536782 (intercept), L43=0.9559739521 (technical-capacity slope), L44=−0.9712455161 (Troll-maintenance slope) yield I75=126.604372807. Labels K42:K44 identify the terms. D75 retrieves Troll maintenance (or its workbook seasonal fallback). E75 retrieves Kollsnes maintenance and is zero, but is not a term in this active I75 formula; E1 explicitly says NOT USED. `Production mcm_d!L466` adds +2 and +2 to the regression output, yielding 130.604372807. The maintenance coefficient is an empirical workbook regression slope, not a universal physical capacity-to-production rule. No suitable independent historical regression vintage/calibration audit is present for comparative scoring; no regression behaviour or field adjustments are changed. Exact formulas, labels, values and workbook registration are in `results.json → workbook`.", "",
        "## Provenance and reproducibility", "",
        "`additional-event-records.json` contains 432 series records / 144 C/A/U triplets (93 Oseberg, 51 Åsgard), queried for 2023–25 using the existing read-only adapter and @asof 2025-12-31T23:59:59. Stored Åsgard event names contain an encoding defect; canonicalisation changes the display name only. No series ID is constructed. `pre2026-field-records.json` has ten exact discovered marketed-gas identities with pre-2026 points; `field-catalogue.json` is identity-only metadata. Exact queries, capture times, event revisions/publication times, original units and source identifiers remain in those captures. No operational cache is written.", "",
        "Visund deliberately uses the pilot's pinned historical production observations, preserving v2 comparability; newly captured Visund is not substituted into scores. Other fields use the new revised historical capture. This mixed capture vintage is explicit and not a claim of origin-known history. Provider monthly dates are interpreted as observation months. Monthly production, event scope and basic units are checked; no broad source re-audit is required for this exploratory use.", "",
        markdown_table(["Field", "Exact source ID", "Units", "Usable pre-2026 months"], [[row["field"], row["sid"], "bcm → mcm/d", row["months"]] for row in result["production_provenance"]]), "",
        "Topology references were read on 16 November 2026. They are retrospective context supporting declared scope assumptions, not time-stamped forecasting inputs:", "",
    ]
    lines.extend(f"- [{source['name']}]({source['url']}): {source['evidence']}" for source in sources["sources"])
    lines += ["", "The existing local Halten routing evidence in `norway/maintenance.py` also records Halten East → Åsgard B → Kårstø (Equinor, 14 March 2025).", "",
        "Reproduce offline from repository root with the mandated workspace interpreter:", "",
        "```powershell\n& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_throughput_research\n& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_throughput_report\n& '../.envs/env1.0/python.exe' -X utf8 -B -m pytest norway/tests/test_maintenance_throughput.py norway/tests/test_maintenance_impact_reconciliation.py norway/tests/test_maintenance_impact_pilot.py norway/tests/test_site_impacts.py -q -p no:cacheprovider --junitxml=outputs/norway_review/maintenance-throughput_20261116-v3/tests.xml\n& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.verify_maintenance_throughput\n```", "",
        "Do not pass `--collect` for replay; captures are already pinned. Tests cover source units, prior-only Q, sparse/partial schedules, overlap/tied allocations, inherited ceilings, DST, non-binding zero, invalid scope/capacity, negative production and holdout exclusion. Existing pilot/v2 regression tests are included. Inherited pandas/NumPy generic-timedelta deprecation warnings are recorded; live paths remain unchanged. Direct verification checks statistics, dense daily/monthly reconciliation, notice sums, all CSVs, figure specifications, embedded report data, links, offline assets and protected hashes. Final browser-rendered visual acceptance belongs to the user; no browser screenshots/PDFs are generated.", "",
        "## Code quality and smallest reusable design", "",
        "`maintenance_throughput_inputs.py` owns bounded read-only loading and protection receipts. `maintenance_throughput_research.py` validates observations, declares scopes and assembles paired evaluation. Existing `site_impacts.triplets` and v2 `frames` retain source/interval authority. `maintenance_throughput.py` is a small stdlib-only, I/O-free boundary: prior-rate estimation, per-interval physical equation and daily/monthly aggregation. Named intermediate quantities and explicit unit/scope failures expose assumptions. It returns serialisable dictionaries containing method, dates, unit, Q/C, denominators, diagnostics and notice allocations. No new dependency, abstraction hierarchy or duplicate interval engine is introduced. Reporting and verification are separate modules.", "",
        "The boundary is suitable for further research reuse; it is not yet an approved dashboard contract. A future minimal input structure would contain (a) pinned source production observations with field/month/unit/vintage, (b) validated notice intervals with node/C/A/U and publication metadata, (c) a reviewed field-to-node scope/basis mapping, and (d) an explicit normal-throughput method/origin. Return dense daily effects and monthly totals, retaining standalone and joint attribution separately. Reuse the same core for MTD accounting only after scope, point-in-time availability and downstream allocation are resolved. Do not create automatic loading or a national aggregator in this milestone.", "",
        "**Next decision:** review the conditional Oseberg scope and mixed performance. Approve a further limited scope/vintage investigation if useful; do not adopt a physical candidate, fixed80 conversion or expanded national effect from this experiment. The original/v2 findings remain valid within their existing qualifications. Production/dashboard implementation stops here.", ""]
    return "\n".join(lines)


def html_report(result, specs):
    evaluation = result["evaluation"]
    metrics = [row for row in evaluation["metrics"] if row["subset"] == "all eligible" and row["cases"]]
    rows = [[row["asset"], METHOD_LABELS[row["method"]], number(row["MAE"]), number(row["RMSE"]), number(row["bias"])] for row in metrics]
    examples = selected_examples(result)
    shutdown = next(row for row in evaluation["comparisons"] if row["asset"] == "Visund" and row["target"] == "2024-05")
    other_max = metric(result, "Visund", "rolling_max", "other eligible")
    other_fixed = metric(result, "Visund", "fixed80", "other eligible")
    coverage = result["diagnostics"]
    example_text = " ".join(f"{row['asset']} {row['date']}: Q {number(row['normal_throughput_mcm_d'])}, A {number(row['available_capacity_mcm_d'])}, estimated loss {number(row['maintenance_loss_mcm_d'])} mcm/d ({row['method']}; notice {', '.join(row['notice_ids'])})." for row in examples)
    embedded = json.dumps(specs, ensure_ascii=False).replace("</", "<\\/")
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Norwegian maintenance — throughput research v3</title><script src="plotly.min.js"></script>
<style>body{{font:16px/1.5 Arial,sans-serif;color:#0A1728;background:#fff;margin:0}}main{{max-width:1100px;margin:auto;padding:24px}}h1{{font-size:28px;margin:0 0 12px}}h2{{font-size:22px;margin:32px 0 8px}}p{{max-width:1000px;margin:10px 0}}a{{color:#AC0B3D}}.context{{color:#526171}}.plot{{width:100%;min-height:470px}}.table-wrap{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;font-size:15px}}th,td{{text-align:left;padding:8px;border-bottom:1px solid #CDD4DB}}th{{background:#F1F4F6}}details{{margin:18px 0}}summary{{cursor:pointer;color:#AC0B3D}}code{{background:#F1F4F6;padding:2px 5px}}@media(max-width:600px){{main{{padding:14px}}h1{{font-size:24px}}}}</style></head>
<body><main><h1>Physical maintenance estimates do not win consistently beyond Visund</h1>
<p class="context">16 November 2026 · Experimental research v3 · Revised-history comparison, January 2024–December 2025 · No live integration</p>
<p>The six-month throughput proxies improve Visund estimates. For the conditional Oseberg group, <strong>fixed 80% performs better</strong>. Åsgard is <strong>not assessed</strong>: entry-node rich-gas capacity is not yet reconciled with marketed-gas production.</p>
<p>{coverage['Visund']['eligible']} Visund pairs and {coverage['Oseberg']['eligible']} Oseberg pairs survive unchanged v2 quality gates; {coverage['Visund']['excluded']}, {coverage['Oseberg']['excluded']} and {coverage['Åsgard']['excluded']} pairs are excluded for Visund, Oseberg and Åsgard respectively. This is limited development evidence, with correlated months and conditional scope.</p>
<div class="plot" id="error-metrics"></div>
<p>Lower error is better. Both physical candidates beat persistence; neither beats fixed 80% on Oseberg. P90’s small Visund advantage over maximum is insufficient to select a general method.</p>
<details><summary>Exact error measures and signs</summary>{html_table(["Field/scope", "Method", "MAE", "RMSE", "Bias"], rows)}<p>All values are monthly-average mcm/d. Error is prediction minus observation; positive bias means overprediction. MAE averages absolute misses; RMSE gives large misses greater weight. Oseberg means the four-field group below.</p></details>
<h2>What changes when capacity becomes binding?</h2>
<p>Estimate normal throughput Q from the <strong>six preceding monthly observations</strong>: either their maximum or linearly interpolated P90. With six observations, P90 is the mean of the highest two. Against notified ceiling C and merged available capacity A:</p>
<p><code>loss = max(0, min(Q,C) − min(Q,A))</code>. Capacity above achievable normal throughput causes no estimated production loss. An observed maximum is a proxy, not verified unconstrained capacity.</p>
<div class="plot" id="binding-examples"></div><p>{escape(example_text)}</p>
<p>These are real captured intervals, with actual durations used in aggregation. Oseberg’s non-binding result is conditional on P90: the maximum proxy would give a small 0.105 mcm/d interval loss. It does not independently observe zero causal impact.</p>
<h2>Where the result is fragile</h2><div class="plot" id="pair-errors"></div>
<p>Visund’s May 2024 shutdown is influential: maximum reduces its error from {number(shutdown['fixed80_error_mcm_d'])} (fixed 80%) to {number(shutdown['rolling_max_error_mcm_d'])} mcm/d. Without that pair, MAE is {number(other_max['MAE'])} versus {number(other_fixed['MAE'])}; the advantage narrows. Oseberg’s ranking reverses if April 2024 is removed; it has no eligible large-shutdown pair. Positive loss ending is treated as recovery; signed negative-capacity notices remain separately excluded evidence.</p>
<div class="plot" id="normal-throughput"></div>
<p>Only eligible origins are shown; gaps are exclusions. Prior production may itself contain maintenance. Maximum can lag decline; P90 can understate a new operating regime. Regime diagnostics and leave-one-pair-out comparisons are retained in the evidence without tuning either candidate.</p>
<p>Two observed targets exceed their notified ceiling (Visund April 2025 by 1.28%; Oseberg group August 2024 by 2.67%). This flags imperfect scope/ceiling correspondence. Neither observation is capped or excluded using its outcome.</p>
<h2>Scope determines what can be inferred</h2>
{html_table(["Scope", "Assessment"], [["Visund", "Conditional v2 single-field/node correspondence; Kollsnes and other route effects remain unverified."], ["Oseberg group", "OSEBERG + OSEBERG SØR + OSEBERG ØST + TUNE marketed gas. Field-centre/export links support a conditional marketed-equivalent proxy; not measured entry flow."], ["Åsgard", "Not assessed. Satellite scope, rich gas and Kårstø NGL removal prevent a justified field-only calculation."], ["Ormen Lange / Dvalin / Nyhamna", "Existing conditional v2 evidence retained. No additional plant/route loss or national sum."]])}
<details><summary>How the comparison works and what it cannot validate</summary>
<ul><li>Predict target monthly production as the previous observed rate plus previous-month loss minus target-month loss, using the same origin-specific Q/C in both months. Persistence keeps the prior rate; fixed 80% uses the change in merged unavailable capacity. All four methods use identical eligible cases.</li>
<li>Overlap is merged at the asset before loss estimation. Interval rates become Oslo daily averages, then full-calendar-month means. Notice allocations reconcile to each standalone field loss and are not added to it.</li>
<li>V2 exclusions remain: signed/unresolved records, missing ceiling, over 5% ceiling shift, or six-month maximum above the pair ceiling. Åsgard additionally fails scope. Inconsistent observations are not repaired.</li>
<li>Observation months precede the nominal origin; monthly publication lags are not reconstructed. Revised notices held at end-2025 may postdate individual origins. Scores are conditional retrospective comparisons, not real-time forecasts or isolated causal maintenance errors.</li>
<li>No fitting/scoring uses the protected 2026 holdout. Excel lacks a suitable pre-2026 forecast vintage and is descriptive only: current November 2026 gross rates are Visund 13.1, Oseberg 25.6 and Åsgard 11.5 mcm/d, for a different period.</li></ul>
<p>Troll remains a separate workbook regression. Its active maintenance slope is −0.971; the active formula uses Troll maintenance, with Kollsnes retained as a separate helper. This calibrated coefficient is not a general physical conversion. No regression, workbook formula or adjustment is changed.</p></details>
<h2>Decision for review</h2><p>Keep this calculation experimental. Review the Oseberg marketed-equivalent scope and seek a compatible dated Åsgard node-flow basis before further validation. The mixed results support <strong>no wider superiority claim or live integration</strong>. The original/v2 results, future-unplanned estimator and operational forecasts are preserved.</p>
<p class="context">Source: pinned Gassco notices and NPD marketed-gas series via the existing adapter; current primary topology references. <a href="review.md">Technical review and source links</a> · <a href="results.json">Authoritative results</a> · <a href="comparisons.csv">Pair comparisons</a> · <a href="exclusions.csv">Exclusions</a> · <a href="monthly-effects.csv">Monthly accounting</a> · <a href="verification.json">Verification</a> · <a href="manifest.json">Provenance hashes</a></p>
</main><script>const figures={embedded};for(const [id,f] of Object.entries(figures)){{Plotly.newPlot(id,f.data,f.layout,{{responsive:true,displaylogo:false,scrollZoom:false}});}}window.addEventListener('resize',()=>{{for(const id of Object.keys(figures))Plotly.Plots.resize(id);}});</script></body></html>'''


def run():
    result = read_json(OUTPUT / "results.json")
    specs = figures(result)
    write_json("figures.json", specs)
    (OUTPUT / "plotly.min.js").write_text(get_plotlyjs(), encoding="utf-8")
    (OUTPUT / "review.md").write_text(review(result), encoding="utf-8")
    (OUTPUT / "report.html").write_text(html_report(result, specs), encoding="utf-8")
    print("Rendered review.md, report.html and four interactive offline figures from results.json")


if __name__ == "__main__":
    run()
