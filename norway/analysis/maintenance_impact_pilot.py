"""Read-only research for known Norwegian maintenance; never imported by the app."""
from __future__ import annotations

import json
import hashlib
import argparse
import subprocess
import calendar
import statistics
import csv
import re
import warnings
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
STATE = ROOT / "outputs/norway_review/.state"
OUT = ROOT / "outputs/norway_review/maintenance-impact_20261116"


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(name, value):
    OUT.mkdir(exist_ok=True)
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def collect():
    import shooju
    from norway import maintenance, production, sources
    from norway.workbooks import cell
    cutoff = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    registrations = [read(p) for p in (STATE / "registrations").glob("*.json")]
    registration = max(registrations, key=lambda r:r["registered_at"])
    source = registration["sources"]["production"]
    book = read(STATE / "parsed" / (source["sha256"] + "-ooxml-1.json"))
    workbook = STATE / "snapshots" / (source["sha256"] + ".xlsx")
    assert digest(workbook) == source["sha256"]
    protected = [ROOT / "norway" / n for n in ("maintenance.py", "maintenance_forecast.py", "production.py", "workbook_calendar.py", "known_maintenance.py", "forecast.py", "production_page.py", "field_scenarios.py", "sources.py")]
    protected += list((ROOT / "excel_files").glob("*.xlsx"))
    protected += list((STATE / "snapshots").glob("*.xlsx"))
    protected += [ROOT / ".git/index"]
    write("safety-before.json", {"captured_at":cutoff,"files":{str(p.relative_to(ROOT)):digest(p) for p in protected},"head":subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()})
    previous = read(STATE.parent / "norway-2026-11_2026-11-12_09-15.json")
    deductions = maintenance.field_deductions(book,466,"2026-11")
    embedded = []
    for i in range(2,27):
        from openpyxl.utils import get_column_letter
        col = get_column_letter(i)
        embedded.append({"asset":cell(book,"maintenance",col+"26"),"cell":"maintenance!"+col+"97","value":cell(book,"maintenance",col+"97"),"formula":cell(book,"maintenance",col+"97",True)})
    write("workbook.json", {"registration":registration,"forecast":cell(book,"Production mcm_d","HN466"),"deductions":deductions,"embedded":embedded,"aggregate_check":production.aggregate_check(book,466,include_publication=False),"source_mappings":maintenance.workbook_sources(book),"previous_baseline_diagnostics":previous["production"]["diagnostics"],"previous_conditional_forecast":previous["production"]["conditional_forecast"],"previous_selected_forecast":previous["maintenance"]["selected_forecast"],"cutoff":cutoff})
    print("Workbook saved", source["sha256"], flush=True)
    conn = sources.connection()
    query = (r'sid:gassco\past_events meta.dates_max>=2026-10-31 meta.dates_min<=2026-12-01 '
             r'NOT source_obj.event_status="Dismissed" @asof:' + cutoff)
    rows = list(conn.scroll(query,fields=["unit","frequency","timezone","source_obj","source_url"],df="2026-10-31",dt="2026-11-30T23:59:59",max_points=-1,max_series=8000,serializer=shooju.pd_series))
    if len(rows)>=8000:
        raise ValueError("Current event inventory truncated")
    records = [{"sid":r["series_id"].split("@")[0],"fields":r.get("fields",{}),"points":{str(d):float(v) for d,v in r.get("points",{}).items()}} for r in rows]
    write("current-event-records.json", {"query":query,"cutoff":cutoff,"retrieved_at":datetime.now(timezone.utc).isoformat(),"records":records})
    print("Event records", len(records), flush=True)
    daily_ids = [r["sid"] for r in previous["maintenance"]["daily_model_profiles"]]
    write("current-model-profiles.json", maintenance.read_many(conn,daily_ids,"2026-11",cutoff))
    print("Daily model profiles saved", flush=True)
    # Same approved national definition as the application. Values are mcm per labelled day.
    from norway.production_actuals import NATIONAL_SOURCE
    rows=list(conn.scroll('sid="'+NATIONAL_SOURCE["sid"]+'"',fields=["*"],df="2026-11-01",dt="2026-11-15T23:59:59",max_points=-1,max_series=2,serializer=shooju.pd_series))
    write("current-actuals.json", {"definition":NATIONAL_SOURCE,"retrieved_at":datetime.now(timezone.utc).isoformat(),"records":[{"sid":r["series_id"],"fields":r.get("fields",{}),"points":{str(d):float(v) for d,v in r.get("points",{}).items()}} for r in rows]})
    print("Actuals saved",flush=True)








