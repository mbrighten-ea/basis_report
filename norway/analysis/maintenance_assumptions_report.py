"""V9 reports and interactive charts, rendered only from authoritative results."""
from html import escape
import json

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs
from plotly.subplots import make_subplots

from norway.analysis.maintenance_shadow_inputs import read_json, save_json
from norway.analysis.maintenance_throughput_report import number, markdown_table, html_table

ACTIVE_HEADERS = ["Node", "Preserved physical", "Assumed α=1", "α stress range", "Fixed80 benchmark", "Excel deduction", "Estimate/scenario − fixed80", "Excel − estimate/scenario", "Accounting"]
RICH_HEADERS = ["Node", "α", "Inlet capability", "Inlet loss", "Marketed-equivalent loss", "Binding days", "Scenario"]
ROUTE_HEADERS = ["Reference", "Rerouted", "Initial displacement", "Potential delivery loss"]
RULE_HEADERS = ["Point", "Activity", "Method family", "Required inputs"]
METRIC_HEADERS = ["Cohort / node", "Method", "MAE", "RMSE", "Bias", "Cases"]


def tables(result):
    return {
        "active":[[
            row["node"], number(row["v8_physical_loss_mcm_d"]), number(row["primary_assumed_marketed_loss_mcm_d"]),
            (number(row["stress_min_marketed_loss_mcm_d"]) + "–" + number(row["stress_max_marketed_loss_mcm_d"]))
                if row["stress_min_marketed_loss_mcm_d"] is not None else "Not a new production scenario",
            number(row["raw_fixed80_benchmark_mcm_d"]), number(row["excel_deduction_mcm_d"]),
            number(row["estimate_or_scenario_minus_raw_fixed80_mcm_d"]), number(row["excel_minus_estimate_or_scenario_mcm_d"]),
            "Existing compatible comparison" if row["excel_comparison_compatible"] else "Not automatically compatible",
        ] for row in result["active_comparisons"]],
        "rich":[[row["node"], f'{row["alpha"]:.6g}', number(row["assumed_inlet_capability_mcm_d"]),
                 number(row["inlet_loss_mcm_d"]), number(row["marketed_equivalent_loss_mcm_d"]),
                 number(row["binding_day_equivalents"]), row["scenario_kind"]]
                for row in result["rich_scenarios"]],
        "route":[[row["reference_method"], f'{row["rerouting_fraction"]:.0%}', number(row["initial_displacement_mcm_d"]),
                  number(row["potential_lost_deliveries_mcm_d"])] for row in result["routing_scenarios"]],
        "rules":[[row["node"], row["activity"], row["method_family"], row["required_inputs"]]
                 for row in result["estimation_rules"]],
        "metrics":[[row["node"], row["method"], number(row["MAE"]), number(row["RMSE"]), number(row["bias"]), row["cases"]]
                   for row in result["evaluation"]["metrics"] if row["subset"] == "all eligible" and
                   row["method"] in ("physical_alpha_1.00", "fixed80_raw", "persistence")],
        "thresholds":[[row["node"], row["notice_id"], number(row["dry_group_capability_mcm_d"]),
                       number(row["available_capacity_mcm_d"]), f'{row["rich_to_dry_binding_threshold"]:.9f}',
                       f'{row["rich_to_dry_ceiling_threshold"]:.9f}'] for row in result["binding_thresholds"]],
    }


