"""Maintenance accounting on calculated interval losses: no I/O or UI.

Physical losses are supplied by the existing capability/availability engine.
This module attributes those already-merged losses and validates the production
streams before forming any subset. Unknown contributions never become zero.
"""
from copy import deepcopy
import math
import statistics

from norway.analysis.maintenance_accounting import month_dates, timing_account, validate_profile


CATEGORIES = ("scheduled", "known_unplanned", "unclassified_known")


def notice_category(notice):
    kind = notice["source_metadata"].get("type_of_unavailability", "").strip().lower()
    return {"planned": "scheduled", "unplanned": "known_unplanned"}.get(kind, "unclassified_known")


def attributed_profiles(intervals, month, notices):
    """Use the engine's binding-notice ties once, without rerunning losses.

    Equal shares are bookkeeping attribution, not measured causal gas losses.
    Weaker overlapping notices receive no extra loss. A recovery is represented
    by less binding loss in the effective state, never by sign-reversing U.
    """
    dates = month_dates(month)
    categories = {kind: dict.fromkeys(dates, 0.) for kind in CATEGORIES}
    by_notice, total, weights = {}, dict.fromkeys(dates, 0.), dict.fromkeys(dates, 0.)
    for interval in intervals:
        day, weight = interval["date"], interval["fraction_of_day"]
        loss = interval["marketed_equivalent_loss_mcm_d"]
        if day not in total or not 0 < weight <= 1 or not math.isfinite(loss) or loss < 0:
            raise ValueError("Invalid calculated loss interval")
        weights[day] += weight
        total[day] += weight * loss
        identifiers = interval["binding_notice_ids"]
        if len(identifiers) != len(set(identifiers)) or any(i not in notices for i in identifiers):
            raise ValueError("Missing or duplicated binding-notice identity")
        if loss > 1e-12 and not identifiers:
            raise ValueError("Positive physical loss lacks notice attribution")
        for identifier in identifiers:
            allocation = loss * weight / len(identifiers)
            by_notice.setdefault(identifier, dict.fromkeys(dates, 0.))[day] += allocation
            categories[notice_category(notices[identifier])][day] += allocation
    if any(not math.isclose(value, 1., abs_tol=1e-9) for value in weights.values()):
        raise ValueError("Calculated intervals do not cover complete calendar days")
    for day in dates:
        if not math.isclose(sum(p[day] for p in categories.values()), total[day], abs_tol=1e-9):
            raise ValueError("Notice categories fail merged-loss reconciliation")
    return {"daily_loss_mcm_d": total, "category_profiles": categories,
            "notice_profiles": by_notice,
            "attribution": "Equal shares among simultaneous minimum-availability notices; accounting, not measured causality"}


def stream_account(record, month, observed_dates):
    result = deepcopy(record)
    profile = record["daily_loss_mcm_d"]
    valid = validate_profile(profile, month)
    result["monthly_loss_mcm_d"] = statistics.mean(profile.values()) if valid else None
    result["timing"] = timing_account(profile, month, observed_dates) if observed_dates else None
    result["category_timing"] = {kind: timing_account(values, month, observed_dates)
                                 for kind, values in record["category_profiles"].items()} if observed_dates else {}
    return result


