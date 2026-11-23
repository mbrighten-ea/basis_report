"""Generate both pilot reports and evidence tables from the pinned calculation."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
from html import escape
from pathlib import Path
import json
import statistics

from norway.analysis.maintenance_impact_pilot import OUT, ROOT, read, write, digest


SOURCES = [
    ("Gassco publication principles", "https://gassco.eu/wp-content/uploads/2023/04/principles-for-publication_rev-01.12.2020.pdf", "Field notices concern entry nodes, potentially several fields. Technical capacity is sustained normal availability; plant/upstream outages are coordinated. Routing and linepack can delay delivery responses (pp. 1–3)."),
    ("Gassco Nyhamna", "https://gassco.eu/en/prosessanlegg/nyhamna/", "Design export capacity 84 mcm/d; Polarled supplies the processing plant. This differs from the current UMM operational ceiling 79.8."),
    ("Shell Nyhamna", "https://www.shell.no/var-virksomhet/drift-og-prosjekter/nyhamna.html", "Names Ormen Lange, Aasta Hansteen and Dvalin as feeds; design capacity 84 mcm/d."),
    ("Norwegian Petroleum Visund", "https://www.norskpetroleum.no/en/facts/field/visund/", "Gas reaches Kollsnes through the Kvitebjørn gas pipeline; injection ended in 2021."),
    ("Norwegian Petroleum Ormen Lange", "https://www.norskpetroleum.no/en/facts/field/ormen-lange/", "Nyhamna processing and Langeled export through Sleipner to Easington; compression began in 2025, changing historical comparability."),
    ("Gassco Kollsnes", "https://gassco.eu/en/prosessanlegg/kollsnes/", "Processes Troll, Fram, Kvitebjørn and Visund. Page lists differing capacity figures; no exact current Kollsnes ceiling is inferred here."),
    ("Equinor Kårstø", "https://www.equinor.com/energy/karsto", "Rich-gas processing about 98 mcm/d, connected to Åsgard Transport and Statpipe; rich-gas inlet and dry-gas export are different scopes."),
    ("Shell June 2023 shutdown update", "https://www.shell.no/nyheter-og-media/nyhetsoversikt-artikler-og-nyhetsarkiv/2023/shell-har-gjenopptatt-arbeidet-med-revisjonsstansen-pa-nyhamna.html", "Confirms the planned Nyhamna shutdown, June 12 cooling-system hydrogen incident and June 22 resumption of work."),
    ("National Gas February 2023 consultation", "https://www.nationalgas.com/sites/default/files/documents/Consultation%20Cover%20Letter%20Feb%202023.pdf", "p. 3 originally schedules Nyhamna May 19–June 9, technical 79.8 and available zero. The later extension was not known in February. Also illustrates St Fergus achieved deliveries far below technical capacity."),
]


def number(value, precision=6):
    return "Not established" if value is None else f"{value:.{precision}f}"


def md_table(headers, rows):
    def safe(v):
        return str(v).replace("|", "\\|").replace("\n", " ")
    return "\n".join(["| " + " | ".join(headers) + " |", "|"+"---|"*len(headers)] +
                     ["| " + " | ".join(safe(v) for v in row) + " |" for row in rows])


def html_table(headers, rows):
    return '<div class="table-scroll"><table><thead><tr>'+''.join('<th>'+escape(str(v))+'</th>' for v in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+escape(str(v))+'</td>' for v in row)+'</tr>' for row in rows)+'</tbody></table></div>'


def csv_file(name, rows):
    if not rows:
        return
    fields=list(dict.fromkeys(k for row in rows for k in row))
    with (OUT/name).open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in row.items()})


def export_tables(r,w):
    csv_file("event-inventory.csv",r["inventory"])
    csv_file("asset-reconciliation.csv",r["asset_reconciliation"])
    csv_file("workbook-deductions.csv",r["workbook_effects"])
    csv_file("workbook-source-inputs.csv",[v for v in w["embedded"] if v["asset"]])
    csv_file("case-accounting.csv",r["selected_cases"])
    csv_file("baseline-comparison.csv",r["baseline_comparison"])
    csv_file("sensitivity.csv",r["sensitivity"])
    csv_file("nyhamna-feed-proxy.csv",[{"month":m,"marketed_feed_proxy_mcm_d":v} for m,v in r["nyhamna_feed_proxy"]["monthly_rates"].items()])
    daily=[]
    a=r["accounting"]
    for d in r["selected_daily_loss"]:
        row={"date":d,"period":"elapsed" if d<=r["as_of_observations"] else "remaining",
            "actual_national_mcm_d":r["actual_daily"].get(d),
            "selected_signed_K":-r["selected_daily_loss"][d],
            "workbook_selected_raw_deduction_schedule_proxy":r["embedded_selected_daily_loss"][d],
            "fixed80_selected_loss":r["fixed_selected_daily_loss"][d],
            "remaining_expected_rate_partial":r["actual_mtd"]-r["K_elapsed"]-r["selected_daily_loss"][d] if d>r["as_of_observations"] else None}
        for c in r["selected_cases"]:
            row[c["asset"]+"_loss"]=r["profiles"][c["asset"]][d]
        row["Nyhamna_available_capacity"]=r["ceilings"]["Nyhamna"]-r["capacity_profiles"]["Nyhamna"][d]
        row["Nyhamna_surviving_feed_proxy"]=sum(r["throughput_assumptions"][s] for s in ["Ormen Lange","Aasta Hansteen","Dvalin"])-r["profiles"]["Ormen Lange"][d]-r["profiles"]["Dvalin"][d]
        daily.append(row)
    csv_file("daily-accounting.csv",daily)
    sources=[{"title":title,"url":url,"claim":claim,"checked_on":"2026-11-16","evidence_type":"Primary public reference, opened during this research"} for title,url,claim in SOURCES]
    for filename in ["current-event-records.json","event-extent-records.json","current-model-profiles.json","current-actuals.json","monthly-field-actuals.json","historical-event-records.json"]:
        capture=read(OUT/filename)
        records=capture["records"]
        if isinstance(records,dict): records=list(records.values())
        for rec in records:
            points=rec.get("points",{})
            sources.append({"title":filename,"sid":rec["sid"],"unit":rec.get("fields",{}).get("unit"),"frequency":rec.get("fields",{}).get("frequency"),"cutoff":capture.get("cutoff"),"retrieved_at":capture.get("retrieved_at"),"first":min(points,default=None),"last":max(points,default=None),"points":len(points),"evidence_type":"Captured provider/model series"})
    write("sources.json",sources)
    return daily


def figures(r,w,daily):
    import plotly.graph_objects as go
    from plotly.offline import get_plotlyjs
    figs={}
    colors={"Visund":"#AC0B3D","Ormen Lange":"#50729F","Dvalin":"#7AA64E","Nyhamna additional after field constraints":"#A255B3"}
    fig=go.Figure()
    for row in r["selected_cases"]:
        asset=row["asset"]
        fig.add_trace(go.Scatter(x=list(r["profiles"][asset]),y=list(r["profiles"][asset].values()),name=asset,stackgroup="physical",line={"color":colors[asset]},hovertemplate="%{x}<br>%{y:.3f} mcm/d<extra>%{fullData.name}</extra>"))
    fig.add_trace(go.Scatter(x=list(r["fixed_selected_daily_loss"]),y=list(r["fixed_selected_daily_loss"].values()),name="Fixed 80% comparator; overlap netted",line={"color":"#0A1728","dash":"dash"}))
    fig.add_trace(go.Scatter(x=list(r["selected_daily_loss"]),y=[0]*r["D"],name="Zero loss comparator",line={"color":"#707B88","dash":"dot"}))
    fig.add_vline(x="2026-11-15T12:00:00",line_dash="dot",line_color="#707B88")
    fig.update_layout(title="Selected estimated losses: elapsed and remaining November",yaxis_title="Production loss, mcm/d",height=390)
    figs["daily-loss"]=fig

    fig=go.Figure()
    nonzero=[e for e in w["embedded"] if e["asset"] and e["value"]]
    effects={e["field"]:-e["embedded_HN_effect"] for e in r["workbook_effects"]}
    names=[e["asset"].title() for e in nonzero]
    fig.add_trace(go.Bar(y=names,x=[e["value"] for e in nonzero],name="Workbook source input",orientation="h",marker_color="#AFBBC8"))
    fig.add_trace(go.Bar(y=names,x=[effects.get(e["asset"]) for e in nonzero],name="Traced reduction in HN",orientation="h",marker_color="#AC0B3D"))
    fig.update_layout(title="Excel already reduces November production for maintenance",xaxis_title="Monthly-average mcm/d",barmode="group",height=390,yaxis={"autorange":"reversed"})
    figs["workbook"]=fig

    import pandas as pd
    fig=go.Figure()
    shown=set()
    for e in sorted(r["inventory"],key=lambda e:(e["asset"],e["start_utc"])):
        start=max(pd.Timestamp(e["start_utc"]),pd.Timestamp("2026-11-01",tz="Europe/Oslo").tz_convert("UTC"))
        end=min(pd.Timestamp(e["end_exclusive_utc"]),pd.Timestamp("2026-12-01",tz="Europe/Oslo").tz_convert("UTC"))
        label=e["asset"]+" · "+e["event_id"]
        kind=e["metadata"]["type_of_unavailability"]
        fig.add_trace(go.Scatter(x=[start.tz_convert("Europe/Oslo").tz_localize(None).isoformat(),end.tz_convert("Europe/Oslo").tz_localize(None).isoformat()],y=[label,label],mode="lines",name=kind,legendgroup=kind,showlegend=kind not in shown,line={"width":8,"color":"#50729F" if kind=="Planned" else "#AC0B3D"},text=[f"{e['event_id']} · {kind}<br>Peak unavailable {e['unavailable_peak']:.3g} mcm/d<br>Published {e['published_at']}"]*2,hovertemplate="%{text}<br>%{x}<extra></extra>"))
        shown.add(kind)
    fig.update_layout(title="All positive November restrictions, as captured 16 November",height=720,xaxis={"title":"Oslo calendar time; clipped to November","type":"date","range":["2026-11-01","2026-12-01"]},yaxis={"autorange":"reversed"},margin={"l":190})
    figs["schedule"]=fig

    fig=go.Figure()
    for key,label,color,dash in [("Nyhamna_available_capacity","Available plant capacity","#0A1728","dash"),("Nyhamna_surviving_feed_proxy","Feed after field restrictions","#50729F","solid")]:
        fig.add_trace(go.Scatter(x=[v["date"] for v in daily],y=[v[key] for v in daily],name=label,line={"color":color,"dash":dash}))
    fig.add_hline(y=sum(r["throughput_assumptions"][a] for a in ["Ormen Lange","Aasta Hansteen","Dvalin"]),line_dash="dot",annotation_text="Unrestricted feed assumption",annotation_position="top right")
    fig.update_layout(title="Nyhamna capacity remains above the selected feed assumption",yaxis_title="mcm/d; conditional comparable scope",height=310,yaxis={"rangemode":"tozero"})
    figs["nyhamna"]=fig

    fig=go.Figure(go.Waterfall(x=["MTD minus Excel","Visund timing","Ormen timing","Dvalin timing","Nyhamna extra","Partial residual"],measure=["absolute","relative","relative","relative","relative","total"],y=[r["current_deviation"]]+[v["delta_known"] for v in r["selected_cases"]]+[0],text=[f"{r['current_deviation']:+.3f}"]+[f"{v['delta_known']:+.3f}" for v in r["selected_cases"]]+[f"{r['selected_residual_before_unknown_and_fields']:+.3f}"],textposition="outside",decreasing={"marker":{"color":"#AC0B3D"}},increasing={"marker":{"color":"#7AA64E"}},totals={"marker":{"color":"#50729F"}}))
    fig.update_layout(title="Research accounting bridge: selected cases only",yaxis_title="Full-month-average contribution, mcm/d",height=340,showlegend=False)
    figs["bridge"]=fig

    h=r["historical_worked_case"]
    fig=go.Figure(go.Bar(x=["Zero loss","Fixed 80% plant capacity","Field/plant network"],y=[h["zero_loss"],h["fixed_80_percent_loss"],h["network_loss"]],marker_color=["#AFBBC8","#50729F","#AC0B3D"],text=[f"{v:.3g}" for v in [h["zero_loss"],h["fixed_80_percent_loss"],h["network_loss"]]],textposition="outside"))
    fig.add_hline(y=h["observed_deficit"],line_dash="dash",annotation_text="Observed feed deficit vs prior-rate proxy",annotation_position="bottom right")
    fig.update_layout(title="June 2023 full shutdown: a retrospective physical check",yaxis_title="Monthly-average loss, mcm/d",height=330,showlegend=False)
    figs["history"]=fig

    for fig in figs.values():
        fig.update_layout(template="plotly_white",font={"family":"Segoe UI, Arial, sans-serif","size":13,"color":"#0A1728"},paper_bgcolor="white",plot_bgcolor="white",margin={"t":58,"b":60,"r":25},legend={"orientation":"h","y":-0.21},hovermode="closest")
    (OUT/"plotly.min.js").write_text(get_plotlyjs(),encoding="utf-8")
    write("figures.json",{name:json.loads(fig.to_json()) for name,fig in figs.items()})
    return figs


def markdown(r,w):
    a=r["accounting"]
    h=r["historical_worked_case"]
    capture=read(OUT/"current-event-records.json")
    workbook=w["registration"]["sources"]["production"]
    parts=[f"""# Norwegian known-maintenance impact: evidence and feasibility

