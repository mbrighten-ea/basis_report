"""On-demand research shadow. Orchestrates existing loss/interval calculations.

Run ``python -m norway.analysis.maintenance_shadow --help``. Nothing imports this
runner from the live dashboard, and nothing writes to its operational cache.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import math
from pathlib import Path
import statistics

import pandas as pd

from norway.analysis.maintenance_shadow_inputs import (
    ROOT, V5, file_hash, read_json, utc_timestamp, pinned_snapshot, refresh_snapshot,
    validate_snapshot, protection_receipt, save_json,
    production_source_rows, production_refresh_summary,
)
from norway.analysis.maintenance_throughput import normal_throughput, field_month_effects
from norway.analysis.maintenance_throughput_research import aggregate_fields, load_monthly_rates
from norway.analysis.maintenance_impact_reconciliation import frames, physical, calendar_days
from norway.analysis.maintenance_states_research import SCOPES, scope_for
from norway.analysis.maintenance_coverage_scopes import asset_name
from norway.analysis.maintenance_coverage_research import enrich_daily
from norway.site_impacts import triplets, utc


def period_change(daily_losses, as_of):
    """Signed change from completed calendar days to the rest of the month.

    This is not an assertion about actual production-data MTD coverage. At a
    month boundary the comparison is undefined, rather than silently zero.
    """
    local_date = pd.Timestamp(utc_timestamp(as_of)).tz_convert("Europe/Oslo").date().isoformat()
    elapsed = [loss for day, loss in daily_losses.items() if day < local_date]
    remaining = [loss for day, loss in daily_losses.items() if day >= local_date]
    valid = all(value is not None for value in daily_losses.values())
    before = -statistics.mean(elapsed) if elapsed and valid else None
    after = -statistics.mean(remaining) if remaining and valid else None
    return {"elapsed_days": len(elapsed), "remaining_days": len(remaining),
            "elapsed_basis": "Completed Oslo calendar dates before as-of; not actual-production MTD coverage",
            "K_elapsed_mcm_d": before, "K_remaining_mcm_d": after,
            "delta_known_mcm_d": len(remaining) / len(daily_losses) * (after - before) if before is not None and after is not None else None,
            "delta_reason": None if before is not None and after is not None else "Unknown loss or both elapsed and remaining periods not available"}


def source_freshness(retrieved_at, as_of):
    age_hours = (utc_timestamp(as_of) - utc_timestamp(retrieved_at)).total_seconds() / 3600
    return {"retrieved_at": retrieved_at, "retrieval_age_hours_at_asof": age_hours,
            "retrieved_after_analysis_asof": age_hours < 0}


def operating_references(snapshot):
    """Validate marketed observations; apply Oseberg's authorised exception only."""
    observations, ids, source_metadata, exclusions = {}, {}, {}, []
    asof = utc_timestamp(snapshot["as_of"])
    for capture in snapshot["production"]:
        for record in capture["records"]:
            field = record["fields"]["source_obj"]["discovery_field_name"]
            try:
                load_monthly_rates([record])  # Established unit/frequency/product checks.
            except ValueError as error:
                exclusions.append({"field": field, "sid": record["sid"], "reason": str(error)})
                continue
            ids[field] = record["sid"]
            source_metadata[field] = {**source_freshness(capture["retrieved_at"], snapshot["as_of"]),
                                      "publication_vintage": capture.get("publication_vintage"),
                                      "source_asof_query": capture.get("source_asof_query"),
                                      "fallback": capture["fallback"], "refresh_status": capture["refresh_status"]}
            values = observations.setdefault(field, {})
            for stamp, value in record["points"].items():
                month = stamp[:7]
                if month >= snapshot["month"] or pd.Period(month).end_time.date() >= asof.date():
                    continue
                if not math.isfinite(value) or value < 0:
                    exclusions.append({"field": field, "month": month, "source_value_bcm": value, "sid": record["sid"],
                                       "reason": "Invalid operating observation excluded without imputation"})
                    continue
                values[month] = value * 1000 / len(calendar_days(month))
    references = {}
    groups = {asset: row["fields"] for asset, row in SCOPES.items()}
    groups["Aasta Hansteen feed"] = ["AASTA HANSTEEN"]
    for asset, fields in groups.items():
        combined = aggregate_fields(observations, fields)
        latest = max(combined, default=None)
        reference = {"asset": asset, "source_ids": [ids.get(field) for field in fields],
                     "production_sources": [source_metadata.get(field) for field in fields],
                     "last_observation_month": latest, "publication_vintage_verified": False,
                     "normal_throughput_mcm_d": None, "strict_normal_throughput_mcm_d": None,
                     "method": "p90_12m", "reason": None}
        if latest is None:
            reference["reason"] = "No comparable complete group observations"
            references[asset] = reference
            continue
        origin = str(pd.Period(latest, freq="M") + 1)
        last_complete = min(pd.Period(snapshot["month"], freq="M"), pd.Period(asof.strftime("%Y-%m"), freq="M")) - 1
        missing_tail = max(0, last_complete.ordinal - pd.Period(latest).ordinal)
        reference.update({"origin_month": origin, "reference_month_end_age_days": (asof.date() - pd.Period(latest).end_time.date()).days,
                          "missing_completed_tail_months": missing_tail,
                          "freshness_warning": f"Missing {missing_tail} completed observation months; capability may reflect an older operating regime" if missing_tail else None,
                          "observation_role": "Demonstrated capability, not unconstrained monthly production forecast"})
        try:
            strict = normal_throughput(combined, origin, "p90", window_months=12)
            reference.update(strict)
            reference["method"] = "p90_12m"
            reference["strict_normal_throughput_mcm_d"] = strict["normal_throughput_mcm_d"]
        except ValueError as error:
            reference["strict_reason"] = str(error)
            if asset == "Oseberg":
                try:
                    incomplete = normal_throughput(combined, origin, "p90", window_months=12, minimum_valid_months=10)
                    reference.update(incomplete)
                    reference["method"] = "p90_12m_min10_oseberg_only"
                    reference["reason"] = "Research-shadow-only Oseberg exception; strict complete window unavailable"
                except ValueError as incomplete_error:
                    reference["reason"] = str(incomplete_error)
            else:
                reference["reason"] = str(error)
        diagnostics = {}
        for label, method, window in (("maximum_12m", "rolling_max", 12), ("p90_6m", "p90", 6), ("maximum_6m", "rolling_max", 6)):
            try:
                diagnostics[label] = normal_throughput(combined, origin, method, window_months=window)
            except ValueError as error:
                diagnostics[label] = {"normal_throughput_mcm_d": None, "reason": str(error)}
        reference["regime_diagnostics"] = diagnostics
        references[asset] = reference
    return references, exclusions


