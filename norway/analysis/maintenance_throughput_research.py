"""Run the predefined, offline v3 comparison on pinned pre-2026 evidence."""
from __future__ import annotations

import calendar
from collections import Counter
import csv
import json
import math

from norway.analysis.maintenance_throughput import (
    error_statistics, field_month_effects, normal_throughput, preceding_months,
)
from norway.analysis.maintenance_throughput_inputs import (
    OUTPUT, PILOT, ROOT, V2, preserve_inputs, read_json, write_json,
)
from norway.analysis.maintenance_impact_reconciliation import anomaly_audit, frames, month_touched


METHODS = ("persistence", "fixed80", "rolling_max", "p90")
SCOPES = {
    "Visund": {
        "fields": ["VISUND"], "compatible": True, "status": "Conditional v2 field/node correspondence",
        "production_unit": "mcm/d", "capacity_unit": "mcm/d",
        "explanation": "Continue the v2 single-field marketed-gas/node assumption; exact node scope and Kollsnes effects remain unverified.",
    },
    "Oseberg": {
        "fields": ["OSEBERG", "OSEBERG SØR", "OSEBERG ØST", "TUNE"],
        "compatible": True, "status": "Conditional marketed-equivalent entry-group proxy",
        "production_unit": "mcm/d", "capacity_unit": "mcm/d",
        "explanation": "Sum marketed gas for the Oseberg field-centre feeds. Tune gas is injected with corresponding Oseberg sales-gas export rights. Assume allocated marketed volumes represent the common export node; not measured node flow.",
    },
    "Åsgard": {
        "fields": ["ÅSGARD"], "compatible": False, "status": "Physical impact not assessed",
        "production_unit": "mcm/d", "capacity_unit": "mcm/d",
        "explanation": "The entry node includes satellite gas, and Åsgard Transport carries rich gas to Kårstø while NPD measures marketed gas. A dated node feed/basis reconciliation is absent; field-only throughput is not substituted.",
    },
}

PROTOCOL = {
    "purpose": "Compare achievable-throughput candidates on known-maintenance monthly changes beyond Visund without live integration",
    "candidate_selection": "Predefined: maximum and linearly interpolated P90 of exactly six monthly observations preceding target-month start; no fitted parameters",
    "targets": "2024-01 through 2025-12",
    "forecast_origin": "Nominal first day of target month; six preceding observation months. Publication lags/vintages are not reconstructed, so this is a retrospective conditional comparison.",
    "outcome": "Monthly marketed gas rate; Oseberg uses the explicitly declared four-field entry-group proxy, not OSEBERG licence output alone",
    "prediction": "Previous monthly observed rate + previous-month maintenance loss minus target-month maintenance loss, using the same origin-specific Q and common C for both months",
    "methods": list(METHODS),
    "v2_exclusions_retained": ["Signed recovery or unresolved capacity semantics touching origin/reference or target month", "No notified ceiling in either month", "Monthly ceilings differ by over 5% when both are present", "Rolling six-month maximum exceeds pair ceiling: exclude for ALL methods, including P90"],
    "additional_scope_rule": "No physical score for incompatible scope; Åsgard is unassessed. No unsupported downstream allocation or national sum.",
    "quality": "Reuse unmodified site_impacts.triplets; no capacity signs, identities, units or source points repaired. Negative/nonfinite monthly marketed-gas observations remain excluded; any missing required month excludes its case.",
    "excel": "Historical scoring only with suitable historical forecast vintage; otherwise current gross values are descriptive only",
    "subsets": ["all eligible", "nonzero capacity change", "shutdown-heavy", "other eligible"],
    "shutdown_heavy_definition": "Target or reference rolling-max monthly loss at least half that origin's Q; diagnostic only",
    "influence": "Remove each scored pair in turn; record which prior observation sets Q and the max-to-second-highest gap",
    "holdout": "All numeric input conversion and scoring restricted to observation dates before 2026; no 2026 fitting/scoring",
    "selection_limit": "No winner chosen from this development sample for operational adoption; no window/threshold/exclusion tuning",
}