Research milestone, 16 November 2026. **Awaiting methodological review; no production implementation.**

## Findings and decision

The selected Visund–Nyhamna network cases imply **{r['selected_delta_known']:+.6f} mcm/d** of full-month change from current MTD continuation. National MTD through **{r['as_of_observations']}** is **{r['actual_mtd']:.6f} mcm/d**, versus unchanged workbook HN466 **{r['workbook_forecast']:.6f}**. Applying only those selected known effects yields **{r['selected_monthly_outlook_before_unknown']:.6f}**, or **{r['selected_residual_before_unknown_and_fields']:+.6f} mcm/d** above Excel. This is a **partial unexplained difference**, before the remaining known-event inventory, future unannounced maintenance and analyst field changes. It is not a national forecast recommendation.

Excel already embeds **{-sum(v['embedded_HN_effect'] for v in r['workbook_effects']):.6f} mcm/d** of reductions through the mapped direct fields and Troll regression. Nyhamna's separate **16.665 mcm/d source input is not an established additional HN deduction** and must not be added again. The zero dashboard bar is an unapplied extra gas adjustment with unresolved physical inputs, not evidence that maintenance is absent.

The practical hierarchy is feasible: observed comparable response → network-constrained throughput → historically supported utilisation → explicit capacity-share fallback. The pilot supports conditional physical accounting and highlights failures of a universal fixed conversion. It **does not establish an accuracy improvement**. Broad 2024–25 event scoring is blocked by concrete capacity-record defects; the clean 2023 field comparison screen yields no eligible comparisons. No 2026 outcome is scored or used for parameter fitting.

**Recommended next decision:** review the counterfactual-throughput assumptions, treatment of entry-node versus field scope, serial overlaps and workbook event linkage. Keep this research separate from the accepted forecast workflow until approved. Do not implement automatic loading or alter the production waterfall from this result.

## 1. Test, purpose and existing baseline

The question is how scheduled known losses and recoveries change production from current MTD pace over the rest of the month, and how much of the resulting difference from Excel remains unexplained. The hypothesis is that capacity loss should be screened against normal throughput and shared constraints before accounting, rather than automatically ignored or multiplied by a universal percentage. Success at this exploratory milestone means an interpretable, reproducible selected-event estimate and a numerical fallback design; promotion requires adequate evidence of scope, timing and comparative performance.

