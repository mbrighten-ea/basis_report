"""V10 pinned forecast-accounting experiment; offline and without live writes."""
import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import socket
import statistics
from unittest.mock import patch
from zoneinfo import ZoneInfo

from norway import production, forecast, maintenance_forecast
from norway.formulas import evaluate, tree
from norway.workbooks import cell
from norway.analysis.maintenance_accounting import (
    timing_account, substitution_account, select_disjoint, remaining_substitution,
)
from norway.analysis.maintenance_accounting_inputs import (
    OUTPUT, DIRECT_FIELDS, load_inputs, workbook_trace,
)
from norway.analysis.maintenance_assumptions_inputs import prepare_output
from norway.analysis.maintenance_shadow_inputs import ROOT, read_json, save_json
from norway.analysis.maintenance_tiers_research import blocked_connection, write_csv


def condensed_bridge(result):
    """Keep the existing engine's values and unknown states verbatim."""
    keys = ("review_method", "current_deviation_mcm_d", "planned_maintenance_effect_mcm_d",
            "extra_unplanned_risk_full_month_change_mcm_d", "remaining_difference_mcm_d",
            "proposed_field_revision_mcm_d", "unexplained_residual_mcm_d", "complete",
            "unresolved_components", "known_incremental_production_change_mcm_d", "waterfall_steps",
            "known_event_daily_change_mcm_d", "maintenance_production_assumption")
    return {**{key: result.get(key) for key in keys}, "outlook": result["scenario_outlook"]}


def replay_saved_bundle(bundle):
    d = bundle["production"]["diagnostics"]
    selected = bundle["maintenance"]["selected_scenario"]
    controls = selected.get("controls", selected["standard"]["controls"])
    result = forecast.monthly_review(
        d, bundle["production"]["daily_comparison"], bundle["production"].get("operating_assumptions", {}),
        bundle["maintenance"]["selected_forecast"]["new_unplanned"], controls,
        field_revision_mcm_d=bundle.get("current_simulation", {}).get("gassco_change_mcm_d", 0.),
        site_impact=bundle["maintenance"].get("site_impact"))
    expected = bundle["forecast_discrepancy_bridge"]
    keys = ("current_deviation_mcm_d", "planned_maintenance_effect_mcm_d",
            "extra_unplanned_risk_full_month_change_mcm_d", "remaining_difference_mcm_d",
            "proposed_field_revision_mcm_d", "unexplained_residual_mcm_d", "complete")
    differences = {key: [expected.get(key), result.get(key)] for key in keys
                   if expected.get(key) != result.get(key)}
    if differences:
        raise ValueError("Saved dashboard numeric replay differs: " + str(differences))
    return {"diagnostics": d, "numeric_bridge_exact": True, "bridge": condensed_bridge(result),
            "run_id": bundle["run_id"], "registration_id": bundle["registration_id"],
            "selected_changes": bundle.get("current_simulation", {}).get("changes", []),
            "status": "Frozen evidence, not an updated forecast"}


def baseline_review(inputs, diagnostics, profile=None):
    # Use saved samples only through the established horizon gate. The 11-day
    # prior risk is never rolled forward to the 15-day observation cutoff.
    evidence = inputs["old_export"]["maintenance"]
    capacity = maintenance_forecast.assessment(evidence, diagnostics)["new_unplanned"]
    standard = forecast.standard_maintenance(evidence, diagnostics, capacity)
    sites = {"production_impact_quantified": False}
    if profile is not None:
        sites["quantified_daily_production_loss_mcm_d"] = profile
        sites["quantified_operating_sites"] = list(DIRECT_FIELDS)
    result = forecast.monthly_review(diagnostics, inputs["actuals"]["observations"], {}, capacity,
                                     standard["controls"], site_impact=sites)
    return {"bridge": condensed_bridge(result), "standard": standard,
            "capacity_forecast": {key: value for key, value in capacity.items() if key not in ("samples", "backtest")},
            "saved_history_source": "Pinned older dashboard export; only exactly matching horizons are eligible",
            "saved_history_samples": len(evidence["forecast_history"]["samples"])}


def net_with_deduction(book, path, deduction):
    """Replace one cell in the real net formula; freeze all other precedents."""
    address = path["deduction_cell"].rsplit("!", 1)[1]
    return evaluate(tree(path["net_formula"]), lambda sheet, target:
                    deduction if sheet == production.SHEET and target == address
                    else cell(book, sheet, target), production.SHEET)


