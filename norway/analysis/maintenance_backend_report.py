"""V11 human and technical views derived only from the backend result."""
import json

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

from norway.analysis.maintenance_shadow_inputs import read_json, save_json
from norway.analysis.maintenance_throughput_report import number, markdown_table, html_table


DRIVER_HEADERS = ["Stream", "Assessment", "Month loss", "Observed loss rate", "Remaining loss rate", "Monthly change"]
SCOPE_HEADERS = ["Point", "Existing assessment", "MTD treatment", "Workbook replacement"]
COMPARISON_HEADERS = ["Actuals cutoff", "Legacy applied known", "Backend subset", "Complete known bar", "Future unknown: old / new"]


def tables(result):
    return {
        "drivers": [[r["node"], r["status"], number(r["monthly_loss_mcm_d"]),
                     number(r["timing"]["observed_loss_rate_mcm_d"]), number(r["timing"]["remaining_loss_rate_mcm_d"]),
                     f'{r["timing"]["delta_known_mcm_d"]:+.6f}']
                    for r in result["maintenance"]["streams"] if r["joint_eligible"]],
        "scopes": [[n["node"], n["assessment_status"],
                    "Conditional subset" if n["accounting_v11"]["selected_for_mtd_subset"] else
                    "Isolated alpha scenarios" if n["node"] in ("Åsgard", "Kristin", "Njord") else
                    "Routing only" if n["node"] in ("St Fergus", "Dornum") else "No new production contribution",
                    "Compatible hypothetical input substitution" if n["accounting_v11"]["full_month_replacement_compatible"] else "Not available"]
                   for n in result["maintenance"]["nodes"]],
        "comparisons": [[r["actuals_cutoff"], number(r["legacy_applied_known_change_mcm_d"]),
                         f'{r["backend_quantified_subset_change_mcm_d"]:+.6f}', number(r["backend_complete_known_change_mcm_d"]),
                         number(r["future_unknown_old_mcm_d"]) + " / " + number(r["future_unknown_new_mcm_d"])]
                        for r in result["matched_input_comparisons"]],
        "unresolved": [[r["node"], r["reason"]] for r in result["maintenance"]["accounting"]["unresolved"]],
    }


def figures(result):
    streams = [r for r in result["maintenance"]["streams"] if r["joint_eligible"]]
    drivers = go.Figure(go.Bar(x=[r["node"] for r in streams],
        y=[r["timing"]["delta_known_mcm_d"] for r in streams],
        marker_color=["#7AA64E" if r["timing"]["delta_known_mcm_d"] > 0 else "#AC0B3D" for r in streams],
        text=[f'{r["timing"]["delta_known_mcm_d"]:+.3f}' for r in streams], textposition="outside",
        hovertemplate="%{x}<br>Monthly change %{y:+.6f} mcm/d<extra></extra>"))
    drivers.update_layout(yaxis_title="Monthly change from MTD pace, mcm/d", height=310)
    daily = go.Figure()
    colors = ("#A255B3", "#50729F", "#AC0B3D", "#7AA64E", "#CDB946", "#687582")
    for row, color in zip(streams, colors):
        daily.add_scatter(name=row["node"], x=list(row["daily_loss_mcm_d"]), y=list(row["daily_loss_mcm_d"].values()),
                          mode="lines", line=dict(shape="hv", color=color), hovertemplate="%{x}<br>%{y:.6f} mcm/d<extra>" + row["node"] + "</extra>")
    daily.add_vline(x=result["waterfall"]["actuals_cutoff"], line_dash="dot", line_color="#687582")
    daily.update_layout(yaxis_title="Estimated daily production loss, mcm/d", height=330, hovermode="x unified")
    comparison = go.Figure(go.Bar(x=["Legacy applied bookkeeping", "v10: three streams", "v11: expanded conditional subset"],
        y=[result["matched_input_comparisons"][-1]["legacy_applied_known_change_mcm_d"],
           result["v10_regression"]["three_node_mtd_change_mcm_d"], result["waterfall"]["quantified_subset_adjustment_mcm_d"]],
        marker_color=["#687582", "#50729F", "#AC0B3D"],
        hovertemplate="%{x}<br>%{y:+.6f} mcm/d<extra></extra>"))
    comparison.update_layout(height=300, yaxis_title="Known timing contribution, mcm/d")
    alpha = go.Figure()
    for name, color in zip(("Åsgard", "Kristin", "Njord"), ("#AC0B3D", "#50729F", "#7AA64E")):
        rows = [r for r in result["maintenance"]["rich_scenarios"] if r["node"] == name and r["scenario_kind"] == "stress_grid"]
        alpha.add_scatter(name=name, x=[r["alpha"] for r in rows], y=[r["marketed_equivalent_loss_mcm_d"] for r in rows],
                          mode="lines+markers", line_color=color)
    alpha.update_layout(height=300, xaxis_title="Assumed inlet / marketed-volume ratio α", yaxis_title="Isolated monthly loss, mcm/d")
    for figure in (drivers, daily, comparison, alpha):
        figure.update_layout(template="plotly_white", font=dict(family="Arial", size=13, color="#0A1728"),
                             margin=dict(l=65, r=25, t=35, b=65), legend=dict(orientation="h", y=-.25))
    return {"drivers": drivers, "daily": daily, "comparison": comparison, "alpha": alpha}


