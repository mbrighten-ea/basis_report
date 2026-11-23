"""Pinned v11 backend assembly and exports; no operational consumer or writes."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import socket
import statistics
from unittest.mock import patch

from norway import production
from norway.maintenance_backend import attributed_profiles, summarize_streams, future_month_account
from norway.maintenance_waterfall import monthly_review
from norway.analysis.maintenance_accounting import timing_account
from norway.analysis.maintenance_accounting_inputs import load_inputs as load_v10, V8, V9
from norway.analysis.maintenance_accounting_research import calculate as calculate_v10, baseline_review
from norway.analysis.maintenance_assumptions import converted_effect
from norway.analysis.maintenance_assumptions_inputs import prepare_output
from norway.analysis.maintenance_impact_reconciliation import frames, physical
from norway.analysis.maintenance_shadow import capacity_events, calculate_snapshot
from norway.analysis.maintenance_shadow_inputs import ROOT, read_json, save_json, file_hash
from norway.analysis.maintenance_tiers_research import write_csv, blocked_connection


OUTPUT = ROOT / "outputs/norway_review/maintenance-backend_20261118-v11"
V10 = ROOT / "outputs/norway_review/maintenance-accounting_20261118-v10"
JOINT_MTD_NODES = ("Dvalin", "Ormen Lange", "Visund", "Oseberg", "Troll")
RICH_NODES = ("Åsgard", "Kristin", "Njord")


def load_inputs():
    inputs = load_v10()
    inputs["v10"] = read_json(V10 / "results.json")
    inputs["v8"] = read_json(V8 / "results.json")
    for name, digest in read_json(V10 / "manifest.json")["outputs"].items():
        if file_hash(V10 / name) != digest:
            raise ValueError("Protected v10 output changed: " + name)
    return inputs


def stream_record(node, effect, month, notices, *, joint):
    allocations = attributed_profiles(effect["intervals"], month, notices)
    expected = {row["date"]: row["marketed_equivalent_loss_mcm_d"] for row in effect["daily"]}
    if any(abs(allocations["daily_loss_mcm_d"][day] - value) > 1e-9 for day, value in expected.items()):
        raise ValueError("Interval attribution changed the existing merged physical loss")
    return {"node": node["node"], "connected_fields": node["connected_fields"],
            "quantity_role": "production", "volume_basis": "marketed_equivalent_mcm_d",
            "effect_basis": "standalone_upstream", "joint_eligible": joint,
            "status": node["assessment_status"] if joint else "Assumed complete-group scenario; joint attribution unresolved",
            "reason": "Distinct production-stream MTD timing; no workbook deduction or regression replacement" if joint else
                      "Rich/dry ratio is explicit, but gas-lift/corridor attribution remains unverified; isolated scenario only",
            **allocations}


def nyhamna_increment(events, nodes, network, month, notices):
    """Reuse surviving-feed network accounting; expose only its incremental loss."""
    connected = [e for e in events if e["asset"] in ("Ormen Lange", "Dvalin", "Nyhamna")]
    ceilings = {name: nodes[name]["monthly"]["technical_capacity_mcm_d"] for name in ("Ormen Lange", "Dvalin", "Nyhamna")}
    intervals, _ = frames(connected, month, ceilings)
    q = network["bounded_feed_references_mcm_d"]
    outcome = physical(intervals, ceilings, q, month=month, attribution=True)
    records = []
    for interval, diagnostic in zip(intervals, outcome["diagnostics"]):
        extra = diagnostic["plant_extra_loss"]
        records.append({"date": interval["day"], "fraction_of_day": interval["weight"], "hours": interval["hours"],
                        "surviving_upstream_feed_mcm_d": diagnostic["feed_after_fields"],
                        "available_processing_capacity_mcm_d": diagnostic["plant_available_marketed_equivalent"],
                        "marketed_equivalent_loss_mcm_d": extra,
                        "binding_notice_ids": interval["binding"]["Nyhamna"]})
    allocations = attributed_profiles(records, month, notices)
    expected = {day["date"]: day["incremental_plant_loss_mcm_d"] for day in network["daily"]}
    if any(abs(allocations["daily_loss_mcm_d"][day] - value) > 1e-9 for day, value in expected.items()):
        raise ValueError("Incremental Nyhamna calculation differs from the pinned network")
    return {"node": "Nyhamna", "connected_fields": nodes["Nyhamna"]["connected_fields"],
            "quantity_role": "production", "volume_basis": "marketed_equivalent_mcm_d",
            "effect_basis": "incremental_downstream", "joint_eligible": True,
            "network_reconciled": True, "required_upstream_nodes": ["Ormen Lange", "Dvalin"],
            "status": "Conditional incremental plant estimate", "reason": "Standalone plant loss excluded; surviving-feed increment only",
            **allocations}, records, outcome


def calculate(inputs):
    v9, snapshot, previous = inputs["v9"], inputs["snapshot"], inputs["v10"]
    replay = calculate_v10(inputs)
    if {k:v for k,v in replay.items() if k != "created_at"} != {k:v for k,v in previous.items() if k != "created_at"}:
        raise ValueError("Pinned v10 regression changed")
    if calculate_snapshot(snapshot) != inputs["v8"]["calculation"]:
        raise ValueError("Pinned physical calculation changed")
    month = v9["month"]
    observed = [row["date"] for row in inputs["actuals"]["observations"]]
    events, ledger, capacity_unknown, warnings = capacity_events(snapshot)
    notices = {row["event_id"]: row for row in ledger}
    nodes = deepcopy(v9["contract"]["nodes"])
    by_name = {node["node"]: node for node in nodes}
    streams, effects, scenarios = [], {}, []
    unresolved = []
    for name in JOINT_MTD_NODES:
        node = by_name[name]
        if name in capacity_unknown:
            unresolved.append({"node": name, "reason": "Unresolved absolute capacity or signed reference state", "contribution_mcm_d": None})
            continue
        effect = converted_effect(events, month, name, node["normal_throughput_mcm_d"], 1.,
                                  ceiling=node["monthly"]["technical_capacity_mcm_d"], include_intervals=True)
        expected = {day["date"]: day["physical_loss_mcm_d"] for day in node["daily"]}
        if any(abs(day["marketed_equivalent_loss_mcm_d"] - expected[day["date"]]) > 1e-9 for day in effect["daily"]):
            raise ValueError("Existing node physical profile changed")
        effects[name] = effect
        streams.append(stream_record(node, effect, month, notices, joint=True))
    for original in v9["rich_scenarios"]:
        effect = converted_effect(events, month, original["node"], original["dry_capability_mcm_d"], original["alpha"], include_intervals=True)
        for key in ("daily", "marketed_equivalent_loss_mcm_d", "inlet_notice_allocations_mcm_d"):
            reference = original[key]
            actual = effect[key]
            if key == "daily":
                reference = [{k:v for k,v in day.items() if k not in ("scenario_id", "scenario_kind")} for day in reference]
            if reference != actual:
                raise ValueError("Pinned v9 scenario differs: " + original["scenario_id"] + ":" + key)
        row = {**deepcopy(original), "intervals": effect["intervals"]}
        row["actual_cutoff_timing"] = timing_account({day["date"]: day["marketed_equivalent_loss_mcm_d"] for day in row["daily"]}, month, observed)
        scenarios.append(row)
        if original["is_primary"]:
            effects[original["node"]] = effect
            streams.append(stream_record(by_name[original["node"]], effect, month, notices, joint=False))
    network = v9["contract"]["network"]
    plant, network_intervals, outcome = nyhamna_increment(events, by_name, network, month, notices)
    streams.append(plant)
    for name in RICH_NODES:
        unresolved.append({"node": name, "reason": f"{name}: isolated complete-group alpha scenario has no reconciled shared-corridor/gas-lift production attribution",
                           "contribution_mcm_d": None, "isolated_scenarios_available": True})
    unresolved.append({"node": "St Fergus", "reason": "St Fergus: route displacement cannot be attributed to upstream production after alternative routing",
                       "contribution_mcm_d": None, "routing_scenarios_available": True})
    required = [node["node"] for node in nodes if node["active"]]
    accounting = summarize_streams(streams, month, observed, unresolved, required_active_nodes=required)
    d = previous["diagnostics_at_actual_cutoff"]
    standard = baseline_review(inputs, d)
    waterfall = monthly_review(accounting, d, inputs["actuals"]["observations"], standard["capacity_forecast"], standard["standard"]["controls"])
    waterfall["source_context"] = {"maintenance_as_of": snapshot["as_of"],
                                   "reference_last_observation_month": {node["node"]: node["normal_throughput_reference"].get("last_observation_month")
                                                                        for node in nodes if node["node"] in JOINT_MTD_NODES},
                                   "retrieval_attempted_v11": False,
                                   "warning": "Pinned source vintages; capability references end August, September/October missing; publication/gas-day identities remain unverified"}
    comparisons = []
    for count in (11, 15):
        actuals = inputs["actuals"]["observations"][:count]
        dates = [row["date"] for row in actuals]
        diagnostic = production.diagnostics(d["forecast_mcm_d"], statistics.mean(row["actual_mcm_d"] for row in actuals), month, dates)
        legacy = baseline_review(inputs, diagnostic)
        account = summarize_streams(streams, month, dates, unresolved, required_active_nodes=required)
        alternative = monthly_review(account, diagnostic, actuals, legacy["capacity_forecast"], legacy["standard"]["controls"])
        comparisons.append({"actuals_cutoff": dates[-1], "forecast_reference_mcm_d": d["forecast_mcm_d"],
                            "maintenance_as_of": snapshot["as_of"], "basis": "Matched-input retrospective accounting; not a point-in-time backtest",
                            "legacy_applied_known_change_mcm_d": legacy["bridge"]["planned_maintenance_effect_mcm_d"],
                            "legacy_quantified_known_change_mcm_d": legacy["bridge"]["known_incremental_production_change_mcm_d"],
                            "backend_quantified_subset_change_mcm_d": alternative["quantified_subset_adjustment_mcm_d"],
                            "backend_complete_known_change_mcm_d": alternative["planned_maintenance_effect_mcm_d"],
                            "future_unknown_old_mcm_d": legacy["bridge"]["extra_unplanned_risk_full_month_change_mcm_d"],
                            "future_unknown_new_mcm_d": alternative["extra_unplanned_risk_full_month_change_mcm_d"],
                            "selected_fields_old_mcm_d": legacy["bridge"]["proposed_field_revision_mcm_d"],
                            "selected_fields_new_mcm_d": alternative["proposed_field_revision_mcm_d"],
                            "drivers": alternative["main_drivers"], "complete": alternative["complete"]})
    by_stream = {row["node"]: row for row in accounting["streams"]}
    for node in nodes:
        own = by_stream.get(node["node"])
        node["accounting_v11"] = {"selected_for_mtd_subset": bool(own and own["joint_eligible"]),
                                  "full_month_replacement_compatible": node["node"] in ("Dvalin", "Ormen Lange", "Visund"),
                                  "timing": own["timing"] if own else None,
                                  "loss_attribution": own["effect_basis"] if own else "No new production contribution",
                                  "operationally_applied": False}
    return {"schema_version": "norway-maintenance-backend-v11", "research_only": True,
            "created_at": datetime.now(timezone.utc).isoformat(), "month": month, "as_of": snapshot["as_of"],
            "waterfall": waterfall,
            "maintenance": {"nodes": nodes, "streams": accounting["streams"], "notices": ledger,
                "prior_notice_effects_v9": v9["notice_ledger_v8_preserved"],
                "notice_benchmarks": v9["contract"]["notice_benchmarks"],
                "route_exit_items": v9["contract"]["route_exit_items"],
                "accounting": accounting, "physical_effects": effects, "rich_scenarios": scenarios,
                "network": {"retained": network, "intervals": network_intervals, "calculated": outcome},
                "routing_scenarios": v9["routing_scenarios"], "field_inventory": inputs["v8"]["field_inventory"],
                "infrastructure": inputs["v8"]["infrastructure"], "source_status": v9["contract"]["source_status"],
                "scope_evidence": inputs["v8"]["scope_evidence"], "assumptions": v9["assumptions_ledger"],
                "historical_evidence": {"v9": v9["evaluation"], "inherited": v9["inherited_evaluation"]},
                "capacity_unknown": capacity_unknown, "capacity_warnings": warnings},
            "v10_regression": {"exact_excluding_created_at": True, "actuals_cutoff": d["data_as_of"],
                "compatible_substitution_mcm_d": replay["substitution_subset"]["change_mcm_d"],
                "three_node_mtd_change_mcm_d": replay["mtd_subset"]["change_mcm_d"]},
            "workbook_accounting_preserved": previous["workbook_trace"],
            "full_month_compatible_substitution_preserved": previous["substitution_subset"],
            "matched_input_comparisons": comparisons,
            "future_month": future_month_account("2026-12", None, None),
            "future_month_limitation": "Pinned capture covers November only; no dated December baseline or schedule is supplied. No November losses extrapolated.",
            "input_provenance": {**previous["input_provenance"], V10.relative_to(ROOT).as_posix() + "/results.json": file_hash(V10 / "results.json"),
                                 V8.relative_to(ROOT).as_posix() + "/results.json": file_hash(V8 / "results.json")},
            "decision": {"complete_national_known_adjustment": False, "operational_replacement_ready": False,
                         "next": "Analyst review of conditional Oseberg/Troll MTD inclusion, rich-corridor attribution and export routing before operational adoption"}}


def tables(result):
    detail = result["maintenance"]
    return {"nodes": [{k:v for k,v in n.items() if k not in ("daily", "assumption_scenarios_v9", "routing_scenarios_v9")} for n in detail["nodes"]],
            "node-daily": [{"node": node["node"], **row} for node in detail["nodes"] for row in node["daily"]],
            "stream-accounting": [{k:v for k,v in row.items() if k not in ("daily_loss_mcm_d", "category_profiles", "notice_profiles")} for row in detail["streams"]],
            "stream-daily": [{"node": row["node"], "date": day, "loss_mcm_d": loss, "effect_basis": row["effect_basis"],
                              "joint_eligible": row["joint_eligible"], **{kind + "_loss_mcm_d": p[day] for kind,p in row["category_profiles"].items()}}
                             for row in detail["streams"] for day,loss in row["daily_loss_mcm_d"].items()],
            "notices": detail["notices"],
            "notice-daily": [{"node": row["node"], "notice_id": notice, "date": day, "attributed_loss_mcm_d": loss,
                              "joint_eligible": row["joint_eligible"]} for row in detail["streams"] for notice,profile in row["notice_profiles"].items() for day,loss in profile.items()],
            "physical-intervals": [{"node": name, **interval} for name,effect in detail["physical_effects"].items() for interval in effect["intervals"]],
            "network-intervals": detail["network"]["intervals"],
            "rich-scenarios": [{k:v for k,v in s.items() if k not in ("daily", "intervals")} for s in detail["rich_scenarios"]],
            "rich-daily": [{"node": s["node"], **d} for s in detail["rich_scenarios"] for d in s["daily"]],
            "routing-scenarios": [{k:v for k,v in r.items() if k != "daily"} for r in detail["routing_scenarios"]],
            "comparisons": result["matched_input_comparisons"], "waterfall": result["waterfall"]["waterfall_steps"],
            "unresolved": detail["accounting"]["unresolved"]}


def run(folder=OUTPUT):
    folder = prepare_output(folder)
    with patch.object(socket.socket, "connect", blocked_connection), patch.object(socket, "create_connection", blocked_connection):
        inputs = load_inputs()
        result = calculate(inputs)
    save_json(folder / "results.json", result)
    save_json(folder / "raw-snapshot.json", inputs["snapshot"])
    save_json(folder / "waterfall.json", result["waterfall"])
    for name, rows in tables(result).items():
        write_csv(folder / (name + ".csv"), rows)
    from norway.analysis.maintenance_backend_report import render
    render(folder)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    result = run(parser.parse_args().output)
    print({"waterfall": result["waterfall"]["planned_maintenance_effect_mcm_d"],
           "quantified_subset": result["waterfall"]["quantified_subset_adjustment_mcm_d"]})