def direct_substitutions(inputs, trace):
    book, row = inputs["book"], trace["row"]
    nodes = {node["node"]: node for node in inputs["v9"]["contract"]["nodes"]}
    deductions = {record["field"]: record for record in trace["field_deductions"]}
    coefficients = {row["column"]: row["national_coefficient"] for row in trace["components"]}
    records, overrides = [], {}
    for node, field in DIRECT_FIELDS.items():
        path = deductions[field]
        source = nodes[node]
        if not path["verified"] or not source["excel_comparison"]["compatible"]:
            raise ValueError("Previously comparable field path is no longer reproduced")
        proposed_loss = source["monthly"]["physical_loss_mcm_d"]
        replacement_deduction = proposed_loss + path["manual_offset_mcm_d"]
        new_net = net_with_deduction(book, path, replacement_deduction)
        record = substitution_account(trace["forecast_mcm_d"], path["net_forecast_mcm_d"], new_net,
                                      coefficients[path["column"]], compatible=True,
                                      reason="Existing compatible research scope; exact workbook net formula and aggregate, gross/manual terms frozen")
        national = production.downstream(book, row, {path["column"] + str(row): new_net}, include_publication=False)
        if abs(national["HN" + str(row)] - record["hypothetical_forecast_mcm_d"]) > 1e-9:
            raise ValueError("Substitution did not reproduce exact national aggregate")
        overrides[path["column"] + str(row)] = new_net
        record.update(node=node, field=field, old_deduction_mcm_d=path["effective_deduction_mcm_d"],
                      assessment_status=source["assessment_status"],
                      proposed_loss_mcm_d=proposed_loss, replacement_deduction_mcm_d=replacement_deduction,
                      net_cell=path["net_cell"], deduction_cell=path["deduction_cell"], source_cell=path["source_cell"],
                      gross_mcm_d=path["gross_mcm_d"], manual_offset_mcm_d=path["manual_offset_mcm_d"],
                      physical_capability_reference_mcm_d=source["normal_throughput_mcm_d"],
                      counterfactual_warning="Operating capability differs from the frozen Excel gross forecast; only the loss input is substituted")
        records.append(record)
    joint = production.downstream(book, row, overrides, include_publication=False)
    selection = select_disjoint([
        {"node": r["node"], "accounting_basis": "full_month_substitution", "quantity_role": "production",
         "joint_accounting_eligible": True, "stream_ids": [r["field"]], "change_mcm_d": r["forecast_change_mcm_d"]}
        for r in records], "full_month_substitution")
    if abs(joint["HN" + str(row)] - trace["forecast_mcm_d"] - selection["change_mcm_d"]) > 1e-8:
        raise ValueError("Joint substitution fails additivity on the reviewed field subset")
    selection.update(original_forecast_mcm_d=trace["forecast_mcm_d"],
                     hypothetical_forecast_mcm_d=joint["HN" + str(row)],
                     recalculated_aggregates=joint, workbook_unchanged=True,
                     remaining_period_timing_adjustment_applied=False)
    return records, selection