def collect_history():
    import shooju
    from norway import sources
    conn=sources.connection()
    query=(r'sid:NPD\monthly_by_field\marketed_production energy_product=natural_gas unit=bcm '
           r'source_obj.discovery_field_name=(VISUND,"ORMEN LANGE","AASTA HANSTEEN",DVALIN,NJORD,TROLL,KRISTIN,OSEBERG)')
    rows=list(conn.scroll(query,fields=["*"],df="2023-01-01",dt="2026-09-30",max_points=-1,max_series=30,serializer=shooju.pd_series))
    records=[{"sid":r["series_id"],"fields":r.get("fields",{}),"points":{str(d):float(v) for d,v in r.get("points",{}).items()}} for r in rows]
    write("monthly-field-actuals.json", {"query":query,"retrieved_at":datetime.now(timezone.utc).isoformat(),"records":records})
    for r in records:
        print("FIELD",r["sid"],len(r["points"]),list(r["points"].items())[-3:],flush=True)
    query=(r'sid:gassco\past_events meta.dates_max>=2023-01-01 meta.dates_min<=2025-12-31 '
           r'source_obj.affected_asset_or_unit=(Visund,"Ormen Lange",Nyhamna) '
           r'NOT source_obj.event_status="Dismissed" @asof:2025-12-31T23:59:59')
    rows=list(conn.scroll(query,fields=["unit","frequency","source_obj","source_url","timezone"],df="2023-01-01",dt="2025-12-31T23:59:59",max_points=-1,max_series=2000,serializer=shooju.pd_series))
    if len(rows)>=2000: raise ValueError("Historical catalogue truncated")
    records=[{"sid":r["series_id"].split("@")[0],"fields":r.get("fields",{}),"points":{str(d):float(v) for d,v in r.get("points",{}).items()}} for r in rows]
    write("historical-event-records.json", {"query":query,"cutoff":"2025-12-31T23:59:59","retrieved_at":datetime.now(timezone.utc).isoformat(),"records":records})
    print("Historical capacity records",len(records),flush=True)
    rows=list(conn.scroll(r'Nyhamna source=Gassco NOT sid:gassco\past_events',fields=["description","unit","frequency","source","lifecycle_stage"],max_points=0,max_series=100))
    write("throughput-discovery.json",rows)
    print("GASSCO NYHAMNA",len(rows),flush=True)
    for r in rows: print(r,flush=True)


def current_book():
    w=read(OUT/"workbook.json")
    sha=w["registration"]["sources"]["production"]["sha256"]
    return read(STATE/"parsed"/(sha+"-ooxml-1.json"))


def collect_baseline():
    import sqlite3
    w=read(OUT/"workbook.json")
    with sqlite3.connect((STATE/"review.sqlite").as_uri()+"?mode=ro",uri=True) as db:
        row=db.execute("SELECT payload FROM runs WHERE json_extract(payload,'$.registration_id')=? AND json_extract(payload,'$.reporting_month')='2026-11' ORDER BY rowid DESC LIMIT 1",(w["registration"]["id"],)).fetchone()
    if row:
        b=json.loads(row[0])
        out={k:b.get(k) for k in ["registration_id","requested_as_of","data_as_of","generated_at","run_id"]}
        out["diagnostics"]=b["production"]["diagnostics"]
        out["conditional_forecast"]=b["production"].get("conditional_forecast")
        out["selected_forecast"]=b["maintenance"].get("selected_forecast")
        out["production_rates"]=b["maintenance"].get("production_rates")
        write("current-dashboard-baseline.json",out)
        print("LATEST DASHBOARD",out["requested_as_of"],out["data_as_of"],out["diagnostics"],flush=True)
    else:
        write("current-dashboard-baseline.json",{"available":False,"reason":"No saved run for the pinned current workbook"})




def norm(text):
    import unicodedata
    return ''.join(c for c in unicodedata.normalize("NFKD",str(text)).upper() if c.isalnum())


def quantile(values, fraction):
    values=sorted(values)
    j=(len(values)-1)*fraction
    a=int(j)
    return values[a]+(values[min(a+1,len(values)-1)]-values[a])*(j-a)