The current checkpoint is described in `norway/README.md` and `docs/norwegian-review.md` (30 October restart and 10 November preservation checkpoint), with `docs/NORWAY_DASHBOARD_SPEC.md` authoritative for the MTD review. The current code additionally contains workbook-calendar accounting; this experiment changes none of it and uses the task's explicit MTD-continuation equation. It does not invent a daily Excel production forecast.

Read-only adapters reused: `maintenance.field_deductions`, `maintenance.model_value`, `maintenance.event_daily`, `maintenance.read_many`, `site_impacts.triplets`, `production.downstream`, and maintenance paths from `workbook_calendar.reconstruct`. Its reconstructed national/daily field forecasts are discarded. The research script is not imported by the application. SQLite baseline access used `mode=ro`; `maintenance.analyse(live=False)` ran with cached reads patched to fail to prevent writes.

### Pinned workbook and forecast trace

- Current registered equivalent: **Norwegian production model.xlsx**, registration `{w['registration']['id']}` at `{w['registration']['registered_at']}`.
- Production SHA256 `{workbook['sha256']}`; snapshot `../.state/snapshots/{workbook['sha256']}.xlsx`; parsed cache `../.state/parsed/{workbook['sha256']}-ooxml-1.json`.
- November 2026: `Production mcm_d` row **466**, `maintenance` row **97**. HN is the production forecast; HP is an actual cache. No formulas, cached values or snapshots were modified.
- Aggregate recalculation reproduces all checked aggregate cells to 1e-8 with cached field/source boundaries. Removing only the mapped maintenance paths in memory gives HN **{r['workbook_without_mapped_maintenance']:.6f}**, retaining all other field/manual assumptions. This sensitivity is not a proposed forecast.

"""]
    parts.append(md_table(["Cell on Production mcm_d","Original formula"],r["workbook_aggregate_formulas"].items()))
    parts.append("""

HN deliberately preserves the workbook's excluded fields and duplicate EB subtraction. A field deduction cannot be summed nationally without its downstream sensitivity: Martin Linge, for example, is excluded by HN. The monthly production volume is HM = HN × calendar days / 1000, in bcm.

### All field-level deduction paths

Amounts below are monthly-average mcm/d. Signed HN effects are negative for deductions. Zero rows are retained to identify all direct deduction columns. Net formulas, gross values, manual offsets, active INDEX/IF branches and exact deduction formulas are in `workbook-deductions.csv` and `workbook.json`.

""")
    parts.append(md_table(["Field","Maintenance source","Deduction/helper cell","Net field cell","Input deduction","Signed HN effect"],[[v["field"],v["source_cell"],v["deduction_cell"],v["net_cell"],number(v["effective_deduction_mcm_d"]),number(v["embedded_HN_effect"])] for v in r["workbook_effects"]]))
    parts.append("""

There are sixteen direct MAX(gross−deduction,0) paths and one quantified indirect Troll regression. Gullfaks' maintenance source feeds the Gullfaks Sør AN/AO path; the separate AM field has no active external helper formula. `maintenance!B26:U26` supplies the named source headers; V:Z are blank.

Troll follows `maintenance!B97` → `regression_Troll inputs!D75` → `I75=$L$42+$L$43*C75+$L$44*D75` → `Production mcm_d!L466=(INDEX(...)+2)+2` → HB → HG → HN. The active coefficient is **−0.9712455161192679**, giving a **−2.376314 mcm/d** HN effect for the 2.446667 input. Regression coefficients and both +2 manual terms remain intact.

Ormen Lange uses BJ466's active `Y+1 maintenance_additions!EB27:ES39` INDEX branch, rather than simply reading the ordinary maintenance row; its reproduced current deduction is 6. The alternative historic-average branches in several field formulas use 0.5 or 0.4 factors in later horizons. These are existing workbook rules, not a known-outage conversion approved by this study.

### Processing-facility source columns

""")
    parts.append(md_table(["Facility","Source column/cell","Current input","HN interpretation"],[[e["asset"],e["cell"],number(e["value"]),"No separate additive active HN deduction established"] for e in w["embedded"] if e["asset"] in ["KOLLSNES","NYHAMNA","KARSTO"]]))
    parts.append("""

Facility records are source assumptions, not extra independent production streams. Kollsnes' helper is not the active Troll regression input. Nyhamna T97 must not be added to the upstream Ormen/Dvalin deductions. This audit establishes the mapped paths, not a complete independent recalculation of every workbook regression and source model.

### Why the known contribution currently displays zero

`site_impacts.operating_valid` requires comparable capacity/throughput, reconciled baseline, routing and physical overlap before authorising a gas deduction. `known_maintenance.annotate` and `maintenance_cases` retain **None for unknown effects** while applied bookkeeping can be **0**. In the current saved dashboard baseline the known event case is `quantified=false`, `full_month_change_mcm_d=null`, `applied_full_month_change_mcm_d=0`. It has not inferred zero physical loss. See `current-dashboard-baseline.json`.

That saved run was generated 16 November using the current workbook but observations only through **6 November**, MTD 326.776667. The research uses freshly captured actuals through **15 November**, MTD 328.428667; the Nov6 observation is revised in the new capture. These are different actual vintages/windows, not a forecast revision.

Future-unplanned maintenance remains separate: `maintenance_forecast` estimates additional capacity revisions/new unplanned families from historical samples, with asset envelopes and origin/outcome metadata rules. `forecast.standard_maintenance` selects verified headroom, historical replay or validated response if available, otherwise the configured provisional loss share (50%) when supported. This pilot neither reruns nor changes it and applies no stale Nov6 allowance to the Nov15 horizon. Existing field scenarios remain signed monthly net field changes passed through HN; none are selected, balanced or changed here.

## 2. Known-outage inventory and workbook reconciliation

""")
    parts.append(f"Current Gassco capture cutoff `{capture['cutoff']}` UTC; retrieved `{capture['retrieved_at']}`. The 75 source capacity records form 25 matched C/A/U triplets; 24 contain positive November outage hours. The remaining event 2026-136 has zero unavailable capacity in November and is excluded from the positive inventory, not assigned an unknown zero. All current triplets pass units, time alignment, publication cutoff, non-negativity and C−A−U checks. Planned and already-announced unplanned notices are both known.\n\n")
    parts.append("Full notice IDs, classification, reason, revision, publication vintage, inferred source-interval start/end, capacities, workbook references and overlapping notices are in `event-inventory.csv`. `event-extent-records.json` preserves full captured schedules, including dates outside November. Timestamps below are **UTC**, exclusive end = final nonzero hourly label + one hour, following the established adapter. These are inferred data intervals, not claimed exact copies of the original notice start/end text. The provider calls the series frequency daily, but supplies subdaily hourly intervals; summing the point values as daily losses would be wrong.\n\n")
    parts.append(md_table(["Asset · event","Type / revision","Start → exclusive end, UTC","Notice vintage","C / peak U","Excel cell / asset input","Isolated loss estimate¹"],[[e["asset"]+" · "+e["event_id"],e["metadata"]["type_of_unavailability"]+" / "+str(e["revision"]),e["start_utc"]+" → "+e["end_exclusive_utc"],e["published_at"],f"{e['technical_peak']:g} / {e['unavailable_peak']:g}",(e["workbook_source_cell"] or "No dedicated column")+" / "+number(e["embedded_asset_deduction"],3),number(e["isolated_monthly_estimate_not_additive"])] for e in sorted(r["inventory"],key=lambda e:(e["asset"],e["start_utc"]))]))
    parts.append("""

¹ Monthly-average mcm/d, conditional and **not additive across notices**. Selected fields use their stated throughput; Nyhamna uses additional network loss, zero under that assumption. Other notices have an explicit **0.8 × isolated unavailable capacity** fallback scenario. This is an unfitted comparator, not an accepted empirical gas-loss coefficient. No positive unquantified notice silently becomes zero.

