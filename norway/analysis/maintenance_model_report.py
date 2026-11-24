"""Render the HTML and technical review from the saved foundation calculation."""
from html import escape
import json

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

from ..maintenance_model import AGGREGATE_SCOPE, PRODUCTION_SCOPE

CAPACITY = "maintenance_capacity"
IMPACT = "physical_supply_impact"
RED, BLUE = "#AC0B3D", "#50729F"


def series(run, dataset, asset, grain):
    return [row for row in run[dataset] if row["asset"] == asset and row["grain"] == grain]


def rate(run, dataset, asset, metric):
    return series(run, dataset, asset, "month")[0]["rates_mcm_d"][metric]


def figures(evidence):
    first, last, history_start, history_end = evidence["runs"]

    def timeline(fig, run, dataset, asset, metric, label, color, dash="solid"):
        rows = series(run, dataset, asset, "day")
        fig.add_trace(go.Scatter(x=[r["delivery_start"] for r in rows],
                                 y=[r["rates_mcm_d"][metric] for r in rows],
                                 name=label, mode="lines+markers", line=dict(color=color, dash=dash, width=2),
                                 marker=dict(size=4), connectgaps=False,
                                 hovertemplate="%{y:.4~g} mcm/d<extra>%{fullData.name}</extra>"))

    binding = go.Figure()
    timeline(binding, last, CAPACITY, "Dvalin", "announced_unavailable", "Unavailable capacity", BLUE, "dash")
    timeline(binding, last, IMPACT, "Dvalin", "known_production_loss", "Estimated production loss", RED)
    revision = go.Figure()
    timeline(revision, first, IMPACT, PRODUCTION_SCOPE, "known_production_loss", "18 Nov capture", BLUE, "dash")
    timeline(revision, last, IMPACT, PRODUCTION_SCOPE, "known_production_loss", "23 Nov capture", RED)
    archive = go.Figure()
    timeline(archive, history_start, CAPACITY, AGGREGATE_SCOPE, "provider_unavailable", "17 Nov 2025 origin", BLUE, "dash")
    timeline(archive, history_end, CAPACITY, AGGREGATE_SCOPE, "provider_unavailable", "7 Dec 2025 outcome", RED)
    archive.add_vline(x=evidence["development"]["delivery_from"], line_dash="dot", line_color="#84909B")
    result = {"binding-chart": binding, "loss-chart": revision, "archive-chart": archive}
    for chart in result.values():
        chart.update_layout(template="plotly_white", height=285, margin=dict(t=20, l=58, r=16, b=40),
                            font=dict(family="Arial", color="#0A1728", size=13), hovermode="x unified",
                            legend=dict(orientation="h", y=1.03, yanchor="bottom", x=0),
                            yaxis=dict(title="mcm/d", rangemode="tozero", fixedrange=False),
                            xaxis=dict(type="date", showgrid=False, tickformat="%d %b"))
    return {key: json.loads(fig.to_json()) for key, fig in result.items()}


def metrics(evidence):
    first, last, history_start, history_end = evidence["runs"]
    regional = [rate(run, IMPACT, PRODUCTION_SCOPE, "known_production_loss") for run in (first, last)]
    changed = [r for r in evidence["maintenance_revisions"][0]["throughput_sensitivity"]["rows"]
               if r["asset"] != PRODUCTION_SCOPE and abs(r["full_vintage_change_mcm_d"] or 0.) > 1e-9]
    monthly = []
    for asset in ("Dvalin", "Troll", "Sleipner", "St Fergus"):
        cap = series(last, CAPACITY, asset, "month")[0]
        loss = rate(last, IMPACT, asset, "known_production_loss")
        monthly.append((asset, cap["rates_mcm_d"]["announced_unavailable"],
                        cap["volumes_mcm"]["announced_unavailable"], loss))
    archived_rates = [rate(run, CAPACITY, AGGREGATE_SCOPE, "provider_unavailable")
                      for run in (history_start, history_end)]
    start = evidence["development"]["delivery_from"]
    delta = evidence["maintenance_revisions"][1][CAPACITY]
    future_days = [r for r in delta if r["grain"] == "day" and r["delivery_start"] >= start]
    archived_remaining_delta = sum(r["delta_rates_mcm_d"]["provider_unavailable"] for r in future_days) / len(future_days)
    return regional, changed, monthly, archived_rates, archived_remaining_delta


def num(value, fmt=".3g"):
    return format(value, fmt) if value is not None else "Unavailable"


