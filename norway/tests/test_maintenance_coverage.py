"""V4 window, source-quality, coverage and non-additive network checks."""
import math

import pytest

from norway.analysis.maintenance_throughput import normal_throughput, preceding_months, seasonal_reference
from norway.analysis.maintenance_coverage_inputs import OUTPUT, V3, read_json
from norway.analysis.maintenance_impact_reconciliation import frames, physical
from norway.tests.test_maintenance_throughput import notice


def test_twelve_month_percentile_is_interpolated_and_prior_only():
    months = preceding_months("2025-01", 12)
    observations = dict(zip(months, range(1, 13)))
    observations["2025-01"] = 10000
    maximum = normal_throughput(observations, "2025-01", "rolling_max", window_months=12)
    percentile = normal_throughput(observations, "2025-01", "p90", window_months=12)
    assert maximum["normal_throughput_mcm_d"] == 12
    assert percentile["normal_throughput_mcm_d"] == pytest.approx(10.9)
    assert percentile["reference_months"] == months
    assert percentile["maximum_reference_months"] == ["2024-12"]
    assert percentile["last_six_to_first_six_median_ratio"] == pytest.approx(9.5 / 3.5)
    assert "last_three_to_first_three_median_ratio" not in percentile


def test_complete_annual_window_is_required_and_cannot_fill_invalid_month():
    observations = dict.fromkeys(preceding_months("2025-01", 12), 10.0)
    observations["2024-01"] = 20.0
    assert normal_throughput(observations, "2025-01", "rolling_max")["normal_throughput_mcm_d"] == 10
    assert normal_throughput(observations, "2025-01", "rolling_max", window_months=12)["normal_throughput_mcm_d"] == 20
    del observations["2024-01"]
    with pytest.raises(ValueError, match="Missing prior"):
        normal_throughput(observations, "2025-01", "p90", window_months=12)
    observations["2024-01"] = -1
    with pytest.raises(ValueError, match="nonnegative"):
        normal_throughput(observations, "2025-01", "p90", window_months=12)
    with pytest.raises(ValueError, match="predefined"):
        normal_throughput(observations, "2025-01", "p90", window_months=18)


def test_seasonal_reference_is_bounded_diagnostic_not_current_outcome():
    observations = {"2020-07": 999, "2022-07": 5, "2023-07": 7, "2024-07": 9, "2025-07": 1000, "2024-08": 999}
    reference = seasonal_reference(observations, "2025-07")
    assert reference["normal_throughput_mcm_d"] == 7
    assert reference["reference_months"] == ["2022-07", "2023-07", "2024-07"]
    assert "not a forecast" in reference["status"]
    with pytest.raises(ValueError, match="at least two"):
        seasonal_reference({"2024-07": 10}, "2025-07")


def test_reused_network_uses_surviving_feed_not_standalone_plant_plus_field():
    upstream = notice("field", 10, 6, start="2026-11-01", hours=24)
    upstream["asset"] = "Ormen Lange"
    plant = notice("plant", 20, 14, start="2026-11-01", hours=24)
    plant["asset"] = "Nyhamna"
    intervals, ceilings = frames([upstream, plant], "2026-11")
    result = physical(intervals, ceilings, {"Ormen Lange": 8, "Dvalin": 2, "Aasta Hansteen": 1}, month="2026-11", attribution=True)
    assert result["losses"]["Nyhamna"]["2026-11-01"] == pytest.approx(5)
    assert result["losses"]["Ormen Lange"]["2026-11-01"] == pytest.approx(4)
    assert result["losses"]["Nyhamna extra"]["2026-11-01"] == pytest.approx(1)
    assert result["monthly_loss"] == pytest.approx(5 / 30)
    assert sum(result["notice_network_allocation"].values()) == pytest.approx(5 / 30)
    with pytest.raises(ValueError, match="baseline itself constrained"):
        physical(intervals, ceilings, {"Ormen Lange": 8, "Dvalin": 2, "Aasta Hansteen": 1}, other_feed=20, month="2026-11")


def test_spring_dst_uses_23_hour_day_then_full_month_denominator():
    from norway.tests.test_maintenance_throughput import calculate

    result = calculate([notice("spring", 10, 10, start="2025-03-30", hours=23)], month="2025-03")
    assert result["monthly_loss_mcm_d"] == pytest.approx(4 / 31)
    day = next(row for row in result["daily"] if row["date"] == "2025-03-30")
    assert day["restricted_fraction"] == pytest.approx(1)
    assert day["loss_mcm_d"] == pytest.approx(4)


