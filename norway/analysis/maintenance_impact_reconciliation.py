"""Version 2 research only: pinned-pilot reconciliation and bounded scope tests.

No application imports this module. Original pilot outputs/code are read-only.
All historical scoring filters to pre-2026 observations before transformation.
"""
from __future__ import annotations

import calendar
import csv
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
BASE = ROOT / "outputs/norway_review/maintenance-impact_20261116"
OUT = ROOT / "outputs/norway_review/maintenance-impact-reconciliation_20261116-v2"
FEEDS = ("Ormen Lange", "Aasta Hansteen", "Dvalin")
SELECTED = ("Visund", "Ormen Lange", "Dvalin", "Nyhamna extra")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(name, value):
    OUT.mkdir(exist_ok=True)
    (OUT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def table(name, rows):
    if not rows:return
    keys=list(dict.fromkeys(k for row in rows for k in row))
    with (OUT/name).open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=keys)
        writer.writeheader()
        for row in rows:
            writer.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in row.items()})


def calendar_days(month):
    return [f"{month}-{d:02}" for d in range(1,calendar.monthrange(int(month[:4]),int(month[5:]))[1]+1)]


def monthly_mean(sparse_daily, month):
    """Outside a notice's explicit intervals the notice contributes zero.

    This is schedule padding, never imputation of missing production/capacity.
    Summing day-average rates and dividing by calendar days matches the pilot
    monthly accounting convention, including DST day-normalisation.
    """
    days=calendar_days(month)
    if not set(sparse_daily)<=set(days):raise ValueError("Out-of-month day")
    return sum(sparse_daily.values())/len(days)


def frames(events, month, ceilings=None):
    """Original source intervals, merged at every start/end and Oslo midnight."""
    import pandas as pd
    days=calendar_days(month)
    bounds=[pd.Timestamp(d,tz="Europe/Oslo").tz_convert("UTC") for d in days]
    end=(pd.Timestamp(days[-1],tz="Europe/Oslo")+pd.DateOffset(days=1)).tz_convert("UTC")
    start=bounds[0]
    first_possible=start-pd.Timedelta(hours=1)
    bounds.append(end)
    changes=defaultdict(list)
    rated=dict(ceilings or {})
    for i,event in enumerate(events):
        for t,u in event["unavailable"].items():
            if u<=0 or t>=end or t<=first_possible:continue
            stop=t+pd.Timedelta(hours=1)
            asset=event["asset"]
            if ceilings is None:rated[asset]=max(rated.get(asset,0.),event["technical"][t])
            if asset not in rated:raise ValueError("Missing explicit asset ceiling")
            changes[max(t,start)].append((i,event["available"][t]))
            changes[min(stop,end)].append((i,None))
    active={}
    rows=[]
    timeline=sorted(set(bounds)|set(changes))
    for t,stop in zip(timeline,timeline[1:]):
        for i,a in sorted(changes.get(t,[]),key=lambda item:item[1] is not None):
            if a is None:active.pop(i,None)
            else:active[i]=a
        day=t.tz_convert("Europe/Oslo").date().isoformat()
        day_hours=((pd.Timestamp(day,tz="Europe/Oslo")+pd.DateOffset(days=1))-pd.Timestamp(day,tz="Europe/Oslo")).total_seconds()/3600
        available={}
        binding={}
        for asset,C in rated.items():
            candidates=[(i,a) for i,a in active.items() if events[i]["asset"]==asset]
            A=min((a for _,a in candidates),default=C)
            if not 0<=A<=C+1e-9:raise ValueError("Absolute availability outside ceiling")
            available[asset]=A
            binding[asset]=[events[i]["event_id"] for i,a in candidates if abs(a-A)<1e-9 and A<C]
        rows.append({"day":day,"weight":(stop-t).total_seconds()/3600/day_hours,
                     "hours":(stop-t).total_seconds()/3600,"available":available,"binding":binding})
    return rows,rated


