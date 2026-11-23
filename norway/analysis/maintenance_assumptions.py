"""Assumption-led v9 scenarios around the unchanged interval/physical engine."""
from copy import deepcopy
import math
import statistics

from norway.analysis.maintenance_assumptions_inputs import ALPHAS, REROUTING
from norway.analysis.maintenance_impact_reconciliation import frames, calendar_days
from norway.analysis.maintenance_shadow import period_change
from norway.analysis.maintenance_throughput import field_month_effects
from norway.analysis.maintenance_universe import compatible_scope, validate_universe_contract


def converted_effect(events, month, asset, dry_reference, alpha, *, ceiling=None, include_intervals=False):
    """One equation for all groups: inlet Q=alpha*dry Q and dry loss=inlet/alpha.

    A common positive-notice ceiling preserves v8's current envelope convention.
    The conditional conversion is the same in both directions, not an empirical
    yield, a field allocation or an independently verified production loss.
    """
    if not math.isfinite(alpha) or alpha <= 0:
        raise ValueError("Alpha must be finite and positive")
    if not math.isfinite(dry_reference) or dry_reference < 0:
        raise ValueError("Invalid marketed-gas capability")
    own = [event for event in events if event["asset"] == asset]
    if ceiling is None:
        ceilings = [event.get("absolute_reference_ceiling") or max(event["technical"].values())
                    for event in own if any(value > 0 for value in event["unavailable"].values())]
        if not ceilings:
            raise ValueError("No positive absolute-capacity ceiling")
        ceiling = max(ceilings)
    intervals, _ = frames(own, month, {asset: ceiling})
    inlet_q = alpha * dry_reference
    effect = field_month_effects(intervals, month, asset, ceiling, inlet_q,
                                compatible_scope("Assumed constant matched group rich/dry volume ratio; research only"),
                                include_intervals=include_intervals)
    daily = []
    for row in effect["daily"]:
        day_frames = [frame for frame in intervals if frame["day"] == row["date"]]
        before = sum(min(inlet_q, ceiling) * frame["weight"] for frame in day_frames)
        after = sum(min(inlet_q, frame["available"][asset]) * frame["weight"] for frame in day_frames)
        daily.append({
            "date": row["date"], "node": asset, "alpha": alpha,
            "dry_capability_mcm_d": dry_reference, "assumed_inlet_capability_mcm_d": inlet_q,
            "technical_reference_ceiling_mcm_d": ceiling,
            "available_inlet_capacity_mcm_d": sum(frame["available"][asset] * frame["weight"] for frame in day_frames),
            "inlet_without_maintenance_mcm_d": before, "inlet_with_maintenance_mcm_d": after,
            "inlet_loss_mcm_d": row["loss_mcm_d"], "marketed_equivalent_loss_mcm_d": row["loss_mcm_d"] / alpha,
            "unavailable_inlet_capacity_mcm_d": row["unavailable_capacity_mcm_d"],
            "restricted_fraction": row["restricted_fraction"], "binding_fraction": row["binding_fraction"],
            "binding_status": "binding" if row["binding_fraction"] > 1e-9 else
                              "non_binding" if row["restricted_fraction"] > 1e-9 else "no_restriction",
        })
    result = {
        "node": asset, "month": month, "alpha": alpha, "dry_capability_mcm_d": dry_reference,
        "assumed_inlet_capability_mcm_d": inlet_q, "technical_reference_ceiling_mcm_d": ceiling,
        "inlet_loss_mcm_d": effect["monthly_loss_mcm_d"],
        "marketed_equivalent_loss_mcm_d": effect["monthly_loss_mcm_d"] / alpha,
        "calendar_equivalent_inlet_loss_mcm": sum(row["inlet_loss_mcm_d"] for row in daily),
        "calendar_equivalent_marketed_loss_mcm": sum(row["marketed_equivalent_loss_mcm_d"] for row in daily),
        "restricted_day_equivalents": effect["restricted_day_equivalents"],
        "binding_day_equivalents": effect["binding_day_equivalents"],
        "non_binding_day_equivalents": effect["non_binding_day_equivalents"],
        "binding_status": "binding" if effect["binding_day_equivalents"] > 1e-9 else "non_binding",
        "inlet_notice_allocations_mcm_d": effect["notice_allocation_monthly_mcm_d"],
        "marketed_notice_allocations_mcm_d": {key:value / alpha for key,value in effect["notice_allocation_monthly_mcm_d"].items()},
        "monthly_unavailable_inlet_capacity_mcm_d": effect["monthly_unavailable_capacity_mcm_d"],
        "raw_fixed80_benchmark_mcm_d": 0.8 * effect["monthly_unavailable_capacity_mcm_d"],
        "assumed_dry_equivalent_fixed80_mcm_d": 0.8 * effect["monthly_unavailable_capacity_mcm_d"] / alpha,
        "quantity_role": "Assumption-based marketed-gas-equivalent node restriction; not verified production loss",
        "physical_production_loss_mcm_d": None, "aggregation_allowed": False,
        "operational_adjustment_eligible": False, "daily": daily,
    }
    if include_intervals:
        result["intervals"] = [dict(row, marketed_equivalent_loss_mcm_d=row["loss_mcm_d"] / alpha)
                               for row in effect["intervals"]]
    return result


