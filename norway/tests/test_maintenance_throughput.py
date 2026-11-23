"""Physical invariants, information timing and pinned v3 reconciliation."""
import ast
import json
from pathlib import Path

import pandas as pd
import pytest

from norway.analysis import maintenance_throughput as physical
from norway.analysis.maintenance_impact_reconciliation import frames
from norway.analysis.maintenance_throughput_inputs import OUTPUT, V2
from norway.analysis.maintenance_throughput_research import load_monthly_rates


SCOPE = {"compatible": True, "explanation": "Synthetic matched-scope test", "status": "Test assumption",
         "production_unit": "mcm/d", "capacity_unit": "mcm/d"}


def notice(identifier, capacity, unavailable, start="2025-11-01", hours=24):
    stamps = pd.date_range(pd.Timestamp(start, tz="Europe/Oslo").tz_convert("UTC"), periods=hours, freq="h")
    return {"event_id": identifier, "asset": "field", "technical": dict.fromkeys(stamps, capacity),
            "available": dict.fromkeys(stamps, capacity - unavailable), "unavailable": dict.fromkeys(stamps, unavailable)}


def calculate(events, normal_rate=4, month="2025-11", capacity=10, scope=None):
    intervals, _ = frames(events, month, {"field": capacity})
    return physical.field_month_effects(intervals, month, "field", capacity, normal_rate, SCOPE if scope is None else scope)


def test_predefined_normals_use_only_six_months_before_origin():
    months = physical.preceding_months("2025-01")
    assert months == [f"2024-{month:02}" for month in range(7, 13)]
    observations = dict(zip(months, range(1, 7)))
    observations.update({"2025-01": 1000, "2026-01": 99999})
    assert physical.normal_throughput(observations, "2025-01", "rolling_max")["normal_throughput_mcm_d"] == 6
    assert physical.normal_throughput(observations, "2025-01", "p90")["normal_throughput_mcm_d"] == 5.5
    del observations["2024-08"]
    with pytest.raises(ValueError, match="Missing prior"):
        physical.normal_throughput(observations, "2025-01", "rolling_max")


@pytest.mark.parametrize("normal,technical,available,expected", [(4, 10, 7, 0), (9, 10, 7, 2), (12, 10, 7, 3), (4, 10, 0, 4)])
def test_requested_physical_mechanism(normal, technical, available, expected):
    without, with_maintenance, loss = physical.throughput_loss(normal, technical, available)
    assert loss == expected
    assert without - with_maintenance == loss
    assert 0 <= loss <= min(normal, technical)


@pytest.mark.parametrize("available", [-1, 11, float("nan")])
def test_inconsistent_source_capacity_is_rejected(available):
    with pytest.raises(ValueError):
        physical.throughput_loss(4, 10, available)


def test_sparse_partial_notice_uses_full_calendar_denominator():
    result = calculate([notice("partial", 10, 10, start="2025-11-01T12:25", hours=12)])
    assert len(result["daily"]) == 30
    assert sum(row["loss_mcm_d"] for row in result["daily"]) == pytest.approx(2)
    assert result["monthly_loss_mcm_d"] == pytest.approx(2 / 30)


def test_overlap_is_merged_before_loss_and_notice_allocation():
    events = [notice("one", 10, 10), notice("two", 10, 10)]
    result = calculate(events)
    assert result["monthly_loss_mcm_d"] == pytest.approx(4 / 30)
    assert result["monthly_unavailable_capacity_mcm_d"] == pytest.approx(10 / 30)
    assert result["notice_allocation_monthly_mcm_d"] == pytest.approx({"one": 2 / 30, "two": 2 / 30})
    inherited = calculate([notice("normal", 10, 2), notice("inherited", 8, 4)], normal_rate=7)
    assert inherited["monthly_loss_mcm_d"] == pytest.approx(3 / 30)


def test_nonbinding_capacity_is_explicit_zero_with_reason():
    result = calculate([notice("nonbinding", 10, 3)])
    assert result["monthly_loss_mcm_d"] == 0
    assert result["non_binding_day_equivalents"] == pytest.approx(1)
    assert result["examples"]["non_binding"]["available_capacity_mcm_d"] == 7
    assert result["examples"]["non_binding"]["normal_throughput_mcm_d"] == 4