Monthly source inputs do not contain event IDs or notice vintages. A matching asset amount and source timing supports schedule compatibility, not proof of event-specific inclusion. The dated `current-model-profiles.json` capture is a model-source schedule proxy; agreement with the monthly cached cell does not establish the workbook's historical notice cutoff. A current notice published before workbook registration can still be absent from its data refresh.

### Asset-level schedule check and remaining fallback scenarios

""")
    parts.append(md_table(["Asset","Excel input","Current merged capacity loss","Schedule check","Estimated gas loss / scenario","Scope"],[[v["asset"],number(v["workbook_input"]),number(v["merged_capacity_loss_monthly"]),"Compatible" if v["schedule_matches"] else "Differs / absent",number(v["estimate_monthly_loss"]),v["estimate_basis"]] for v in r["asset_reconciliation"]]))
    parts.append("""

The merged capacity envelope uses **C-star = maximum technical capacity among positive current notices for that asset; A(t) = minimum active available capacity; U-star(t)=C-star−A(t)**. Technical capacity can already reflect another restriction. This is a transparent pilot interpretation; it requires node-scope review before nationwide use. It explains why raw notice U values and workbook amounts need not equal the merged envelope.

- **Ormen Lange, Dvalin and Nyhamna:** current asset timing is compatible with the captured model-source profiles. Ormen's standing 6 mcm/d restriction lasts throughout November; Dvalin is a one-day shutdown beginning 24 November. No event-specific original workbook vintage is proven.
- **Visund:** Excel R97 is 11.597500, whereas interval-netted current capacity loss is 11.584373. The 0.013127 difference is a short overlap between minute-offset hourly notice intervals; the source proxy should not be promoted to exact physical timing. Full shutdown remains scheduled through month end, including notice 2026-367.
- **Troll:** the merged envelope is 2.593889 versus Excel input 2.446667. The difference 0.147222 equals the monthly raw capacity of 2026-372, published 15 November. Its C126/A120.7 is evaluated alongside C137.3/A126 on 2026-368. This is evidence of a schedule discrepancy under the merged-availability assumption, not proof of a 0.147222 production revision. Troll is outside the quantified selected physical total.
- **Oseberg and Åsgard:** technical capacities differ between notices. Treating C-star as a common ceiling raises the merged envelope relative to the model input. It is not established that those differences are missed independent outages; scope/inherited restrictions must be reconciled. Do not call all these differences new Excel omissions.
- **Njord and St Fergus:** no dedicated source column is mapped. They may be represented in other operating/routing assumptions. St Fergus is a delivery terminal, potentially sharing upstream Norwegian gas; its capacity loss cannot be added to field production effects.

For the remaining inventory, the proposed fallback design is an explicit same-node capacity-share scenario with **lower 0, central 0.8 × U-star, upper U-star** until normal throughput is supported. The endpoints are assumption sensitivities, not confidence intervals or universal physical bounds when node scope is wrong. The 80% factor is the task's simple fixed-utilisation comparator, chosen for illustration without fitting, and is not the future-unplanned 50% assumption. Net same-asset intervals first; apply connected plants/routes after upstream losses. Never sum the event table or the asset fallback rows into a national forecast while routing/scope remains unresolved.

## 3. Physical throughput, routing and selected estimates

Gassco defines field assets as entry nodes that can cover several fields/licences. The NPD marketed-gas field series, workbook field rate and UMM node therefore have potentially different scopes. Public routes support the selected network, but do not establish a complete engineering flow model. No unverified alternative processing or rerouting relief is assumed.

| Selected scope | Confirmed connection | Treatment |
|---|---|---|
| Visund | Kvitebjørn gas pipeline → Kollsnes | Constrain its assumed production by available Visund-node capacity; no simultaneous Kollsnes restriction in current inventory. |
| Ormen Lange | Nyhamna → Langeled → Sleipner → Easington | Field restriction first; shared Nyhamna limit second. |
| Aasta Hansteen, Dvalin | Polarled / Nyhamna feed system | Included in feed sum; Dvalin shutdown counted before plant constraint. |
| Kollsnes / Kårstø / St Fergus | Multi-field processing / transport / terminal nodes | No verified substitute route capacity is invented; non-selected scope remains conditional. |

### Capacities, observed utilisation and counterfactual assumptions

""")
    parts.append(md_table(["Asset","Current event C","Workbook gross Q₀ assumption","Recent reported median","2023–25 achieved p95","Achieved max"],[[asset,number(v["rated_event_capacity"]),number(v["workbook_no_maintenance_rate"]),number(v["recent_median"]),number(v["all_2023_2025_achieved_p95"]),number(v["all_2023_2025_achieved_max"])] for asset,v in r["utilization"].items()]))
    plant=r["nyhamna_feed_proxy"]
    parts.append(f"\nFor Nyhamna, the sum of the three NPD marketed-gas feed series achieved a 2023–25 monthly p95 of **{plant['achieved_2023_2025_p95']:.6f} mcm/d** and maximum **{plant['achieved_2023_2025_max']:.6f}**. June–August 2026 feed proxies are {', '.join(number(v) for v in plant['recent_reported_rates'])}, median **{plant['recent_median']:.6f}**. This is marketed feed output, not measured plant inlet throughput or clean normal utilisation; the p95 is about {100*plant['achieved_2023_2025_p95']/79.8:.1f}% of current UMM capacity and the recent median {100*plant['recent_median']/79.8:.1f}%, conditionally on comparable scope. It supports the physical scale of the non-binding illustration without proving its current counterfactual. See `nyhamna-feed-proxy.csv`.\n")
    parts.append("""

NPD monthly marketed natural gas is in bcm; conversion is **1000 × bcm / actual calendar days**. The latest captured monthly field observations are **August 2026**, acceptable for descriptive historical context but stale for current daily unconstrained-throughput inference. Recent means here are June–August 2026. Visund rates are 12.319233, 13.412226, 12.492258; Ormen 22.448000, 16.430581, 14.789194. They contain outages. June–August Ormen is already restricted, so its median is not an observed normal unconstrained rate.

Achieved p95/max are empirical monthly production, not design ratings or clean normal capacity. They exceed current UMM C for both fields, demonstrating time/node/definition differences. Ormen's 2025 compression change also limits historical comparability. The current workbook gross rates are **declared counterfactual assumptions**, not promoted to observed throughput. Those assumptions imply 99.3% of current event capacity for Visund and 97.9% for Ormen; recent reported medians are 94.6% and 71.7%, respectively, but include restrictions and potentially different scope. No verified current normal utilisation is established by those ratios. Aasta Hansteen 16.120328 and Dvalin 8.191796 complete the Nyhamna assumed feed sum; Dvalin is materially above recent reported field production, another reason this is conditional.

Nyhamna's public design export rating is **84 mcm/d**. Current operational UMM C is **79.8**; restricted available capacity reaches **60**. The selected gross feed sum is **46.732602**. Ormen's restriction reduces it to approximately **41.212124**, with a further temporary Dvalin reduction. Since surviving feed remains below plant availability, **additional Nyhamna loss = 0** under these assumptions. This is a calculated non-binding result, not a missing-value default. No current measured Nyhamna throughput series was found by the targeted Gassco source discovery; no evidence of spare alternative routing is assumed.

### Actual interval calculation

For an isolated selected field with assumed unrestricted production Q₀ and current common scope ceiling C-star:

```text
Q_without = min(Q₀, C*)
Q_with(t) = min(Q_without, A(t))
L_field(t) = max(0, Q_without − A(t))
L_Nyhamna_extra(t) = max(0, Σ surviving field feeds(t) − A_Nyhamna(t))
L_selected(t) = L_Visund + L_Ormen + L_Dvalin + L_Nyhamna_extra
K(t) = −L_selected(t)
```