def physical(frame_rows, ceilings, q, *, alpha=1., other_feed=0., month="2026-11", attribution=False):
    """Comparable-volume network scenario; reject infeasible normal inputs.

    alpha converts marketed-equivalent feed to the plant capacity volume basis;
    other_feed is expressed in marketed-equivalent mcm/d. No extra named field,
    alternative routing or empirical conversion factor is asserted.
    """
    if alpha<=0 or other_feed<0:raise ValueError("Invalid scope scenario")
    for asset in ("Visund","Ormen Lange","Dvalin"):
        if asset in ceilings and not 0<=q[asset]<=ceilings[asset]+1e-9:
            raise ValueError("Normal rate exceeds notified node ceiling: "+asset)
    feed=sum(q[a] for a in FEEDS)+other_feed
    if "Nyhamna" in ceilings and alpha*feed>ceilings["Nyhamna"]+1e-9:
        raise ValueError("Unrestricted feed exceeds plant ceiling; baseline itself constrained")
    days=calendar_days(month)
    losses={a:dict.fromkeys(days,0.) for a in set(ceilings)|{"Nyhamna extra"}}
    capacities={a:dict.fromkeys(days,0.) for a in ceilings}
    notice=defaultdict(float)
    notice_asset=defaultdict(float)
    diagnostics=[]
    for row in frame_rows:
        day,weight=row["day"],row["weight"]
        loss={}
        for asset,C in ceilings.items():
            A=row["available"][asset]
            capacity=C-A
            capacities[asset][day]+=capacity*weight
            if asset=="Nyhamna":value=max(0.,feed-A/alpha)
            elif asset in q:value=max(0.,q[asset]-A)
            else:value=.8*capacity
            loss[asset]=value
            losses[asset][day]+=value*weight
            if attribution and row["binding"][asset]:
                for identifier in row["binding"][asset]:
                    notice_asset[identifier]+=value*weight/len(row["binding"][asset])/len(days)
        surviving=feed-sum(loss.get(a,0.) for a in FEEDS)
        extra=max(0.,surviving-row["available"].get("Nyhamna",float("inf"))/alpha)
        losses["Nyhamna extra"][day]+=extra*weight
        if attribution:
            for asset in SELECTED:
                node="Nyhamna" if asset=="Nyhamna extra" else asset
                value=extra if asset=="Nyhamna extra" else loss.get(asset,0.)
                if row["binding"].get(node):
                    for identifier in row["binding"][node]:
                        notice[identifier]+=value*weight/len(row["binding"][node])/len(days)
        diagnostics.append({"day":day,"weight":weight,"feed_after_fields":surviving,
            "plant_available_marketed_equivalent":row["available"].get("Nyhamna",ceilings.get("Nyhamna",0))/alpha,
            "plant_extra_loss":extra})
    total={d:sum(losses.get(a,{}).get(d,0.) for a in SELECTED) for d in days}
    elapsed=[d for d in days if d<="2026-11-15"]
    remaining=[d for d in days if d>"2026-11-15"]
    KE=-statistics.mean(total[d] for d in elapsed) if elapsed else None
    KR=-statistics.mean(total[d] for d in remaining) if remaining else None
    delta=len(remaining)/len(days)*(KR-KE) if elapsed and remaining else None
    return {"losses":losses,"capacity":capacities,"total_daily":total,"monthly_loss":statistics.mean(total.values()),
        "K_elapsed":KE,"K_remaining":KR,"delta_known":delta,
        "notice_network_allocation":dict(notice),"notice_asset_allocation":dict(notice_asset),"diagnostics":diagnostics}


