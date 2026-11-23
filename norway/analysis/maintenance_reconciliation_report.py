"""Both v2 reports from the reconciliation result; no provider or live writes."""
from __future__ import annotations

from collections import Counter
from html import escape
import json

from norway.analysis.maintenance_impact_reconciliation import BASE, OUT, ROOT, read, save, sha


LABELS={"zero":"No maintenance change","fixed80":"Fixed 80% capacity change","throughput":"Throughput change"}
COLORS={"zero":"#7B8590","fixed80":"#50729F","throughput":"#AC0B3D"}


def num(value, digits=6):
    return "Not assessed" if value is None else f"{value:.{digits}f}"


def asset_name(value):
    # Retain the captured raw identity in machine evidence; repair only this
    # established presentation alias, not arbitrary source string encodings.
    return "Åsgard" if value.endswith("sgard") else value


def md_table(headers, rows):
    def clean(v):return str(v).replace("|","\\|").replace("\n"," ")
    return "\n".join(["| "+" | ".join(headers)+" |","|"+"---|"*len(headers)]+
                     ["| "+" | ".join(clean(v) for v in row)+" |" for row in rows])


def html_table(headers, rows):
    return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+escape(str(v))+'</th>' for v in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+escape(str(v))+'</td>' for v in row)+'</tr>' for row in rows)+'</tbody></table></div>'


def figures(r):
    import plotly.graph_objects as go
    from plotly.offline import get_plotlyjs
    figs={}
    fallback=[e for e in r["inventory"] if e["fallback_lower_monthly"] is not None]
    fallback.sort(key=lambda e:e["old_isolated_monthly_estimate_not_additive"],reverse=True)
    labels=[asset_name(e["asset"])+" · "+e["event_id"] for e in fallback]
    fig=go.Figure()
    for label,key,color in [("Original event output","old_isolated_monthly_estimate_not_additive","#AFBBC8"),("Corrected full-month mean","isolated_monthly_estimate_not_additive","#AC0B3D")]:
        fig.add_trace(go.Bar(y=labels,x=[e[key] for e in fallback],orientation="h",name=label,marker_color=color,
            customdata=[[e["start_utc"],e["end_exclusive_utc"],e["sparse_calendar_dates"]] for e in fallback],
            hovertemplate="%{y}<br>%{x:.3f} mcm/d<br>%{customdata[0]} to %{customdata[1]}<br>Touched dates: %{customdata[2]}; denominator: 30<extra>%{fullData.name}</extra>"))
    fig.update_layout(title="Full-month fallback corrections",xaxis_title="Claimed monthly-average loss, mcm/d",barmode="group",height=660,yaxis={"autorange":"reversed"})
    figs["event-correction"]=fig

    selected=[a for a in r["assets"] if a["selected_network_contribution"] is not None]
    selected.sort(key=lambda a:["Visund","Ormen Lange","Dvalin","Nyhamna"].index(a["asset"]))
    fig=go.Figure()
    for label,values,color in [
        ("Sum of isolated notices: non-additive",[sum(e["isolated_monthly_estimate_not_additive"] for e in r["inventory"] if e["asset"]==a["asset"]) for a in selected],"#AFBBC8"),
        ("Merged asset standalone",[a["merged_asset_standalone_monthly_loss"] for a in selected],"#50729F"),
        ("Joint selected-network contribution",[a["selected_network_contribution"] for a in selected],"#AC0B3D")]:
        fig.add_trace(go.Bar(x=[a["asset"] for a in selected],y=values,name=label,marker_color=color,hovertemplate="%{x}<br>%{y:.3f} mcm/d<extra>%{fullData.name}</extra>"))
    fig.update_layout(title="Standalone and joint losses",yaxis_title="November average loss, mcm/d",barmode="group",height=390)
    figs["joint-accounting"]=fig

    fig=go.Figure()
    for alpha,dash in [(1.,"solid"),(1.1,"dash"),(1.2,"dot")]:
        rows=[v for v in r["scope_grid"] if v["alpha"]==alpha]
        fig.add_trace(go.Scatter(x=[v["other_feed"] for v in rows],y=[v.get("delta_known") for v in rows],
            mode="lines+markers",name=f"Plant basis factor {alpha:g}",line={"dash":dash},
            customdata=[[v.get("plant_extra_monthly")] for v in rows],
            hovertemplate="Assumed omitted feed %{x:.1f} mcm/d<br>Change from MTD %{y:.3f} mcm/d<br>Additional plant monthly loss %{customdata[0]:.3f} mcm/d<extra>%{fullData.name}</extra>"))
    fig.add_hline(y=0,line_color="#7B8590",line_dash="dot")
    fig.update_layout(title="Nyhamna scope sensitivity",xaxis_title="Assumed omitted feed, marketed-equivalent mcm/d",yaxis_title="Full-month contribution from MTD, mcm/d",height=420)
    figs["scope-sensitivity"]=fig

    fig=go.Figure()
    for key,color in [("Visund","#AC0B3D"),("Ormen Lange","#50729F"),("Dvalin","#7AA64E"),("Nyhamna extra","#A255B3")]:
        daily=r["central"]["losses"][key]
        fig.add_trace(go.Scatter(x=list(daily),y=list(daily.values()),name=key,stackgroup="selected",line={"color":color},hovertemplate="%{x}<br>%{y:.3f} mcm/d<extra>%{fullData.name}</extra>"))
    fig.add_vline(x="2026-11-15T12:00:00",line_dash="dot",line_color="#7B8590")
    fig.update_layout(title="Selected November loss schedule",yaxis_title="Daily average production loss, mcm/d",height=360)
    figs["daily-loss"]=fig

    fig=go.Figure()
    rows=r["evaluation"]["comparisons"]
    for method in LABELS:
        fig.add_trace(go.Bar(x=[v["target"] for v in rows],y=[v[method+"_error"] for v in rows],name=LABELS[method],marker_color=COLORS[method],hovertemplate="Visund %{x}<br>Prediction − observed %{y:.3f} mcm/d<extra>%{fullData.name}</extra>"))
    fig.add_hline(y=0,line_color="#7B8590")
    fig.update_layout(title="Visund retrospective errors",yaxis_title="Predicted minus observed monthly rate, mcm/d",barmode="group",height=390,xaxis={"type":"category"})
    figs["historical-errors"]=fig
    for fig in figs.values():
        fig.update_layout(template="plotly_white",font={"family":"Arial, sans-serif","size":13,"color":"#0A1728"},
            margin={"l":70,"r":20,"t":55,"b":70},legend={"orientation":"h","y":-0.22,"x":0},hovermode="closest")
        fig.update_xaxes(showgrid=True,gridcolor="#E8EDF1",zeroline=False,automargin=True)
        fig.update_yaxes(gridcolor="#E8EDF1",zeroline=False,automargin=True)
    (OUT/"plotly.min.js").write_text(get_plotlyjs(),encoding="utf-8")
    specs={name:json.loads(fig.to_json()) for name,fig in figs.items()}
    save("figures.json",specs)
    return specs


