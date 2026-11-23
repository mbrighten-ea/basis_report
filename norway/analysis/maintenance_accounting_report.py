"""V10 technical and human reports from results.json, without calculations."""
from datetime import date, timedelta
import json

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

from norway.analysis.maintenance_shadow_inputs import read_json, save_json
from norway.analysis.maintenance_throughput_report import number, markdown_table, html_table


SUB_HEADERS = ["Field", "Old deduction", "New loss", "Net before", "Net after", "HN change", "Source / deduction"]
TIMING_HEADERS = ["Node", "Observed loss rate", "Remaining loss rate", "Monthly timing change", "Use"]
SCOPE_HEADERS = ["Point", "Existing / candidate treatment", "Replacement", "Reason"]
SCENARIO_HEADERS = ["Group", "α", "Monthly assumed loss", "MTD timing change", "Isolated subtotal before unplanned"]


def report_tables(result):
    return {
        "substitutions": [[r["node"], number(r["old_deduction_mcm_d"]), number(r["proposed_loss_mcm_d"]),
                           number(r["field_net_before_mcm_d"]), number(r["field_net_after_mcm_d"]),
                           f'{r["forecast_change_mcm_d"]:+.6f}', r["source_cell"] + " / " + r["deduction_cell"]]
                          for r in result["substitutions"]],
        "timing": [[r["node"], number(r["physical_timing_at_actual_cutoff"]["observed_loss_rate_mcm_d"]),
                    number(r["physical_timing_at_actual_cutoff"]["remaining_loss_rate_mcm_d"]),
                    number(r["physical_timing_at_actual_cutoff"]["delta_known_mcm_d"]),
                    "Selected subset" if r["selected_for_joint_mtd_subset"] else "Incremental plant only" if r["node"] == "Nyhamna" else "Standalone, excluded"]
                   for r in result["node_ledger"] if r["active_positive"] and r["physical_timing_at_actual_cutoff"]["monthly_loss_mcm_d"] is not None],
        "scopes": [[r["node"], r["forecast_treatment"], "Compatible" if r["replacement_compatible"] else "Unavailable", r["reason"]]
                   for r in result["node_ledger"] if r["active_positive"] or r["node"] == "Dornum"],
        "scenarios": [[r["node"], f'{r["alpha"]:.2f}', number(r["monthly_assumed_loss_mcm_d"]),
                       f'{r["timing"]["delta_known_mcm_d"]:+.6f}', number(r["standalone_mtd_continuation_before_unplanned_mcm_d"])]
                      for r in result["rich_scenario_accounting"] if r["scenario_kind"] == "stress_grid"],
    }