def figures(result):
    names = list(dict.fromkeys(row["node"] for row in result["rich_scenarios"]))
    rich = result["rich_scenarios"]
    sensitivity = make_subplots(rows=1, cols=3, subplot_titles=names, horizontal_spacing=.09)
    colors = ["#AC0B3D", "#3D82DB", "#7AA64E"]
    for column, (name, color) in enumerate(zip(names, colors), 1):
        own = [row for row in rich if row["node"] == name]
        grid = [row for row in own if row["scenario_kind"] == "stress_grid"]
        thresholds = [row for row in own if row["scenario_kind"] == "binding_threshold"]
        sensitivity.add_scatter(x=[row["alpha"] for row in grid],
                                y=[row["marketed_equivalent_loss_mcm_d"] for row in grid],
                                name=name, mode="lines+markers", line_color=color, showlegend=False,
                                hovertemplate="α=%{x:.6f}<br>Loss=%{y:.6f} mcm/d<extra>"+name+"</extra>", row=1, col=column)
        sensitivity.add_scatter(x=[row["alpha"] for row in thresholds],
                                y=[row["marketed_equivalent_loss_mcm_d"] for row in thresholds],
                                mode="markers", marker=dict(symbol="diamond-open", size=9, color=color),
                                name="Binding thresholds", showlegend=False,
                                hovertemplate="Threshold α=%{x:.9f}<br>Monthly loss=%{y:.6f}<extra>"+name+"</extra>", row=1, col=column)
        sensitivity.add_vrect(x0=.9, x1=1.2, fillcolor="#E9EEF3", opacity=.4, line_width=0, row=1, col=column)
        sensitivity.add_vline(x=1.0, line_dash="dot", line_color="#526170", row=1, col=column)
        sensitivity.update_xaxes(title_text="Assumed rich/dry α", row=1, col=column)
        sensitivity.update_yaxes(title_text="Monthly loss, mcm/d", row=1, col=column)
    sensitivity.update_layout(height=365)
    primary = [next(row for row in rich if row["node"] == name and row["is_primary"]) for name in names]
    comparison = go.Figure()
    comparison.add_bar(name="Assumed α=1 marketed equivalent", x=names, y=[row["marketed_equivalent_loss_mcm_d"] for row in primary],
                       marker_color="#AC0B3D", error_y=dict(type="data", symmetric=False,
                       array=[max(r["marketed_equivalent_loss_mcm_d"] for r in rich if r["node"] == name and r["scenario_kind"] == "stress_grid")-row["marketed_equivalent_loss_mcm_d"] for name,row in zip(names,primary)],
                       arrayminus=[row["marketed_equivalent_loss_mcm_d"]-min(r["marketed_equivalent_loss_mcm_d"] for r in rich if r["node"] == name and r["scenario_kind"] == "stress_grid") for name,row in zip(names,primary)]))
    active = {row["node"]:row for row in result["active_comparisons"]}
    comparison.add_bar(name="Raw fixed80 capacity benchmark", x=names,
                       y=[active[name]["raw_fixed80_benchmark_mcm_d"] for name in names], marker_color="#3D82DB")
    comparison.add_bar(name="Existing Excel field assumption", x=names,
                       y=[active[name]["excel_deduction_mcm_d"] for name in names], marker_color="#CDB946")
    comparison.update_layout(barmode="group", height=350, yaxis_title="Full-month average, mcm/d")
    daily = go.Figure()
    for row, color in zip(primary, colors):
        daily.add_scatter(name=row["node"]+" · α=1", x=[day["date"] for day in row["daily"]],
                          y=[day["marketed_equivalent_loss_mcm_d"] for day in row["daily"]],
                          mode="lines", line=dict(color=color, shape="hv"))
        stress = next(r for r in rich if r["node"] == row["node"] and r["alpha"] == 1.2)
        daily.add_scatter(name=row["node"]+" · α=1.2", x=[day["date"] for day in stress["daily"]],
                          y=[day["marketed_equivalent_loss_mcm_d"] for day in stress["daily"]],
                          mode="lines", line=dict(color=color, dash="dash", shape="hv"), visible="legendonly")
    daily.update_layout(height=330, yaxis_title="Daily marketed-equivalent loss, mcm/d", hovermode="x unified")
    route = go.Figure()
    for fraction, color in zip((0.0, .5, 1.0), colors):
        selected = [row for row in result["routing_scenarios"] if row["rerouting_fraction"] == fraction]
        route.add_bar(name=f"Reroute {fraction:.0%}", x=[row["reference_method"] for row in selected],
                      y=[row["potential_lost_deliveries_mcm_d"] for row in selected], marker_color=color)
    fixed = active["St Fergus"]["raw_fixed80_benchmark_mcm_d"]
    route.add_hline(y=fixed, line_dash="dot", annotation_text="Raw fixed80 capacity benchmark", line_color="#526170")
    route.update_layout(height=340, barmode="group", yaxis_title="Monthly potential delivery loss, mcm/d")
    error = go.Figure()
    # No new rich-group pairs are identifiable. Show the retained evidence under
    # its original cohort label instead of plotting missing errors as zeros.
    inherited = result["inherited_evaluation"]["strict_v5"]["metrics"]
    methods = [("p90_12m", "Annual P90 physical"), ("fixed80", "Fixed80"), ("persistence", "Persistence")]
    metrics = [next(row for row in inherited if row["asset"] == "Common covered cohort" and row["method"] == method)
               for method, _ in methods]
    error.add_bar(x=[label for _, label in methods], y=[row["MAE"] for row in metrics], marker_color=colors,
                  name="Inherited v5 cohort")
    error.add_annotation(text="Inherited v5 evidence only; new rich-group accuracy remains unassessed",
                         x=.5, y=1.14, xref="paper", yref="paper", showarrow=False)
    error.update_layout(height=325, yaxis_title="Inherited paired MAE, mcm/d")
    charts = {"rich-sensitivity":sensitivity, "workbook-comparison":comparison, "daily-scenarios":daily,
              "routing-scenarios":route, "historical-error":error}
    for chart in charts.values():
        chart.update_layout(template="plotly_white", font=dict(family="Arial, sans-serif", size=13, color="#0A1728"),
                            margin=dict(l=65, r=25, t=40, b=80), legend_orientation="h", yaxis_rangemode="tozero")
        chart.update_traces(hovertemplate="%{x}<br>%{y:.6f} mcm/d<extra>%{fullData.name}</extra>",
                            selector=dict(type="bar"))
    return charts


