"""V6 orchestration, unknown propagation, dated evidence and offline replay."""
from copy import deepcopy
import socket

import pandas as pd
import pytest

from norway.analysis.maintenance_shadow_inputs import pinned_snapshot, refresh_snapshot, validate_snapshot, utc_timestamp
from norway.analysis.maintenance_shadow import calculate_snapshot, capacity_events, operating_references, period_change, workbook_comparison
from norway.analysis.verify_maintenance_shadow import verify_accounting
from norway.analysis.maintenance_shadow_inputs import ROOT, read_json


@pytest.fixture(scope="module")
def snapshot():
    return pinned_snapshot()


@pytest.fixture(scope="module")
def result(snapshot):
    return calculate_snapshot(snapshot)


def raw_notice(identifier, technical, available, *, asset="Visund", hours=24, revision="001", start="2026-11-01", aware=False):
    times = pd.date_range(pd.Timestamp(start, tz="Europe/Oslo").tz_convert("UTC"), periods=hours, freq="h")
    stamps = [time.isoformat() if aware else time.tz_localize(None).isoformat() for time in times]
    rows = []
    for kind, value in (("Technical Capacity", technical), ("Available Capacity", available), ("Unavailable Capacity", technical - available)):
        rows.append({"sid": "synthetic/" + identifier + "/" + kind, "fields": {
            "unit": "mcm_d", "frequency": "daily", "timezone": "Europe/Oslo",
            "source_obj": {"event_id": identifier, "affected_asset_or_unit": asset, "revision": revision,
                           "publication_date_time": "2026-10-01T12:00:00+00:00", "capacity_type": kind,
                           "event_status": "Active", "type_of_unavailability": "Planned"}},
            "points": dict.fromkeys(stamps, value)})
    return rows


def with_events(snapshot, records):
    current = deepcopy(snapshot)
    current["events"]["records"] = records
    return current


