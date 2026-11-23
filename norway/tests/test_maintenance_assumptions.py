"""V9 conversion, schedule integration and research/operational boundaries."""
from copy import deepcopy
import statistics

import pandas as pd
import pytest

from norway.analysis.maintenance_assumptions import converted_effect, validate_assumption_contract
from norway.analysis.maintenance_assumptions_inputs import BASE, OUTPUT, ALPHAS, PROTOCOL
from norway.analysis.maintenance_shadow_inputs import read_json


def event(available=4., ceiling=10., stamp="2026-11-10T12:00:00Z", identifier="one"):
    when = pd.Timestamp(stamp)
    return {"asset":"Test", "event_id":identifier, "technical":{when:ceiling},
            "available":{when:available}, "unavailable":{when:ceiling-available}}


@pytest.fixture(scope="module")
def result():
    return read_json(OUTPUT / "results.json")


@pytest.fixture(scope="module")
def previous():
    return read_json(BASE / "results.json")


def test_alpha_converts_capability_and_returns_loss_in_same_ratio():
    # Qdry=6, alpha=1.2 -> Qin=7.2; one hour at A=4 loses 3.2 inlet.
    value = converted_effect([event()], "2026-11", "Test", 6., 1.2)
    assert value["assumed_inlet_capability_mcm_d"] == pytest.approx(7.2)
    assert value["inlet_loss_mcm_d"] == pytest.approx(3.2/24/30)
    assert value["marketed_equivalent_loss_mcm_d"] == pytest.approx(3.2/1.2/24/30)
    assert value["inlet_notice_allocations_mcm_d"]["one"] == pytest.approx(3.2/24/30)


@pytest.mark.parametrize("alpha", [0., -1., float("nan"), float("inf")])
def test_alpha_must_be_positive_and_finite(alpha):
    with pytest.raises(ValueError, match="Alpha"):
        converted_effect([event()], "2026-11", "Test", 6., alpha)


@pytest.mark.parametrize("reference", [-1., float("nan"), float("inf")])
def test_dry_reference_must_be_valid(reference):
    with pytest.raises(ValueError, match="capability"):
        converted_effect([event()], "2026-11", "Test", reference, 1.)


def test_threshold_equality_is_nonbinding_and_capability_is_capped():
    at = converted_effect([event()], "2026-11", "Test", 5., .8)
    above = converted_effect([event()], "2026-11", "Test", 5., .9)
    capped = converted_effect([event()], "2026-11", "Test", 20., 1.)
    assert at["marketed_equivalent_loss_mcm_d"] == 0
    assert at["binding_status"] == "non_binding"
    assert above["binding_status"] == "binding"
    assert capped["inlet_loss_mcm_d"] == pytest.approx(6/24/30)


def test_duplicate_and_overlapping_notices_use_minimum_not_sum():
    rows = [event(identifier="one"), event(identifier="duplicate"), event(available=7., identifier="weaker")]
    value = converted_effect(rows, "2026-11", "Test", 6., 1.)
    assert value["inlet_loss_mcm_d"] == pytest.approx(2/24/30)
    assert value["inlet_notice_allocations_mcm_d"] == pytest.approx({"one":1/24/30, "duplicate":1/24/30})
    assert value["restricted_day_equivalents"] == pytest.approx(1/24)


def test_month_boundary_partial_hour_and_recovery_are_clipped():
    # Oslo November begins at 23:00 UTC. Only the last half-hour is in month.
    value = converted_effect([event(stamp="2026-10-31T22:30:00Z")], "2026-11", "Test", 6., 1.)
    assert value["daily"][0]["inlet_loss_mcm_d"] == pytest.approx(2*.5/24)
    assert all(day["inlet_loss_mcm_d"] == 0 for day in value["daily"][1:])
    assert value["monthly_unavailable_inlet_capacity_mcm_d"] == pytest.approx(6*.5/24/30)