All active notices are combined at atomic interval boundaries before averaging, including different minute offsets. Hourly intervals are clipped and duration-weighted into Europe/Oslo calendar days; DST day lengths are respected. Independent selected gas paths are then added. Plant-only and isolated event calculations are retained only as diagnostics. Overlapping full Visund shutdown notices cannot lose the same gas twice; an Ormen shutdown cannot be added again as a full Nyhamna loss.

Real example: Ormen C22.9 − U6 = A16.9. With Q₀22.420477821, estimated loss is **5.520477821**, not 6 or 50% of 6. That restriction is constant throughout November, so its full-month physical loss is nonzero while its change from elapsed MTD to remaining days is zero. Visund's full shutdown loses its assumed Q₀13.112 rather than event technical C13.2. Dvalin's one-day shutdown loses assumed Q₀8.191795932 for the exposed intervals, not a universal share of U8.4.

The hierarchy tested here selects network/throughput assumptions because comparable isolated observed event responses are unavailable. Historical utilisation supplies a sensitivity, rather than an invalid current calibration; explicit capacity-share scenarios cover the remaining notices. All tiers retain method, assumptions and coverage status.

## 4. Daily production accounting and Excel comparison

There are D=30 calendar days, E=15 complete elapsed days and R=15 remaining days. Loss-positive L becomes signed production effect K=−L. Let K_E and K_R be average signed effects in each period. Holding all other operating conditions at MTD continuation:

```text
Δknown = (R/D) × (K_R − K_E)
Remaining expected national rate = M − K_E + K_R
Partial monthly outlook = M + Δknown
Partial residual versus Excel = M + Δknown − F
```

""")
    parts.append(md_table(["Case","K elapsed","K remaining","Full-month Δknown","Full-month loss","Embedded workbook loss"],[[v["asset"],number(v["K_elapsed"]),number(v["K_remaining"]),number(v["delta_known"]),number(v["monthly_loss"]),number(v["embedded_monthly_loss"])] for v in r["selected_cases"]]))
    parts.append(f"""

Total K_E = **{r['K_elapsed']:.9f}**, K_R = **{r['K_remaining']:.9f}**. Thus 15/30 × ({r['K_remaining']:.9f} − ({r['K_elapsed']:.9f})) = **{r['selected_delta_known']:+.9f} mcm/d**. The remaining expected rate for selected effects is **{r['actual_mtd']-r['K_elapsed']+r['K_remaining']:.9f}**. Combined with actual elapsed volume it yields the same partial month **{r['selected_monthly_outlook_before_unknown']:.9f}**. `daily-accounting.csv` contains each day's component losses, actual observations, source schedule proxy and partial forward rate; no daily Excel forecast is present.

### Equivalent workbook-relative decomposition — an alternative view

For selected embedded effects K_X and estimated physical full-month effect K=(E K_E+R K_R)/D:

```text
G_X = F − K_X                         workbook excluding only selected deductions
G_E = M − K_E                         MTD excluding estimated selected elapsed losses
Partial residual = (G_E−G_X) + (K−K_X)
                 = M + Δknown − F
```

""")
    parts.append(md_table(["Quantity","mcm/d","Meaning"],[["K_X",number(a["embedded_K_X"]),"Signed selected effects already in Excel"],["K",number(a["physical_K"]),"Signed estimated selected physical effect"],["G_X",number(a["workbook_without_selected_deductions"]),"Workbook without only selected field deductions"],["G_E",number(a["MTD_without_selected_loss"]),"MTD without estimated selected elapsed loss"],["G_E−G_X",number(a["other_operating_gap"]),"All other operating differences; not wholly maintenance-free national output"],["K−K_X",number(a["physical_minus_workbook_effect"]),"Physical versus embedded selected maintenance difference"],["Sum",number(r["selected_residual_before_unknown_and_fields"]),"Same partial difference as MTD bridge"]]))
    parts.append("""

**Do not add the physical MTD bridge and the workbook-incremental effect.** The +0.577215 mcm/d maintenance difference is already represented in the +2.491442 residual; adding it again would double-count. K−K_X combines throughput conversion, interval overlap and any schedule difference, and is **not** uniquely an estimate of newly announced events. Exact new/revised-event attribution needs an event/vintage manifest at workbook ingestion. The asset schedule audit identifies what is compatible and what differs without inventing that manifest.

Excel clips monthly gross minus monthly deduction once. Averaging daily clipped estimates can produce a different result. The selected dated workbook deduction series are therefore used only as source-input timing proxies; K_X uses the actual monthly formula effect. No monthly field formula or additive manual term is replaced.

## 5. Baselines, evidence and sensitivity

All three current comparisons use the same selected physical scopes and dates. The fixed estimate is **0.8 × merged same-asset capacity loss**; within Nyhamna its total serial network loss is max(sum upstream field losses, 0.8 × plant capacity loss), so the plant's incremental effect is only the excess. Visund is added as an independent selected stream. This is an explicitly assumed simple comparator, not the existing 50% future-unplanned estimator.

""")
    parts.append(md_table(["Current selected method","Δknown from MTD","Partial residual vs Excel"],[[v["method"],number(v["delta_known"]),number(v["partial_residual"])] for v in r["baseline_comparison"]]))
    parts.append("""

The opposite signs arise because fixed 80% assumes a Nyhamna production loss that recovers late in the month, while selected throughput leaves the plant non-binding. Neither current method has a future observed November outcome for error scoring.

### June 2023 shared-facility shutdown check

Shell's incident update confirms the planned shutdown and delayed restart. February's published schedule originally ended June 9, so a full-June restriction could not have been known at that February origin. The archived event schedules used here are a later 2025-end snapshot, with revised NPD outcomes. This is **retrospective development evidence, not point-in-time or real-time validation**.

The counterfactual is the average of February and March 2023 production, before the shutdown, without fitting parameters:

""")
    parts.append(md_table(["Nyhamna feed","Prior-rate proxy mcm/d","Observed June mcm/d"],[[asset,number(rate),number(r["monthly_actual_rates"][asset.replace(" ","").upper()]["2023-06"])] for asset,rate in h["normal_rates"].items()]))
    parts.append(md_table(["Method / observation","Loss mcm/d","Estimate minus observed deficit"],[["Observed combined deficit",number(h["observed_deficit"]),"—"],["Zero-loss baseline",number(h["zero_loss"]),number(h["errors"]["zero"])],["Fixed 80% plant capacity",number(h["fixed_80_percent_loss"]),number(h["errors"]["fixed_80_percent"])],["Field + incremental plant network",number(h["network_loss"]),number(h["errors"]["network"])]]))
    parts.append("""

All three selected fields report zero marketed gas in June. The network estimate naturally removes their entire assumed feed sum, whereas fixed 80% of plant technical capacity exceeds that sum. The near-zero network error is largely a consequence of a whole-month full shutdown and zero observed output; it is not an independently learned response or a representative forecast accuracy result. NPD marketed output is also a saleable-gas proxy rather than measured daily plant throughput. Event delays, linepack and routing can make short-term exit deliveries a poor causal production target.

### Failed or unavailable historical evaluations

`historical-capacity-failures.json` records twelve 2024–25 capacity records with materially negative unavailable capacity (−4 to −13.5 mcm/d), and failed C−A−U identities for Nyhamna 2024-267 (11) and 2025-292-A (1). Recovery semantics may be involved, but are not established. No signs are repaired, checks relaxed or missing records filled with zero. Broad 2024–25 event error scoring stops at that blocker.

The narrower 2023 prespecified field test would compare an outage month's deficit with the mean of adjacent months only when both adjacent months' unavailable capacity was below 5% of current C. It yields **zero eligible comparisons**. Visund's standing 2021-334 restriction prevents clean adjacent months; Ormen's shutdown/overlap coverage similarly fails the comparison screen. Consequently all aggregate MAE, RMSE and bias entries are **null**, not zero. The single physical worked example is reported separately. 2026 is excluded from scoring and tuning; current 2026 inputs are descriptive only.