def render(folder):
    result = read_json(folder / "results.json")
    data = tables(result)
    charts = figures(result)
    save_json(folder / "report-tables.json", data)
    save_json(folder / "charts.json", {name:json.loads(chart.to_json()) for name,chart in charts.items()})
    primary = [row for row in result["rich_scenarios"] if row["is_primary"]]
    njord = next(row for row in primary if row["node"] == "Njord")
    njord_stress = next(row for row in result["rich_scenarios"] if row["node"] == "Njord" and row["alpha"] == 1.2)
    njord_hours = 24 * njord["restricted_day_equivalents"]
    worked_example = (
        f"For a worked neutral-alpha example, Njord's reference {njord['dry_capability_mcm_d']:.12f} mcm/d "
        f"meets its restricted availability for {njord_hours:.6g} hours. The full-November inlet and marketed-equivalent "
        f"losses both average {njord['marketed_equivalent_loss_mcm_d']:.12f} mcm/d. "
        f"At alpha=1.20 the inlet loss is {njord_stress['inlet_loss_mcm_d']:.12f} mcm/d; "
        f"dividing by 1.20 gives {njord_stress['marketed_equivalent_loss_mcm_d']:.12f} mcm/d marketed equivalent. "
        "These are schedule scenarios rather than observed losses.")
    findings = "; ".join(f'{row["node"]} {row["marketed_equivalent_loss_mcm_d"]:.6f}' for row in primary)
    counts = result["coverage"]
    group_rows = [[row["node"], ", ".join(row["fields"]), f'{row["dry_capability_mcm_d"]:.12f}'] for row in primary]
    exclusions = [[reason,count] for reason,count in result["evaluation"]["exclusion_summary"].items()]
    loss_summary = (
        f"Neutral α=1 monthly marketed-equivalent losses are {findings} mcm/d. "
        "All are numerical research scenarios, including non-binding zero results. "
        "Supported physical coverage remains 6/10; adding the three group scenarios gives 9/10 production estimates or scenarios, "
        "and St Fergus routing scenarios address the tenth active node. Positive-notice coverage becomes 23/25 for production estimates/scenarios and 25/25 when routing is included.")
    limits = (
        "Alpha is a declared constant volume assumption; 0.90–1.20 is an exploratory stress grid, not a confidence interval or physical bound. "
        "Diamonds show actual binding-threshold scenarios, including Njord's threshold below the stress grid. "
        "Marketed capability is a prior annual P90, not a measured unconstrained inlet rate. "
        "Asgard gas lift to Tyrihans/Kristin, shared processing and routing prevent cross-node production aggregation.")
    accounting = (
        "Excel's 2.54 mcm/d Asgard and 0.933333 mcm/d Kristin deductions are retained comparators, not calibration targets or verified losses. "
        "Their field scope differs from the complete node groups. Raw fixed80 is in the notice's inlet-volume basis; the alpha-one comparison assumes equal standard volumes. "
        "The ledgers separately show fixed80/alpha when a marketed-equivalent comparator is needed. No difference is an authorised workbook change.")
    historical = (
        f"The frozen 2024–2025 protocol identifies {result['evaluation']['new_cases']} new comparable group/month pairs. "
        "Every alpha, fixed80 and persistence uses the same eligible cases. "
        "Only prior observations enter each capability reference. Signed/invalid own states, incompatible ceilings and downstream/gas-lift confounding are excluded. "
        "These are revised-history monthly-change errors, not measured outage attribution or real-time forecasts. No 2026 outcomes are fitted or scored.")
    recommendation = (
        "Propose one common capability-versus-availability equation with an explicit volume ratio for complete groups. "
        "Njord's binding classification is stable across the declared stress grid, so it is a candidate for a separately labelled accounting scenario after stream reconciliation. "
        "Asgard and Kristin need the full sensitivity range because binding status changes near the assumed ratio; do not adopt the neutral point as established loss. "
        "Keep St Fergus and other exits/transfers as route-risk indicators. Preserve existing supported physical calculations. "
        "Broader numerical coverage is demonstrated; superiority to fixed80 is not established broadly by these scenarios or the limited historical cohort.")
    review = f"""# Norwegian maintenance v9: assumption-led quantitative coverage

## Test, baseline and result

{loss_summary}

Test the hypothesis that one transparent physical calculation can expand useful coverage beyond v8 and perform better than fixed80. V8 is the pinned November 2026 study with all 33 points, 6/10 physically assessed active nodes and 17/25 covered positive notices. More numerical scenarios do not mean more verified physical estimates. The current schedule as-of remains {result["as_of"]}; no live source or operational forecast is refreshed.

## Calculation and consequential assumptions

For each complete group use the exact v8 strict annual P90 Qdry. Set Qin=alpha*Qdry; the unchanged engine calculates Lin=min(Qin,C)-min(Qin,A), bounded below by zero. Report Ldry=Lin/alpha under the same constant ratio. This returns both inlet and marketed-equivalent quantities. No field allocation, yield curve, gross-production conversion or alpha fitted to workbook deductions is introduced.

{limits}

{markdown_table(["Node", "Complete marketed-gas group", "Strict annual P90, mcm/d"], group_rows)}

{markdown_table(["Node / notice", "Notice", "Dry group P90", "Available inlet", "Binding alpha", "Ceiling alpha"], data["thresholds"])}

Equality at A/Qdry is non-binding; alpha must exceed that threshold for that capacity state to lose throughput. Threshold rows represent the whole merged node evaluated at that ratio, so another concurrent notice can still bind. The C/Qdry threshold marks saturation of a notice's counterfactual, not a yield estimate. Current grid capabilities fit below all individual rich-node ceilings. The inherited common maximum positive-notice ceiling and minimum available envelope are retained.

The complete groups and full-precision reference histories, source IDs, dates and retrieval timestamps are in assumptions-ledger.csv and results.json. Each satellite appears once within its group; Midgard/Smorbukk are not added to Asgard again. Group references end August 2026 (78 days before the pinned as-of); September/October observations remain missing. Current 2026 data support descriptive capability only, never parameter choice or performance scoring. Existing independent evidence supplied no numeric asset-specific alpha, so none is invented.

Intervals use the existing hour clipper, Oslo-midnight merger, minimum availability for overlapping notices and equal allocation among binding notice identities. Signed capacity releases are resolved by the existing parent-state logic before scenarios. Daily losses are Oslo-day means; monthly rates are means across all calendar days. Calendar-equivalent mcm is the sum of daily rate equivalents, not a distinct stopwatch-hour integration in DST months. Outside explicit restriction intervals the schedule has no restriction; this is not zero-filling missing production.

{markdown_table(RICH_HEADERS, data["rich"])}

All rates above are mcm/d, separately identified as inlet or marketed equivalent. Binding days are fraction-of-day equivalents. Elapsed/remaining schedule timing uses the existing as-of method and is not actual-production MTD; it must not be deducted in full again from an observed production baseline.

## Comparison and accounting

{accounting}

{markdown_table(ACTIVE_HEADERS, data["active"])}

Existing compatible deduction comparisons remain limited to Dvalin, Visund and Ormen Lange. Oseberg retains its licence/node scope warning; Troll retains its separate regression. Nyhamna's loss is conditional surviving-feed/network accounting, not a plant deduction added to upstream losses. Newly assumed rich-node losses are standalone group restrictions, not extra field deductions, national adjustments or production loss already embedded in observed output. Cross-node production aggregation remains unavailable.

## St Fergus route scenarios

V8's one nonempty Vesterled nomination stream is retained without summing aliases. It represents Norwegian Vesterled daily nomination equivalents, separate from UK FUKA and FLAGS/SEGAL. Annual monthly P90 and the historical daily maximum are alternative route references, not measured production or forecasts. First compute displaced route volume with the same physical envelope; potential lost deliveries = displacement*(1-rerouting), at rerouting fractions 0%, 50% and 100%. All fractions are assumptions; no spare capacity is inferred.

{markdown_table(ROUTE_HEADERS, data["route"])}

Monthly-average units are mcm/d. A zero under P90 means the restriction does not bind that nominated-reference scenario, not that there was no terminal restriction. The daily maximum is a stress reference, not sustainable normal production. Do not add these amounts to Oseberg or any other upstream production losses. The route scenario is preserved as a separate quantity type with physical_production_loss=null.

{worked_example}

## Historical evaluation and identification

{historical}

{markdown_table(METRIC_HEADERS, data["metrics"])}

{markdown_table(["Exclusion reason (categories can overlap)", "Group/month pairs"], exclusions)}

There are 24 candidate months per group. Åsgard lacks a complete prior group reference throughout; Halten Øst observations start in February 2025, so no full prior year is available during the scoring period. Kristin has four structurally eligible pairs and Njord thirteen; each overlaps a downstream Kårstø restriction or unresolved capacity state. Kristin additionally has Åsgard gas-lift exposure. The predeclared exclusions are retained rather than relaxed after observing no eligible new pairs. The result limits identification, not the ability to calculate an assumed current loss.

The target/prior groups are complete and non-duplicated. A single target-origin strict annual P90 is used for both months; predicted target = observed prior + prior estimated loss - target estimated loss. Persistence has zero change. Raw fixed80 changes 80% of the merged unavailable-capacity difference. A divided-by-alpha fixed80 sensitivity is also exported to make its assumed volume conversion explicit. The common stress-grid ceiling gate is set before scores; no subset is selected to favour an alpha. All exclusions, eligibility, per-case predictions and leave-one-pair-out metrics are exported, including zero-case metrics.

The broader strict v5 comparison (13 pairs: physical annual-P90 MAE 1.620805, fixed80 2.017851, persistence 4.213857 mcm/d) and Aasta's one v8 pair are retained separately as inherited evidence. They are not pooled with new rich-group cases or claimed as new v9 validation. Missing complete historical Halten Ost coverage can prevent an Asgard reference; no missing pre-start values are invented. New targeted capture uses only existing catalogue IDs for Kristin, Njord and Karsto, bounded to 2023–2025. It is revised history, not an origin-known publication vintage.

## All-point estimation rules

{markdown_table(RULE_HEADERS, data["rules"])}

Inactive and zero-only points retain a method and required inputs without an invented current outage. Direct streams use the existing capability equation; complete rich/multi-field groups add one explicit common volume ratio. Shared processors require surviving-feed incremental accounting; exits/transfers/import points use direction-aware routing scenarios. Fixed80 remains a labelled heuristic only where the existing Dvalin scope supports a production mapping, and a raw benchmark elsewhere.

## Contract, reproducibility and verification

The proposed file contract is norway-maintenance-shadow-contract-v3-assumptions-research. All v8 node methods, physical values, daily/monthly values, nulls and coverage remain exact. New assumption_scenarios_v9, routing_scenarios_v9 and estimation_rule_v9 are additive fields. Original null physical/estimated losses stay null even where an assumed zero or positive value exists separately. No dashboard code, live pointer or shared runtime contract is modified.

From gas-reporting use the mandated interpreter:

    & '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_assumptions_research --output outputs/norway_review/<new-v9-run>
    & '../.envs/env1.0/python.exe' -X utf8 -B -m pytest norway/tests/test_maintenance_assumptions.py norway/tests/test_maintenance_universe.py norway/tests/test_maintenance_tiers.py norway/tests/test_maintenance_shadow.py norway/tests/test_maintenance_refresh.py norway/tests/test_maintenance_states.py norway/tests/test_maintenance_coverage.py norway/tests/test_maintenance_throughput.py norway/tests/test_maintenance_impact_reconciliation.py norway/tests/test_maintenance_impact_pilot.py -q -p no:cacheprovider --junitxml=outputs/norway_review/<new-v9-run>/tests.xml
    & '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.verify_maintenance_assumptions outputs/norway_review/<new-v9-run>

Before replay, create a new flat run directory and copy only the saved historical-target-capacity.json and evaluation-protocol.json into it; baseline paths/hashes are in results.json. The runner records its own safety and document baselines for that directory. Replace the same <new-v9-run> in all three commands. A passed run is immutable to the calculation entry point. Capture is a separate optional Python command, maintenance_assumptions_inputs, which copies known SIDs and writes no live cache. The calculation blocks network connections. Report tables, plots, CSVs and the experimental contract derive from results.json. verification.json records independent interval/conversion arithmetic, source/output/code hashes, baseline preservation, targeted tests, and browser-free HTML data/asset checks. No browser screenshot, native dashboard execution, operational adoption, commit, push or dependency change is authorised. Final rendered visual inspection belongs to the user.

## Recommendation

{recommendation}
"""
    (folder / "review.md").write_text(review, encoding="utf-8")
    sections = [
        ("Volume assumptions change whether restrictions bind", "rich-sensitivity", limits),
        ("Node scenarios versus existing deductions", "workbook-comparison", accounting),
        ("Daily timing: neutral scenario", "daily-scenarios", "Solid lines use α=1. Click legend entries for α=1.2. Recovery and overlap follow the existing interval engine."),
        ("St Fergus: rerouting determines delivery risk", "routing-scenarios", "Vesterled only. These are routing scenarios, not Norwegian production losses; do not sum them with upstream nodes."),
        ("Historical accuracy: retained evidence, no new rich-group score", "historical-error", historical +
         " The chart shows the inherited v5 common cohort only; it does not validate the new conversion assumptions."),
    ]
    content = "".join(f'<section><h2>{escape(title)}</h2><div id="{name}"></div><p>{escape(note)}</p></section>'
                      for title,name,note in sections)
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Norwegian maintenance v9</title>
<style>body{{margin:0;background:#F1F4F6;color:#0A1728;font:15px/1.5 Arial,sans-serif}}main{{max-width:1250px;background:white;margin:auto;padding:24px}}
h1{{font-size:27px;margin:0 0 12px}}h2{{font-size:20px;margin-top:25px}}a{{color:#AC0B3D}}table{{border-collapse:collapse;width:100%;font-size:13px}}
td,th{{padding:8px;border-bottom:1px solid #CDD4DB;text-align:left}}thead{{background:#AC0B3D;color:white}}.scroll{{overflow:auto}}details{{margin:18px 0}}
</style><script src="plotly.min.js"></script></head><body><main>
<h1>Norwegian maintenance v9: quantified assumptions</h1>
<p>November 2026 schedule, as of {escape(result["as_of"])}. Complete-group capability references end August 2026.</p>
<p>{escape(loss_summary)}</p><p><strong>Research scenarios only. No national total or forecast adjustment.</strong></p>
<p>Test: can one capability-versus-availability equation extend v8's coverage and improve on fixed80? Set assumed inlet capability to α × marketed capability; calculate max(0, min(capability, ceiling) − min(capability, availability)); divide that inlet loss by the same α for marketed equivalent.</p>
{content}
<details><summary>Active-node values and accounting compatibility</summary><p>Full-month-average mcm/d. Unassessed physical values remain null in the evidence; assumed quantities are separate.</p><div class="scroll">{html_table(ACTIVE_HEADERS,data["active"])}</div></details>
<details><summary>All 33 points: reusable rules and missing inputs</summary><div class="scroll">{html_table(RULE_HEADERS,data["rules"])}</div></details>
<h2>Recommended research use</h2><p>{escape(recommendation)}</p>
<p>Current group references end August 2026; missing September/October and rich/dry conversion uncertainty remain visible. Cross-node gas lift and network allocation remain unresolved.</p>
<p><a href="review.md">Technical review</a> · <a href="results.json">Authoritative results</a> · <a href="node-scenarios-monthly.csv">Monthly scenarios</a> · <a href="node-scenarios-daily.csv">Daily scenarios</a> · <a href="assumptions-ledger.csv">Assumptions</a> · <a href="dashboard-shadow.json">Experimental contract</a> · <a href="verification.json">Verification receipt</a></p>
<p>Historical comparisons use revised pre-2026 evidence. Final visual acceptance remains with the analyst.</p>
"""
    for name, chart in charts.items():
        page += chart.to_html(full_html=False, include_plotlyjs=False, div_id=name+"-plot",
                              config={"responsive":True, "scrollZoom":True, "displaylogo":False})
        page += f'<script>document.getElementById("{name}").appendChild(document.getElementById("{name}-plot"));</script>'
    page += "</main></body></html>"
    (folder / "plotly.min.js").write_text(get_plotlyjs(), encoding="utf-8")
    (folder / "report.html").write_text(page, encoding="utf-8")
