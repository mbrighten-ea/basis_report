"""Small research-shadow contract around the unchanged v6 calculation.

Physical losses come from v6. This module selects an available tier, labels its
accounting scope, and reuses v6 calendar accounting for a reserve fallback.
"""
from collections import Counter
import math
import statistics

from norway.analysis.maintenance_shadow import capacity_events, period_change
from norway.analysis.maintenance_impact_reconciliation import frames, calendar_days


CONTRACT_VERSION = "norway-maintenance-shadow-contract-v1"
FALLBACK_ASSUMPTION = "Research assumption: 80% of a directly mapped stream's merged unavailable capacity is production lost; binding status is not established without throughput."


def fallback_scope(mapping):
    """Only the dedicated, comparable Dvalin stream passes this evidence gate.

    Conditional physical mappings use observed throughput to test binding. They
    do not independently establish a comparable stream for an arbitrary 80% loss.
    A workbook column or matching capacity unit alone is insufficient evidence.
    """
    eligible = (mapping["asset"] == "Dvalin" and mapping["connected_fields"] == ["DVALIN"]
                and mapping["classification"] == "Physical estimate")
    if eligible:
        reason = "Dedicated Dvalin stream and Heidrun processing module; standard-volume marketed-gas proxy retained from v5. Reserve method only when throughput is unavailable."
    elif mapping["asset"] in ("Åsgard", "Kristin", "Njord", "Kårstø"):
        reason = "Rich-gas inlet, satellite feeds and marketed-gas basis are unreconciled; fixed80 cannot convert them."
    elif mapping["asset"] in ("St Fergus", "Dornum"):
        reason = "Exit capacity does not identify Norwegian upstream production or alternative-route displacement."
    elif mapping["asset"] in ("Nyhamna", "Kollsnes"):
        reason = "Shared processing restriction requires surviving upstream feed and routing; a standalone fixed80 loss would overlap or misallocate production."
    elif mapping["classification"] == "Conditional physical estimate":
        reason = "Conditional node/field basis is retained for the throughput scenario; no independent direct-stream basis is established for a throughput-free fixed80 estimate."
    else:
        reason = "Workbook-only association lacks a reviewed current node-capacity and production-stream basis."
    return {"scope_eligible": eligible, "reason": reason, "assumption": FALLBACK_ASSUMPTION if eligible else None}


def select_method(node, mapping, daily, unresolved=False, month_covered=True, production_basis_valid=True):
    """Physical > conditional physical > eligible fixed80 > explicit unknown."""
    fallback = {**fallback_scope(mapping), "available": False, "monthly_loss_mcm_d": None}
    physical = node["physical_loss_mcm_d"]
    if node["active"] is not True:
        return "inactive" if node["active"] is False else "unknown", fallback, node["assessment_reason"]
    if physical is not None:
        if node["assessment_status"] not in ("Physical estimate", "Conditional physical estimate"):
            raise ValueError("A physical value lacks its supported or conditional assessment status")
        method = "physical" if node["assessment_status"] == "Physical estimate" else "conditional_physical"
        fallback["reason"] += " Physical estimate available; reserve fallback not invoked."
        return method, fallback, node["assessment_reason"] or mapping["reason"]
    valid_capacity = bool(daily) and all(
        all(isinstance(row.get(key), (int, float)) and math.isfinite(row[key]) for key in
            ("technical_capacity_mcm_d", "available_capacity_mcm_d", "fixed80_loss_mcm_d")) and
        0 <= row["available_capacity_mcm_d"] <= row["technical_capacity_mcm_d"] and
        0 <= row["fixed80_loss_mcm_d"] <= row["technical_capacity_mcm_d"]
        for row in daily)
    if (fallback["scope_eligible"] and month_covered and not unresolved and valid_capacity and production_basis_valid
            and node["normal_throughput_mcm_d"] is None and node["fixed80_loss_mcm_d"] is not None):
        fallback.update({"available": True, "monthly_loss_mcm_d": node["fixed80_loss_mcm_d"]})
        return "fixed80_fallback", fallback, "Comparable direct stream; throughput reference missing. " + FALLBACK_ASSUMPTION
    if fallback["scope_eligible"]:
        fallback["reason"] += " Current capacity quality, coverage or missing-throughput eligibility gate does not pass."
    return "unknown", fallback, node["assessment_reason"] or mapping["reason"]


def capacity_benchmark(events, month, asset, ceiling):
    """Isolated capacity benchmark only, using the established interval merger."""
    intervals, _ = frames(events, month, {asset: ceiling})
    daily = dict.fromkeys(calendar_days(month), 0.)
    for interval in intervals:
        daily[interval["day"]] += .8 * (ceiling - interval["available"][asset]) * interval["weight"]
    return {"monthly_loss_mcm_d": statistics.mean(daily.values()), "daily": daily}