### Assumption sensitivity, not confidence intervals

""")
    parts.append(md_table(["Counterfactual case","Δknown","Partial residual","Nyhamna additional monthly loss"],[[v["case"],number(v["delta_known"]),number(v["partial_residual"]),number(v["Nyhamna_additional_monthly_loss"])] for v in r["sensitivity"]]))
    parts.append("""

The recent reported median case intentionally uses already-restricted output and understates unconstrained Ormen loss; it is a low sensitivity, not the preferred estimator. The p95 case caps historic achieved rates at current node C because uncapped values exceed it. These sensitivities do not cover unknown routing, node/field scope or future schedule revisions. Selected results are stable within the tested throughput choices, but the national coverage gap is more consequential than that narrow range.

## 6. Recommended smallest implementation design (proposal only)

Retain the existing Excel baseline, future-unplanned estimator, field scenario controls and six-component workflow. Add no new autonomous forecast component.

1. **Notice intervals:** event ID, revision, publication timestamp, asset/node ID, status, planned/unplanned classification, UTC interval, C/A/U and units, source SID/capture. Preserve notice identity separately from physical assets; keep known-at cutoff and estimate date separately.
2. **Physical node/feed map:** node ID, connected feeds and downstream plant/route, capacity basis and units, permitted alternative routes with evidence, overlap group and validity dates. Begin with Visund/Kollsnes and the Nyhamna feeds, not a speculative whole-system optimiser.
3. **Normal-flow assumptions:** node/feed, effective dates, Q₀ central/low/high, method tier, historical reference period, observed versus assumed status and analyst approval. Never silently set an unknown Q₀ or loss to zero. Historic p95 is a plausibility diagnostic until node scope is comparable.
4. **Workbook manifest:** immutable workbook hash/registration, month/row, maintenance source cells, actual active deduction paths and HN effects, plus event IDs/revisions if known. Existing workbooks without event manifests retain explicit compatibility/unproven statuses; use dated model-source profiles only as proxies.
5. **Daily impact result:** current and workbook-related signed effects, unique physical group, method/assumption version, overlap exclusions and completeness. Integrate at event boundaries, apply plant/route constraints to surviving flows, then aggregate daily/monthly once. Output K_E, K_R, Δknown and the alternative workbook decomposition; do not add both.

Prefer a comparable observed event response only when target scope, production/delivery lag and counterfactual match. Otherwise use the simple min-throughput model plus downstream constraint; use historical utilisation only after capacity scope checks. The final fallback must always emit a labelled numerical scenario with a sensitivity range and unresolved attribution, rather than suppressing the event. An unresolved downstream route may prevent a national total while preserving event-level scenarios.

Before operational adoption, resolve the concrete historical negative-capacity/identity failures with the source owner, reconcile Oseberg/Åsgard/Troll scopes and St Fergus overlaps, pin a workbook event vintage, and obtain genuinely comparable response evidence. Run development comparisons on pre-2026 data only; preserve the protected 2026 holdout. Any production method change requires methodological approval and a separate implementation task. This research ends here.

## 7. Provenance, reproduction and verification

""")
    parts.append(md_table(["Primary reference","Use"],[[f"[{title}]({url})",claim] for title,url,claim in SOURCES]))
    parts.append("""

`sources.json` lists exact SIDs, units, source coverage, capture dates and queries where present. `current-actuals.json` contains the established Gassco-scope Tracking measure, `teams\\natural_gas\\EU_dashboard\\norwegian_imports_actual`, and 15 completed labelled days in mcm per day. It is accepted for this MTD diagnostic through prior same-date Tracking reconciliation, not used as measured plant throughput. Its wider saleable-production boundary, gas-day start/timezone and publication policy remain unverified. Applying NPD/workbook field loss proxies to that national measure therefore additionally assumes comparable gas scope and no material timing shift. `monthly-field-actuals.json` preserves NPD bcm observations before conversion. The archive capture uses an end-2025 state, not each historical forecast-origin vintage. Public references were opened and checked during this research; they provide route/design context, not current measured throughput.

The authoritative computation is `norway/analysis/maintenance_impact_pilot.py`; `results.json` is its output. Presentation code `norway/analysis/maintenance_impact_report.py` consumes that result and produces both reports, CSVs and `figures.json`. Figures have local `plotly.min.js`, interactive hover, zoom/reset and legend toggles. No external chart asset is required.

Reproduce from the repository using the approved interpreter (all captures already pinned):

```powershell
& 'C:/Users/martell.brighten/Documents/repos/.envs/env1.0/python.exe' -B norway/analysis/maintenance_impact_pilot.py --calculate
& 'C:/Users/martell.brighten/Documents/repos/.envs/env1.0/python.exe' -B -m norway.analysis.maintenance_impact_report
& 'C:/Users/martell.brighten/Documents/repos/.envs/env1.0/python.exe' -B -m pytest norway/tests/test_maintenance_impact_pilot.py -q -p no:cacheprovider
```

The source workbook and parsed immutable cache must still be present at the recorded paths. The historical capacities intentionally retain invalid records and the exclusion receipt; they are not silently cleaned on replay. Collection flags are read-only source captures and are unnecessary for reproducing this pinned result. Do not rerun collection to overwrite the evidence vintage for a routine replay.

Focused checks cover partial intervals, full shutdowns, duplicate notices, inherited technical capacity, non-binding plant limits, upstream/plant overlap, DST day lengths, recovery signs, monthly accounting equivalence and saved input coverage. `verification.json` records executed results and direct report/figure/link checks. `manifest.json` records code/input/output hashes. `safety-after.json` compares protected workbook/code/index hashes with `safety-before.json`. Browser rendering and final visual acceptance are left to the user; no browser or screenshots were launched.