def anomaly_audit(capture):
    from norway.site_impacts import utc
    from datetime import timedelta
    grouped=defaultdict(dict)
    for rec in capture["records"]:
        meta=rec["fields"]["source_obj"]
        grouped[(meta["event_id"],meta["affected_asset_or_unit"],meta["revision"],meta["publication_date_time"])][meta["capacity_type"]]=rec
    anomalies=[]
    for (identifier,asset,revision,published),kinds in grouped.items():
        if set(kinds)!={"Technical Capacity","Available Capacity","Unavailable Capacity"}:raise ValueError("Incomplete original raw group")
        C,A,U=[kinds[k]["points"] for k in ("Technical Capacity","Available Capacity","Unavailable Capacity")]
        if set(C)!=set(A) or set(C)!=set(U):raise ValueError("Misaligned raw group")
        gap=max(abs(C[t]-A[t]-U[t]) for t in C)
        negative=min(U.values())<0
        if not negative and gap<1e-6:continue
        meta=next(iter(kinds.values()))["fields"]["source_obj"]
        text=(meta.get("reason_for_the_unavailability","")+" "+meta.get("remarks","")).lower()
        recovery=negative and gap<1e-6 and all(A[t]>C[t] for t in C) and any(s in text for s in ["increased","delay"])
        other_overlaps=[]
        for (other_id,other_asset,other_revision,other_publication),other_kinds in grouped.items():
            if other_asset!=asset or other_id==identifier:continue
            points=other_kinds["Technical Capacity"]["points"]
            if utc(min(points))<utc(max(C))+timedelta(hours=1) and utc(max(points))+timedelta(hours=1)>utc(min(C)):
                other_overlaps.append({"event_id":other_id,"revision":other_revision,"publication":other_publication})
        anomalies.append({"event_id":identifier,"asset":asset,"revision":revision,"publication":published,
            "technical_range":[min(C.values()),max(C.values())],"available_range":[min(A.values()),max(A.values())],
            "unavailable_range":[min(U.values()),max(U.values())],"max_identity_error":gap,
            "start_utc":min(C),"last_interval_start_utc":max(C),"reason":meta.get("reason_for_the_unavailability"),"remarks":meta.get("remarks"),
            "classification":"Signed recovery/increase relative to notice baseline; not an absolute outage" if recovery else "Unresolved absolute capacity identity inconsistency",
            "signed_identity_valid":gap<1e-6,"admitted_to_absolute_loss_engine":False,
            "other_same_asset_temporal_overlaps_in_capture":other_overlaps,
            "sids":[v["sid"] for v in kinds.values()]})
    return anomalies


def month_touched(anomaly,month):
    import pandas as pd
    start=pd.Timestamp(month+"-01",tz="Europe/Oslo").tz_convert("UTC")
    end=start.tz_convert("Europe/Oslo")+pd.DateOffset(months=1)
    return pd.Timestamp(anomaly["start_utc"],tz="UTC")<end and pd.Timestamp(anomaly["last_interval_start_utc"],tz="UTC")+pd.Timedelta(hours=1)>start


