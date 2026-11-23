"""Render the v4 review and offline interactive report from results.json only."""
from __future__ import annotations

import json

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs
from plotly.subplots import make_subplots

from norway.analysis.maintenance_coverage_inputs import OUTPUT, read_json, save
from norway.analysis.maintenance_throughput_report import number, markdown_table, html_table

LABELS = {"persistence": "Persistence", "fixed80": "Fixed 80%", "max_6m": "6-month maximum",
          "p90_6m": "6-month P90", "max_12m": "12-month maximum", "p90_12m": "12-month P90"}
COLORS = ["#7C8794", "#CDB946", "#50729F", "#A255B3", "#7AA64E", "#AC0B3D"]
CLASS_COLORS = {"Physical estimate": "#50729F", "Conditional physical estimate": "#CDB946", "Not assessed": "#CDD4DB"}


def selected_rows(result, key):
    return [row for row in result[key] if row["method"] == "p90_12m"]


def reference_rows(result):
    rows = []
    for asset in dict.fromkeys(row["asset"] for row in result["operating_references"]):
        own = [row for row in result["operating_references"] if row["asset"] == asset]
        seasonal = next(row for row in result["seasonal_diagnostics"] if row["asset"] == asset)
        rows.append([asset, *[number(row["normal_throughput_mcm_d"]) for row in own], number(seasonal["normal_throughput_mcm_d"])])
    return rows


def metric_rows(result):
    return [[row["asset"], LABELS[row["method"]], number(row["MAE"]), number(row["RMSE"]), number(row["bias"])]
            for row in result["evaluation"]["metrics"]]


def figures(result):
    charts = {}
    coverage = result["coverage"]
    chart = go.Figure()
    for status, color in CLASS_COLORS.items():
        chart.add_bar(name=status, y=["Distinct assets / nodes", "Positive notices"],
                      x=[coverage["assets_by_classification"].get(status, 0), coverage["notices_by_classification"].get(status, 0)],
                      orientation="h", marker_color=color, textposition="inside", texttemplate="%{x}",
                      hovertemplate=status + ": %{x}<extra></extra>")
    chart.update_layout(barmode="stack", height=230, xaxis_title="Complete pinned starting inventory", yaxis_autorange="reversed")
    charts["coverage"] = chart

    chart = go.Figure()
    assets = list(dict.fromkeys(row["asset"] for row in result["operating_references"]))
    for method, color in zip(list(LABELS)[2:], COLORS[2:]):
        values = [next(row["normal_throughput_mcm_d"] for row in result["operating_references"] if row["asset"] == asset and row["candidate"] == method) for asset in assets]
        chart.add_bar(name=LABELS[method], x=assets, y=values, marker_color=color,
                      hovertemplate="%{x}: %{y:.3f} mcm/d<extra>%{fullData.name}</extra>")
    ceilings = {row["asset"]: row["technical_capacity_mcm_d"] for row in result["monthly_effects"] if row["monthly_loss_mcm_d"] is not None}
    ceilings["Oseberg"] = next(row["technical_capacity_mcm_d"] for row in result["daily_effects"] if row["asset"] == "Oseberg")
    chart.add_scatter(name="Current notice ceiling", x=assets, y=[ceilings.get(asset) for asset in assets], mode="markers",
                      marker={"symbol": "diamond", "size": 10, "color": "#0A1728"})
    chart.update_layout(barmode="group", height=370, yaxis_title="Achieved operating reference, mcm/d", xaxis_title="Oseberg references unavailable; Aasta is a conditional plant feed")
    charts["operating-windows"] = chart

    chart = make_subplots(rows=3, cols=1, shared_xaxes=True, subplot_titles=["Visund · conditional", "Ormen Lange · conditional", "Dvalin · field research estimate"], vertical_spacing=.10)
    for index, asset in enumerate(("Visund", "Ormen Lange", "Dvalin"), 1):
        own = [row for row in result["daily_effects"] if row["asset"] == asset and row["method"] == "p90_12m"]
        embedded = [row for row in result["workbook_accounting"]["daily"] if row["asset"] == asset]
        for name, values, color, dash in (
            ("Announced merged unavailable capacity", [row["unavailable_capacity_mcm_d"] for row in own], "#7C8794", "dot"),
            ("Estimated physical loss", [row["physical_loss_mcm_d"] for row in own], "#AC0B3D", "solid"),
            ("Embedded maintenance deduction profile", [row["embedded_maintenance_deduction_mcm_d"] for row in embedded], "#50729F", "dash"),
        ):
            chart.add_scatter(x=[row["date"] for row in own], y=values, name=name, legendgroup=name,
                              showlegend=index == 1, line={"color": color, "dash": dash}, mode="lines", row=index, col=1)
        chart.update_yaxes(title_text="mcm/d", rangemode="tozero", row=index, col=1)
    chart.update_layout(height=670)
    charts["daily-loss"] = chart

    chart = go.Figure()
    for alpha in sorted({row["alpha"] for row in result["network"]["inherited_scope_sensitivity"]}):
        own = [row for row in result["network"]["inherited_scope_sensitivity"] if row["alpha"] == alpha]
        chart.add_scatter(name=f"Plant basis factor {alpha:g}", x=[row["other_feed_mcm_d"] for row in own],
                          y=[row.get("incremental_plant_loss_mcm_d") for row in own], mode="lines+markers", connectgaps=False)
    chart.update_layout(height=340, xaxis_title="Assumed omitted feed, marketed-equivalent mcm/d",
                        yaxis_title="Additional plant loss, monthly mcm/d")
    charts["nyhamna-sensitivity"] = chart

    chart = make_subplots(rows=1, cols=2, subplot_titles=["Visund: two common pairs", "Oseberg group: four common pairs"])
    for method, color in zip(LABELS, COLORS):
        for index, asset in enumerate(("Visund", "Oseberg"), 1):
            metric = next(row for row in result["evaluation"]["metrics"] if row["asset"] == asset and row["method"] == method)
            chart.add_bar(name=LABELS[method], x=["MAE", "RMSE"], y=[metric["MAE"], metric["RMSE"]], marker_color=color,
                          legendgroup=method, showlegend=index == 1, row=1, col=index)
    chart.update_yaxes(title_text="Monthly-average error, mcm/d", rangemode="tozero")
    chart.update_layout(height=390, barmode="group")
    charts["historical-errors"] = chart
    for chart in charts.values():
        chart.update_layout(template="plotly_white", font={"family": "Arial, sans-serif", "size": 13, "color": "#0A1728"},
                            margin={"l": 62, "r": 24, "t": 80, "b": 70},
                            legend={"orientation": "h", "y": 1.1, "yanchor": "bottom", "x": 0}, paper_bgcolor="white")
    return {name: json.loads(chart.to_json()) for name, chart in charts.items()}


