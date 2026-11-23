"""Authoritative interval attribution, stream boundaries and waterfall gating."""
from copy import deepcopy
import statistics

import pandas as pd
import pytest

from norway import production
from norway.maintenance_backend import (
    CATEGORIES, attributed_profiles, summarize_streams, future_month_account,
)
from norway.maintenance_waterfall import monthly_review
from norway.analysis.maintenance_accounting import month_dates
from norway.analysis.maintenance_assumptions import converted_effect
from norway.analysis.maintenance_throughput import capacity_transition
from norway.analysis.maintenance_backend_research import OUTPUT, V9
from norway.analysis.maintenance_shadow_inputs import read_json


MONTH = "2026-11"
DATES = month_dates(MONTH)


def profile(before=2., after=6., month=MONTH):
    return {day: before if index < 15 else after for index, day in enumerate(month_dates(month))}


def stream(node="one", fields=("FIELD",), before=2., after=6.):
    losses = profile(before, after)
    return {"node": node, "connected_fields": list(fields), "quantity_role": "production",
            "volume_basis": "marketed_equivalent_mcm_d", "effect_basis": "standalone_upstream",
            "joint_eligible": True, "status": "Synthetic supported test stream", "daily_loss_mcm_d": losses,
            "category_profiles": {k: losses.copy() if k == "scheduled" else dict.fromkeys(DATES, 0.) for k in CATEGORIES}}


def account(records=None, unresolved=()):
    records = records or [stream()]
    required = [row["node"] for row in records] + [row["node"] for row in unresolved]
    return summarize_streams(records, MONTH, DATES[:15], list(unresolved), required_active_nodes=required)


def review_inputs():
    actuals = [{"date": d, "actual_mcm_d": 100.} for d in DATES[:15]]
    d = production.diagnostics(90., 100., MONTH, DATES[:15])
    return d, actuals, {"supported": True, "central_remaining_mcm_d": 2.}, {
        "maintenance_impact_method": "Effective loss share", "maintenance_loss_share_pct": 50.}


def event(identifier="x", available=4., stamp="2026-11-05T12:00:00Z"):
    t = pd.Timestamp(stamp)
    return {"asset": "X", "event_id": identifier, "technical": {t: 10.}, "available": {t: available}, "unavailable": {t: 10. - available}}


def test_optional_interval_detail_preserves_existing_default_values():
    old = converted_effect([event()], MONTH, "X", 6., 1.)
    new = converted_effect([event()], MONTH, "X", 6., 1., include_intervals=True)
    intervals = new.pop("intervals")
    assert new == old and len(intervals) >= 30
    assert sum(r["loss_mcm_d"] * r["fraction_of_day"] for r in intervals) / 30 == pytest.approx(old["inlet_loss_mcm_d"])


def test_overlapping_tied_notices_are_attributed_once_to_categories():
    events = [event("planned"), event("unplanned"), event("weaker", available=8.)]
    effect = converted_effect(events, MONTH, "X", 6., 1., include_intervals=True)
    notices = {name: {"source_metadata": {"type_of_unavailability": kind}} for name,kind in
               (("planned", "Planned"), ("unplanned", "Unplanned"), ("weaker", "Planned"))}
    value = attributed_profiles(effect["intervals"], MONTH, notices)
    assert sum(value["daily_loss_mcm_d"].values()) == pytest.approx(2. / 24)
    assert sum(value["category_profiles"]["scheduled"].values()) == pytest.approx(1. / 24)
    assert sum(value["category_profiles"]["known_unplanned"].values()) == pytest.approx(1. / 24)
    assert "weaker" not in value["notice_profiles"]


@pytest.mark.parametrize("alpha", [.9, 1., 1.1, 1.2])
def test_conditional_conversion_returns_to_same_marketed_volume_basis(alpha):
    effect = converted_effect([event()], MONTH, "X", 6., alpha, include_intervals=True)
    assert effect["marketed_equivalent_loss_mcm_d"] == pytest.approx(effect["inlet_loss_mcm_d"] / alpha)
    for r in effect["intervals"]:
        assert r["marketed_equivalent_loss_mcm_d"] == r["loss_mcm_d"] / alpha


