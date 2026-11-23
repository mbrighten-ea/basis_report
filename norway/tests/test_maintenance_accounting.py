"""V10 accounting identities, source cutoffs and non-overlapping alternatives."""
from copy import deepcopy
from unittest.mock import patch
import socket
import statistics

import pytest

from norway.analysis.maintenance_accounting import (
    month_dates, validate_profile, timing_account, substitution_account,
    select_disjoint, remaining_substitution,
)
from norway.analysis.maintenance_accounting_inputs import OUTPUT, V9, load_inputs
from norway.analysis.maintenance_accounting_research import calculate, day_notice_ids
from norway.analysis.maintenance_shadow_inputs import read_json
from norway.analysis.maintenance_tiers_research import blocked_connection


def profile(before=2., after=6., month="2026-11", cutoff=15):
    return {day: before if index < cutoff else after
            for index, day in enumerate(month_dates(month))}


@pytest.fixture(scope="module")
def result():
    return read_json(OUTPUT / "results.json")


@pytest.fixture(scope="module")
def previous():
    return read_json(V9 / "results.json")


@pytest.mark.parametrize("before,after,expected", [(2., 6., -2.), (6., 2., 2.), (3., 3., 0.)])
def test_timing_is_signed_change_from_already_observed_conditions(before, after, expected):
    value = timing_account(profile(before, after), "2026-11", month_dates("2026-11")[:15])
    assert value["delta_known_mcm_d"] == pytest.approx(expected)
    assert value["monthly_loss_mcm_d"] == pytest.approx((before + after) / 2)
    assert value["K_observed_mcm_d"] == -before
    assert value["K_remaining_mcm_d"] == -after
    assert value["estimated_realised_loss_volume_mcm"] == 15 * before
    assert value["remaining_loss_volume_mcm"] == 15 * after


def test_completed_month_has_no_remaining_change():
    value = timing_account(profile(), "2026-11", month_dates("2026-11"))
    assert value["delta_known_mcm_d"] == 0
    assert value["remaining_loss_rate_mcm_d"] is None
    assert value["daily_remaining_change_mcm_d"] == {}


@pytest.mark.parametrize("observed", [[], ["2026-11-02"], ["2026-11-01", "2026-11-03"],
                                     ["2026-11-01", "2026-11-01"], ["2026-10-31"]])
def test_sparse_duplicate_or_outside_mtd_fails(observed):
    with pytest.raises(ValueError, match="contiguous"):
        timing_account(profile(), "2026-11", observed)


@pytest.mark.parametrize("bad", [None, float("nan"), float("inf"), -1., True, "2"])
def test_invalid_loss_cannot_become_zero(bad):
    values = profile()
    values["2026-11-05"] = bad
    if bad is None:
        value = timing_account(values, "2026-11", month_dates("2026-11")[:15])
        assert value["delta_known_mcm_d"] is value["monthly_loss_mcm_d"] is None
    else:
        with pytest.raises(ValueError, match="finite"):
            validate_profile(values, "2026-11")


def test_missing_profile_stays_unknown_and_partial_profile_is_rejected():
    assert timing_account(None, "2026-11", ["2026-11-01"])["delta_known_mcm_d"] is None
    with pytest.raises(ValueError, match="exactly"):
        timing_account({"2026-11-01": 0.}, "2026-11", ["2026-11-01"])


@pytest.mark.parametrize("month,day,hours", [("2025-03", "2025-03-30", 23), ("2025-10", "2025-10-26", 25)])
def test_accounting_does_not_weight_dst_normalised_daily_rates_twice(month, day, hours):
    values = dict.fromkeys(month_dates(month), 0.)
    values[day] = 6 / hours  # one restricted hour on the DST date
    value = timing_account(values, month, month_dates(month)[:15])
    assert value["monthly_loss_mcm_d"] == pytest.approx(6 / hours / 31)
    assert value["delta_known_mcm_d"] == pytest.approx(-6 / hours / 31)


