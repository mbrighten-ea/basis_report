"""V5 experimental capacity-state accounting; replay pinned inputs without I/O feeds.

Source validation, scope decisions and evaluation live here. The shared pure
throughput core and established hourly/Oslo-day interval merger do all losses.
"""
from __future__ import annotations

import calendar
from collections import Counter, defaultdict
from copy import deepcopy
import csv
import json
import math
import statistics

import pandas as pd

from norway.analysis.maintenance_states_inputs import OUTPUT, PILOT, V2, V3, V4, read_json, save, protect
from norway.analysis.maintenance_coverage_research import (
    CANDIDATES, current_inventory, enrich_daily, network_accounting, period_accounting, notice_identity,
    reconcile_network_notices, workbook_accounting,
)
from norway.analysis.maintenance_coverage_scopes import PHYSICAL, CONDITIONAL, UNASSESSED, FIELD_SCOPES, SPECIAL_SCOPES
from norway.analysis.maintenance_throughput import normal_throughput, preceding_months, field_month_effects, capacity_transition, error_statistics
from norway.analysis.maintenance_throughput_research import load_monthly_rates, aggregate_fields, load_events
from norway.analysis.maintenance_impact_reconciliation import frames, anomaly_audit, month_touched
from norway.site_impacts import triplets

MONTH = "2026-11"
SCOPES = deepcopy(FIELD_SCOPES)
SCOPES["Troll"] = {
    "classification": CONDITIONAL, "fields": ["TROLL"], "workbook_comparable": False,
    "reason": "Exploratory Troll marketed-field proxy for the named entry node, in standard mcm/d. Kollsnes also takes other fields: neither whole-plant capacity nor its other feeds are assigned to Troll. Exact entry basis and gas/oil-system boundary remain conditional. The workbook regression is preserved.",
    "dependencies": ["Kollsnes", "Separate workbook regression, unchanged"],
}
PROTOCOL = {
    "purpose": "Broad physically credible coverage; no tuning to retrospective error",
    "primary_reference": "Strict complete-window 12-month P90; demonstrated capability, not a forecast of unconstrained production",
    "incomplete_window_proposal": "Research only: at least 10 of the preceding 12 valid monthly group observations. No imputation; 9/11/12 minimums are predefined missingness sensitivities. No accepted gate is relaxed.",
    "historical": "2024–2025 monthly-change comparison on revised history. Existing v3 Visund/Oseberg quality gates and original eligible pairs retained; Troll extension uses the same gates. Annual candidates additionally require Q<=common ceiling. Strict and incomplete cohorts reported separately; all methods compared on identical pairs within each cohort.",
    "holdout": "2026 observations descriptive only. No 2026 fitting, scoring or error-driven choice. No reconstructed publication lag or origin-known schedule claim.",
    "releases": "Signed U is evidence, not absolute availability. Resolve only an identifiable reference state with an independent ceiling; retain unresolved records and existing historical exclusions. No automatic upgrade from a negative U.",
    "aggregation": "Oslo calendar-day rates then full calendar-month mean. Standalone notices, merged nodes and incremental downstream network contributions are distinct, never summed across overlapping envelopes.",
    "live": "No production methodology adoption, dashboard integration or operational changes",
}
SCOPE_EVIDENCE = [
    {"url": "https://factpages.sodir.no/en/field/pageview/all/43625", "checked_date": "2026-11-17",
     "finding": "SODIR itself lists Oseberg May2026 net saleable gas as -0.007109 bill Sm3. Its cause/accounting revision rationale was not established. This is not physical negative production and is excluded. The page describes connected fields, injection and gradual gas blowdown.",
     "consequence": "Refresh confirms the invalid observation rather than repairing it. Incomplete windows are a separate proposed experiment."},
    {"url": "https://gassco.eu/wp-content/uploads/2023/04/principles-for-publication_rev-01.12.2020.pdf", "checked_date": "2026-11-17",
     "finding": "An entry node can cover multiple licences. Availability describes transport/processing opportunities; network flexibility means capacity changes need not change deliveries. This does not establish rich/dry-volume equivalence.",
     "consequence": "Named-field mappings can remain conditional; an event capacity delta is not automatically production lost."},
    {"url": "https://gassco.eu/en/prosessanlegg/karsto/", "checked_date": "2026-11-17",
     "finding": "Rich gas from Statpipe/Åsgard Transport is separated into gas and liquid products; dry gas is exported after separation.",
     "consequence": "Neither gross wellbore gas nor marketed dry gas is silently used as rich inlet throughput."},
    {"url": "https://gassco.eu/en/prosessanlegg/kollsnes/", "checked_date": "2026-11-17",
     "finding": "Kollsnes processes Troll, Fram, Visund and Kvitebjørn streams.",
     "consequence": "Troll-only marketed output can be explored for Troll node, not substituted for total Kollsnes flow or added to overlapping plant losses."},
    {"url": "https://gassco.eu/en/mottaksterminaler/the-united-kingdom/", "checked_date": "2026-11-17",
     "finding": "St Fergus receives Norwegian Vesterled dry gas and British FUKA rich gas.",
     "consequence": "A terminal notice is not a unique Norwegian production deduction without feed and route attribution."},
    {"url": "https://gassco.eu/en/rorledningsnettverk/vesterled/", "checked_date": "2026-11-17",
     "finding": "Vesterled links Heimdal to St Fergus.",
     "consequence": "Physical connection is established; spare capacity on alternative dated exits is not established."},
    {"url": "https://factpages.sodir.no/en/field/pageview/all/43751", "checked_date": "2026-11-17",
     "finding": "Njord monthly gross production is available as a sum of wellbores, alongside saleable production.",
     "consequence": "Useful definition diagnostic; it is not host-node inlet metering or a confirmed conversion of capacity to marketed gas."},
]