def notice_benchmarks(snapshot):
    events, ledger, _, _ = capacity_events(snapshot)
    values, exits = [], []
    mapped = {row["asset"] for row in snapshot["node_mappings"]}
    for notice in ledger:
        own = [event for event in events if event["event_id"] == notice["event_id"] and event["asset"] == notice["asset"]]
        benchmark = None
        if own:
            ceiling = max(value for event in own for value in event["technical"].values())
            benchmark = capacity_benchmark(own, snapshot["month"], notice["asset"], ceiling)
        values.append({"notice_id": notice["event_id"], "node": notice["asset"], "published_at": notice["published_at"],
                       "retrieved_at": notice["source_retrieved_at"], "source_ids": notice["source_ids"],
                       "capacity_status": notice["capacity_status"], "unit": "mcm/d", "denominator_calendar_days": len(calendar_days(snapshot["month"])),
                       "start_utc": notice["start_utc"], "end_exclusive_utc": notice["end_exclusive_utc"],
                       "reference_notice_id": notice.get("reference_event_id"),
                       "isolated_fixed80_benchmark_mcm_d": benchmark["monthly_loss_mcm_d"] if benchmark else None,
                       "reason": "Post-release isolated absolute-capacity envelope, own maximum C; not additive across notices" if benchmark else
                                 "Relative release/test or unresolved absolute record; reflected in a resolved parent only, never sign-reversed",
                       "production_adjustment_eligible": False})
        if notice["asset"] not in mapped and notice["source_metadata"].get("table") == "EVENTS - Exit terminals":
            exits.append({"node": notice["asset"], "notice_id": notice["event_id"], "method": "unknown",
                          "assessment_status": "Route/exit capacity requires attribution", "physical_loss_mcm_d": None,
                          "fallback_estimate_mcm_d": None, "fixed80_benchmark_mcm_d": benchmark["monthly_loss_mcm_d"] if benchmark else None,
                          "daily_fixed80_benchmark_mcm_d": benchmark["daily"] if benchmark else None,
                          "source_ids": notice["source_ids"], "published_at": notice["published_at"],
                          "retrieved_at": notice["source_retrieved_at"], "raw_capacity_ranges": notice["raw_ranges"],
                          "reason": "Exit restriction needs Norwegian upstream and alternative-routing attribution; zero unavailable capacity does not establish zero production loss.",
                          "operational_adjustment_eligible": False})
    return values, exits