@pytest.mark.parametrize("stamp,month,hours", [("2025-03-30T00:00:00Z", "2025-03", 23),
                                              ("2025-10-26T00:00:00Z", "2025-10", 25)])
def test_dst_uses_fraction_of_oslo_day(stamp, month, hours):
    value = converted_effect([event(stamp=stamp)], month, "Test", 6., 1.)
    assert value["calendar_equivalent_inlet_loss_mcm"] == pytest.approx(2/hours)
    assert value["inlet_loss_mcm_d"] == pytest.approx(2/hours/31)


def test_complete_groups_and_primary_values_are_preserved(result):
    expected = {"Åsgard":(5,22.715547956989248,.007703197132616426),
                "Kristin":(3,11.1348411827957,0.), "Njord":(4,6.066148064516129,.05739300179211469)}
    for name, (size, capability, loss) in expected.items():
        primary = next(row for row in result["rich_scenarios"] if row["node"] == name and row["is_primary"])
        assert len(primary["fields"]) == len(set(primary["fields"])) == size
        assert primary["dry_capability_mcm_d"] == pytest.approx(capability)
        assert primary["marketed_equivalent_loss_mcm_d"] == pytest.approx(loss)
        assert primary["alpha"] == 1 and not primary["aggregation_allowed"]
        assert "gas lift" in primary["allocation_limit"]
        assert primary["physical_production_loss_mcm_d"] is None


def test_sensitivity_range_excludes_extra_thresholds(result):
    for name in ("Åsgard", "Kristin", "Njord"):
        rows = [row for row in result["rich_scenarios"] if row["node"] == name and row["scenario_kind"] == "stress_grid"]
        assert [row["alpha"] for row in rows] == list(ALPHAS)
        comparison = next(row for row in result["active_comparisons"] if row["node"] == name)
        assert comparison["stress_min_marketed_loss_mcm_d"] == min(row["marketed_equivalent_loss_mcm_d"] for row in rows)
        assert comparison["stress_max_marketed_loss_mcm_d"] == max(row["marketed_equivalent_loss_mcm_d"] for row in rows)
        assert all(row["raw_fixed80_benchmark_mcm_d"] == pytest.approx(comparison["raw_fixed80_benchmark_mcm_d"]) for row in rows)
    njord = [row for row in result["rich_scenarios"] if row["node"] == "Njord"]
    assert all(row["binding_status"] == "binding" for row in njord if row["scenario_kind"] == "stress_grid")
    assert next(row for row in njord if row["scenario_kind"] == "binding_threshold")["marketed_equivalent_loss_mcm_d"] == 0


def test_rerouting_changes_delivery_loss_only(result):
    assert len(result["routing_scenarios"]) == 6
    for reference in {row["reference_method"] for row in result["routing_scenarios"]}:
        rows = [row for row in result["routing_scenarios"] if row["reference_method"] == reference]
        assert {row["rerouting_fraction"] for row in rows} == {0., .5, 1.}
        assert len({row["initial_displacement_mcm_d"] for row in rows}) == 1
        for row in rows:
            assert row["potential_lost_deliveries_mcm_d"] == pytest.approx(row["initial_displacement_mcm_d"]*(1-row["rerouting_fraction"]))
            assert row["physical_production_loss_mcm_d"] is None and not row["aggregation_allowed"]
            assert statistics.mean(day["potential_lost_deliveries_mcm_d"] for day in row["daily"]) == pytest.approx(row["potential_lost_deliveries_mcm_d"])
    assert max(row["potential_lost_deliveries_mcm_d"] for row in result["routing_scenarios"]) == pytest.approx(.3766666666666666)