Git provenance: branch `research/norway-maintenance-impact-20261116`, base `c1416a14fceeee9944411be3be2ab0f9afaa4f60`; extensive pre-existing staged/unstaged/untracked work remains separate. No task staging, commit, push, dependency installation, live-state write or workbook modification was authorised or performed. The task-owned source/test files and this output directory are the restart point. No production implementation follows until methodological review.
""")
    (OUT/"review.md").write_text("\n".join(parts),encoding="utf-8")


def html_report(r,w,figs):
    import plotly.io as pio
    def chart(name):
        return pio.to_html(figs[name],full_html=False,include_plotlyjs=False,div_id=name,
            config={"responsive":True,"displaylogo":False,"modeBarButtonsToRemove":["lasso2d","select2d","toImage"]})
    a=r["accounting"]
    rows=[[v["method"],f"{v['delta_known']:+.3f}",f"{v['partial_residual']:+.3f}"] for v in r["baseline_comparison"]]
    inventory_rows=[[e["asset"],e["event_id"],e["metadata"]["type_of_unavailability"],e["start_in_month"]+" – "+e["end_in_month"],f"{e['unavailable_peak']:.3g}",e["workbook_source_cell"] or "Unmapped",f"{e['isolated_monthly_estimate_not_additive']:.3g}"] for e in sorted(r["inventory"],key=lambda e:(e["asset"],e["start_utc"]))]
    body=f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Norwegian maintenance impact · November 2026 pilot</title>
<style>body{{font:16px/1.5 'Segoe UI',Arial,sans-serif;color:#0A1728;background:#fff;margin:0}}main{{max-width:1160px;margin:auto;padding:25px 25px 55px}}h1{{font-size:29px;line-height:1.2;margin:8px 0 13px}}h2{{font-size:22px;margin:30px 0 10px}}h3{{font-size:17px;margin:18px 0 7px}}p{{max-width:1020px;margin:10px 0}}.context,small{{color:#536273}}.finding{{font-size:19px;max-width:1030px}}a{{color:#9B0A37}}.plotly-graph-div{{width:100%}}.table-scroll{{overflow-x:auto}}table{{border-collapse:collapse;font-size:14px;width:100%;margin:12px 0}}th,td{{border-bottom:1px solid #CDD4DB;padding:9px 11px;text-align:left;vertical-align:top}}th{{background:#F1F4F6}}.equation{{padding:12px 16px;background:#F1F4F6;font-size:17px}}details{{margin:13px 0;border-bottom:1px solid #CDD4DB;padding:9px 0}}summary{{cursor:pointer;font-weight:600}}.caption{{font-size:14px;color:#405165;margin:4px 0 20px}}ul{{padding-left:24px}}li{{margin:6px 0}}footer{{border-top:1px solid #CDD4DB;margin-top:30px;padding-top:15px;font-size:14px}}@media(max-width:650px){{main{{padding:17px 10px}}h1{{font-size:25px}}.finding{{font-size:17px}}}}</style><script src="plotly.min.js"></script></head><body><main>
<p class="context">Research milestone · November 2026 · actuals through 15 November · evidence captured 16 November</p>
<h1>Known maintenance changes the pace, even when Excel already includes it</h1>
<p class="finding">The selected Visund–Nyhamna cases imply a <strong>{-r['selected_delta_known']:.3g} mcm/d reduction</strong> from MTD continuation. That gives a partial month estimate of <strong>{r['selected_monthly_outlook_before_unknown']:.2f} mcm/d</strong>, still <strong>{r['selected_residual_before_unknown_and_fields']:+.3g} mcm/d above Excel</strong>.</p>
<p><strong>This is a conditional, partial result.</strong> Other known outages, future unannounced maintenance and field changes are outside this subtotal. The national unexplained deviation remains unresolved. No workbook or production model has changed.</p>
{chart('bridge')}
<p class="caption">Actual MTD {r['actual_mtd']:.2f}; original Excel HN466 {r['workbook_forecast']:.2f} mcm/d. Actuals use the accepted Gassco-scope Tracking measure; its wider saleable-production scope remains unverified. This research bridge shows only selected known-event timing contributions and does not replace the dashboard's six-component waterfall.</p>

<h2>Excel already carries substantial deductions</h2>
{chart('workbook')}
<p>The mapped field paths and Troll regression reduce HN by <strong>{-sum(v['embedded_HN_effect'] for v in r['workbook_effects']):.3g} mcm/d</strong>. Nyhamna's 16.665 source input has no established separate additive HN deduction. Adding it again would double-count upstream restrictions.</p>
<details><summary>Why the existing known-impact bar is zero</summary><p>The saved dashboard marks the known gas effect as unquantified and applies zero extra adjustment. Comparable throughput, routing, baseline and overlap evidence is missing. Zero applied bookkeeping does not mean zero physical loss. That saved run uses 6 November actuals; this pilot uses a new capture through 15 November.</p><p>Direct examples: Visund BU466 = MAX(BW466 − BV466, 0), with gross 13.112 and deduction 11.5975. Ormen BI466 = MAX(BK466 − BJ466, 0), gross 22.4205 and deduction 6. Troll's maintenance enters its regression with coefficient −0.97125. Original formulas and manual field terms are retained.</p></details>

<h2>The schedule is an inventory of notices, not independent gas streams</h2>
{chart('schedule')}
<p class="caption">Each row is a notice; overlapping rows can constrain the same throughput. Intervals follow the existing one-hour source adapter and are clipped to November. Full inferred start/end, notice vintage and workbook references are in the <a href="event-inventory.csv">inventory</a>.</p>
<p>Ormen, Dvalin and Nyhamna have compatible asset source schedules. Visund has a small interval-overlap difference. Troll's latest notice adds a schedule discrepancy under the pilot's common-capacity interpretation; Oseberg and Åsgard have changing technical-capacity scopes. Excel stores asset amounts without event IDs, so precise event/vintage inclusion remains unproven. Njord and St Fergus have no dedicated mapped column.</p>
<details><summary>Inspect all event estimates and fallback scenarios</summary><p>Values are monthly-average mcm/d. Selected fields use stated throughput; Nyhamna is additional network loss. Other notices use an explicit, unfitted 80% of unavailable-capacity scenario, with asset sensitivity from zero to full merged capacity loss. These values are not additive; St Fergus may overlap upstream production. Positive unresolved events are never silently assigned zero.</p>{html_table(['Asset','Event','Type','November dates','Peak unavailable','Workbook source','Isolated loss / scenario'],inventory_rows)}<p><a href="asset-reconciliation.csv">Asset overlap and workbook reconciliation</a> · <a href="workbook-deductions.csv">All traced workbook deductions</a></p></details>

<h2>Estimate lost throughput before averaging</h2>
<p>For each selected field, loss = max(0, normal production − available capacity). At each interval, combine same-node notices using the lowest available capacity; then constrain the surviving Nyhamna feeds. No unverified alternative route is assumed.</p>
{chart('daily-loss')}
<p class="caption">Positive values mean estimated lost production. These are conditional physical losses, not measured daily field responses. The fixed 80% comparator also nets field/plant overlap. Its late-month Nyhamna recovery produces a different accounting sign.</p>
{chart('nyhamna')}
<p>Visund routes via the Kvitebjørn pipeline to Kollsnes. Ormen Lange, Aasta Hansteen and Dvalin feed Nyhamna. Their workbook gross-rate assumptions total 46.7 mcm/d, below restricted plant capacity of 60; after Ormen's field restriction the feed is about 41.2. The plant therefore adds <strong>zero loss under this assumption</strong>, while Ormen loses 5.52 mcm/d throughout November.</p>
<details><summary>Capacity, utilisation and scope limits</summary><p>Current UMM technical capacities are Visund 13.2, Ormen 22.9 and Nyhamna 79.8 mcm/d; Nyhamna's public design export rating is 84. Assumed normal Visund and Ormen production is 13.112 and 22.4205. Historical achieved monthly p95 rates are 16.5 and 26.3, exceeding current node capacities. These are different dates/scopes, not valid current utilisation ratios.</p><p>The three Nyhamna fields' combined marketed-gas proxy has historical monthly p95 {r['nyhamna_feed_proxy']['achieved_2023_2025_p95']:.3g} and maximum {r['nyhamna_feed_proxy']['achieved_2023_2025_max']:.3g} mcm/d; recent median {r['nyhamna_feed_proxy']['recent_median']:.3g}. These are output proxies, not measured plant inlet rates.</p><p>NPD marketed-gas observations run through August 2026. Recent restricted output is not unconstrained throughput. Workbook gross rates are assumptions, and no current measured Nyhamna throughput series was found. Plant non-binding status needs review if feed scope or normal rates change.</p></details>

<h2>Keep the MTD bridge and workbook comparison equivalent</h2>
<p class="equation">Δknown = R/D × (K<sub>remaining</sub> − K<sub>elapsed</sub>)<br>15/30 × (−19.1786 − (−15.4220)) = <strong>−1.87831 mcm/d</strong></p>
<p>K is a signed production effect: negative means loss. Visund contributes −1.61 and Dvalin −0.273 mcm/d; Ormen's constant restriction contributes zero change from MTD. Its physical loss is already present in both periods.</p>
<p>Equivalently, the other-operating gap is {a['other_operating_gap']:+.3f} and estimated physical maintenance is {a['physical_minus_workbook_effect']:+.3f} mcm/d less negative than the selected deductions in Excel. Their sum is the same {r['selected_residual_before_unknown_and_fields']:+.3f} partial residual. <strong>Do not add that workbook maintenance difference to the MTD bridge again.</strong> It includes conversion and overlap differences, not solely newly announced events.</p>
<p>Future-unplanned maintenance remains its own unchanged component. No stale allowance or universal 50% conversion is applied here. <a href="daily-accounting.csv">Daily calculations</a> · <a href="case-accounting.csv">Elapsed/remaining case accounting</a></p>

<h2>The baseline choice can reverse the signal</h2>
{html_table(['Selected scope, same dates','Change from MTD, mcm/d','Partial residual vs Excel, mcm/d'],rows)}
<p>Changing the selected normal-rate assumptions to recent reported medians or capped historical p95 gives Δknown from −1.81 to −1.89 mcm/d. That narrow sensitivity does not capture unresolved node scope, routing or later notice revisions.</p>
{chart('history')}
<p class="caption">February–March 2023 average feed proxy 48.9 mcm/d; reported June feed output zero. Fixed 80% of plant capacity predicts 63.8 loss. The network removes only assumed feed. A full shutdown makes this a physical sanity check, not independent accuracy validation. The schedule was extended after the original February notice.</p>
<p><strong>Forecast-error improvement is not established.</strong> Invalid negative unavailable capacities and capacity-identity failures block the broader 2024–25 evaluation. The clean 2023 adjacent-month screen yields no eligible field comparisons; aggregate error metrics remain unavailable. Revised historical schedules are not real-time evidence. The protected 2026 holdout was not used for scoring or tuning.</p>

<h2>Recommended next design decision</h2>
<p>Review and approve the throughput hierarchy and physical scope before implementation. The smallest design needs notice intervals/vintages, a physical feed/plant map, dated normal-flow assumptions, a workbook deduction manifest, and daily signed impacts with completeness flags. Use comparable observed responses first, then throughput constraints, supported historical utilisation, and an explicit numerical fallback.</p>
<p>The remaining blockers are historical capacity semantics, cross-notice node scopes, St Fergus/upstream overlap and exact workbook event-vintage linkage. They prevent a complete national residual and a validated accuracy claim; they do not erase the selected conditional calculation.</p>
<footer><a href="review.md">Detailed technical review</a> · <a href="results.json">Authoritative results</a> · <a href="sources.json">Source register</a> · <a href="verification.json">Verification receipt</a> · <a href="manifest.json">Hashes and provenance</a><br>Read-only research. No production implementation, dependency installation, commit or push. Charts are interactive and use local Plotly; final rendered visual acceptance remains with the user.</footer>
</main></body></html>"""
    (OUT/"report.html").write_text(body,encoding="utf-8")


