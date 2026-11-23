"""Practical v6 shadow reports from authoritative results only; offline charts."""
from __future__ import annotations

from html import escape
import json

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs
from plotly.subplots import make_subplots

from norway.analysis.maintenance_shadow_inputs import read_json, save_json
from norway.analysis.maintenance_throughput_report import number, markdown_table, html_table


def node_rows(result, active_only=False):
    return [[row["asset"], row["assessment_status"], number(row["physical_loss_mcm_d"]), number(row["fixed80_loss_mcm_d"]),
             number(row["delta_known_mcm_d"]), row["reference"].get("last_observation_month", "Not assessed"),
             row["reference"].get("reference_month_end_age_days", "Not assessed"), row["assessment_reason"] or row["scope_reason"]]
            for row in result["nodes"] if not active_only or row["active"] is True]


def workbook_rows(result):
    return [[row["asset"], number(row["workbook_embedded_deduction_mcm_d"]), number(row["physical_loss_mcm_d"]),
             number(row["workbook_minus_physical_mcm_d"]), number(row["delta_known_mcm_d"]), row.get("workbook_source_cell")]
            for row in result["nodes"] if row["workbook_embedded_deduction_mcm_d"] is not None]


def figures(result):
    active = [row for row in result["nodes"] if row["active"] is True]
    assessed = [row for row in active if row["physical_loss_mcm_d"] is not None]
    charts = {}
    chart = go.Figure()
    palette = ["#50729F", "#774988", "#7AA64E", "#A61F3F", "#A255B3", "#CDB946"]
    for index, node in enumerate(assessed):
        own = [row for row in result["daily_effects"] if row["asset"] == node["asset"]]
        conditional = node["scope_classification"] != "Physical estimate"
        chart.add_scatter(x=[row["date"] for row in own], y=[row["physical_loss_mcm_d"] for row in own],
                          name=node["asset"] + (" (conditional)" if conditional else " (physical)"), mode="lines",
                          line={"color": palette[index % len(palette)], "dash": "dash" if conditional else "solid"})
    chart.update_layout(height=365, yaxis_title="Daily calendar-average physical loss, mcm/d", yaxis_rangemode="tozero",
                        xaxis_title="Separate node envelopes — never a national stacked total")
    charts["daily-timeline"] = chart
    chart = go.Figure()
    chart.add_bar(name="Fixed80 capacity benchmark", x=[row["asset"] for row in active], y=[row["fixed80_loss_mcm_d"] for row in active], marker_color="#7C8794")
    chart.add_bar(name="Physical estimate (hatched = conditional)", x=[row["asset"] for row in active], y=[row["physical_loss_mcm_d"] for row in active],
                  marker={"color": "#AC0B3D", "pattern": {"shape": ["/" if row["scope_classification"] != "Physical estimate" else "" for row in active]}})
    chart.update_layout(height=355, barmode="group", yaxis_title="Full-month-average loss, mcm/d", yaxis_rangemode="tozero")
    charts["physical-fixed80"] = chart
    chart = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=.12,
                          subplot_titles=["Available capacity and the production counterfactual", "Physical production lost versus capacity unavailable"])
    buttons = []
    for index, node in enumerate(assessed):
        own = [row for row in result["daily_effects"] if row["asset"] == node["asset"]]
        series = [("Available capacity", "available_capacity_mcm_d", 1, "#50729F", "solid"),
                  ("Production without maintenance", "production_without_maintenance_mcm_d", 1, "#0A1728", "dash"),
                  ("Production with maintenance", "production_with_maintenance_mcm_d", 1, "#AC0B3D", "solid"),
                  ("Physical loss", "physical_loss_mcm_d", 2, "#AC0B3D", "solid"),
                  ("Merged unavailable capacity", "unavailable_capacity_mcm_d", 2, "#7C8794", "dot")]
        for label, key, panel, color, dash in series:
            chart.add_scatter(x=[row["date"] for row in own], y=[row.get(key) for row in own], name=label,
                              line={"color": color, "dash": dash}, mode="lines", visible=index == 0, row=panel, col=1)
        visible = [False] * (len(assessed) * len(series))
        visible[index * len(series):(index + 1) * len(series)] = [True] * len(series)
        buttons.append({"label": node["asset"], "method": "update", "args": [{"visible": visible}, {"title": node["asset"]}]})
    chart.update_layout(height=555, title=assessed[0]["asset"] if assessed else "No physical estimate available",
                        updatemenus=[{"buttons": buttons, "x": 1, "xanchor": "right", "y": 1.2}] if buttons else [], legend_orientation="h")
    chart.update_yaxes(title_text="mcm/d", rangemode="tozero")
    charts["binding-mechanism"] = chart
    for chart in charts.values():
        chart.update_layout(template="plotly_white", font={"family": "Arial, sans-serif", "size": 13, "color": "#0A1728"},
                            margin={"l": 65, "r": 20, "t": 75, "b": 65}, paper_bgcolor="white", plot_bgcolor="white")
    return charts