def triplets(filename):
    from norway import site_impacts
    capture=read(OUT/filename)
    events,warnings=site_impacts.triplets(capture["records"],capture["cutoff"])
    if warnings:
        if filename!="historical-event-records.json": raise ValueError(warnings)
        write("historical-capacity-failures.json", {"warnings":warnings,"affected_work":"2024-2025 event-impact error evaluation blocked; no sign repair or filled zeros", "unaffected_work":"2023 complete matching triplets and current November pilot"})
    return events


def integrate(events, month, throughput, *, network=False, proportional=False):
    """Integrate binding restrictions before day averaging, at original timestamps.

    Event technical capacities can already reflect another notice. Minimum
    available capacity, relative to one asset ceiling, avoids summing notices.
    Nyhamna is then applied to surviving feeds rather than added to their loss.
    """
    import pandas as pd
    # pandas/numpy emit this during timestamp arithmetic in the installed
    # environment; it does not change the explicit one-hour interval below.
    warnings.filterwarnings("ignore", message="The 'generic' unit for NumPy timedelta is deprecated", category=DeprecationWarning)
    from norway.maintenance import calendar_dates
    days=calendar_dates(month)
    boundaries=[pd.Timestamp(d,tz="Europe/Oslo").tz_convert("UTC") for d in days]
    end=(pd.Timestamp(days[-1],tz="Europe/Oslo")+pd.DateOffset(days=1)).tz_convert("UTC")
    start=boundaries[0]
    boundaries.append(end)
    changes=defaultdict(list)
    ceilings={}
    for index,e in enumerate(events):
        asset=e["asset"]
        for t,u in e["unavailable"].items():
            if t>=end or t<start-pd.Timedelta(hours=1): continue
            stop=t+pd.Timedelta(hours=1)
            if not u or t>=end or stop<=start: continue
            a,b=max(t,start),min(stop,end)
            ceilings[asset]=max(ceilings.get(asset,0.),e["technical"][t])
            changes[a].append((index,e["available"][t],e["technical"][t],u))
            changes[b].append((index,None,None,None))
    timeline=sorted(set(boundaries)|set(changes))
    active={}
    profiles={a:dict.fromkeys(days,0.) for a in ceilings}
    profiles["Nyhamna additional after field constraints"]=dict.fromkeys(days,0.)
    capacity={a:dict.fromkeys(days,0.) for a in ceilings}
    for t,stop in zip(timeline,timeline[1:]):
        for i,a,c,u in sorted(changes.get(t,[]),key=lambda x:x[1] is not None):
            if a is None: active.pop(i,None)
            else: active[i]=(a,c,u)
        day=t.tz_convert("Europe/Oslo").date().isoformat()
        hours=(pd.Timestamp(day,tz="Europe/Oslo")+pd.DateOffset(days=1)-pd.Timestamp(day,tz="Europe/Oslo")).total_seconds()/3600
        weight=(stop-t).total_seconds()/3600/hours
        loss={}
        available={}
        for asset,C in ceilings.items():
            A=min([v[0] for i,v in active.items() if events[i]["asset"]==asset],default=C)
            available[asset]=A
            unavailable=max(0.,C-A)
            q=throughput.get(asset,.8*C)
            q=min(q,C)
            loss[asset]=(.8*unavailable if proportional else max(0.,q-A))
            profiles[asset][day]+=loss[asset]*weight
            capacity[asset][day]+=unavailable*weight
        if network and "Nyhamna" in ceilings:
            feeds=["Ormen Lange","Aasta Hansteen","Dvalin"]
            after_fields=sum(max(0.,throughput[a]-loss.get(a,0.)) for a in feeds)
            plant_limit=available["Nyhamna"]
            # Also net serial field/plant losses in the fixed-share comparator.
            extra=(max(0.,loss["Nyhamna"]-sum(loss.get(a,0.) for a in feeds))
                   if proportional else max(0.,after_fields-plant_limit))
            profiles["Nyhamna additional after field constraints"][day]+=extra*weight
    return profiles,capacity,ceilings