def markdown(r):
    c=r["central"]; p=r["parent_accounting"]; a=p["accounting"]
    correction=r["correction_summary"]
    inv=md_table(["Asset / ID","UTC start → end exclusive","Old isolated","Corrected isolated","Old fixed80","Corrected fixed80","Touched dates","Asset allocation","Selected network allocation"],
        [[asset_name(e["asset"])+" / "+e["event_id"],e["start_utc"]+" → "+e["end_exclusive_utc"],num(e["old_isolated_monthly_estimate_not_additive"]),num(e["isolated_monthly_estimate_not_additive"]),num(e["old_fixed80_isolated_comparator"]),num(e["fixed80_isolated_comparator"]),e["sparse_calendar_dates"],num(e["joint_asset_attribution_monthly"]),num(e["joint_selected_network_attribution_monthly"])] for e in r["inventory"]])
    assets=md_table(["Asset","Merged capacity mean","Standalone loss/scenario","Sum of notice asset allocations","Joint selected contribution","Excel source / source deduction","Inclusion status"],
        [[asset_name(v["asset"]),num(v["merged_capacity_mean"]),num(v["merged_asset_standalone_monthly_loss"]),num(v["allocated_notice_asset_sum"]),num(v["selected_network_contribution"]),str(v["workbook"]["workbook_source"])+" / "+num(v["workbook"]["workbook_input"]),v["workbook"]["reconciliation"]] for v in r["assets"]])
    event_meta=md_table(["ID / asset","Type / revision / publication","C peak / U peak, mcm/d","Excel maintenance / deduction / net cell","Overlapping notice IDs"],
        [[e["event_id"]+" / "+asset_name(e["asset"]),e["metadata"]["type_of_unavailability"]+" / "+str(e["revision"])+" / "+e["published_at"],num(e["technical_peak"])+" / "+num(e["unavailable_peak"]),str(e["workbook_source_cell"])+" / "+str(e["production_deduction_cell"])+" / "+str(e["production_net_cell"]),", ".join(e["overlap_ids"])] for e in r["inventory"]])
    qrows=[]
    recent=r["scenarios"][1]["q"]
    for asset,g in r["gross_workbook_paths"].items():
        qrows.append([asset,g["cell"],num(g["rate"]),num(recent[asset]),", ".join(r["recent_reference_months"][asset])])
    scenarios=md_table(["Scenario","Δ known","Partial residual","Nyhamna incremental monthly loss"],[[v["case"],num(v["delta_known"]),num(v["partial_residual"]),num(v["plant_extra_monthly"])] for v in r["scenarios"]])
    one=md_table(["Changed rate only","Case","Q","Δ known","Change from central"],[[v["asset"],v["case"],num(v["normal_rate"]),num(v["delta_known"]),num(v["difference_from_central"])] for v in r["one_at_a_time"]])
    thresholds=md_table(["Plant basis α","First binding omitted feed B","Maximum B before normal baseline itself exceeds plant C"],[[v["alpha"],num(v["first_binding_other_feed"]),num(v["max_other_feed_unrestricted_feasible"])] for v in r["scope_thresholds"]])
    stress=[v for v in r["scope_grid"] if (v["alpha"],v["other_feed"]) in [(1.,20),(1.1,25),(1.2,10),(1.2,20)]]
    stress_table=md_table(["α","B","Feasible baseline?","Additional plant loss","Δ known","Partial residual"],[[v["alpha"],v["other_feed"],v["feasible"],num(v.get("plant_extra_monthly")),num(v.get("delta_known")),num(v.get("partial_residual"))] for v in stress])
    anomalies=md_table(["ID / asset","UTC first → last interval start","C / A / U ranges","Max C−A−U gap","Interpretation","Source wording"],
        [[v["event_id"]+" / "+v["asset"],v["start_utc"]+" → "+v["last_interval_start_utc"],str(v["technical_range"])+" / "+str(v["available_range"])+" / "+str(v["unavailable_range"]),num(v["max_identity_error"]),v["classification"],str(v["reason"])+"; "+str(v["remarks"])] for v in r["historical_anomalies"]])
    metrics=md_table(["Subset","Method","Pairs","MAE","RMSE","Bias (prediction − observed)"],[[v["subset"],LABELS[v["method"]],v["comparisons"],num(v["MAE"]),num(v["RMSE"]),num(v["bias"])] for v in r["evaluation"]["metrics"]])
    comparisons=md_table(["Asset / target","Prior observed","Target observed","Q from prior six months","C","Δ capacity","Δ throughput","Zero error","80% error","Throughput error"],
        [[v["asset"]+" / "+v["target"],num(v["origin_observed"]),num(v["target_observed"]),num(v["normal_proxy"]),num(v["pair_ceiling"]),num(v["capacity_change"]),num(v["model_change"]),num(v["zero_error"]),num(v["fixed80_error"]),num(v["throughput_error"])] for v in r["evaluation"]["comparisons"]])
    exclusion_counts=Counter((v["asset"],v["reason"]) for v in r["evaluation"]["exclusions"])
    exclusions=md_table(["Asset","Recorded blocking reason","Pairs"],[[asset,reason,count] for (asset,reason),count in sorted(exclusion_counts.items())])
    influence=next(v for v in r["evaluation"]["leave_one_pair_out"] if v["removed_target"]=="2024-05")
    formulas="\n\n".join("### "+asset+"\n\n`"+g["cell"]+"`\n\n```excel\n"+g["formula"]+"\n```" for asset,g in r["gross_workbook_paths"].items())
    return f"""# Norwegian maintenance: numerical reconciliation and scope review, v2

## Decision and changes from the 16 November pilot

This follow-up tests the specific event-normalisation defect, joint units, node/field counterfactual scope and historical quality blocker. It reuses the immutable [original run](../{BASE.name}/review.md), current source captures and original workbook registration. No general evidence search, source refresh or production implementation occurred.

**The event defect is a calculation normalisation error, made misleading by its monthly label.** {correction['isolated_estimates_changed']} of {correction['events']} isolated event estimates and {correction['fixed80_comparators_changed']} fixed80 comparators change. Asset reconciliation and the selected original central case remain numerically unchanged: Δ known **{num(c['delta_known'])} mcm/d**, partial monthly outlook **{num(p['selected_monthly_outlook_before_unknown'])}**, partial residual **{num(p['selected_residual_before_unknown_and_fields'])}**. This covers selected streams only; there is no complete national known-impact total.

Nyhamna remains non-binding under the original comparable-volume, complete-feed assumption. That is a conditional physical scenario. Workbook gross forecast rates are not independently verified current Gassco-node counterfactuals. Scope stresses can make Nyhamna binding and even change the sign of Δ known. Limited pre-2026 retrospective error comparison is now possible for Visund; none is admitted for Ormen Lange. This does not establish a generally better forecast or operational readiness.

## 1. Event denominator defect and corrected inventory

The established `maintenance.event_daily()` returns a sparse mapping of **calendar dates touched by a notice**. Values already include each interval's share of that Oslo day, including partial first/last days. Original fallback code used `0.8 * mean(dp.values())`: it divided by touched dates while labelling the answer a full-month average. Original selected physical-event integration used a dense month and is unaffected. All isolated fixed80 comparators used the sparse expression.

```text
Correct isolated capacity mean = sum(day-average capacity loss) / D
Correct fallback monthly loss = 0.8 × isolated capacity mean
Original / corrected = D / number of touched calendar dates
D = 30 for November; notice contribution is explicitly zero outside its intervals.
```

This pads an identified notice's schedule, not missing production observations. A cancelled/dismissed event is excluded by the existing adapter. It does not justify filling absent provider capacity histories or outputs with zero.

- Kristin 2026-371: 5.6 mcm/d unavailable for 120 hours. Five days of duration touch six calendar dates. `0.8 × 5.6 × 5 / 30 = 0.746666667`; old `0.8 × 28 / 6 = 3.733333333`.
- Njord 2026-362: 5.4 mcm/d for 20 hours, across two dates. `0.8 × 5.4 × (20/24) / 30 = 0.120000000`; old `0.8 × 4.5 / 2 = 1.800000000`.

Every entry below uses **full-month-average loss-positive mcm/d**, including allocations. Individual notice columns are standalone scenarios and cannot be summed. Selected-network null means outside the modelled network, not zero production loss. Whole-asset embedded workbook deductions repeat across matching notices and must not be summed across notices.

{inv}

Notice identities, source dates and workbook mappings are retained below and in `event-inventory.csv`. C and U peaks are instantaneous capacity rates in the original node basis, **not** monthly averages. All event-specific workbook inclusion flags remain unproven because the workbook has no event/vintage manifest. Date and amount compatibility remain distinguishable from exact notice inclusion.

{event_meta}

The raw captured Åsgard identity contains an encoding defect; the human report uses a display alias only. Raw identity and provenance remain unchanged in machine-readable evidence.

## 2. Joint physical accounting, units and attribution

At every original hourly interval boundary and Oslo midnight, merge overlapping notices on the same asset using `A_asset = min(active absolute available capacities)`. The comparison ceiling is the maximum positive-notice technical C for that asset in the month. It is not the sum of event capacities. With no active notice, the notice contributes no restriction relative to that ceiling. Different notice C values can be conditional/inherited baselines, making isolated unavailable-capacity sums particularly misleading.

```text
Field standalone loss(t) = max(0, Q_field − A_field(t))
Other-asset fallback(t)  = 0.8 × (C_asset − A_asset(t))
Nyhamna standalone(t)   = max(0, sum(Q_connected) + B − A_plant(t)/α)
Surviving feed(t)       = sum(Q_connected) + B − sum(upstream field losses)
Nyhamna extra(t)        = max(0, surviving feed(t) − A_plant(t)/α)
Selected network loss  = Visund + Ormen Lange + Dvalin + Nyhamna extra
```

Q, field losses, B and selected network output are marketed-equivalent mcm/d. Plant C/A are native plant-capacity mcm/d. α is a dimensionless assumed conversion from marketed-equivalent to plant-capacity basis; central α=1. Field Q and node A additionally assume corresponding scopes. Every loss is integrated with interval duration / actual Oslo day length, then each daily mean is averaged across all D calendar days. This preserves the original daily accounting convention on 23/25-hour days; it is not a fixed-24-hour volume convention. November has 24-hour days. Elapsed and remaining effects have their own 15-day denominators.

**Attribution convention:** within each atomic interval, split the merged node loss equally among notices tied for minimum A. For network attribution, assign field losses first and only the plant's incremental remaining loss to the plant notice. This is an explicit reconciliation ledger, not causal identification, marginal impact or a Shapley allocation. A non-binding overlapping notice can receive zero allocation while retaining a positive standalone scenario. Allocations sum to their merged asset; selected allocations sum to the selected network. Summing the independent standalone notices, merged assets and plant losses would count the same gas more than once.

{assets}

The other assets' 80% scenarios retain 0–100% capacity-share bounds. These are numerical fallbacks with unresolved gas scope/routing, not accepted national production effects. They are not combined with selected effects. The future-unplanned estimator's separate 50% convention is untouched.

### Unchanged daily and workbook-relative bridge

With signed K=−loss, `K_E = {num(c['K_elapsed'])}`, `K_R = {num(c['K_remaining'])}`. Hence `Δ_known = 15/30 × (K_R−K_E) = {num(c['delta_known'])}`. MTD {num(p['actual_mtd'])} plus this change yields {num(p['selected_monthly_outlook_before_unknown'])}, compared with HN466 {num(p['workbook_forecast'])}; residual {num(p['selected_residual_before_unknown_and_fields'])}. `daily-accounting.csv` contains all 30 dense dates. This partial outlook excludes future-unannounced risk and field adjustments.

The equivalent workbook view remains: selected embedded signed K_X={num(a['embedded_K_X'])}; physical K={num(a['physical_K'])}; other operating gap={num(a['other_operating_gap'])}; physical-minus-workbook maintenance={num(a['physical_minus_workbook_effect'])}. The last two sum to the same residual. **Do not add that maintenance difference to the MTD bridge.** It combines rate conversion, overlap and schedule differences, so cannot identify newly announced events by itself. The original workbook trace, 26.349647 mcm/d of mapped HN reductions, and the distinction between Nyhamna's 16.665 source input and a proven separate additive HN deduction remain valid. A zero display in the live known component remains an unavailable/guarded estimate, not evidence of zero physical effect.

## 3. Challenge the normal-throughput and node-scope assumptions

The four gross cells are forecasting profiles. Visund, Aasta Hansteen and Dvalin carry/decline from the same month one year earlier; Ormen carries/declines from the preceding month. Their formulas are preserved in the appendix. None measures current daily unconstrained gas at the corresponding UMM entry node. Their use as Q is an explicit assumption, pending comparable operating/node evidence.

{md_table(['Asset','Workbook gross cell','Original Q','Recent reported median','Median reference months'],qrows)}

- **Visund:** original Q13.112 is close to notified C13.2, so a full outage removes almost the full node ceiling. A 20% smaller corresponding-node Q reduces the negative monthly contribution by 0.309164. The recent median reduces it by 0.073064. The saved route is Visund through Kvitebjørn to Kollsnes. There is no approved bypass in this calculation and no verified assertion that the Gassco node equals exactly this workbook field.
- **Ormen Lange:** Q22.420478 versus notified C22.9 and available16.9 gives loss5.520478. The recent restricted-output median16.430581 falls below A and would imply no loss; it is unsuitable as direct unconstrained normal evidence. The restriction is constant all month, so either level gives zero Δ from MTD, despite radically different absolute losses. Stable Δ alone cannot validate Q. Historical compression/regime changes further limit transferability.
- **Aasta Hansteen:** workbook Q16.120328 versus pre-2026 monthly p95 25.056742 changes plant feed headroom materially, even though it leaves the plant non-binding in the same-scope test. The existing dated regulator note says plateau ended in2024 and low-pressure production began (`norway/field_knowledge.json`, EXT01); a long-history high percentile is a stress, not a current plateau forecast. No Aasta notice ceiling is available in this selected inventory to independently cap or validate its Q.
- **Dvalin:** workbook Q8.191796 is near C8.4 but recent median4.559100 is much lower. Using that median alone changes Δ by +0.121090. A one-day complete shutdown means the full-month deduction is Q/30, not a universal fraction of8.4. The saved sources identify Dvalin as a Nyhamna feed; field marketed gas and the corresponding entry-node stream need not have identical scope. No allocation to additional named feed is invented.

Combined and one-variable sensitivities are unfitted scenarios:

{scenarios}

{one}

The original report's recent-median sensitivity varied only Visund and Ormen despite its broad label. The new all-four median scenario explicitly also varies Aasta and Dvalin; its change to −1.684159 is a **different scenario**, not another denominator correction. Likewise the new pre-2026 p95 feed stress raises Aasta/Dvalin while the original high-utilisation case changed only Visund/Ormen. Current 2026 medians are descriptive scope sensitivities; none enters historical fitting, normal-rate construction or scoring.

### How much scope difference would make Nyhamna bind?

Original normal feed is46.732602; after Ormen's restriction the largest surviving feed during plant restriction is41.212124. Restricted plant A=60, operational C=79.8 (public design84 has a different status). Thus the first binding condition is `B > 60/α − 41.212124`. The omitted feed B is a stress parameter held surviving the selected upstream restrictions. It is **not evidence of a missing field or its route**. If omitted feeds share upstream constraints their effective B would be smaller. α=1.1/1.2 represents an assumed 10%/20% difference in volume basis; no empirical shrinkage, calorific conversion or best estimate is claimed.

{thresholds}

With B=0, α would need to exceed approximately{60/r['scope_thresholds'][0]['surviving_known_feed']:.6f} for the restricted plant to bind. Lower Q makes plant non-binding more likely. Existing pre-2026 marketed-field feed p95={num(r['pre2026_feed_proxy']['achieved_2023_2025_p95'])}, max={num(r['pre2026_feed_proxy']['achieved_2023_2025_max'])}; both are below60 on that proxy basis. They support plausibility under equal scope but cannot prove plant inlet completeness or normal utilisation. Simultaneous individual field highs are not observed simultaneous plant flow.

{stress_table}

At α1.1/B25 the computed positive contribution is recovery from a binding plant restriction early in the month. It offsets the selected field deterioration; this is not an added arbitrary production uplift. At α1.2/B20 the assumed normal baseline already exceeds plant C, so the scenario is rejected, not silently clipped. No probability, confidence interval or recommendation attaches to any grid point. The grid quantifies the scope uncertainty; adoption still needs actual comparable node/plant operating evidence.

## 4. Proportionate historical quality assessment

Only the captured136 triplets and14 previously flagged anomalies were inspected. Twelve negative-U records satisfy signed C−A−U=0 with A>C and explicitly describe capacity/production increases or maintenance delays. They are legitimate **relative recovery/increase semantics**, incompatible with an absolute nonnegative unavailable-capacity engine. Some C values are previously constrained baselines, not permanent physical ceilings. One remarks string says31 while its captured A is32; that does not authorise reconstruction. None is zeroed, sign-flipped, converted into lost gas or admitted to the existing absolute adapter. Months touched by these notices remain excluded from the new evaluation.

Nyhamna2024-267 has C79.8/A27/U41.8, gap11;2025-292-A has C79.8/A50/U28.8, gap1. These are unresolved absolute triplet inconsistencies. No same-plant overlapping record in this captured catalogue explains either gap. Metadata reports downstream restriction/process problems and uncertain duration/capacity, but cannot establish which component or ingestion definition is wrong. They are not repaired. Source-owner clarification is still required to model those periods; unaffected periods need not be blocked.

{anomalies}

`historical-anomalies.csv` retains exact source SIDs, publication, revision, ranges, wording and admission=false. Existing adapter warnings are kept in results. This classification refines the earlier unspecified negative-capacity blocker without relaxing any quality check.

### New limited evaluation protocol

`evaluation-protocol.json` is written before outcomes are scored. It defines a new conditional retrospective comparison, replacing the need for fully clean adjacent months for this specific test. Persistent restrictions are explicitly differenced. It does not change operational methodology or pretend the old zero-eligible2023 test succeeded.

1. Targets January2024–December2025, Visund and Ormen Lange. Source monthly NPD marketed gas bcm is converted to mcm/d as `1000 × bcm / calendar_days` only after dates2026+ have been excluded. No2026 value enters scoring or tuning.
2. Predict target monthly rate from previous observed monthly rate plus **change in monthly known loss**. Q is the maximum of the preceding six monthly rates, with no target outcome used. This is an unfitted prior-only proxy, not certified unconstrained throughput. Historical event schedules remain revised end-2025 captures, not origin-known schedules; monthly outcome revisions and publication lags are not reconstructed.
3. Use a common maximum positive-notice ceiling across the origin/target pair; when both months have notified ceilings, require agreement within5%. If no ceiling is present, or prior-only Q exceeds it, reject. The5% gate is an explicit research comparability assumption, not a production setting or tuned threshold. A month without a positive interval contributes zero **catalogued notice** restriction; coverage completeness beyond the captured selected catalogue is not proven.
4. Exclude signed recoveries and unresolved identities touching either month at the asset. For Ormen, exclude any Nyhamna positive/anomalous restriction in either month because a plant allocation is unverified. Keep all individual exclusion receipts. Any prior recovery can influence the previous-six-month Q proxy if outside the excluded pair; resulting absolute Q>C cases remain rejected.
5. Compare persistence (zero maintenance change),80% merged capacity-change and throughput-change, on exactly the same pairs. No factors, window length, gate or scenarios are selected using the errors. Report the full eligible set and a nonzero-capacity-change subset; these happen to be identical.

```text
Prediction_m = observed_(m−1) + loss_(m−1)(Q) − loss_m(Q)
80% comparator = observed_(m−1) + 0.8 × (capacity_loss_(m−1) − capacity_loss_m)
Error = prediction_m − observed_m, mcm/d
```

**Seven pairs pass, all Visund;41 are excluded, including all24 Ormen targets.** Adjacent origins/targets overlap and are not independent experiments. They test monthly field-output consistency, not the mid-month national reporting target, Excel residual or causal daily delivery response. Kollsnes and other downstream restrictions are outside this selected historical capture, so the Visund screen cannot exclude their possible influence. The current Nyhamna non-binding assumption is not scored by these pairs.

{exclusions}

{metrics}

{comparisons}

Throughput wins against persistence in5/7 pairs and against fixed80 in6/7, but the largest gain is the May2024 shutdown. Removing that pair gives MAE persistence{num(influence['zero_MAE'])}, fixed80{num(influence['fixed80_MAE'])}, throughput{num(influence['throughput_MAE'])}. Full leave-one-pair-out results are in `historical-influence.csv`. September/October2024 errors worsen versus persistence, showing that maintenance recovery does not explain all operating changes. April2025 observed15.1926 exceeds that pair's notified C15 by about1.28%; record this scope/operating mismatch without using the target to select a favourable sample. It weakens an exact node-cap interpretation.

This is a defensible small **conditional retrospective error comparison**, subject to the stated catalogue, scope and proxy assumptions. It supplies development evidence, not real-time forecast validation, significance evidence, general superiority or approval to adopt the method. No Ormen/plant/shared-scope accuracy inference is possible. The original June2023 full-shutdown physical check remains valid within its definition and remains largely mechanical, not an independent calibrated accuracy result.

## 5. Recommended next design and unresolved decisions

Keep the original proposed small structures: notice intervals with revision/publication and native units; evidence-backed node/feed/route mapping; explicit dated Q assumptions; immutable workbook source/deduction and event-vintage manifest; dense daily physical and workbook-relative results. Add explicit `quantity_basis`, `period_denominator`, `standalone_effect`, `merged_asset_effect`, `joint_attribution`, `method_tier`, `scope_verified` and `exclusion_reason` fields. Preserve null for unassessed national allocation. A whole-asset source deduction is a reference attribute, not an event allocation.

For any later approved implementation: integrate calendar schedules once, merge nodes, apply downstream limits only to surviving feed, and aggregate to elapsed/remaining/month averages. Keep notice standalone diagnostics outside the additive ledger. Require compatible absolute capacity semantics before applying `max(0,Q−A)`; signed recovery notices need their own explicitly reconciled baseline interpretation, never a sign repair. Use comparable observed response first when available, then constrained throughput, historical utilisation, and labelled bounded capacity scenarios. Known-event fallbacks must not inherit future-unplanned's50% factor.

**Decision for methodological review:** approve or revise the proposed counterfactual scopes and the limited retrospective evaluation design before live implementation. The numerical denominator correction is established. Conditional selected accounting is reproducible. Exact node Q, plant volume basis/feed completeness, workbook notice vintage and national overlap outside selected streams remain unresolved. No further broad historical audit is required to report these results. Those gaps block a complete national effect and operational accuracy claim, not the corrected event ledger or bounded research.

## 6. Provenance, reproduction and verification

- Original workbook registration `c2b16c4cff14672ee03dcdbb2c7caae15ff9f80cbabc99592fb01650b3a77af4`, source production SHA256 `8669fa14ff62303926264b9539963b4f14c329d12a04895749da152cf894b42f`. Read-only gross-formula evidence comes from its existing immutable parsed OOXML cache. Neither workbook nor cache is saved or modified.
- Current events, extent/publication metadata, monthly actuals, historical capacities and workbook mappings are reused from `../{BASE.name}/`; `sources.json` records parent file hashes and links, and the parent's source register retains exact SIDs/vintages. No new public-source claims are introduced. Existing Gassco principles identify field notices as entry nodes potentially covering several fields; saved Shell/Gassco and regulator references give routes/design context, not current measured operating throughput.
- Authoritative calculations: `norway/analysis/maintenance_impact_reconciliation.py` → `results.json` and CSVs. This presentation module consumes that same result for Markdown, HTML and Plotly specifications. It does not re-estimate impacts. Parent calculations are referenced as evidence, not rerun or overwritten.
- `tests.xml`, `verification.json`, `manifest.json` and `safety-after.json` record executed regression checks, direct HTML/chart/table/relative-link checks, provenance and protected-file comparisons. Browser rendering is intentionally untested; final visual review belongs to the user. Existing environment Pandas/NumPy generic-timedelta deprecation warnings are recorded; they are not source-quality exceptions.

```powershell
& 'C:/Users/martell.brighten/Documents/repos/.envs/env1.0/python.exe' -X utf8 -B norway/analysis/maintenance_impact_reconciliation.py
& 'C:/Users/martell.brighten/Documents/repos/.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_reconciliation_report
& 'C:/Users/martell.brighten/Documents/repos/.envs/env1.0/python.exe' -X utf8 -B -m pytest norway/tests/test_maintenance_impact_reconciliation.py norway/tests/test_maintenance_impact_pilot.py -q -p no:cacheprovider --junitxml=outputs/norway_review/{OUT.name}/tests.xml
& 'C:/Users/martell.brighten/Documents/repos/.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.verify_maintenance_reconciliation
```

Branch `research/norway-maintenance-impact-20261116`, HEAD `c1416a14fceeee9944411be3be2ab0f9afaa4f60`. Existing dirty tree/index preserved. No commit, push, dependencies, live state or operational-setting writes. Original pilot code/tests/all run files remain byte-identical. Task-owned v2 analysis/report/check source, tests and this versioned output are the restart point. Stop before implementation.

## Appendix: exact workbook gross formulas (unchanged evidence)

{formulas}
"""


