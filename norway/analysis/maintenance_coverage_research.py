"""V4 coverage and operating-window experiment on pinned, read-only evidence."""
from __future__ import annotations

import calendar
from collections import Counter, defaultdict
import csv
import json
import math
import statistics

from norway.analysis.maintenance_coverage_inputs import OUTPUT, PILOT, V2, V3, protect, read_json, save
from norway.analysis.maintenance_coverage_scopes import (
    PHYSICAL, CONDITIONAL, UNASSESSED, FIELD_SCOPES, SPECIAL_SCOPES, NEW_SOURCES, asset_name, physical_scope,
)
from norway.analysis.maintenance_throughput import normal_throughput, seasonal_reference, field_month_effects, error_statistics
from norway.analysis.maintenance_throughput_research import aggregate_fields, load_monthly_rates
from norway.analysis.maintenance_impact_reconciliation import frames, physical, calendar_days
from norway.site_impacts import triplets

MONTH = "2026-11"
CANDIDATES = {"max_6m": ("rolling_max", 6), "p90_6m": ("p90", 6), "max_12m": ("rolling_max", 12), "p90_12m": ("p90", 12)}
METHODS = ("persistence", "fixed80", *CANDIDATES)
PROTOCOL = {
    "purpose": "Physical correctness, coverage and stability; errors are secondary diagnostics",
    "candidates": CANDIDATES,
    "default_proposal": "Twelve-month P90 as a demonstrated operating-capability reference, not an unconditional monthly forecast. Require explicit current-regime review; maximum is a sensitivity and six-month references expose regime changes.",
    "historical_sample": "Start from the exact v3 eligible Visund/Oseberg pairs; retain all v3 gates. Common four-candidate cohort additionally requires all four complete windows and all Q<=the unchanged pair C. No target-based exclusions.",
    "seasonal": "Diagnostic median of the same month in up to three preceding calendar years, at least two observations; not scored or fitted",
    "snapshot": "Pinned November notices/workbook; latest common captured observation month for each group. Descriptive 2026 reference values never enter historical scoring or selection by error.",
    "scope": "One classification per union of nonblank workbook maintenance-column assets and positive notice nodes. Aliased mapped production fields retained in each row, not counted as independent maintenance nodes.",
    "holdout": "2026 excluded from historical scoring and fitting; separately labelled descriptive snapshot references permitted by task",
    "network": "Existing v2 physical() and frames() only; Nyhamna subset uses surviving feed after field losses. No national sum. Reuse inherited v2 basis/omitted-feed sensitivities, not claimed conversions.",
    "source_timing": "Revised-history comparison. Origin-known publication availability is not reconstructed. As-of end-2025 production request returned no series; revised historical request is explicit.",
}


def write_table(name, rows):
    if not rows:
        return
    keys = list(dict.fromkeys(key for row in rows for key in row))
    with (OUTPUT / name).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=keys)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value for key, value in row.items()})


def production_inputs(previous):
    """Keep scored and descriptive observations in separate dictionaries."""
    earlier = read_json(OUTPUT / "earlier-production-pre2026-revised.json")
    historical, provenance, exclusions = load_monthly_rates(earlier["records"])
    # Existing v3 observation vintages have precedence in all overlapping months.
    for field, observations in previous["monthly_field_rates_pre2026"].items():
        historical.setdefault(field, {}).update(observations)
    descriptive = {field: dict(observations) for field, observations in historical.items()}
    pilot_records = read_json(PILOT / "monthly-field-actuals.json")["records"]
    satellites = read_json(OUTPUT / "satellite-production-descriptive.json")["records"]
    source_ids = {row["field"]: row["sid"] for row in previous["production_provenance"]}
    for record in earlier["records"] + pilot_records + satellites:
        field = record["fields"]["source_obj"]["discovery_field_name"]
        source_ids[field] = record["sid"]
    for record in pilot_records + satellites:
        # The existing loader validates the shared metadata. Its pre-2026
        # conversion is reused, while the allowed descriptive tail is separate.
        pre2026, _, rejected = load_monthly_rates([record])
        exclusions.extend(rejected)
        for source_field, observations in pre2026.items():
            descriptive.setdefault(source_field, {}).update(observations)
        field = record["fields"]["source_obj"]["discovery_field_name"]
        for stamp, value in record["points"].items():
            if not "2026-01" <= stamp[:7] <= "2026-08":
                continue
            if not math.isfinite(value) or value < 0:
                exclusions.append({"field": field, "month": stamp[:7], "source_value_bcm": value,
                                   "sid": record["sid"], "context": "Descriptive only; never scored",
                                   "reason": "Invalid operating observation retained raw; required windows remain missing, not repaired"})
                continue
            month = stamp[:7]
            descriptive[field][month] = value * 1000 / calendar.monthrange(int(month[:4]), int(month[5:]))[1]
    assert all(month < "2026" for observations in historical.values() for month in observations)
    return historical, descriptive, source_ids, provenance, exclusions