def test_substitution_uses_reproduced_clipped_nets_once():
    value = substitution_account(300., 0., 2., .9, compatible=True, reason="test")
    assert value["forecast_change_mcm_d"] == pytest.approx(1.8)
    assert value["hypothetical_forecast_mcm_d"] == pytest.approx(301.8)
    missing = substitution_account(300., 0., None, .9, compatible=False, reason="scope")
    assert missing["forecast_change_mcm_d"] is None
    with pytest.raises(ValueError):
        substitution_account(300., 0., None, .9, compatible=True, reason="test")


def item(node="field", basis="observed_mtd", streams=("one",), groups=()):
    return {"node": node, "accounting_basis": basis, "quantity_role": "production",
            "joint_accounting_eligible": True, "stream_ids": list(streams),
            "overlap_groups": list(groups), "change_mcm_d": 1.}


@pytest.mark.parametrize("alteration", [
    {"accounting_basis": "full_month_substitution"}, {"quantity_role": "route"},
    {"joint_accounting_eligible": False}, {"change_mcm_d": None}, {"stream_ids": []},
])
def test_unreviewed_unknown_or_mixed_accounting_is_not_additive(alteration):
    with pytest.raises(ValueError):
        select_disjoint([item() | alteration], "observed_mtd")


def test_duplicate_stream_and_shared_plant_fail_closed():
    with pytest.raises(ValueError, match="overlap"):
        select_disjoint([item(), item(node="second")], "observed_mtd")
    with pytest.raises(ValueError, match="overlap"):
        select_disjoint([item(groups=("plant",)), item(streams=("two",), groups=("plant",))], "observed_mtd")
    selected = select_disjoint([item(), item(streams=("two",))], "observed_mtd")
    assert selected["change_mcm_d"] == 2.
    assert selected["national_total_loss_mcm_d"] is None


def test_future_only_substitution_differs_from_both_other_bases():
    value = remaining_substitution(profile(4., 4.), profile(1., 6.), "2026-11", month_dates("2026-11")[:15])
    assert value["remaining_only_substitution_mcm_d"] == -1
    assert value["full_month_substitution_mcm_d"] == .5
    assert value["difference_between_timing_corrections_mcm_d"] == -2.5


def test_notice_lineage_respects_exclusive_midnight_and_partial_day():
    ledger = [{"asset": "X", "event_id": "id", "start_utc": "2026-11-01T11:00:00+00:00",
               "end_exclusive_utc": "2026-11-01T23:00:00+00:00"}]
    assert day_notice_ids(ledger, "X", "2026-11-01") == ["id"]
    assert day_notice_ids(ledger, "X", "2026-11-02") == []
    assert day_notice_ids(ledger, "Y", "2026-11-01") == []


def test_pinned_workbook_and_dashboard_versions_remain_distinct(result):
    assert result["workbook_trace"]["forecast_mcm_d"] == pytest.approx(324.0589122914134)
    assert result["workbook_trace"]["hp_cached_actual_mcm_d"] == 328.02
    assert result["frozen_current_dashboard"]["numeric_bridge_exact"]
    assert result["older_dashboard_replay"]["numeric_bridge_exact"]
    assert result["older_dashboard_replay"]["diagnostics"]["forecast_mcm_d"] == pytest.approx(319.75558886903303)
    assert len(result["workbook_trace"]["field_deductions"]) == 16
    assert all(row["verified"] for row in result["workbook_trace"]["field_deductions"])


def test_substitutions_are_small_compatible_exact_formula_changes(result):
    assert [r["node"] for r in result["substitutions"]] == ["Dvalin", "Ormen Lange", "Visund"]
    a = result["substitution_subset"]
    assert a["change_mcm_d"] == pytest.approx(.11652685244922001)
    assert a["hypothetical_forecast_mcm_d"] == pytest.approx(324.1754391438626)
    assert not a["remaining_period_timing_adjustment_applied"]
    assert a["change_mcm_d"] == pytest.approx(sum(row["forecast_change_mcm_d"] for row in result["substitutions"]))