def scope_for(asset):
    row = SCOPES[asset]
    return {"compatible": True, "status": row["classification"], "explanation": row["reason"],
            "production_unit": "mcm/d", "capacity_unit": "mcm/d"}


def production_inputs():
    historical_capture = read_json(OUTPUT / "production-historical-pre2026.json")
    historical, provenance, invalid = load_monthly_rates(historical_capture["records"])
    historical_v4 = read_json(V4 / "results.json")["historical_rates_pre2026"]
    for field, values in historical_v4.items():
        historical.setdefault(field, {}).update(values)
    descriptive, ids = {}, {}
    refresh = read_json(OUTPUT / "production-refresh-descriptive.json")
    for record in refresh["records"]:
        fields = record["fields"]
        # Reuse the production loader's metadata checks without admitting 2026 scores.
        load_monthly_rates([record])
        field = fields["source_obj"]["discovery_field_name"]
        ids[field] = record["sid"]
        observations = descriptive.setdefault(field, {})
        for stamp, value in record["points"].items():
            month = stamp[:7]
            if not math.isfinite(value) or value < 0:
                invalid.append({"field": field, "month": month, "source_value_bcm": value, "sid": record["sid"],
                                "context": "Descriptive refresh only", "reason": "Invalid operating observation, excluded without repair"})
                continue
            observations[month] = value * 1000 / calendar.monthrange(int(month[:4]), int(month[5:]))[1]
    assert all(month < "2026" for values in historical.values() for month in values)
    return historical, descriptive, ids, provenance, invalid


def reference_table(descriptive, ids):
    rows = []
    groups = {asset: row["fields"] for asset, row in SCOPES.items()}
    groups["Aasta Hansteen feed"] = ["AASTA HANSTEEN"]
    for asset, fields in groups.items():
        observations = aggregate_fields(descriptive, fields)
        latest = max(observations)
        origin = (pd.Timestamp(latest + "-01") + pd.DateOffset(months=1)).strftime("%Y-%m")
        methods = [(name, method, window, None) for name, (method, window) in CANDIDATES.items()]
        methods += [(f"p90_12m_min{count}", "p90", 12, count) for count in (9, 10, 11, 12)]
        for candidate, method, window, minimum in methods:
            try:
                proxy = normal_throughput(observations, origin, method, window_months=window, minimum_valid_months=minimum)
            except ValueError as error:
                proxy = {"normal_throughput_mcm_d": None, "status": str(error), "origin_month": origin}
            rows.append({"asset": asset, "candidate": candidate, "last_observation_month": latest,
                         "reference_retrieved_at": read_json(OUTPUT / "production-refresh-descriptive.json")["retrieved_at"],
                         "source_ids": [ids[field] for field in fields], "quantity_role": "Descriptive capability reference, not observed November production", **proxy})
    return rows