def current_inventory(workbook):
    capture = read_json(PILOT / "current-event-records.json")
    events, warnings = triplets(capture["records"], capture["cutoff"])
    if warnings:
        raise ValueError("Pinned current capacity requires investigation: " + str(warnings))
    positive = [event for event in events if any(value > 0 for value in event["unavailable"].values())]
    parent = read_json(V2 / "results.json")
    ledger = parent["inventory"]
    assert {event["event_id"] for event in positive} == {row["event_id"] for row in ledger}
    for event in positive:
        event["asset"] = asset_name(event["asset"])
        event["sids"] = [record["sid"] for record in capture["records"] if record["fields"]["source_obj"]["event_id"] == event["event_id"]]
    rows = []
    names = {asset_name(row["asset"]) for row in workbook["embedded"] if row["asset"]}
    names.update(event["asset"] for event in positive)
    for name in sorted(names):
        own = [event for event in positive if event["asset"] == name]
        cells = [row for row in workbook["embedded"] if row["asset"] and asset_name(row["asset"]) == name]
        mapped = [row for row in workbook["deductions"] if row["source_cell"] in {cell["cell"] for cell in cells}]
        if name in FIELD_SCOPES:
            scope = FIELD_SCOPES[name]
            classification, fields, reason, dependencies = scope["classification"], scope["fields"], scope["reason"], scope["dependencies"]
        elif name in SPECIAL_SCOPES:
            classification, fields, reason, dependencies = SPECIAL_SCOPES[name]
        else:
            classification, fields = UNASSESSED, [row["field"] for row in mapped]
            reason = "No positive notice/absolute capacity triplet in the pinned November inventory. Workbook column alone cannot establish a node ceiling, binding restriction or physical loss."
            dependencies = ["Dated host/processing/export scope not established for this inactive case"]
        rows.append({"asset": name, "classification": classification, "reason": reason, "connected_fields": fields,
                     "dependencies": dependencies, "positive_notice_ids": [event["event_id"] for event in own],
                     "notice_count": len(own), "workbook_inputs": cells, "workbook_field_paths": mapped,
                     "capacity_definition": "Gassco entry-node availability; possibly multiple licences" if own and name not in ("Nyhamna", "St Fergus") else
                                            "Processing-facility availability" if name == "Nyhamna" else
                                            "Receiving/exit terminal capacity" if name == "St Fergus" else "No notified capacity in starting snapshot",
                     "snapshot_physical_loss_mcm_d": None, "additive_national_effect": None})
    return capture, positive, rows, ledger, len(events) - len(positive)


def operating_references(descriptive, source_ids):
    rows, seasonal = [], []
    groups = {asset: scope["fields"] for asset, scope in FIELD_SCOPES.items()}
    groups["Aasta Hansteen feed"] = ["AASTA HANSTEEN"]
    for asset, fields in groups.items():
        observations = aggregate_fields(descriptive, fields)
        end = max(month for month in observations if month < MONTH)
        year, month = map(int, end.split("-"))
        origin = f"{year + (month == 12):04}-{month % 12 + 1:02}"
        for candidate, (method, window) in CANDIDATES.items():
            try:
                proxy = normal_throughput(observations, origin, method, window_months=window)
            except ValueError as error:
                proxy = {"normal_throughput_mcm_d": None, "origin_month": origin, "status": str(error)}
            rows.append({"asset": asset, "candidate": candidate, "forecast_month": MONTH,
                         "window_months": window, "last_observation_month": end,
                         "source_ids": [source_ids[field] for field in fields],
                         "role": "Demonstrated operating reference; 2026 descriptive inputs not scored", **proxy})
        try:
            seasonal.append({"asset": asset, **seasonal_reference(observations, MONTH)})
        except ValueError as error:
            seasonal.append({"asset": asset, "normal_throughput_mcm_d": None, "status": str(error)})
    return rows, seasonal