def figures(result):
    f = result["workbook_trace"]["forecast_mcm_d"]
    a = result["substitution_subset"]
    b = result["mtd_subset"]
    d = result["diagnostics_at_actual_cutoff"]
    comparison = go.Figure(go.Bar(
        x=["Excel reference", "A · substitute 3 fields", "Observed MTD continuation", "B · known subset, before unplanned"],
        y=[f, a["hypothetical_forecast_mcm_d"], d["actual_mtd_mcm_d"], b["monthly_before_future_unplanned_mcm_d"]],
        marker_color=["#687582", "#50729F", "#7AA64E", "#AC0B3D"],
        text=[f'{value:.3f}' for value in [f, a["hypothetical_forecast_mcm_d"], d["actual_mtd_mcm_d"], b["monthly_before_future_unplanned_mcm_d"]]],
        textposition="outside", hovertemplate="%{x}<br>%{y:.6f} mcm/d<extra></extra>"))
    comparison.update_layout(height=335, yaxis_title="Monthly-average production, mcm/d", showlegend=False)
    comparison.update_yaxes(range=[0, 365])
    changes = go.Figure()
    changes.add_bar(name="Full-month substitution: A", x=[r["node"] for r in result["substitutions"]],
                    y=[r["forecast_change_mcm_d"] for r in result["substitutions"]], marker_color="#50729F")
    changes.add_bar(name="MTD timing: B (alternative basis)", x=[r["node"] for r in result["substitutions"]],
                    y=[next(n for n in result["node_ledger"] if n["node"] == r["node"])["physical_timing_at_actual_cutoff"]["delta_known_mcm_d"] for r in result["substitutions"]],
                    marker_color="#AC0B3D")
    changes.update_layout(height=325, barmode="group", yaxis_title="Signed monthly contribution, mcm/d")
    daily = go.Figure()
    for r, color in zip([r for r in result["node_ledger"] if r["selected_for_joint_mtd_subset"]], ["#7AA64E", "#50729F", "#AC0B3D"]):
        daily.add_scatter(name=r["node"], x=list(r["daily_profile"]), y=list(r["daily_profile"].values()),
                          mode="lines", line=dict(shape="hv", color=color),
                          hovertemplate="%{x}<br>Loss %{y:.6f} mcm/d<extra>" + r["node"] + "</extra>")
    daily.add_vrect(x0=result["actuals_snapshot"]["observations"][0]["date"],
                    x1=(date.fromisoformat(d["data_as_of"]) + timedelta(days=1)).isoformat(),
                    fillcolor="#DCE5EE", opacity=.4, line_width=0,
                    annotation_text="Observed MTD through 15 November", annotation_position="top left")
    daily.update_layout(height=330, yaxis_title="Estimated daily loss, mcm/d", hovermode="x unified")
    sensitivity = go.Figure()
    for name, color in zip(("Åsgard", "Kristin", "Njord"), ("#AC0B3D", "#50729F", "#7AA64E")):
        rows = [r for r in result["rich_scenario_accounting"] if r["node"] == name and r["scenario_kind"] == "stress_grid"]
        sensitivity.add_scatter(name=name, x=[r["alpha"] for r in rows],
                                y=[r["timing"]["delta_known_mcm_d"] for r in rows], mode="lines+markers", line_color=color,
                                hovertemplate="α=%{x:.2f}<br>MTD timing %{y:+.6f} mcm/d<extra>" + name + "</extra>")
    sensitivity.add_vline(x=1.0, line_dash="dot", line_color="#687582")
    sensitivity.update_layout(height=325, xaxis_title="Assumed constant inlet / marketed volume ratio α",
                              yaxis_title="Isolated monthly timing contribution, mcm/d")
    for chart in (comparison, changes, daily, sensitivity):
        chart.update_layout(template="plotly_white", font=dict(family="Arial", size=13, color="#0A1728"),
                            margin=dict(l=60, r=20, t=38, b=65), paper_bgcolor="white", plot_bgcolor="white",
                            legend=dict(orientation="h", y=-.2))
        chart.update_xaxes(automargin=True)
        chart.update_yaxes(zeroline=True, zerolinecolor="#99A7B4", gridcolor="#E5E9ED")
    return {"forecast-comparison": comparison, "alternative-contributions": changes,
            "daily-losses": daily, "group-sensitivity": sensitivity}


def render(folder):
    result = read_json(folder / "results.json")
    tables = report_tables(result)
    save_json(folder / "report-tables.json", tables)
    charts = figures(result)
    save_json(folder / "charts.json", {name: json.loads(chart.to_json()) for name, chart in charts.items()})
    plots = {name: chart.to_html(full_html=False, include_plotlyjs=False, div_id="chart-" + name,
                                 config={"displaylogo": False, "responsive": True}) for name, chart in charts.items()}
    d = result["diagnostics_at_actual_cutoff"]
    f = result["workbook_trace"]["forecast_mcm_d"]
    a, b = result["substitution_subset"], result["mtd_subset"]
    original = result["frozen_current_dashboard"]
    old = result["older_dashboard_replay"]
    visund_clipping = next(node for node in result["node_ledger"] if node["node"] == "Visund")["existing_paths"][0]["daily_clipping_diagnostic"]
    n = number
    headline = f'Three compatible substitutions raise Excel by {a["change_mcm_d"]:+.3f} mcm/d; the MTD timing alternative is {b["change_mcm_d"]:+.3f} mcm/d.'
    limitation = "These are alternative accounting bases. The current-cutoff future-unplanned allowance is unavailable, so a complete adjusted forecast and residual remain unknown. Other known effects remain conditional or excluded."
    html = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Norwegian maintenance v10 · forecast accounting</title><style>