def markdown_review(result):
    coverage = result["coverage"]
    assets = [[row["asset"], row["classification"], row["notice_count"], number(row.get("merged_unavailable_capacity_monthly_mcm_d")), ", ".join(row["connected_fields"]), row["reason"], "; ".join(row["dependencies"])] for row in result["assets"]]
    notices = [row for row in result["notice_ledger"] if row["method"] in ("unassessed", "p90_12m")]
    notice_rows = [[row["event_id"], row["asset"], row["start_utc"], row["end_exclusive_utc"], str(row["revision"]), row["published_at"],
                    number(row["source_unavailable_capacity_full_month_mcm_d"]), number(row["standalone_notice_physical_loss_mcm_d"]),
                    number(row.get("joint_asset_attribution_mcm_d")), number(row.get("joint_network_contribution_mcm_d")), row["workbook_source_cell"]] for row in notices]
    physical_rows = [[row["asset"], number(row["normal_throughput_mcm_d"]), number(row["technical_capacity_mcm_d"]),
                      number(row["monthly_loss_mcm_d"]), number(row["K_elapsed_mcm_d"]), number(row["K_remaining_mcm_d"]), number(row["delta_known_mcm_d"])] for row in selected_rows(result, "monthly_effects")]
    book_rows = [[row["asset"], row["workbook_source_cell"], row["workbook_deduction_cell"], row["workbook_net_cell"],
                 number(row["workbook_gross_mcm_d"]), number(row["embedded_deduction_mcm_d"]), number(row["physical_loss_mcm_d"]),
                 number(row["deduction_only_workbook_minus_physical_mcm_d"]), number(row["workbook_profile_delta_known_mcm_d"]),
                 number(row["delta_change_relative_to_embedded_profile_mcm_d"])] for row in result["workbook_accounting"]["monthly"] if row["method"] == "p90_12m"]
    eligibility = result["evaluation"]["candidate_eligibility"]
    eligible_rows = [[asset, LABELS[method], sum(row["eligible"] for row in eligibility if row["asset"] == asset and row["candidate"] == method)] for asset in ("Visund", "Oseberg") for method in list(LABELS)[2:]]
    failures = [[row["asset"], row["target"], LABELS[row["candidate"]], number(row["normal_mcm_d"]), number(row["ceiling_mcm_d"]), row["reason"]] for row in eligibility if not row["eligible"]]
    targets = [[asset, ", ".join(row["target"] for row in result["evaluation"]["comparisons"] if row["asset"] == asset and row["method"] == "p90_12m")] for asset in ("Visund", "Oseberg")]
    sources = [f"- [{row['name']}]({row['url']}): {row['evidence']}" for row in result["primary_sources"]]
    reference_details = []
    for row in result["operating_references"]:
        if row["candidate"] != "p90_12m":
            continue
        reference_details.append([row["asset"], row["last_observation_month"], ", ".join(row.get("maximum_reference_months", [])),
                                  number(row.get("last_six_to_first_six_median_ratio")), row["status"]])
    influence = []
    for asset in ("Visund", "Oseberg"):
        for method in LABELS:
            values = [row["MAE"] for row in result["evaluation"]["leave_one_pair_out"] if row["asset"] == asset and row["method"] == method]
            influence.append([asset, LABELS[method], number(min(values)), number(max(values))])
    network = result["network"]["monthly"][-1]
    parts = [
        "# Norwegian maintenance v4: physical coverage and annual operating references", "",
        "Research only · pinned November 2026 snapshot · 17 November 2026. No operational method or scope is adopted.", "",
        "## Finding and decision", "",
        f"The complete starting inventory contains {coverage['starting_assets']} distinct maintenance nodes: one physical research estimate (Dvalin), three conditional estimates (Visund, Ormen Lange and Nyhamna), and eighteen not assessed. Of {coverage['positive_notices']} positive notices on ten nodes, one is physically estimated, six conditionally estimated and seventeen unassessed. Twelve workbook-only nodes have no positive notice; they remain explicitly unassessed rather than being credited with physical zero loss.", "",
        "Use a **12-month P90 operating-capability reference as the provisional simple default for further review**, alongside 6-month P90 and annual maximum diagnostics. This is a physical capability scenario, not a forecast of unconstrained monthly output. It reduces dependence on a maintenance-heavy half-year and on a single maximum. It can overstate a declining field or expected summer offtake; material regime changes require review or an explicit exception. No default is adopted and the choice is not based on a small historical MAE advantage.", "",
        "Current Oseberg calculations are blocked: the pinned OSEBERG May 2026 observation is −0.007109 bcm. It lies in every required current window. Retained quality rules reject that component before aggregation; no skipping, filling, summing it away or seasonal substitution is allowed. The group scope remains conditional for historical research. Åsgard, Kristin, Njord and the exit/processing constraints need compatible node flow/basis evidence. Continue the unaffected fields; do not fabricate a national estimate.", "",
        "## Mechanism, units and accounting boundary", "",
        "All rates below are mcm/d at standard volume unless stated otherwise. NPD marketed monthly gas in bcm becomes mcm/d by multiplying by 1000 and dividing by that observation month's calendar days. Scope compatibility is an explicit evidence decision, not inferred from matching units or names.", "",
        "```text\nP_without = min(normal reference Q, technical ceiling C)\nP_with    = min(Q, available capacity A)\nloss      = max(0, P_without - P_with)\n```", "",
        "Each interval uses the minimum contemporaneous absolute availability across notices at the same node. It is split at notice boundaries and Europe/Oslo midnight. Interval hours / local-day hours gives a daily-average weight, including 23/25-hour DST days. The monthly denominator is the full calendar month (30 in November), never active notice days. Unannounced gaps outside a captured notice are unrestricted schedule intervals, not imputed production. Incomplete schedules, invalid A/C, incompatible units/scope or missing operating windows fail or stay null.", "",
        "Standalone notice effects are **not additive**. Merged node loss is allocated among notices setting its minimum availability (ties shared equally). Nyhamna first removes upstream field loss; only extra plant loss from surviving feed enters its connected-subset joint result. This is a transparent attribution convention, not a causal allocation to individual fields. Field standalone results and the network envelope are never added. No national additive total is produced.", "",
        "## Complete node coverage", "",
        markdown_table(["Node", "November classification", "Positive notices", "Merged mean U (mcm/d)", "Production scope", "Reason", "Dependencies"], assets), "",
        "Aasta Hansteen has no positive field restriction; its operating reference is used only as a conditional Nyhamna feed, without inventing a technical field ceiling. GULLFAKS is retained as the workbook node alias and maps to GULLFAKS SØR in the captured workbook path. Physical estimate means sufficiently supported for this research use, not certified metered node equivalence or operational readiness.", "",
        "## Operating references and regime sensitivity", "",
        "The predefined candidates are maximum/P90 of exactly 6 or 12 complete preceding monthly observations. P90 is linear order-statistic interpolation at rank 0.9×(n−1): for six observations the top two are averaged; for twelve it is 90% of the second-highest plus 10% of the third-highest. No fitted seasonal/decline coefficient, field-specific window or capacity conversion is introduced.", "",
        markdown_table(["Asset/feed", "6m max", "6m P90", "12m max", "12m P90", "Prior November median"], reference_rows(result)), "",
        "The common current captured production tail ends **August 2026**, so rolling references use windows ending August, nominal origin September, and are applied only descriptively to November. September/October are not filled. Annual windows span September 2025–August 2026; six-month windows March–August 2026. These stale capability references cannot establish the actual November unconstrained rate. Seasonal diagnostics use the same calendar month from up to three preceding years (at least two), not a target outcome or alternative rescue for failed rolling windows.", "",
        markdown_table(["Asset/feed", "Last observation", "Annual maximum month(s)", "Recent-six / earlier-six median", "Reference status"], reference_details), "",
        "Annual P90 lifts Dvalin's capability and loss above the six-month reference, while its prior-November diagnostic is still higher, consistent with a possible declining regime. Aasta's prior-November level also exceeds recent capability; Ormen's compression/depletion history makes older maxima conditional. Oseberg's gas-offtake regime changed with gas wells from 2023; do not pool older seasonal years as if the regime were fixed. These diagnostics reveal ambiguity rather than resolving monthly seasonality. Monthly observations may themselves include maintenance, and achieved maxima are only lower-bound evidence of what was demonstrated, not verified unconstrained capacity.", "",
        "Both Visund and Ormen prior achieved references exceed current notice C for every candidate. The descriptive scenario explicitly uses min(Q,C), retains raw Q, and flags the breach; this is not source repair. Historical scoring continues to exclude Q>C under the established gates. Consequently November Visund/Ormen losses are insensitive to these four windows because the current ceiling controls the counterfactual.", "",
        "## Dated snapshot and notice reconciliation", "",
        "Snapshot cutoff: `" + result["snapshot_cutoff"] + "`. Times below are UTC with exclusive ends. Published notice vintage and revision are retained independently from event time; exact source IDs and raw C/A/U ranges are in `notice-ledger.csv`/`results.json`. Full-month U is announced unavailable capacity, not physical gas loss. Null means not assessed. Workbook source cells do not prove each current event or its latest revision is embedded.", "",
        markdown_table(["Notice", "Node", "Start UTC", "End UTC (exclusive)", "Rev", "Published", "Mean U", "Standalone notice loss", "Merged-node attribution", "Joint-network contribution", "Workbook input"], notice_rows), "",
        "The 25th adapter triplet has no positive unavailable capacity and is excluded from the positive-notice denominator. Signed historical recoveries and unresolved absolute records retain separate classifications and never become absolute outages. Planned and already-announced unplanned events both belong to this known-notice inventory; the source IDs preserve their original notice context.", "",
        "## Daily/monthly effects and the workbook", "",
        markdown_table(["Node", "Q", "C", "Full-month physical loss", "K elapsed", "K remaining", "Known Δ"], physical_rows), "",
        "Losses are positive; signed known effects K are negative. Using the pinned elapsed period 1–15 November and remaining 16–30 November, Δ_known = (15/30)×(K_remaining−K_elapsed). This changes the expected full-month rate from current MTD maintenance conditions. It is not the month's total loss or an additional subtraction from Excel.", "",
        "**Real binding example:** Dvalin notice 2026-170 spans 24 November 05:00 UTC to 25 November 05:00 UTC. C=8.4, A=0, annual-P90 Q=5.298013871. P_without=5.298013871, P_with=0, so loss while active is 5.298013871. The 24-hour restriction spans two Oslo calendar days and yields 0.176600462 full-month mcm/d. With no elapsed loss, remaining mean loss is 0.353200925 and Δ_known=−0.176600462. This is a scenario estimate, not observed November production.", "",
        f"**Real non-binding example:** on 10 November, Nyhamna notice 2026-93 restricts plant availability to 60.0. Under annual P90, field-ceiling-bounded normal feed is {sum(network['baseline_after_current_field_ceilings_mcm_d'].values()):.9f}; Ormen's overlapping loss of 6.0 leaves {sum(network['baseline_after_current_field_ceilings_mcm_d'].values()) - 6:.9f}. Both are below 60.0, so standalone and incremental plant loss are zero in this explicit three-feed/basis-1 scenario. This conclusion is conditional on scope, not an observation that production was unaffected.", "",
        markdown_table(["Field", "Input", "Deduction", "Net field", "Excel gross (descriptive)", "Embedded deduction", "Physical loss", "Embedded minus physical", "Embedded-profile Δ", "Physical Δ minus profile Δ"], book_rows), "",
        "Workbook registration: `" + result["workbook_registration"]["id"] + "`; original forecast is Production mcm_d!HN466. Effective deductions retain the captured gross/net formulas and existing HN contribution paths. Dated values here are **maintenance deduction profiles only**: complete source means must reproduce the workbook monthly deduction. No daily Excel production forecast is constructed. Visund has an existing 0.073333 mcm/d daily-clipping diagnostic; simple deduction differences are therefore not a replacement forecast calculation. Oseberg's group is not comparable with Excel's licence-only deduction even when valid Q is available. Nyhamna input maintenance!T97 is not an independently additive production deduction. Raw event inclusion and current schedule agreement remain the saved v2 reconciliation, without promoting similarity to proven notice inclusion.", "",
        "Physical change from MTD, embedded deductions, and differences relative to the embedded profile are alternative accounting views. Do not add them together. Future-unplanned maintenance, field adjustments, the six-component waterfall and operational forecast remain unchanged.", "",
        "## Nyhamna network sensitivity", "",
        f"Annual-P90 connected-subset loss is {network['joint_subset_loss_mcm_d']:.9f}, with {network['incremental_plant_loss_after_fields_mcm_d']:.9f} incremental Nyhamna loss and Δ_known={network['delta_known_subset_mcm_d']:.9f}. It includes Ormen and Dvalin; do not add their standalone losses again. V2's selected central contribution {result['v2_central_contribution_unchanged']:.9f} is preserved as earlier research, not overwritten by this descriptive scenario.", "",
        "The exact v2 sensitivity grid is reused: plant-basis factors 1.0/1.1/1.2 and 0–25 mcm/d omitted marketed-equivalent feed. These are assumptions, not measured conversion coefficients or identified new fields. At integer omitted feeds, extra plant loss first becomes positive at 19, 14 and 9 respectively. Some higher-feed scenarios are infeasible because baseline feed already exceeds the unrestricted plant ceiling and are rejected, not capped. Nyhamna is not robustly non-binding across scope assumptions. `network-intervals.csv` retains surviving feed and effective plant availability; `network-sensitivity.csv` retains every feasible/rejected scenario.", "",
        "## Fair retrospective comparison", "",
        "The target is the next monthly marketed-gas average. Prediction = previous observed monthly average + (estimated reference-month loss − estimated target-month loss), using one prior-only Q at the target origin for both months. Persistence assumes no loss change; fixed80 uses 80% of the change in merged U, not summed notices. Error = prediction−observed target; positive bias means overprediction. These are conditional revised-history diagnostics, not causal outage measurements or real-time forecasts.", "",
        "Start from the exact v3 eligible seven Visund and eleven Oseberg pairs. Preserve all v3 exclusions: scope incompatibility; signed recoveries or invalid absolute records in either month; missing notified pair ceiling; monthly C changes over 5%; prior six-month maximum above common pair C; missing/invalid production components. The longer windows additionally require all observations and Q≤the same unchanged pair C. No target observation selects Q or an exclusion. All six methods below use the intersection of the four candidate eligibilities.", "",
        markdown_table(["Field", "Common target months"], targets), "",
        markdown_table(["Field", "Candidate", "Individually eligible from v3 sample"], eligible_rows), "",
        markdown_table(["Field", "Method", "MAE", "RMSE", "Signed bias"], metric_rows(result)), "",
        "The 12-month maximum rejects five of seven Visund pairs because of older achieved rates above C, including May 2024's influential shutdown. Oseberg loses five annual-window pairs because a June 2023 component is negative/missing, and two more because annual capability exceeds C=26.5. Twelve-month P90 admits more pairs individually, but is scored only on the common dates above. MAEs on this reduced cohort must not be compared with v3's full-cohort MAEs as if only the method changed. Original v3 metrics are preserved separately in results.json; its mixed conclusions remain valid.", "",
        "On the common cohort, physical candidates beat the two baselines, but there are only two Visund and four Oseberg pairs. Annual maximum has the smallest Oseberg MAE here; this is not a reason to optimise the default around it. The large May 2024 shutdown is absent, and recovery/shutdown behaviour is poorly sampled. Dvalin, Ormen and Nyhamna snapshot extension has no new historical accuracy claim. Excel gross assumptions lack suitable historical vintages and remain descriptive, excluded from scoring.", "",
        "### Additional candidate failures (all retained, no repairs)", "",
        markdown_table(["Field", "Target", "Candidate", "Q", "Pair C", "Reason"], failures), "",
        "Original v3 excluded-pair details are retained unchanged in results.json/evaluation.v3_exclusions_unchanged; they comprise 17 Visund, 13 Oseberg and all 24 Åsgard targets. No source-quality exclusion is relaxed.", "",
        "### Influence diagnostic", "",
        markdown_table(["Field", "Method", "Leave-one-pair-out min MAE", "Max MAE"], influence), "",
        "Oseberg November 2025 is the large recovery pair (observed change +7.262468 mcm/d); the annual-P90 loss change is +5.295967. Removing one observation leaves only three Oseberg cases or one Visund case. These influence ranges expose fragility, not a validation confidence interval.", "",
        "## Provenance and evidence limits", "",
        "The original pilot's workbook.json, workbook-maintenance-paths.json, current-model-profiles.json, current-event-records.json and monthly-field-actuals.json are read-only. V3 results/catalogue and captured additional notices remain the baseline. The bounded new pre-2026 retrieval extends eight exact discovered marketed-gas series to January 2021; original v3 values override overlapping revised captures. The requested end-2025 as-of retrieval returned zero records; the successful capture is explicitly revised history. Three Oseberg satellite series add only January–August 2026 descriptive context at the pinned cutoff. No protected 2026 outcome enters fitting, candidate scoring or MAE-based selection. Availability lags and origin-known schedules remain unreconstructed.", "",
        markdown_table(["Production field", "Exact source ID"], [[field, sid] for field, sid in result["production_source_ids"].items()]), "",
        "Primary evidence retained from v3 and targeted v4 scope checks (current topology descriptions do not prove historical origin availability):", "", *sources, "",
        "## Reuse design, reproducibility and acceptance", "",
        "One pure physical boundary remains in norway/analysis/maintenance_throughput.py: prior-window reference, validated compatible-scope field loss, calendar aggregation and serialisable diagnostics. It imports no Streamlit/Plotly or retrieval code. The v4 runner reuses v2 frames/physical and v3 source validation/evaluation cohort. The small scope registry records evidence decisions; it is not an operational routing/configuration framework. Loading, reference estimation, physical/network accounting, comparison and rendering remain separate cohesive functions. Default six-month arithmetic and output keys remain compatible; the annual regime diagnostic is correctly named six-versus-six.", "",
        "Smallest future shadow boundary: (1) validated notice triplets with IDs/vintages/units/scope, (2) dated monthly field observations and mappings, (3) explicit compatible/conditional/unsupported scope/dependency record, (4) the existing workbook deduction/path reference. Return daily/monthly loss, binding status, standalone/joint attribution, null reasons and prior-only reference diagnostics. No new engine, fitted factors, packages, automatic maintenance loading or dashboard integration is needed at this milestone.", "",
        "Replay offline from repository root with the mandated workspace interpreter:", "",
        "```powershell\n& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_coverage_research\n& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_coverage_report\n& '../.envs/env1.0/python.exe' -X utf8 -B -m pytest norway/tests/test_maintenance_coverage.py norway/tests/test_maintenance_throughput.py norway/tests/test_maintenance_impact_reconciliation.py norway/tests/test_maintenance_impact_pilot.py norway/tests/test_site_impacts.py -q -p no:cacheprovider --junitxml=outputs/norway_review/maintenance-coverage_20261117-v4/tests.xml\n& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.verify_maintenance_coverage\n```", "",
        "Verification evidence is in verification.json, tests.xml, safety-after.json and manifest.json. It checks source units/scope, sparse/partial/DST schedules, overlap, non-binding restrictions, null handling, daily/monthly/notice/network reconciliation, identical historical samples and v2/v3 continuity. HTML chart specifications, embedded data, text/tables and links are checked directly without a browser. Tests do not establish operational readiness; user visual acceptance remains outstanding. Existing pandas/NumPy timedelta deprecation warnings are inherited and recorded rather than changing accepted interval code.", "",
        "**Next decision:** review the provisional 12-month P90 capability default and scope classifications; resolve the Oseberg negative component and obtain compatible Åsgard/Kristin/Njord/terminal flow bases. Before any read-only dashboard shadow, require a current production reference, reviewed node ceilings/volume bases, explicit null propagation and approved conditional-scope display. Keep plant sensitivity visible and do not expose an additive national forecast until dependencies and missing restrictions are reconciled. Live integration, operational adoption, workbook edits, future-unplanned changes and field adjustments remain outside scope."
    ]
    return "\n".join(parts) + "\n"