def enrich_daily(effect, method, source_ids, classification, intervals):
    without = min(effect["normal_throughput_mcm_d"], effect["technical_capacity_mcm_d"])
    available_terms, production_terms = defaultdict(list), defaultdict(list)
    for interval in intervals:
        available = interval["available"][effect["asset"]]
        available_terms[interval["day"]].append(available * interval["weight"])
        production_terms[interval["day"]].append(min(effect["normal_throughput_mcm_d"], available) * interval["weight"])
    # Average the actual interval quantities. Subtracting independently rounded
    # daily loss/capacity sums can create tiny negative derived shutdown rates.
    return [{"asset": effect["asset"], "method": method, "unit": "mcm/d", "classification": classification,
             "normal_throughput_mcm_d": effect["normal_throughput_mcm_d"],
             "technical_capacity_mcm_d": effect["technical_capacity_mcm_d"],
             "available_capacity_mcm_d": math.fsum(available_terms[day["date"]]),
             "production_without_maintenance_mcm_d": without,
             "production_with_maintenance_mcm_d": math.fsum(production_terms[day["date"]]),
             "physical_loss_mcm_d": day["loss_mcm_d"], "source_ids": source_ids,
             "quantity_status": "Derived physical scenario; not observed production", **day} for day in effect["daily"]]


def period_accounting(daily_losses, elapsed_end="2026-11-15"):
    """Signed effects relative to the pinned 15-completed-day MTD baseline.

    Inputs are complete calendar-day average loss rates, not hourly volumes.
    Positive delta means recovery from the elapsed maintenance conditions.
    """
    elapsed = [loss for day, loss in daily_losses.items() if day <= elapsed_end]
    remaining = [loss for day, loss in daily_losses.items() if day > elapsed_end]
    if not elapsed or not remaining:
        raise ValueError("Both elapsed and remaining calendar days are required")
    known_elapsed = -statistics.mean(elapsed)
    known_remaining = -statistics.mean(remaining)
    return {"elapsed_end": elapsed_end, "elapsed_days": len(elapsed), "remaining_days": len(remaining),
            "K_elapsed_mcm_d": known_elapsed, "K_remaining_mcm_d": known_remaining,
            "delta_known_mcm_d": len(remaining) / len(daily_losses) * (known_remaining - known_elapsed)}