def test_all_points_and_active_notices_retain_separate_coverage(result):
    assert len(result["estimation_rules"]) == len({row["node"] for row in result["estimation_rules"]}) == 33
    assert all(row["required_inputs"] and not row["current_outage_inferred"] for row in result["estimation_rules"])
    assert result["coverage"]["v9_quantitatively_addressed_points"] == 10
    assert result["coverage"]["v9_production_estimate_or_scenario_notices"] == 23
    assert result["coverage"]["v9_routing_notices"] == 2
    assert result["coverage"]["physical_point_estimates_gained"] == 0
    assert not result["coverage"]["remaining_limitation_nodes"]
    assert result["decision"]["forecast_adjustment_mcm_d"] is None


def test_excel_deductions_are_retained_comparators_not_factors(result):
    for node, deduction in (("Åsgard",2.54),("Kristin",.9333333333333331)):
        row = next(row for row in result["active_comparisons"] if row["node"] == node)
        assert row["excel_deduction_mcm_d"] == pytest.approx(deduction)
        assert row["excel_comparison_compatible"] is False
        assert row["excel_minus_estimate_or_scenario_mcm_d"] == pytest.approx(deduction-row["primary_assumed_marketed_loss_mcm_d"])
        assert row["estimate_or_scenario_minus_raw_fixed80_mcm_d"] == pytest.approx(row["primary_assumed_marketed_loss_mcm_d"]-row["raw_fixed80_benchmark_mcm_d"])
        ledger = next(row for row in result["assumptions_ledger"] if row["node"] == node)
        assert ledger["asset_specific_factor"] is None and ledger["alpha_primary"] == 1


def test_contract_restores_v8_values_and_nulls(result, previous):
    assert validate_assumption_contract(result["contract"], previous["contract"]) == result["contract"]
    for name in ("Åsgard", "Kristin", "Njord", "St Fergus"):
        node = next(row for row in result["contract"]["nodes"] if row["node"] == name)
        assert node["monthly"]["physical_loss_mcm_d"] is None
        assert node["monthly"]["estimated_loss_mcm_d"] is None


@pytest.mark.parametrize("corruption", ["old_null", "daily", "alpha", "conversion", "calendar", "route_physical", "route_fraction", "route_delivery", "aggregate"])
def test_contract_rejects_promotion_or_inconsistent_new_values(result, previous, corruption):
    contract = deepcopy(result["contract"])
    rich_node = next(node for node in contract["nodes"] if node["node"] == "Njord")
    rich = rich_node["assumption_scenarios_v9"][0]
    route = next(node for node in contract["nodes"] if node["node"] == "St Fergus")["routing_scenarios_v9"][0]
    if corruption == "old_null": rich_node["monthly"]["physical_loss_mcm_d"] = 0
    elif corruption == "daily": rich["daily"][0]["marketed_equivalent_loss_mcm_d"] += 1
    elif corruption == "alpha": rich["alpha"] = 0
    elif corruption == "conversion": rich["inlet_loss_mcm_d"] += 1
    elif corruption == "calendar": rich["daily"].pop()
    elif corruption == "route_physical": route["physical_production_loss_mcm_d"] = 0
    elif corruption == "route_fraction": route["rerouting_fraction"] = 2
    elif corruption == "route_delivery": route["daily"][0]["potential_lost_deliveries_mcm_d"] += 1
    else: rich["aggregation_allowed"] = True
    with pytest.raises(ValueError):
        validate_assumption_contract(contract, previous["contract"])


def test_historical_common_cohort_is_unassessed_without_identification(result):
    evaluation = result["evaluation"]
    assert evaluation["new_cases"] == 0 and evaluation["comparisons"] == []
    assert all(row["cases"] == 0 and row["MAE"] is None for row in evaluation["metrics"])
    assert len({(row["node"],row["target"]) for row in evaluation["exclusions"]}) == 72
    assert all(row["target"] < "2026" for row in evaluation["exclusions"])
    assert all(max(row["group_reference"]["reference_months"]) < row["target"] for row in evaluation["eligibility"])
    assert evaluation["protected_2026_scored"] is False and result["protocol"] == PROTOCOL