def build():
    r=read(OUT/"results.json")
    w=read(OUT/"workbook.json")
    daily=export_tables(r,w)
    figs=figures(r,w,daily)
    markdown(r,w)
    html_report(r,w,figs)
    verify(r,w)
    print("Generated review.md, report.html, tables and offline interactive figures")


def verify(r,w):
    """Check actual generated figures/tables/assets and protected file hashes."""
    from html.parser import HTMLParser
    import subprocess
    import xml.etree.ElementTree as ET

    class ReportParser(HTMLParser):
        def __init__(self):
            super().__init__()
            self.ids=[]
            self.links=[]
            self.sources=[]
            self.stack=[]

        def handle_starttag(self,tag,attrs):
            attrs=dict(attrs)
            if "id" in attrs:self.ids.append(attrs["id"])
            if "href" in attrs:self.links.append(attrs["href"])
            if "src" in attrs:self.sources.append(attrs["src"])
            if tag not in ["meta","br","link","hr","input","img"]:self.stack.append(tag)

        def handle_endtag(self,tag):
            assert self.stack and self.stack.pop()==tag, "Unbalanced HTML: "+tag

    parser=ReportParser()
    html=(OUT/"report.html").read_text(encoding="utf-8")
    parser.feed(html)
    assert "\ufffd" not in html and "\ufffd" not in (OUT/"review.md").read_text(encoding="utf-8")
    assert not parser.stack
    assert len(parser.ids)==len(set(parser.ids))
    assert parser.sources==["plotly.min.js"]
    assert (OUT/"plotly.min.js").stat().st_size>1000000
    fig=read(OUT/"figures.json")
    assert len(fig)==6 and html.count("Plotly.newPlot(")==6
    for name in fig:
        assert name in parser.ids
        assert fig[name]["data"]
    assert fig["daily-loss"]["data"][0]["y"]==list(r["profiles"]["Visund"].values())
    assert fig["daily-loss"]["data"][4]["y"]==list(r["fixed_selected_daily_loss"].values())
    assert fig["bridge"]["data"][0]["y"][0]==r["current_deviation"]
    assert abs(sum(fig["bridge"]["data"][0]["y"][:-1])-r["selected_residual_before_unknown_and_fields"])<1e-9
    assert fig["history"]["data"][0]["y"]==[r["historical_worked_case"][k] for k in ["zero_loss","fixed_80_percent_loss","network_loss"]]
    with (OUT/"daily-accounting.csv").open(encoding="utf-8-sig",newline="") as f:
        rows=list(csv.DictReader(f))
    assert len(rows)==r["D"]
    assert abs(statistics.mean(float(v["selected_signed_K"]) for v in rows)-r["accounting"]["physical_K"])<1e-9
    assert abs((sum(r["actual_daily"].values())+sum(float(v["remaining_expected_rate_partial"]) for v in rows if v["period"]=="remaining"))/r["D"]-r["selected_monthly_outlook_before_unknown"])<1e-9
    for text in [f"{r['selected_delta_known']:+.6f}",f"{r['selected_residual_before_unknown_and_fields']:+.6f}",f"{r['workbook_forecast']:.6f}"]:
        assert text in (OUT/"review.md").read_text(encoding="utf-8")
    assert not list(OUT.rglob("*.py")) and not list(OUT.rglob("*.pyc"))
    before=read(OUT/"safety-before.json")
    changes={p:{"before":sha,"after":digest(ROOT/p)} for p,sha in before["files"].items() if digest(ROOT/p)!=sha}
    assert not changes, changes
    head=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    assert head==before["head"]
    write("safety-after.json",{"checked_at":datetime.now(timezone.utc).isoformat(),"protected_files":len(before["files"]),"changed":changes,"head":head,"index_preserved":True,"scope":"Recorded source workbooks, snapshots, production/model files and Git index; source SQLite opened read-only; no claim to lock concurrent unrelated writers"})
    xml=ET.parse(OUT/"tests.xml").getroot()
    suites=list(xml.iter("testsuite"))
    totals={k:sum(int(s.get(k,0)) for s in suites) for k in ["tests","failures","errors","skipped"]}
    assert totals["tests"]==9 and totals["failures"]==totals["errors"]==totals["skipped"]==0
    for path in parser.links:
        assert (OUT/path).is_file() or path in ["verification.json","manifest.json"], path
    write("verification.json",{"checked_at":datetime.now(timezone.utc).isoformat(),"tests":totals,"receipt":"tests.xml","direct_checks":{"html_balanced":True,"unique_chart_ids":True,"interactive_figures":len(fig),"figure_values_match_calculation":True,"daily_csv_monthly_accounting":True,"relative_links":True,"offline_script":True,"protected_hashes_preserved":True,"no_executable_outputs":True},"not_performed":["Browser rendering, interactive JavaScript execution and final visual acceptance","Broad historical forecast-error evaluation: source capacity defects and no eligible isolated field comparisons"],"interpretation":"Calculation and artifact checks passed; conditional research, not validated national forecast"})
    source_paths=[ROOT/"norway/analysis/maintenance_impact_pilot.py",ROOT/"norway/analysis/maintenance_impact_report.py",ROOT/"norway/tests/test_maintenance_impact_pilot.py"]
    write("manifest.json",{"generated_at":datetime.now(timezone.utc).isoformat(),"head":head,"branch":subprocess.check_output(["git","branch","--show-current"],cwd=ROOT,text=True).strip(),"workbook_registration":w["registration"]["id"],"workbook_sha256":w["registration"]["sources"]["production"]["sha256"],"authoritative_result":"results.json","source_sha256":{str(p.relative_to(ROOT)):digest(p) for p in source_paths},"files":{p.name:{"sha256":digest(p),"bytes":p.stat().st_size} for p in sorted(OUT.iterdir()) if p.is_file() and p.name!="manifest.json"}})
    assert all((OUT/path).is_file() for path in parser.links)


if __name__=="__main__":
    build()