def snapshot_effects(events, inventory, references, raw_ledger):
    daily, monthly, notices, examples = [], [], [], []
    by_id = {row["event_id"]: row for row in raw_ledger}
    for asset_row in inventory:
        asset = asset_row["asset"]
        own = [event for event in events if event["asset"] == asset]
        if not own:
            continue
        intervals, ceilings = frames(own, MONTH)
        ceiling = ceilings[asset]
        asset_row["notified_technical_capacity_mcm_d"] = ceiling
        asset_row["merged_unavailable_capacity_monthly_mcm_d"] = math.fsum(
            (ceiling - interval["available"][asset]) * interval["weight"] / len(calendar_days(MONTH))
            for interval in intervals)
        own_references = [row for row in references if row["asset"] == asset]
        complete_normal = any(row["normal_throughput_mcm_d"] is not None for row in own_references)
        if asset in FIELD_SCOPES and not complete_normal:
            asset_row["supported_scope_classification"] = asset_row["classification"]
            asset_row["classification"] = UNASSESSED
            asset_row["reason"] += " Current required reference windows contain an invalid/missing production observation: " + own_references[0]["status"]
        if asset not in FIELD_SCOPES or not complete_normal:
            capacity_daily, available_daily = defaultdict(list), defaultdict(list)
            for interval in intervals:
                capacity_daily[interval["day"]].append((ceiling - interval["available"][asset]) * interval["weight"])
                available_daily[interval["day"]].append(interval["available"][asset] * interval["weight"])
            for day, capacity in capacity_daily.items():
                daily.append({"asset": asset, "method": "capacity_only", "date": day, "unit": "mcm/d",
                              "technical_capacity_mcm_d": ceiling, "available_capacity_mcm_d": math.fsum(available_daily[day]),
                              "unavailable_capacity_mcm_d": math.fsum(capacity), "physical_loss_mcm_d": None,
                              "classification": asset_row["classification"], "reason": asset_row["reason"]})
            for event in own:
                source = by_id[event["event_id"]]
                notices.append({**notice_identity(event, source), "method": "unassessed", "classification": asset_row["classification"],
                                "standalone_notice_physical_loss_mcm_d": None, "joint_asset_attribution_mcm_d": None, "reason": asset_row["reason"]})
            continue
        for candidate in CANDIDATES:
            reference = next(row for row in references if row["asset"] == asset and row["candidate"] == candidate)
            normal = reference["normal_throughput_mcm_d"]
            if normal is None:
                monthly.append({"asset": asset, "method": candidate, "month": MONTH, "unit": "mcm/d",
                                "monthly_loss_mcm_d": None, "reason": reference["status"],
                                "classification": UNASSESSED})
                for event in own:
                    notices.append({**notice_identity(event, by_id[event["event_id"]]), "method": candidate,
                                    "classification": UNASSESSED, "standalone_notice_physical_loss_mcm_d": None,
                                    "joint_asset_attribution_mcm_d": None, "reason": reference["status"]})
                continue
            effect = field_month_effects(intervals, MONTH, asset, ceiling, normal, physical_scope(asset))
            paths = asset_row["workbook_field_paths"]
            comparable = FIELD_SCOPES[asset]["workbook_comparable"] and len(paths) == 1
            embedded = paths[0]["effective_deduction_mcm_d"] if comparable else None
            record = {"method": candidate, **{key: value for key, value in effect.items() if key not in ("daily", "examples")},
                      "classification": asset_row["classification"], "normal_reference": reference,
                      "normal_exceeds_current_ceiling": normal > ceiling + 1e-9,
                      "physical_baseline_mcm_d": min(normal, ceiling),
                      "workbook_embedded_gas_deduction_mcm_d": embedded,
                      "deduction_only_workbook_minus_physical_mcm_d": embedded - effect["monthly_loss_mcm_d"] if comparable else None,
                      "workbook_comparison_status": "Conditional deduction-only comparison, holding workbook gross methodology separate; not a full forecast revision" if comparable else "Not comparable: node group differs from workbook licence; no subtraction",
                      "source_ids": reference["source_ids"],
                      **period_accounting({day["date"]: day["loss_mcm_d"] for day in effect["daily"]})}
            monthly.append(record)
            daily.extend(enrich_daily(effect, candidate, reference["source_ids"], asset_row["classification"], intervals))
            examples.extend({"method": candidate, "kind": kind, **example} for kind, example in effect["examples"].items())
            for event in own:
                isolated_frames, _ = frames([event], MONTH, {asset: ceiling})
                isolated = field_month_effects(isolated_frames, MONTH, asset, ceiling, normal, physical_scope(asset))
                source = by_id[event["event_id"]]
                notices.append({**notice_identity(event, source), "method": candidate, "classification": asset_row["classification"],
                                "normal_throughput_mcm_d": normal, "normal_reference_end": reference["last_observation_month"],
                                "production_source_ids": reference["source_ids"],
                                "standalone_notice_physical_loss_mcm_d": isolated["monthly_loss_mcm_d"],
                                "joint_asset_attribution_mcm_d": effect["notice_allocation_monthly_mcm_d"].get(event["event_id"], 0.0),
                                "workbook_schedule_status": source["reconciliation"],
                                "workbook_event_inclusion_proven": False})
        selected = next(row for row in monthly if row["asset"] == asset and row["method"] == "p90_12m")
        asset_row["snapshot_physical_loss_mcm_d"] = selected["monthly_loss_mcm_d"]
        asset_row["normal_exceeds_current_ceiling"] = selected.get("normal_exceeds_current_ceiling")
    return daily, monthly, notices, examples


