"""Guards for the standalone contract. The Norway engine has its own tests."""
import pandas as pd
import pytest

from norway.maintenance_model import archived_capacity, capacity_profiles, compare_vintages, notice_changes, rows
from norway.maintenance import calendar_dates


def test_capacity_projection_preserves_merged_overlap_and_dst_volume():
    hour = pd.Timestamp("2025-10-26T01:00:00Z")
    events = [{"asset": "X", "event_id": identifier, "unavailable": {hour: 10. - available},
               "available": {hour: available}}
              for identifier, available in (("a", 4.), ("b", 4.), ("c", 8.))]
    notices = [{"asset": "X", "event_id": identifier, "source_metadata": {"type_of_unavailability": kind}}
               for identifier, kind in (("a", "Planned"), ("b", "Unplanned"), ("c", "Planned"))]
    profiles, hours = capacity_profiles(events, "2025-10", {"X": 10.}, notices)
    exported = rows("2025-10", "X", "field", profiles["X"], hours, status="test", statistic="as_announced")
    day, month = exported[25], exported[-1]
    assert day["hours"] == 25 and month["hours"] == 31 * 24 + 1
    assert day["rates_mcm_d"]["announced_unavailable"] == pytest.approx(6. / 25)
    assert day["volumes_mcm"]["announced_unavailable"] == pytest.approx(6. / 24)
    assert month["calendar_exposure_mcm"]["announced_unavailable"] == pytest.approx(6. / 25)
    assert month["volumes_mcm"]["announced_unavailable"] == pytest.approx(6. / 24)
    assert day["rates_mcm_d"]["announced_unplanned_unavailable"] is None
    assert month["rates_mcm_d"]["announced_planned_unavailable"] is None


def test_archived_aggregate_comparison_has_no_event_attribution_or_missing_as_zero():
    profile = dict.fromkeys(calendar_dates("2025-11"), 4.)
    a = archived_capacity("2025-11", "2025-11-17T23:59:59", profile, retrieved_at="2026-11-18", input_references=[])
    profile["2025-11-18"] = None
    b = archived_capacity("2025-11", "2025-12-07T23:59:59", profile, retrieved_at="2026-11-18", input_references=[])
    delta = compare_vintages(a, b)
    assert delta["notice_changes"] is None
    assert not delta["physical_supply_impact"]
    changed = next(r for r in delta["maintenance_capacity"] if r["delivery_start"] == "2025-11-18")
    assert changed["delta_rates_mcm_d"]["provider_unavailable"] is None
    month = next(r for r in delta["maintenance_capacity"] if r["grain"] == "month")
    assert month["delta_rates_mcm_d"]["provider_unavailable"] is None
    assert month["from_volumes_mcm"]["provider_unavailable"] is None
    with pytest.raises(ValueError, match="increasing order"):
        compare_vintages(b, a)
    with pytest.raises(ValueError, match="same delivery month"):
        compare_vintages(a, dict(b, month="2025-12"))


def test_notice_comparison_requires_evidence_to_identify_dismissal():
    notice = dict(asset="X", event_id="id", revision=1, published_at="2025-11-01T00:00:00Z",
                  start_utc="2025-11-06T00:00:00Z", end_exclusive_utc="2025-11-08T00:00:00Z",
                  raw_ranges={}, capacity_status="Absolute restriction", source_metadata={"affected_asset_or_unit": "Raw X"})
    a = {"forecast_origin": "2025-11-02T00:00:00+00:00", "notices": [notice]}
    b = {"forecast_origin": "2025-11-05T00:00:00+00:00", "notices": [], "notice_history": []}
    assert notice_changes(a, b)[0]["change"] == "left_delivery_ledger"
    b["notice_history"] = [dict(raw_node="Raw X", event_id="id", revision="002",
                                published_at="2025-11-03T00:00:00Z", status="Dismissed")]
    assert notice_changes(a, b)[0]["change"] == "dismissed"
    b["notices"] = [dict(notice, revision=3, published_at="2025-11-04T00:00:00Z", end_exclusive_utc="2025-11-07T00:00:00Z")]
    assert notice_changes(a, b)[0]["timing"] == "shortened"