@pytest.mark.parametrize("month,stamp,hours", [("2025-03", "2025-03-30T00:00:00Z", 23), ("2025-10", "2025-10-26T00:00:00Z", 25)])
def test_interval_attribution_preserves_dst_normalisation(month, stamp, hours):
    effect = converted_effect([event(stamp=stamp)], month, "X", 6., 1., include_intervals=True)
    value = attributed_profiles(effect["intervals"], month, {"x": {"source_metadata": {}}})
    assert sum(value["daily_loss_mcm_d"].values()) == pytest.approx(2. / hours)
    assert sum(value["category_profiles"]["unclassified_known"].values()) == pytest.approx(2. / hours)


def test_partial_source_hour_and_nonbinding_restriction():
    partial = converted_effect([event(stamp="2026-10-31T22:30:00Z")], MONTH, "X", 6., 1., include_intervals=True)
    assert partial["marketed_equivalent_loss_mcm_d"] == pytest.approx(2 * .5 / 24 / 30)
    nonbinding = converted_effect([event(available=8.)], MONTH, "X", 6., 1., include_intervals=True)
    assert nonbinding["marketed_equivalent_loss_mcm_d"] == 0
    assert nonbinding["binding_status"] == "non_binding"


def test_releases_and_upgrade_tests_do_not_create_extra_gas():
    release = capacity_transition(6., 10., 4., 9., reference_evidence="Known restricted parent")
    assert release["production_change_mcm_d"] == 2
    assert release["loss_after_mcm_d"] == 0
    test = capacity_transition(6., 10., 8., 10., kind="temporary_test", reference_evidence="Matched baseline")
    assert test["production_change_mcm_d"] == 0
    with pytest.raises(ValueError):
        capacity_transition(6., 10., 4., 9., reference_evidence=None)


@pytest.mark.parametrize("mutation", ["missing_notice", "no_binder", "duplicate", "partial"])
def test_unresolved_interval_evidence_fails_instead_of_zero(mutation):
    effect = converted_effect([event()], MONTH, "X", 6., 1., include_intervals=True)
    intervals = deepcopy(effect["intervals"])
    if mutation == "partial":
        intervals.pop(0)
    else:
        row = next(r for r in intervals if r["loss_mcm_d"] > 0)
        row["binding_notice_ids"] = {"missing_notice": ["absent"], "no_binder": [], "duplicate": ["x", "x"]}[mutation]
    with pytest.raises(ValueError):
        attributed_profiles(intervals, MONTH, {"x": {"source_metadata": {}}})


def test_duplicate_production_or_standalone_downstream_stream_fails():
    with pytest.raises(ValueError, match="Overlapping"):
        account([stream(), stream("second")])
    route = stream() | {"quantity_role": "routing"}
    with pytest.raises(ValueError, match="Routing"):
        account([route])
    plant = stream("plant", before=0., after=0.) | {"effect_basis": "incremental_downstream", "network_reconciled": True,
                                                  "required_upstream_nodes": ["upstream"]}
    with pytest.raises(ValueError, match="upstream"):
        account([plant])


def test_incremental_plant_does_not_duplicate_surviving_upstream_loss():
    plant = stream("plant", before=0., after=1.) | {"effect_basis": "incremental_downstream", "network_reconciled": True,
                                                  "required_upstream_nodes": ["one"]}
    value = account([stream(), plant])
    assert value["timing"]["delta_known_mcm_d"] == -2.5
    assert value["selected_fields"] == ["FIELD"]


def test_every_required_or_excluded_node_needs_explicit_accounting():
    with pytest.raises(ValueError, match="Active"):
        summarize_streams([stream()], MONTH, DATES[:15], [], required_active_nodes=["one", "missing"])
    excluded = stream() | {"joint_eligible": False}
    with pytest.raises(ValueError):
        summarize_streams([excluded], MONTH, DATES[:15], [], required_active_nodes=[])