def rich_scenarios(base, snapshot, events):
    scenarios, ledger, thresholds = [], [], []
    for group in base["rich_basis_diagnostics"]["groups"]:
        asset = group["asset"]
        reference = group["reference"]
        normal = reference["normal_throughput_mcm_d"]
        if normal is None:
            raise ValueError("V9 requires the accepted complete group reference")
        alpha_values = sorted(set(ALPHAS) | {state["rich_to_dry_binding_threshold"] for state in group["states"]})
        for state in group["states"]:
            thresholds.append({"node": asset, "dry_group_capability_mcm_d": normal, **state})
        for alpha in alpha_values:
            effect = converted_effect(events, snapshot["month"], asset, normal, alpha)
            effect.update({
                "scenario_id": f"{asset}:alpha={alpha:.12g}",
                "scenario_kind": "stress_grid" if alpha in ALPHAS else "binding_threshold",
                "is_primary": alpha == 1.0, "fields": reference["fields"],
                "reference": deepcopy(reference),
                "allocation_limit": "No cross-node sum: Asgard gas lift interacts with Tyrihans/Kristin; host/satellites occur once in each complete marketed group",
                "schedule_timing": period_change({row["date"]:row["marketed_equivalent_loss_mcm_d"] for row in effect["daily"]}, snapshot["as_of"]),
            })
            for day in effect["daily"]:
                day["scenario_id"] = effect["scenario_id"]
                day["scenario_kind"] = effect["scenario_kind"]
            scenarios.append(effect)
        ledger.append({
            "node": asset, "method_family": "matched_group_constant_volume_conversion",
            "alpha_primary": 1.0, "alpha_stress_grid": list(ALPHAS),
            "asset_specific_factor": None, "factor_evidence": "V8 found definitions but no independently supported numeric factor",
            "assumption": "Qin=alpha*Qdry; constant alpha for capability and constrained difference",
            "fields": reference["fields"], "reference": reference,
            "counterfactual": "min(alpha*Qdry,C); constrained=min(alpha*Qdry,A); dry loss=(counterfactual-constrained)/alpha",
            "thresholds": group["states"], "inlet_unit": "mcm/d rich standard-volume equivalent",
            "output_unit": "mcm/d marketed dry-gas equivalent, conditional on constant alpha",
            "cross_node_aggregation": "Unavailable; shared processing/routing and Asgard-Tyrihans gas-lift interaction unresolved",
            "workbook_treatment": "Existing deductions are comparators only; no calibration or additional deduction",
            "calibration_2026": False,
        })
    return scenarios, ledger, thresholds