def snapshot(events, inventory, references, raw_ledger, previous):
    # Existing v4 estimates are replayed below, not silently recalibrated.
    daily, monthly, notices, examples = [], [], [], []
    by_id = {row["event_id"]: row for row in raw_ledger}
    for row in inventory:
        asset = row["asset"]
        own = [event for event in events if event["asset"] == asset]
        if not own:
            continue
        intervals, ceilings = frames(own, MONTH)
        ceiling = ceilings[asset]
        row["notified_technical_capacity_mcm_d"] = ceiling
        row["merged_unavailable_capacity_monthly_mcm_d"] = math.fsum((ceiling - frame["available"][asset]) * frame["weight"] / 30 for frame in intervals)
        if asset not in SCOPES:
            daily.extend(deepcopy(day) for day in previous["daily_effects"] if day["asset"] == asset and day["method"] == "capacity_only")
            notices.extend(deepcopy(notice) for notice in previous["notice_ledger"] if notice["asset"] == asset)
            continue
        row.update({"classification": SCOPES[asset]["classification"], "reason": SCOPES[asset]["reason"],
                    "connected_fields": SCOPES[asset]["fields"], "dependencies": SCOPES[asset]["dependencies"]})
        selected_method = "p90_12m_min10" if asset == "Oseberg" else "p90_12m"
        if asset == "Oseberg":
            row["reason"] += " Strict current window fails May 2026 component. The displayed estimate uses the explicitly experimental 11-valid-month reference; approval is required before adopting any incomplete-window rule."
        row["selected_research_method"] = selected_method
        for reference in [value for value in references if value["asset"] == asset]:
            normal = reference["normal_throughput_mcm_d"]
            if normal is None:
                continue
            method = reference["candidate"]
            effect = field_month_effects(intervals, MONTH, asset, ceiling, normal, scope_for(asset))
            effect.update({"method": method, "classification": row["classification"], "source_ids": reference["source_ids"],
                           "normal_reference": reference, "normal_exceeds_current_ceiling": normal > ceiling,
                           **period_accounting({day["date"]: day["loss_mcm_d"] for day in effect["daily"]})})
            # Only the established directly comparable workbook field deductions.
            old = next((old for old in previous["monthly_effects"] if old["asset"] == asset and old["method"] == "p90_12m"), {})
            effect["workbook_embedded_gas_deduction_mcm_d"] = old.get("workbook_embedded_gas_deduction_mcm_d")
            daily.extend(enrich_daily(effect, method, reference["source_ids"], row["classification"], intervals))
            examples.extend({"asset": asset, "method": method, "kind": kind, **example} for kind, example in effect["examples"].items())
            monthly.append({key: value for key, value in effect.items() if key not in ("daily", "examples")})
            for event in own:
                isolated_frames, _ = frames([event], MONTH, {asset: ceiling})
                isolated = field_month_effects(isolated_frames, MONTH, asset, ceiling, normal, scope_for(asset))
                notices.append({**notice_identity(event, by_id[event["event_id"]]), "method": method,
                                "classification": row["classification"], "production_source_ids": reference["source_ids"],
                                "normal_throughput_mcm_d": normal, "normal_reference_end": reference["last_observation_month"],
                                "standalone_notice_physical_loss_mcm_d": isolated["monthly_loss_mcm_d"],
                                "joint_asset_attribution_mcm_d": effect["notice_allocation_monthly_mcm_d"].get(event["event_id"], 0.0),
                                "workbook_event_inclusion_proven": False,
                                "workbook_schedule_status": by_id[event["event_id"]]["reconciliation"]})
        selected = next(value for value in monthly if value["asset"] == asset and value["method"] == selected_method)
        row["snapshot_physical_loss_mcm_d"] = selected["monthly_loss_mcm_d"]
    network = network_accounting(events, references)
    reconcile_network_notices(notices, events, raw_ledger, network)
    plant = next(row for row in inventory if row["asset"] == "Nyhamna")
    plant["snapshot_physical_loss_mcm_d"] = next(row["standalone_plant_loss_mcm_d"] for row in network["monthly"] if row["method"] == "p90_12m")
    return daily, monthly, notices, examples, network