def test_waterfall_replaces_legacy_known_selection_and_preserves_other_components():
    d, actuals, capacity, controls = review_inputs()
    controls["known_maintenance_change"] = {"baseline": "observed_mtd", "not_a_valid_second_profile": True}
    before = deepcopy(controls)
    value = monthly_review(account(), d, actuals, capacity, controls, field_revision_mcm_d=1.)
    assert controls == before
    assert value["planned_maintenance_effect_mcm_d"] == -2
    assert value["extra_unplanned_risk_full_month_change_mcm_d"] == -.5
    assert value["remaining_difference_mcm_d"] == 7.5
    assert value["unexplained_residual_mcm_d"] == 6.5
    assert value["expected_month_end_mcm_d"] == 97.5
    assert value["waterfall_steps"][4]["change_mcm_d"] == -1
    assert value["waterfall_steps"][4]["display_mcm_d"] == 1
    assert not value["legacy_known_adjustment_added"]


def test_known_subset_cannot_complete_national_bar_even_with_future_unknown_known():
    d, actuals, capacity, controls = review_inputs()
    unresolved = [{"node": "route", "reason": "Unattributed exit", "contribution_mcm_d": None}]
    value = monthly_review(account(unresolved=unresolved), d, actuals, capacity, controls)
    assert value["quantified_subset_adjustment_mcm_d"] == -2
    assert value["planned_maintenance_effect_mcm_d"] is None
    assert value["remaining_difference_mcm_d"] is value["expected_month_end_mcm_d"] is None
    assert value["extra_unplanned_risk_full_month_change_mcm_d"] == -.5
    assert value["waterfall_steps"][1]["change_mcm_d"] is None


def test_known_bar_and_unknown_outage_allowance_have_separate_completeness():
    d, actuals, _, _ = review_inputs()
    value = monthly_review(account(), d, actuals, {"supported": False}, {"maintenance_impact_method": "No loss selected"})
    assert value["planned_maintenance_effect_mcm_d"] == -2
    assert value["extra_unplanned_risk_full_month_change_mcm_d"] is value["remaining_difference_mcm_d"] is None


@pytest.mark.parametrize("mutation", ["gap", "none", "mean", "cutoff", "days"])
def test_missing_or_inconsistent_observations_fail_closed(mutation):
    d, actuals, capacity, controls = review_inputs()
    if mutation == "gap": actuals.pop(3)
    elif mutation == "none": actuals[3]["actual_mcm_d"] = None
    elif mutation == "mean": d["actual_mtd_mcm_d"] += 1
    elif mutation == "cutoff": d["data_as_of"] = "2026-11-16"
    else: d["remaining_days"] = 14
    with pytest.raises(ValueError):
        monthly_review(account(), d, actuals, capacity, controls)


@pytest.mark.parametrize("override", [{"maintenance_headroom": {"combined": True}}, {"scheduled_loss_mcm_d": 1.},
                                     {"additional_loss_mcm_d": 1.}, {"maintenance_total_loss_override_mcm_d": 1.}])
def test_coupled_legacy_maintenance_overrides_are_not_silently_added(override):
    d, actuals, capacity, controls = review_inputs()
    with pytest.raises(ValueError, match="Coupled"):
        monthly_review(account(), d, actuals, capacity, controls | override)


def future_baseline():
    return {"compatible": True, "source_id": "Synthetic test only", "scope": "FIELD marketed gas",
            "unit": "mcm/d", "volume_basis": "marketed_equivalent_mcm_d",
            "embedded_loss_semantics": "effective_output_loss", "daily_production_mcm_d": dict.fromkeys(month_dates("2026-12"), 8.),
            "embedded_daily_loss_mcm_d": dict.fromkeys(month_dates("2026-12"), 2.)}


def test_future_net_baseline_replaces_effective_loss_once():
    values = dict.fromkeys(month_dates("2026-12"), 3.)
    value = future_month_account("2026-12", future_baseline(), values)
    assert value["adjusted_forecast_mcm_d"] == 7
    assert value["maintenance_adjustment_mcm_d"] == -1
    assert value["actuals_cutoff"] is None and not value["mtd_correction_applied"]


@pytest.mark.parametrize("mutation", ["raw_deduction", "already_applied", "negative_output", "no_scope", "wrong_unit"])
def test_future_incompatible_baselines_or_duplicate_replacement_fail(mutation):
    baseline = future_baseline()
    values = dict.fromkeys(month_dates("2026-12"), 3.)
    if mutation == "raw_deduction": baseline["embedded_loss_semantics"] = "raw_excel_input"
    elif mutation == "already_applied": baseline["maintenance_adjustment_applied"] = True
    elif mutation == "no_scope": baseline["scope"] = ""
    elif mutation == "wrong_unit": baseline["unit"] = "bcm/month"
    else: values = dict.fromkeys(values, 11.)
    with pytest.raises(ValueError): future_month_account("2026-12", baseline, values)