def review(evidence):
    first, last, history_start, history_end = evidence["runs"]
    regional, changed, monthly, archived, realised = metrics(evidence)
    example = evidence["worked_example"]
    interval = example["interval"]
    bridge_a, bridge_b = [r["operational_review"] for r in (first, last)]
    dev = evidence["development"]
    net, unplanned = [dev["forecasts"][k] for k in ("remaining_days_rate_revision_mcm_d", "new_unplanned_remaining_mcm_d")]
    capacity_sid = history_start["notice_source"]["sid"]
    actuals_sid = last["input_references"]["actuals"]["source"]["sid"]
    drivers = "\n".join(f"| {r['asset']} | {r['full_vintage_change_mcm_d']:+.6f} |" for r in changed)
    monthly_table = "\n".join(f"| {asset} | {num(cap, '.6f')} | {num(vol, '.6f')} | {num(loss, '.6f')} |"
                              for asset, cap, vol, loss in monthly)
    sources = "\n".join(f"- `{day['forecast_origin']}` cutoff. Notice query `{day['notice_source']['query']}`. "
                        f"Notice retrieval `{day['notice_source']['retrieved_at']}`. Production workbook "
                        f"`{day['input_references']['production_workbook']}`, registration "
                        f"`{day['input_references']['workbook_registered_at']}`. Actuals through "
                        f"{day['operational_review']['observation_cutoff']}, retrieved "
                        f"`{day['input_references']['actuals']['retrieved_at']}`." for day in (first, last))
    references = "\n".join(f"| {r['field']} | `{r['source_cell']}` | {r['reference_mcm_d']:.9f} |"
                           for r in example["components"])
    return f"""# Norway maintenance model foundation

The standalone model reproduced the accepted 18 and 23 November 2026 calculations.
Estimated announcement-driven loss across the declared production scope rose from
**{regional[0]:.6f} to {regional[1]:.6f} mcm/d** for November. The archived Gassco
fields-and-plants pair provides a second example with aggregate capacity only.
This run uses 2026 material solely for descriptive operational replay.

## Baseline and boundary

`norway.maintenance_model.run_model` consumes a retained Norway notice
snapshot, a parsed workbook and, optionally, dated actuals and forecast inputs.
`maintenance_workflow.calculate` still owns physical calculation and
`maintenance_waterfall.workflow_review` still owns the existing review bridge.
The standalone interface adds a capacity projection of the same interval merger
plus serialization, classifications with explicit unknowns and vintage joins.
Shooju adapters, mapping, network and workbook rules remain Norway-owned.
It does not import dashboard modules. The shared workbook reader still imports
Streamlit for caching. Reading the exported JSON needs only the Python standard library.

- The existing Gassco ingestion validates aligned technical (C), available (A)
  and unavailable (U) hourly triplets, normalizes asset names, selects the latest
  admissible revision at the cut-off and excludes dismissed states. A signed
  release changes its parent only with a uniquely matching absolute baseline.
  Merged intervals retain the lowest effective availability at overlapping
  points. The reported asset schedule uses the reviewed reference ceiling and
  interval-weighted C − A. Ambiguous planned/unplanned ties stay unclassified.
- Physical loss in a restricted interval is `max(0, min(Q,C) − min(Q,A))`.
  The primary Q is the complete maintenance-free workbook group with separate
  deductions neutralized and other assumptions retained. Oseberg retains the
  approved 10-of-12 P90 exception. Compatible historical series are independent
  diagnostics or eligible reference fallbacks. Dvalin is the only eligible
  80% reserve fallback under the guarded path.
- The selected production ledger uses disjoint upstream membership, only the
  excess mapped-field loss above a simultaneous quantified host loss and only
  the incremental effect at Nyhamna after surviving feed. Rich groups use
  central alpha of 1 under an inlet/marketed-volume assumption. Induced gas lift,
  complete national coverage, export rerouting and site throughput are qualified.
- Workbook `Production mcm_d!HN466` remains the editable monthly baseline.
  The Production review starts from observed MTD, applies the change in known
  losses `r/D × (L_MTD − L_remaining)`, then subtracts the future allowance
  `r/D × U_remaining` once. Field selections adjust the remaining gap. The
  balance workbook and other consumers must check embedded maintenance before
  applying a change. No model output implies a second deduction.

## Retained input vintages

{sources}

The raw Gassco catalogue uses `gassco\\past_events` through Shooju. Notice
publication and source SIDs are in each notice's metadata and history. The replay
origin is the captured notice cut-off. Actuals were retrieved separately during
each capture. Exact storage upload and point publication times are unavailable
where absent. The
source `{actuals_sid}` matches workbook Tracking on date labels, with
unverified gas-day boundary, finality and wider saleable-production scope.
The `capability_sources` records preserve the actual NPD/SODIR saleable-gas SIDs,
request windows, response hashes, observations through August 2026 and gaps
for September and October. Each processed workbook, registration and capture is
hashed under `input_references`. Neither replay is labelled as a contemporaneous
archive of the new contract. Saved input and previously approved receipt paths
are recorded in [model.json](model.json).

## Worked Sleipner interval and month

For the approved `2026-378` revision 001 only, the local D7A feed proxy uses
alpha = 1 and Q = {interval['normal_throughput_mcm_d']:.9f} mcm/d. Technical
reference capacity is {interval['technical_capacity_mcm_d']:.1f} and available
capacity is {interval['available_capacity_mcm_d']:.1f} mcm/d. The binding calculation is
`min({interval['normal_throughput_mcm_d']:.6f}, 13.2) − min({interval['normal_throughput_mcm_d']:.6f}, 7.7)
= {interval['marketed_equivalent_loss_mcm_d']:.1f} mcm/d`. The captured interval
spans {example['effect_hours']:.0f} hours, 05:00 UTC on 22 November to 05:00 UTC
on 23 November. That integrates to {interval['marketed_equivalent_loss_mcm_d'] * example['effect_hours'] / 24:.1f}
mcm in the conditional model and yields the {num(monthly[2][3], '.6f')} mcm/d November mean.
The meter, scope and volume basis of the notified Sleipner point remain
unconfirmed. Transit through the riser is excluded from this approval.

| Feed | Production workbook cell | Maintenance-free rate (mcm/d) |
| --- | --- | --- |
{references}

| November, 23 Nov capture | Announced unavailable (mcm/d) | Capacity exposure (mcm, elapsed hours) | Conditional known loss (mcm/d) |
| --- | ---: | ---: | ---: |
{monthly_table}

Announced capacity is an asset-specific restriction. The separate, conditional
known loss is a modeled reduction in feasible throughput. Monthly rates
average Oslo civil-day means, preserving the accepted model through DST.
Calendar-day equivalents sum the labelled daily rates for legacy accounting.
Elapsed-hour volumes weight days by actual elapsed hours divided by 24, which
can differ at DST. Neither amount is observed lost gas. Archives with an
unverified source day expose calendar equivalents and null elapsed-hour volumes.
Stage filters group like roles for inspection. No stage capacity sum is inferred.

## Vintage comparisons

| Production contribution | 23 Nov minus 18 Nov (monthly mcm/d loss) |
| --- | ---: |
{drivers}

The held-capture sensitivity substituted the 23 November workbook into the 18
November notice and capability inputs. This generated {regional[0]:.6f} mcm/d,
the same declared-scope loss on that capture. The remaining
{regional[1] - regional[0]:.6f} mcm/d covers changed notices, other capture
inputs and admissible scope. The sensitivity is a controlled calculation, with
no historical availability claim. Capacity is compared on each asset with the
same interval rules and the notice ledger retains before/after revision, dates,
range and status. Ledger absence alone supplies no proof of cancellation.

For the two operational reviews the opening MTD means were
{bridge_a['actual_mtd_mcm_d']:.6f} and {bridge_b['actual_mtd_mcm_d']:.6f} mcm/d.
The separate unknown-outage envelope fell from
{bridge_a['future_capacity_envelope_mcm_d']:.6f} mcm/d over
{bridge_a['remaining_days']} days to {bridge_b['future_capacity_envelope_mcm_d']:.6f}
mcm/d over {bridge_b['remaining_days']} days. The existing 50% provisional loss
share produced full-month adjustments of {bridge_a['future_change_mcm_d']:+.6f}
and {bridge_b['future_change_mcm_d']:+.6f} mcm/d. There are no predicted dates
or asset assignments for the allowance. It is excluded from the known-loss
revision. Conditional MTD-continuation outlooks were
{bridge_a['conditional_outlook_mcm_d']:.6f} and {bridge_b['conditional_outlook_mcm_d']:.6f}
mcm/d. Neither represents a nationally validated maintenance-free forecast.

For November 2025, `{capacity_sid}` is the retained Gassco aggregate.
With source sign reversed to positive unavailable capacity, the full-month means
are {archived[0]:.6f} and {archived[1]:.6f} mcm/d at archived cut-offs
`{history_start['forecast_origin']}` and `{history_end['forecast_origin']}`.
The remaining {dev['remaining_days']}-day signed revision is {realised:+.6f}
mcm/d. Retrieval came later, from the stored vintages. Month-end + seven days
is the outcome convention, with its finality subject to historical coverage.
This aggregate comparison supplies no causal asset or event attribution.
The exact 31 October–24 November 2026 pair was not retained as a matched replay
in the inspected evidence. The November captures above give the demonstrated pair.

## Forecasting feasibility and proposed evaluation

The existing estimator was reproduced for the {dev['origin'][:10]} development
origin. The same-month sample mean over the exact 13 remaining days used
{net['sample_count']} Novembers from 2021–25 whose outcomes were stored before
that origin. It returned {net['central_remaining_mcm_d']:.6f} mcm/d for signed
aggregate revisions and {unplanned['central_remaining_mcm_d']:.6f} mcm/d for
classified new-unplanned exposure. These quantities have different targets.
The latter uses the daily maximum new event-family asset exposure after
same-asset overlap with origin-known notices. Where no exact sample qualifies,
the existing fallback retains zero days and pools one longest eligible daily
window per same-season month, requiring at least three months. It never uses
net revisions as new unplanned exposure. Reproduction tests a mechanism.

- **Information set.** Start with the preserved September–November 2021–25
  aggregate vintages and the matched 9-, 12- and 13-day studies. Confirm which
  daily origins and outcome pairs are complete at the same scope. The archival
  metadata proof covers selected event families, with limited history and
  uncertain reporting regimes. Record missing origins and publication/storage
  delays. Keep protected 2026 outcomes out of fitting, selection and scoring.
  A future untouched out-of-time test requires agreement before fitting.
- **Target and baselines.** Forecast final positive daily Gassco fields-and-plants
  unavailability on its provider scope, starting from the archived announced
  schedule (A). Compare the past-only seasonal mean of complete final rates (B).
  Reproduce the operational estimator (C). For comparison on the aggregate
  target, test the existing signed net-revision estimator as A plus signed
  revision. Keep the operational new-unplanned envelope on its own classified
  target unless an equivalent aggregation is evidenced. Use the same source
  calendar and scope within each score.
- **Candidates.** Start with signed historical revisions by season and lead,
  with shrinkage toward a pooled seasonal mean where supported. Include positive
  and negative changes and check implied final capacity stays physically valid.
  Try asset-specific or partially pooled revisions only with complete comparable
  asset vintages. Report planned additions, unplanned additions and notice changes
  independently where the evidence supports them.
- **Rolling origins.** Require inputs to be available at each origin and
  training outcomes to precede it. Use blocked rolling folds and compare
  approaches on common dates per horizon (1–7, 8–30, 31–90, 91–365 days).
  Initially test feasibility of the shorter horizons. Existing late-month
  autumn samples alone cannot validate 31–365 days. Score daily MAE,
  monthly cumulative volume absolute error, signed bias and heavy-outage
  episodes defined from the training sample. Cluster or block inference by
  season/year and report coverage and performance by horizon. Agree a
  minimum coverage and material improvement threshold before testing.
  Retain the incumbent if improvement is unstable or worsens heavy-outage bias.
- **Physical follow-on.** Compare incremental effects on observed production
  forecast error with identical origin, announced capacity, non-maintenance
  throughput assumptions, actuals, field mix and accounting boundary. Match
  final comparable production observations and estimate skill gains over
  unadjusted and accepted physical baselines. The physical loss stays a
  counterfactual, so report errors on production outcomes and scenario
  sensitivities instead of treating modeled losses as observations.

## Verification and next decision

- The offline runner checks 60 date-level loss rates and both saved monthly
  waterfall outcomes, including the known timing and future allowance. The
  interval and table checks cover overlap, unquantified effects, route
  separation, daily-to-month reconciliation and the chart payload.
- The report, model JSON and [verification](verification.json) share the same
  calculation. Visual rendering is for analyst review. No forecast skill or
  calibration is established.
- Next step for approval is a bounded M2 archive-coverage check for matched
  daily origin/outcome vintages, starting with the shorter horizons. Decide
  coverage gates and a protected scoring period before M3.

[Provisional contract](../../../docs/maintenance-shadow-contract.md) ·
[Roadmap](../../../docs/maintenance-model/ROADMAP.md) ·
[Analyst report](report.html)
"""


