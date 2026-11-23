"""Direct v2 arithmetic, report assets and preservation checks; no browser."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
from html.parser import HTMLParser
from importlib.metadata import version
import json
import math
import statistics
import subprocess
import xml.etree.ElementTree as ET

from norway.analysis.maintenance_impact_reconciliation import BASE, OUT, ROOT, read, save, sha


class ReportParser(HTMLParser):
    def __init__(self):
        super().__init__(); self.links=[]; self.ids=[]; self.text=[]; self.stack=[]
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if "href" in attrs:self.links.append(attrs["href"])
        if "src" in attrs:self.links.append(attrs["src"])
        if "id" in attrs:self.ids.append(attrs["id"])
        if tag in ["html","head","body","main","table","tr","td","th","details","script"]:self.stack.append(tag)
    def handle_endtag(self,tag):
        if tag in ["html","head","body","main","table","tr","td","th","details","script"]:
            assert self.stack.pop()==tag,tag
    def handle_data(self,data):self.text.append(data)


def close(a,b):assert math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-9),(a,b)


def run():
    r=read(OUT/"results.json"); parent=read(BASE/"results.json")
    checks=[]
    for e in r["inventory"]:
        assert e["unit"]=="mcm/d" and e["calendar_denominator_days"]==30
        close(e["mean_unavailable_in_month"],e["full_month_capacity_mean"])
        close(e["fixed80_isolated_comparator"],.8*e["full_month_capacity_mean"])
        close(e["old_fixed80_isolated_comparator"],e["fixed80_isolated_comparator"]*30/e["sparse_calendar_dates"])
        if e["fallback_lower_monthly"] is not None:
            close(e["isolated_monthly_estimate_not_additive"],e["fixed80_isolated_comparator"])
            close(e["old_isolated_monthly_estimate_not_additive"],e["isolated_monthly_estimate_not_additive"]*30/e["sparse_calendar_dates"])
    checks.append("All 24 event estimates/comparators use documented full-month denominator; exact sparse inflation reproduced")
    for a in r["assets"]:
        notices=[e for e in r["inventory"] if e["asset"]==a["asset"]]
        close(sum(e["joint_asset_attribution_monthly"] for e in notices),a["merged_asset_standalone_monthly_loss"])
        close(a["merged_asset_standalone_monthly_loss"],a["workbook"]["estimate_monthly_loss"])
    c=r["central"]
    close(sum(c["notice_network_allocation"].values()),c["monthly_loss"])
    close(sum(a["selected_network_contribution"] or 0. for a in r["assets"]),c["monthly_loss"])
    assert len(c["total_daily"])==30
    close(c["delta_known"],.5*(c["K_remaining"]-c["K_elapsed"]))
    close(c["delta_known"],parent["selected_delta_known"])
    close(statistics.mean(c["total_daily"].values()),c["monthly_loss"])
    close(parent["actual_mtd"]+c["delta_known"]-parent["workbook_forecast"],parent["selected_residual_before_unknown_and_fields"])
    checks.append("Notice→asset→selected-network ledger sums; dense daily/monthly/MTD/workbook identities; all parent asset estimates unchanged")
    anomalies=r["historical_anomalies"]
    assert len(anomalies)==14 and sum(a["signed_identity_valid"] for a in anomalies)==12
    assert not any(a["admitted_to_absolute_loss_engine"] for a in anomalies)
    bad=[a for a in anomalies if not a["signed_identity_valid"]]
    assert {a["event_id"] for a in bad}=={"2024-267","2025-292-A"}
    assert not any(a["other_same_asset_temporal_overlaps_in_capture"] for a in bad)
    checks.append("12 relative recoveries retained as excluded; two unresolved Nyhamna identities have no captured same-plant temporal overlap")
    rows=r["evaluation"]["comparisons"]
    assert len(rows)==7 and len(r["evaluation"]["exclusions"])==41
    assert {v["asset"] for v in rows}=={"Visund"}
    for v in rows:
        assert v["target"]<"2026" and len(v["normal_reference_months"])==6
        assert max(v["normal_reference_months"])<v["target"]
        for method in ["zero","fixed80","throughput"]:
            close(v[method+"_error"],v[method+"_prediction"]-v["target_observed"])
    for m in r["evaluation"]["metrics"]:
        errors=[v[m["method"]+"_error"] for v in rows]
        close(m["MAE"],statistics.mean(abs(e) for e in errors))
        close(m["RMSE"],statistics.mean(e*e for e in errors)**.5)
        close(m["bias"],statistics.mean(errors))
    for t in r["scope_thresholds"]:
        close(t["first_binding_other_feed"],t["restricted_plant_available"]/t["alpha"]-t["surviving_known_feed"])
    assert any(not v["feasible"] for v in r["scope_grid"])
    checks.append("Pre-2026 pair coverage, prior-only references, all error metrics and scope thresholds independently recomputed")

    specs=read(OUT/"figures.json")
    fig=specs["event-correction"]
    by_label={e["event_id"]:e for e in r["inventory"]}
    for i,label in enumerate(fig["data"][0]["y"]):
        event=by_label[label.split(" · ")[-1]]
        close(fig["data"][0]["x"][i],event["old_isolated_monthly_estimate_not_additive"])
        close(fig["data"][1]["x"][i],event["isolated_monthly_estimate_not_additive"])
    for i,method in enumerate(["zero","fixed80","throughput"]):
        trace=specs["historical-errors"]["data"][i]
        assert trace["x"]==[v["target"] for v in rows]
        assert trace["y"]==[v[method+"_error"] for v in rows]
    for trace in specs["scope-sensitivity"]["data"]:
        alpha=float(trace["name"].split()[-1])
        assert trace["y"]==[v.get("delta_known") for v in r["scope_grid"] if v["alpha"]==alpha]
    for trace in specs["daily-loss"]["data"]:
        assert trace["y"]==list(c["losses"][trace["name"]].values())
    for i,a in enumerate(["Visund","Ormen Lange","Dvalin","Nyhamna"]):
        asset=next(v for v in r["assets"] if v["asset"]==a)
        close(specs["joint-accounting"]["data"][1]["y"][i],asset["merged_asset_standalone_monthly_loss"])
        close(specs["joint-accounting"]["data"][2]["y"][i],asset["selected_network_contribution"])
    html=(OUT/"report.html").read_text(encoding="utf-8")
    parser=ReportParser(); parser.feed(html); parser.close()
    assert not parser.stack and len(parser.ids)==len(set(parser.ids))
    assert set(parser.ids)==set(specs)
    embedded=html.split("const figures=",1)[1].split(";for(const [id,f]",1)[0].replace("<\\/","</")
    assert json.loads(embedded)==specs
    for link in parser.links:
        assert not link.startswith(("http:","https:","//")),link
        if link.startswith("#"):continue
        assert (OUT/link).is_file() or link in ["verification.json","safety-after.json"],link
    assert (OUT/"plotly.min.js").stat().st_size>1_000_000
    assert 'responsive:true' in html and "Plotly.newPlot" in html and "Plotly.Plots.resize" in html
    for value in ["0.747","0.120",f"{c['delta_known']:.3f}","326.550","2.491","1.10","2.92"]:
        assert value in html,value
    for filename,expected in [("event-inventory.csv",r["inventory"]),("asset-reconciliation.csv",r["assets"]),("historical-comparisons.csv",rows)]:
        with (OUT/filename).open(encoding="utf-8-sig",newline="") as stream:
            actual=list(csv.DictReader(stream))
        assert len(actual)==len(expected)
        for observed,source in zip(actual,expected):
            for key,value in source.items():
                if isinstance(value,(float,int)) and not isinstance(value,bool):close(float(observed[key]),value)
    checks.append("All five Plotly specifications, embedded chart JSON, HTML structure/values, CSV coverage and local assets/links checked directly")

    tree=ET.parse(OUT/"tests.xml"); suites=tree.getroot()
    for suite in suites.iter("testsuite"):
        assert int(suite.get("failures","0"))==0 and int(suite.get("errors","0"))==0
    test_counts={key:sum(int(s.get(key,"0")) for s in suites.iter("testsuite")) for key in ["tests","failures","errors","skipped"]}
    before=read(OUT/"safety-before.json")
    current={path:sha(ROOT/path) if (ROOT/path).is_file() else None for path in before["files"]}
    changed=[path for path,value in current.items() if value!=before["files"][path]]
    head=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    save("safety-after.json",{"captured_at":datetime.now(timezone.utc).isoformat(),"head":head,"head_unchanged":head==before["head"],"changed_files":changed,"files":current,"all_unchanged":not changed and head==before["head"]})
    assert not changed,changed
    assert head==before["head"]
    sources=read(OUT/"sources.json")
    for source in sources["inputs"]:assert sha(OUT/source["path"])==source["sha256"]
    subprocess.run(["git","diff","--check","--","norway/analysis/maintenance_impact_reconciliation.py","norway/analysis/maintenance_reconciliation_report.py","norway/analysis/verify_maintenance_reconciliation.py","norway/tests/test_maintenance_impact_reconciliation.py"],cwd=ROOT,check=True)
    checks.append("Passing test XML; all original run files/code/tests, protected workbook/live paths, HEAD and Git index hashes unchanged")
    save("verification.json",{"verified_at":datetime.now(timezone.utc).isoformat(),"checks":checks,"tests":test_counts,"browser_rendered":False,"new_provider_requests":False,"dependencies_installed":False,"live_implementation":False,"limits":["Final browser/visual acceptance by user","Conditional retrospective development errors; not real-time forecasting validation","Complete national known-impact estimate remains unavailable"],"environment":{name:version(name) for name in ["pandas","numpy","plotly","pytest"]}})
    code=[ROOT/"norway/analysis"/name for name in ["maintenance_impact_reconciliation.py","maintenance_reconciliation_report.py","verify_maintenance_reconciliation.py"]]+[ROOT/"norway/tests/test_maintenance_impact_reconciliation.py"]
    save("manifest.json",{"generated_at":datetime.now(timezone.utc).isoformat(),"git_head":head,"parent":str(BASE.relative_to(ROOT)),"code":{str(p.relative_to(ROOT)):sha(p) for p in code},"restart_note":{"path":"docs/norwegian-review.md","sha256":sha(ROOT/"docs/norwegian-review.md")},"files":{p.name:sha(p) for p in sorted(OUT.iterdir()) if p.is_file() and p.name!="manifest.json"},"inputs":sources})
    for link in parser.links:
        if not link.startswith("#"):assert (OUT/link).is_file(),link
    print(json.dumps({"checks":len(checks),"tests":test_counts,"preserved_files":len(current),"output":str(OUT.relative_to(ROOT))},indent=2))


if __name__=="__main__":run()