def historical_evaluation(historical, events, anomalies, previous):
    """Frozen original gates, with separate strict and incomplete annual cohorts."""
    base = deepcopy(previous["evaluation"]["comparisons"])
    exclusions = deepcopy(previous["evaluation"]["exclusions"])
    # Extend only Troll; original Visund/Oseberg eligible pairs are immutable.
    asset = "Troll"
    own = [event for event in events if event["asset"] == asset]
    observations = aggregate_fields(historical, SCOPES[asset]["fields"])
    for target in [f"{year}-{month:02}" for year in (2024, 2025) for month in range(1, 13)]:
        reference = preceding_months(target, 1)[0]
        reasons = []
        try:
            maximum = normal_throughput(observations, target, "rolling_max")["normal_throughput_mcm_d"]
            if target not in observations or reference not in observations:
                raise ValueError("Missing target/reference observation")
        except ValueError as error:
            exclusions.append({"asset": asset, "target": target, "reasons": [str(error)]})
            continue
        ceilings = [frames(own, month)[1].get(asset) for month in (reference, target)]
        present = [value for value in ceilings if value is not None]
        affected = [row["event_id"] for row in anomalies if row["asset"] == asset and any(month_touched(row, month) for month in (reference, target))]
        if affected:
            reasons.append("Signed recovery or invalid absolute capacity: " + ", ".join(affected))
        if not present:
            reasons.append("No notified absolute ceiling within pair")
        elif len(present) == 2 and min(present) / max(present) < .95:
            reasons.append("Monthly notified ceilings differ by over 5%")
        if present and maximum > max(present) + 1e-9:
            reasons.append("Prior six-month maximum exceeds notified ceiling; unchanged v3 gate")
        if reasons:
            exclusions.append({"asset": asset, "target": target, "reasons": reasons})
            continue
        ceiling = max(present)
        effects = [field_month_effects(frames(own, month, {asset: ceiling})[0], month, asset, ceiling, maximum, scope_for(asset)) for month in (reference, target)]
        base.append({"asset": asset, "target": target, "reference": reference, "technical_capacity_mcm_d": ceiling,
                     "reference_observed_mcm_d": observations[reference], "target_observed_mcm_d": observations[target],
                     "fixed80_change_mcm_d": .8 * (effects[0]["monthly_unavailable_capacity_mcm_d"] - effects[1]["monthly_unavailable_capacity_mcm_d"])})
    comparisons, eligibility, monthly = [], [], []
    for old in base:
        asset, target, reference, ceiling = (old[key] for key in ("asset", "target", "reference", "technical_capacity_mcm_d"))
        observations = aggregate_fields(historical, SCOPES[asset]["fields"])
        own = [event for event in events if event["asset"] == asset]
        for cohort, minimum in (("strict", None), ("research_incomplete_min10", 10)):
            normals, reasons = {}, []
            for candidate, (method, window) in CANDIDATES.items():
                try:
                    proxy = normal_throughput(observations, target, method, window_months=window,
                                              minimum_valid_months=minimum if window == 12 else None)
                    if proxy["normal_throughput_mcm_d"] > ceiling + 1e-9:
                        raise ValueError(candidate + " exceeds unchanged pair ceiling")
                    normals[candidate] = proxy
                except ValueError as error:
                    reasons.append(candidate + ": " + str(error))
            eligibility.append({"asset": asset, "target": target, "cohort": cohort, "eligible": not reasons, "reasons": reasons})
            if reasons:
                continue
            deltas = {"persistence": 0.0, "fixed80": old["fixed80_change_mcm_d"]}
            for candidate, proxy in normals.items():
                effects = []
                for month in (reference, target):
                    effect = field_month_effects(frames(own, month, {asset: ceiling})[0], month, asset, ceiling,
                                                 proxy["normal_throughput_mcm_d"], scope_for(asset))
                    effects.append(effect)
                    monthly.append({"asset": asset, "target": target, "month": month, "method": candidate, "cohort": cohort,
                                    "normal_reference": proxy, "binding_days": effect["binding_day_equivalents"],
                                    "non_binding_days": effect["non_binding_day_equivalents"], "loss_mcm_d": effect["monthly_loss_mcm_d"],
                                    "technical_capacity_mcm_d": ceiling,
                                    "large_loss_month": effect["monthly_loss_mcm_d"] >= .5 * proxy["normal_throughput_mcm_d"]})
                deltas[candidate] = effects[0]["monthly_loss_mcm_d"] - effects[1]["monthly_loss_mcm_d"]
            for method, change in deltas.items():
                prediction = old["reference_observed_mcm_d"] + change
                comparisons.append({"asset": asset, "target": target, "reference": reference, "method": method, "cohort": cohort,
                                    "capacity_change_type": "recovery" if old["fixed80_change_mcm_d"] > 1e-9 else "restriction" if old["fixed80_change_mcm_d"] < -1e-9 else "unchanged",
                                    "observed_target_mcm_d": old["target_observed_mcm_d"], "observed_reference_mcm_d": old["reference_observed_mcm_d"],
                                    "prediction_mcm_d": prediction, "change_mcm_d": change,
                                    "technical_capacity_mcm_d": ceiling,
                                    "target_observed_above_ceiling": old["target_observed_mcm_d"] > ceiling,
                                    "error_mcm_d": prediction - old["target_observed_mcm_d"], "unit": "mcm/d"})
    metrics, influence = [], []
    for cohort in ("strict", "research_incomplete_min10"):
        for asset in ("Visund", "Oseberg", "Troll", "Common covered cohort"):
            for method in ("persistence", "fixed80", *CANDIDATES):
                selected = [row for row in comparisons if row["cohort"] == cohort and row["method"] == method and (asset == "Common covered cohort" or row["asset"] == asset)]
                metrics.append({"asset": asset, "cohort": cohort, "method": method, "unit": "mcm/d",
                                "contributing_fields": dict(Counter(row["asset"] for row in selected)),
                                **error_statistics([row["error_mcm_d"] for row in selected])})
                for removed in selected:
                    influence.append({"asset": asset, "cohort": cohort, "method": method,
                                      "removed_asset": removed["asset"], "removed_target": removed["target"],
                                      **error_statistics([row["error_mcm_d"] for row in selected if row is not removed])})
    subgroups = []
    for cohort in ("strict", "research_incomplete_min10"):
        for change_type in ("recovery", "restriction", "unchanged"):
            for method in ("persistence", "fixed80", *CANDIDATES):
                selected = [row for row in comparisons if row["cohort"] == cohort and row["method"] == method and row["capacity_change_type"] == change_type]
                subgroups.append({"cohort": cohort, "capacity_change_type": change_type, "method": method,
                                  **error_statistics([row["error_mcm_d"] for row in selected])})
    return {"comparisons": comparisons, "metrics": metrics, "subgroup_metrics": subgroups, "eligibility": eligibility, "base_exclusions": exclusions,
            "monthly_effects": monthly, "leave_one_pair_out": influence,
            "unscored": "Signed releases/test/upgrade examples and rich-gas/exit cases are not new accuracy evidence. Existing anomaly exclusions remain unchanged."}