def test_future_missing_schedule_is_not_filled_with_zero():
    assert future_month_account("2026-12", None, None)["adjusted_forecast_mcm_d"] is None
    values = dict.fromkeys(month_dates("2026-12"), 3.)
    values["2026-12-03"] = None
    assert future_month_account("2026-12", future_baseline(), values)["adjusted_forecast_mcm_d"] is None
    baseline = future_baseline()
    baseline["daily_production_mcm_d"] = dict.fromkeys(month_dates("2026-12"), 10.)
    baseline["embedded_daily_loss_mcm_d"] = dict.fromkeys(month_dates("2026-12"), 0.)
    assert future_month_account("2026-12", baseline, dict.fromkeys(values, 3.))["adjusted_forecast_mcm_d"] == 7.


@pytest.fixture(scope="module")
def result():
    return read_json(OUTPUT / "results.json")


def test_real_v10_regressions_and_expanded_subset(result):
    assert result["v10_regression"]["exact_excluding_created_at"]
    assert result["v10_regression"]["compatible_substitution_mcm_d"] == pytest.approx(.11652685244922001)
    assert result["v10_regression"]["three_node_mtd_change_mcm_d"] == pytest.approx(-1.7922277771804063)
    w = result["waterfall"]
    assert w["actuals_cutoff"] == "2026-11-15" and w["remaining_days"] == 15
    assert w["quantified_subset_adjustment_mcm_d"] == pytest.approx(.8766323770694658)
    assert w["planned_maintenance_effect_mcm_d"] is w["remaining_difference_mcm_d"] is None
    assert sum(v["delta_known_mcm_d"] for v in w["known_categories"].values()) == pytest.approx(w["quantified_subset_adjustment_mcm_d"])


def test_all_points_notices_and_source_classifications_are_retained(result):
    previous = read_json(V9 / "results.json")
    nodes = [{k:v for k,v in n.items() if k != "accounting_v11"} for n in result["maintenance"]["nodes"]]
    assert nodes == previous["contract"]["nodes"]
    assert len(nodes) == 33 and len(result["maintenance"]["notices"]) == 26
    assert len(result["maintenance"]["rich_scenarios"]) == 18
    assert result["maintenance"]["routing_scenarios"] == previous["routing_scenarios"]
    assert {row["node"] for row in result["maintenance"]["accounting"]["unresolved"]} == {"Åsgard", "Kristin", "Njord", "St Fergus"}


def test_real_physical_capacity_and_notice_reconciliation(result):
    for effect in result["maintenance"]["physical_effects"].values():
        for row in effect["intervals"]:
            c, a = row["technical_capacity_mcm_d"], row["available_capacity_mcm_d"]
            assert 0 <= a <= c
            assert row["production_without_maintenance_mcm_d"] <= c
            assert row["production_with_maintenance_mcm_d"] <= a
            assert 0 <= row["loss_mcm_d"] <= row["production_without_maintenance_mcm_d"]
    for s in result["maintenance"]["streams"]:
        for day,loss in s["daily_loss_mcm_d"].items():
            assert sum(p[day] for p in s["notice_profiles"].values()) == pytest.approx(loss)
            assert sum(p[day] for p in s["category_profiles"].values()) == pytest.approx(loss)
        assert statistics.mean(s["daily_loss_mcm_d"].values()) == pytest.approx(s["monthly_loss_mcm_d"])


def test_matched_comparisons_preserve_unknown_and_selected_field_components(result):
    for r in result["matched_input_comparisons"]:
        assert r["future_unknown_old_mcm_d"] == r["future_unknown_new_mcm_d"]
        assert r["selected_fields_old_mcm_d"] == r["selected_fields_new_mcm_d"]
        assert r["backend_complete_known_change_mcm_d"] is None
    assert result["future_month"]["adjusted_forecast_mcm_d"] is None