def routing_scenarios(base):
    """Rerouting changes potential delivery loss, never the initial displacement."""
    scenarios = []
    for row in base["route_diagnostics"]["scenarios"]:
        for fraction in REROUTING:
            displaced = row["monthly_displaced_route_throughput_mcm_d"]
            daily = [{"date":day["date"], "node":"St Fergus",
                      "initial_displacement_mcm_d":day["loss_mcm_d"],
                      "rerouted_mcm_d":day["loss_mcm_d"] * fraction,
                      "potential_lost_deliveries_mcm_d":day["loss_mcm_d"] * (1-fraction),
                      "binding_fraction":day["binding_fraction"]}
                     for day in row["daily"]]
            identifier = f"St Fergus:{row['method']}:reroute={fraction:.2f}"
            for day in daily:
                day["scenario_id"] = identifier
            scenarios.append({
                "scenario_id":identifier, "node":"St Fergus", "month":base["month"],
                "reference_method":row["method"], "reference_mcm_d":row["normal_route_throughput_mcm_d"],
                "reference":deepcopy(base["route_diagnostics"]["reference"]),
                "rerouting_fraction":fraction, "initial_displacement_mcm_d":displaced,
                "rerouted_mcm_d":displaced*fraction, "potential_lost_deliveries_mcm_d":displaced*(1-fraction),
                "calendar_equivalent_lost_deliveries_mcm":sum(day["potential_lost_deliveries_mcm_d"] for day in daily),
                "physical_production_loss_mcm_d":None, "aggregation_allowed":False,
                "operational_adjustment_eligible":False, "daily":daily,
                "quantity_role":"Norwegian Vesterled routing scenario, not measured production loss",
                "assumptions":"One nonempty nomination alias represents the restricted stream; no mixing with FUKA/SEGAL; rerouting fraction is assumed, spare capacity unverified",
            })
    return scenarios


def estimation_rules(inventory):
    """Reusable family rules for all discovered points, including inactive nodes."""
    rules = {
        "production_entry": ("direct_production", "Strict annual marketed capability and same-basis node capacity through existing engine",
                             "Validated node scope, comparable units, complete reference and positive absolute schedule"),
        "rich_entry": ("matched_group_constant_volume_conversion", "Complete group; alpha grid; inlet equation then divide loss by alpha",
                       "Complete matched group, annual capability, explicit alpha and valid absolute capacity"),
        "production_hub": ("matched_group_constant_volume_conversion", "Complete non-duplicated host/feed group; explicit common-basis conversion",
                           "Host boundary, all connected feeds, alpha if needed; licence-only reference remains incomplete"),
        "shared_entry": ("matched_group_constant_volume_conversion", "Complete non-duplicated feed group through common physical envelope",
                        "Feed membership, common volume basis, joint routing and complete group reference"),
        "processing": ("surviving_feed_incremental", "Existing network engine: constrain surviving upstream feed; downstream incremental loss only",
                       "Matched surviving feeds, conversion/routing assumptions, joint schedule; no standalone-plus-upstream sum"),
        "exit": ("route_displacement", "Same-basis route nomination reference and capacity; displacement times (1-rerouting fraction)",
                 "Distinct Norwegian stream, route reference/capacity and rerouting grid; never automatically production"),
        "route_transfer": ("route_displacement", "Transfer constraint on surviving routed feed; preserve signed states and route alternatives",
                          "Direction, unique reference state, routed stream and alternatives; no second upstream deduction"),
        "import": ("signed_route_transfer", "Signed capacity change relative to an identified state; destination import is not new production",
                   "Direction, independent absolute ceiling and paired baseline; preserve parent/release identity"),
    }
    return [{"node":row["node"], "node_type":row["node_type"], "activity":row["activity"],
             "method_family":rules[row["node_type"]][0], "method":rules[row["node_type"]][1],
             "required_inputs":rules[row["node_type"]][2], "connected_fields":row["connected_fields"],
             "mapping_status":row["mapping_completeness"], "dependencies":row["dependencies"],
             "current_outage_inferred":False, "aggregation_allowed":False,
             "fixed80_policy":"Reserve heuristic only for existing defensible Dvalin mapping; otherwise benchmark",
             "current_treatment": "Existing physical estimate" if row["physical_loss_mcm_d"] is not None else
                                  "Assumption scenario" if row["activity"] == "positive_restriction" else
                                  "No positive captured restriction; method only, no invented loss"}
            for row in inventory]