def build_contract(result, snapshot):
    """Return JSON-native contract v1; no retrieval, rendering or physical engine.

    Consumers read nodes individually. All node estimates are standalone and
    non-additive; processing increments live in the separately named network.
    """
    mappings = {row["asset"]: row for row in snapshot["node_mappings"]}
    nodes = []
    for source in result["nodes"]:
        asset, mapping = source["asset"], mappings[source["asset"]]
        own = [row for row in result["daily_effects"] if row["asset"] == asset]
        if sorted(row["date"] for row in own) != calendar_days(result["month"]):
            raise ValueError(f"{asset}: daily values must cover each calendar date exactly once")
        invalid_basis = any(row["field"] in mapping["connected_fields"] and "source_value_bcm" not in row
                            for row in result["production_exclusions"])
        method, fallback, reason = select_method(source, mapping, own, asset in result["unresolved_capacity_notice_ids"],
                                                 result["coverage"]["maintenance_month_coverage_verified"], not invalid_basis)
        days = []
        for row in own:
            fallback_value = row["fixed80_loss_mcm_d"] if fallback["available"] else None
            selected = row["physical_loss_mcm_d"] if method in ("physical", "conditional_physical") else fallback_value
            days.append({"date": row["date"], "technical_capacity_mcm_d": row["technical_capacity_mcm_d"],
                         "normal_throughput_mcm_d": row["normal_throughput_mcm_d"],
                         "available_capacity_mcm_d": row["available_capacity_mcm_d"],
                         "production_without_maintenance_mcm_d": row.get("production_without_maintenance_mcm_d"),
                         "production_with_maintenance_mcm_d": row.get("production_with_maintenance_mcm_d"),
                         "physical_loss_mcm_d": row["physical_loss_mcm_d"], "fixed80_benchmark_mcm_d": row["fixed80_loss_mcm_d"],
                         "fallback_estimate_mcm_d": fallback_value, "estimated_loss_mcm_d": selected,
                         "binding_fraction": row.get("binding_fraction"),
                         "binding_status": "unknown" if row.get("binding_fraction") is None else "binding" if row["binding_fraction"] > 0 else "non_binding"})
        physical = source["physical_loss_mcm_d"]
        estimated = physical if method in ("physical", "conditional_physical") else fallback["monthly_loss_mcm_d"]
        available = [row["available_capacity_mcm_d"] for row in days]
        reference = source["reference"]
        feed_references = reference.get("feed_references", {})
        sources = [row for row in result["production_source_outcomes"] if row["sid"] in reference.get("source_ids", [])]
        if asset == "Nyhamna":
            feed_ids = {sid for feed in feed_references.values() for sid in feed.get("source_ids", [])}
            sources = [row for row in result["production_source_outcomes"] if row["sid"] in feed_ids]
        reference_warnings = [item["freshness_warning"] for item in (reference, *feed_references.values()) if item.get("freshness_warning")]
        change = period_change({row["date"]: row["estimated_loss_mcm_d"] for row in days}, result["as_of"])
        workbook = source["workbook_embedded_deduction_mcm_d"]
        nodes.append({"node": asset, "connected_fields": mapping["connected_fields"], "dependencies": mapping["dependencies"],
                      "active": source["active"], "method": method, "assessment_status": source["assessment_status"],
                      "scope_classification": mapping["classification"], "capacity_definition": mapping["capacity_definition"],
                      "volume_basis": "Standard mcm/d proxy; conditional mapping retained" if mapping["classification"] == "Conditional physical estimate" else
                                      "Standard mcm/d comparable direct stream" if mapping["classification"] == "Physical estimate" else "Unverified or incompatible production/capacity scope",
                      "reason": reason, "required_inputs": ["Validated absolute capacity intervals and reviewed production-stream/volume basis", "Strict prior 12-month P90; Oseberg-only labelled min10 scenario; processing additionally needs surviving feed"],
                      "material_assumptions": [mapping["reason"]] + ([FALLBACK_ASSUMPTION] if fallback["available"] else []),
                      "physical_method_available": physical is not None, "fallback": fallback,
                      "normal_throughput_reference": {key: value for key, value in reference.items() if key not in ("production_sources", "regime_diagnostics", "reference_rates_mcm_d", "feed_references")},
                      "feed_references": {name: {key: feed.get(key) for key in ("source_ids", "method", "normal_throughput_mcm_d", "last_observation_month", "reference_month_end_age_days", "missing_completed_tail_months")} for name, feed in feed_references.items()},
                      "normal_throughput_mcm_d": source["normal_throughput_mcm_d"],
                      "notice_ids": source["notice_ids"], "production_source_ids": [row["sid"] for row in sources],
                      "freshness_warnings": list(dict.fromkeys(reference_warnings +
                                                  (["Production publication vintages unverified"] if sources else []) +
                                                  (["Dated production fallback retained after failed retrieval"] if any(row["fallback"] for row in sources) else []))),
                      "accounting_basis": "standalone_processing_envelope" if asset == "Nyhamna" else "standalone_node",
                      "aggregation_allowed": False, "operational_adjustment_eligible": False,
                      "monthly": {"denominator_calendar_days": len(days), "technical_capacity_mcm_d": source["technical_capacity_mcm_d"],
                                  "available_capacity_mcm_d": statistics.mean(available) if all(value is not None for value in available) else None,
                                  "physical_loss_mcm_d": physical, "fixed80_benchmark_mcm_d": source["fixed80_loss_mcm_d"],
                                  "fallback_estimate_mcm_d": fallback["monthly_loss_mcm_d"], "estimated_loss_mcm_d": estimated,
                                  "incremental_network_loss_mcm_d": result["network"]["incremental_plant_loss_mcm_d"] if asset == "Nyhamna" else None,
                                  **change}, "daily": days,
                      "excel_comparison": {"compatible": workbook is not None, "embedded_deduction_mcm_d": workbook,
                                           "embedded_minus_physical_mcm_d": source["workbook_minus_physical_mcm_d"],
                                           "embedded_minus_estimated_mcm_d": workbook - estimated if workbook is not None and estimated is not None else None,
                                           "reason": source["workbook_reason"], "source_cell": source.get("workbook_source_cell"),
                                           "registered_at": source["workbook_registered_at"], "status": source["workbook_status"]}})
    notices, exits = notice_benchmarks(snapshot)
    network = result["network"]
    return {"schema_version": CONTRACT_VERSION, "research_only": True, "month": result["month"], "as_of": result["as_of"],
            "unit": "mcm/d", "execution": "Offline transformation of a dated capture; no new source retrieval",
            "source_status": {"maintenance": result["maintenance_source"], "production_summary": result["production_refresh_summary"],
                              "production": [{key: value for key, value in row.items() if key not in ("source_attempt", "observation_comparison")} for row in result["production_source_outcomes"]]},
            "nodes": nodes, "notice_benchmarks": notices, "route_exit_items": exits,
            "network": {"accounting_basis": "connected_subset_including_upstream_plus_incremental_processing", "aggregation_allowed": False,
                        **{key: network.get(key) for key in ("status", "reason", "scope", "raw_feed_references_mcm_d", "bounded_feed_references_mcm_d", "standalone_plant_loss_mcm_d", "incremental_plant_loss_mcm_d", "joint_subset_loss_mcm_d", "notice_allocation_monthly_mcm_d", "daily", "delta_known_mcm_d")}},
            "coverage": {"mapped_nodes": len(nodes), "active_nodes": sum(row["active"] is True for row in nodes),
                         "selected_methods": dict(Counter(row["method"] for row in nodes)),
                         "fallback_selected_nodes": [row["node"] for row in nodes if row["method"] == "fixed80_fallback"],
                         "fallback_scope_eligible_nodes": [row["node"] for row in nodes if row["fallback"]["scope_eligible"]],
                         "physical_notice_coverage": result["coverage"]},
            "national_additive_loss_mcm_d": None, "aggregation_warning": result["national_reason"]}


