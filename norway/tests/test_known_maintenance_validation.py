"""Focused checks of the historical comparison's common baseline and caps."""

import pandas as pd
import pytest

from norway.analysis.known_maintenance_validation import score_intervals


def event(node, identifier, technical, available):
    stamp = pd.Timestamp("2024-03-31T00:00:00Z")
    return {"asset": node, "event_id": identifier, "absolute_reference_ceiling": technical,
            "technical": {stamp: technical}, "unavailable": {stamp: technical - available},
            "available": {stamp: available}}


def test_spare_capacity_and_overlap_on_a_short_oslo_day():
    events = [event("Visund", "one", 20, 13), event("Visund", "two", 20, 12)]
    result = score_intervals("2024-03", events, {"Visund": 10}, network=False)
    day = result["daily_model"][-1]
    assert day["notice_ids"] == ["two"]
    assert day["unavailable:Visund"] == pytest.approx(8 / 23)
    assert day["physical_loss"] == 0
    assert result["estimates_mcm_d"] == pytest.approx(
        {"no_loss": 10, "capped_capacity": 10 - 8 / 23 / 31, "physical": 10}
    )


def test_network_only_adds_plant_loss_on_surviving_feed():
    events = [event("Ormen Lange", "field", 50, 30), event("Nyhamna", "plant", 80, 40)]
    reference = {"Ormen Lange": 45, "Aasta Hansteen": 15, "Dvalin": 5}
    result = score_intervals("2024-03", events, reference, network=True)
    day = result["daily_model"][-1]
    assert day["upstream_loss"] == pytest.approx(15 / 23)
    assert day["incremental_plant_loss"] == pytest.approx(10 / 23)
    assert day["standalone_plant_loss"] == pytest.approx(25 / 23)
    assert day["physical_loss"] == pytest.approx(25 / 23)
    assert day["capped_capacity_loss"] == pytest.approx(40 / 23)
    assert result["worked_plant"]["notice_ids"] == ["field", "plant"]


def test_reference_is_bounded_consistently_and_infeasible_plant_is_rejected():
    result = score_intervals("2024-03", [event("Visund", "one", 20, 12)], {"Visund": 24}, network=False)
    assert result["estimates_mcm_d"]["no_loss"] == 20
    assert result["bounded_nodes"] == ["Visund"]
    assert result["estimates_mcm_d"]["capped_capacity"] == result["estimates_mcm_d"]["physical"]

    with pytest.raises(ValueError, match="plant ceiling"):
        score_intervals("2024-03", [event("Nyhamna", "plant", 50, 25)],
                        {"Ormen Lange": 45, "Aasta Hansteen": 15, "Dvalin": 5}, network=True)