def summarize_streams(records, month, observed_dates, unresolved, *, required_active_nodes):
    """Sum a reviewed subset only; a complete waterfall also needs no blockers."""
    streams = [stream_account(record, month, observed_dates) for record in records]
    fields, selected_ids = set(), {r["node"] for r in streams if r["joint_eligible"]}
    unresolved_nodes = {row["node"] for row in unresolved}
    if set(required_active_nodes) - selected_ids - unresolved_nodes:
        raise ValueError("Active restrictions are missing from quantified or unresolved accounting")
    if {r["node"] for r in streams if not r["joint_eligible"]} - unresolved_nodes:
        raise ValueError("Excluded production scenarios need explicit unresolved contributions")
    total = dict.fromkeys(month_dates(month), 0.)
    categories = {kind: dict.fromkeys(total, 0.) for kind in CATEGORIES}
    selected = []
    for record in streams:
        if not record["joint_eligible"]:
            continue
        if record["quantity_role"] != "production" or record["volume_basis"] != "marketed_equivalent_mcm_d":
            raise ValueError("Routing or incompatible-basis quantities cannot enter production accounting")
        if not validate_profile(record["daily_loss_mcm_d"], month):
            raise ValueError("Unknown stream cannot enter a quantified subset")
        if record["effect_basis"] == "incremental_downstream":
            if not record.get("network_reconciled") or not set(record["required_upstream_nodes"]) <= selected_ids:
                raise ValueError("Incremental plant loss needs its reconciled upstream restrictions")
        elif record['effect_basis'] == 'incremental_mapped_field':
            group = next((s for s in streams if s['node'] == record['included_in'] and s['joint_eligible']), None)
            if (group is None or group['effect_basis'] != 'standalone_upstream'
                    or len(record['connected_fields']) != 1 or record['connected_fields'][0] not in group['connected_fields']):
                raise ValueError('Incremental field loss requires its quantified parent stream')
        else:
            constituents = record["connected_fields"]
            if not constituents or len(constituents) != len(set(constituents)) or fields.intersection(constituents):
                raise ValueError("Overlapping or missing production-stream membership")
            fields.update(constituents)
        for day, loss in record["daily_loss_mcm_d"].items():
            category_loss = sum(profile[day] for profile in record["category_profiles"].values())
            if not math.isclose(category_loss, loss, abs_tol=1e-9):
                raise ValueError("Category profiles must exhaust each merged stream loss")
            total[day] += loss
            for kind in CATEGORIES:
                categories[kind][day] += record["category_profiles"][kind][day]
        selected.append(record["node"])
    if len(selected) != len(set(selected)):
        raise ValueError("Duplicate node in joint production accounting")
    timing = timing_account(total, month, observed_dates) if observed_dates else None
    return {"streams": streams, "selected_nodes": selected, "selected_fields": sorted(fields),
            "daily_loss_mcm_d": total, "category_profiles": categories, "timing": timing,
            "category_timing": {kind: timing_account(p, month, observed_dates) for kind, p in categories.items()} if observed_dates else {},
            "complete_known_adjustment": not unresolved and bool(selected),
            "unresolved": deepcopy(unresolved), "national_loss_mcm_d": None,
            "status": "Conditional quantified subset; unresolved effects are not zero" if unresolved else "Complete for the declared production scope"}


def future_month_account(month, baseline, new_loss_profile):
    """Replace effective losses on an explicit future baseline exactly once.

    Embedded losses must be output reductions on the same stream/basis, not raw
    Excel deduction inputs before clipping. No MTD timing correction is applied.
    Unknown input or unverified baseline keeps the forecast unavailable.
    """
    result = {"forecast_basis": "future_dated_baseline", "month": month, "actuals_cutoff": None,
              "unit": "monthly-average mcm/d",
              "maintenance_adjustment_mcm_d": None, "adjusted_forecast_mcm_d": None,
              "daily_adjusted_production_mcm_d": None, "mtd_correction_applied": False}
    if not baseline or baseline.get("compatible") is not True:
        return result | {"reason": "Comparable dated production baseline and embedded effective maintenance loss required"}
    if (baseline.get("embedded_loss_semantics") != "effective_output_loss" or not baseline.get("source_id")
            or not baseline.get("scope")):
        raise ValueError("Future baseline must identify effective output losses and source evidence")
    if baseline.get("unit") != "mcm/d" or baseline.get("volume_basis") != "marketed_equivalent_mcm_d":
        raise ValueError("Future baseline and loss need the same marketed-volume basis and mcm/d units")
    if baseline.get("maintenance_adjustment_applied"):
        raise ValueError("Do not apply the same maintenance replacement to an already adjusted baseline")
    production = baseline["daily_production_mcm_d"]
    old_loss = baseline["embedded_daily_loss_mcm_d"]
    if not all(validate_profile(p, month) for p in (production, old_loss, new_loss_profile)):
        return result | {"reason": "Missing future baseline or loss observations; no zero imputation"}
    adjusted = {day: production[day] + old_loss[day] - new_loss_profile[day] for day in month_dates(month)}
    if any(value < 0 for value in adjusted.values()):
        raise ValueError("New loss exceeds compatible future production counterfactual")
    return result | {"baseline_source_id": baseline["source_id"],
                     "baseline_forecast_mcm_d": statistics.mean(production.values()),
                     "maintenance_adjustment_mcm_d": statistics.mean(old_loss[d] - new_loss_profile[d] for d in adjusted),
                     "adjusted_forecast_mcm_d": statistics.mean(adjusted.values()),
                     "daily_adjusted_production_mcm_d": adjusted, "reason": None,
                     "scope": baseline["scope"], "status": "Conditional on the declared compatible baseline; no workbook or MTD add-back"}