body{{margin:0;background:#F1F4F6;color:#0A1728;font:15px/1.5 Arial,sans-serif}}main{{max-width:1120px;margin:auto;background:white;padding:24px 32px}}h1{{font-size:27px;margin:0 0 8px}}h2{{font-size:20px;margin:24px 0 6px}}p{{margin:8px 0}}a{{color:#AC0B3D}}.context{{color:#526170}}.pair{{display:grid;grid-template-columns:1fr 1fr;gap:22px}}.formula{{padding:10px 0;border-bottom:2px solid #CDD4DB}}.table-wrap{{overflow-x:auto}}table{{border-collapse:collapse;font-size:13px;width:100%}}td,th{{padding:7px 9px;border-bottom:1px solid #CDD4DB;text-align:left;vertical-align:top}}th{{background:#F1F4F6}}summary{{cursor:pointer;font-weight:bold}}@media(max-width:750px){{main{{padding:18px 12px}}.pair{{grid-template-columns:1fr}}}}
</style><script>{get_plotlyjs()}</script></head><body><main>
<h1>Maintenance accounting: two coherent alternatives</h1><p>{headline}</p>
<p class="context">November 2026 · maintenance snapshot 17 November · observed production through <strong>15 November</strong> · capability references end August. Research shadow; Excel and dashboard unchanged.</p>
<p>{limitation}</p>
{plots['forecast-comparison']}
<p>A changes only the three compatible workbook loss inputs. B starts from the observed {n(d['actual_mtd_mcm_d'])} mcm/d pace and changes only those streams’ maintenance conditions. Its {b['monthly_before_future_unplanned_mcm_d']:.3f} mcm/d subtotal is <strong>before future unplanned maintenance</strong>; it is not a complete forecast.</p>
<div class="pair"><div class="formula"><strong>A · whole-month substitution</strong><br>Original HN + net field output after replacement − net field output before replacement.<br>Keep Excel gross rates, caps and manual terms; replace each compatible deduction once.</div><div class="formula"><strong>B · observed-MTD continuation</strong><br>MTD + (remaining days / month days) × (observed-period loss − remaining-period loss).<br>Here 15 / 30; use actual represented dates, not the 17 November analysis date.</div></div>
<h2>Same events, different accounting questions</h2>{plots['alternative-contributions']}
<p>A produces <strong>{a['hypothetical_forecast_mcm_d']:.3f}</strong> versus Excel <strong>{f:.3f}</strong> mcm/d. B produces a {b['change_mcm_d']:+.3f} mcm/d change from MTD continuation. <strong>Do not add A and B.</strong></p>
{html_table(SUB_HEADERS, tables['substitutions'])}
<p>Dvalin retains its supported physical classification; Ormen Lange and Visund remain conditional. These substitutions preserve Excel gross assumptions, which differ from the physical capability references.</p>
<h2>What is already in MTD, and what comes next?</h2>{plots['daily-losses']}
<p>Observed MTD already contains realised operating conditions. Individual event losses are estimates, not measured field attribution. Dvalin’s future restriction lowers the monthly result; Ormen Lange’s constant restriction gives no timing change; Visund’s remaining loss is greater than its observed-period average.</p>
{html_table(TIMING_HEADERS, tables['timing'])}
<h2>Group assumptions remain separate candidates</h2>{plots['group-sensitivity']}
<p>At α=1, Åsgard contributes {next(r for r in result['rich_scenario_accounting'] if r['node']=='Åsgard' and r['is_primary'])['timing']['delta_known_mcm_d']:+.6f}, Kristin 0 and Njord {next(r for r in result['rich_scenario_accounting'] if r['node']=='Njord' and r['is_primary'])['timing']['delta_known_mcm_d']:+.6f} mcm/d to isolated MTD continuation. The ratio is assumed, not calibrated. Whole groups cannot replace licence deductions without allocation; these curves are not combined.</p>
<p>St Fergus remains route displacement, not production loss. Nyhamna contributes only its incremental loss after surviving upstream feed: zero under the retained conditional mapping. Troll’s regression remains unchanged. No national additive loss is calculated.</p>
<details><summary>Active-point accounting decisions</summary>{html_table(SCOPE_HEADERS, tables['scopes'])}</details>
<h2>Cutoffs and unresolved inputs</h2>
<ul><li>The pinned workbook HN is {f:.6f}; HP {result['workbook_trace']['hp_cached_actual_mcm_d']:.6f} is a frozen actual cache, not a forecast. Pinned Tracking has six complete days; the separate accepted actuals feed has fifteen.</li>
<li>The older dashboard export used {old['diagnostics']['forecast_mcm_d']:.6f} and eleven observed days. It reproduces exactly, including its −1.085469 future-unplanned contribution. That nineteen-day risk cannot be reused for the current fifteen-day horizon.</li>
<li>The current registered frozen dashboard has no complete outlook. Replaying that absence, rather than borrowing the older forecast or risk, preserves its calculation meaning.</li>
<li>Gas-day alignment and same-month transfer from field marketed gas to the accepted pipeline-actual measure remain conditional. No 2026 fitting or scoring was performed.</li></ul>
<p>Next: review compatible substitutions and the selected timing subset; obtain matching-cutoff unplanned evidence and resolve group allocations before a complete read-only dashboard shadow. No operational adoption.</p>
<p><a href="review.md">Detailed review</a> · <a href="results.json">Authoritative results</a> · <a href="accounting-ledger.csv">Accounting ledger</a> · <a href="notice-accounting.csv">Notice intervals</a> · <a href="verification.json">Verification</a></p>
</main></body></html>'''
    (folder / "report.html").write_text(html, encoding="utf-8")
    formulas = "\n".join(f'- `{row["cell"]}` = `{row["formula"]}`; cached `{row["value"]}`.'
                          for row in result["workbook_trace"]["aggregate_cells"] if row["formula"])
    helper = "\n".join(f'- `{name}`: `{row["formula"]}`; value `{row["value"]}`.'
                       for name, row in result["workbook_trace"]["troll_regression"]["helper_precedents"].items())
    review = f'''# Norwegian maintenance v10: reconcile estimates with the forecast

## Finding and decision

{headline} Full-month substitution gives **{a['hypothetical_forecast_mcm_d']:.9f}** versus **{f:.9f}** mcm/d. With fifteen observed dates, the selected known-maintenance timing contribution is **{b['change_mcm_d']:+.9f}**, giving **{b['monthly_before_future_unplanned_mcm_d']:.9f}** mcm/d before future unplanned maintenance. {limitation}

No estimator is developed or re-fitted. All v9 physical profiles, conversion scenarios, route scenarios and quality gates are preserved. The experiment tests whether they can replace compatible workbook assumptions or change an observed-MTD continuation without deducting the same maintenance twice. The result supports a small accounting boundary for analyst review, not operational adoption or a complete national outlook.

## Baselines, versions and actual observation windows

- Pinned production workbook: `{result['workbook_sources']['production']['workbook']}`, SHA256 `{result['workbook_sources']['production']['sha256']}`. Registration and source evidence are in `input_provenance` and `workbook_sources`.
- Current frozen dashboard registration `{original['registration_id']}` uses HN {f:.12f}, Tracking MTD {original['diagnostics']['actual_mtd_mcm_d']:.12f} through {original['diagnostics']['data_as_of']}, and no supported future-unplanned allowance. Its complete outlook and residual are null. Its numeric bridge replays exactly.
- Older exported dashboard registration `{old['registration_id']}` uses HN {old['diagnostics']['forecast_mcm_d']:.12f}, MTD {old['diagnostics']['actual_mtd_mcm_d']:.12f} through {old['diagnostics']['data_as_of']}. Its current deviation, known-maintenance zero applied contribution, future-unplanned contribution {old['bridge']['extra_unplanned_risk_full_month_change_mcm_d']:.12f} and target {old['bridge']['remaining_difference_mcm_d']:.12f} replay exactly. Selected field adjustments are zero. These are an older workbook and actuals vintage, not the v9 baseline.
- Focal observed production: `{result['actuals_snapshot']['source']['sid']}`, daily mcm per accepted date label divided by one day. Retrieved {result['actuals_snapshot']['retrieved_at']}; observations {d['data_as_of'][:7]}-01 through {d['data_as_of']}; mean {d['actual_mtd_mcm_d']:.12f}. Source publication vintage and physical gas-day convention are unverified. No data was retrieved for v10.
- Maintenance analysis as-of {result['maintenance_analysis_as_of']}; source retrieval/publication timestamps are retained separately in `notice-accounting.csv`. Capability inputs still end August 2026. Current 2026 observations are descriptive accounting only; no fitting, parameter selection or scoring.

The workbook HP cache {result['workbook_trace']['hp_cached_actual_mcm_d']:.12f} is not F or the focal MTD mean. The production workbook’s Gassco_raw source is an exit/SEGAL aggregate, and the accepted dashboard national actual series empirically matches Tracking on comparable dates. This establishes its existing review use, not identity with national saleable production or a measured causal field loss. V10 retains that scope. Field-to-pipeline transfer within the same labelled day/month remains an explicit conditional approximation; no routing, inventory or linepack gain is invented.

## Existing workbook and dashboard equations

The workbook uses monthly average field rates. Direct field deductions typically enter `MAX(gross-deduction,0)`; Gina Krog/Skarv additionally have caps and Sleipner retains its manual addition. `workbook-components.csv` lists the complete aggregate leaves and signed national coefficients; `workbook_trace.field_deductions` contains all sixteen reproduced direct net/gross/deduction paths, active INDEX source traces, manual offsets and caps. Historical fallbacks and helper inputs remain cached boundaries. The workbook's repeated EB term is preserved exactly, not corrected or treated as a new maintenance deduction.

{formulas}

HN is the original forecast, HM its monthly bcm conversion. Gross field rates, depletion curves, annual ceilings, operating assumptions and manual terms remain frozen. HP's INDEX reads Gassco_raw C184, while the frozen Tracking window has six complete days. There is no authoritative daily Excel production forecast.

Troll is a regression, not a free-standing capacity deduction. Its existing boundary is retained:

{helper}

The active helper has maintenance coefficient −0.9712455161192672 and the production field retains its current manual term. No Troll source replacement or subtraction of the physical node loss is calculated. Nyhamna’s maintenance source input likewise is not assumed to be an additional independent national deduction.

The active review path is `production_page.main → ui.production_outlook → forecast.monthly_review`; loading/actuals replacement uses `review._analyse` and `production_actuals.attach`. `production.diagnostics` derives remaining days from the last actual date and requires contiguous complete MTD coverage. Its equations are:

```text
C = M - F
P = (r / D) * (L_observed - L_remaining)
U = -(r / D) * future_unplanned_remaining_rate
target = C + P + U
selected S = existing selected net-field monthly effects
residual = target - S
implied monthly outlook = F + target = M + P + U
```

`monthly_review` starts each future date at M, adds positive known changes and deducts negative changes once through the established production-loss pathway. `known_maintenance` checks attribution/baseline identity. Excel's monthly deductions are not added back in this MTD equation. Workbook-calendar redistribution is a legacy diagnostic and is not the active monthly-review baseline; no synthetic daily Excel forecast is constructed.

The existing future-unplanned estimator is unchanged. The older eleven-date example selects mean same-season capacity exposure 3.4277964396284832 mcm/d, converts by its existing 50% heuristic and weights by 19/30, giving −1.0854688725490196. That conversion is not used for known events. At the focal fifteen-date cutoff, the strict existing horizon gate retains no matching samples from the saved history. U, target and residual therefore remain null; neither a different horizon nor zero is substituted. The selected field total stays zero throughout this experiment. Field recommendations/automatic balancing are not recalculated.

## A. Full-month compatible substitution

Evaluate each existing net formula with the proposed monthly loss in its deduction cell; preserve any manual offset once. Recalculate HN through `production.downstream`, retaining every original aggregate formula. Let f_i be the original net formula and w_i its national coefficient:

```text
new_deduction_i = new_loss_i + existing_manual_offset_i
delta_i = w_i * (f_i(new_deduction_i) - f_i(old_deduction_i))
F_A = original F + sum(delta_i) for the reviewed, non-overlapping subset
```

{markdown_table(SUB_HEADERS, tables['substitutions'])}

The joint exact-aggregate difference is {a['change_mcm_d']:+.12f} mcm/d. Dvalin retains its supported physical classification; Ormen Lange and Visund remain conditional. The workbook’s existing gross rates are not replaced by annual P90. The latter measures demonstrated capability, so mismatches between it and gross production are recorded beside every substitution. This is a coherent hypothetical loss-input substitution, not proof of the best unconstrained forecast. Clipping is evaluated through the real formula, never approximated as an unconditional old-minus-new deduction.

The daily Visund deduction input has a clipping/averaging difference: the saved calendar’s daily net mean is {visund_clipping['mean_daily_net_mcm_d']:.12f} versus the monthly formula’s {visund_clipping['workbook_monthly_net_mcm_d']:.12f}, a {visund_clipping['difference_mcm_d']:.12f} mcm/d gap. A mean-preserving redistribution is not an authoritative daily Excel forecast. Consequently `comparison_of_accounting_bases` is labelled an input-profile identity; a future-only subtraction on that profile is not adopted as a forecast change. Dvalin and Ormen Lange do not have that clipping gap. No full-month substitution is simultaneously applied in approach B.

## B. MTD-conditioned remaining month

Use **15 observed dates and 15 remaining dates**, not the 16 completed Oslo dates assumed by the v9 schedule-only diagnostic or the current calendar date. For signed effects K = −loss, the accepted formula is `P = (r/D)*(K_remaining-K_observed)`. Daily arithmetic independently gives `P = sum(L_observed - L_day for each future day)/D`.

{markdown_table(TIMING_HEADERS, tables['timing'])}

For Dvalin, Ormen Lange and Visund, r/D=0.5. The existing forecast engine reproduces the same joint contribution {b['change_mcm_d']:+.12f}. F cancels in the implied MTD continuation: {d['actual_mtd_mcm_d']:.12f} + ({b['change_mcm_d']:.12f}) = {b['monthly_before_future_unplanned_mcm_d']:.12f} before U. The difference from F is {b['difference_from_workbook_before_future_unplanned_mcm_d']:+.12f}, not the complete target. Applying A on top would double count an alternative treatment of these same losses.

Observed national MTD already reflects realised restrictions and all other operating conditions; estimated elapsed event losses are not subtracted again or claimed as independently measured attribution. The method assumes other operating conditions continue. Missing actual dates fail closed. Day-normalised loss profiles already include interval/DST weighting; no second hourly weighting is applied.

The selected streams are distinct. Ormen Lange and Dvalin share Nyhamna; its conditional upstream-surviving-feed calculation is retained and has zero incremental plant loss on every day. It is not added as a standalone loss. No active Kollsnes restriction is added to Visund. Oseberg, Troll, rich-gas groups and exit effects are excluded from this subset. The subset is not total national maintenance and does not validate unconstrained plant capacity or all routes.

## Assumed groups, routing and unmatched accounting

{markdown_table(SCOPE_HEADERS, tables['scopes'])}

{markdown_table(SCENARIO_HEADERS, tables['scenarios'])}

For Åsgard, Kristin and Njord, v9 applies the same engine to `Q_in = α*Q_dry` and converts loss back by dividing by the same α. The accepted exploratory α grid 0.90/1.00/1.10/1.20 and exact binding-threshold diagnostics are copied unchanged. No α is selected from forecast discrepancies, workbook deductions or protected outcomes. Their timing contributions are meaningful **isolated conditional candidates**; no group is allocated to workbook licence cells and no group is added to the selected national subset. Åsgard–Tyrihans/Kristin gas lift remains an overlap warning. Njord's elapsed event creates a positive recovery contribution even though its total monthly loss is positive; adding the whole monthly loss to future deductions would have the wrong accounting sign.

St Fergus/Vesterled keeps every v9 rerouting scenario and no national production adjustment. A loss at an exit may displace delivery or move to another route. Dornum 2026-136 remains a zero-unavailability route item with unknown production attribution. No route scenario is combined with Oseberg or upstream losses. Inactive points preserve current treatment; missing production is not silently assigned zero. All 33 nodes and 26 notice identities remain in the accounting ledger, including 25 positive notices. Notice standalone, merged asset and attributed network amounts are separate evidence, never additive deductions.

## Implementation and verification

`maintenance_accounting.py` contains only validation, timing identities, formula-result substitution accounting and overlap guards. `maintenance_accounting_inputs.py` loads pinned read-only sources and traces the workbook. `maintenance_accounting_research.py` invokes existing workbook and forecast functions and exports the ledger. The physical engine and v9 calculations are unchanged. Reports use only `results.json`; no reporting function estimates losses. The proposed future consumption boundary is the existing v9 node output plus `results.json` keys `substitutions`, `substitution_subset`, `node_ledger`, `mtd_subset` and `rich_scenario_accounting`. Accounting basis, cutoff, quantity role, scope flags and null complete forecasts must travel with the numbers. This is not an adopted shared interface.

Reproduce from the repository root with the mandated interpreter and existing pinned inputs:

```powershell
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_accounting_research --output outputs/norway_review/<new-run>
& '../.envs/env1.0/python.exe' -X utf8 -B -m pytest norway/tests/test_maintenance_accounting.py norway/tests/test_maintenance_assumptions.py norway/tests/test_maintenance_universe.py norway/tests/test_maintenance_tiers.py norway/tests/test_maintenance_shadow.py norway/tests/test_maintenance_refresh.py norway/tests/test_maintenance_states.py norway/tests/test_maintenance_coverage.py norway/tests/test_maintenance_throughput.py norway/tests/test_maintenance_impact_reconciliation.py norway/tests/test_maintenance_impact_pilot.py norway/tests/test_production_actuals.py norway/tests/test_conditional_forecast.py norway/tests/test_maintenance_forecast.py norway/tests/test_daily_maintenance.py -q -p no:cacheprovider --junitxml=outputs/norway_review/<new-run>/tests.xml
& '../.envs/env1.0/python.exe' -X utf8 -B -m pytest norway/tests/test_maintenance_accounting.py -q -p no:cacheprovider --junitxml=outputs/norway_review/<new-run>/accounting-tests.xml
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.verify_maintenance_accounting outputs/norway_review/<new-run>
```

`verification.json`, `offline-replay.json`, `tests.xml`, `accounting-tests.xml` and `manifest.json` record actual checks, inputs/code hashes and preservation. The final focused rerun overlaps the regression suite and must not be added as unique tests. Three existing Halten reference-workbook tests skip because their private fixtures are absent; no v10 test skips. Existing NumPy/pandas timedelta deprecation warnings are retained. Independent arithmetic checks dates, daily/monthly units, clipping, like-for-like eligibility, scenario sensitivities, unknown propagation and actual embedded Plotly specifications/tables/links. Previous v9 and earlier run files, Excel, operational code, state and Git index are protected. Browser screenshots/PDFs are not used; final rendered visual acceptance remains with the analyst.

## Recommendation and remaining decisions

1. Approve or reject the three compatible substitutions as a research accounting option, preserving gross assumptions and clipping. Do not treat their small positive change as a full forecast recommendation.
2. Retain the observed-date timing method for the actual monthly-review equation. Display the −1.792228 subset effect and its missing U openly. Obtain matching-cutoff future-unplanned evidence through the existing approved loading path before a complete forecast target; do not alter that estimator.
3. Keep rich groups as isolated assumption sensitivities until licence allocation, gas lift and field-to-actuals timing are reviewed. Preserve Oseberg scope, Troll regression and incremental Nyhamna accounting. Keep St Fergus as route risk.
4. The accounting functions are reusable for a read-only partial display after review. A complete integrated alternative forecast is **not ready** while matching-horizon U and material scope/aggregation inputs remain unresolved. No operational adoption, dashboard edits, forecast changes or Excel writes are made.
'''
    (folder / "review.md").write_text(review, encoding="utf-8")