def render(folder):
    result = read_json(folder / "results.json")
    coverage, maintenance = result["coverage"], result["maintenance_source"]
    refresh = result["production_refresh_summary"]
    refresh_text = (f"Captured production source outcomes: {refresh['successful_retrievals']} successful retrievals, "
                    f"{refresh['failed_with_fallback']} failures with dated fallback, {refresh['not_attempted']} not attempted. "
                    f"Of successful requests, {refresh['successful_unchanged_latest_month']} retain the previous latest observation month "
                    f"and {refresh['successful_identical_returned_points']} return identical points. "
                    "Unchanged observations are a successful retrieval, not a request failure.")
    execution_text = ("This execution made fresh read-only source requests." if result["reproduction"]["command_mode"] == "fresh" else
                      "This execution replays captured evidence offline; the source outcomes describe its original capture, not new requests.")
    outcome_headers = ["Field", "Retrieval outcome", "Latest observation", "Missing completed months", "Source retrieved", "Analysis as-of", "Publication vintage"]
    outcome_rows = [[row["field"], row["retrieval_outcome"], row["latest_observation_month"],
                     ", ".join(row["missing_completed_months"] or []), row["retrieved_at"], row["analysis_as_of"], row["publication_vintage"] or "Unverified"]
                    for row in result["production_source_outcomes"]]
    route_rows = [[row["event_id"], row["asset"], row["capacity_status"], row["physical_reason"]]
                  for row in result["notice_ledger"] if row["event_id"] in coverage["separate_route_exit_notice_ids"]]
    route_headers = ["Notice", "Exit", "Capacity observation", "Production attribution"]
    assessed = [row for row in result["nodes"] if row["active"] and row["physical_loss_mcm_d"] is not None]
    unassessed = [row for row in result["nodes"] if row["active"] and row["physical_loss_mcm_d"] is None]
    reference_rows = [[row["asset"], row["reference"].get("method"), number(row["normal_throughput_mcm_d"]),
                       row["reference"].get("last_observation_month"), row["reference"].get("reference_month_end_age_days"),
                       row["reference"].get("valid_month_count", len(row["reference"].get("reference_months", []))),
                       ", ".join(row["reference"].get("excluded_reference_months", [])) or "None",
                       row["reference"].get("missing_completed_tail_months")] for row in assessed if row["asset"] != "Nyhamna"]
    example_rows = []
    for kind in ("binding", "non_binding"):
        example = next((row for row in result["interval_examples"] if row["kind"] == kind and row["asset"] != "Nyhamna"), None)
        if example:
            example_rows.append([kind.replace("_", "-"), example["asset"], example["date"], number(example["normal_throughput_mcm_d"]),
                                 number(example["technical_capacity_mcm_d"]), number(example["available_capacity_mcm_d"]), number(example["maintenance_loss_mcm_d"])])
    headers = ["Node", "Assessment", "Physical loss", "Fixed80", "Signed change", "Reference month", "Reference age days", "Reason / assumption"]
    reference_headers = ["Node", "Method", "Normal mcm/d", "Last month", "Age days", "Valid months", "Excluded months", "Missing completed tail months"]
    workbook_headers = ["Node", "Excel deduction", "Physical loss", "Excel minus physical", "Signed change", "Excel input"]
    example_headers = ["Case", "Node", "Date", "Normal Q", "Capacity C", "Available A", "Loss mcm/d"]
    fallback_fields = sorted({row["fields"]["source_obj"]["discovery_field_name"] for capture in read_json(folder / "raw-snapshot.json")["production"] if capture["fallback"] for row in capture["records"]})
    freshness = (f"Maintenance retrieved {maintenance['retrieved_at']}; latest selected notice published {maintenance['latest_notice_publication']}; "
                 f"storage-as-of {maintenance['source_asof_query']}; status: {maintenance['refresh_status']}.")
    source_rows = []
    for asset, reference in result["operating_references"].items():
        for source_id, source in zip(reference["source_ids"], reference["production_sources"]):
            if source:
                source_rows.append([asset, source_id, source["retrieved_at"], source["source_asof_query"], source["publication_vintage"], source["fallback"], source["refresh_status"]])
    summary = (f"{coverage['assessed_active_nodes']} of {coverage['active_nodes']} month-affected mapped nodes have physical or conditional estimates; "
               f"{coverage['covered_positive_notices']} of {coverage['positive_notices']} positive notices covered. All {coverage['mapped_nodes']} mapped nodes are retained.")
    if not coverage["maintenance_month_coverage_verified"]:
        summary = "Maintenance fallback does not cover the requested month: activity, physical loss and benchmarks are unknown. All mapped nodes are retained."
    charts = figures(result)
    save_json(folder / "charts.json", {name: json.loads(chart.to_json()) for name, chart in charts.items()})
    save_json(folder / "report-tables.json", {"nodes": node_rows(result), "references": reference_rows, "workbook": workbook_rows(result), "examples": example_rows})
    network = result["network"]
    network_text = (f"Nyhamna standalone plant loss {number(network['standalone_plant_loss_mcm_d'])}, incremental plant loss after upstream restrictions "
                    f"{number(network['incremental_plant_loss_mcm_d'])}, and joint connected-subset loss {number(network['joint_subset_loss_mcm_d'])} mcm/d. "
                    "These are separate accounting envelopes; never add them together. The inherited three-feed, common-volume-basis assumption and omitted-feed risk remain conditional.")
    review = f"""# Norwegian physical maintenance shadow v6

Forecast month **{result['month']}**, analysis as-of **{result['as_of']}**, mode **{result['mode']}**.
Research-only on-demand calculation; no dashboard integration or operational adoption.

## Practical result

{summary}

{freshness}

{refresh_text}
{execution_text}

Successful responses are preserved as raw records, with per-attempt query,
requested dates, start/end timestamps, record/point counts and response hashes.
Failure attempts retain error type/fingerprint separately from the actual fallback
retrieval timestamp. A newer request does not change the provider observation date.

{markdown_table(outcome_headers,outcome_rows)}

Production refresh fallback fields: {', '.join(fallback_fields) or 'None'}. A recent retrieval
is not a recent observation. The reference age below is measured from the last
observation month's end to analysis as-of, independently of retrieval age. Missing
completed tail months flag an operating reference lag; no unobserved month is fabricated.
Original production publication vintages are unverified even where a source
storage-as-of query was used. Pinned replay preserves later-retrieved descriptive
data as v5 used it, and is not a point-in-time backtest.

{markdown_table(headers,node_rows(result))}

All loss, benchmark and signed-change values are monthly-average mcm/d. A null
physical loss means not assessed or inactive without a production/capacity
counterfactual. It never becomes fixed80. Inactive nodes are explicitly separated
from active unassessed restrictions. Any unmapped source notice is retained in
the ledger rather than silently assigned an accepted scope:
{coverage['unmapped_notice_ids']}.

Separately identified route/exit-capacity evidence is not an automatically
unmapped production outage. Dornum notice 2026-136 requires upstream and
alternative-routing attribution. Its current zero unavailable capacity is a
capacity observation, not a validated field-production loss of zero.

{markdown_table(route_headers,route_rows)}

## Mechanism, units and calendar accounting

Use the unchanged shared `maintenance_throughput.py` equation:

```
without = min(normal_throughput, technical_capacity)
with_maintenance = min(normal_throughput, available_capacity)
physical_loss = max(0, without - with_maintenance)
```

All quantities require compatible standard-volume mcm/d scope. Normal throughput
is demonstrated capability, not verified unconstrained expected production.
Source-invalid absolute availability is not clipped or repaired. The existing
interval merger takes the lowest simultaneous available capacity per node before
calculating loss. Daily values use fractions of the actual Oslo calendar day
(23/24/25 hours), then the monthly mean divides by every day of the month.
Partial hours/days and overlapping notices retain the same v2–v5 treatment.
Announced capacity unavailable is different from lost production. Fixed80 is
0.8 times the merged unavailable-capacity rate, separately averaged; it is not
the physical equation or an extra workbook deduction.

{markdown_table(example_headers,example_rows)}

These are estimated interval responses to real schedules, not observed causal
production changes. Reduced capacity above Q is non-binding. A release can only
recover an existing binding loss up to achievable throughput. Signed negative U
is retained with its source meaning. A signed release/test is applied only when
every hour matches a unique contemporaneous parent baseline with an independent
ceiling above the released availability. It changes that parent for those hours;
it is not added as a separate negative outage. Unmatched records, partial tests,
inconsistent identities and unverified upgrades make the affected node unknown.
No technical upgrade is inferred from a negative sign. Other nodes continue.

The signed elapsed-to-remaining effect uses completed Oslo calendar dates before
as-of, not claimed actual-production MTD coverage. With daily signed effects
K_E=-mean(elapsed loss) and K_R=-mean(remaining loss),
`delta_known = remaining_days / month_days * (K_R-K_E)`.
Positive is an expected maintenance recovery from elapsed conditions. When no
elapsed or remaining days exist, the comparison is unavailable. Neither this
change nor the full-month loss is added to a workbook-incremental comparison.

## Operating references and retained scope decisions

{markdown_table(reference_headers,reference_rows)}

Strict 12-month P90 is the provisional shadow default. Six-month P90/maximum and
12-month maximum remain descriptive regime diagnostics in results.json. They are
not selected by forecast error. Only Oseberg may use the authorised research-shadow
minimum10/12 exception: invalid group months are excluded without imputation,
the strict result remains unavailable, and counts/missing months are displayed.
No other field receives this exception automatically. Oseberg's negative May2026
source value remains an invalid operating observation, not a capacity increase.

Dvalin remains the supported physical research case. Visund, Ormen Lange, Nyhamna,
Troll and Oseberg remain conditional, with each retained assumption in the node
summary. Current Q above a notified C is explicitly bounded by min(Q,C), not
evidence that source definitions have become identical. No scope is promoted.
Åsgard/Kristin/Njord rich-gas inlet versus marketed production and St Fergus
upstream/alternative-route attribution remain unresolved. New restrictions at
previously inactive nodes are not automatically given physical mappings.

## Processing network and Excel accounting

{network_text}

Network status: {network['status']}; reason: {network.get('reason')}.
The unchanged connected-subset calculation removes upstream losses first and
then applies only incremental downstream loss. Its historical hard-coded period
summary is not consumed: this shadow recomputes period accounting for the selected
month/as-of. Source and scope uncertainty can block the network independently.
No validated national additive loss is calculated.

{markdown_table(workbook_headers,workbook_rows(result))}

Workbook status: {result['workbook_source']['refresh_status']}.
Registration: {result['workbook_source']['registration']['registered_at']}.
Original source vintage: {result['workbook_source']['registration']['sources']['production'].get('source_vintage')}.
Verification of original registered bytes: {result['workbook_source'].get('verified_at')}.

Only the established Dvalin/Visund/Ormen deduction mappings are compared when the
captured workbook month matches. Columns distinguish existing Excel deduction,
physical monthly loss, their arithmetic difference and the signed schedule
change. They are not an automatic forecast revision or additional deduction.
Oseberg licence versus group, Troll's regression and processing/exit scopes stay
incomparable. Every node has an explicit comparison availability/reason. A changed
or unavailable workbook path retains the dated registered snapshot with that
status; another forecast month is never silently matched to November deductions.
Excel, field adjustments, future-unplanned assumptions and the dashboard are unchanged.

## Provenance, replay and verification

`raw-snapshot.json` contains raw records, IDs, publication metadata, observation
timestamps, retrieval times, query as-of, workbook evidence and the retained
22-node registry. Results and both reports use one calculation object. No live
source cache is loaded or updated by this command; direct existing read-only
source access writes evidence only inside the new shadow run. Failed refreshes
retain the last verifiable source and its old timestamp, not the attempt time.
Fallback month coverage is checked separately from retrieval age.

{markdown_table(['Node/reference','Source ID','Retrieved','Storage as-of','Publication vintage','Fallback','Status'],source_rows)}

One CLI entry point, using the mandatory workspace interpreter from repository root:

```powershell
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_shadow --mode replay --output outputs/norway_review/maintenance-shadow_<new-version>-replay
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_shadow --mode fresh --as-of <ISO-timestamp-with-offset> --month YYYY-MM --output outputs/norway_review/maintenance-shadow_<new-version>-fresh
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_shadow --mode replay --snapshot {folder.relative_to(folder.parents[2]).as_posix()}/raw-snapshot.json --output outputs/norway_review/maintenance-shadow_<new-version>-offline
```

Replay defaults to v5's pinned November/as-of snapshot, or inherits the supplied
raw snapshot's dates. Overrides may not relabel a captured vintage. Fresh mode
requires explicit month/as-of; `--snapshot` optionally supplies its dated fallback.
Each command creates a new flat versioned folder and refuses existing destinations.
`verification.json`, source hashes in `manifest.json`, safety receipts and shared
test evidence record actual checks. Direct checks cover JSON/CSV/chart/table
agreement, source timestamps, every notice, losses, calendar and network accounting,
and protected earlier/operational/Git files. No browser or PDF conversion is used.
Final rendered visual acceptance belongs to the analyst.

The calculation is descriptive; there is no model fitting, historical scoring or
protected2026 holdout evaluation. V5's limited historical evidence remains research
context, not a shadow acceptance threshold. Passing checks is not operational adoption.

## Outstanding decisions

This user-authorised research shadow is ready for on-demand analyst review.
Dashboard integration still needs explicit approval, a freshness policy for
lagged references, approved presentation of conditional scopes and missing-data
exceptions, reconciled rich-gas/route definitions and identifiable signed-state
ancestry. No automatic national total, forecast change, scheduled job, source
provider change, installation, commit or push is part of this milestone.
"""
    (folder / "review.md").write_text(review, encoding="utf-8")
    chart = lambda name: f'<div id="{name}" class="chart"></div>'
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Norwegian maintenance shadow — {result['month']}</title>
<style>body{{font:16px/1.5 Arial,sans-serif;background:#F1F4F6;color:#0A1728;margin:0}}main{{max-width:1150px;margin:auto;padding:24px 30px;background:white}}h1{{font-size:27px;margin:0 0 10px}}h2{{font-size:21px;margin:28px 0 8px}}a{{color:#AC0B3D}}p{{margin:8px 0 14px}}.chart{{width:100%}}.table-wrap{{overflow:auto}}table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{text-align:left;vertical-align:top;padding:8px;border-bottom:1px solid #CDD4DB}}.note{{border-left:3px solid #AC0B3D;padding-left:12px}}summary{{cursor:pointer;font-weight:bold}}details{{margin:16px 0}}@media(max-width:650px){{main{{padding:15px}}h1{{font-size:23px}}}}</style></head><body><main>
<h1>Norwegian maintenance: read-only physical shadow</h1>
<p>{escape(result['month'])} · As-of {escape(result['as_of'])} · {escape(result['mode'])} · research only</p>
<p>{escape(summary)} No national additive loss is estimated.</p>
<p class="note">{escape(freshness)} Production reference dates and ages below are independent of retrieval dates. {len(fallback_fields)} field sources use dated fallback evidence after refresh failure.</p>
<p>{escape(refresh_text)} {escape(execution_text)}</p>
<details><summary>Production source outcomes and observation dates</summary>{html_table(outcome_headers,outcome_rows)}<p>Per-request response hashes, requested windows and timestamps: <a href="production-source-outcomes.csv">source-attempt ledger</a>. Publication vintages remain unverified.</p></details>
{html_table(reference_headers,reference_rows)}
<p>Q is demonstrated operating capability, not an unconstrained production forecast. Oseberg alone may use minimum 10 valid months out of 12, with exclusions shown; its strict result remains unavailable. Conditional estimates are labelled and drawn differently from the supported Dvalin case.</p>
<h2>Daily losses show separate node effects</h2>{chart('daily-timeline')}
<p>Dashed lines are conditional. Values average interval effects over each Oslo calendar day. These streams overlap through processing and cannot be stacked into a national estimate. Elapsed means completed calendar dates before as-of; the current day belongs to the remaining period.</p>
<h2>Physical loss versus a fixed capacity guess</h2>{chart('physical-fixed80')}
<p>Missing physical bars mean <strong>not assessed</strong>, not zero. Fixed80 is 80% of merged capacity unavailable, independently labelled. It never fills missing physical estimates.</p>
{html_table(['Unassessed active node','Why physical loss is unknown'],[[row['asset'],row['assessment_reason']] for row in unassessed])}
<h2>Why a restriction binds — or does not</h2>{chart('binding-mechanism')}
<p>Production without maintenance is min(Q,C); production with maintenance is min(Q,A). Loss is the positive difference. Overlapping notices use the lowest A before taking daily means. Availability above Q causes no loss; releasing capacity beyond Q creates no automatic gain.</p>
{html_table(example_headers,example_rows)}
<p>Signed releases and temporary tests need an identified reference state and independent ceiling. Unmatched notices make that node unknown; they are never reversed mechanically into outages. <a href="notice-ledger.csv">All notices and unresolved records</a>.</p>
<details><summary>Separate route/exit-capacity evidence</summary>{html_table(route_headers,route_rows)}<p>Dornum 2026-136 requires separate upstream and alternative-route attribution. Zero unavailable exit capacity is not a validated production-loss estimate.</p></details>
<h2>Excel comparisons retain existing accounting</h2>{html_table(workbook_headers,workbook_rows(result))}
<p>All rates above are monthly-average mcm/d. “Excel minus physical” compares deductions; “signed change” measures remaining versus elapsed maintenance conditions. Neither is an extra Excel deduction. Oseberg’s group, Troll’s regression and plant/route scopes are not like-for-like workbook comparisons.</p>
<p>{escape(result['workbook_source']['refresh_status'])} Registered {escape(result['workbook_source']['registration']['registered_at'])}; original workbook publication vintage unverified.</p>
<p class="note">{escape(network_text)}</p>
<details><summary>All mapped nodes, assumptions and source limitations</summary>{html_table(headers,node_rows(result))}
<p>Åsgard, Kristin and Njord lack comparable rich-gas inlet/marketed-production definitions. St Fergus needs upstream and alternative-route attribution. Inactive nodes remain visible without invented technical capacities. Failed refreshes retain the actual earlier source date.</p>
<p>Production publication vintages are unverified; revised captures do not form a real-time backtest. No protected 2026 outcome is fitted or scored. Scope classifications and diagnostics remain conditional research, with no operational methodology change.</p></details>
<p><a href="review.md">Technical review and commands</a> · <a href="results.json">Authoritative results</a> · <a href="raw-snapshot.json">Raw snapshot</a> · <a href="node-summary.csv">Node summary</a> · <a href="daily-effects.csv">Daily effects</a> · <a href="verification.json">Verification</a></p>
</main><script>{get_plotlyjs()}</script><script>
"""
    for name, figure in charts.items():
        html += "var spec=" + figure.to_json().replace("</", "<\\/") + f";Plotly.newPlot({json.dumps(name)},spec.data,spec.layout,{{responsive:true,displaylogo:false,modeBarButtonsToRemove:['lasso2d','select2d']}});\n"
    html += "</script></body></html>"
    (folder / "report.html").write_text(html, encoding="utf-8")