def test_period_accounting_recovery_loss_and_monthly_denominator():
    from norway.analysis.maintenance_coverage_research import period_accounting

    losses = {f"2026-11-{day:02}": 8.0 if day <= 15 else 2.0 for day in range(1, 31)}
    result = period_accounting(losses)
    assert result["K_elapsed_mcm_d"] == -8
    assert result["K_remaining_mcm_d"] == -2
    assert result["delta_known_mcm_d"] == 3
    assert (result["elapsed_days"] * result["K_elapsed_mcm_d"] + result["remaining_days"] * result["K_remaining_mcm_d"]) / 30 == -5
    reverse = period_accounting({day: 10 - loss for day, loss in losses.items()})
    assert reverse["delta_known_mcm_d"] == -3


def test_missing_annual_candidate_stays_null_without_discarding_six_month_estimate():
    from norway.analysis.maintenance_coverage_research import CANDIDATES, snapshot_effects

    event = notice("partial", 10, 3, start="2026-11-01", hours=24)
    inventory = [{"asset": "Visund", "classification": "Conditional physical estimate",
                  "reason": "Test compatible scope", "workbook_field_paths": []}]
    references = [{"asset": "Visund", "candidate": method, "normal_throughput_mcm_d": 8 if method.endswith('6m') else None,
                   "status": "Missing prior observations: 2025-10", "source_ids": [], "last_observation_month": "2026-08"}
                  for method in CANDIDATES]
    previous = [{"event_id": "partial", "start_utc": "2026-11-01T00:00:00+00:00", "end_exclusive_utc": "2026-11-02T00:00:00+00:00",
                 "full_month_capacity_mean": .1, "workbook_source_cell": None, "production_net_cell": None, "reconciliation": "Test only"}]
    event.update(asset="Visund", revision=1, publication_at="2026-10-01", sids=[])
    daily, monthly, ledger, _ = snapshot_effects([event], inventory, references, previous)
    assert len(monthly) == 4
    assert all(row["monthly_loss_mcm_d"] is None for row in monthly if row["method"].endswith("12m"))
    assert all(row["monthly_loss_mcm_d"] > 0 for row in monthly if row["method"].endswith("6m"))
    assert all(row["method"].endswith("6m") for row in daily)
    assert all(row["standalone_notice_physical_loss_mcm_d"] is None for row in ledger if row["method"].endswith("12m"))


def test_pinned_coverage_and_common_historical_sample_are_explicit():
    if not (OUTPUT / "results.json").exists():
        pytest.skip("Pinned v4 research evidence not present")
    result = read_json(OUTPUT / "results.json")
    old = read_json(V3 / "results.json")
    assert result["coverage"]["positive_notices"] == 24
    assert len({asset["asset"] for asset in result["assets"]}) == result["coverage"]["starting_assets"]
    assert sum(result["coverage"]["assets_by_classification"].values()) == result["coverage"]["starting_assets"]
    assert sum(result["coverage"]["notices_by_classification"].values()) == 24
    assert all(asset["classification"] in ("Physical estimate", "Conditional physical estimate", "Not assessed") and asset["reason"] for asset in result["assets"])
    assert result["national_additive_total"] is None
    oseberg = next(row for row in result["assets"] if row["asset"] == "Oseberg")
    assert oseberg["classification"] == "Not assessed"
    assert oseberg["snapshot_physical_loss_mcm_d"] is None
    assert "missing" in oseberg["reason"]
    assert any(row["field"] == "OSEBERG" and row["month"] == "2026-05" for row in result["production_exclusions"])
    rows = result["evaluation"]["comparisons"]
    for asset in ("Visund", "Oseberg"):
        methods = {row["method"] for row in rows if row["asset"] == asset}
        samples = [{row["target"] for row in rows if row["asset"] == asset and row["method"] == method} for method in methods]
        assert len(methods) == 6 and all(sample == samples[0] for sample in samples)
    assert all(row["target"] < "2026" for row in rows)
    assert all(month < "2026" for values in result["historical_rates_pre2026"].values() for month in values)
    assert result["evaluation"]["v3_exclusions_unchanged"] == old["evaluation"]["exclusions"]
    for row in result["monthly_effects"]:
        assert math.isfinite(row["monthly_loss_mcm_d"])
        assert 0 <= row["monthly_loss_mcm_d"] <= row["physical_baseline_mcm_d"]
    # Derived shutdown rates must remain zero, rather than negative cancellation
    # residuals from subtracting independently accumulated daily quantities.
    for row in result["daily_effects"]:
        assert row["available_capacity_mcm_d"] >= 0
        if row["method"] != "capacity_only":
            assert row["production_with_maintenance_mcm_d"] >= 0

