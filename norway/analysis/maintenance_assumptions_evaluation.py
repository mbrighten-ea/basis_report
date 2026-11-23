"""Predeclared 2024-2025 paired evaluation; no 2026 outcomes or factor search."""
from collections import Counter

from norway.analysis.maintenance_assumptions import converted_effect
from norway.analysis.maintenance_assumptions_inputs import BASE, HISTORICAL, ALPHAS
from norway.analysis.maintenance_impact_reconciliation import frames, anomaly_audit, month_touched
from norway.analysis.maintenance_shadow_inputs import read_json
from norway.analysis.maintenance_throughput import normal_throughput, preceding_months, error_statistics
from norway.analysis.maintenance_throughput_research import load_events, load_monthly_rates, aggregate_fields
from norway.analysis.maintenance_universe_scopes import RICH_GROUPS
from norway.site_impacts import triplets


def evaluate(folder):
    capture = read_json(folder / "historical-target-capacity.json")
    if capture["outcome"] != "success":
        raise ValueError("Historical target capture incomplete")
    if any(stamp[:4] >= "2026" for row in capture["records"] for stamp in row["points"]):
        raise ValueError("2026 outcome in evaluation capture")
    rates, provenance, invalid = load_monthly_rates(read_json(HISTORICAL)["records"])
    assert all(month < "2026" for observations in rates.values() for month in observations)
    events, anomalies, warnings = load_events()
    extra, extra_warnings = triplets(capture["records"], capture["retrieved_at"])
    events += extra
    anomalies += anomaly_audit(capture)
    comparisons, exclusions, eligibility = [], [], []
    cache = {}

    def effect(asset, month, ceiling, q, alpha):
        key = (asset, month, ceiling, q, alpha)
        if key not in cache:
            cache[key] = converted_effect(events, month, asset, q, alpha, ceiling=ceiling)
        return cache[key]

    def restricted(asset, months):
        return any(event["asset"] == asset and any(
            stamp.tz_convert("Europe/Oslo").strftime("%Y-%m") in months and value > 0
            for stamp, value in event["unavailable"].items()) for event in events)

    for asset, fields in RICH_GROUPS.items():
        observed = aggregate_fields(rates, fields)
        for target in [f"{year}-{month:02}" for year in (2024, 2025) for month in range(1, 13)]:
            prior = preceding_months(target, 1)[0]
            reasons = []
            try:
                annual = normal_throughput(observed, target, "p90", window_months=12)
                six_max = normal_throughput(observed, target, "rolling_max")["normal_throughput_mcm_d"]
                if target not in observed or prior not in observed:
                    raise ValueError("Missing target or preceding group observation")
            except ValueError as error:
                exclusions.append({"node":asset, "target":target, "prior":prior, "reasons":[str(error)]})
                continue
            months = (prior, target)
            own = [event for event in events if event["asset"] == asset]
            affected = [row["event_id"] for row in anomalies if row["asset"] == asset and
                        any(month_touched(row, month) for month in months)]
            if affected:
                reasons.append("Unresolved signed/invalid own capacity: " + ", ".join(affected))
            ceilings = [frames(own, month)[1].get(asset) for month in months]
            present = [value for value in ceilings if value is not None]
            if not present:
                reasons.append("No positive absolute-capacity reference in pair")
            elif len(present) == 2 and min(present) / max(present) < 0.95:
                reasons.append("Monthly ceilings differ by over 5%")
            q = annual["normal_throughput_mcm_d"]
            if present and max(ALPHAS) * max(q, six_max) > max(present) + 1e-9:
                reasons.append("Grid-converted annual/six-month capability exceeds common ceiling")
            network_nodes = ["Kårstø"] + (["Åsgard"] if asset == "Kristin" else [])
            network_flags = [node for node in network_nodes if restricted(node, months) or
                             any(row["asset"] == node and any(month_touched(row, month) for month in months)
                                 for row in anomalies)]
            eligibility.append({"node":asset, "target":target, "prior":prior, "group_reference":annual,
                                "ceilings":ceilings, "structural_reasons":list(reasons),
                                "network_exclusions":network_flags,
                                "observed_target_mcm_d":observed[target], "observed_prior_mcm_d":observed[prior]})
            if network_flags:
                reasons.append("Overlapping downstream/gas-lift restriction or invalid capacity: " + ", ".join(network_flags))
            if reasons:
                exclusions.append({"node":asset, "target":target, "prior":prior, "reasons":reasons})
                continue
            ceiling = max(present)
            first = effect(asset, prior, ceiling, q, 1.0)
            second = effect(asset, target, ceiling, q, 1.0)
            raw_fixed80 = 0.8 * (first["monthly_unavailable_inlet_capacity_mcm_d"] -
                                 second["monthly_unavailable_inlet_capacity_mcm_d"])
            deltas = {"persistence":0.0, "fixed80_raw":raw_fixed80}
            for alpha in ALPHAS:
                before = effect(asset, prior, ceiling, q, alpha)
                after = effect(asset, target, ceiling, q, alpha)
                deltas[f"physical_alpha_{alpha:.2f}"] = (before["marketed_equivalent_loss_mcm_d"] -
                                                        after["marketed_equivalent_loss_mcm_d"])
                deltas[f"fixed80_converted_alpha_{alpha:.2f}"] = raw_fixed80 / alpha
            for method, delta in deltas.items():
                prediction = observed[prior] + delta
                comparisons.append({
                    "node":asset, "target":target, "prior":prior, "method":method,
                    "prediction_mcm_d":prediction, "observed_target_mcm_d":observed[target],
                    "observed_prior_mcm_d":observed[prior], "change_mcm_d":delta,
                    "error_mcm_d":prediction-observed[target], "raw_fixed80_change_mcm_d":raw_fixed80,
                    "normal_dry_reference_mcm_d":q, "reference_months":annual["reference_months"],
                    "common_ceiling_mcm_d":ceiling, "network_isolated":True,
                    "observed_target_above_alpha_one_ceiling":observed[target] > ceiling,
                    "change_type":"recovery" if raw_fixed80 > 1e-9 else "restriction" if raw_fixed80 < -1e-9 else "unchanged",
                })
    methods = ["persistence", "fixed80_raw"] + [f"{family}_alpha_{alpha:.2f}"
                                                for alpha in ALPHAS for family in ("physical", "fixed80_converted")]
    metrics = []
    for asset in [*RICH_GROUPS, "All eligible new groups"]:
        own = [row for row in comparisons if row["node"] == asset or asset == "All eligible new groups"]
        for subset in ("all eligible", "nonzero capacity change"):
            selected = [row for row in own if subset == "all eligible" or abs(row["raw_fixed80_change_mcm_d"]) > 1e-9]
            for method in methods:
                metrics.append({"node":asset, "subset":subset, "method":method, "unit":"monthly-average mcm/d",
                                **error_statistics([row["error_mcm_d"] for row in selected if row["method"] == method])})
    influence = []
    for node, target in sorted({(row["node"], row["target"]) for row in comparisons}):
        remaining = [row for row in comparisons if (row["node"], row["target"]) != (node, target)]
        for method in methods:
            influence.append({"removed_node":node, "removed_target":target, "method":method,
                              **error_statistics([row["error_mcm_d"] for row in remaining if row["method"] == method])})
    return {
        "comparisons":comparisons, "metrics":metrics, "exclusions":exclusions, "eligibility":eligibility,
        "leave_one_pair_out":influence, "source_warnings":warnings + extra_warnings,
        "production_provenance":provenance, "invalid_observations":invalid,
        "anomalies":anomalies, "new_cases":len({(row["node"], row["target"]) for row in comparisons}),
        "exclusion_summary":dict(Counter(reason.split(":")[0] for row in exclusions for reason in row["reasons"])),
        "identification_limit":"Revised-history monthly changes, not causal maintenance measurements or real-time validation. Network-restricted pairs excluded; no fitting or alpha selection.",
        "protected_2026_scored":False,
    }