def comparisons(base, rich, routes):
    rows = []
    for point in base["point_inventory"]:
        if not point["positive_notice_ids"]:
            continue
        own = [row for row in rich if row["node"] == point["node"]]
        grid = [row for row in own if row["scenario_kind"] == "stress_grid"]
        primary = next((row for row in grid if row["is_primary"]), None)
        excel = point["retained_workbook_assumptions"]
        excel_value = sum(row["effective_deduction_mcm_d"] for row in excel) if excel else None
        scenario = primary["marketed_equivalent_loss_mcm_d"] if primary else None
        comparison_value = point["physical_loss_mcm_d"] if point["physical_loss_mcm_d"] is not None else scenario
        route = [row for row in routes if row["node"] == point["node"]]
        rows.append({
            "node":point["node"], "positive_notices":len(point["positive_notice_ids"]),
            "existing_method":point["method"], "v8_physical_loss_mcm_d":point["physical_loss_mcm_d"],
            "primary_assumed_marketed_loss_mcm_d":scenario,
            "stress_min_marketed_loss_mcm_d":min((row["marketed_equivalent_loss_mcm_d"] for row in grid), default=None),
            "stress_max_marketed_loss_mcm_d":max((row["marketed_equivalent_loss_mcm_d"] for row in grid), default=None),
            "primary_inlet_loss_mcm_d":primary["inlet_loss_mcm_d"] if primary else None,
            "raw_fixed80_benchmark_mcm_d":point["fixed80_benchmark_mcm_d"],
            "primary_minus_raw_fixed80_mcm_d":scenario-point["fixed80_benchmark_mcm_d"] if scenario is not None else None,
            "estimate_or_scenario_minus_raw_fixed80_mcm_d":comparison_value-point["fixed80_benchmark_mcm_d"] if comparison_value is not None else None,
            "fixed80_comparison_limit":"For rich nodes raw fixed80 is inlet-basis; equality of volume bases holds only under alpha=1",
            "excel_deduction_mcm_d":excel_value, "excel_assumptions":excel,
            "excel_minus_primary_scenario_mcm_d":excel_value-scenario if excel_value is not None and scenario is not None else None,
            "excel_minus_estimate_or_scenario_mcm_d":excel_value-comparison_value if excel_value is not None and comparison_value is not None else None,
            "excel_comparison_compatible":point["excel_comparison_compatible"],
            "accounting_status":"Existing compatible deduction-only comparison" if point["excel_comparison_compatible"] else
                                "Scope/timing reconciliation required; difference is a comparator, not an adjustment",
            "route_min_potential_delivery_loss_mcm_d":min((row["potential_lost_deliveries_mcm_d"] for row in route), default=None),
            "route_max_potential_delivery_loss_mcm_d":max((row["potential_lost_deliveries_mcm_d"] for row in route), default=None),
            "aggregation_allowed":False, "operational_adjustment_eligible":False,
        })
    return rows