def historical_evaluation(events, anomalies):
    """A restricted retrospective monthly-change comparison, not real-time PIT.

    Protocol is fixed in source and written before outcomes are scored. Recoveries
    stay excluded from the absolute model; affected origin/target months excluded.
    Persistent ordinary restrictions are allowed and explicitly differenced.
    """
    protocol={"target":"Pre-2026 monthly marketed-gas rate, predicted from previous month plus estimated change in known loss",
        "targets":"2024-01 through 2025-12; Visund and Ormen Lange",
        "normal_rate":"Maximum of six previous observed monthly rates; no target/future observation used",
        "ceiling":"Common maximum positive-notice technical capacity across origin/target; require both observed monthly ceilings within 5% when both present",
        "exclusions":["Any signed recovery or identity failure affecting origin or target at the asset", "For Ormen, any Nyhamna positive or anomalous restriction in origin/target (no assumed allocation)","Prior-only normal rate above common event capacity", "No event capacity in either month"],
        "baseline":"Previous observed monthly rate; no maintenance change", "comparator":"80% of pairwise merged capacity-loss change",
        "scored_subsets":["All eligible pairs","Pairs with a nonzero capacity-loss change"],
        "claims":"Conditional retrospective consistency/errors with revised end-2025 schedules; not ex-ante forecasts, causal effects or general accuracy improvement",
        "holdout":"2026 excluded from scoring/normal-rate construction before conversion; no fitting or factor search"}
    save("evaluation-protocol.json",protocol)
    raw=read(BASE/"monthly-field-actuals.json")
    monthly={}
    for rec in raw["records"]:
        asset=rec["fields"]["source_obj"]["discovery_field_name"]
        if asset not in ["VISUND","ORMEN LANGE"]:continue
        # Reject held-out dates before reading their observation values.
        monthly[asset]={t[:7]:1000*v/calendar.monthrange(int(t[:4]),int(t[5:7]))[1] for t,v in rec["points"].items() if t[:4]<"2026"}
    comparisons=[]
    exclusions=[]
    import pandas as pd
    for asset in ["Visund","Ormen Lange"]:
        observed=monthly[asset.upper()]
        own=[e for e in events if e["asset"]==asset]
        cache={}
        for year in (2023,2024,2025):
            for m in range(1,13):
                month=f"{year}-{m:02}"
                fr,C=frames(own,month)
                cache[month]=(fr,C)
        for target in [f"{y}-{m:02}" for y in (2024,2025) for m in range(1,13)]:
            origin=(pd.Timestamp(target+"-01")-pd.DateOffset(months=1)).strftime("%Y-%m")
            prior=[(pd.Timestamp(target+"-01")-pd.DateOffset(months=i)).strftime("%Y-%m") for i in range(1,7)]
            reason=None
            if any(a["asset"]==asset and any(month_touched(a,m) for m in [origin,target]) for a in anomalies):reason="Recovery/invalid absolute capacity in origin/target"
            if asset=="Ormen Lange":
                ny=[e for e in events if e["asset"]=="Nyhamna"]
                active=any(any(t.tz_convert("Europe/Oslo").strftime("%Y-%m") in [origin,target] and u>0 for t,u in e["unavailable"].items()) for e in ny)
                invalid=any(a["asset"]=="Nyhamna" and any(month_touched(a,m) for m in [origin,target]) for a in anomalies)
                if active or invalid:reason="Nyhamna restriction/invalid scope in origin/target; allocation unverified"
            Cs=[cache[m][1].get(asset) for m in [origin,target]]
            present=[c for c in Cs if c is not None]
            if not present:reason=reason or "No notified absolute ceiling within pair"
            elif len(present)==2 and min(present)/max(present)<.95:reason=reason or "Monthly notified ceilings differ by over 5%"
            q=max(observed[m] for m in prior)
            if present and q>max(present)+1e-9:reason=reason or "Prior-only normal proxy exceeds notified ceiling"
            if reason:
                exclusions.append({"asset":asset,"target":target,"origin":origin,"reason":reason,"normal_proxy":q,"ceilings":Cs})
                continue
            C=max(present)
            rates={}
            for month in [origin,target]:
                # Fix one comparable ceiling across both months; notice-free
                # intervals contribute zero restriction, not missing output.
                fr,_=frames(own,month,{asset:C})
                losses=[]
                capacities=[]
                for row in fr:
                    A=row["available"][asset]
                    losses.append(max(0.,q-A)*row["weight"])
                    capacities.append((C-A)*row["weight"])
                rates[month]={"loss":sum(losses)/len(calendar_days(month)),"capacity":sum(capacities)/len(calendar_days(month))}
            change=rates[origin]["loss"]-rates[target]["loss"]
            fixed=.8*(rates[origin]["capacity"]-rates[target]["capacity"])
            row={"asset":asset,"origin":origin,"target":target,"normal_reference_months":prior,"normal_proxy":q,"pair_ceiling":C,"origin_observed":observed[origin],"target_observed":observed[target],"origin_loss":rates[origin]["loss"],"target_loss":rates[target]["loss"],"capacity_change":fixed/.8,"model_change":change,"fixed80_change":fixed}
            for method,delta in [("zero",0.),("fixed80",fixed),("throughput",change)]:
                row[method+"_prediction"]=observed[origin]+delta
                row[method+"_error"]=observed[origin]+delta-observed[target]
            row["target_observed_to_ceiling_ratio"]=observed[target]/C
            comparisons.append(row)
    metrics=[]
    for subset in ["all eligible","nonzero capacity change"]:
        rows=[r for r in comparisons if subset=="all eligible" or abs(r["capacity_change"])>1e-8]
        for method in ["zero","fixed80","throughput"]:
            errors=[r[method+"_error"] for r in rows]
            metrics.append({"subset":subset,"method":method,"comparisons":len(errors),"MAE":statistics.mean(abs(v) for v in errors) if errors else None,"RMSE":statistics.mean(v*v for v in errors)**.5 if errors else None,"bias":statistics.mean(errors) if errors else None})
    # A tiny, clustered sample can be dominated by one shutdown. Report the
    # same fixed methods after removing each pair; do not tune gates or Q.
    influence=[]
    for removed in comparisons:
        kept=[r for r in comparisons if r is not removed]
        influence.append({"removed_asset":removed["asset"],"removed_target":removed["target"],
            **{method+"_MAE":statistics.mean(abs(r[method+"_error"]) for r in kept) if kept else None for method in ["zero","fixed80","throughput"]}})
    return {"protocol":protocol,"comparisons":comparisons,"exclusions":exclusions,"metrics":metrics,"leave_one_pair_out":influence}


