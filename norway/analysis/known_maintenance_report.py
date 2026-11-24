"""Render the known-maintenance technical review and offline interactive report."""

import argparse
from html import escape
import json
from pathlib import Path
from statistics import mean

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

from norway.analysis.known_maintenance_validation import METHODS, SCOPES

LABELS = {"observed": "Observed", "no_loss": "No deduction", "capped_capacity": "Capped capacity",
          "physical": "Binding and overlap"}
COLORS = {"observed": "#0A1728", "no_loss": "#7A8795", "capped_capacity": "#50729F", "physical": "#AC0B3D"}
DASHES = {"observed": "solid", "no_loss": "dot", "capped_capacity": "dash", "physical": "solid"}


def number(value):
    return f"{value:.3g}"


def primary_rows(evidence):
    return [r for r in evidence["rows"] if r["estimates_mcm_d"] is not None and not r["scope_flags"]]


def event_cases(evidence, *, exclude_last_month=False):
    material = [r for r in primary_rows(evidence) if r["stratum"] == "material"
                and (not exclude_last_month or r["month"] < "2025-12")]

    def gain(row):
        error = row["errors_mcm_d"]
        return min(abs(error["capped_capacity"]), abs(error["no_loss"])) - abs(error["physical"])

    return max(material, key=gain), min(material, key=gain)


def plant_case(evidence):
    candidates = [r["worked_plant"] for r in primary_rows(evidence) if r["worked_plant"]]
    return max(candidates, key=lambda case: (case["upstream_loss"] > 1e-9, case["incremental_plant_loss"]))


def coverage_share(evidence, key):
    covered = [r for r in evidence["coverage"] if r[key] is not None and r["national_mcm"] is not None]
    return 100 * sum(r[key] for r in covered) / sum(r["national_mcm"] for r in covered)


