"""Research-only physical and accounting invariants; no provider connections."""
import json
from pathlib import Path
import statistics

import pandas as pd
import pytest

from norway.analysis.maintenance_impact_pilot import integrate


def event(asset, capacity, unavailable, *, start="2026-11-01", hours=24):
    stamps = pd.date_range(pd.Timestamp(start, tz="Europe/Oslo").tz_convert("UTC"), periods=hours, freq="h")
    return {"asset":asset, "technical":dict.fromkeys(stamps,capacity),
            "available":dict.fromkeys(stamps,capacity-unavailable),
            "unavailable":dict.fromkeys(stamps,unavailable)}


def test_partial_day_and_month_weighting():
    p,_,_=integrate([event("test",10,10,hours=12)],"2026-11",{"test":4})
    assert p["test"]["2026-11-01"] == pytest.approx(2)
    assert statistics.mean(p["test"].values()) == pytest.approx(2/30)


def test_full_shutdown_cannot_lose_more_than_normal_production():
    p,_,_=integrate([event("test",10,10)],"2026-11",{"test":4})
    assert p["test"]["2026-11-01"] == pytest.approx(4)


def test_duplicate_shutdown_not_added():
    e=event("test",10,10)
    p,c,_=integrate([e,e],"2026-11",{"test":4})
    assert p["test"]["2026-11-01"] == pytest.approx(4)
    assert c["test"]["2026-11-01"] == pytest.approx(10)


def test_minimum_available_handles_inherited_technical_capacity():
    p,c,_=integrate([event("test",10,2),event("test",8,4)],"2026-11",{"test":9})
    assert c["test"]["2026-11-01"] == pytest.approx(6)
    assert p["test"]["2026-11-01"] == pytest.approx(5)


def test_nonbinding_plant_is_explicit_zero():
    q={"Ormen Lange":10,"Aasta Hansteen":8,"Dvalin":2}
    p,_,_=integrate([event("Nyhamna",30,5)],"2026-11",q,network=True)
    assert p["Nyhamna additional after field constraints"]["2026-11-01"] == 0


def test_shared_plant_only_deducts_surviving_feed():
    q={"Ormen Lange":10,"Aasta Hansteen":8,"Dvalin":2}
    events=[event("Ormen Lange",10,5),event("Nyhamna",25,13)]
    p,_,_=integrate(events,"2026-11",q,network=True)
    assert p["Ormen Lange"]["2026-11-01"] == pytest.approx(5)
    assert p["Nyhamna additional after field constraints"]["2026-11-01"] == pytest.approx(3)
    fixed,_,_=integrate(events,"2026-11",q,network=True,proportional=True)
    assert fixed["Ormen Lange"]["2026-11-01"]+fixed["Nyhamna additional after field constraints"]["2026-11-01"] == pytest.approx(10.4)


def test_dst_uses_actual_oslo_day_length():
    # 25-hour autumn clock-change day. Every hour at rate 4 still averages 4.
    p,_,_=integrate([event("test",10,10,start="2026-10-25",hours=25)],"2026-10",{"test":4})
    assert p["test"]["2026-10-25"] == pytest.approx(4)


def test_recovery_sign_and_equivalent_accounting():
    D,E,R=30,10,20
    M,F,KE,KR,KX=100,95,-12,-3,-5
    delta=R/D*(KR-KE)
    K=(E*KE+R*KR)/D
    assert delta == 6
    assert M+delta-F == pytest.approx((M-KE)-(F-KX)+(K-KX))


def test_saved_pilot_coverage_and_reconciliation():
    path=Path(__file__).resolve().parents[2]/"outputs/norway_review/maintenance-impact_20261116/results.json"
    if not path.exists():
        pytest.skip("Private pilot capture is not present")
    r=json.loads(path.read_text(encoding="utf-8"))
    assert (r["D"],r["E"],r["R"]) == (30,15,15)
    assert len(r["actual_daily"]) == 15
    assert len(r["inventory"]) == 24
    assert all(e["isolated_monthly_estimate_not_additive"]>=0 for e in r["inventory"])
    assert all(e["isolated_monthly_estimate_not_additive"]>0 for e in r["inventory"] if e["asset"] not in ["Nyhamna"])
    assert r["metrics"] == {"zero":None,"fixed_80_percent":None,"headroom_estimate":None}
    assert r["not_a_complete_national_known_effect"] is True
    delta=r["R"]/r["D"]*(r["K_remaining"]-r["K_elapsed"])
    assert delta == pytest.approx(r["selected_delta_known"])
    a=r["accounting"]
    assert a["other_operating_gap"]+a["physical_minus_workbook_effect"] == pytest.approx(r["selected_residual_before_unknown_and_fields"])
    assert r["workbook_without_mapped_maintenance"]+sum(e["embedded_HN_effect"] for e in r["workbook_effects"]) == pytest.approx(r["workbook_forecast"])