PRIMARY_SOURCES = [
    {"name": "Gassco publication principles", "url": "https://gassco.eu/wp-content/uploads/2023/04/principles-for-publication_rev-01.12.2020.pdf",
     "evidence": "Field notices refer to entry nodes that may include multiple licences. Capacity is not necessarily production: buffering and coordinated maintenance matter."},
    {"name": "Norwegian Petroleum: Oseberg", "url": "https://www.norskpetroleum.no/en/facts/field/oseberg/",
     "evidence": "Oseberg Sør, Oseberg Øst and Tune connect to the field centre; gas exports through Oseberg Gas Transport. Dedicated gas wells from 2023 imply a changing gas-offtake regime."},
    {"name": "Norwegian Petroleum: Oseberg Sør", "url": "https://www.norskpetroleum.no/en/facts/field/oseberg-sor/",
     "evidence": "Final gas processing at Oseberg field centre and gas export via Oseberg Gas Transport."},
    {"name": "Norwegian Petroleum: Tune", "url": "https://www.norskpetroleum.no/en/facts/field/tune/",
     "evidence": "Tune gas injected in Oseberg with equivalent sales-gas export rights; cyclical tail production restarted in 2024. Supports a marketed-equivalent group, not measured node flow."},
    {"name": "Equinor: Oseberg", "url": "https://www.equinor.com/energy/oseberg",
     "evidence": "Satellite processing, injection and export relationships support the bounded group assumption."},
    {"name": "Norwegian Petroleum: Åsgard", "url": "https://www.norskpetroleum.no/en/facts/field/asgard/",
     "evidence": "Mikkel and Morvin connect to Åsgard B; Trestakk to A. Export via Åsgard Transport to Kårstø. Compression and new feeds change operating scope."},
    {"name": "Norwegian Petroleum: Mikkel", "url": "https://www.norskpetroleum.no/en/facts/field/mikkel/",
     "evidence": "Rich gas travels to Kårstø for NGL separation before dry-gas export; marketed gas is not automatically compatible with rich-gas node capacity."},
]


def diagnostic_summary(evaluation):
    """Describe predefined scores and their influence without selecting a model."""
    summaries = {}
    for asset in SCOPES:
        rows = [row for row in evaluation["comparisons"] if row["asset"] == asset]
        exclusions = [row for row in evaluation["exclusions"] if row["asset"] == asset]
        reason_counts = Counter(reason.split(":")[0] for row in exclusions for reason in row["reasons"])
        influence = [row for row in evaluation["leave_one_pair_out"] if row["asset"] == asset]
        influence_ranges = {}
        for candidate in ("rolling_max", "p90"):
            differences = []
            for removed in rows:
                candidate_mae = next(row["MAE"] for row in influence if row["removed_target"] == removed["target"] and row["method"] == candidate)
                baseline_mae = next(row["MAE"] for row in influence if row["removed_target"] == removed["target"] and row["method"] == "fixed80")
                differences.append({"removed_target": removed["target"], "MAE_difference_from_fixed80": candidate_mae - baseline_mae})
            influence_ranges[candidate] = differences
        summaries[asset] = {
            "eligible": len(rows), "excluded": len(exclusions), "exclusion_reason_counts_nonexclusive": dict(reason_counts),
            "change_types": dict(Counter(row["change_type"] for row in rows)),
            "target_observation_above_ceiling": [row["target"] for row in rows if row["observed_target_to_notified_ceiling"] > 1 + 1e-9],
            "leave_one_pair_out_candidate_minus_fixed80_MAE": influence_ranges,
            "all_windows_have_catalogued_restrictions": bool(rows) and all(row["prior_six_months_with_catalogued_restrictions"] > 0 for row in rows),
        }
    return summaries


def canonical_asset(asset):
    return "Åsgard" if asset.endswith("sgard") else asset


def load_monthly_rates(records):
    """Validate the established marketed-gas definition before converting bcm."""
    rates = {}
    provenance = []
    excluded_observations = []
    for record in records:
        fields = record["fields"]
        name = fields["source_obj"]["discovery_field_name"]
        if fields.get("unit") != "bcm" or fields.get("frequency") != "monthly" or fields.get("energy_product") != "natural_gas":
            raise ValueError("Incompatible monthly production metadata: " + record["sid"])
        observations = {}
        for stamp, value in record["points"].items():
            if stamp[:4] >= "2026":
                continue
            month = stamp[:7]
            year, month_number = map(int, month.split("-"))
            if not math.isfinite(value) or value < 0:
                excluded_observations.append({"field": name, "sid": record["sid"], "month": month, "source_value_bcm": value,
                                              "reason": "Negative/nonfinite marketed accounting observation is not usable as nonnegative operating throughput; not repaired"})
                continue
            observations[month] = 1000 * value / calendar.monthrange(year, month_number)[1]
        rates[name] = observations
        provenance.append({"field": name, "sid": record["sid"], "source_unit": "bcm", "converted_unit": "mcm/d", "months": len(observations)})
    return rates, provenance, excluded_observations