def html_report(result, specs):
    positive = [row for row in result["assets"] if row["notice_count"]]
    coverage_rows = [[row["asset"], row["classification"], row["notice_count"], number(row.get("merged_unavailable_capacity_monthly_mcm_d")), row["reason"]] for row in positive]
    physical = selected_rows(result, "monthly_effects")
    effects = [[row["asset"], number(row["monthly_loss_mcm_d"]), number(row["delta_known_mcm_d"]), number(row["workbook_embedded_gas_deduction_mcm_d"])] for row in physical]
    data = json.dumps(specs, ensure_ascii=False).replace("</", "<\\/")
    return """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Norway maintenance v4 · physical coverage</title><style>
body{margin:0;background:#fff;color:#0A1728;font:16px/1.5 Arial,sans-serif}main{max-width:1140px;margin:auto;padding:24px}h1{font-size:29px;line-height:1.2;margin:6px 0 14px}h2{font-size:22px;margin:32px 0 10px}p{max-width:100ch}a{color:#AC0B3D}small,.caption{color:#485767}table{border-collapse:collapse;width:100%;font-size:14px;margin:14px 0}th,td{text-align:left;vertical-align:top;padding:9px 10px;border-bottom:1px solid #CDD4DB}th{background:#F1F4F6}.table{overflow-x:auto}.chart{width:100%;min-height:220px}summary{cursor:pointer;color:#AC0B3D;padding:10px 0}code{background:#F1F4F6;padding:2px 5px}li{margin:5px 0}@media(max-width:650px){main{padding:14px}h1{font-size:24px}}
</style><script>""" + get_plotlyjs() + """</script></head><body><main>
<small>Research only · November snapshot as of 16 November 2026 · v4, 17 November</small>
<h1>Physical coverage improves; scope still limits the answer</h1>
<p>One physical and three conditional asset estimates cover seven of 24 positive notices. Eighteen of the 22 starting assets remain unassessed. Missing scope or production data remain unknown, never zero.</p>
<p><strong>Proposal for review:</strong> use 12-month P90 as a simple demonstrated operating-capability reference, with the six-month reference and annual maximum exposing regime sensitivity. It is not a forecast of unconstrained monthly production, and no operational default has changed.</p>
<div id="coverage" class="chart"></div>
<details><summary>Coverage and unresolved positive notices</summary><div class="table">""" + html_table(["Node", "Research classification", "Notices", "Merged monthly U, mcm/d", "Reason"], coverage_rows) + """</div>
<p>Twelve further workbook-only nodes have no positive notice or usable absolute capacity in this snapshot. Their complete classifications and workbook mappings are in the technical review and asset inventory. Troll keeps its separate regression.</p></details>
<h2>Operating capability is different from unavailable capacity</h2>
<p>For compatible volumes: <code>loss = min(Q,C) − min(Q,A)</code>, where Q is the operating reference, C the technical ceiling and A available capacity. A positive restriction causes no production loss while A remains above achievable production. Overlapping notices first become one capacity envelope.</p>
<div id="operating-windows" class="chart"></div>
<p class="caption">Monthly marketed gas converted to mcm/d. Current rolling references end August 2026 and are stale for November. Visund and Ormen Q exceed current notice C; the descriptive scenario retains raw Q and explicitly uses min(Q,C). Historical ceiling gates remain unchanged.</p>
<p><strong>Oseberg cannot currently be calculated:</strong> its pinned May 2026 licence observation is negative (−0.007109 bcm). All current required windows fail before the conditional four-field group is aggregated. Seasonal history is diagnostic only and does not replace the invalid window.</p>
<details><summary>Four references and seasonal diagnostic</summary><div class="table">""" + html_table(["Asset/feed", "6m max", "6m P90", "12m max", "12m P90", "Prior November median"], reference_rows(result)) + """</div>
<p>Both windows require complete prior observations. P90 uses linear interpolation; the seasonal diagnostic is the median of the same month in up to three prior years. Annual references reduce summer-maintenance dependence but can retain obsolete winter capability. Decline, commissioning or changed offtake needs explicit review, without fitted corrections.</p></details>
<h2>What the dated restrictions imply</h2>
<div id="daily-loss" class="chart"></div>
<p class="caption">Calendar-day average rates, then full-month averages. Blue lines are captured maintenance deductions, not a daily Excel production forecast. The Dvalin shutdown crosses two calendar days. Six- versus 12-month references change its monthly loss from 0.164 (P90) to 0.177 mcm/d.</p>
<div class="table">""" + html_table(["Standalone field", "Monthly physical loss", "Change from MTD pace", "Embedded workbook deduction"], effects) + """</div>
<p>All table rates are mcm/d. Change from MTD uses the pinned 15 elapsed and 15 remaining days: <code>Δ = 15/30 × (K_remaining − K_elapsed)</code>, with negative K denoting loss. Negative Δ means lower production than continuation of the elapsed maintenance conditions.</p>
<p><strong>Binding:</strong> Dvalin notice 2026-170, 24–25 November 05:00 UTC: Q=5.30, C=8.40, A=0. Loss while active is 5.30; one day across November gives 0.177 monthly mcm/d. Excel already deducts 0.280. The difference is an assumption diagnostic, not a replacement forecast or an extra waterfall contribution.</p>
<h2>Nyhamna is non-binding only under a declared scope</h2>
<p><strong>Non-binding:</strong> on 10 November, the plant's announced A=60.0 exceeds the three-feed annual-P90 scenario of 47.5 before upstream restrictions and 41.5 after Ormen's restriction. Extra plant loss is zero in that scenario. The connected-subset monthly loss is 6.18, already including Ormen and Dvalin; do not add their standalone losses again.</p>
<div id="nyhamna-sensitivity" class="chart"></div>
<p class="caption">Inherited v2 sensitivities, not measured conversion factors. More omitted feed or a different volume basis can make the plant binding. Missing points fail the unrestricted plant ceiling. The field and plant scenarios cannot form a national additive total.</p>
<h2>Historical errors are a secondary diagnostic</h2>
<p>Predict the next month's average from the previous observed average plus the estimated change in known loss. Compare persistence, fixed 80% of merged capacity change and all four physical references on identical eligible dates. Positive bias means overprediction.</p>
<div id="historical-errors" class="chart"></div>
<p>Only two Visund and four conditional Oseberg pairs survive all four candidates. The annual-maximum ceiling gate excludes the influential May 2024 Visund shutdown. Oseberg also loses invalid-component annual windows. The reduced sample must not be compared with v3's full-cohort MAE as though only the method changed.</p>
<details><summary>MAE, RMSE and signed bias · monthly-average mcm/d</summary><div class="table">""" + html_table(["Scope", "Method", "MAE", "RMSE", "Bias"], metric_rows(result)) + """</div></details>
<p>These are revised-history comparisons with unreconstructed publication lags and origin-known notices. No 2026 outcome was fitted or scored. Excel has no suitable historical forecast vintage and remains descriptive. The tiny common sample supports no wider forecasting-superiority claim.</p>
<h2>Decision before any shadow calculation</h2>
<p>Review the provisional annual-P90 reference and conditional mappings; resolve Oseberg's invalid component and obtain compatible Åsgard, Kristin, Njord and terminal flow bases. A read-only dashboard shadow still needs current operating references, approved scope labels and explicit unknown propagation. No live model, workbook, field adjustment or future-unplanned method was changed.</p>
<p><a href="review.md">Technical review and sources</a> · <a href="results.json">Authoritative results</a> · <a href="asset-coverage.csv">Complete inventory</a> · <a href="notice-ledger.csv">Notice ledger</a> · <a href="verification.json">Verification</a> · <a href="manifest.json">Provenance</a></p>
</main><script>const figures=""" + data + """;for(const [id,f] of Object.entries(figures)){Plotly.newPlot(id,f.data,f.layout,{responsive:true,displaylogo:false,scrollZoom:false});}window.addEventListener('resize',()=>{for(const id of Object.keys(figures)){Plotly.Plots.resize(id);}});</script></body></html>"""


def run():
    result = read_json(OUTPUT / "results.json")
    specs = figures(result)
    save("figures.json", specs)
    (OUTPUT / "review.md").write_text(markdown_review(result), encoding="utf-8")
    (OUTPUT / "report.html").write_text(html_report(result, specs), encoding="utf-8")
    print(f"Rendered {len(specs)} interactive figures and paired reports to {OUTPUT}")


if __name__ == "__main__":
    run()