def html_report(r, specs):
    c=r["central"]; p=r["parent_accounting"]
    def chart(key):return '<div class="plot" id="'+key+'"></div>'
    metric_rows=[[LABELS[v["method"]],f"{v['MAE']:.2f}",f"{v['RMSE']:.2f}"] for v in r["evaluation"]["metrics"] if v["subset"]=="all eligible"]
    rates=[[a,f"{v['rate']:.3g}",f"{r['scenarios'][1]['q'][a]:.3g}"] for a,v in r["gross_workbook_paths"].items()]
    data=json.dumps(specs,ensure_ascii=False,allow_nan=False).replace("</","<\\/")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Norwegian maintenance reconciliation · 16 November 2026 · v2</title>
<style>body{{font:16px/1.5 Arial,sans-serif;color:#0A1728;margin:0;background:#fff}}main{{max-width:1080px;margin:auto;padding:24px}}h1{{font-size:28px;line-height:1.2;margin:0 0 14px}}h2{{font-size:22px;margin:32px 0 10px}}p,ul{{margin:10px 0}}.plot{{width:100%;min-height:340px}}.note{{color:#465769}}a{{color:#AC0B3D}}table{{border-collapse:collapse;width:100%;font-size:15px}}th,td{{padding:8px 12px;text-align:left;border-bottom:1px solid #CDD4DB}}th{{background:#F1F4F6}}.scroll{{overflow-x:auto}}summary{{cursor:pointer;color:#AC0B3D}}details{{margin:14px 0}}code{{background:#F1F4F6;padding:2px 4px}}@media(max-width:650px){{main{{padding:15px}}h1{{font-size:24px}}}}</style>
<script src="plotly.min.js"></script></head><body><main>
<h1>The event figures change; the central selected outlook does not</h1>
<p>Norwegian maintenance research · v2 · saved evidence as of 16 November 2026, actual MTD through 15 November. This follow-up checks calendar denominators, overlapping losses, throughput scope and the historical blocker. The live model is unchanged.</p>
<p><strong>Kristin falls from 3.73 to 0.747 mcm/d; Njord from 1.80 to 0.120.</strong> The selected maintenance change remains <strong>{c['delta_known']:.3f} mcm/d</strong>, giving a partial outlook of {p['selected_monthly_outlook_before_unknown']:.3f} and a residual of <strong>+{p['selected_residual_before_unknown_and_fields']:.3f}</strong> versus Excel. Wider node/plant scope can change that conclusion.</p>
<p class="note">All monthly figures are calendar-month-average mcm/d. This covers selected gas paths and excludes future-unannounced maintenance and field adjustments. <a href="review.md">Technical review</a> · <a href="event-inventory.csv">Corrected event inventory</a> · <a href="results.json">Full result</a></p>
{chart('event-correction')}
<p>The original calculation averaged only dates touched by each notice. The correction divides the integrated daily rates by all 30 November days. Seventeen fallback estimates and 23 fixed-80% event comparisons change. Asset estimates already used the full month.</p>

<h2>Standalone notices are not additive contributions</h2>
{chart('joint-accounting')}
<p>Merge simultaneous notices at each node using the lowest available capacity. Apply plant restrictions to gas still flowing after upstream losses. Notice allocations share the binding node loss; their sum reconciles to that node. The plant contributes only additional loss to the joint network.</p>
<p>Nyhamna is zero here because assumed surviving feed is below its restriction, not because the notice is ignored. Other assets retain numerical 80% capacity scenarios with 0–100% bounds; their national overlap is unverified. <a href="asset-reconciliation.csv">Asset and workbook reconciliation</a></p>
<details><summary>Unchanged dated schedule and Excel bridge</summary>
{chart('daily-loss')}
<p>Signed loss averages are K elapsed {c['K_elapsed']:.3f} and K remaining {c['K_remaining']:.3f}. The full-month contribution is <code>15/30 × (K remaining − K elapsed)</code>. Adding it to MTD {p['actual_mtd']:.3f} gives {p['selected_monthly_outlook_before_unknown']:.3f}, versus HN466 {p['workbook_forecast']:.3f}.</p>
<p>Excel already contains selected deductions of 17.8775. The physical-minus-workbook difference is +0.577215; it is already represented in the +2.491442 residual and must not be added again. Workbook notice/vintage inclusion remains unproven. <a href="daily-accounting.csv">Daily ledger</a> · <a href="../{BASE.name}/report.html">Original workbook trace</a></p></details>

<h2>Nyhamna’s headroom depends on comparable scope</h2>
<p>Workbook gross rates are forecast profiles, not measured current entry-node normal flow. Reported recent field rates may already include restrictions. A stable monthly change does not validate an absolute loss: Ormen’s restriction is constant throughout November.</p>
{html_table(['Asset','Workbook gross Q','Recent 3-month median'],rates)}
<p>Changing all four rates to recent medians gives −1.684 mcm/d; reducing all by 20% gives −1.515. Nyhamna stays non-binding in those cases. Pre-2026 high field-output rates also leave it non-binding on the same volume basis.</p>
{chart('scope-sensitivity')}
<p>Original surviving feed is 41.2 against plant availability of 60.0. The plant first binds above 18.8 mcm/d of assumed omitted surviving feed; with a 20% larger plant-capacity volume basis that threshold falls to 8.79. A 10% basis difference plus 25 mcm/d omitted feed gives a +0.242 contribution, reversing the central sign.</p>
<p class="note">These are bounded stresses, not evidence of an omitted field, measured conversion factors or confidence intervals. Infeasible normal flows above plant technical capacity are rejected and omitted from the curves. Field-to-node correspondence, complete feed coverage and equal volume basis remain unverified. <a href="scope-grid.csv">Scope grid</a> · <a href="one-at-a-time.csv">Individual rate effects</a></p>

<h2>A limited historical comparison is now possible</h2>
<p>Twelve negative unavailable-capacity notices explicitly describe increases or maintenance delays and satisfy signed capacity arithmetic. They remain excluded from the absolute outage model. Two inconsistent Nyhamna triplets remain unresolved; affected periods are excluded.</p>
<p>Using revised pre-2026 schedules, predict each eligible month from the preceding observed monthly rate plus the change in known loss. Normal flow uses only the prior six months. The same seven Visund pairs pass all screens; no Ormen pair passes. The comparisons share adjacent months and are not independent.</p>
{chart('historical-errors')}
{html_table(['Method','Mean absolute error, mcm/d','Root mean squared error, mcm/d'],metric_rows)}
<p>Much of the advantage comes from May 2024. Excluding that pair gives mean absolute errors of 1.39 for no change, 1.19 for fixed 80%, and 1.13 for throughput. September and October 2024 worsen against persistence. One target slightly exceeds its notified ceiling, reinforcing scope uncertainty.</p>
<p class="note">This is conditional retrospective consistency evidence using revised histories. It does not validate real-time forecasting, the national MTD target or Nyhamna. Kollsnes restrictions were outside the captured catalogue and could affect Visund outcomes. The protected 2026 holdout was excluded from normal-rate construction and scoring. <a href="evaluation-protocol.json">Protocol</a> · <a href="historical-comparisons.csv">Predictions and errors</a> · <a href="historical-exclusions.csv">Exclusions</a> · <a href="historical-anomalies.csv">Anomaly semantics</a></p>

<h2>Review decision before implementation</h2>
<ul><li>The calendar-denominator correction is established; selected central accounting and the workbook trace remain valid under their assumptions.</li>
<li>Resolve actual node normal flow, plant volume basis/feed coverage and workbook event vintage before treating the conditional case as a full national estimate.</li>
<li>Retain standalone effects separately from joint allocations, and explicit exclusions for relative recoveries or invalid absolute capacities. Review the limited evaluation design before adoption.</li></ul>
<p><a href="verification.json">Verification receipt</a> · <a href="safety-after.json">Preservation receipt</a> · <a href="sources.json">Evidence provenance</a>. Offline interactive charts support hover, zoom/reset and legend toggles. No browser rendering check was performed; final visual inspection belongs to the user.</p>
</main><script>const figures={data};for(const [id,f] of Object.entries(figures)){{Plotly.newPlot(id,f.data,f.layout,{{responsive:true,displaylogo:false,modeBarButtonsToRemove:['toImage','select2d','lasso2d']}});}}document.querySelectorAll('details').forEach(d=>d.addEventListener('toggle',()=>{{if(d.open){{d.querySelectorAll('.plot').forEach(p=>Plotly.Plots.resize(p));}}}}));</script></body></html>"""


def run():
    r=read(OUT/"results.json")
    specs=figures(r)
    (OUT/"review.md").write_text(markdown(r),encoding="utf-8")
    (OUT/"report.html").write_text(html_report(r,specs),encoding="utf-8")
    inputs=["results.json","current-event-records.json","event-extent-records.json","monthly-field-actuals.json","historical-event-records.json","workbook.json","sources.json","manifest.json"]
    save("sources.json",{"parent_run":str(BASE.relative_to(ROOT)),"no_refresh":True,"inputs":[{"path":"../"+BASE.name+"/"+name,"sha256":sha(BASE/name)} for name in inputs],
        "additional_existing_evidence":[{"path":str((ROOT/"norway/field_knowledge.json").relative_to(ROOT)),"sha256":sha(ROOT/"norway/field_knowledge.json"),"use":"EXT01 Aasta Hansteen regime context"}],
        "workbook_registration":read(BASE/"workbook.json")["registration"]})
    print(json.dumps({"output":str(OUT.relative_to(ROOT)),"charts":list(specs)},indent=2))


if __name__=="__main__":run()