def capacity_events(snapshot):
    """Use existing ingestion; retain rejected/signed records as node blockers.

    Matching a signed release uses v5's exact contemporaneous parent-baseline
    rule. It never infers a technical ceiling or reverses negative U into loss.
    """
    capture = snapshot["events"]
    cutoff = utc_timestamp(snapshot["as_of"]).replace(tzinfo=None).isoformat()
    valid, warnings = triplets(capture["records"], cutoff)
    latest, ledger = {}, []
    grouped = defaultdict(dict)
    for record in capture["records"]:
        meta = record["fields"].get("source_obj", {})
        key = (meta.get("event_id"), meta.get("affected_asset_or_unit"), meta.get("revision"), meta.get("publication_date_time"))
        grouped[key][meta.get("capacity_type")] = record
    for key in grouped:
        identifier, raw_asset, revision, publication = key
        if not identifier or not publication:
            continue
        if utc_timestamp(publication) > utc_timestamp(snapshot["as_of"]):
            continue
        identity = (identifier, raw_asset)
        if identity not in latest or int(revision) > int(latest[identity][2]):
            latest[identity] = key
    valid_by_id = {(event["event_id"], event["asset"]): event for event in valid}
    start = pd.Timestamp(snapshot["month"] + "-01", tz="Europe/Oslo").tz_convert("UTC")
    end = start.tz_convert("Europe/Oslo") + pd.DateOffset(months=1)
    unresolved = defaultdict(list)
    releases = []
    selected_events = []
    for identity, key in latest.items():
        kinds = grouped[key]
        representative = next(iter(kinds.values()))
        meta = representative["fields"]["source_obj"]
        if meta.get("event_status") == "Dismissed":
            continue
        stamps = [utc(stamp) for record in kinds.values() for stamp in record["points"]]
        if stamps and (max(stamps) + pd.Timedelta(hours=1) <= start or min(stamps) >= end):
            continue
        asset = asset_name(identity[1])
        row = {"event_id": identity[0], "asset": asset, "revision": int(key[2]), "published_at": key[3],
               "as_of": snapshot["as_of"], "source_ids": [record["sid"] for record in kinds.values()],
               "source_retrieved_at": capture["retrieved_at"], "unit": "mcm/d", "source_metadata": meta,
               "start_utc": min(stamps).isoformat() if stamps else None,
               "end_exclusive_utc": (max(stamps) + pd.Timedelta(hours=1)).isoformat() if stamps else None,
               "standalone_physical_loss_mcm_d": None, "joint_asset_attribution_mcm_d": None,
               "joint_network_contribution_mcm_d": None, "physical_reason": None,
               "raw_ranges": {kind: [min(record["points"].values()), max(record["points"].values())] if record["points"] else None
                              for kind, record in kinds.items()}}
        if not stamps:
            row.update({"capacity_status": "Missing capacity observations; month timing unverified", "positive_restriction": False})
            unresolved[asset].append(identity[0])
            ledger.append(row)
            continue
        admitted = valid_by_id.get(identity)
        if admitted is not None and admitted["revision"] == int(key[2]):
            event = deepcopy(admitted)
            event["asset"] = asset
            event["sids"] = row["source_ids"]
            row["capacity_status"] = "Absolute restriction" if any(value > 0 for value in event["unavailable"].values()) else "Zero unavailable capacity"
            row["positive_restriction"] = any(value > 0 for value in event["unavailable"].values())
            # Preserve the independently notified ceiling if a subsequent release
            # removes every positive unavailable hour from this absolute state.
            event["absolute_reference_ceiling"] = max(event["technical"].values()) if row["positive_restriction"] else None
            selected_events.append(event)
        else:
            row["positive_restriction"] = False
            required = {"Technical Capacity", "Available Capacity", "Unavailable Capacity"}
            if set(kinds) == required:
                c, a, u = [kinds[kind]["points"] for kind in ("Technical Capacity", "Available Capacity", "Unavailable Capacity")]
                units_ok = all(record["fields"].get("unit") in ("mcm/d", "mcm_d") and record["fields"].get("timezone") == "Europe/Oslo" for record in kinds.values())
                signed_ok = set(c) == set(a) == set(u) and all(math.isfinite(c[t]) and math.isfinite(a[t]) and math.isfinite(u[t]) and
                                                                           u[t] < 0 and math.isclose(c[t] - a[t], u[t], abs_tol=1e-6) for t in c)
                if signed_ok and units_ok:
                    row["capacity_status"] = "Signed relative increase/test: reference must be reconciled"
                    releases.append((row, c, a))
                else:
                    row["capacity_status"] = "Unresolved capacity identity, units or alignment"
                    unresolved[asset].append(identity[0])
            else:
                row["capacity_status"] = "Incomplete capacity triplet"
                unresolved[asset].append(identity[0])
        ledger.append(row)
    normalised = deepcopy(selected_events)
    for row, baseline, increased in releases:
        times = {utc(stamp): value for stamp, value in baseline.items()}
        increased_points = {utc(stamp): value for stamp, value in increased.items()}
        parents = [event for event in normalised if event["asset"] == row["asset"] and
                   all(time in event["available"] and math.isclose(event["available"][time], value, abs_tol=1e-6) and
                       event["technical"][time] >= increased_points[time] for time, value in times.items())]
        if len(parents) != 1:
            row["physical_reason"] = "No unique contemporaneous parent matching every signed baseline hour and an independent ceiling; no absolute state invented"
            unresolved[row["asset"]].append(row["event_id"])
            continue
        parent = parents[0]
        for stamp, available in increased.items():
            time = utc(stamp)
            parent["available"][time] = available
            parent["unavailable"][time] = parent["technical"][time] - available
        row.update({"capacity_status": "Resolved signed release/test overlay", "reference_event_id": parent["event_id"],
                    "physical_reason": "Parent availability replaced only for matched source hours; not an extra outage or permanent capacity upgrade"})
    return normalised, ledger, dict(unresolved), warnings