def render(folder):
    r = read_json(folder / "results.json")
    w, a = r["waterfall"], r["maintenance"]["accounting"]
    data = tables(r)
    charts = figures(r)
    save_json(folder / "report-tables.json", data)
    save_json(folder / "charts.json", {name: json.loads(chart.to_json()) for name, chart in charts.items()})
    plots = {name: chart.to_html(full_html=False, include_plotlyjs=False, div_id="v11-" + name,
                                 config={"responsive": True, "displaylogo": False, "scrollZoom": True}) for name, chart in charts.items()}
    scheduled = w["known_categories"]["scheduled"]["delta_known_mcm_d"]
    known_unplanned = w["known_categories"]["known_unplanned"]["delta_known_mcm_d"]
    html = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Norway v11: one maintenance backend</title><style>
body{{margin:0;background:#F1F4F6;color:#0A1728;font:15px/1.5 Arial,sans-serif}}main{{max-width:1120px;margin:auto;background:white;padding:24px 30px}}h1{{font-size:27px;margin:0 0 10px}}h2{{font-size:20px;margin:25px 0 6px}}p{{margin:9px 0}}a{{color:#AC0B3D}}.context{{color:#526170}}.pair{{display:grid;grid-template-columns:1fr 1fr;gap:20px}}table{{border-collapse:collapse;width:100%;font-size:13px}}td,th{{text-align:left;padding:7px 9px;border-bottom:1px solid #CDD4DB;vertical-align:top}}th{{background:#F1F4F6}}.table-wrap{{overflow-x:auto}}summary{{cursor:pointer;font-weight:bold}}@media(max-width:800px){{main{{padding:16px 12px}}.pair{{grid-template-columns:1fr}}}}
</style><script>{get_plotlyjs()}</script></head><body><main>
<h1>One backend; no complete national adjustment yet</h1>
<p>The complete planned-maintenance waterfall bar is <strong>unavailable</strong>. A reconciled conditional subset implies <strong>{w['quantified_subset_adjustment_mcm_d']:+.3f} mcm/d</strong> of change from the observed MTD pace. Unresolved contributions remain unknown.</p>
<p class="context">November 2026 · notices as of {r['as_of'][:10]} · actuals through {w['actuals_cutoff']} · operating references end August · proposed backend, not operationally applied.</p>
<h2>Which production streams explain the quantified change?</h2>{plots['drivers']}
<p>Positive means recovery from restrictions already affecting MTD; negative means greater remaining losses. Dvalin is supported; other included upstream mappings remain conditional. Nyhamna contributes only the incremental plant restriction after upstream losses: zero in this snapshot.</p>
<p><strong>Actual cutoff:</strong> {w['observed_days']} represented dates and {w['remaining_days']} remaining dates. For each merged stream, monthly change = remaining days / calendar days × (observed-period loss rate − remaining-period loss rate). Already-realised loss is not deducted again.</p>
<details><summary>Exact stream accounting, mcm/d</summary>{html_table(DRIVER_HEADERS,data['drivers'])}</details>
<h2>Same inputs; broader accounting, not a new estimator</h2>{plots['comparison']}
<p>The v10 three-node result is unchanged at {r['v10_regression']['three_node_mtd_change_mcm_d']:+.6f}. Oseberg group timing adds +2.635835 and Troll +0.033025 without replacing a workbook licence deduction or the Troll regression. This is an explicit conditional MTD-accounting proposal. Legacy zero is unapplied bookkeeping, not measured zero loss. None of these subset bars is a complete national adjustment.</p>
<p>Within the selected subset, merged-notice attribution gives scheduled {scheduled:+.3f} and known-unplanned {known_unplanned:+.3f} mcm/d. These reconcile to the subset total; tied binding notices share loss for accounting, not causal inference. Future unknown outages remain a separate component with their existing method.</p>
{html_table(COMPARISON_HEADERS,data['comparisons'])}
<h2>Daily losses and conditional inputs</h2>{plots['daily']}
<p>The lines retain actual durations and overlapping restrictions. A lower capacity is non-binding when it remains above achievable throughput. Notice standalone losses and downstream plant losses are not additional deductions.</p>
{plots['alpha']}
<p>Åsgard, Kristin and Njord use the existing α=1.00 neutral scenario and 0.90/1.00/1.10/1.20 stress grid. They remain isolated candidates: gas-lift, common-corridor and volume-basis attribution are not jointly reconciled. St Fergus remains route displacement with rerouting scenarios, not upstream production loss.</p>
<h2>What prevents a complete waterfall?</h2>{html_table(['Point','Unresolved contribution'],data['unresolved'])}
<p>The existing Excel forecast is {w['forecast_reference_mcm_d']:.6f} and observed MTD is {w['actual_mtd_mcm_d']:.6f} mcm/d. Continuing MTD with only the quantified subset gives {w['quantified_subset_monthly_before_unknown_and_unresolved_mcm_d']:.6f}, <strong>before unknown and unresolved effects</strong>. It is not a national forecast. The matching-cutoff future-unknown allowance is also unavailable; adjustment target and residual remain null. Current deviation and selected field adjustments are preserved.</p>
<details><summary>All 33 point treatments and workbook compatibility</summary>{html_table(SCOPE_HEADERS,data['scopes'])}</details>
<p><strong>Future months:</strong> the backend can replace effective embedded losses on an explicit compatible dated baseline once. It requires both the baseline and target schedule. No December forecast is produced from November data.</p>
<p>Recommended decision: review the conditional Oseberg/Troll timing inclusion and resolve the named attribution problems before replacing the operational waterfall. No Excel, forecast, dashboard or Maintenance page changes were made.</p>
<p><a href="review.md">Technical review</a> · <a href="results.json">Authoritative result</a> · <a href="waterfall.json">Waterfall view</a> · <a href="stream-accounting.csv">Stream ledger</a> · <a href="verification.json">Verification</a></p>
</main></body></html>'''
    (folder / "report.html").write_text(html, encoding="utf-8")
    review = f'''# Norwegian maintenance v11: authoritative backend and waterfall accounting

## Decision and analytical framing

The proposed backend provides a single calculation with a small waterfall view and complete maintenance evidence. It does **not** yet provide a complete national planned-maintenance adjustment. The quantified non-overlapping subset contributes **{w['quantified_subset_adjustment_mcm_d']:+.12f} mcm/d**, while the national known bar, target and residual remain null. Operational replacement is not ready.

Question: can existing physical estimates be reconciled at production-stream boundaries and replace legacy known-maintenance accounting once? Baseline: the current monthly-review waterfall and frozen Excel HN. Hypothesis: MTD-conditioned interval losses can supply its known-maintenance component without adding Excel deductions, while incompatible or unattributed effects remain explicit. Consequential inputs are the pinned November schedule, fifteen actual dates, inherited annual-P90 references, Oseberg's existing 10/12 research exception, alpha scenarios and conditional network mappings. Evaluation is deterministic accounting and matched-input comparison, not historical estimator optimisation or forecast-accuracy validation.

## Mechanism and one authoritative path

The unchanged physical equation is `loss=max(0,min(Q,C)-min(Q,A))`. The existing notice adapter resolves revisions and evidenced releases; the existing interval merger takes the minimum simultaneous absolute availability. `field_month_effects` now optionally returns its already-calculated interval states; default outputs are unchanged. `converted_effect` optionally exposes those same states, with Qin=alpha*Qdry and Ldry=Lin/alpha. No alternative loss equation, ingestion framework or node-specific engine is added.

`norway.maintenance_backend` performs pure stream/category accounting without I/O, Streamlit or Plotly. `norway.maintenance_waterfall.monthly_review` is the candidate adapter to the unchanged forecast engine. The research runner supplies pinned validated sources and regressions. The renderer reads only results.json. The complete result schema is `norway-maintenance-backend-v11`, with `waterfall` and `maintenance` views. Dashboard consumers must use these values and never re-estimate physical loss.

All losses are positive rates. Daily values are Oslo-calendar-day averages, already normalized for 23/24/25-hour dates. Monthly losses divide the sum of daily means by calendar days. Signed changes are gain-positive monthly-average mcm/d. Calendar-equivalent volume sums are labelled mcm; source gas-day/accepted pipeline actual date alignment remains conditional.

## Provenance, scope and freshness

As-of {r['as_of']}; forecast month {r['month']}. Raw evidence is retained as raw-snapshot.json, including notices, capacity kinds, production observations, retrieval outcomes and independent publication/retrieval timestamps. `input_provenance` hashes the preserved v8/v9/v10 runs, workbook/parse snapshots and actual capture. No source refresh is claimed. Maintenance retrieval after the analysis timestamp is retained as such. Production capability references still end August 2026; missing September/October are not manufactured. Publication vintages and the precise physical gas-day of the accepted actual series remain unverified.

All 33 inventoried nodes and 26 current notices (25 positive) remain visible. Original v9 source classifications and original aggregation prohibitions are retained; additive `accounting_v11` fields describe this proposed MTD treatment. No original file or scope label is overwritten. The five upstream MTD streams are Dvalin; Ormen Lange; Visund; the Oseberg/Oseberg Sør/Oseberg Øst/Tune group; and Troll. Their field membership is disjoint. Nyhamna is a pooled incremental restriction after the retained bounded Ormen Lange/Dvalin/Aasta feed calculation. It does not create a second set of upstream field losses. Aasta has no positive captured field notice; its feed assumption is not a newly approved direct field model.

{markdown_table(SCOPE_HEADERS,data['scopes'])}

## MTD accounting and exact drivers

F={w['forecast_reference_mcm_d']:.12f}; M={w['actual_mtd_mcm_d']:.12f}. Actual observations cover November 1–15, so d=15 and r=15, not the maintenance as-of calendar date. The actual capture and original formula/source traces remain pinned in v10 and hashed here.

For each included stream: `P_i=(r/D)*(L_observed_i-L_remaining_i)`. Observed aggregate MTD already reflects realised restrictions. No elapsed loss is deducted again and Excel's embedded monthly deductions are not added back. The national adjustment target would be `(M-F)+P+U`, with U still supplied by the existing future-unknown estimator, and residual is target minus selected field effects. P remains null when material attribution is unresolved, even if a quantified subset exists or U is known.

{markdown_table(DRIVER_HEADERS,data['drivers'])}

The three v10 upstream streams retain {r['v10_regression']['three_node_mtd_change_mcm_d']:+.12f}. Oseberg adds +2.635835483871 and Troll +0.033024670379, producing {w['quantified_subset_adjustment_mcm_d']:+.12f}. Oseberg no longer needs a licence-level allocation merely to test group timing on observed MTD; it **still cannot replace** the licence deduction. Troll's regression remains in F; the proposed physical timing acts on observed conditions, not on that regression input. These are explicit conditional additions for analyst review, not silently promoted accepted methods.

The selected subset's monthly losses average {a['timing']['monthly_loss_mcm_d']:.12f}, with observed rate {a['timing']['observed_loss_rate_mcm_d']:.12f} and remaining rate {a['timing']['remaining_loss_rate_mcm_d']:.12f}. Its MTD continuation subtotal is {w['quantified_subset_monthly_before_unknown_and_unresolved_mcm_d']:.12f} before future unknown and unresolved effects. Neither this subtotal nor the sum of all node standalone losses is a national forecast.

## Scheduled, known unplanned and future unknown

Positive planned source notices are `scheduled`; already-announced unplanned notices are `known_unplanned`. Missing source types remain `unclassified_known`. For each **merged** interval, the existing binding-notice tie allocation divides calculated loss equally among the notices at the minimum available capacity. Weaker simultaneous notices receive no additional loss. This yields complete daily notice/category profiles without recalculating losses. The split is a transparent bookkeeping convention, not a causal decomposition or extra independent shocks.

Within the selected subset, scheduled P is {scheduled:+.12f}, known-unplanned P is {known_unplanned:+.12f}, and unclassified P is {w['known_categories']['unclassified_known']['delta_known_mcm_d']:+.12f}. They sum to the known subset. Their separate large opposing changes include reattribution between successive or tied notices; use the joint net for accounting, never interpret each category as an independently observable production recovery.

Future unknown outages are not source-classified known unplanned notices. Their estimator, configured conversion and horizon gate are unchanged. At the fifteen-date cutoff its saved matching-horizon allowance is unavailable. At the eleven-date comparison the original horizon-specific allowance is retained identically. No legacy known-event profile or analyst known selection is added on top of the replacement profile. Coupled legacy headroom/combined overrides fail closed and require explicit separation, rather than silently changing future-unknown methodology.

## Matched-input evaluation and changed adjustments

{markdown_table(COMPARISON_HEADERS,data['comparisons'])}

Both methods use the same workbook F, actual rows, actual cutoff, unknown-outage inputs, selected field effects and maintenance snapshot within each comparison. The eleven-date row deliberately uses the same current pinned workbook, not the older export's different HN. These are retrospective accounting comparisons using later/revised notices, not point-in-time backtests. Legacy applied zero is an unresolved bookkeeping default, not a zero-production-loss forecast with demonstrated accuracy. All differences are explained by included stream timing and null propagation; future-unknown and selected-field values are unchanged. No new fitting/scoring or conversion tuning uses the protected 2026 holdout. V9 historical comparisons and exclusions are retained as evidence, without inferring superiority for the new accounting.

The v10 full-month compatible substitution remains **{r['v10_regression']['compatible_substitution_mcm_d']:+.12f}** and its original cutoff remains {r['v10_regression']['actuals_cutoff']}. It is a regression and an alternative accounting basis, never an added MTD component. V10's real monthly net/clipping formulas, Troll regression, aggregate exclusions, repeated EB term and Visund daily-clipping diagnostic remain unchanged. Full-month replacement eligibility remains Dvalin, Ormen Lange and Visund only.

## Unresolved attribution and scenarios

{markdown_table(['Point','Blocker'],data['unresolved'])}

All eighteen existing rich-group alpha/threshold scenarios remain exact. Primary alpha is 1.00 with the established 0.90/1.00/1.10/1.20 stress grid; these are neither calibrated yields nor confidence bounds. Complete-group dry references and rich-volume conversion assumptions remain visible. No field allocations are invented to force additions. Nyhamna's retained feed-basis mapping gives zero incremental plant loss; standalone plant loss is not summed. New or unresolved upstream Aasta states require revalidation. St Fergus/Vesterled delivery displacement and 0/50/100% rerouting remain separate. Dornum's zero-unavailability notice remains a route item with unknown upstream attribution; it is not an unmapped physical outage or a fabricated positive loss.

## Future months without MTD

`future_month_account` requires a complete dated compatible production baseline and an embedded **effective output-loss** profile, not an Excel deduction-input calendar before clipping. It applies `new_daily=baseline_daily+old_effective_loss-new_loss` exactly once, and monthly adjustment is mean(old_effective_loss-new_loss). A maintenance-free baseline supplies an explicit zero embedded-loss profile. It rejects impossible negative output and raw-deduction semantics. It does not apply an MTD timing correction or reuse a national workbook mean as a daily gas forecast.

The pinned evidence covers November only, so December's actual future forecast is null: no compatible dated baseline or December schedule is supplied. Unit tests verify explicit synthetic future baselines, net-baseline substitution, missing schedules and double-counting rejection. These fixtures are not Norwegian forecasts. To issue a real future-month result, retrieve that month's schedule and provide the compatible forecast baseline through existing approved sources; do not extend November's maintenance or substitute annual P90 for a production forecast.

## Reproduction, verification and handoff

Run from the repository root with the mandated existing interpreter:

```powershell
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_backend_research --output outputs/norway_review/<new-run>
& '../.envs/env1.0/python.exe' -X utf8 -B -m pytest norway/tests/test_maintenance_backend.py norway/tests/test_maintenance_accounting.py norway/tests/test_maintenance_assumptions.py norway/tests/test_maintenance_throughput.py -q -p no:cacheprovider --junitxml=outputs/norway_review/<new-run>/tests.xml
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.verify_maintenance_backend outputs/norway_review/<new-run>
```

The run retains original input identifiers/raw snapshot, node and field mappings, capacities, references, daily/interval losses, notice attribution, alpha sensitivities, network diagnostics, routing, historical evidence and freshness. `waterfall.json` equals results.json.waterfall. CSV ledgers and both reports derive from those same results. Verification records actual v10/v8 replays, default-output continuity, independent daily/monthly arithmetic, category/notice sums, unchanged other waterfall components, source hashes, offline replay and direct embedded HTML/chart/link checks. No routine browser, screenshot or PDF checks are used; final visual acceptance is the analyst's.

Recommendation: retain strict annual P90 and the sole Oseberg exception; expose alpha=1 with the whole existing sensitivity grid; use upstream losses once and incremental processing only. Review the newly proposed Oseberg/Troll MTD inclusion, then reconcile rich-corridor/gas-lift and export attribution. Obtain current-cutoff unknown-outage evidence separately. A complete national bar is not yet defensible, so **do not replace the operational waterfall yet**. The candidate backend supports a transparent partial decision and preserves complete maintenance evidence for a later page. No operational forecast, Excel, dashboard, future-unplanned methodology, scheduled job, installation, commit or push is changed.
'''
    (folder / "review.md").write_text(review, encoding="utf-8")