def aggregate_fields(field_rates, names):
    """Require every constituent observation; never fill absent fields with zero."""
    if any(name not in field_rates for name in names):
        return {}
    common_months = set.intersection(*(set(field_rates[name]) for name in names))
    return {month: sum(field_rates[name][month] for name in names) for month in sorted(common_months)}


def write_table(name, rows):
    if not rows:
        return
    columns = list(dict.fromkeys(key for row in rows for key in row))
    with (OUTPUT / name).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value for key, value in row.items()})


def load_events():
    from norway.site_impacts import triplets

    captures = [read_json(PILOT / "historical-event-records.json"), read_json(OUTPUT / "additional-event-records.json")]
    events, anomalies, warnings = [], [], []
    for capture in captures:
        valid_events, source_warnings = triplets(capture["records"], capture["cutoff"])
        events.extend(valid_events)
        anomalies.extend(anomaly_audit(capture))
        warnings.extend(source_warnings)
    for event in events:
        event["asset"] = canonical_asset(event["asset"])
    for anomaly in anomalies:
        anomaly["asset"] = canonical_asset(anomaly["asset"])
        # The inherited label conflates a valid signed identity with an invalid
        # identity when recovery wording is absent. Preserve its gate and label,
        # but describe the unresolved signed semantics accurately in this run.
        anomaly["inherited_classification"] = anomaly["classification"]
        if anomaly["signed_identity_valid"] and anomaly["unavailable_range"][0] < 0 and "Unresolved" in anomaly["classification"]:
            anomaly["classification"] = "Signed negative unavailable capacity; relative recovery semantics unconfirmed"
    return events, anomalies, warnings