def workbook_comparison(snapshot, node, physical_loss):
    book = snapshot["workbook"]
    comparison = {"workbook_embedded_deduction_mcm_d": None, "workbook_minus_physical_mcm_d": None,
                  "workbook_reason": None, "workbook_registration": book["registration"]["id"],
                  "workbook_registered_at": book["registration"]["registered_at"], "workbook_status": book["refresh_status"]}
    if snapshot["month"] != book["month"]:
        comparison["workbook_reason"] = "Captured workbook deductions belong to a different forecast month"
        return comparison
    if node not in ("Dvalin", "Visund", "Ormen Lange"):
        comparison["workbook_reason"] = "Not like-for-like: grouped node, Troll regression, plant/route scope or no established direct deduction mapping"
        return comparison
    path = next(row for row in book["deduction_paths"]["mapping"] if row["field"] == node.upper())
    comparison.update({"workbook_embedded_deduction_mcm_d": path["effective_deduction_mcm_d"],
                       "workbook_source_cell": path["source_cell"], "workbook_net_cell": path["net_cell"],
                       "workbook_deduction_cell": path["deduction_cell"],
                       "workbook_minus_physical_mcm_d": path["effective_deduction_mcm_d"] - physical_loss if physical_loss is not None else None,
                       "workbook_reason": "Deduction-only accounting comparison; not an extra Excel deduction or revised forecast"})
    return comparison