def notice_identity(event, previous):
    return {"event_id": event["event_id"], "asset": event["asset"], "revision": event["revision"],
            "published_at": event["publication_at"], "snapshot_cutoff": "2026-11-16T11:35:22",
            "source_ids": event["sids"], "start_utc": previous["start_utc"], "end_exclusive_utc": previous["end_exclusive_utc"],
            "source_unavailable_capacity_full_month_mcm_d": previous["full_month_capacity_mean"],
            "source_technical_range_mcm_d": [min(event["technical"].values()), max(event["technical"].values())],
            "source_available_range_mcm_d": [min(event["available"].values()), max(event["available"].values())],
            "source_unavailable_range_mcm_d": [min(event["unavailable"].values()), max(event["unavailable"].values())],
            "workbook_source_cell": previous["workbook_source_cell"], "workbook_net_cell": previous["production_net_cell"],
            "notice_metadata": previous.get("metadata", {}), "overlap_notice_ids": previous.get("overlap_ids", []),
            "unit": "mcm/d", "denominator_calendar_days": 30}


def network_accounting(events, references):
    """Reuse the exact v2 network calculation on this connected subset only."""
    own = [event for event in events if event["asset"] in ("Ormen Lange", "Dvalin", "Nyhamna")]
    intervals, ceilings = frames(own, MONTH)
    rows, daily, sensitivity, diagnostics = [], [], [], []
    for candidate in CANDIDATES:
        normal = {asset: next(row["normal_throughput_mcm_d"] for row in references if row["candidate"] == candidate and row["asset"] == label)
                  for asset, label in [("Ormen Lange", "Ormen Lange"), ("Dvalin", "Dvalin"), ("Aasta Hansteen", "Aasta Hansteen feed")]}
        # Explicitly retain raw Q and the baseline min(Q,C). This is the
        # requested physical equation, not a repair of historical source data.
        effective = {asset: min(value, ceilings[asset]) if asset in ceilings else value for asset, value in normal.items()}
        result = physical(intervals, ceilings, effective, month=MONTH, attribution=True)
        rows.append({"method": candidate, "classification": CONDITIONAL, "unit": "mcm/d", "scope": "Nyhamna connected subset only; not national",
                     "raw_normal_rates_mcm_d": normal, "baseline_after_current_field_ceilings_mcm_d": effective,
                     "standalone_plant_loss_mcm_d": statistics.mean(result["losses"]["Nyhamna"].values()),
                     "incremental_plant_loss_after_fields_mcm_d": statistics.mean(result["losses"]["Nyhamna extra"].values()),
                     "joint_subset_loss_mcm_d": result["monthly_loss"],
                     "joint_notice_allocation_mcm_d": result["notice_network_allocation"],
                     "delta_known_subset_mcm_d": result["delta_known"], "K_elapsed": result["K_elapsed"], "K_remaining": result["K_remaining"]})
        daily.extend({"method": candidate, "date": day, "joint_subset_loss_mcm_d": loss,
                      "incremental_plant_loss_mcm_d": result["losses"]["Nyhamna extra"][day],
                      "standalone_plant_loss_mcm_d": result["losses"]["Nyhamna"][day]} for day, loss in result["total_daily"].items())
        diagnostics.extend({"method": candidate, **row} for row in result["diagnostics"])
        if candidate == "p90_12m":
            inherited = read_json(V2 / "results.json")["scope_grid"]
            for scenario in inherited:
                alpha, other = scenario["alpha"], scenario["other_feed"]
                try:
                    outcome = physical(intervals, ceilings, effective, alpha=alpha, other_feed=other, month=MONTH)
                    sensitivity.append({"alpha": alpha, "other_feed_mcm_d": other, "feasible": True,
                                        "incremental_plant_loss_mcm_d": statistics.mean(outcome["losses"]["Nyhamna extra"].values()),
                                        "joint_subset_loss_mcm_d": outcome["monthly_loss"], "delta_known_subset_mcm_d": outcome["delta_known"]})
                except ValueError as error:
                    sensitivity.append({"alpha": alpha, "other_feed_mcm_d": other, "feasible": False, "reason": str(error)})
    return {"monthly": rows, "daily": daily, "interval_diagnostics": diagnostics, "inherited_scope_sensitivity": sensitivity,
            "assumptions": SPECIAL_SCOPES["Nyhamna"][2], "additive_national_total": None}


