"""Research v2 regressions: calendar denominators, scope and joint accounting."""
from pathlib import Path
import json
import statistics

import pandas as pd
import pytest

from norway.analysis import maintenance_impact_reconciliation as model


def event(asset, C, U, *, identifier="test", start="2026-11-01", hours=24):
    stamps=pd.date_range(pd.Timestamp(start,tz="Europe/Oslo").tz_convert("UTC"),periods=hours,freq="h")
    return {"event_id":identifier,"asset":asset,"technical":dict.fromkeys(stamps,C),
            "available":dict.fromkeys(stamps,C-U),"unavailable":dict.fromkeys(stamps,U)}


Q={"Visund":4.,"Ormen Lange":10.,"Aasta Hansteen":8.,"Dvalin":2.}


@pytest.mark.parametrize("asset,C,U,start,hours,touched,expected",[
    ("Kristin",5.6,5.6,"2026-11-16T06:00",120,6,.7466666666666667),
    ("Njord",5.4,5.4,"2026-11-01T10:25",20,2,.12),
])
def test_sparse_notice_full_month_denominator(asset,C,U,start,hours,touched,expected):
    from norway.maintenance import event_daily
    e=event(asset,C,U,start=start,hours=hours)
    daily=event_daily({str(t):u for t,u in e["unavailable"].items()},
                      {"unit":"mcm/d","timezone":"Europe/Oslo"},"2026-11")
    assert len(daily)==touched
    assert .8*model.monthly_mean(daily,"2026-11")==pytest.approx(expected)
    assert .8*statistics.mean(daily.values())==pytest.approx(expected*30/touched)
    rows,ceilings=model.frames([e],"2026-11")
    result=model.physical(rows,ceilings,Q)
    assert model.monthly_mean(result["losses"][asset],"2026-11")==pytest.approx(expected)


def test_schedule_padding_is_calendar_specific():
    assert model.monthly_mean({"2024-02-01":29.},"2024-02")==1.
    with pytest.raises(ValueError,match="Out-of-month"):
        model.monthly_mean({"2024-03-01":1.},"2024-02")


def test_standalone_node_loss_and_joint_network_attribution_differ():
    events=[event("Ormen Lange",10,5,identifier="field1"),
            event("Ormen Lange",10,5,identifier="field2"),
            event("Nyhamna",25,13,identifier="plant")]
    rows,C=model.frames(events,"2026-11")
    r=model.physical(rows,C,Q,attribution=True)
    assert r["losses"]["Ormen Lange"]["2026-11-01"]==pytest.approx(5)
    assert r["losses"]["Nyhamna"]["2026-11-01"]==pytest.approx(8)
    assert r["losses"]["Nyhamna extra"]["2026-11-01"]==pytest.approx(3)
    assert r["monthly_loss"]==pytest.approx(8/30)
    assert r["notice_network_allocation"]==pytest.approx({"field1":2.5/30,"field2":2.5/30,"plant":3/30})
    assert r["notice_asset_allocation"]["plant"]==pytest.approx(8/30)
    assert sum(r["notice_network_allocation"].values())==pytest.approx(r["monthly_loss"])


def test_plant_capacity_conversion_and_infeasible_normal_scope():
    rows,C=model.frames([event("Ormen Lange",10,5),event("Nyhamna",25,10,identifier="plant")],"2026-11")
    r=model.physical(rows,C,Q,alpha=1.25)
    assert r["losses"]["Nyhamna extra"]["2026-11-01"]==pytest.approx(3)
    with pytest.raises(ValueError,match="Normal rate exceeds"):
        model.physical(rows,C,{**Q,"Ormen Lange":11})
    with pytest.raises(ValueError,match="baseline itself constrained"):
        model.physical(rows,C,Q,alpha=1.3)


def test_minute_offsets_and_dst_preserve_daily_rates():
    e=event("Visund",4,4,start="2026-10-25",hours=25)
    rows,C=model.frames([e],"2026-10")
    r=model.physical(rows,C,Q,month="2026-10")
    assert r["losses"]["Visund"]["2026-10-25"]==pytest.approx(4)
    assert model.monthly_mean(r["losses"]["Visund"],"2026-10")==pytest.approx(4/31)


def load_capture(name):
    path=model.BASE/name
    if not path.exists():pytest.skip("Private pinned pilot capture absent")
    return model.read(path)


def test_recoveries_classified_without_relaxing_absolute_adapter():
    from norway.site_impacts import triplets
    raw=load_capture("historical-event-records.json")
    anomalies=model.anomaly_audit(raw)
    assert sum(a["signed_identity_valid"] for a in anomalies)==12
    assert sum(not a["signed_identity_valid"] for a in anomalies)==2
    assert not any(a["admitted_to_absolute_loss_engine"] for a in anomalies)
    valid,_=triplets(raw["records"],raw["cutoff"])
    assert not ({e["event_id"] for e in valid}&{a["event_id"] for a in anomalies})
    assert model.month_touched(next(a for a in anomalies if a["event_id"]=="2024-267"),"2024-06")


def test_historical_scoring_filters_holdout_before_value_conversion(monkeypatch):
    # A held-out value that cannot be multiplied catches accidental use even
    # when a subsequent scoring filter would hide its contribution.
    class HeldOut:
        def __rmul__(self,other):raise AssertionError("Protected observation accessed")
    points={str(t):.3 for t in pd.date_range("2023-01-01","2025-12-01",freq="MS")}
    points["2026-01-01"]=HeldOut()
    records=[{"fields":{"source_obj":{"discovery_field_name":a}},"points":points} for a in ["VISUND","ORMEN LANGE"]]
    monkeypatch.setattr(model,"read",lambda path:{"records":records})
    monkeypatch.setattr(model,"save",lambda *args:None)
    rows=[event("Visund",15,3,start="2024-05-01")]
    result=model.historical_evaluation(rows,[])
    assert result["comparisons"]
    assert all(r["target"]<"2026" and max(r["normal_reference_months"])<r["target"] for r in result["comparisons"])


def test_pinned_v2_ledgers_and_original_accounting():
    path=model.OUT/"results.json"
    if not path.exists():pytest.skip("Run v2 calculation first")
    r=json.loads(path.read_text(encoding="utf-8"))
    old=load_capture("results.json")
    assert r["central"]["delta_known"]==pytest.approx(old["selected_delta_known"])
    for e in r["inventory"]:
        assert e["fixed80_isolated_comparator"]==pytest.approx(.8*e["full_month_capacity_mean"])
        assert e["calendar_denominator_days"]==30
    for a in r["assets"]:
        assert a["allocated_notice_asset_sum"]==pytest.approx(a["merged_asset_standalone_monthly_loss"])
    assert sum(a["selected_network_contribution"] or 0 for a in r["assets"])==pytest.approx(r["central"]["monthly_loss"])
    assert sum(r["central"]["notice_network_allocation"].values())==pytest.approx(r["central"]["monthly_loss"])
    assert all(row["target"]<"2026" for row in r["evaluation"]["comparisons"])