def test_daily_clipping_does_not_invent_an_excel_daily_forecast(result):
    for node in result["node_ledger"]:
        if node["replacement_compatible"]:
            check = node["existing_paths"][0]["daily_clipping_diagnostic"]
            expected = .07333333333333525 if node["node"] == "Visund" else 0.
            assert check["difference_mcm_d"] == pytest.approx(expected)
            assert "not an authoritative daily forecast" in check["role"]


def test_actual_coverage_controls_timing_independently_of_analysis_date(result):
    d, b = result["diagnostics_at_actual_cutoff"], result["mtd_subset"]
    assert d["data_as_of"] == "2026-11-15"
    assert d["observed_days"] == d["remaining_days"] == 15
    assert result["maintenance_analysis_as_of"].startswith("2026-11-17")
    assert b["change_mcm_d"] == pytest.approx(-1.7922277771804063)
    assert b["monthly_before_future_unplanned_mcm_d"] == pytest.approx(326.63643888948627)
    assert not b["full_month_substitution_applied"]
    assert b["complete_adjusted_forecast_mcm_d"] is b["complete_adjustment_target_mcm_d"] is None
    bridge = result["mtd_alternative_existing_engine"]["bridge"]
    assert bridge["extra_unplanned_risk_full_month_change_mcm_d"] is None
    assert bridge["unexplained_residual_mcm_d"] is None
    assert result["older_dashboard_replay"]["bridge"]["extra_unplanned_risk_full_month_change_mcm_d"] == pytest.approx(-1.0854688725490196)


def test_all_nodes_notices_and_scope_exclusions_are_visible(result, previous):
    assert len(result["node_ledger"]) == 33
    assert len(result["notice_ledger"]) == 26
    assert sum(n["positive_restriction"] for n in result["notice_ledger"]) == 25
    assert {n["node"] for n in result["node_ledger"]} == {n["node"] for n in previous["contract"]["nodes"]}
    for n in result["node_ledger"]:
        assert n["replacement_compatible"] == (n["node"] in {"Dvalin", "Ormen Lange", "Visund"})
        assert not n["national_total_eligible"]
    assert result["network_preserved"] == previous["contract"]["network"]
    assert all(day["incremental_plant_loss_mcm_d"] == 0 for day in result["network_preserved"]["daily"])
    assert result["routing_scenarios_preserved"] == previous["routing_scenarios"]


def test_scenario_profiles_unchanged_and_recoveries_have_correct_timing(result, previous):
    for row in result["rich_scenario_accounting"]:
        old = next(s for s in previous["rich_scenarios"] if s["scenario_id"] == row["scenario_id"])
        assert row["daily_profile"] == {day["date"]: day["marketed_equivalent_loss_mcm_d"] for day in old["daily"]}
        assert row["monthly_assumed_loss_mcm_d"] == old["marketed_equivalent_loss_mcm_d"]
        assert row["like_for_like_workbook_change_mcm_d"] is row["physical_loss_mcm_d"] is None
        assert not row["added_to_national_result"]
        if row["node"] == "Njord" and row["is_primary"]:
            assert row["timing"]["delta_known_mcm_d"] > 0
    for row in result["node_ledger"]:
        p = row["daily_profile"]
        if all(v is not None for v in p.values()):
            timing = row["physical_timing_at_actual_cutoff"]
            assert timing["monthly_loss_mcm_d"] == pytest.approx(statistics.mean(p.values()))
            assert timing["delta_known_mcm_d"] == pytest.approx(sum(timing["daily_remaining_change_mcm_d"].values()) / 30)


def test_offline_recalculation_is_exact(result):
    with patch.object(socket.socket, "connect", blocked_connection), patch.object(socket, "create_connection", blocked_connection):
        replay = calculate(load_inputs())
    expected = deepcopy(result)
    expected.pop("created_at")
    replay.pop("created_at")
    assert replay == expected