def reconcile_network_notices(notices, events, raw_ledger, network):
    """Keep standalone plant notice losses separate from joint allocation.

    The existing network engine first removes upstream field losses, then
    attributes only the extra plant restriction. No standalone effects are added.
    """
    notices[:] = [row for row in notices if row["asset"] != "Nyhamna"]
    source_by_id = {row["event_id"]: row for row in raw_ledger}
    connected = [event for event in events if event["asset"] in ("Ormen Lange", "Dvalin", "Nyhamna")]
    _, ceilings = frames(connected, MONTH)
    for scenario in network["monthly"]:
        method = scenario["method"]
        for event in connected:
            if event["asset"] != "Nyhamna":
                continue
            isolated_frames, _ = frames([event], MONTH, ceilings)
            isolated = physical(isolated_frames, ceilings, scenario["baseline_after_current_field_ceilings_mcm_d"], month=MONTH, attribution=True)
            notices.append({**notice_identity(event, source_by_id[event["event_id"]]),
                            "method": method, "classification": CONDITIONAL,
                            "standalone_notice_physical_loss_mcm_d": isolated["monthly_loss"],
                            "joint_asset_attribution_mcm_d": None,
                            "joint_network_contribution_mcm_d": scenario["joint_notice_allocation_mcm_d"].get(event["event_id"], 0.0),
                            "reason": network["assumptions"], "workbook_event_inclusion_proven": False,
                            "workbook_schedule_status": source_by_id[event["event_id"]]["reconciliation"]})
        for row in notices:
            if row["method"] == method and row["asset"] in ("Ormen Lange", "Dvalin"):
                row["joint_network_contribution_mcm_d"] = scenario["joint_notice_allocation_mcm_d"].get(row["event_id"], 0.0)


def workbook_accounting(monthly):
    """Compare dated maintenance deductions only, never daily Excel production.

    Use the pinned profile only if its complete daily mean reproduces the
    embedded monthly deduction. Visund's production-clipping difference stays
    diagnostic; no synthetic daily net-production profile is used here.
    """
    paths = read_json(PILOT / "workbook-maintenance-paths.json")["mapping"]
    profiles = read_json(PILOT / "current-model-profiles.json")["records"]
    gross_rates = {row["field"]: row["gross_mcm_d"] for row in read_json(PILOT / "workbook.json")["deductions"]}
    rows, daily = [], []
    for effect in monthly:
        if effect["monthly_loss_mcm_d"] is None or effect.get("workbook_embedded_gas_deduction_mcm_d") is None:
            continue
        path = next(row for row in paths if row["field"] == effect["asset"].upper())
        profile = profiles[path["daily_source_sid"].lower()]
        losses = profile["points"]
        if profile["unit"] != "mcm/d" or set(losses) != set(calendar_days(MONTH)):
            raise ValueError("Incomplete or incompatible workbook maintenance profile")
        embedded = path["effective_deduction_mcm_d"]
        if path["manual_offset_mcm_d"] or not math.isclose(statistics.mean(losses.values()), embedded, abs_tol=1e-9):
            raise ValueError("Dated maintenance profile does not reproduce embedded deduction")
        period = period_accounting(losses)
        rows.append({"asset": effect["asset"], "method": effect["method"], "unit": "mcm/d",
                     "workbook_source_cell": path["source_cell"], "workbook_net_cell": path["net_cell"],
                     "workbook_deduction_cell": path["deduction_cell"], "daily_source_id": profile["sid"],
                     "profile_vintage_cutoff": profile["vintage_cutoff"],
                     "embedded_deduction_mcm_d": embedded,
                     "workbook_gross_mcm_d": gross_rates[path["field"]],
                     "physical_loss_mcm_d": effect["monthly_loss_mcm_d"],
                     "deduction_only_workbook_minus_physical_mcm_d": embedded - effect["monthly_loss_mcm_d"],
                     "physical_delta_known_mcm_d": effect["delta_known_mcm_d"],
                     "workbook_profile_delta_known_mcm_d": period["delta_known_mcm_d"],
                     "delta_change_relative_to_embedded_profile_mcm_d": effect["delta_known_mcm_d"] - period["delta_known_mcm_d"],
                     "workbook_profile_K_elapsed_mcm_d": period["K_elapsed_mcm_d"],
                     "workbook_profile_K_remaining_mcm_d": period["K_remaining_mcm_d"],
                     "production_clipping_diagnostic_mcm_d": path["clipping_mean_difference_mcm_d"],
                     "interpretation": "Maintenance deduction/schedule comparison only, not a replacement Excel forecast or additive waterfall contribution"})
        if effect["method"] == "p90_12m":
            daily.extend({"asset": effect["asset"], "date": day, "embedded_maintenance_deduction_mcm_d": value,
                          "source_id": profile["sid"], "unit": "mcm/d"} for day, value in losses.items())
    return {"monthly": rows, "daily": daily}