def evaluate(field_rates, events, anomalies):
    """Identical eligible pairs for all four methods; source gates precede scores."""
    comparisons, exclusions, examples, daily_rows, monthly_rows = [], [], [], [], []
    normal_rows = []
    frame_cache = {}

    def month_frames(asset, month, ceiling=None):
        key = (asset, month, ceiling)
        if key not in frame_cache:
            own_events = [event for event in events if event["asset"] == asset]
            explicit_ceiling = {asset: ceiling} if ceiling is not None else None
            frame_cache[key] = frames(own_events, month, explicit_ceiling)
        return frame_cache[key]

    for asset, scope in SCOPES.items():
        observations = aggregate_fields(field_rates, scope["fields"])
        for year in (2024, 2025):
            for month_number in range(1, 13):
                target = f"{year}-{month_number:02}"
                reference = preceding_months(target, 1)[0]
                reasons = []
                if not scope["compatible"]:
                    exclusions.append({"asset": asset, "target": target, "reference": reference, "reasons": [scope["explanation"]], "category": "Incompatible scope"})
                    continue
                try:
                    normals = {method: normal_throughput(observations, target, method) for method in ("rolling_max", "p90")}
                    if reference not in observations or target not in observations:
                        raise ValueError("Missing reference or target observation")
                except ValueError as error:
                    exclusions.append({"asset": asset, "target": target, "reference": reference, "reasons": [str(error)], "category": "Missing observations"})
                    continue
                affected = [anomaly["event_id"] for anomaly in anomalies if anomaly["asset"] == asset and any(month_touched(anomaly, month) for month in (reference, target))]
                if affected:
                    reasons.append("Signed recovery or invalid absolute capacity: " + ", ".join(affected))
                ceilings = [month_frames(asset, month)[1].get(asset) for month in (reference, target)]
                present_ceilings = [ceiling for ceiling in ceilings if ceiling is not None]
                if not present_ceilings:
                    reasons.append("No notified absolute ceiling within pair")
                elif len(present_ceilings) == 2 and min(present_ceilings) / max(present_ceilings) < 0.95:
                    reasons.append("Monthly notified ceilings differ by over 5%")
                normal_max = normals["rolling_max"]["normal_throughput_mcm_d"]
                if present_ceilings and normal_max > max(present_ceilings) + 1e-9:
                    reasons.append("Prior six-month maximum exceeds notified ceiling; v2 exclusion retained for every method")
                if reasons:
                    exclusions.append({"asset": asset, "target": target, "reference": reference, "reasons": reasons, "category": "v2 quality gate", "ceilings": ceilings, "normal_max_mcm_d": normal_max})
                    continue

                ceiling = max(present_ceilings)
                effects = {}
                for method, normal in normals.items():
                    effects[method] = {}
                    normal_rows.append({"asset": asset, "target": target, **normal})
                    for month in (reference, target):
                        intervals, _ = month_frames(asset, month, ceiling)
                        effect = field_month_effects(intervals, month, asset, ceiling, normal["normal_throughput_mcm_d"], scope)
                        effects[method][month] = effect
                        monthly_rows.append({"target_origin": target, "method": method,
                                             **{key: value for key, value in effect.items() if key not in ("daily", "examples")}})
                        daily_rows.extend({"asset": asset, "target_origin": target, "method": method, "effect_month": month, **day} for day in effect["daily"])
                        for kind, example in effect["examples"].items():
                            examples.append({"target_origin": target, "effect_month": month, "method": method, "kind": kind, **example})
                reference_effect = effects["rolling_max"][reference]
                target_effect = effects["rolling_max"][target]
                capacity_change = reference_effect["monthly_unavailable_capacity_mcm_d"] - target_effect["monthly_unavailable_capacity_mcm_d"]
                deltas = {"persistence": 0.0, "fixed80": 0.8 * capacity_change}
                for method in ("rolling_max", "p90"):
                    deltas[method] = effects[method][reference]["monthly_loss_mcm_d"] - effects[method][target]["monthly_loss_mcm_d"]
                prior_restricted = sum(month_frames(asset, month)[1].get(asset) is not None for month in normals["rolling_max"]["reference_months"])
                prior_anomalies = sorted({anomaly["event_id"] for anomaly in anomalies if anomaly["asset"] == asset and any(month_touched(anomaly, month) for month in normals["rolling_max"]["reference_months"])})
                row = {
                    "asset": asset, "scope_status": scope["status"], "target": target, "nominal_origin": target + "-01", "reference": reference,
                    "reference_observed_mcm_d": observations[reference], "target_observed_mcm_d": observations[target],
                    "technical_capacity_mcm_d": ceiling, "capacity_change_mcm_d": capacity_change,
                    "change_type": "recovery" if capacity_change > 1e-9 else "new/increased loss" if capacity_change < -1e-9 else "unchanged capacity loss",
                    "shutdown_heavy": max(reference_effect["monthly_loss_mcm_d"], target_effect["monthly_loss_mcm_d"]) >= 0.5 * normal_max,
                    "prior_six_months_with_catalogued_restrictions": prior_restricted,
                    "prior_six_month_anomaly_ids": prior_anomalies,
                    "observed_target_to_notified_ceiling": observations[target] / ceiling,
                }
                for method in METHODS:
                    prediction = observations[reference] + deltas[method]
                    row[method + "_change_mcm_d"] = deltas[method]
                    row[method + "_prediction_mcm_d"] = prediction
                    row[method + "_error_mcm_d"] = prediction - observations[target]
                for method in ("rolling_max", "p90"):
                    row[method + "_normal_mcm_d"] = normals[method]["normal_throughput_mcm_d"]
                    row[method + "_reference_loss_mcm_d"] = effects[method][reference]["monthly_loss_mcm_d"]
                    row[method + "_target_loss_mcm_d"] = effects[method][target]["monthly_loss_mcm_d"]
                    row[method + "_binding_day_equivalents"] = effects[method][target]["binding_day_equivalents"]
                    row[method + "_non_binding_day_equivalents"] = effects[method][target]["non_binding_day_equivalents"]
                comparisons.append(row)

    metrics, influence = [], []
    for asset in SCOPES:
        own = [row for row in comparisons if row["asset"] == asset]
        for subset in PROTOCOL["subsets"]:
            selected = [row for row in own if subset == "all eligible" or
                        subset == "nonzero capacity change" and abs(row["capacity_change_mcm_d"]) > 1e-9 or
                        subset == "shutdown-heavy" and row["shutdown_heavy"] or
                        subset == "other eligible" and not row["shutdown_heavy"]]
            for method in METHODS:
                metrics.append({"asset": asset, "subset": subset, "method": method, "unit": "mcm/d", **error_statistics([row[method + "_error_mcm_d"] for row in selected])})
        for removed in own:
            remaining = [row for row in own if row is not removed]
            for method in METHODS:
                influence.append({"asset": asset, "removed_target": removed["target"], "method": method, **error_statistics([row[method + "_error_mcm_d"] for row in remaining])})
    return {"comparisons": comparisons, "exclusions": exclusions, "metrics": metrics, "normal_proxies": normal_rows,
            "interval_examples": examples, "daily_effects": daily_rows, "monthly_effects": monthly_rows, "leave_one_pair_out": influence}