def node_ledger(inputs, trace, observed_dates, substitutions):
    paths = {row["field"]: row for row in trace["field_deductions"]}
    profiles = inputs["snapshot"]["workbook"]["maintenance_profiles"]["records"]
    substitute = {row["node"]: row for row in substitutions}
    result = []
    for node in inputs["v9"]["contract"]["nodes"]:
        name = node["node"]
        point = node["scope_review_v8"]
        physical = {day["date"]: day["physical_loss_mcm_d"] for day in node["daily"]}
        timing = timing_account(physical, inputs["v9"]["month"], observed_dates)
        if name == "Nyhamna":
            physical = {day["date"]: day["incremental_plant_loss_mcm_d"]
                        for day in inputs["v9"]["contract"]["network"]["daily"]}
            timing = timing_account(physical, inputs["v9"]["month"], observed_dates)
        old_paths = [paths[row["field"]] for row in point["retained_workbook_assumptions"] if row["field"] in paths]
        embedded = []
        for path in old_paths:
            saved = next((value for value in profiles.values()
                          if value["sid"].lower().endswith(path["source_sid"].rsplit("\\", 1)[-1].lower())), None)
            old_profile = saved["points"] if saved else None
            daily_clipping = None
            if old_profile is not None and name in DIRECT_FIELDS:
                daily_net = statistics.mean(net_with_deduction(inputs["book"], path, value + path["manual_offset_mcm_d"])
                                            for value in old_profile.values())
                daily_clipping = {"mean_daily_net_mcm_d": daily_net,
                                  "workbook_monthly_net_mcm_d": path["net_forecast_mcm_d"],
                                  "difference_mcm_d": daily_net - path["net_forecast_mcm_d"],
                                  "role": "Frozen monthly gross evaluated at saved daily deduction inputs; not an authoritative daily forecast"}
            embedded.append({"field": path["field"], "deduction_cell": path["deduction_cell"],
                             "source_cell": path["source_cell"], "net_cell": path["net_cell"],
                             "effective_deduction_mcm_d": path["effective_deduction_mcm_d"],
                             "source_sid": saved["sid"] if saved else None,
                             "daily_source_matches_monthly": bool(saved and abs(statistics.mean(old_profile.values()) - path["source_assumption_mcm_d"]) < 1e-8),
                             "profile_role": "Workbook deduction input, not an independently measured daily production loss",
                             "daily_clipping_diagnostic": daily_clipping,
                             "comparison_of_accounting_bases": remaining_substitution(old_profile, physical, inputs["v9"]["month"], observed_dates)
                             if name in DIRECT_FIELDS else None})
        if name in DIRECT_FIELDS:
            reason = "Compatible field loss substitution; observed-MTD timing is a separate alternative"
            treatment = "compatible_replacement"
        elif name in ("Åsgard", "Kristin", "Njord"):
            reason = "V9 scenario is a complete host/satellite group on assumed rich/dry basis; no validated allocation to workbook licence deductions"
            treatment = "standalone_group_scenario_only"
        elif name == "Oseberg":
            reason = "Conditional Oseberg/Tune/Sør/Øst group does not establish a replacement for the workbook Oseberg licence deduction"
            treatment = "incomparable_group"
        elif name == "Troll":
            reason = "Maintenance enters the existing Troll regression; physical node loss cannot replace its input as an independent deduction"
            treatment = "retain_regression"
        elif name == "Nyhamna":
            reason = "Use only incremental plant loss after Ormen Lange/Dvalin/Aasta surviving feed; standalone and upstream effects cannot be added"
            treatment = "incremental_downstream_only"
        elif point["node_type"] in ("exit", "shared_entry", "import"):
            reason = "Route/transfer capacity is not a directly attributable upstream production loss"
            treatment = "route_or_transfer_only"
        else:
            reason = point["reason"]
            treatment = "retain_existing_forecast_no_new_replacement"
        result.append({"node": name, "active_positive": node["active"], "notice_ids": node["notice_ids"],
                       "connected_fields": node["connected_fields"], "dependencies": node["dependencies"],
                       "connected_workbook_components": [component for component in trace["components"]
                                                         if component["field"] in node["connected_fields"]],
                       "node_type": point["node_type"], "volume_basis": node["volume_basis"],
                       "quantity_role": "route_or_transfer" if point["node_type"] in ("exit", "shared_entry", "import") else "production",
                       "effect_basis": "incremental_downstream" if name == "Nyhamna" else "standalone_node",
                       "physical_method": node["method"], "forecast_treatment": treatment,
                       "assessment_status": node["assessment_status"],
                       "replacement_compatible": name in DIRECT_FIELDS, "reason": reason,
                       "existing_paths": embedded, "physical_timing_at_actual_cutoff": timing,
                       "v9_calendar_cutoff_delta_mcm_d": node["monthly"]["delta_known_mcm_d"],
                       "substitution": substitute.get(name),
                       "selected_for_joint_mtd_subset": name in DIRECT_FIELDS,
                       "source_date_assumption": "Schedule uses Oslo calendar dates; actuals use accepted daily labels with unverified physical gas-day convention",
                       "daily_profile": physical, "national_total_eligible": False})
    return result


def notice_accounting(inputs, nodes, cutoff):
    by_node = {row["node"]: row for row in nodes}
    result = []
    # A notice can straddle a day; keep UTC interval endpoints rather than
    # pretending its whole value was realised on the publication date.
    boundary = datetime.fromisoformat(cutoff).replace(tzinfo=ZoneInfo("Europe/Oslo")) + timedelta(days=1)
    for original in inputs["v9"]["notice_ledger_v8_preserved"]:
        node = by_node[original["asset"]]
        start = datetime.fromisoformat(original["start_utc"])
        end = datetime.fromisoformat(original["end_exclusive_utc"])
        result.append({**original, "existing_forecast_treatment": node["forecast_treatment"],
                       "workbook_paths": node["existing_paths"], "production_volume_basis": node["volume_basis"],
                       "overlaps_observed_dates": start < boundary and end > datetime.fromisoformat(inputs["v9"]["month"] + "-01").replace(tzinfo=ZoneInfo("Europe/Oslo")),
                       "overlaps_remaining_dates": end > boundary,
                       "mtd_inclusion": "Realised conditions are already in observed aggregate; individual event loss is modelled, not independently observed",
                       "replacement_compatible": node["replacement_compatible"],
                       "double_counting_rule": "Use merged asset profile once; notice standalone/attributed losses are not additional deductions"})
    return result