def historical_comparison(previous, historical, historical_events):
    """Use v3's accepted cohort, then disclose the longer-window exclusions."""
    comparisons, eligibility, normal_rows, monthly, influence = [], [], [], [], []
    for old in previous["evaluation"]["comparisons"]:
        asset, target, reference, ceiling = old["asset"], old["target"], old["reference"], old["technical_capacity_mcm_d"]
        observations = aggregate_fields(historical, FIELD_SCOPES[asset]["fields"])
        normals = {}
        for candidate, (method, window) in CANDIDATES.items():
            try:
                proxy = normal_throughput(observations, target, method, window_months=window)
                normals[candidate] = proxy
                reason = "Normal operating reference exceeds unchanged v3 pair ceiling" if proxy["normal_throughput_mcm_d"] > ceiling + 1e-9 else None
                normal_rows.append({"asset": asset, "candidate": candidate, "target": target, "window_months": window, **proxy})
            except ValueError as error:
                reason = str(error)
            eligibility.append({"asset": asset, "target": target, "candidate": candidate, "eligible": reason is None,
                                "reason": reason, "ceiling_mcm_d": ceiling,
                                "normal_mcm_d": normals[candidate]["normal_throughput_mcm_d"] if candidate in normals else None})
        if not all(row["eligible"] for row in eligibility[-4:]):
            continue
        own_events = [event for event in historical_events if event["asset"] == asset]
        effects = {}
        for candidate, proxy in normals.items():
            effects[candidate] = {}
            for month in (reference, target):
                intervals, _ = frames(own_events, month, {asset: ceiling})
                effect = field_month_effects(intervals, month, asset, ceiling, proxy["normal_throughput_mcm_d"], physical_scope(asset))
                effects[candidate][month] = effect
                monthly.append({"asset": asset, "target": target, "effect_month": month, "method": candidate,
                                **{key: value for key, value in effect.items() if key not in ("daily", "examples")}})
        deltas = {"persistence": 0.0, "fixed80": old["fixed80_change_mcm_d"]}
        deltas.update({candidate: values[reference]["monthly_loss_mcm_d"] - values[target]["monthly_loss_mcm_d"] for candidate, values in effects.items()})
        for method, change in deltas.items():
            prediction = old["reference_observed_mcm_d"] + change
            comparisons.append({"asset": asset, "target": target, "reference": reference, "method": method,
                                "observed_target_mcm_d": old["target_observed_mcm_d"], "observed_reference_mcm_d": old["reference_observed_mcm_d"],
                                "predicted_target_mcm_d": prediction, "predicted_change_mcm_d": change,
                                "error_mcm_d": prediction - old["target_observed_mcm_d"], "unit": "mcm/d"})
        for current, legacy in (("max_6m", "rolling_max"), ("p90_6m", "p90")):
            actual = next(row for row in comparisons[-6:] if row["method"] == current)
            assert abs(actual["error_mcm_d"] - old[legacy + "_error_mcm_d"]) < 1e-9
    metrics = []
    for asset in ("Visund", "Oseberg"):
        for method in METHODS:
            rows = [row for row in comparisons if row["asset"] == asset and row["method"] == method]
            metrics.append({"asset": asset, "method": method, "sample": "Identical common four-candidate cohort", "unit": "mcm/d", **error_statistics([row["error_mcm_d"] for row in rows])})
            for removed in rows:
                influence.append({"asset": asset, "method": method, "removed_target": removed["target"],
                                  **error_statistics([row["error_mcm_d"] for row in rows if row is not removed])})
    return {"comparisons": comparisons, "metrics": metrics, "candidate_eligibility": eligibility,
            "normal_references": normal_rows, "monthly_effects": monthly, "leave_one_pair_out": influence,
            "v3_original_metrics_separate_cohort": [row for row in previous["evaluation"]["metrics"] if row["subset"] == "all eligible"],
            "v3_exclusions_unchanged": previous["evaluation"]["exclusions"],
            "unscored_extension": "Dvalin/Ormen/Nyhamna snapshot coverage is not represented as new historical validation. Ormen had zero v2 eligible pairs; no new plant/route scoring is attempted."}