def calculate_snapshot(snapshot):
    """One serialisable calculation result; no retrieval, rendering or scoring."""
    validate_snapshot(snapshot)
    month = snapshot["month"]
    days = calendar_days(month)
    references, production_exclusions = operating_references(snapshot)
    events, ledger, unresolved, warnings = capacity_events(snapshot)
    pinned_assets = snapshot["node_mappings"]
    capacity_coverage = snapshot["events"].get("forecast_month") == month
    nodes, daily, examples = [], [], []
    effects = {}
    for mapping in pinned_assets:
        asset = mapping["asset"]
        own = [event for event in events if capacity_coverage and event["asset"] == asset and event.get("absolute_reference_ceiling") is not None]
        affected = [notice for notice in ledger if notice["asset"] == asset and notice["capacity_status"] != "Zero unavailable capacity"]
        reference = references.get(asset, {})
        node = {"asset": asset, "scope_classification": mapping["classification"], "scope_reason": mapping["reason"],
                "connected_fields": mapping["connected_fields"], "dependencies": mapping["dependencies"],
                "active": bool(affected), "positive_notice_count": sum(row["positive_restriction"] for row in affected),
                "notice_ids": [row["event_id"] for row in affected], "reference": reference,
                "normal_throughput_mcm_d": reference.get("normal_throughput_mcm_d"),
                "technical_capacity_mcm_d": None, "physical_loss_mcm_d": None, "fixed80_loss_mcm_d": None,
                "merged_unavailable_capacity_mcm_d": None, "assessment_reason": None,
                "assessment_status": "Inactive: no month-affecting notice", "unit": "mcm/d", "calendar_days": len(days)}
        explicit_ceiling = {asset: max(event["absolute_reference_ceiling"] for event in own)} if own else {}
        intervals, ceilings = frames(own, month, explicit_ceiling) if own else ([], {})
        ceiling = ceilings.get(asset)
        node["technical_capacity_mcm_d"] = ceiling
        effect = None
        if asset in unresolved:
            node["assessment_status"] = "Not assessed"
            node["assessment_reason"] = "Unresolved capacity records affect this node: " + ", ".join(unresolved[asset])
        elif affected and ceiling is None:
            node["assessment_status"] = "Not assessed"
            node["assessment_reason"] = "No usable positive-notice absolute ceiling for this month"
        elif own:
            node["merged_unavailable_capacity_mcm_d"] = math.fsum((ceiling - frame["available"][asset]) * frame["weight"] / len(days) for frame in intervals)
            node["fixed80_loss_mcm_d"] = .8 * node["merged_unavailable_capacity_mcm_d"]
            if asset in SCOPES and reference.get("normal_throughput_mcm_d") is not None:
                effect = field_month_effects(intervals, month, asset, ceiling, reference["normal_throughput_mcm_d"], scope_for(asset))
                effects[asset] = effect
                node.update({"physical_loss_mcm_d": effect["monthly_loss_mcm_d"], "assessment_status": mapping["classification"],
                             "binding_day_equivalents": effect["binding_day_equivalents"], "non_binding_day_equivalents": effect["non_binding_day_equivalents"],
                             "normal_exceeds_notified_ceiling": reference["normal_throughput_mcm_d"] > ceiling})
                examples.extend({"kind": kind, **example} for kind, example in effect["examples"].items())
            elif asset != "Nyhamna":
                node["assessment_status"] = "Not assessed"
                node["assessment_reason"] = reference.get("reason") or mapping["reason"]
        if not affected:
            node["fixed80_loss_mcm_d"] = 0.0
            node["assessment_reason"] = "No positive or unresolved notice in captured month; a node production/capacity counterfactual is not inferred"
        if not capacity_coverage:
            node.update({"active": None, "assessment_status": "Not assessed", "fixed80_loss_mcm_d": None,
                         "assessment_reason": "Retained maintenance snapshot does not cover the requested month; activity and loss unknown"})
        if effect is not None:
            own_daily = enrich_daily(effect, reference["method"], reference["source_ids"], node["scope_classification"], intervals)
        else:
            own_daily = []
            for day in days:
                day_frames = [frame for frame in intervals if frame["day"] == day]
                available = math.fsum(frame["available"][asset] * frame["weight"] for frame in day_frames) if ceiling is not None else None
                unavailable = math.fsum((ceiling - frame["available"][asset]) * frame["weight"] for frame in day_frames) if ceiling is not None and asset not in unresolved else None
                own_daily.append({"date": day, "asset": asset, "normal_throughput_mcm_d": node["normal_throughput_mcm_d"],
                                  "technical_capacity_mcm_d": ceiling, "available_capacity_mcm_d": available,
                                  "unavailable_capacity_mcm_d": unavailable, "physical_loss_mcm_d": None,
                                  "binding_fraction": None, "restricted_fraction": None, "unit": "mcm/d"})
        for day in own_daily:
            value = day.get("unavailable_capacity_mcm_d")
            day.update({"fixed80_loss_mcm_d": (.8 * value if value is not None else 0.0 if not affected else None) if capacity_coverage else None,
                        "assessment_status": node["assessment_status"], "reason": node["assessment_reason"]})
        node.update(period_change({day["date"]: day["physical_loss_mcm_d"] for day in own_daily}, snapshot["as_of"]))
        node.update(workbook_comparison(snapshot, asset, node["physical_loss_mcm_d"]))
        daily.extend(own_daily)
        nodes.append(node)
    network = network_effects(snapshot, events, nodes, daily, references, unresolved, examples)
    for notice in ledger:
        node = next((row for row in nodes if row["asset"] == notice["asset"]), None)
        notice["capacity_scope"] = "Route/exit capacity" if notice["source_metadata"].get("table") == "EVENTS - Exit terminals" else "Field or processing node"
        if node is None:
            notice["physical_reason"] = ("Route/exit-capacity item requiring separate upstream and alternative-route attribution; not an inferred production outage"
                                         if notice["capacity_scope"] == "Route/exit capacity" else
                                         "Unmapped node outside the accepted 22-node inventory; no scope promoted")
            continue
        notice.update({"scope_classification": node["scope_classification"], "workbook_source_cell": node.get("workbook_source_cell"),
                       "workbook_event_identity_proven": False, "calendar_days": len(days)})
        effect = effects.get(notice["asset"])
        if effect is not None and notice["positive_restriction"]:
            event = next(event for event in events if event["event_id"] == notice["event_id"] and event["asset"] == notice["asset"])
            isolated_frames, _ = frames([event], month, {notice["asset"]: node["technical_capacity_mcm_d"]})
            isolated = field_month_effects(isolated_frames, month, notice["asset"], node["technical_capacity_mcm_d"], node["normal_throughput_mcm_d"], scope_for(notice["asset"]))
            notice["standalone_physical_loss_mcm_d"] = isolated["monthly_loss_mcm_d"]
            notice["joint_asset_attribution_mcm_d"] = effect["notice_allocation_monthly_mcm_d"].get(notice["event_id"], 0.0)
        if network["status"] == "Conditional physical estimate" and notice["asset"] in ("Nyhamna", "Ormen Lange", "Dvalin"):
            notice["joint_network_contribution_mcm_d"] = network["notice_allocation_monthly_mcm_d"].get(notice["event_id"], 0.0)
            if notice["asset"] == "Nyhamna" and notice["positive_restriction"]:
                event = next(event for event in events if event["event_id"] == notice["event_id"] and event["asset"] == "Nyhamna")
                isolated_frames, _ = frames([event], month, {"Nyhamna": node["technical_capacity_mcm_d"]})
                isolated = field_month_effects(isolated_frames, month, "Nyhamna", node["technical_capacity_mcm_d"], node["normal_throughput_mcm_d"],
                                              {"compatible": True, "status": node["scope_classification"], "explanation": node["scope_reason"],
                                               "production_unit": "mcm/d", "capacity_unit": "mcm/d"})
                notice["standalone_physical_loss_mcm_d"] = isolated["monthly_loss_mcm_d"]
        if node["physical_loss_mcm_d"] is None and notice["physical_reason"] is None:
            notice["physical_reason"] = node["assessment_reason"]
    coverage = {"mapped_nodes": len(nodes), "maintenance_month_coverage_verified": capacity_coverage,
                "active_nodes": sum(row["active"] is True for row in nodes),
                "assessed_active_nodes": sum(row["active"] is True and row["physical_loss_mcm_d"] is not None for row in nodes),
                "positive_notices": sum(row["positive_restriction"] for row in ledger),
                "covered_positive_notices": sum(row["positive_restriction"] and row.get("scope_classification") != "Not assessed" and
                                                next((node["physical_loss_mcm_d"] for node in nodes if node["asset"] == row["asset"]), None) is not None for row in ledger),
                "unmapped_notice_ids": [row["event_id"] for row in ledger if row["asset"] not in {node["asset"] for node in nodes} and row["capacity_scope"] != "Route/exit capacity"],
                "separate_route_exit_notice_ids": [row["event_id"] for row in ledger if row["asset"] not in {node["asset"] for node in nodes} and row["capacity_scope"] == "Route/exit capacity"],
                "active_by_assessment": dict(Counter(row["assessment_status"] for row in nodes if row["active"]))}
    source_rows = production_source_rows(snapshot)
    return {"version": "maintenance-shadow-v6", "month": month, "as_of": snapshot["as_of"], "mode": snapshot["mode"],
            "production_source_outcomes": source_rows, "production_refresh_summary": production_refresh_summary(source_rows),
            "unit": "mcm/d", "purpose": "Read-only research shadow, not operational forecast", "coverage": coverage,
            "nodes": nodes, "daily_effects": daily, "notice_ledger": ledger, "operating_references": references,
            "network": network, "interval_examples": examples, "production_exclusions": production_exclusions,
            "capacity_adapter_warnings": warnings, "unresolved_capacity_notice_ids": unresolved,
            "maintenance_source": {**source_freshness(snapshot["events"]["retrieved_at"], snapshot["as_of"]),
                                   "latest_notice_publication": max((row["published_at"] for row in ledger), key=utc_timestamp, default=None),
                                   "source_asof_query": snapshot["events"].get("source_asof_query", snapshot["events"].get("cutoff")),
                                   "refresh_status": snapshot["events"]["refresh_status"], "fallback": snapshot["events"]["fallback"]},
            "workbook_source": {key: value for key, value in snapshot["workbook"].items() if key not in ("deduction_paths", "maintenance_profiles")},
            "national_additive_loss_mcm_d": None, "national_reason": "Overlapping node/network scopes and unresolved rich-gas/exit restrictions prevent a national additive estimate",
            "assumptions": ["Strict 12-month P90 demonstrated capability, not unconstrained production forecast",
                            "Only Oseberg may use the minimum10/12 valid-month shadow exception; invalid observations never imputed",
                            "Scope classifications retained from v5; no conditional mapping promoted",
                            "Within-node lowest absolute availability; upstream losses removed before incremental Nyhamna restriction",
                            "Fixed80 is an independent capacity benchmark, not replacement physical loss or extra Excel deduction",
                            "Only completed calendar dates define elapsed period; actual production MTD coverage is not asserted",
                            "No historical fitting/scoring; current observations descriptive; production publication vintages unverified"]}