def signed_evidence(historical, events):
    captures = [read_json(PILOT / "historical-event-records.json"), read_json(V3 / "additional-event-records.json"), read_json(OUTPUT / "troll-events-pre2026.json")]
    ledger, records = [], {}
    for capture in captures:
        for record in capture["records"]:
            meta = record["fields"]["source_obj"]
            if record["fields"].get("unit") not in ("mcm/d", "mcm_d") or record["fields"].get("timezone") != "Europe/Oslo":
                raise ValueError("Signed capacity evidence has incompatible units/timezone")
            records.setdefault(meta["event_id"], {})[meta["capacity_type"]] = record
        for anomaly in anomaly_audit(capture):
            text = ((anomaly.get("reason") or "") + " " + (anomaly.get("remarks") or "")).lower()
            if not anomaly["signed_identity_valid"]:
                kind = "Unresolved inconsistent source identity"
            elif "technical capacity" in text:
                kind = "Claimed technical-capacity change; effective ceiling unresolved"
            elif "test" in text:
                kind = "Temporary capacity test; absolute reference required"
            else:
                kind = "Relative release/increase; not an absolute technical ceiling"
            ledger.append({**anomaly, "is_signed_negative": anomaly["unavailable_range"][0] < 0,
                           "interpretation_v5": kind, "resolved_joint_application": False,
                           "signed_production_effect_mcm_d": None})
    examples = []
    # Oseberg release and its contemporaneous parent have exactly matching A.
    parent = next(event for event in events if event["event_id"] == "2024-85")
    release = records["2024-360"]
    changed = deepcopy(parent)
    baseline = release["Technical Capacity"]["points"]
    after = release["Available Capacity"]["points"]
    for stamp, old_available in baseline.items():
        time = pd.Timestamp(stamp, tz="UTC")
        if time not in parent["available"] or not math.isclose(parent["available"][time], old_available):
            raise ValueError("Signed release no longer matches its identified parent state")
        changed["available"][time] = after[stamp]
        changed["unavailable"][time] = parent["technical"][time] - after[stamp]
    asset, month, ceiling = "Oseberg", "2024-09", 27.0
    normal = normal_throughput(aggregate_fields(historical, SCOPES[asset]["fields"]), month, "p90", window_months=12)
    own = [event for event in events if event["asset"] == asset]
    before = field_month_effects(frames(own, month, {asset: ceiling})[0], month, asset, ceiling, normal["normal_throughput_mcm_d"], scope_for(asset))
    after_effect = field_month_effects(frames([changed if event["event_id"] == parent["event_id"] else event for event in own], month, {asset: ceiling})[0], month, asset, ceiling, normal["normal_throughput_mcm_d"], scope_for(asset))
    transition = capacity_transition(normal["normal_throughput_mcm_d"], ceiling, 20.5, 26.0,
                                     reference_evidence="2024-360 source baseline 20.5 matches 2024-85 at every release hour; independent parent C=27")
    examples.append({"event_id": "2024-360", "asset": asset, "month": month, "normal_reference": normal, **transition,
                     "monthly_joint_loss_before_mcm_d": before["monthly_loss_mcm_d"], "monthly_joint_loss_after_mcm_d": after_effect["monthly_loss_mcm_d"],
                     "monthly_joint_production_change_mcm_d": before["monthly_loss_mcm_d"] - after_effect["monthly_loss_mcm_d"],
                     "daily_before": before["daily"], "daily_after": after_effect["daily"],
                     "assumption": "Conditional node scope and reference-parent match; revised schedule, not real-time validation"})
    for row in ledger:
        if row["event_id"] == "2024-360":
            row.update({"resolved_joint_application": True, "signed_production_effect_mcm_d": examples[-1]["monthly_joint_production_change_mcm_d"],
                        "effect_denominator": "Full September calendar month, not active-day rate", "reference_event_id": "2024-85"})
    # Ormen's next-day chain exceeds the independent prior ceiling: only first
    # 24h of 11->16 is bounded by a known C. This is an isolated state example.
    ormen = next(event for event in events if event["event_id"] == "2025-264")
    assert max(ormen["technical"].values()) == 18.6 and set(ormen["available"].values()) == {11.0}
    release_a = records["2025-264-A"]
    assert set(release_a["Technical Capacity"]["points"].values()) == {11.0}
    assert set(release_a["Available Capacity"]["points"].values()) == {16.0}
    assert max(ormen["available"].keys()) + pd.Timedelta(hours=1) == pd.Timestamp(min(release_a["Technical Capacity"]["points"]), tz="UTC")
    normal = normal_throughput(historical["ORMEN LANGE"], "2025-06", "p90", window_months=12)
    transition = capacity_transition(normal["normal_throughput_mcm_d"], 18.6, 11, 16,
                                     reference_evidence="Immediately preceding 2025-264 ends at A=11,C=18.6; same baseline in 264-A")
    start = pd.Timestamp(min(release_a["Available Capacity"]["points"]), tz="UTC")
    superseded = pd.Timestamp(min(records["2025-264-B"]["Available Capacity"]["points"]), tz="UTC")
    examples.append({"event_id": "2025-264-A", "asset": "Ormen Lange", "month": "2025-06", "normal_reference": normal,
                     **transition, "resolved_start_utc": start.isoformat(), "resolved_end_exclusive_utc": superseded.isoformat(),
                     "calendar_month_average_gain_if_baseline_persisted_mcm_d": transition["production_change_mcm_d"] * (superseded - start).total_seconds() / 86400 / 30,
                     "assumption": "Isolated first-day transition only; not joint monthly loss. 264-B raises A to24 above known18.6 and remains unresolved. 265 states future31 yet A32 before effective date; no ceiling invented."})
    # Sub-hour test notice matches a parent until 04:00, then a different
    # absolute notice takes over. Do not extend the old baseline for the final
    # 42 minutes or treat the test as a permanent technical upgrade.
    test = records["2023-308-D"]
    test_parent = next(event for event in events if event["event_id"] == "2023-308-C")
    assert set(test_parent["technical"].values()) == {125.0}
    assert set(test_parent["available"].values()) == {70.0}
    assert set(test["Technical Capacity"]["points"].values()) == {70.0}
    assert set(test["Available Capacity"]["points"].values()) == {75.0}
    test_start = pd.Timestamp(min(test["Technical Capacity"]["points"]), tz="UTC")
    matched_end = max(test_parent["available"].keys()) + pd.Timedelta(hours=1)
    normal = normal_throughput(historical["TROLL"], "2023-09", "p90", window_months=12)
    transition = capacity_transition(normal["normal_throughput_mcm_d"], 125, 70, 75, kind="temporary_test",
                                     reference_evidence="2023-308-D Testing and ramp-up baseline70 matches concurrent 308-C A70,C125 until 25Sep04UTC; successor changes baseline")
    examples.append({"event_id": "2023-308-D", "asset": "Troll", "month": "2023-09", **transition,
                     "normal_reference": normal, "resolved_start_utc": test_start.isoformat(), "resolved_end_exclusive_utc": matched_end.isoformat(),
                     "resolved_hours": (matched_end - test_start).total_seconds() / 3600,
                     "calendar_month_average_gain_if_baseline_persisted_mcm_d": transition["production_change_mcm_d"] * (matched_end - test_start).total_seconds() / 86400 / 30,
                     "assumption": "Isolated conditional test-state comparison for matched 16h18m only. Final42min reference is inconsistent with successor 324 and stays unresolved. No post-test capacity change inferred."})
    return ledger, examples