def run():
    protect()
    save("evaluation-protocol.json", PROTOCOL)
    previous = read_json(V3 / "results.json")
    workbook = read_json(PILOT / "workbook.json")
    historical, descriptive, ids, provenance, production_exclusions = production_inputs(previous)
    capture, events, inventory, ledger, zero_notices = current_inventory(workbook)
    references, seasonal = operating_references(descriptive, ids)
    daily, monthly, notices, examples = snapshot_effects(events, inventory, references, ledger)
    network = network_accounting(events, references)
    reconcile_network_notices(notices, events, ledger, network)
    embedded_accounting = workbook_accounting(monthly)
    plant = next(row for row in inventory if row["asset"] == "Nyhamna")
    plant["snapshot_physical_loss_mcm_d"] = next(row["standalone_plant_loss_mcm_d"] for row in network["monthly"] if row["method"] == "p90_12m")
    from norway.analysis.maintenance_throughput_research import load_events
    historical_events, anomalies, _ = load_events()
    evaluation = historical_comparison(previous, historical, historical_events)
    coverage = {"starting_assets": len(inventory), "positive_notice_nodes": len({event["asset"] for event in events}),
                "positive_notices": len(events), "zero_notices_excluded_from_positive_inventory": zero_notices,
                "assets_by_classification": dict(Counter(row["classification"] for row in inventory)),
                "notices_by_classification": dict(Counter(row["classification"] for row in inventory for _ in row["positive_notice_ids"])),
                "no_positive_notice_assets": [row["asset"] for row in inventory if not row["notice_count"]]}
    result = {"version": "maintenance-coverage-v4", "month": MONTH, "snapshot_cutoff": capture["cutoff"],
              "stage": "Research only; default and conditional mappings proposed, not operationally adopted",
              "protocol": PROTOCOL, "coverage": coverage, "assets": inventory, "operating_references": references,
              "seasonal_diagnostics": seasonal, "daily_effects": daily, "monthly_effects": monthly,
              "notice_ledger": notices, "interval_examples": examples, "network": network, "evaluation": evaluation,
              "workbook_accounting": embedded_accounting,
              "historical_rates_pre2026": historical, "production_source_ids": ids, "production_provenance": provenance,
              "production_exclusions": production_exclusions, "historical_anomalies_excluded": anomalies,
              "workbook_registration": workbook["registration"], "troll_preserved": previous["workbook"]["troll"],
              "v2_central_contribution_unchanged": previous["v2_continuity"]["central_selected_delta_unchanged"],
              "primary_sources": previous["primary_sources"]["sources"] + NEW_SOURCES,
              "national_additive_total": None, "national_total_reason": "Standalone assets, overlapping network envelopes and unassessed streams cannot be added into a defensible national total"}
    save("results.json", result)
    for name, rows in {
        "asset-coverage": inventory, "operating-references": references, "seasonal-diagnostics": seasonal,
        "daily-effects": daily, "monthly-effects": monthly, "notice-ledger": notices,
        "network-monthly": network["monthly"], "network-daily": network["daily"], "network-sensitivity": network["inherited_scope_sensitivity"],
        "network-intervals": network["interval_diagnostics"],
        "workbook-comparison": embedded_accounting["monthly"], "workbook-dated-deductions": embedded_accounting["daily"],
        "historical-comparisons": evaluation["comparisons"], "historical-metrics": evaluation["metrics"],
        "candidate-eligibility": evaluation["candidate_eligibility"], "historical-normal-references": evaluation["normal_references"],
        "historical-monthly-effects": evaluation["monthly_effects"], "historical-influence": evaluation["leave_one_pair_out"],
    }.items():
        write_table(name + ".csv", rows)
    print(json.dumps({"coverage": coverage, "metrics": evaluation["metrics"]}, indent=2))


if __name__ == "__main__":
    run()