def calculate():
    from norway import maintenance, production, workbook_calendar
    from norway.workbooks import cell
    book=current_book()
    w=read(OUT/"workbook.json")
    dates=maintenance.calendar_dates("2026-11")
    actual_record=read(OUT/"current-actuals.json")["records"][0]
    actual={str(t)[:10]:v for t,v in actual_record["points"].items()}
    elapsed=sorted(d for d in actual if d in dates)
    assert elapsed==dates[:len(elapsed)]
    remaining=dates[len(elapsed):]
    D,E,R=len(dates),len(elapsed),len(remaining)
    M=statistics.mean(actual.values())
    events=triplets("current-event-records.json")
    events=[e for e in events if any(v>0 and t.tz_convert("Europe/Oslo").date().isoformat()[:7]=="2026-11" for t,v in e["unavailable"].items())]
    monthly={}
    for record in read(OUT/"monthly-field-actuals.json")["records"]:
        assert record["fields"]["unit"]=="bcm" and record["fields"]["frequency"]=="monthly"
        name=record["fields"]["source_obj"]["discovery_field_name"]
        monthly[norm(name)]={str(d)[:7]:1000*v/calendar.monthrange(int(str(d)[:4]),int(str(d)[5:7]))[1] for d,v in record["points"].items()}
    fields={norm(f["field"]):f for f in w["deductions"]}
    q={"Visund":fields["VISUND"]["gross_mcm_d"],"Ormen Lange":fields["ORMENLANGE"]["gross_mcm_d"],"Aasta Hansteen":fields["AASTAHANSTEEN"]["gross_mcm_d"],"Dvalin":fields["DVALIN"]["gross_mcm_d"]}
    profiles,capacity,ceilings=integrate(events,"2026-11",q,network=True)
    fixed,_,_=integrate(events,"2026-11",q,network=True,proportional=True)
    selected=["Visund","Ormen Lange","Dvalin","Nyhamna additional after field constraints"]
    # Dvalin is included once because it shares Nyhamna's feed constraint.
    loss={d:sum(profiles[a][d] for a in selected) for d in dates}
    KE=-statistics.mean(loss[d] for d in elapsed)
    KR=-statistics.mean(loss[d] for d in remaining)
    delta=R/D*(KR-KE)
    daily={r["sid"].lower():r for r in read(OUT/"current-model-profiles.json")["records"].values()}
    with __import__('unittest.mock',fromlist=['patch']).patch.object(maintenance.sources,"cached_read",side_effect=AssertionError("No cache writes allowed")):
        evidence=maintenance.analyse(None,book,466,"2026-11",elapsed[-1],live=False)
    evidence["daily_model_profiles"]=[{"sid":r["sid"],"profile_mcm_d":[r["points"].get(d) for d in dates]} for r in daily.values()]
    calendar_audit=workbook_calendar.reconstruct(book,466,evidence,w["forecast"])
    # Only maintenance paths are retained. No dated daily Excel production
    # forecast is claimed or used in the MTD calculation.
    calendar_audit.pop("daily_mcm_d")
    for item in calendar_audit["mapping"]+calendar_audit["indirect_mapping"]:
        item.pop("daily_net_mcm_d",None)
        item.pop("daily_national_deviation_mcm_d",None)
    write("workbook-maintenance-paths.json",calendar_audit)
    embedded_loss={d:0. for d in dates}
    embedded_cases={}
    for asset in ["VISUND","ORMENLANGE","DVALIN"]:
        f=fields[asset]
        row=next(r for r in calendar_audit["mapping"] if r["column"]==f["column"])
        if not row["quantified"]: raise ValueError("Embedded path unmatched: "+asset)
        no_loss=maintenance.evaluate(maintenance.tree(f["net_formula"]),lambda sn,a:0. if sn==production.SHEET and a==f["deduction_cell"].split("!")[1] else cell(book,sn,a),production.SHEET)
        # Excel clips its monthly mean once. Its source deduction profile is
        # retained as an input schedule, without claiming daily net forecasts.
        source=daily[row["daily_source_sid"].lower()]["points"]
        monthly_effect=no_loss-f["net_forecast_mcm_d"]
        path={d:source[d] for d in dates}
        assert abs(statistics.mean(path.values())-monthly_effect)<1e-8
        embedded_cases[asset]=path
        for d in dates: embedded_loss[d]+=path[d]
    workbook_effects=[]
    overrides={}
    for f in w["deductions"]:
        address=f["deduction_cell"].split("!")[1]
        without=maintenance.evaluate(maintenance.tree(f["net_formula"]),
            lambda sn,a:0. if sn==production.SHEET and a==address else cell(book,sn,a),production.SHEET)
        net_address=f["net_cell"].split("!")[1]
        overrides[net_address]=without
        national=production.downstream(book,466,{net_address:without},include_publication=False)["HN466"]-w["forecast"]
        workbook_effects.append({**{k:f[k] for k in ["field","source_cell","deduction_cell","net_cell","gross_cell","gross_mcm_d","effective_deduction_mcm_d","net_forecast_mcm_d","manual_offset_mcm_d","net_formula","deduction_formula"]},
            "embedded_HN_effect":-national,"path":"direct"})
    troll=next(r for r in calendar_audit["indirect_mapping"] if r["field"]=="TROLL")
    troll_effect=troll["embedded_monthly_source_mcm_d"]*troll["gas_sensitivity_per_model_deduction"]
    overrides["L466"]=cell(book,production.SHEET,"L466")-troll_effect
    workbook_effects.append({"field":"TROLL","source_cell":"maintenance!B97","deduction_cell":"regression_Troll inputs!D75","net_cell":"Production mcm_d!L466","effective_deduction_mcm_d":troll["embedded_monthly_source_mcm_d"],"embedded_HN_effect":troll_effect,"path":"indirect regression","net_formula":troll["formula"],"deduction_formula":troll["formula_trace"]["regression_Troll inputs!D75"]["formula"]})
    no_mapped=production.downstream(book,466,overrides,include_publication=False)["HN466"]
    assert abs(w["forecast"]-no_mapped-sum(r["embedded_HN_effect"] for r in workbook_effects))<1e-8
    inventory=[]
    import pandas as pd
    extent_capture=read(OUT/"event-extent-records.json")
    extents={r["fields"]["source_obj"]["event_id"]:r for r in extent_capture["records"]}
    asset_reconciliation=[]
    for asset in sorted(ceilings):
        model=next((r for r in w["embedded"] if norm(r["asset"])==norm(asset)),None)
        mapping=w["source_mappings"].get(norm(asset))
        source=next((r for r in daily.values() if mapping and r["sid"].rsplit("\\",1)[-1]==mapping["sid"].rsplit("\\",1)[-1]),None)
        schedule=source["points"] if source else None
        diffs={d:capacity[asset][d]-schedule[d] for d in dates} if schedule else None
        matched=diffs is not None and max(abs(v) for v in diffs.values())<1e-6
        selected_asset=asset in ["Visund","Ormen Lange","Dvalin","Nyhamna"]
        estimate=profiles["Nyhamna additional after field constraints"] if asset=="Nyhamna" else profiles[asset]
        asset_reconciliation.append({"asset":asset,"workbook_source":model["cell"] if model else None,"workbook_input":model["value"] if model else None,"merged_capacity_loss_monthly":statistics.mean(capacity[asset].values()),"schedule_matches":matched,"daily_capacity_minus_workbook_proxy":diffs,
            "reconciliation":"Asset input and dated schedule compatible; event identity/vintage unproven" if matched else "Asset input present; current dated schedule differs" if model else "No dedicated maintenance column; inclusion elsewhere unproven",
            "estimate_monthly_loss":statistics.mean(estimate.values()) if selected_asset else statistics.mean(fixed[asset].values()),
            "estimate_basis":"Selected throughput/network assumption" if selected_asset else "Explicit 80% of merged capacity loss scenario; no scope/routing verification",
            "fallback_lower":0. if not selected_asset else None,"fallback_upper":statistics.mean(capacity[asset].values()) if not selected_asset else None,
            "additive_nationally":False})
    for e in events:
        unavailable={str(t):v for t,v in e["unavailable"].items()}
        dp=maintenance.event_daily(unavailable,{"unit":"mcm/d","timezone":"Europe/Oslo"},"2026-11")
        positive=[d for d,v in dp.items() if v>0]
        isolated,_,_=integrate([e],"2026-11",q,network=True)
        asset=e["asset"]
        f=fields.get(norm(asset))
        model=next((r for r in w["embedded"] if norm(r["asset"])==norm(asset)),None)
        inv={"event_id":e["event_id"],"asset":asset,"revision":e["revision"],
            "published_at":e["publication_at"],"start_in_month":min(positive),"end_in_month":max(positive),
            "metadata":e["metadata"],"unit":"mcm/d","technical_peak":max(e["technical"].values()),
            "unavailable_peak":max(e["unavailable"].values()),"mean_unavailable_in_month":sum(dp.values())/D,
            "workbook_source_cell":model["cell"] if model else None,
            "embedded_asset_deduction":model["value"] if model else None,
            "production_deduction_cell":f["deduction_cell"] if f else None,
            "production_net_cell":f["net_cell"] if f else None,
            "asset_group":"Nyhamna feeds" if asset in ["Nyhamna","Ormen Lange","Dvalin"] else asset}
        # Replace the earlier headroom fallback: unknown asset throughput must
        # not create silent zero losses. Each remaining notice gets an explicit
        # numerical capacity-share scenario, kept outside the selected total.
        chosen=asset in ["Visund","Ormen Lange","Nyhamna","Dvalin"]
        interval={pd.Timestamp(t).tz_localize("UTC"):v for t,v in extents[e["event_id"]]["points"].items() if v>0}
        inv.update(start_utc=min(interval).isoformat(),end_exclusive_utc=(max(interval)+pd.Timedelta(hours=1)).isoformat(),
            time_basis="Inferred one-hour source intervals; not original notice timestamp text",
            isolated_monthly_estimate_not_additive=statistics.mean(isolated["Nyhamna additional after field constraints" if asset=="Nyhamna" else asset].values()) if chosen else .8*statistics.mean(dp.values()),
            fixed80_isolated_comparator=.8*statistics.mean(dp.values()),
            event_specific_inclusion_proven=False,
            reconciliation=next(r["reconciliation"] for r in asset_reconciliation if r["asset"]==asset),
            interpretation="Selected network/throughput case; isolated event result cannot be summed" if chosen else "Explicit 80% unavailable-capacity fallback scenario; asset scope/routing unresolved")
        active=[t for t,v in e["unavailable"].items() if v>0]
        inv["overlap_ids"]=[other["event_id"] for other in events if other["asset"]==asset and other["event_id"]!=e["event_id"] and any(t<max(other["unavailable"])+pd.Timedelta(hours=1) and t+pd.Timedelta(hours=1)>min(other["unavailable"]) for t in active)]
        if asset=="Troll":
            inv.update(production_deduction_cell="regression_Troll inputs!D75",production_net_cell="Production mcm_d!L466")
        inventory.append(inv)
    historical=triplets("historical-event-records.json")
    evaluation=[]
    utilization={}
    historical_profiles={}
    # Freeze the development period. 2026 outcomes are never scored or tuned.
    for asset in ["Visund","Ormen Lange"]:
        observed=monthly[norm(asset)]
        clean=[]
        for year in [2023]:
            for m in range(1,13):
                month=f"{year}-{m:02}"
                p,c,C=integrate([e for e in historical if e["asset"]==asset],month,{asset:1.e6})
                u=statistics.mean(c.get(asset,dict.fromkeys(maintenance.calendar_dates(month),0.)).values())
                historical_profiles[(asset,month)]=(p,c,C,u)
                if u<.05*ceilings[asset] and month in observed: clean.append(observed[month])
        recent=[observed[m] for m in sorted(observed) if m.startswith("2026")][-3:]
        dev=[v for m,v in observed.items() if "2023"<=m[:4]<= "2025"]
        utilization[asset]={"rated_event_capacity":ceilings[asset],"normal_2023_median":statistics.median(clean) if clean else None,"normal_2023_p95":quantile(clean,.95) if clean else None,"normal_2023_max":max(clean) if clean else None,"all_2023_2025_achieved_p95":quantile(dev,.95),"all_2023_2025_achieved_max":max(dev),"recent_reported_rates":recent,"recent_median":statistics.median(recent),"workbook_no_maintenance_rate":q[asset],"clean_months":len(clean)}
        for month in sorted(m for a,m in historical_profiles if a==asset):
            _,c,C,u=historical_profiles[(asset,month)]
            if not u or month not in observed: continue
            dt=__import__('datetime').date.fromisoformat(month+"-01")
            prior=(dt-__import__('datetime').timedelta(days=1)).isoformat()[:7]
            following=(dt+__import__('datetime').timedelta(days=32)).isoformat()[:7]
            if prior not in observed or following not in observed or not (prior[:4]==following[:4]=="2023"):continue
            if any(historical_profiles.get((asset,m),(None,None,None,999.))[3]>.05*ceilings[asset] for m in [prior,following]):continue
            normal=(observed[prior]+observed[following])/2
            p,_,_=integrate([e for e in historical if e["asset"]==asset],month,{asset:normal})
            predicted=statistics.mean(p[asset].values())
            actual_deficit=normal-observed[month]
            evaluation.append({"asset":asset,"month":month,"counterfactual":normal,"observed":observed[month],"observed_deficit":actual_deficit,"headroom_estimate":predicted,"fixed_80_percent":.8*u,"zero":0.,"prior_month":prior,"following_month":following})
    metrics={}
    for method in ["zero","fixed_80_percent","headroom_estimate"]:
        errors=[r[method]-r["observed_deficit"] for r in evaluation]
        metrics[method]={"mae":statistics.mean(abs(e) for e in errors),"bias":statistics.mean(errors),"rmse":(statistics.mean(e*e for e in errors))**.5,"comparisons":len(errors)} if errors else None
    # A whole-month shared shutdown gives an interpretable physical check when
    # isolated partial-outage field comparisons do not pass the coverage rules.
    # Counterfactual inputs precede the outage; no parameters are fitted.
    feed_names=["Ormen Lange","Aasta Hansteen","Dvalin"]
    hq={a:statistics.mean(monthly[norm(a)][m] for m in ["2023-02","2023-03"]) for a in feed_names}
    hp,hc,hC=integrate(historical,"2023-06",hq,network=True)
    normal_total=sum(hq.values())
    observed_total=sum(monthly[norm(a)]["2023-06"] for a in feed_names)
    predicted_network=statistics.mean(hp["Ormen Lange"][d]+hp["Nyhamna additional after field constraints"][d] for d in maintenance.calendar_dates("2023-06"))
    fixed_plant=.8*statistics.mean(hc["Nyhamna"].values())
    observed_deficit=normal_total-observed_total
    history_case={"month":"2023-06","assets":feed_names,"normal_reference_months":["2023-02","2023-03"],"normal_rates":hq,"normal_total":normal_total,"observed_total":observed_total,"observed_deficit":observed_deficit,"network_loss":predicted_network,"fixed_80_percent_loss":fixed_plant,"zero_loss":0.,"errors":{"zero":-observed_deficit,"fixed_80_percent":fixed_plant-observed_deficit,"network":predicted_network-observed_deficit},"interpretation":"Retrospective whole-month shutdown sanity check; monthly saleable feed proxy, not independent real-time forecast validation"}
    selected_rows=[]
    for asset in selected:
        l=profiles[asset]
        e=-statistics.mean(l[d] for d in elapsed)
        r=-statistics.mean(l[d] for d in remaining)
        emb=embedded_cases.get(norm(asset),dict.fromkeys(dates,0.))
        selected_rows.append({"asset":asset,"K_elapsed":e,"K_remaining":r,"delta_known":R/D*(r-e),"monthly_loss":statistics.mean(l.values()),"embedded_monthly_loss":statistics.mean(emb.values()),"remaining_difference_from_embedded":sum(emb[d]-l[d] for d in remaining)/D})
    # Removing only the selected embedded monthly deductions retains every other
    # workbook assumption. This gives an alternative, equivalent accounting.
    KX=-statistics.mean(embedded_loss.values())
    K=-statistics.mean(loss.values())
    G_X=w["forecast"]-KX
    G_E=M-KE
    nonmaintenance_gap=G_E-G_X
    workbook_increment=K-KX
    assert abs(nonmaintenance_gap+workbook_increment-(M+delta-w["forecast"]))<1e-8
    sensitivity=[]
    for label,qv in [("Workbook no-maintenance rates",q),("Recent reported medians used directly",{**q,**{a:utilization[a]["recent_median"] for a in ["Visund","Ormen Lange"]}}),("Historical high utilisation capped at current event capacity",{**q,**{a:min(ceilings[a],utilization[a]["all_2023_2025_achieved_p95"]) for a in ["Visund","Ormen Lange"]}})]:
        pp,_,_=integrate(events,"2026-11",qv,network=True)
        ll={d:sum(pp[a][d] for a in selected) for d in dates}
        change=R/D*(statistics.mean(ll[d] for d in elapsed)-statistics.mean(ll[d] for d in remaining))
        sensitivity.append({"case":label,"assumed_rates":qv,"delta_known":change,"partial_residual":M+change-w["forecast"],"Nyhamna_additional_monthly_loss":statistics.mean(pp["Nyhamna additional after field constraints"].values())})
    results={"month":"2026-11","as_of_observations":elapsed[-1],"D":D,"E":E,"R":R,"workbook_forecast":w["forecast"],"actual_mtd":M,"current_deviation":M-w["forecast"],"K_elapsed":KE,"K_remaining":KR,"selected_delta_known":delta,"selected_monthly_outlook_before_unknown":M+delta,"selected_residual_before_unknown_and_fields":M+delta-w["forecast"],"selected_cases":selected_rows,"selected_daily_loss":loss,"embedded_selected_daily_loss":embedded_loss,"physical_minus_embedded_monthly_effect":workbook_increment,"remaining_physical_minus_embedded_monthly_effect":sum(embedded_loss[d]-loss[d] for d in remaining)/D,"accounting":{"embedded_K_X":KX,"physical_K":K,"workbook_without_selected_deductions":G_X,"MTD_without_selected_loss":G_E,"other_operating_gap":nonmaintenance_gap,"physical_minus_workbook_effect":workbook_increment},"inventory":inventory,"profiles":profiles,"capacity_profiles":capacity,"fixed_profiles":fixed,"throughput_assumptions":q,"ceilings":ceilings,"utilization":utilization,"evaluation":evaluation,"metrics":metrics,"historical_worked_case":history_case,"sensitivity":sensitivity,"monthly_actual_rates":monthly,"actual_daily":actual,"not_a_complete_national_known_effect":True}
    fixed_loss={d:sum(fixed[a][d] for a in selected) for d in dates}
    fixed_delta=R/D*(statistics.mean(fixed_loss[d] for d in elapsed)-statistics.mean(fixed_loss[d] for d in remaining))
    results.update(workbook_effects=workbook_effects,workbook_without_mapped_maintenance=no_mapped,
        workbook_aggregate_formulas={a:cell(book,production.SHEET,a,True) for a in ["HB466","HC466","HD466","HE466","HF466","HG466","HN466","HM466"]},
        asset_reconciliation=asset_reconciliation,fixed_selected_daily_loss=fixed_loss,
        baseline_comparison=[{"method":"Zero known change applied","delta_known":0.,"partial_residual":M-w["forecast"]},
            {"method":"Fixed 80% capacity loss; serial overlap netted","delta_known":fixed_delta,"partial_residual":M+fixed_delta-w["forecast"]},
            {"method":"Selected throughput/network estimate","delta_known":delta,"partial_residual":M+delta-w["forecast"]}])
    # Marketed-gas feed proxy, not measured plant inlet throughput. Historic
    # achieved levels describe physical scale without fitting an outage factor.
    feed_months=sorted(set.intersection(*(set(monthly[norm(a)]) for a in feed_names)))
    feed_rates={m:sum(monthly[norm(a)][m] for a in feed_names) for m in feed_months}
    development=[v for m,v in feed_rates.items() if "2023"<=m[:4]<="2025"]
    recent=[v for m,v in feed_rates.items() if m.startswith("2026")][-3:]
    results["nyhamna_feed_proxy"]={"monthly_rates":feed_rates,
        "achieved_2023_2025_p95":quantile(development,.95),
        "achieved_2023_2025_max":max(development),"recent_reported_rates":recent,
        "recent_median":statistics.median(recent),
        "definition":"Sum of monthly NPD marketed gas for Ormen Lange, Aasta Hansteen and Dvalin; not measured plant inlet, not unconstrained normal utilisation"}
    # Only the selected physical scopes have central throughput estimates.
    # Other assets are represented by explicit fallback scenarios, not these
    # unused default-headroom diagnostics from the shared interval integrator.
    results["profiles"]={a:profiles[a] for a in selected}
    write("results.json",results)
    print(json.dumps({k:results[k] for k in ["workbook_forecast","actual_mtd","selected_delta_known","selected_residual_before_unknown_and_fields","accounting","historical_worked_case","sensitivity"]},indent=2,ensure_ascii=True),flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--collect",action="store_true")
    parser.add_argument("--collect-history",action="store_true")
    parser.add_argument("--baseline",action="store_true")
    parser.add_argument("--calculate",action="store_true")
    args = parser.parse_args()
    if args.collect:
        collect()
    elif args.collect_history:
        collect_history()
    elif args.baseline:
        collect_baseline()
    elif args.calculate:
        calculate()
    else:
        parser.print_help()