def extended_contract(base, rich, routes, coverage, rules):
    contract = deepcopy(base["contract"])
    contract["schema_version"] = "norway-maintenance-shadow-contract-v3-assumptions-research"
    contract["coverage_v8_preserved"] = deepcopy(contract["coverage"])
    contract["coverage_assumptions_v9"] = coverage
    rule_by_node = {row["node"]:row for row in rules}
    for node in contract["nodes"]:
        node["assumption_scenarios_v9"] = [deepcopy(row) for row in rich if row["node"] == node["node"]]
        node["routing_scenarios_v9"] = [deepcopy(row) for row in routes if row["node"] == node["node"]]
        node["estimation_rule_v9"] = rule_by_node[node["node"]]
    contract["execution"] = "Pinned v8 values plus separately labelled assumption/routing scenarios; no live consumer"
    validate_assumption_contract(contract, base["contract"])
    return contract


def validate_assumption_contract(contract, previous):
    if contract["schema_version"] != "norway-maintenance-shadow-contract-v3-assumptions-research":
        raise ValueError("Invalid experimental contract version")
    restored = deepcopy(contract)
    restored["schema_version"] = previous["schema_version"]
    restored["execution"] = previous["execution"]
    restored.pop("coverage_v8_preserved")
    restored.pop("coverage_assumptions_v9")
    for node in restored["nodes"]:
        for key in ("assumption_scenarios_v9", "routing_scenarios_v9", "estimation_rule_v9"):
            node.pop(key)
    if restored != previous:
        raise ValueError("V9 scenarios changed an existing v8 value or null")
    validate_universe_contract(restored)
    for node in contract["nodes"]:
        for row in node["assumption_scenarios_v9"]:
            if row["node"] != node["node"] or not math.isfinite(row["alpha"]) or row["alpha"] <= 0:
                raise ValueError("Invalid scenario node or conversion ratio")
            if [day["date"] for day in row["daily"]] != calendar_days(row["month"]):
                raise ValueError("Incomplete scenario calendar")
            if not math.isclose(row["inlet_loss_mcm_d"] / row["alpha"],
                                row["marketed_equivalent_loss_mcm_d"], abs_tol=1e-9):
                raise ValueError("Scenario conversion mismatch")
            for day in row["daily"]:
                if day["inlet_loss_mcm_d"] < 0 or not math.isclose(day["inlet_loss_mcm_d"] / row["alpha"],
                                                                 day["marketed_equivalent_loss_mcm_d"], abs_tol=1e-9):
                    raise ValueError("Invalid daily scenario conversion")
            if not math.isclose(statistics.mean(day["marketed_equivalent_loss_mcm_d"] for day in row["daily"]),
                                row["marketed_equivalent_loss_mcm_d"], abs_tol=1e-9):
                raise ValueError("Scenario daily/monthly mismatch")
            if row["physical_production_loss_mcm_d"] is not None or row["aggregation_allowed"] or row["operational_adjustment_eligible"]:
                raise ValueError("Assumed node effect promoted to physical or aggregate")
        for row in node["routing_scenarios_v9"]:
            if row["node"] != node["node"] or not 0 <= row["rerouting_fraction"] <= 1:
                raise ValueError("Invalid route scenario identity or fraction")
            if [day["date"] for day in row["daily"]] != calendar_days(row["month"]):
                raise ValueError("Incomplete routing calendar")
            if row["physical_production_loss_mcm_d"] is not None or row["aggregation_allowed"] or row["operational_adjustment_eligible"]:
                raise ValueError("Routing risk promoted to production or aggregate")
            for value in [row, *row["daily"]]:
                if not math.isclose(value["potential_lost_deliveries_mcm_d"],
                                    value["initial_displacement_mcm_d"] * (1 - row["rerouting_fraction"]), abs_tol=1e-9):
                    raise ValueError("Routing assumption mismatch")
            if not math.isclose(row["potential_lost_deliveries_mcm_d"],
                                statistics.mean(day["potential_lost_deliveries_mcm_d"] for day in row["daily"]), abs_tol=1e-9):
                raise ValueError("Route daily/monthly mismatch")
    return contract