def validate_contract(contract):
    """Fail closed on missing dates, unknown-as-zero, tier or accounting errors.

    This intentionally validates the small consumer boundary, not every source
    record. Source/interval checks remain with the unchanged v6 calculation.
    """
    if (contract["schema_version"] != CONTRACT_VERSION or contract["research_only"] is not True
            or contract["unit"] != "mcm/d"):
        raise ValueError("Unsupported contract version, unit or operational use")
    expected_days = calendar_days(contract["month"])
    nodes = contract["nodes"]
    if len({node["node"] for node in nodes}) != 22 or len(nodes) != 22:
        raise ValueError("Expected all 22 distinct mapped nodes")
    if contract["national_additive_loss_mcm_d"] is not None:
        raise ValueError("No national additive loss is authorised")
    for node in nodes:
        if node["method"] not in ("physical", "conditional_physical", "fixed80_fallback", "unknown", "inactive"):
            raise ValueError("Unknown estimation tier")
        if node["aggregation_allowed"] or node["operational_adjustment_eligible"]:
            raise ValueError("Shadow estimates cannot be summed or adopted operationally")
        daily = node["daily"]
        if sorted(row["date"] for row in daily) != expected_days:
            raise ValueError("Incomplete or duplicate daily coverage")
        if node["monthly"]["denominator_calendar_days"] != len(expected_days):
            raise ValueError("Wrong monthly calendar denominator")
        for key in ("physical_loss_mcm_d", "fixed80_benchmark_mcm_d", "fallback_estimate_mcm_d", "estimated_loss_mcm_d", "available_capacity_mcm_d"):
            values = [row[key] for row in daily]
            monthly = node["monthly"][key]
            if any(value is None for value in values):
                if monthly is not None:
                    raise ValueError("Unknown daily effects cannot become a known monthly value")
            elif monthly is None or not math.isclose(monthly, statistics.mean(values), abs_tol=1e-9):
                raise ValueError("Daily and monthly values do not reconcile")
        method = node["method"]
        physical_available = node["monthly"]["physical_loss_mcm_d"] is not None
        if physical_available != node["physical_method_available"]:
            raise ValueError("Physical availability flag does not match its value")
        if method in ("physical", "conditional_physical") and not physical_available:
            raise ValueError("Selected physical tier lacks a physical estimate")
        selected_key = "physical_loss_mcm_d" if method in ("physical", "conditional_physical") else "fallback_estimate_mcm_d"
        for row in (*daily, node["monthly"]):
            if row["estimated_loss_mcm_d"] != row[selected_key]:
                raise ValueError("Selected estimate does not match its tier")
            for key in ("physical_loss_mcm_d", "fixed80_benchmark_mcm_d", "fallback_estimate_mcm_d", "estimated_loss_mcm_d"):
                value = row[key]
                if value is not None and (isinstance(value, bool) or not math.isfinite(value) or value < 0):
                    raise ValueError("Invalid loss value")
            if method != "fixed80_fallback" and row["fallback_estimate_mcm_d"] is not None:
                raise ValueError("Reserve fallback must remain null when not selected")
            if method in ("unknown", "inactive") and row["estimated_loss_mcm_d"] is not None:
                raise ValueError("Unknown/inactive physical counterfactual cannot silently become zero")
        if method == "fixed80_fallback" and not (node["fallback"]["scope_eligible"] and node["fallback"]["available"]):
            raise ValueError("Fallback lacks a scope/availability gate")
        if node["excel_comparison"]["compatible"] and node["node"] not in ("Dvalin", "Visund", "Ormen Lange"):
            raise ValueError("Unsupported workbook comparison")
    return contract