def charts(evidence):
    primary = evidence["metrics"]["primary"]
    score = go.Figure()
    for method in METHODS:
        score.add_bar(name=LABELS[method], marker_color=COLORS[method],
                      x=list(SCOPES), y=[primary[s]["methods"][method]["mae_mcm_d"] if primary[s] else None
                                         for s in SCOPES],
                      hovertemplate="%{x}<br>%{y:.4~g} mcm/d<extra>%{fullData.name}</extra>")
    score.update_layout(barmode="group", height=275, yaxis_title="Monthly MAE (mcm/d)")

    timeline = go.Figure()
    scopes = ("Nyhamna feeds", "Oseberg", "Troll", "Visund")
    trace_names = ("observed", *METHODS)
    for scope in scopes:
        rows = [r for r in evidence["rows"] if r["scope"] == scope]
        for key in trace_names:
            values = [r["observed_mcm_d"] if key == "observed"
                      else r["estimates_mcm_d"][key] if r["estimates_mcm_d"] is not None and not r["scope_flags"]
                      else None for r in rows]
            error_volumes = [r["errors_mcm"][key] if value is not None and key != "observed" else None
                             for r, value in zip(rows, values)]
            hover = "%{y:.4~g} mcm/d"
            if key != "observed":
                hover += "<br>Volume error %{customdata:+.4~g} mcm"
            timeline.add_scatter(x=[r["month"] + "-01" for r in rows], y=values, customdata=error_volumes,
                                 name=LABELS[key], visible=scope == scopes[0], mode="lines+markers",
                                 marker=dict(size=5), line=dict(color=COLORS[key], dash=DASHES[key], width=2),
                                 hovertemplate=hover + "<extra>%{fullData.name}</extra>")
    timeline.update_layout(
        height=345, yaxis_title="Monthly production (mcm/d)",
        xaxis=dict(type="date", tickformat="%b %y", hoverformat="%b %Y"),
        updatemenus=[dict(type="dropdown", x=1, xanchor="right", y=1.24,
                          buttons=[dict(label=scope, method="update",
                                        args=[{"visible": [s == scope for s in scopes for _ in trace_names]},
                                              {"yaxis.autorange": True}]) for scope in scopes])],
    )

    events = go.Figure()
    good, poor = event_cases(evidence)
    overlap_month = plant_case(evidence)["date"][:7]
    overlap = next(r for r in primary_rows(evidence) if r["month"] == overlap_month and r["scope"] == "Nyhamna feeds")
    cases = (good, poor, overlap)
    for index, row in enumerate(cases):
        daily = row["daily_model"]
        for key, label, color in (
            ("capped_capacity_loss", "Capped capacity deduction", COLORS["capped_capacity"]),
            ("physical_loss", "Binding and overlap deduction", COLORS["physical"]),
            ("incremental_plant_loss", "Included incremental plant loss", "#694C92"),
        ):
            events.add_scatter(x=[d["date"] for d in daily], y=[d[key] for d in daily],
                               name=label, visible=index == 0, mode="lines", line=dict(color=color, width=2),
                               text=[", ".join(d["notice_ids"]) for d in daily],
                               hovertemplate="%{y:.4~g} mcm/d<br>%{text}<extra>%{fullData.name}</extra>")
    events.update_layout(
        height=290, yaxis_title="Modelled daily deduction (mcm/d)",
        xaxis=dict(type="date", tickformat="%d %b"),
        updatemenus=[dict(type="dropdown", x=1, xanchor="right", y=1.26,
                          buttons=[dict(label=f"{row['scope']} · {row['month']}", method="update",
                                        args=[{"visible": [i // 3 == index for i in range(3 * len(cases))]},
                                              {"xaxis.autorange": True, "yaxis.autorange": True}])
                                   for index, row in enumerate(cases)])],
    )
    figures = {"monthly-mae": score, "monthly-production": timeline, "event-loss": events}
    for fig in figures.values():
        fig.update_layout(template="plotly_white", margin=dict(t=62, l=65, r=16, b=42),
                          font=dict(family="Arial", color="#0A1728", size=13), hovermode="x unified",
                          legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0),
                          yaxis=dict(rangemode="tozero"))
    return {key: json.loads(fig.to_json()) for key, fig in figures.items()}


def case_sentence(row):
    estimates = row["estimates_mcm_d"]
    return (f"{row['scope']} in {row['month']} averaged {number(row['observed_mcm_d'])} mcm/d. "
            f"The no-deduction, capped-capacity and physical estimates were "
            f"{number(estimates['no_loss'])}, {number(estimates['capped_capacity'])} and "
            f"{number(estimates['physical'])} mcm/d, respectively.")


def scores_table(evidence):
    lines = []
    for cohort, by_scope in evidence["metrics"].items():
        for scope, score in by_scope.items():
            if score is None:
                lines.append(f"| {cohort} | {scope} | 0 | — | — | — | — |")
                continue
            for method, metrics in score["methods"].items():
                lines.append(f"| {cohort} | {scope} | {score['months']} | {LABELS[method]} | "
                             f"{metrics['mae_mcm_d']:.4f} | {metrics['bias_mcm_d']:+.4f} | "
                             f"{metrics['mean_abs_monthly_error_mcm']:.2f} / {metrics['net_volume_error_mcm']:+.2f} |")
    return "\n".join(lines)


def review(evidence, findings, verification):
    rows = primary_rows(evidence)
    good, poor = event_cases(evidence)
    plant = plant_case(evidence)
    observed_share = coverage_share(evidence, "observed_scopes_mcm")
    scored_share = coverage_share(evidence, "primary_scopes_mcm")
    flags = sum(bool(r["scope_flags"]) for r in evidence["rows"])
    excluded = sum(r["estimates_mcm_d"] is None for r in evidence["rows"])
    cap_count = sum(bool(r["bounded_nodes"]) for r in rows)
    _, earlier_poor = event_cases(evidence, exclude_last_month=True)
    spared = next(r["worked_nonbinding"] for r in rows if r["stratum"] == "nonbinding")
    spared_node = next(iter(spared["unavailable"]))
    restored = evidence["queries"]["retained archive dismissals"]["series_count"]
    source_rows = "\n".join(f"- {row['field']} — `{row['sid']}`" for row in evidence["production_sources"])
    origin_rows = "\n".join(f"- {month}, storage as of `{origin}Z` — "
                            f"{evidence['queries'][f'origin notices/{month}']['series_count']} notice series. "
                            "Exact Troll, Visund and Ormen Lange production queries each returned zero records."
                            for month, origin in evidence["origin_probes_utc"].items())
    recovery = [r for r in rows if r["possible_recovery"]]
    recovery_lines = "\n".join(f"- {r['scope']} {r['month']} had residual "
                               f"{r['errors_mcm_d']['physical']:+.2f} mcm/d with little modeled restriction."
                               for r in recovery) or "No low-maintenance month immediately followed an eligible material month."
    case_provenance = []
    for row in (good, poor):
        ids = {ident for day in row["daily_model"] for ident in day["notice_ids"]}
        notices = [n for n in evidence["notices"][row["month"]]["events"] if n["event_id"] in ids]
        items = ", ".join(f"{n['asset']} {n['event_id']} r{n['revision']} ({n['classification']})"
                          for n in notices)
        case_provenance.append(f"- {case_sentence(row)} Operative notices were {items or 'unavailable'}. "
                               f"Physical deduction {row['loss_mcm_d']['physical_loss']:.3f} mcm/d. "
                               f"Observed minus expected production {row['observed_mcm_d']-row['reference_mcm_d']:+.3f} mcm/d.")
    files = "\n".join(f"- `{path}` — SHA-256 `{metadata['sha256']}`" for path, metadata in evidence["inputs"].items())
    return f"""# Known maintenance and Norwegian production

## Finding

{findings['summary']}

{findings['detail']}

This is a retrospective validation from January 2024 through December 2025 using
revised notices and monthly saleable-gas observations. The 2026 holdout was
excluded from reference construction, outcome scoring and model selection.
The comparison tests the accepted physical rule with its historical capability
fallback. It does not reproduce workbook forecasts or establish forecast skill
at a historical origin. No statistical allowance for unannounced maintenance
enters any estimate.

## Comparable evidence and scope

The monthly observations are SODIR/NPD saleable natural gas in bcm, retrieved
through the retained Shooju Python adapter on `{evidence['production_retrieved_at']}`.
Per-field rate equals bcm × 1,000 divided by the number of calendar days.
All component observations are required for a group. Reported zero is valid,
negative and missing observations are excluded. No daily field production is inferred.

{source_rows}

- **Nyhamna feeds** sums Ormen Lange, Dvalin and Aasta Hansteen marketed gas.
  It tests the three-feed production envelope with volume factor 1 and no
  omitted feed. Actual plant inlet, plant bypass and conversion are unmeasured.
- **Troll and Visund** use separately named marketed fields as conditional
  entry proxies. Kollsnes also receives other fields. Months with an active or
  unresolved Kollsnes notice are reported separately because the plant's loss
  allocation cannot be established.
- **Oseberg** is the incumbent Oseberg, Oseberg Sør, Oseberg Øst and Tune group.
  No further host/satellite loss is added. The group has a conditional volume
  correspondence and differs from the workbook's Oseberg licence deduction.
- The four disjoint scopes represent **{observed_share:.2f}%** of national
  reported saleable volume over the cohort. Primary scoreable scopes represent
  **{scored_share:.2f}%**, measured with observed volumes and the same national
  denominator. The rest is unassessed, including Kårstø/Åsgard, additional
  Kollsnes feeds and other fields. The national series is
  `{evidence['national_sid']}`. It is a coverage denominator.
- Daily Gassco Tracking measures pipeline deliveries, with no demonstrated
  conversion to total Norwegian saleable gas or matched coverage for these scopes.
  The accepted Tracking-aligned SID is
  `teams\\natural_gas\\EU_dashboard\\norwegian_imports_actual`. The retained Gassco
  flow catalogue and two targeted Nyhamna/Kollsnes catalogue reads found no
  verified individual plant-throughput series for this evaluation. Export
  rerouting, including the St Fergus example in M1, remains separate.
  [Production and delivery boundaries](../../../docs/norway-production-actuals.md)
- The accepted Norway workflow prefers a verified maintenance-free workbook
  reference where available and retains workbook-specific deductions and
  regression terms. Troll's empirical regression and the Oseberg licence input
  do not substitute for the scoped historical physical rule. No matched 2024–25
  workbook origin was established. [Workbook reconciliation](../../../docs/maintenance-network-reconciliation.md)

## Test design

1. Gassco notice series come from the `gassco\\past_events` archive at
   `2025-12-31T23:59:59Z` storage time. The original Visund, Ormen Lange,
   Nyhamna, Oseberg and Troll captures filtered out dismissed notices.
   A targeted supplemental query restored {restored} dismissed capacity series before
   latest-revision selection. Other supplemental reads cover Dvalin, Aasta
   Hansteen and Kollsnes for both years. Each exact query, SID, retrieval time
   and source association is in the dataset. Publication time is carried on
   each operative revision. Individual upload times are unavailable. December
   2025 may still be revised after the archive cut-off. A sensitivity omits it.
2. The accepted ingestion checks capacity triplets, units, alignment,
   publication and cancellations. A signed release changes availability only
   when every hour matches a unique parent with an independently notified
   ceiling. Unresolved states exclude the affected scope-month. Multiple
   valid restrictions on a node merge at minimum absolute availability.
3. Hold the maintenance-free throughput reference fixed across methods, using
   the complete 12 preceding calendar months' P90 for each field or group.
   This use of revised history limits the claim to retrospective skill.
   Use the incumbent maximum applicable notified ceiling C within a month
   on an active node and baseline throughput min(Q,C) when Q exceeds C.
   Inactive nodes retain Q since they lack a notified ceiling. The cap
   affected {cap_count} primary scope-months. A strict sensitivity drops those
   months. The incumbent Nyhamna branch excludes months where the bounded
   feeds still exceed the notified plant ceiling.
4. **No deduction** uses that common reference. **Capped capacity** deducts
   min(reference, C − A) at each field. For the network, cap plant restriction
   at total reference and deduct its excess over summed field deductions.
   This comparator preserves the serial boundary and does not double-count.
   **Binding and overlap** uses min(Q,C) − min(Q,A) at the field and the accepted
   Nyhamna engine to apply an incremental plant loss only to surviving feed.
5. Integrate the original intervals by fraction of each Oslo calendar day,
   accounting for 23- and 25-hour clock days. Average those days over the
   calendar month to compare to saleable gas. Monthly mcm uses monthly rate ×
   calendar days. Errors are estimate minus observation. Months and scopes are
   paired across methods. Do not treat hours or repeat months of an outage as
   independent evidence. This is a descriptive, unweighted scope-month comparison.

Of 96 intended scope-months, {len(rows)} are primary, {flags} have overlapping
Kollsnes activity and {excluded} have no scored estimate because of an
unresolved state or another exclusion. Those last two counts can overlap.
Monthly statuses and reasons are retained, and quantified zero from a
covered schedule is separate from an unavailable estimate.

## Historical performance and mechanisms

The operational question is whether the adjustment improves the common
production reference. Capped capacity tests whether modelling spare capacity
adds value beyond giving every comparable restriction a direct deduction.

{chr(10).join(case_provenance)}

The two examples are the largest gain and shortfall versus the better simple
baseline among eligible material months by monthly rate MAE. The full cohort and
all mechanisms remain inspectable in the dataset.

Excluding December 2025 retains the same ordering for Nyhamna. The largest
earlier shortfall reverses sign. {case_sentence(earlier_poor)}

{findings['sensitivity']}

{findings['controls']}

**Spare capacity at {spared_node} on {spared['date']}.**
Notice {", ".join(spared['notice_ids'])} removed {spared['unavailable'][spared_node]:.3f}
mcm/d of capacity. Remaining capacity of {spared['available'][spared_node]:.3f}
mcm/d exceeded the {spared['expected']:.3f} mcm/d reference, so the modeled
loss was zero in that interval. Monthly production cannot verify that hour.

**Nyhamna overlap on {plant['date']}.** The no-maintenance reference was
{plant['expected']:.3f} mcm/d. Upstream loss of {plant['upstream_loss']:.3f}
left {plant['surviving_feed']:.3f} mcm/d against plant availability of
{plant['plant_available']:.3f} mcm/d. The standalone plant envelope was
{plant['standalone_plant_loss']:.3f} mcm/d. The model included only
{plant['incremental_plant_loss']:.3f} mcm/d of incremental plant loss after
upstream, for a total of {plant['upstream_loss']+plant['incremental_plant_loss']:.3f}
mcm/d. The constraining notice IDs are {", ".join(plant['notice_ids'])}.
The interval demonstrates arithmetic rather than directly measured plant loss.
For comparison, the retained June 2023 three-field zero-production shutdown
validates the full-outage endpoint but cannot discriminate between capped
capacity and the physical envelope. [Prior pilot](../maintenance-impact_20261116/review.md)

Material months have binding restrictions and a capped deduction at least 5%
of expected throughput. Nonbinding months have restrictions with zero
calculated physical loss. Low maintenance means no restriction, or a binding
capped deduction of at most 1% of the reference. These are descriptive
thresholds. Months immediately after an eligible material month with low
maintenance indicate where recovery could be investigated.

{recovery_lines}

Residuals in recovery or maintenance months may reflect baseline throughput,
timing and scope, demand, operational compensation elsewhere or delayed return.
Monthly data and the absence of measured plant flow cannot separately identify
those effects. Concurrent production changes elsewhere also cannot be assigned
to export rerouting.

| Cohort | Scope | Months | Method | MAE (mcm/d) | Bias (mcm/d) | Mean absolute monthly / net volume error (mcm) |
| --- | --- | ---: | --- | ---: | ---: | ---: |
{scores_table(evidence)}

## Operational forecast diagnostic

{origin_rows}

Earlier historical studies also could not establish the requisite
point-in-time NPD records and workbook origins. A successful notice retrieval
alone does not establish all announcements visible then or matched initial
production, throughput assumptions and delivery horizons. Operational forecast
error and the split between schedule revision and physical error remain
unassessed. A matched archived workbook/reference would permit two evaluations
at each origin using identical non-maintenance assumptions. First compare the
three methods with the origin-known schedule. Then change only the schedule
to the outcome vintage and measure the resulting estimate change. Keep any
statistical outage allowance out of both comparisons.

## Next physical-model experiment

{findings['next']}

Keep the schedule and overlap calculation fixed, compare on common delivery
months and give explicit weight to low-restriction bias, material-event errors
and monthly volume error. Use time-respecting origins and separate event
blocks. Preserve the 2026 holdout and keep adoption subject to analyst approval.

## Reproduction and verification

Run from the repository root using the approved env1.0 interpreter.

```powershell
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.known_maintenance_validation --folder outputs/norway_review/known-maintenance-validation_20261124
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.known_maintenance_report --folder outputs/norway_review/known-maintenance-validation_20261124
```

The replay is offline. `known_maintenance_inputs` records the optional targeted
Shooju reads and does not modify the live forecast cache. Daily profiles in
`validation.json` are model-only, per-node capacity restrictions are not
summable across production stages, and excluded predictions remain null.
The file includes cohort reasons, observation and reference rates, notice
lineage, and code hashes.

{verification}

{files}

[Validation dataset](validation.json) · [Interactive report](report.html) ·
[Main Shooju capture](source-capture.json.gz) · [Dismissal capture](dismissals.json.gz)
"""


def html_report(evidence, findings, figures):
    good, poor = event_cases(evidence)
    plant = plant_case(evidence)
    outcome_note = (" The December schedule may have been revised after the archive cut-off."
                    if poor["month"] == "2025-12" else "")
    data = json.dumps(figures, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Norway known maintenance and production</title>
<style>
:root {{ color:#0A1728; background:#F1F4F6; font-family:Arial,sans-serif; }}
body {{ margin:0; }}
main {{ max-width:1050px; margin:auto; padding:28px clamp(16px,4vw,48px) 42px; background:#fff; }}
header {{ border-top:4px solid #AC0B3D; padding-top:10px; }}
h1 {{ font-size:clamp(26px,4vw,36px); margin:8px 0; line-height:1.15; }}
h2 {{ font-size:20px; margin:0 0 7px; }}
p {{ max-width:84ch; line-height:1.48; margin:7px 0 11px; }}
section {{ border-top:1px solid #CDD4DB; margin-top:16px; padding-top:16px; }}
a {{ color:#8D0933; }}
.chart {{ min-width:0; }}
small {{ color:#42546a; }}
</style><script src="plotly.min.js"></script></head>
<body><main>
<header><h1>Does known maintenance explain Norwegian production?</h1>
<p><strong>{escape(findings['summary'])}</strong></p>
<p>2024–25 retrospective comparison on monthly saleable gas. All three estimates use the same throughput reference. Both deductions use revised notices.</p></header>
<div id="monthly-mae" class="chart" aria-label="Production error by scope and calculation method"></div>
<p>{escape(findings['sensitivity'])}</p>

<section><h2>Observed monthly production and the three estimates</h2>
<p>Select a scope and hover over a month. Gaps in the estimates mark unresolved capacity states, missing references or unallocated Kollsnes restrictions.</p>
<div id="monthly-production" class="chart" aria-label="Monthly observed and estimated production by scope"></div></section>

<section><h2>When a restriction becomes a loss</h2>
<p>Capacity can be unavailable while the remaining capacity still covers expected throughput. For the Nyhamna overlap on {plant['date']}, {number(plant['expected'])} mcm/d of expected feed fell to {number(plant['surviving_feed'])} after upstream cuts. Plant availability of {number(plant['plant_available'])} mcm/d then added {number(plant['incremental_plant_loss'])} mcm/d of loss.</p>
<div id="event-loss" class="chart" aria-label="Modelled daily deductions and incremental processing loss"></div>
<p><strong>Best material-month improvement.</strong> {escape(case_sentence(good))}</p>
<p><strong>Largest material-month shortfall.</strong> {escape(case_sentence(poor) + outcome_note)}</p>
<p><small>The daily traces show modelled deductions. Production was observed monthly.</small></p></section>

<section><h2>Scope and next decision</h2>
<p>Primary scored scopes cover {coverage_share(evidence, 'primary_scopes_mcm'):.1f}% of Norway's reported saleable volume over the study. Separate processing throughput, compensation and rerouting remain unquantified. The historical notice snapshots lacked matched origin-known throughput, so operational forecast skill remains unassessed.</p>
<p>{escape(findings['controls'])}</p>
<p>{escape(findings['next'])}</p>
<p><a href="review.md">Technical review and monthly volume errors</a> · <a href="validation.json">Validation data</a></p></section>

<script type="application/json" id="chart-data">{data}</script>
<script>
for (const [id, figure] of Object.entries(JSON.parse(document.getElementById('chart-data').textContent))) {{
  Plotly.newPlot(id, figure.data, figure.layout, {{responsive: true, displaylogo: false,
    modeBarButtonsToRemove: ['toImage', 'select2d', 'lasso2d']}});
}}
</script></main></body></html>
"""


def findings_from(evidence):
    primary = evidence["metrics"]["primary"]
    nyhamna = primary["Nyhamna feeds"]["methods"]
    detail = (f"Nyhamna monthly MAE was {number(nyhamna['no_loss']['mae_mcm_d'])} mcm/d with no deduction, "
              f"{number(nyhamna['capped_capacity']['mae_mcm_d'])} with capped capacity and "
              f"{number(nyhamna['physical']['mae_mcm_d'])} with binding and overlap. "
              f"Mean absolute monthly volume error fell from {number(nyhamna['capped_capacity']['mean_abs_monthly_error_mcm'])} "
              f"to {number(nyhamna['physical']['mean_abs_monthly_error_mcm'])} mcm. "
              f"The physical estimates still overstate production by {number(nyhamna['physical']['bias_mcm_d'])} "
              "mcm/d on average. Capped capacity has lower MAE at Troll and marginally lower MAE at Visund.")
    strict = evidence["metrics"]["strict_no_reference_ceiling_cap"]["Nyhamna feeds"]
    sensitivity = ("Where the Nyhamna reference fit within the notified field ceilings, "
                   f"MAE was {strict['methods']['physical']['mae_mcm_d']:.2f} mcm/d with binding and overlap and "
                   f"{strict['methods']['capped_capacity']['mae_mcm_d']:.2f} with capped capacity.")
    controls = evidence["metrics"]["low_maintenance"]["Nyhamna feeds"]
    control_rows = [r for r in primary_rows(evidence) if r["scope"] == "Nyhamna feeds" and r["stratum"] == "low"]
    reference_excess = {
        node: mean(r["reference_details"][node]["normal_throughput_mcm_d"] - r["observed_fields_mcm_d"][node.upper()]
                   for r in control_rows)
        for node in SCOPES["Nyhamna feeds"]
    }
    driver = max(reference_excess, key=reference_excess.get)
    return {
        "summary": "Binding and overlap improved the Nyhamna estimates. At Oseberg, the two deduction methods were nearly tied.",
        "detail": detail,
        "sensitivity": sensitivity,
        "controls": (
            f"The model overestimated low-maintenance Nyhamna production by "
            f"{number(controls['methods']['physical']['bias_mcm_d'])} mcm/d. "
            f"{driver} had the largest pre-deduction reference excess at {number(reference_excess[driver])} mcm/d."
        ),
        "next": ("Test a more recent throughput reference for the three Nyhamna feeds. "
                 "Hold the notice schedule and loss calculation fixed. Compare a prior-six-month P90 with the "
                 "existing 12-month P90 on low-maintenance bias and material-outage volume error."),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, required=True)
    folder = parser.parse_args().folder
    evidence = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    receipt = folder / "verification.json"
    checks = (json.loads(receipt.read_text(encoding="utf-8"))["report_note"] if receipt.exists()
              else "Verification evidence is recorded separately when available.")
    findings = findings_from(evidence)
    (folder / "review.md").write_text(review(evidence, findings, checks), encoding="utf-8")
    (folder / "report.html").write_text(html_report(evidence, findings, charts(evidence)), encoding="utf-8")
    (folder / "plotly.min.js").write_text(get_plotlyjs(), encoding="utf-8")


if __name__ == "__main__":
    main()