def test_daylight_saving_and_missing_coverage_are_distinct():
    result = calculate([notice("dst", 10, 10, start="2025-10-26", hours=25)], month="2025-10")
    assert result["monthly_loss_mcm_d"] == pytest.approx(4 / 31)
    intervals, _ = frames([], "2025-11", {"field": 10})
    with pytest.raises(ValueError, match="Incomplete interval coverage"):
        physical.field_month_effects(intervals[:-1], "2025-11", "field", 10, 4, SCOPE)


@pytest.mark.parametrize("scope", [{}, {**SCOPE, "compatible": False}, {**SCOPE, "status": ""}, {**SCOPE, "capacity_unit": "GWh/d"}])
def test_unknown_or_invalid_scope_does_not_become_zero(scope):
    with pytest.raises(ValueError):
        calculate([], scope=scope)


def test_production_units_and_negative_accounting_observations():
    record = {"sid": "fixture", "fields": {"unit": "bcm", "frequency": "monthly", "energy_product": "natural_gas", "source_obj": {"discovery_field_name": "TEST"}},
              "points": {"2025-11-01": 0.3, "2025-10-01": -0.01, "2026-01-01": object()}}
    rates, provenance, excluded = load_monthly_rates([record])
    assert rates == {"TEST": {"2025-11": 10}}
    assert excluded[0]["month"] == "2025-10"
    assert excluded[0]["source_value_bcm"] == -0.01
    record["fields"]["unit"] = "mcm"
    with pytest.raises(ValueError, match="Incompatible monthly"):
        load_monthly_rates([record])


@pytest.mark.parametrize("unit,unavailable,admitted", [("mcm_d", 3, True), ("GWh/d", 3, False), ("mcm_d", -3, False)])
def test_existing_capacity_ingestion_retains_unit_and_signed_notice_gates(unit, unavailable, admitted):
    from norway.site_impacts import triplets

    capacities = {"Technical Capacity": 10, "Available Capacity": 10 - unavailable, "Unavailable Capacity": unavailable}
    records = []
    for kind, value in capacities.items():
        records.append({"sid": "synthetic-" + kind,
                        "fields": {"unit": unit, "timezone": "Europe/Oslo", "frequency": "hourly",
                                   "source_obj": {"event_id": "test", "affected_asset_or_unit": "field", "revision": "001",
                                                  "publication_date_time": "2025-10-01T10:00:00+0200", "capacity_type": kind}},
                        "points": {"2025-11-01T00:00:00": value}})
    events, warnings = triplets(records, "2025-12-31T23:59:59")
    assert bool(events) is admitted
    assert bool(warnings) is not admitted


def test_missing_interval_asset_is_an_explicit_failure():
    intervals, _ = frames([], "2025-11", {"other": 10})
    with pytest.raises(ValueError, match="Missing asset"):
        physical.field_month_effects(intervals, "2025-11", "field", 10, 4, SCOPE)


def test_central_calculation_imports_no_application_or_rendering_modules():
    tree = ast.parse(Path(physical.__file__).read_text(encoding="utf-8"))
    imports = [node for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))]
    modules = {node.module for node in imports if isinstance(node, ast.ImportFrom)}
    modules.update(alias.name for node in imports if isinstance(node, ast.Import) for alias in node.names)
    assert modules <= {"__future__", "calendar", "collections", "math", "statistics"}


def test_saved_results_identical_cases_and_v2_continuity():
    if not (OUTPUT / "results.json").exists():
        pytest.skip("Private v3 calculation not present")
    result = json.loads((OUTPUT / "results.json").read_text(encoding="utf-8"))
    old = json.loads((V2 / "results.json").read_text(encoding="utf-8"))
    for asset in result["scope_assumptions"]:
        metrics = [row for row in result["evaluation"]["metrics"] if row["asset"] == asset and row["subset"] == "all eligible"]
        assert len({row["cases"] for row in metrics}) == 1
    assert not any(row["asset"] == "Åsgard" for row in result["evaluation"]["comparisons"])
    for row in result["evaluation"]["comparisons"]:
        assert row["target"] < "2026"
        assert row["rolling_max_normal_mcm_d"] >= row["p90_normal_mcm_d"]
        assert row["rolling_max_target_loss_mcm_d"] >= row["p90_target_loss_mcm_d"] - 1e-9
        if row["asset"] == "Visund":
            previous = next(item for item in old["evaluation"]["comparisons"] if item["target"] == row["target"])
            assert row["rolling_max_error_mcm_d"] == pytest.approx(previous["throughput_error"])
    assert result["national_aggregate"] is None