def protect_before():
    OUT.mkdir(exist_ok=True)
    path=OUT/"safety-before.json"
    if not path.exists():
        paths=[ROOT/p for p in read(BASE/"safety-before.json")["files"]]
        paths+=list(BASE.iterdir())
        paths+=[ROOT/"norway/analysis/maintenance_impact_pilot.py",ROOT/"norway/analysis/maintenance_impact_report.py",ROOT/"norway/tests/test_maintenance_impact_pilot.py"]
        save("safety-before.json",{"captured_at":datetime.now(timezone.utc).isoformat(),"head":subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),"files":{str(p.relative_to(ROOT)):sha(p) for p in paths if p.is_file()}})


def run():
    from norway import maintenance,site_impacts
    from norway.analysis.maintenance_impact_pilot import norm,quantile
    protect_before()
    base=read(BASE/"results.json")
    capture=read(BASE/"current-event-records.json")
    current,warnings=site_impacts.triplets(capture["records"],capture["cutoff"])
    if warnings:raise ValueError(warnings)
    current=[e for e in current if e["event_id"] in {r["event_id"] for r in base["inventory"]}]
    fr,C=frames(current,"2026-11")
    q=base["throughput_assumptions"]
    central=physical(fr,C,q,attribution=True)
    assert abs(central["delta_known"]-base["selected_delta_known"])<1e-9
    assert abs(sum(central["notice_network_allocation"].values())-central["monthly_loss"])<1e-9
    inventory=[]
    for event in current:
        old=next(e for e in base["inventory"] if e["event_id"]==event["event_id"])
        dp=maintenance.event_daily({str(t):u for t,u in event["unavailable"].items()},{"unit":"mcm/d","timezone":"Europe/Oslo"},"2026-11")
        monthly_capacity=monthly_mean(dp,"2026-11")
        isolated_frames,isolated_C=frames([event],"2026-11")
        isolated=physical(isolated_frames,isolated_C,q)
        asset=event["asset"]
        own=monthly_mean(isolated["losses"][asset],"2026-11") if asset in ["Visund","Ormen Lange","Dvalin","Nyhamna"] else .8*monthly_capacity
        row={**old,"old_isolated_monthly_estimate_not_additive":old["isolated_monthly_estimate_not_additive"],"old_fixed80_isolated_comparator":old["fixed80_isolated_comparator"],
            "isolated_monthly_estimate_not_additive":own,"fixed80_isolated_comparator":.8*monthly_capacity,
            "sparse_calendar_dates":len(dp),"calendar_denominator_days":30,"full_month_capacity_mean":monthly_capacity,
            "legacy_inflation_factor_if_sparse_mean":30/len(dp),
            "joint_asset_attribution_monthly":central["notice_asset_allocation"].get(event["event_id"],0.),
            "joint_selected_network_attribution_monthly":central["notice_network_allocation"].get(event["event_id"],0.) if asset in ["Visund","Ormen Lange","Dvalin","Nyhamna"] else None,
            "unit":"mcm/d","estimate_time_basis":"Monthly average; denominator 30 calendar days",
            "standalone_basis":"Notice alone, its own technical ceiling; Nyhamna before upstream deductions" if asset in ["Visund","Ormen Lange","Dvalin","Nyhamna"] else "80% of isolated capacity-loss schedule, no physical scope claim",
            "joint_attribution_basis":"At each interval split merged node loss equally among notices tying at minimum A; fields first, then plant extra. Ledger convention, not causal attribution."}
        row["fallback_lower_monthly"]=0. if asset not in ["Visund","Ormen Lange","Dvalin","Nyhamna"] else None
        row["fallback_upper_monthly"]=monthly_capacity if row["fallback_lower_monthly"] is not None else None
        inventory.append(row)
    assets=[]
    for asset in C:
        own=monthly_mean(central["losses"][asset],"2026-11")
        additional=monthly_mean(central["losses"]["Nyhamna extra"],"2026-11") if asset=="Nyhamna" else own
        assets.append({"asset":asset,"merged_asset_standalone_monthly_loss":own,"selected_network_contribution":additional if asset in ["Visund","Ormen Lange","Dvalin","Nyhamna"] else None,
            "allocated_notice_asset_sum":sum(e["joint_asset_attribution_monthly"] for e in inventory if e["asset"]==asset),
            "merged_capacity_mean":monthly_mean(central["capacity"][asset],"2026-11"),"denominator_days":30,
            "basis":"Throughput assumption" if asset in ["Visund","Ormen Lange","Dvalin","Nyhamna"] else "Explicit 80% capacity scenario; not national production",
            "workbook":next((v for v in base["asset_reconciliation"] if v["asset"]==asset),None)})
        assert abs(assets[-1]["allocated_notice_asset_sum"]-own)<1e-9
    scenarios=[]
    monthly=base["monthly_actual_rates"]
    recent_months={a:sorted(m for m in monthly[norm(a)] if m.startswith("2026"))[-3:] for a in q}
    recent_q={a:statistics.median(monthly[norm(a)][m] for m in recent_months[a]) for a in q}
    variants=[("Original workbook rate assumptions",q),
        ("Recent reported medians; restricted-output sensitivity",recent_q),
        ("20% lower corresponding-node normal rates",{a:.8*v for a,v in q.items()}),
        ("Pre-2026 feed p95; notified field ceilings",{**q,"Visund":C["Visund"],"Ormen Lange":C["Ormen Lange"],"Aasta Hansteen":quantile([v for m,v in monthly["AASTAHANSTEEN"].items() if m[:4]<"2026"],.95),"Dvalin":quantile([v for m,v in monthly["DVALIN"].items() if m[:4]<"2026"],.95)})]
    for label,normal in variants:
        value=physical(fr,C,normal)
        scenarios.append({"case":label,"q":normal,"alpha":1.,"other_feed":0.,"feasible":True,"delta_known":value["delta_known"],"plant_extra_monthly":monthly_mean(value["losses"]["Nyhamna extra"],"2026-11"),"partial_residual":base["current_deviation"]+value["delta_known"]})
    one_at_a_time=[]
    for asset in q:
        for label,rate in [("20% lower node scope",.8*q[asset]),("Recent three-month median",recent_q[asset])]:
            normal={**q,asset:rate}
            value=physical(fr,C,normal)
            one_at_a_time.append({"asset":asset,"case":label,"normal_rate":rate,"delta_known":value["delta_known"],"difference_from_central":value["delta_known"]-central["delta_known"],"plant_extra_monthly":monthly_mean(value["losses"]["Nyhamna extra"],"2026-11")})
    grid=[]
    for alpha in [1.,1.1,1.2]:
        for B in range(26):
            try:
                value=physical(fr,C,q,alpha=alpha,other_feed=B)
                row={"alpha":alpha,"other_feed":B,"feasible":True,"delta_known":value["delta_known"],"plant_extra_monthly":monthly_mean(value["losses"]["Nyhamna extra"],"2026-11"),"partial_residual":base["current_deviation"]+value["delta_known"]}
            except ValueError as exc:row={"alpha":alpha,"other_feed":B,"feasible":False,"reason":str(exc)}
            grid.append(row)
    raw_history=read(BASE/"historical-event-records.json")
    anomalies=anomaly_audit(raw_history)
    valid,history_warnings=site_impacts.triplets(raw_history["records"],raw_history["cutoff"])
    evaluation=historical_evaluation(valid,anomalies)
    # Detailed workbook formulas are evidence, not evaluated or rewritten.
    w=read(BASE/"workbook.json")
    book=read(ROOT/"outputs/norway_review/.state/parsed"/(w["registration"]["sources"]["production"]["sha256"]+"-ooxml-1.json"))
    gross={a:{"cell":f["gross_cell"],"rate":f["gross_mcm_d"],"formula":book["sheets"]["Production mcm_d"][f["gross_cell"].split("!")[1]]["formula"]} for a in q for f in w["deductions"] if norm(f["field"])==norm(a)}
    normal_feed=sum(q[a] for a in FEEDS)
    restricted_available=min(row["available"]["Nyhamna"] for row in fr)
    # Use the largest surviving feed during restricted plant intervals: its
    # headroom determines when an omitted feed first makes the plant bind.
    restricted_feed=max(d["feed_after_fields"] for d,row in zip(central["diagnostics"],fr) if row["available"]["Nyhamna"]<C["Nyhamna"])
    thresholds=[{"alpha":alpha,"restricted_plant_available":restricted_available,"surviving_known_feed":restricted_feed,
        "first_binding_other_feed":restricted_available/alpha-restricted_feed,
        "max_other_feed_unrestricted_feasible":C["Nyhamna"]/alpha-normal_feed} for alpha in [1.,1.1,1.2]]
    correction_summary={"events":len(inventory),"isolated_estimates_changed":sum(abs(e["isolated_monthly_estimate_not_additive"]-e["old_isolated_monthly_estimate_not_additive"])>1e-8 for e in inventory),
        "fixed80_comparators_changed":sum(abs(e["fixed80_isolated_comparator"]-e["old_fixed80_isolated_comparator"])>1e-8 for e in inventory)}
    results={"version":"maintenance-reconciliation-2","parent":"../"+BASE.name,"month":"2026-11","unit":"mcm/d","calendar_denominator":30,
        "defect":"Sparse touched-calendar-date mean was labelled full-month average in fallback event estimates and every fixed80 event comparator",
        "inventory":inventory,"assets":assets,"central":central,"scenarios":scenarios,"scope_grid":grid,"scope_thresholds":thresholds,"one_at_a_time":one_at_a_time,
        "correction_summary":correction_summary,"recent_reference_months":recent_months,
        "scope_basis_factor_first_binding_with_no_omitted_feed":restricted_available/restricted_feed,
        "quantity_definitions":{
            "technical_peak, unavailable_peak":"Instantaneous notified capacity rates, native node basis, mcm/d; not monthly means",
            "full_month_capacity_mean, mean_unavailable_in_month":"Isolated capacity-loss rate averaged across all 30 Oslo calendar days, mcm/d",
            "isolated_monthly_estimate_not_additive":"Production-loss scenario with this notice alone, averaged across all 30 days, mcm/d; not additive",
            "fixed80_isolated_comparator":"0.8 times full-month isolated capacity-loss mean, mcm/d; not additive",
            "joint_asset_attribution_monthly":"Share of merged asset loss assigned to this notice at binding intervals; full-month mcm/d",
            "joint_selected_network_attribution_monthly":"Share of selected network loss, upstream first and only incremental plant loss; full-month mcm/d; null outside selected network",
            "embedded_asset_deduction":"Whole-asset workbook monthly source deduction repeated for reference on its notices, mcm/d; never sum over notices",
            "K_elapsed, K_remaining":"Signed known production effects averaged over their own 15-day periods, mcm/d",
            "delta_known":"15/30 times (K_remaining minus K_elapsed), full-month contribution relative to MTD pace, mcm/d",
            "scope_alpha":"Plant-capacity volume basis divided by marketed-equivalent volume basis, dimensionless assumed scenario",
            "scope_other_feed":"Unverified omitted surviving feed in marketed-equivalent mcm/d, bounded stress parameter; no named missing field inferred"},
        "pre2026_feed_proxy":{k:v for k,v in base["nyhamna_feed_proxy"].items() if k!="monthly_rates"},
        "historical_anomalies":anomalies,"historical_adapter_warnings":history_warnings,"evaluation":evaluation,
        "gross_workbook_paths":gross,"parent_accounting":{k:base[k] for k in ["workbook_forecast","actual_mtd","current_deviation","selected_delta_known","selected_monthly_outlook_before_unknown","selected_residual_before_unknown_and_fields","accounting"]},
        "basis":"All current figures reuse 16-Nov captures; no data refresh; original pilot preserved; all scope alternatives research-only"}
    save("results.json",results)
    table("event-inventory.csv",inventory)
    table("asset-reconciliation.csv",assets)
    table("historical-anomalies.csv",anomalies)
    table("historical-comparisons.csv",evaluation["comparisons"])
    table("historical-exclusions.csv",evaluation["exclusions"])
    table("historical-metrics.csv",evaluation["metrics"])
    table("scope-scenarios.csv",scenarios)
    table("scope-grid.csv",grid)
    table("scope-thresholds.csv",thresholds)
    table("one-at-a-time.csv",one_at_a_time)
    table("historical-influence.csv",evaluation["leave_one_pair_out"])
    table("daily-accounting.csv",[{"day":d,"selected_loss":value,**{a:central["losses"][a][d] for a in SELECTED}} for d,value in central["total_daily"].items()])
    print(json.dumps({"corrected_fallbacks":[{k:e[k] for k in ["asset","old_isolated_monthly_estimate_not_additive","isolated_monthly_estimate_not_additive","fixed80_isolated_comparator"]} for e in inventory if e["asset"] in ["Kristin","Njord"]],"scenarios":scenarios,"metrics":evaluation["metrics"],"excluded":len(evaluation["exclusions"])},ensure_ascii=True,indent=2))


if __name__=="__main__":run()