def gross_diagnostics(descriptive, events):
    """Compare observed definitions; these are not converted physical impacts."""
    gross, diagnostics = {}, []
    for capture in read_json(OUTPUT / "group-gross-descriptive.json")["captures"]:
        for record in capture["records"]:
            field = record["fields"]["source_obj"]["discovery_field_name"]
            if field == "ÅSGARD" and "\\ÅSGARD\\" in record["sid"]:
                diagnostics.append({"asset": "Åsgard", "excluded_duplicate_sid": record["sid"], "reason": "Older incomplete duplicate; lower-case asgard identity has later observations. Never summed."})
                continue
            if record["fields"].get("unit") != "bcm" or record["fields"]["source_obj"]["aspect"] != "gas-gross":
                raise ValueError("Incompatible gross-production definition")
            gross[field] = {stamp[:7]: value * 1000 / calendar.monthrange(int(stamp[:4]), int(stamp[5:7]))[1]
                            for stamp, value in record["points"].items() if math.isfinite(value) and value >= 0}
    for asset in ("Åsgard", "Kristin", "Njord"):
        fields = SPECIAL_SCOPES[asset][1]
        marketed_group, gross_group = aggregate_fields(descriptive, fields), aggregate_fields(gross, fields)
        row = {"asset": asset, "fields": fields, "status": "Not assessed", "unit": "mcm/d",
               "reason": "Wellbore gross includes non-exported gas; marketed gas excludes rich components. Neither identifies dated host-node inlet or a verified dry-equivalent curtailment. No factor invented."}
        for label, values in (("marketed", marketed_group), ("gross", gross_group)):
            try:
                row[label + "_p90_reference"] = normal_throughput(values, "2026-09", "p90", window_months=12, minimum_valid_months=10)
            except ValueError as error:
                row[label + "_p90_reference"] = {"normal_throughput_mcm_d": None, "status": str(error)}
        row["regime"] = "Halten Øst first gas 2025 changes group; annual reference mixes ramp-up" if asset == "Åsgard" else "Njord restart late2022; satellites can alter allocation; zero satellite marketed values are not proof of zero physical feed" if asset == "Njord" else "Connected Tyrihans/Maria streams and reinjection/fuel need net-export reconciliation"
        minimum_available = min(value for event in events if event["asset"] == asset for value in event["available"].values())
        gross_reference = row["gross_p90_reference"]["normal_throughput_mcm_d"]
        row["minimum_notified_availability_mcm_d"] = minimum_available
        row["inlet_fraction_of_gross_threshold_for_binding"] = minimum_available / gross_reference if gross_reference else None
        row["threshold_meaning"] = "Diagnostic only: gross-reference times actual inlet/gross fraction must exceed A to bind. Fraction is unknown, not estimated or adopted. No dry-gas production loss follows from this threshold."
        diagnostics.append(row)
    return diagnostics


