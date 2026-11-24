"""Provisional, read-only Norway maintenance outputs for Python consumers."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from statistics import mean

from .analysis.maintenance_impact_reconciliation import frames
from .analysis.maintenance_shadow import capacity_events
from .maintenance import ORIGINAL, calendar_dates
from .maintenance_backend import notice_category
from .maintenance_waterfall import workflow_review
from .maintenance_workflow import VERSION, calculate, point_inventory

CONTRACT = "norway-maintenance-model-0.1"
PRODUCTION_SCOPE = "NO:conditional-production"
AGGREGATE_SCOPE = "NO:gassco-fields-and-plants"
CAPACITY = ("technical_capacity", "announced_unavailable", "announced_available",
            "announced_planned_unavailable", "announced_unplanned_unavailable",
            "expected_additional_unavailable", "expected_total_unavailable")
IMPACT = ("maintenance_free_expected_throughput", "known_production_loss",
          "quantified_subset_loss", "future_incremental_production_loss",
          "total_expected_production_loss", "maintenance_adjusted_production",
          "delivery_restriction")


def utc(value):
    stamp = datetime.fromisoformat(value)
    return (stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else
            stamp.astimezone(timezone.utc)).isoformat()


def end_of_day(day):
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()


def rows(month, asset, stage, profiles, hours, *, status, statistic):
    """Build complete-day and whole-month records without filling missing values."""
    days = calendar_dates(month)
    daily = []
    for day in days:
        rates = {key: profile.get(day) for key, profile in profiles.items()}
        day_hours = hours.get(day)
        daily.append(dict(grain="day", delivery_start=day, delivery_end_exclusive=end_of_day(day),
                          asset=asset, stage=stage, statistic=statistic, coverage=status,
                          hours=day_hours, rates_mcm_d=rates, calendar_exposure_mcm=rates.copy(),
                          volumes_mcm={key: value * day_hours / 24 if value is not None and day_hours else None
                                       for key, value in rates.items()}))

    def total(key, metric, reducer=sum):
        values = [row[key][metric] for row in daily]
        return reducer(values) if all(value is not None for value in values) else None

    monthly = dict(daily[0], grain="month", delivery_end_exclusive=daily[-1]["delivery_end_exclusive"],
                   hours=sum(hours.values()) if all(d in hours for d in days) else None,
                   rates_mcm_d={key: total("rates_mcm_d", key, mean) for key in profiles},
                   calendar_exposure_mcm={key: total("calendar_exposure_mcm", key) for key in profiles},
                   volumes_mcm={key: total("volumes_mcm", key) for key in profiles})
    return [*daily, monthly]


def infrastructure_stage(asset, mapping):
    kind = mapping.get("node_type")
    if asset == "St Fergus" or kind == "exit":
        return "exit"
    if asset in ("Nyhamna", "Kårstø", "Kollsnes"):
        return "processing_plant"
    if kind:
        return kind
    return "field_or_hub" if mapping["connected_fields"] else "unresolved_node"


def capacity_profiles(events, month, ceilings, notices):
    """Project the accepted merged availability intervals into capacity rows."""
    intervals, _ = frames([e for e in events if e["asset"] in ceilings], month, ceilings)
    category = {(n["asset"], n["event_id"]): notice_category(n) for n in notices}
    metrics = defaultdict(lambda: defaultdict(dict))
    hours = defaultdict(float)
    for interval in intervals:
        day = interval["day"]
        hours[day] += interval["hours"]
        for asset, ceiling in ceilings.items():
            available = interval["available"][asset]
            unavailable = ceiling - available
            profiles = metrics[asset]
            weight = interval["weight"]
            profiles["technical_capacity"][day] = ceiling
            for metric, value in (("announced_available", available), ("announced_unavailable", unavailable)):
                profiles[metric][day] = profiles[metric].get(day, 0.) + value * weight
            binding = {category[asset, event] for event in interval["binding"][asset]}
            for metric, kind in (("announced_planned_unavailable", "scheduled"),
                                 ("announced_unplanned_unavailable", "known_unplanned")):
                profile = profiles[metric]
                previous = profile.get(day, 0.)
                if previous is None or (unavailable > 0 and binding not in ({"scheduled"}, {"known_unplanned"})):
                    profile[day] = None
                else:
                    profile[day] = previous + (unavailable * weight if kind in binding else 0.)
    return metrics, dict(hours)


def run_model(snapshot, book, *, input_references, actuals=(), diagnostics=None, forecast_evidence=None):
    """Evaluate one retained notice-month capture with the established engine.

    The optional operational review takes the existing diagnostics and actuals
    together. Source retrieval and workbook registration belong to the caller.
    """
    if (diagnostics is None) != (forecast_evidence is None) or (diagnostics is not None and not actuals):
        raise ValueError("A monthly review requires diagnostics, actuals and forecast evidence")
    observed_dates = [row["date"] for row in actuals]
    result = calculate(snapshot, book, observed_dates)
    month = result["month"]
    days = calendar_dates(month)
    zero = dict.fromkeys(days, 0.)
    events, notices, _, _ = capacity_events(snapshot)
    inventory = point_inventory(snapshot, notices)
    ceilings = {n["node"]: n["technical_capacity_mcm_d"] for n in result["nodes"]
                if n["active"] and n["technical_capacity_mcm_d"] is not None
                and n["node"] not in result["capacity_unknown"]}
    capacity, hours = capacity_profiles(events, month, ceilings, notices)
    account = result["accounting"]
    selected = {s["node"]: s for s in account["streams"] if s["joint_eligible"]}
    capacities, impacts, assets = [], [], {}
    for node in result["nodes"]:
        asset = node["node"]
        stage = infrastructure_stage(asset, inventory[asset])
        route = stage in ("exit", "route_transfer")
        capacity_known = node["active"] is False or asset in ceilings
        cap_profiles = {key: capacity[asset].get(key, {}) for key in CAPACITY}
        if node["active"] is False:
            for key in ("announced_unavailable", "announced_planned_unavailable", "announced_unplanned_unavailable"):
                cap_profiles[key] = zero
        capacities.extend(rows(month, asset, stage, cap_profiles, hours,
                               status="announced_schedule" if capacity_known else "unresolved", statistic="as_announced"))

        loss = {}
        if asset in selected:
            loss = selected[asset]["daily_loss_mcm_d"]
        elif node["active"] is False and not route:
            loss = zero
        impact_profiles = dict.fromkeys(IMPACT, {})
        impact_profiles["known_production_loss"] = loss
        reference = node["normal_throughput_reference"]
        if asset in result["physical_effects"] and not route:
            impact_profiles["maintenance_free_expected_throughput"] = dict.fromkeys(days, node["normal_throughput_mcm_d"])
        status = node["method"] if loss else ("routing_only" if route else "unresolved")
        impacts.extend(rows(month, asset, stage, impact_profiles, hours, status=status, statistic="conditional_estimate"))
        assets[asset] = dict(stage=stage, capacity_known=capacity_known, production_status=status,
                             production_reason=node["reason"], connected_fields=node["connected_fields"],
                             effect_basis=node["effect_basis"], reference=reference, notice_ids=node["notice_ids"],
                             capacity_blockers=result["capacity_unknown"].get(asset, []))

    complete = account["complete_known_adjustment"]
    aggregate_profiles = dict.fromkeys(IMPACT, {})
    if complete:
        aggregate_profiles["known_production_loss"] = account["daily_loss_mcm_d"]
    if selected or complete:
        aggregate_profiles["quantified_subset_loss"] = account["daily_loss_mcm_d"]
    impacts.extend(rows(month, PRODUCTION_SCOPE, "region", aggregate_profiles, hours,
                        status="conditional_complete_scope" if complete else "unresolved_scope",
                        statistic="conditional_estimate"))
    operational = None
    if diagnostics is not None:
        bridge = workflow_review(result, diagnostics, actuals, forecast_evidence)
        future = bridge["future_unknown_forecast"]
        conversion = bridge["maintenance_production_assumption"]
        operational = {
            "observation_cutoff": diagnostics["data_as_of"], "remaining_days": diagnostics["remaining_days"],
            "remaining_from": end_of_day(diagnostics["data_as_of"]),
            "remaining_to_exclusive": end_of_day(days[-1]),
            "future_capacity_envelope_mcm_d": future["central_remaining_mcm_d"],
            "future_incremental_production_loss_mcm_d": conversion["assumed_production_loss_remaining_mcm_d"],
            "future_estimator": {k: v for k, v in future.items() if k not in ("samples", "backtest")},
            "future_training_origins": [r["origin_cutoff"] for r in future["samples"]],
            "loss_conversion": bridge["future_unknown_standard"]["provenance"]["origin"],
            "loss_share_pct": conversion["assumed_effective_loss_share_pct"],
            "workbook_forecast_mcm_d": diagnostics["forecast_mcm_d"],
            "actual_mtd_mcm_d": diagnostics["actual_mtd_mcm_d"],
            "known_change_mcm_d": bridge["planned_maintenance_effect_mcm_d"],
            "future_change_mcm_d": bridge["extra_unplanned_risk_full_month_change_mcm_d"],
            "conditional_outlook_mcm_d": bridge["scenario_outlook"]["expected_month_end_mcm_d"],
            "total_expected_production_loss_mcm_d": None,
        }
        if bridge["unavailable_future_unknown_conversion"]:
            operational["future_incremental_production_loss_mcm_d"] = None
            operational["future_change_mcm_d"] = None
    return {
        "contract_version": CONTRACT, "model_version": VERSION, "month": month,
        "forecast_origin": utc(snapshot["as_of"]), "origin_kind": "replay_of_retained_operational_inputs",
        "calendar": "Europe/Oslo civil day", "input_references": input_references,
        "notice_source": {k: v for k, v in snapshot["events"].items() if k != "records"},
        "capability_sources": result["source_status"], "assets": assets,
        "maintenance_capacity": capacities, "physical_supply_impact": impacts,
        "notices": result["notices"], "notice_history": result["notice_history"],
        "coverage": result["coverage"], "assumptions": result["assumptions"], "operational_review": operational,
        "uncertainty_and_scenarios": {"quantiles": None, "scenario_probabilities": None},
    }


def archived_capacity(month, cutoff, profile, *, retrieved_at, input_references):
    """Retain an aggregate Shooju storage vintage with its original grain."""
    if set(profile) != set(calendar_dates(month)):
        raise ValueError("An archived monthly profile requires every delivery date")
    return {
        "contract_version": CONTRACT, "model_version": None, "month": month,
        "forecast_origin": utc(cutoff), "origin_kind": "archived_provider_storage_vintage",
        "calendar": "provider date label", "input_references": input_references,
        "notice_source": {"sid": ORIGINAL, "source_publication_at": None, "source_upload_at": None,
                          "retrieved_at": retrieved_at, "source_storage_asof": utc(cutoff)},
        "maintenance_capacity": rows(month, AGGREGATE_SCOPE, "fields_and_plants", {"provider_unavailable": profile},
                                     {}, status="archived_aggregate", statistic="as_stored"),
        "physical_supply_impact": [], "notices": [], "notice_history": [], "operational_review": None,
        "uncertainty_and_scenarios": {"quantiles": None, "scenario_probabilities": None},
    }


def notice_changes(before, after):
    """Compare delivery ledgers and confirm dismissals from captured history."""
    def index(run):
        return {(r["asset"], r["event_id"]): r for r in run["notices"]}

    old, new = index(before), index(after)
    latest = {}
    for row in after["notice_history"]:
        if not row["published_at"] or row["revision"] is None or utc(row["published_at"]) > after["forecast_origin"]:
            continue
        key = row["raw_node"], row["event_id"]
        if key not in latest or int(row["revision"]) > int(latest[key]["revision"]):
            latest[key] = row
    changes = []
    fields = ("revision", "published_at", "start_utc", "end_exclusive_utc", "raw_ranges", "capacity_status")
    for key in sorted(old.keys() | new.keys()):
        a, b = old.get(key), new.get(key)
        prior, later = ({k: n[k] for k in fields} if n else None for n in (a, b))
        if prior == later:
            continue
        evidence = latest.get((a["source_metadata"].get("affected_asset_or_unit"), key[1])) if a else None
        dismissed = (evidence and evidence["status"] == "Dismissed" and int(evidence["revision"]) >= a["revision"]
                     and utc(evidence["published_at"]) > before["forecast_origin"])
        if a is None:
            change = "new_publication" if utc(b["published_at"]) > before["forecast_origin"] else "added_to_delivery_ledger"
        elif b is None:
            change = "dismissed" if dismissed else "left_delivery_ledger"
        else:
            change = "revised_notice"
        timing = None
        if a and b and a["end_exclusive_utc"] and b["end_exclusive_utc"]:
            if a["end_exclusive_utc"] != b["end_exclusive_utc"]:
                timing = "extended" if b["end_exclusive_utc"] > a["end_exclusive_utc"] else "shortened"
        capacity_range_changed = a["raw_ranges"] != b["raw_ranges"] if a and b else None
        changes.append(dict(asset=key[0], event_id=key[1], change=change, before=prior, after=later, timing=timing,
                            capacity_range_changed=capacity_range_changed,
                            dismissal=evidence if change == "dismissed" else None))
    return changes


def compare_vintages(before, after):
    """Compare like-for-like delivery rows, retaining missing sides as null."""
    if before["forecast_origin"] >= after["forecast_origin"]:
        raise ValueError("Forecast origins must be in increasing order")
    if before["contract_version"] != after["contract_version"] or before["calendar"] != after["calendar"]:
        raise ValueError("Compare vintages on the same contract and delivery calendar")
    if before["month"] != after["month"]:
        raise ValueError("Compare vintages for the same delivery month")
    result = {"from_origin": before["forecast_origin"], "to_origin": after["forecast_origin"],
              "from_kind": before["origin_kind"], "to_kind": after["origin_kind"],
              "notice_changes": notice_changes(before, after)
              if before["origin_kind"] == after["origin_kind"] == "replay_of_retained_operational_inputs" else None}
    for dataset in ("maintenance_capacity", "physical_supply_impact"):
        def index(run):
            return {(r["delivery_start"], r["delivery_end_exclusive"], r["asset"], r["grain"], r["statistic"]): r
                    for r in run[dataset]}

        old, new = index(before), index(after)
        comparisons = []
        common_dates = {(key[0], key[1], key[3]) for key in old} & {(key[0], key[1], key[3]) for key in new}
        for key in sorted(old.keys() | new.keys()):
            if (key[0], key[1], key[3]) not in common_dates:
                continue
            a, b = old.get(key, {}), new.get(key, {})
            label = b or a
            comparable = a.get("stage") == b.get("stage")
            row = {k: label[k] for k in ("grain", "delivery_start", "delivery_end_exclusive", "asset", "stage", "statistic")}
            row.update(from_coverage=a.get("coverage"), to_coverage=b.get("coverage"),
                       from_stage=a.get("stage"), to_stage=b.get("stage"))
            for measure in ("rates_mcm_d", "volumes_mcm", "calendar_exposure_mcm"):
                earlier, later = a.get(measure, {}), b.get(measure, {})
                row[f"from_{measure}"] = earlier or None
                row[f"to_{measure}"] = later or None
                row[f"delta_{measure}"] = {
                    metric: later[metric] - earlier[metric]
                    if comparable and later.get(metric) is not None and earlier.get(metric) is not None else None
                    for metric in sorted(earlier.keys() | later.keys())
                }
            comparisons.append(row)
        result[dataset] = comparisons
    return result