def network_effects(snapshot, events, nodes, daily, references, unresolved, examples):
    """Existing Nyhamna connected-subset calculation; no national allocation."""
    network = {"status": "Not assessed", "reason": None, "scope": "Ormen Lange/Dvalin/Aasta Hansteen conditional subset only",
               "daily": [], "standalone_plant_loss_mcm_d": None, "incremental_plant_loss_mcm_d": None,
               "joint_subset_loss_mcm_d": None, "notice_allocation_monthly_mcm_d": {}}
    plant = next(row for row in nodes if row["asset"] == "Nyhamna")
    if not plant["active"]:
        network["reason"] = "No month-affecting plant notice; no plant-capacity state inferred"
        return network
    feeds = {"Ormen Lange": "Ormen Lange", "Dvalin": "Dvalin", "Aasta Hansteen": "Aasta Hansteen feed"}
    if any(asset in unresolved for asset in (*feeds, "Nyhamna")) or any(references[label]["normal_throughput_mcm_d"] is None for label in feeds.values()):
        network["reason"] = "Unresolved upstream/plant capacity or missing feed operating reference"
    elif any(event["asset"] == "Aasta Hansteen" and any(value > 0 for value in event["unavailable"].values()) for event in events):
        network["reason"] = "New Aasta field restriction lacks an approved node-capacity scope mapping; not silently promoted"
    else:
        connected = [event for event in events if event["asset"] in ("Ormen Lange", "Dvalin", "Nyhamna")]
        ceilings = {}
        for event in connected:
            if event.get("absolute_reference_ceiling") is not None:
                ceilings[event["asset"]] = max(ceilings.get(event["asset"], 0), event["absolute_reference_ceiling"])
        intervals, ceilings = frames(connected, snapshot["month"], ceilings)
        raw_q = {asset: references[label]["normal_throughput_mcm_d"] for asset, label in feeds.items()}
        effective_q = {asset: min(value, ceilings[asset]) if asset in ceilings else value for asset, value in raw_q.items()}
        try:
            outcome = physical(intervals, ceilings, effective_q, month=snapshot["month"], attribution=True)
            effect = field_month_effects(intervals, snapshot["month"], "Nyhamna", ceilings["Nyhamna"], sum(effective_q.values()),
                                         {"compatible": True, "status": "Conditional physical estimate", "explanation": plant["scope_reason"],
                                          "production_unit": "mcm/d", "capacity_unit": "mcm/d"})
            plant.update({"physical_loss_mcm_d": effect["monthly_loss_mcm_d"], "normal_throughput_mcm_d": sum(effective_q.values()),
                          "assessment_status": "Conditional physical estimate", "assessment_reason": "Standalone plant envelope; use only incremental plant effect with upstream losses",
                          "binding_day_equivalents": effect["binding_day_equivalents"], "non_binding_day_equivalents": effect["non_binding_day_equivalents"]})
            plant["reference"] = {"method": "p90_12m_conditional_feed_subset", "feed_references": {asset: references[label] for asset, label in feeds.items()},
                                  "last_observation_month": min(references[label]["last_observation_month"] for label in feeds.values()),
                                  "reference_month_end_age_days": max(references[label]["reference_month_end_age_days"] for label in feeds.values()),
                                  "reason": "Sum of bounded feed references on inherited common-volume-basis assumption; not a measured plant-flow reference"}
            plant_daily = enrich_daily(effect, "p90_12m_conditional_feed_subset", [sid for label in feeds.values() for sid in references[label]["source_ids"]],
                                      "Conditional physical estimate", intervals)
            daily[:] = [row for row in daily if row["asset"] != "Nyhamna"]
            for day in plant_daily:
                day.update({"fixed80_loss_mcm_d": .8 * day["unavailable_capacity_mcm_d"], "assessment_status": plant["assessment_status"], "reason": plant["assessment_reason"]})
            daily.extend(plant_daily)
            plant.update(period_change({row["date"]: row["physical_loss_mcm_d"] for row in plant_daily}, snapshot["as_of"]))
            examples.extend({"kind": kind, **example} for kind, example in effect["examples"].items())
            network.update({"status": "Conditional physical estimate", "raw_feed_references_mcm_d": raw_q, "bounded_feed_references_mcm_d": effective_q,
                            "standalone_plant_loss_mcm_d": effect["monthly_loss_mcm_d"],
                            "incremental_plant_loss_mcm_d": statistics.mean(outcome["losses"]["Nyhamna extra"].values()),
                            "joint_subset_loss_mcm_d": outcome["monthly_loss"],
                            "notice_allocation_monthly_mcm_d": outcome["notice_network_allocation"],
                            "daily": [{"date": day, "joint_subset_loss_mcm_d": loss,
                                       "incremental_plant_loss_mcm_d": outcome["losses"]["Nyhamna extra"][day]} for day, loss in outcome["total_daily"].items()],
                            "diagnostics": outcome["diagnostics"],
                            **period_change(outcome["total_daily"], snapshot["as_of"])})
        except ValueError as error:
            network["reason"] = str(error)
    if network["status"] == "Not assessed":
        plant["assessment_status"] = "Not assessed"
        plant["assessment_reason"] = network["reason"]
    return network