def test_replay_uses_no_network_and_is_deterministic(snapshot, result, monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("Replay must not access network")
    monkeypatch.setattr(socket.socket, "connect", blocked)
    assert calculate_snapshot(snapshot) == result
    verify_accounting(result)
    assert result["coverage"]["mapped_nodes"] == 22
    assert result["coverage"]["assessed_active_nodes"] == 6
    assert result["coverage"]["covered_positive_notices"] == 16
    assert result["national_additive_loss_mcm_d"] is None


def test_v5_selected_losses_reproduce(result):
    expected = {"Dvalin": .17660046236559135, "Ormen Lange": 6., "Oseberg": 2.635835483870968,
                "Troll": .09907401113671258, "Visund": 11.58437268518519, "Nyhamna": 0.}
    for node in result["nodes"]:
        if node["asset"] in expected:
            assert node["physical_loss_mcm_d"] == pytest.approx(expected[node["asset"]])
    assert {row["asset"] for row in result["nodes"] if row["active"] and row["physical_loss_mcm_d"] is None} == {"Åsgard", "Kristin", "Njord", "St Fergus"}


def test_oseberg_exception_and_invalid_month_remain_explicit(result):
    reference = result["operating_references"]["Oseberg"]
    assert reference["method"] == "p90_12m_min10_oseberg_only"
    assert reference["valid_month_count"] == 11
    assert reference["excluded_reference_months"] == ["2026-05"]
    assert reference["strict_normal_throughput_mcm_d"] is None
    assert any(row.get("month") == "2026-05" and row["source_value_bcm"] < 0 for row in result["production_exclusions"])


def test_no_incomplete_exception_for_other_fields(snapshot):
    current = deepcopy(snapshot)
    capture = next(row for row in current["production"] if row["records"][0]["fields"]["source_obj"]["discovery_field_name"] == "VISUND")
    points = capture["records"][0]["points"]
    key = next(stamp for stamp in points if stamp.startswith("2026-05"))
    points[key] = -1
    references, _ = operating_references(current)
    assert references["Visund"]["normal_throughput_mcm_d"] is None


def test_target_observations_do_not_change_reference(snapshot, result):
    current = deepcopy(snapshot)
    for capture in current["production"]:
        capture["records"][0]["points"]["2026-11-01 00:00:00"] = 100000
    refs, _ = operating_references(current)
    assert refs == result["operating_references"]


def test_incompatible_production_stays_unknown(snapshot):
    current = deepcopy(snapshot)
    source = next(row for row in current["production"] if row["records"][0]["fields"]["source_obj"]["discovery_field_name"] == "VISUND")
    source["records"][0]["fields"]["unit"] = "GWh"
    refs, exclusions = operating_references(current)
    assert refs["Visund"]["normal_throughput_mcm_d"] is None
    assert any("Incompatible" in row["reason"] for row in exclusions)


@pytest.mark.parametrize("aware", [False, True])
@pytest.mark.parametrize("released_available", [16, 20])
def test_matched_release_preserves_independent_ceiling(snapshot, aware, released_available):
    records = raw_notice("parent", 20, 10, aware=aware) + raw_notice("release", 10, released_available, aware=aware)
    current = with_events(snapshot, records)
    events, ledger, unresolved, _ = capacity_events(current)
    assert not unresolved
    assert events[0]["absolute_reference_ceiling"] == 20
    assert set(events[0]["available"].values()) == {released_available}
    assert ledger[1]["reference_event_id"] == "parent"
    result = calculate_snapshot(current)
    node = next(row for row in result["nodes"] if row["asset"] == "Visund")
    assert node["physical_loss_mcm_d"] == 0
    assert node["technical_capacity_mcm_d"] == 20
    assert node["fixed80_loss_mcm_d"] == pytest.approx(.8 * (20 - released_available) / 30)
    verify_accounting(result)


def test_released_parent_does_not_remove_independent_restriction(snapshot):
    records = raw_notice("parent", 20, 10) + raw_notice("release", 10, 20) + raw_notice("other", 20, 5)
    result = calculate_snapshot(with_events(snapshot, records))
    node = next(row for row in result["nodes"] if row["asset"] == "Visund")
    normal = node["normal_throughput_mcm_d"]
    assert node["physical_loss_mcm_d"] == pytest.approx((min(normal, 20) - 5) / 30)
    verify_accounting(result)


@pytest.mark.parametrize("records", [raw_notice("unmatched", 10, 15), raw_notice("upgrade_claim", 20, 25)])
def test_unmatched_signed_notice_does_not_invent_absolute_state(snapshot, records):
    current = with_events(snapshot, records)
    events, ledger, unresolved, _ = capacity_events(current)
    assert not events and unresolved["Visund"]
    result = calculate_snapshot(current)
    node = next(row for row in result["nodes"] if row["asset"] == "Visund")
    assert node["physical_loss_mcm_d"] is node["fixed80_loss_mcm_d"] is None
    assert ledger[0]["raw_ranges"]["Unavailable Capacity"][0] < 0


@pytest.mark.parametrize("defect", ["identity", "unit", "empty", "missing_kind"])
def test_new_invalid_revision_blocks_older_valid_notice(snapshot, defect):
    old = raw_notice("notice", 20, 10)
    newer = raw_notice("notice", 20, 10, revision="002")
    if defect == "identity":
        newer[0]["points"] = dict.fromkeys(newer[0]["points"], 15)
    elif defect == "unit":
        newer[0]["fields"]["unit"] = "GWh"
    elif defect == "empty":
        for row in newer:
            row["points"] = {}
    else:
        newer.pop()
    current = with_events(snapshot, old + newer)
    events, ledger, unresolved, _ = capacity_events(current)
    assert not events and unresolved["Visund"] == ["notice"]
    assert len(ledger) == 1 and ledger[0]["revision"] == 2


@pytest.mark.parametrize("mode", ["failure", "empty", "success"])
def test_refresh_retains_actual_dates_or_captures_new_records(snapshot, mode):
    fallback = deepcopy(snapshot)
    def fetch(connection, query, **kwargs):
        if "past_events" not in query:
            assert "+00:00" not in kwargs["end"] and not kwargs["end"].endswith("Z")
        if mode == "failure":
            raise RuntimeError("Do not export provider details")
        records = fallback["events"]["records"] if "past_events" in query else next(
            row["records"] for row in fallback["production"] if row["records"][0]["sid"] in query)
        return {"records": records if mode == "success" else [], "retrieved_at": "2026-11-17T09:00:00+00:00", "query": query}
    current = refresh_snapshot("2026-11-17T08:00:00Z", "2026-11", fallback=fallback, connection=object(), fetch=fetch)
    if mode == "success":
        assert not current["events"]["fallback"]
        assert current["events"]["retrieved_at"] == "2026-11-17T09:00:00+00:00"
        assert all(not row["fallback"] for row in current["production"])
    else:
        assert current["events"]["fallback"]
        assert current["events"]["retrieved_at"] == fallback["events"]["retrieved_at"]
        assert current["production"][0]["retrieved_at"] == fallback["production"][0]["retrieved_at"]
        assert "Do not export" not in str(current)


def test_wrong_month_fallback_does_not_imply_no_outages(snapshot):
    current = deepcopy(snapshot)
    current["month"] = "2026-12"
    result = calculate_snapshot(current)
    assert not result["coverage"]["maintenance_month_coverage_verified"]
    assert all(row["active"] is None and row["physical_loss_mcm_d"] is None and row["fixed80_loss_mcm_d"] is None for row in result["nodes"])
    assert all(row["workbook_embedded_deduction_mcm_d"] is None for row in result["nodes"])


@pytest.mark.parametrize("asof,expected", [("2026-11-01T00:00:00+01:00", None), ("2026-11-16T12:00:00Z", 2.), ("2026-12-01T00:00:00+01:00", None)])
def test_signed_period_change_and_boundaries(asof, expected):
    losses = {f"2026-11-{day:02}": 4. if day <= 15 else 0. for day in range(1, 31)}
    result = period_change(losses, asof)
    assert result["delta_known_mcm_d"] == expected
    assert result["elapsed_days"] + result["remaining_days"] == 30
    losses["2026-11-01"] = None
    assert period_change(losses, asof)["delta_known_mcm_d"] is None


def test_workbook_scope_and_month_are_gated(snapshot):
    for asset in ("Oseberg", "Troll", "Nyhamna", "St Fergus"):
        assert workbook_comparison(snapshot, asset, 1)["workbook_embedded_deduction_mcm_d"] is None
    assert workbook_comparison(snapshot, "Visund", 1)["workbook_minus_physical_mcm_d"] == pytest.approx(10.5975)
    current = {**snapshot, "month": "2027-01"}
    assert workbook_comparison(current, "Visund", 1)["workbook_embedded_deduction_mcm_d"] is None


def test_source_observation_age_is_independent_of_retrieval_age(result):
    reference = result["operating_references"]["Visund"]
    assert reference["last_observation_month"] == "2026-08"
    assert reference["reference_month_end_age_days"] == 77
    assert reference["missing_completed_tail_months"] == 2
    assert reference["production_sources"][0]["retrieved_after_analysis_asof"]


def test_snapshot_validation_rejects_duplicate_nodes_and_naive_asof(snapshot):
    current = deepcopy(snapshot)
    current["node_mappings"][-1] = current["node_mappings"][0]
    with pytest.raises(ValueError, match="22 unique"):
        validate_snapshot(current)
    with pytest.raises(ValueError, match="UTC offset"):
        utc_timestamp("2026-11-17T12:00:00")
    with pytest.raises(ValueError, match="YYYY-MM"):
        validate_snapshot({**snapshot, "month": "November 2026"})


def test_dst_day_and_overlapping_shutdowns_reconcile(snapshot):
    records = raw_notice("shutdown", 20, 0, start="2026-10-25", hours=25)
    records += raw_notice("overlap", 20, 0, start="2026-10-25", hours=25)
    current = with_events(snapshot, records)
    current.update({"month": "2026-10", "as_of": "2026-10-26T12:00:00Z"})
    current["events"]["forecast_month"] = "2026-10"
    result = calculate_snapshot(current)
    node = next(row for row in result["nodes"] if row["asset"] == "Visund")
    without = min(20, node["normal_throughput_mcm_d"])
    day = next(row for row in result["daily_effects"] if row["asset"] == "Visund" and row["date"] == "2026-10-25")
    assert day["physical_loss_mcm_d"] == pytest.approx(without)
    assert day["binding_fraction"] == pytest.approx(1.)
    assert node["physical_loss_mcm_d"] == pytest.approx(without / 31)
    assert [row["joint_asset_attribution_mcm_d"] for row in result["notice_ledger"]] == pytest.approx([without / 62] * 2)
    verify_accounting(result)


def test_partial_hour_at_month_end_uses_calendar_denominator(snapshot):
    current = with_events(snapshot, raw_notice("partial", 20, 0, start="2026-11-30T23:30", hours=1))
    result = calculate_snapshot(current)
    node = next(row for row in result["nodes"] if row["asset"] == "Visund")
    assert node["physical_loss_mcm_d"] == pytest.approx(min(20, node["normal_throughput_mcm_d"]) * .5 / 24 / 30)
    verify_accounting(result)


def test_real_read_only_capture_replays_without_retrieval(monkeypatch):
    folder = ROOT / "outputs/norway_review/maintenance-shadow_20261117-v6-current"
    captured = read_json(folder / "raw-snapshot.json")
    expected = read_json(folder / "results.json")
    assert captured["mode"] == "fresh_read_only"
    assert not captured["events"]["fallback"]
    assert all(not source["fallback"] for source in captured["production"])
    def blocked(*args, **kwargs):
        raise AssertionError("Captured replay must stay offline")
    monkeypatch.setattr(socket.socket, "connect", blocked)
    actual = calculate_snapshot(captured)
    # Retrieval-ledger and exit-scope metadata can improve without rewriting
    # the preserved v6 fixture or changing its physical calculation.
    for key in ("nodes", "daily_effects", "network", "operating_references"):
        assert actual[key] == expected[key]