def write_table(filename, rows):
    if not rows:
        return
    keys = list(dict.fromkeys(key for row in rows for key in row))
    with (OUTPUT / filename).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=keys)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value for key, value in row.items()})


def run():
    protect()
    save("evaluation-protocol.json", PROTOCOL)
    v4, v3 = read_json(V4 / "results.json"), read_json(V3 / "results.json")
    historical, descriptive, ids, provenance, invalid = production_inputs()
    capture, events, inventory, ledger, zero = current_inventory(read_json(PILOT / "workbook.json"))
    references = reference_table(descriptive, ids)
    daily, monthly, notices, examples, network = snapshot(events, inventory, references, ledger, v4)
    historical_events, anomalies, warnings = load_events()
    troll_capture = read_json(OUTPUT / "troll-events-pre2026.json")
    troll_events, troll_warnings = triplets(troll_capture["records"], troll_capture["cutoff"])
    historical_events += troll_events
    anomalies += anomaly_audit(troll_capture)
    signed, releases = signed_evidence(historical, historical_events)
    evaluation = historical_evaluation(historical, historical_events, anomalies, v3)
    coverage = {"starting_assets": len(inventory), "active_nodes": sum(row["notice_count"] > 0 for row in inventory),
                "positive_notices": len(events), "zero_notices_excluded": zero,
                "assets_by_classification": dict(Counter(row["classification"] for row in inventory)),
                "active_nodes_by_classification": dict(Counter(row["classification"] for row in inventory if row["notice_count"])),
                "notices_by_classification": dict(Counter(row["classification"] for row in inventory for _ in row["positive_notice_ids"]))}
    result = {"version": "maintenance-states-v5", "month": MONTH, "snapshot_cutoff": capture["cutoff"],
              "stage": "Experimental research; no operational adoption", "protocol": PROTOCOL, "coverage": coverage,
              "assets": inventory, "operating_references": references, "daily_effects": daily, "monthly_effects": monthly,
              "notice_ledger": notices, "interval_examples": examples, "network": network,
              "workbook_accounting": workbook_accounting(monthly), "signed_notice_ledger": signed, "capacity_release_examples": releases,
              "gross_definition_diagnostics": gross_diagnostics(descriptive, events), "evaluation": evaluation,
              "historical_rates_pre2026": historical, "production_source_ids": ids, "production_provenance": provenance,
              "production_exclusions": invalid, "source_warnings": warnings + troll_warnings,
              "national_additive_total": None, "national_total_reason": "Overlapping upstream/network streams and unresolved rich-gas/exit scopes prevent a defensible national sum",
              "troll_regression": v4["troll_preserved"], "workbook_registration": v4["workbook_registration"],
              "scope_evidence": SCOPE_EVIDENCE, "inherited_scope_sources": v4["primary_sources"],
              "v2_central_contribution_unchanged": v4["v2_central_contribution_unchanged"]}
    save("results.json", result)
    save("scope-evidence.json", {"sources": SCOPE_EVIDENCE, "inherited_sources": v4["primary_sources"],
                                  "gross_diagnostics": result["gross_definition_diagnostics"]})
    for name, rows in (("asset-coverage", inventory), ("operating-references", references), ("daily-effects", daily),
                       ("monthly-effects", monthly), ("notice-ledger", notices), ("signed-notices", signed),
                       ("historical-comparisons", evaluation["comparisons"]), ("historical-metrics", evaluation["metrics"]),
                       ("historical-eligibility", evaluation["eligibility"]), ("historical-exclusions", evaluation["base_exclusions"]),
                       ("historical-influence", evaluation["leave_one_pair_out"]), ("historical-monthly-effects", evaluation["monthly_effects"]),
                       ("historical-subgroups", evaluation["subgroup_metrics"]),
                       ("production-exclusions", invalid), ("network-monthly", network["monthly"]), ("network-daily", network["daily"]),
                       ("workbook-accounting", result["workbook_accounting"]["monthly"])):
        write_table(name + ".csv", rows)
    print(json.dumps({"coverage": coverage, "metrics": [row for row in evaluation["metrics"] if row["method"] in ("persistence", "fixed80", "p90_12m")]}, indent=2))


if __name__ == "__main__":
    run()