def render(folder, evidence):
    regional, changed, monthly, archived, realised = metrics(evidence)
    last = evidence["runs"][1]
    w = last["operational_review"]
    details = "".join("<tr><th scope='row'>" + escape(asset) + "</th>"
                      + "".join(f"<td>{num(value)}</td>" for value in (cap, vol, loss)) + "</tr>"
                      for asset, cap, vol, loss in monthly)
    drivers = ", ".join(f"{r['asset']} {r['full_vintage_change_mcm_d']:+.3g}" for r in changed)
    payload = json.dumps(figures(evidence), ensure_ascii=False, allow_nan=False).replace("</", "<\\/")
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Norway maintenance model</title>
<style>
body{{margin:0;background:#F1F4F6;color:#0A1728;font:16px/1.45 Arial,sans-serif}}
main{{max-width:980px;margin:auto;background:white;padding:24px clamp(14px,4vw,40px)}}
h1{{font-size:clamp(25px,4vw,34px);margin:0 0 8px}} h2{{font-size:21px;margin:0 0 6px}}
p{{margin:4px 0 12px}} section{{padding:20px 0;border-top:1px solid #CDD4DB}}
table{{width:100%;border-collapse:collapse;text-align:right;font-size:15px}}
th,td{{padding:8px;border-bottom:1px solid #CDD4DB}} th:first-child{{text-align:left}}
.scroll{{overflow:auto}} .plot{{min-height:285px}} a{{color:#174b80}} footer{{padding:10px 0}}
</style></head><body><main>
<h1>Norway maintenance model</h1>
<p>Estimated known production loss for November rose from <strong>{num(regional[0])} to {num(regional[1])} mcm/d</strong>
between the 18 and 23 November 2026 captures. The standalone calculation reproduced both approved views.</p>
<section><h2>When a capacity restriction binds</h2>
<p>At Dvalin, expected throughput below technical capacity leaves headroom. The model tests the lowest available capacity at each interval before averaging by day.</p>
<div id="binding-chart" class="plot" role="figure" aria-label="Daily unavailable capacity and estimated Dvalin production loss"></div>
<div class="scroll"><table><caption>November 2026 as of 23 November, monthly measures</caption>
<thead><tr><th scope="col">Asset</th><th scope="col">Unavailable<br>mcm/d</th><th scope="col">Capacity exposure<br>mcm</th><th scope="col">Known production loss<br>mcm/d</th></tr></thead>
<tbody>{details}</tbody></table></div>
<p>St Fergus restricts a delivery route. Its production effect is unresolved.</p></section>
<section><h2>What changed across November captures</h2>
<p>Overlap-adjusted contributions changed by {escape(drivers)} mcm/d. The 23 November workbook alone left the earlier loss unchanged.
Sleipner uses the approved D7A local-feed assumption. The marketed volume basis and wider network effects are unresolved.</p>
<div id="loss-chart" class="plot" role="figure" aria-label="Daily conditional production loss in the two November 2026 vintages"></div></section>
<section><h2>What the history can test</h2>
<p>For November 2025, archived Gassco unavailable capacity averaged {num(archived[0])} then {num(archived[1])} mcm/d.
The signed revision over the remaining 13 days was {num(realised, '+.3g')} mcm/d. The aggregate archive provides no asset attribution in this comparison.</p>
<div id="archive-chart" class="plot" role="figure" aria-label="Daily November 2025 provider aggregate origin and outcome vintages"></div>
<p>The existing estimator used {num(w['future_capacity_envelope_mcm_d'])} mcm/d of additional unplanned exposure for the
final {w['remaining_days']} November 2026 days. The working {num(w['loss_share_pct'])}% conversion is a period-average
production allowance with no dated events. Next, establish matched daily origins and outcomes before testing forecasting gains.
The 2026 replay is excluded from development scoring.</p></section>
<noscript><p>The interactive charts require JavaScript. The numerical summary and evidence files are available below.</p></noscript>
<footer><a href="review.md">Technical review</a> · <a href="model.json">Model data</a> · <a href="verification.json">Verification</a></footer>
</main>
<script id="chart-data" type="application/json">{payload}</script>
<script>{get_plotlyjs()}</script>
<script>
const figures = JSON.parse(document.getElementById("chart-data").textContent);
for (const [id, figure] of Object.entries(figures)) {{
  Plotly.newPlot(id, figure.data, figure.layout, {{responsive:true,displaylogo:false}});
}}
</script></body></html>
"""
    (folder / "review.md").write_text(review(evidence), encoding="utf-8")
    (folder / "report.html").write_text(page, encoding="utf-8")
