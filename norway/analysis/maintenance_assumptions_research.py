"""Offline v9 scenario runner. Does not import or modify any dashboard consumer."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import socket
from unittest.mock import patch

from norway.analysis.maintenance_assumptions import (
    rich_scenarios, routing_scenarios, estimation_rules, comparisons, extended_contract,
)
from norway.analysis.maintenance_assumptions_evaluation import evaluate
from norway.analysis.maintenance_assumptions_inputs import BASE, OUTPUT, HISTORICAL, PROTOCOL, prepare_output
from norway.analysis.maintenance_shadow import calculate_snapshot, capacity_events
from norway.analysis.maintenance_shadow_inputs import ROOT, read_json, save_json, file_hash
from norway.analysis.maintenance_tiers_research import write_csv, blocked_connection
from norway.analysis.maintenance_universe import rich_basis_diagnostics, route_scenarios


def coverage(base, rich, routes):
    inventory = base["point_inventory"]
    positive = [row for row in inventory if row["positive_notice_ids"]]
    physical = {row["node"] for row in positive if row["physical_loss_mcm_d"] is not None}
    assumed = {row["node"] for row in rich}
    routing = {row["node"] for row in routes}
    count = lambda nodes: sum(len(row["positive_notice_ids"]) for row in positive if row["node"] in nodes)
    result = {
        "universe_points":len(inventory), "active_points":len(positive), "positive_notices":25,
        "v8_physical_points":len(physical), "v9_preserved_physical_points":len(physical),
        "new_assumed_production_points":len(assumed), "new_routing_scenario_points":len(routing),
        "v9_production_estimate_or_scenario_points":len(physical | assumed),
        "v9_quantitatively_addressed_points":len(physical | assumed | routing),
        "v8_physical_notices":count(physical),
        "v9_production_estimate_or_scenario_notices":count(physical | assumed),
        "v9_routing_notices":count(routing), "v9_quantitatively_addressed_notices":count(physical | assumed | routing),
        "remaining_limitation_nodes":[row["node"] for row in positive if row["node"] not in physical | assumed | routing],
        "physical_point_estimates_gained":0, "assumption_based_points_gained":len(assumed),
        "national_additive_loss_mcm_d":None,
    }
    assert result["universe_points"] == 33 and result["active_points"] == 10
    assert result["v8_physical_notices"] == 17
    return result


def tables(result):
    monthly = [{key:value for key,value in row.items() if key not in ("daily", "reference")}
               for row in result["rich_scenarios"]]
    return {
        "node-scenarios-monthly":monthly,
        "node-scenarios-daily":[day for row in result["rich_scenarios"] for day in row["daily"]],
        "routing-scenarios-monthly":[{key:value for key,value in row.items() if key not in ("daily", "reference")}
                                     for row in result["routing_scenarios"]],
        "routing-scenarios-daily":[day for row in result["routing_scenarios"] for day in row["daily"]],
        "active-comparisons":result["active_comparisons"], "estimation-rules":result["estimation_rules"],
        "assumptions-ledger":result["assumptions_ledger"], "binding-thresholds":result["binding_thresholds"],
        "coverage-comparison":[
            {"measure":"Inventoried points", "v8":33, "v9":result["coverage"]["universe_points"]},
            {"measure":"Supported or conditional physical active points", "v8":6, "v9":result["coverage"]["v9_preserved_physical_points"]},
            {"measure":"Physical estimates plus assumed production active points", "v8":6, "v9":result["coverage"]["v9_production_estimate_or_scenario_points"]},
            {"measure":"Any numerical physical/assumption/routing active points", "v8":6, "v9":result["coverage"]["v9_quantitatively_addressed_points"]},
            {"measure":"Physical or assumed production positive notices", "v8":17, "v9":result["coverage"]["v9_production_estimate_or_scenario_notices"]},
            {"measure":"Any numerical physical/assumption/routing positive notices", "v8":17, "v9":result["coverage"]["v9_quantitatively_addressed_notices"]},
        ],
        "historical-comparisons":result["evaluation"]["comparisons"],
        "historical-metrics":result["evaluation"]["metrics"],
        "historical-exclusions":result["evaluation"]["exclusions"],
        "historical-eligibility":result["evaluation"]["eligibility"],
        "historical-influence":result["evaluation"]["leave_one_pair_out"],
    }


def run(folder=OUTPUT):
    folder = prepare_output(folder)
    base = read_json(BASE / "results.json")
    snapshot = read_json(BASE / "raw-snapshot.json")
    for name, digest in read_json(BASE / "manifest.json")["outputs"].items():
        if file_hash(BASE / name) != digest:
            raise ValueError("Preserved v8 output changed: " + name)
    if read_json(folder / "evaluation-protocol.json") != PROTOCOL:
        raise ValueError("Protocol differs from the version saved before historical scoring")
    with patch.object(socket.socket, "connect", blocked_connection), patch.object(socket, "create_connection", blocked_connection):
        calculation = calculate_snapshot(snapshot)
        if calculation != base["calculation"]:
            raise ValueError("Existing v8 physical calculation changed")
        events, ledger, unresolved, _ = capacity_events(snapshot)
        if any(asset in unresolved for asset in ("Åsgard", "Kristin", "Njord", "St Fergus")):
            raise ValueError("An unresolved current capacity state prevents this node scenario")
        if rich_basis_diagnostics(snapshot, events) != base["rich_basis_diagnostics"]:
            raise ValueError("Accepted group reference changed")
        if route_scenarios(snapshot, events, read_json(BASE / "st-fergus-route-observations.json")) != base["route_diagnostics"]:
            raise ValueError("Existing Vesterled calculation changed")
        rich, assumptions, thresholds = rich_scenarios(base, snapshot, events)
        routes = routing_scenarios(base)
        rules = estimation_rules(base["point_inventory"])
        counts = coverage(base, rich, routes)
        contract = extended_contract(base, rich, routes, counts, rules)
        evaluation = evaluate(folder)
    assumptions.append({
        "node":"St Fergus", "method_family":"route_displacement", "rerouting_fractions":[0.0, 0.5, 1.0],
        "reference":base["route_diagnostics"]["reference"],
        "assumption":"Apply Vesterled reference to matching restricted Norwegian stream; lost deliveries=displacement*(1-rerouting)",
        "quantity_role":"Route risk, not upstream production", "cross_node_aggregation":"Unavailable; do not add to Oseberg or upstream losses",
    })
    result = {
        "version":"norwegian-maintenance-assumptions-v9", "research_only":True,
        "created_at":datetime.now(timezone.utc).isoformat(), "month":base["month"], "as_of":base["as_of"],
        "protocol":PROTOCOL, "coverage":counts, "rich_scenarios":rich, "routing_scenarios":routes,
        "active_comparisons":comparisons(base, rich, routes), "estimation_rules":rules,
        "assumptions_ledger":assumptions, "binding_thresholds":thresholds,
        "point_inventory_v8_preserved":base["point_inventory"], "notice_ledger_v8_preserved":ledger,
        "contract":contract, "evaluation":evaluation,
        "inherited_evaluation":{"strict_v5":base["preserved_evaluation"],
                                "aasta_v8":{key:base["aasta_evaluation"][key] for key in ("metrics", "comparisons", "limitations")}},
        "baseline_reconciliation":{"v8_calculation_exact":True, "v8_contract_values_and_nulls_exact":True,
                                    "v8_results_sha256":file_hash(BASE / "results.json")},
        "input_provenance":{
            str(path.relative_to(ROOT)):file_hash(path) for path in [
                BASE / "results.json", BASE / "raw-snapshot.json", BASE / "manifest.json",
                BASE / "st-fergus-route-observations.json", HISTORICAL,
                folder / "historical-target-capacity.json", folder / "evaluation-protocol.json"]},
        "decision":{"operational_adoption":False, "forecast_adjustment_mcm_d":None,
                    "national_additive_loss_mcm_d":None,
                    "hypothesis":"Coverage tested separately from accuracy and stable accounting usefulness",
                    "next":"Review scenarios and non-overlapping stream/workbook accounting before any integration"},
    }
    save_json(folder / "results.json", result)
    save_json(folder / "dashboard-shadow.json", contract)
    for name, rows in tables(result).items():
        write_csv(folder / (name + ".csv"), rows)
    from norway.analysis.maintenance_assumptions_report import render
    render(folder)
    print({"coverage":counts, "new_historical_pairs":evaluation["new_cases"]}, flush=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    run(parser.parse_args().output)
