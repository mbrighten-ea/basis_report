"""V5 optional reference and signed-state tests; strict legacy gates stay intact."""
import math

import pytest

from norway.analysis.maintenance_throughput import normal_throughput, preceding_months, capacity_transition, field_month_effects
from norway.analysis.maintenance_impact_reconciliation import frames
from norway.tests.test_maintenance_throughput import notice, SCOPE


def test_incomplete_reference_excludes_invalid_values_and_retains_denominator():
    observations = dict(zip(preceding_months("2025-01", 12), range(1, 13)))
    observations["2024-05"] = -1
    observations["2025-01"] = 100000
    with pytest.raises(ValueError):
        normal_throughput(observations, "2025-01", "p90", window_months=12)
    result = normal_throughput(observations, "2025-01", "p90", window_months=12, minimum_valid_months=10)
    assert result["valid_month_count"] == 11
    assert result["excluded_reference_months"] == ["2024-05"]
    assert result["normal_throughput_mcm_d"] == 11
    assert len(result["reference_months"]) == 12
    assert len(result["valid_reference_months"]) == len(result["reference_rates_mcm_d"]) == 11
    assert "later_valid_half_to_earlier_valid_half_median_ratio" in result
    assert "last_six_to_first_six_median_ratio" not in result


@pytest.mark.parametrize("invalid", [-1, math.nan, math.inf])
def test_invalid_observations_never_imputed(invalid):
    observations = dict.fromkeys(preceding_months("2025-01", 12), 5.)
    observations.update({"2024-01": invalid, "2024-02": invalid, "2024-03": invalid})
    with pytest.raises(ValueError, match="Only 9 valid"):
        normal_throughput(observations, "2025-01", "p90", window_months=12, minimum_valid_months=10)


@pytest.mark.parametrize("minimum,window", [(8, 12), (13, 12), (10, 6)])
def test_incomplete_protocol_is_bounded(minimum, window):
    with pytest.raises(ValueError):
        normal_throughput({}, "2025-01", "p90", window_months=window, minimum_valid_months=minimum)


@pytest.mark.parametrize("kind", ["release", "temporary_test"])
@pytest.mark.parametrize("normal,expected", [(5, 0), (11, 1), (20, 6)])
def test_release_and_test_only_recover_binding_loss(kind, normal, expected):
    result = capacity_transition(normal, 20, 10, 16, reference_evidence="Known state", kind=kind)
    assert result["production_change_mcm_d"] == expected
    assert result["signed_loss_change_mcm_d"] == -expected
    assert result["production_change_mcm_d"] <= result["loss_before_mcm_d"]
    assert result["production_after_mcm_d"] <= normal


def test_upgrade_requires_evidence_and_does_not_create_gas():
    with pytest.raises(ValueError):
        capacity_transition(30, 20, 20, 25, technical_after=25, reference_evidence="Claim only")
    for normal, gain in ((10, 0), (22, 2), (30, 5)):
        result = capacity_transition(normal, 20, 20, 25, technical_after=25,
                                     kind="confirmed_upgrade", reference_evidence="Synthetic confirmed effective ceiling")
        assert result["production_change_mcm_d"] == gain
        assert result["loss_before_mcm_d"] == result["loss_after_mcm_d"] == 0


@pytest.mark.parametrize("arguments", [
    {"reference_evidence": None}, {"reference_evidence": "Known", "kind": "unknown"},
    {"reference_evidence": "Known", "available_after": 25},
    {"reference_evidence": "Known", "available_after": 4},
    {"reference_evidence": "Known", "kind": "confirmed_upgrade", "technical_after": 20},
])
def test_unresolved_or_above_ceiling_states_rejected(arguments):
    parameters = dict(normal_rate=10, technical_before=20, available_before=5, available_after=10, reference_evidence="Known")
    parameters.update(arguments)
    with pytest.raises(ValueError):
        capacity_transition(**parameters)


def test_capacity_state_changes_and_other_restrictions_share_loss_path():
    base = notice("parent", 20, 10, hours=48)
    other = notice("other", 20, 12, hours=24)
    # Release parent only. The independent A=8 restriction still binds day one.
    for time in list(base["available"])[:24]:
        base["available"][time] = 16
        base["unavailable"][time] = 4
    intervals, _ = frames([base, other], "2025-11", {"field": 20})
    result = field_month_effects(intervals, "2025-11", "field", 20, 15, SCOPE)
    assert result["daily"][0]["loss_mcm_d"] == pytest.approx(7)
    assert result["daily"][1]["loss_mcm_d"] == pytest.approx(5)
    assert result["monthly_loss_mcm_d"] == pytest.approx(12 / 30)
    assert sum(result["notice_allocation_monthly_mcm_d"].values()) == pytest.approx(12 / 30)


def test_interval_technical_state_can_change_without_changing_legacy_default():
    intervals, _ = frames([], "2025-11", {"field": 20})
    original = field_month_effects(intervals, "2025-11", "field", 20, 23, SCOPE)
    assert original["monthly_loss_mcm_d"] == 0
    for frame in intervals:
        if frame["day"] >= "2025-11-16":
            frame["technical"] = {"field": 25}
            frame["available"]["field"] = 22
            frame["binding"]["field"] = ["confirmed-new-state"]
    result = field_month_effects(intervals, "2025-11", "field", 20, 23, SCOPE)
    assert result["monthly_loss_mcm_d"] == pytest.approx(.5)
    assert result["examples"]["binding"]["technical_capacity_mcm_d"] == 25
    assert result["technical_capacity_mcm_d"] is None
    assert result["technical_capacity_states_mcm_d"] == [20, 25]


def test_frozen_outputs_keep_unknowns_distinct_from_nonbinding_zero():
    from norway.analysis.maintenance_states_inputs import OUTPUT, read_json
    result = read_json(OUTPUT / "results.json")
    active = [row for row in result["assets"] if row["notice_count"]]
    assert len(active) == 10
    assert sum(row["classification"] != "Not assessed" for row in active) == 6
    assert {row["asset"] for row in active if row["snapshot_physical_loss_mcm_d"] is None} == {"Kristin", "Njord", "St Fergus", "Åsgard"}
    assert next(row for row in active if row["asset"] == "Nyhamna")["snapshot_physical_loss_mcm_d"] == 0
    assert all(row["target"] < "2026" for row in result["evaluation"]["comparisons"])