def calculate(inputs):
    trace = workbook_trace(inputs["book"], inputs["v9"]["month"])
    actuals = inputs["actuals"]
    observed_dates = [day["date"] for day in actuals["observations"]]
    actual_rate = statistics.mean(day["actual_mcm_d"] for day in actuals["observations"])
    d = production.diagnostics(trace["forecast_mcm_d"], actual_rate, inputs["v9"]["month"], observed_dates)
    original = baseline_review(inputs, d)
    substitutions, substitution_subset = direct_substitutions(inputs, trace)
    nodes = node_ledger(inputs, trace, observed_dates, substitutions)
    selected = [row for row in nodes if row["selected_for_joint_mtd_subset"]]
    selection = select_disjoint([
        {"node": row["node"], "accounting_basis": "observed_mtd", "quantity_role": "production",
         "joint_accounting_eligible": True, "stream_ids": row["connected_fields"],
         "change_mcm_d": row["physical_timing_at_actual_cutoff"]["delta_known_mcm_d"]}
        for row in selected], "observed_mtd")
    network = inputs["v9"]["contract"]["network"]
    if not network["daily"] or any(row["incremental_plant_loss_mcm_d"] != 0 for row in network["daily"]):
        raise ValueError("Revisit joint accounting: an incremental Nyhamna restriction is present or unknown")
    # Selected upstream streams are distinct. Their shared Nyhamna plant has
    # zero incremental loss under the retained conditional feed mapping. No
    # downstream plant or export effect is added to this bounded subset.
    joint_profile = {day: sum(row["daily_profile"][day] for row in selected) for day in observed_dates + d_dates(d)}
    alternative = baseline_review(inputs, d, joint_profile)
    delta = alternative["bridge"]["planned_maintenance_effect_mcm_d"]
    if abs(delta - selection["change_mcm_d"]) > 1e-9:
        raise ValueError("MTD timing and existing forecast engine disagree")
    selection.update(monthly_before_future_unplanned_mcm_d=actual_rate + delta,
                     difference_from_workbook_before_future_unplanned_mcm_d=actual_rate + delta - trace["forecast_mcm_d"],
                     forecast_change_relative_to_current_mtd_review_mcm_d=delta - original["bridge"]["planned_maintenance_effect_mcm_d"],
                     complete_adjusted_forecast_mcm_d=alternative["bridge"]["outlook"]["expected_month_end_mcm_d"],
                     complete_adjustment_target_mcm_d=alternative["bridge"]["remaining_difference_mcm_d"],
                     joint_daily_loss_mcm_d=joint_profile,
                     overlap_evidence="Distinct Dvalin/Ormen Lange/Visund streams; conditional incremental Nyhamna loss is zero; no active Kollsnes notice or exit effect added",
                     full_month_substitution_applied=False,
                     other_known_maintenance="Retained/excluded risks; this subset is not a complete national maintenance outlook")
    scenarios = []
    for row in inputs["v9"]["rich_scenarios"]:
        profile = {day["date"]: day["marketed_equivalent_loss_mcm_d"] for day in row["daily"]}
        timing = timing_account(profile, inputs["v9"]["month"], observed_dates)
        scenarios.append({"node": row["node"], "scenario_id": row["scenario_id"], "alpha": row["alpha"],
                          "scenario_kind": row["scenario_kind"], "is_primary": row["is_primary"], "fields": row["fields"],
                          "monthly_assumed_loss_mcm_d": row["marketed_equivalent_loss_mcm_d"],
                          "physical_loss_mcm_d": None, "timing": timing,
                          "v9_calendar_timing": row["schedule_timing"],
                          "standalone_mtd_continuation_before_unplanned_mcm_d": actual_rate + timing["delta_known_mcm_d"],
                          "like_for_like_workbook_change_mcm_d": None,
                          "joint_subset_eligible": False, "added_to_national_result": False,
                          "reason": "One assumed complete-group change at a time; no licence allocation or cross-node gas-lift/routing addition",
                          "daily_profile": profile})
    return {"version": "norway-maintenance-accounting-v10", "research_only": True,
            "month": inputs["v9"]["month"], "maintenance_analysis_as_of": inputs["v9"]["as_of"],
            "created_at": datetime.now(timezone.utc).isoformat(),
            "workbook_trace": trace, "workbook_sources": inputs["workbook_sources"],
            "frozen_current_dashboard": replay_saved_bundle(inputs["frozen_bundle"]),
            "older_dashboard_replay": replay_saved_bundle(inputs["old_export"]),
            "tracking_observations_pinned_workbook": inputs["tracking"], "actuals_snapshot": actuals,
            "diagnostics_at_actual_cutoff": d, "current_cutoff_reference_review": original,
            "substitutions": substitutions, "substitution_subset": substitution_subset,
            "node_ledger": nodes, "notice_ledger": notice_accounting(inputs, nodes, d["data_as_of"]),
            "mtd_subset": selection, "mtd_alternative_existing_engine": alternative,
            "rich_scenario_accounting": scenarios, "routing_scenarios_preserved": inputs["v9"]["routing_scenarios"],
            "network_preserved": network, "source_status_preserved": inputs["v9"]["contract"]["source_status"],
            "input_provenance": inputs["provenance"],
            "decision": {"operational_adoption": False, "national_total_loss_mcm_d": None,
                         "complete_current_cutoff_forecast_mcm_d": None,
                         "unplanned_blocker": "No saved matching 15-remaining-day future-unplanned sample; prior 19-day risk cannot be reused",
                         "next": "Review the bounded accounting contract and scenario scopes; obtain matching-cutoff unplanned evidence before a complete read-only forecast shadow"}}