def workbook_comparison():
    workbook = read_json(PILOT / "workbook.json")
    digest = workbook["registration"]["sources"]["production"]["sha256"]
    book = read_json(ROOT / "outputs/norway_review/.state/parsed" / (digest + "-ooxml-1.json"))
    gross = []
    for field in workbook["deductions"]:
        name = field["field"]
        if name.upper() in ("VISUND", "OSEBERG") or name.upper().endswith("SGARD"):
            gross.append({"field": name, "gross_cell": field["gross_cell"], "gross_rate_mcm_d": field["gross_mcm_d"],
                          "status": "Current November 2026 forecast; descriptive only, not historical scoring"})
    regression = book["sheets"]["regression_Troll inputs"]
    troll = {address: regression.get(address) for address in ["I75", "C75", "D75", "E75", "L42", "L43", "L44"]}
    troll_labels = {address: regression.get(address) for address in ["E1", "K42", "K43", "K44"]}
    production = book["sheets"]["Production mcm_d"]
    troll_paths = {address: value for address, value in production.items() if address.endswith("466") and "regression_Troll" in str(value.get("formula"))}
    return {"registration": workbook["registration"], "gross": gross,
            "historical_excel_score": None, "historical_excel_exclusion": "No suitable pre-2026 forecast vintage established; current cached historical/model rows are not historical forecasts",
            "troll": {"cells": troll, "labels": troll_labels, "production_paths": troll_paths, "assessment": "Regression coefficients are workbook calibration, not a general physical gas-loss conversion; active formula and helpers preserved"}}


def run():
    preserve_inputs()
    write_json("evaluation-protocol.json", {**PROTOCOL, "scope_assumptions": SCOPES})
    additional_fields = read_json(OUTPUT / "pre2026-field-records.json")["records"]
    original_fields = read_json(PILOT / "monthly-field-actuals.json")["records"]
    # Preserve v2's observation vintage for its continuity check. Other fields
    # use the newly pinned pre-2026 capture, never target-dependent revisions.
    pinned_visund = next(record for record in original_fields if record["fields"]["source_obj"]["discovery_field_name"] == "VISUND")
    records = [record for record in additional_fields if record["fields"]["source_obj"]["discovery_field_name"] != "VISUND"] + [pinned_visund]
    field_rates, provenance, excluded_observations = load_monthly_rates(records)
    events, anomalies, warnings = load_events()
    evaluation = evaluate(field_rates, events, anomalies)
    old = read_json(V2 / "results.json")
    current_visund = [row for row in evaluation["comparisons"] if row["asset"] == "Visund"]
    old_visund = [row for row in old["evaluation"]["comparisons"] if row["asset"] == "Visund"]
    assert {row["target"] for row in current_visund} == {row["target"] for row in old_visund}
    for row in current_visund:
        previous = next(old_row for old_row in old_visund if old_row["target"] == row["target"])
        assert abs(row["rolling_max_error_mcm_d"] - previous["throughput_error"]) < 1e-9
    descriptive_normals = []
    for name, observations in field_rates.items():
        try:
            for method in ("rolling_max", "p90"):
                descriptive_normals.append({"field": name, **normal_throughput(observations, "2025-12", method), "status": "Descriptive licence-field rate, not automatically a node counterfactual"})
        except ValueError:
            pass
    result = {
        "version": "maintenance-throughput-v3", "stage": "Exploratory conditional retrospective comparison; no live integration",
        "protocol": PROTOCOL, "scope_assumptions": SCOPES, "unit": "mcm/d", "evaluation": evaluation,
        "diagnostics": diagnostic_summary(evaluation),
        "primary_sources": {"checked_date": "2026-11-16", "status": "Retrospective topology context, not historical-origin information", "sources": PRIMARY_SOURCES},
        "source_quality": {"anomalies": anomalies, "adapter_warnings": warnings},
        "monthly_field_rates_pre2026": field_rates, "production_provenance": provenance,
        "excluded_production_observations": excluded_observations,
        "descriptive_normals": descriptive_normals, "workbook": workbook_comparison(),
        "v2_continuity": {"same_eligible_visund_pairs": True, "same_rolling_max_errors": True, "central_selected_delta_unchanged": old["central"]["delta_known"]},
        "national_aggregate": None, "national_aggregate_reason": "Unverified downstream allocation and entry-group scope; field/node comparisons are not additive national adjustments",
    }
    write_json("results.json", result)
    for key in ["comparisons", "exclusions", "metrics", "normal_proxies", "interval_examples", "daily_effects", "monthly_effects", "leave_one_pair_out"]:
        write_table(key.replace("_", "-") + ".csv", evaluation[key])
    write_table("source-anomalies.csv", anomalies)
    print(json.dumps({"metrics": [row for row in evaluation["metrics"] if row["subset"] == "all eligible"], "exclusions": dict(Counter(row["asset"] for row in evaluation["exclusions"])), "anomalies": dict(Counter(row["asset"] for row in anomalies))}, indent=2))


if __name__ == "__main__":
    run()