def write_outputs(folder, result):
    """All exports/report inputs share the same calculation object."""
    import csv
    import json
    save_json(folder / "results.json", result)
    for name, rows in (("node-summary", result["nodes"]), ("daily-effects", result["daily_effects"]),
                       ("production-source-outcomes", result["production_source_outcomes"]),
                       ("notice-ledger", result["notice_ledger"]), ("operating-references", list(result["operating_references"].values())),
                       ("production-exclusions", result["production_exclusions"]), ("network-daily", result["network"]["daily"])):
        keys = list(dict.fromkeys(key for row in rows for key in row))
        with (folder / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=keys)
            writer.writeheader()
            for row in rows:
                writer.writerow({key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value for key, value in row.items()})
    save_json(folder / "coverage.json", result["coverage"])
    save_json(folder / "assumptions.json", result["assumptions"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("replay", "fresh"), required=True)
    parser.add_argument("--snapshot", type=Path, help="Replay this saved raw-snapshot.json; in fresh mode use it as the dated fallback")
    parser.add_argument("--as-of", help="Timezone-aware timestamp; required for fresh, inherited from snapshot for replay")
    parser.add_argument("--month", help="YYYY-MM forecast month; required for fresh, inherited for replay")
    parser.add_argument("--output", type=Path, required=True, help="New flat versioned directory under outputs/norway_review")
    args = parser.parse_args()
    folder = args.output.resolve()
    if folder.parent != (ROOT / "outputs/norway_review").resolve() or not folder.name.startswith("maintenance-shadow_"):
        parser.error("Output must be a new maintenance-shadow_* directory directly under outputs/norway_review")
    if folder.exists():
        parser.error("Output already exists; preserve runs and choose a new versioned directory")
    snapshot = read_json(args.snapshot) if args.snapshot else pinned_snapshot()
    if args.mode == "fresh" and (not args.as_of or not args.month):
        parser.error("Fresh mode requires --as-of with timezone and --month YYYY-MM")
    if args.mode == "replay" and ((args.as_of and utc_timestamp(args.as_of) != utc_timestamp(snapshot["as_of"])) or
                                 (args.month and args.month != snapshot["month"])):
        parser.error("Replay dates must match captured snapshot; do not relabel source vintages")
    folder.mkdir()
    save_json(folder / "safety-before.json", protection_receipt())
    if args.mode == "fresh":
        snapshot = refresh_snapshot(args.as_of, args.month, fallback=snapshot)
    validate_snapshot(snapshot)
    save_json(folder / "raw-snapshot.json", snapshot)
    result = calculate_snapshot(snapshot)
    result["reproduction"] = {"raw_snapshot_sha256": file_hash(folder / "raw-snapshot.json"),
                              "command_mode": args.mode, "network_used": args.mode == "fresh"}
    write_outputs(folder, result)
    from norway.analysis.maintenance_shadow_report import render
    render(folder)
    from norway.analysis.verify_maintenance_shadow import verify_run
    verify_run(folder)
    import json
    print(json.dumps({"output": str(folder), "execution_mode": args.mode,
                      "external_retrieval_attempted_this_execution": args.mode == "fresh",
                      "captured_production_source_outcomes": result["production_refresh_summary"]}, indent=2))


if __name__ == "__main__":
    main()