def d_dates(diagnostics):
    cutoff = datetime.fromisoformat(diagnostics["data_as_of"])
    return [(cutoff + timedelta(days=offset + 1)).date().isoformat()
            for offset in range(diagnostics["remaining_days"])]


def day_notice_ids(ledger, node, day):
    """Lineage by actual interval intersection, including DST/partial dates."""
    start = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo("Europe/Oslo"))
    end = start + timedelta(days=1)
    return [notice["event_id"] for notice in ledger if notice["asset"] == node
            and datetime.fromisoformat(notice["start_utc"]) < end
            and datetime.fromisoformat(notice["end_exclusive_utc"]) > start]


def tables(result):
    return {"accounting-ledger": [{key: value for key, value in row.items() if key != "daily_profile"}
                                   for row in result["node_ledger"]],
            "notice-accounting": result["notice_ledger"],
            "substitution-comparison": result["substitutions"],
            "daily-accounting": [{"node": row["node"], "date": day, "physical_loss_mcm_d": value,
                                   "unit": "daily-average mcm/d", "effect_basis": row["effect_basis"],
                                   "notice_ids": day_notice_ids(result["notice_ledger"], row["node"], day),
                                   "in_observed_mtd": day <= result["diagnostics_at_actual_cutoff"]["data_as_of"],
                                   "selected_for_joint_mtd_subset": row["selected_for_joint_mtd_subset"],
                                   "production_change_from_mtd_mcm_d":
                                       (row["physical_timing_at_actual_cutoff"]["daily_remaining_change_mcm_d"] or {}).get(day)}
                                  for row in result["node_ledger"] for day, value in row["daily_profile"].items()],
            "rich-scenario-accounting": [{key: value for key, value in row.items() if key != "daily_profile"}
                                          for row in result["rich_scenario_accounting"]],
            "rich-scenario-daily": [{"node": row["node"], "scenario_id": row["scenario_id"], "alpha": row["alpha"],
                                      "date": day, "assumed_marketed_loss_mcm_d": loss}
                                     for row in result["rich_scenario_accounting"] for day, loss in row["daily_profile"].items()],
            "observations": result["actuals_snapshot"]["observations"],
            "workbook-components": result["workbook_trace"]["components"]}


def run(folder=OUTPUT):
    folder = prepare_output(folder)
    with patch.object(socket.socket, "connect", blocked_connection), patch.object(socket, "create_connection", blocked_connection):
        result = calculate(load_inputs())
    save_json(folder / "results.json", result)
    for name, rows in tables(result).items():
        write_csv(folder / (name + ".csv"), rows)
    from norway.analysis.maintenance_accounting_report import render
    render(folder)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    result = run(parser.parse_args().output)
    print({"substitution": result["substitution_subset"]["hypothetical_forecast_mcm_d"],
           "mtd_before_unplanned": result["mtd_subset"]["monthly_before_future_unplanned_mcm_d"]})
