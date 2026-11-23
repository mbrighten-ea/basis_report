"""Experimental normal-throughput and field-loss calculations.

This boundary has no I/O, Streamlit or plotting dependency. Source ingestion and
the established v2 interval merger run before it. All returned values are JSON
serialisable. These field results must not be summed into a national forecast.
"""
from __future__ import annotations

import calendar
from collections import defaultdict
import math
import statistics


def preceding_months(origin_month, count=6):
    """Observation months strictly before the nominal target-month origin."""
    year, month = map(int, origin_month.split("-"))
    absolute_month = year * 12 + month - 1
    months = []
    for offset in range(count, 0, -1):
        reference_year, reference_month = divmod(absolute_month - offset, 12)
        months.append(f"{reference_year:04}-{reference_month + 1:02}")
    return months


def normal_throughput(observations, origin_month, method, *, window_months=6, minimum_valid_months=None):
    """Unfitted capability proxies from a complete six- or twelve-month window.

    Monthly production can itself be restricted. Neither candidate is a claim
    that an unconstrained capacity has been measured. P90 uses linear order-
    statistic interpolation. The six-month default preserves v3 exactly.
    """
    if window_months not in (6, 12):
        raise ValueError("Only predefined six- and twelve-month windows are supported")
    months = preceding_months(origin_month, window_months)
    incomplete = minimum_valid_months is not None
    if incomplete and (window_months != 12 or minimum_valid_months not in (9, 10, 11, 12)):
        raise ValueError("Research incomplete windows require 9–12 valid months within twelve")
    missing = [month for month in months if month not in observations or
               not math.isfinite(observations[month]) or observations[month] < 0]
    if missing and not incomplete:
        if any(month in observations and (not math.isfinite(observations[month]) or observations[month] < 0) for month in months):
            raise ValueError("Normal-rate observations must be finite and nonnegative")
        raise ValueError("Missing prior observations: " + ", ".join(missing))
    if incomplete and len(months) - len(missing) < minimum_valid_months:
        raise ValueError(f"Only {len(months) - len(missing)} valid months; require {minimum_valid_months}")
    valid_months = [month for month in months if month not in missing]
    rates = [observations[month] for month in valid_months]
    if any(not math.isfinite(value) or value < 0 for value in rates):
        raise ValueError("Normal-rate observations must be finite and nonnegative")
    ordered_rates = sorted(rates)
    if method == "rolling_max":
        normal_rate = ordered_rates[-1]
    elif method == "p90":
        if window_months == 6:
            normal_rate = (ordered_rates[-2] + ordered_rates[-1]) / 2
        else:
            rank = 0.9 * (len(ordered_rates) - 1)
            lower_index = math.floor(rank)
            fraction = rank - lower_index
            normal_rate = ordered_rates[lower_index] + fraction * (ordered_rates[lower_index + 1] - ordered_rates[lower_index])
    else:
        raise ValueError("Unknown normal-throughput method: " + method)
    half = len(rates) // 2
    first_half = statistics.median(rates[:half])
    last_half = statistics.median(rates[half:])
    result = {
        "method": method,
        "status": "Derived prior-only achievable-throughput proxy; not verified unconstrained capacity",
        "unit": "mcm/d",
        "origin_month": origin_month,
        "reference_months": months,
        "reference_rates_mcm_d": rates,
        "normal_throughput_mcm_d": normal_rate,
        "maximum_reference_months": [month for month, rate in zip(valid_months, rates) if rate == ordered_rates[-1]],
        ("last_three_to_first_three_median_ratio" if half == 3 else "last_six_to_first_six_median_ratio"): last_half / first_half if first_half else None,
        "maximum_minus_second_highest_mcm_d": ordered_rates[-1] - ordered_rates[-2],
    }
    if incomplete:
        legacy_ratio_key = "last_three_to_first_three_median_ratio" if half == 3 else "last_six_to_first_six_median_ratio"
        result["later_valid_half_to_earlier_valid_half_median_ratio"] = result.pop(legacy_ratio_key)
        result.update({"status": "Research-only incomplete-window capability proxy; invalid months excluded, never imputed",
                       "valid_month_count": len(rates), "minimum_valid_months": minimum_valid_months,
                       "valid_reference_months": valid_months, "excluded_reference_months": missing})
    return result


def seasonal_reference(observations, origin_month):
    """Diagnostic median of the same calendar month in the prior three years.

    At least two observations are required. This is deliberately not a fitted
    seasonal forecast, and neither absent years nor new fields are zero-filled.
    """
    year = int(origin_month[:4])
    months = [f"{reference_year}{origin_month[4:]}" for reference_year in range(year - 3, year)]
    months = [month for month in months if month in observations]
    if len(months) < 2:
        raise ValueError("Seasonal diagnostic needs at least two comparable prior years")
    rates = [observations[month] for month in months]
    if any(not math.isfinite(value) or value < 0 for value in rates):
        raise ValueError("Seasonal observations must be finite and nonnegative")
    return {"method": "seasonal_median_prior_three_years", "origin_month": origin_month, "unit": "mcm/d",
            "reference_months": months, "reference_rates_mcm_d": rates,
            "normal_throughput_mcm_d": statistics.median(rates),
            "status": "Observed seasonal diagnostic, potentially maintenance-affected; not a forecast or scored candidate"}


def throughput_loss(normal_throughput_mcm_d, technical_capacity_mcm_d, available_capacity_mcm_d):
    """Loss of achievable throughput for an already compatible capacity scope.

    Bounding the counterfactual by technical capacity is part of the requested
    physical equation. Invalid source A/C values are rejected, never clipped.
    The historical evaluation separately retains v2's stricter Q>C exclusion.
    """
    values = [normal_throughput_mcm_d, technical_capacity_mcm_d, available_capacity_mcm_d]
    if any(not math.isfinite(value) for value in values):
        raise ValueError("Throughput and capacity must be finite")
    if normal_throughput_mcm_d < 0 or technical_capacity_mcm_d <= 0:
        raise ValueError("Invalid normal throughput or technical capacity")
    if not 0 <= available_capacity_mcm_d <= technical_capacity_mcm_d:
        raise ValueError("Available capacity outside valid absolute capacity range")
    production_without_maintenance = min(normal_throughput_mcm_d, technical_capacity_mcm_d)
    production_with_maintenance = min(normal_throughput_mcm_d, available_capacity_mcm_d)
    maintenance_loss = max(0.0, production_without_maintenance - production_with_maintenance)
    return production_without_maintenance, production_with_maintenance, maintenance_loss


def capacity_transition(normal_rate, technical_before, available_before, available_after, *,
                        reference_evidence, kind="release", technical_after=None):
    """Compare two identified absolute states, never infer one from signed U.

    A release/test can recover an existing binding loss only. A confirmed upgrade
    may change the counterfactual ceiling, but extra capacity is not extra gas:
    both states remain bounded by the same demonstrated operating reference.
    Temporary tests apply only for their caller-supplied intervals.
    """
    if not reference_evidence or kind not in ("release", "temporary_test", "confirmed_upgrade"):
        raise ValueError("Identifiable reference state and classified transition required")
    after_ceiling = technical_before if technical_after is None else technical_after
    if kind != "confirmed_upgrade" and after_ceiling != technical_before:
        raise ValueError("Only an evidenced confirmed upgrade can change technical capacity")
    if kind == "release" and available_after < available_before:
        raise ValueError("A capacity release cannot reduce absolute availability")
    if kind == "confirmed_upgrade" and after_ceiling <= technical_before:
        raise ValueError("A confirmed upgrade requires a greater effective technical ceiling")
    before = throughput_loss(normal_rate, technical_before, available_before)
    after = throughput_loss(normal_rate, after_ceiling, available_after)
    return {"kind": kind, "unit": "mcm/d", "reference_evidence": reference_evidence,
            "normal_throughput_mcm_d": normal_rate, "technical_before_mcm_d": technical_before,
            "technical_after_mcm_d": after_ceiling, "available_before_mcm_d": available_before,
            "available_after_mcm_d": available_after, "loss_before_mcm_d": before[2],
            "loss_after_mcm_d": after[2], "signed_loss_change_mcm_d": after[2] - before[2],
            "production_before_mcm_d": before[1], "production_after_mcm_d": after[1],
            "production_change_mcm_d": after[1] - before[1]}


def field_month_effects(frame_rows, month, asset, technical_capacity_mcm_d, normal_rate, scope, *, include_intervals=False):
    """Aggregate the shared interval merger's field envelope into calendar means.

    scope['compatible'] is an explicit evidence/assumption decision made by the
    caller, not inferred from a matching field name. Unknown scopes fail closed.
    Intervals carry fraction-of-Oslo-day weights, including 23/25-hour days.
    """
    if scope.get("compatible") is not True or not scope.get("explanation") or not scope.get("status"):
        raise ValueError("Missing or incompatible field/node scope")
    if scope.get("production_unit") != "mcm/d" or scope.get("capacity_unit") != "mcm/d":
        raise ValueError("Incompatible production/capacity units")
    year, month_number = map(int, month.split("-"))
    number_of_days = calendar.monthrange(year, month_number)[1]
    days = [f"{month}-{day:02}" for day in range(1, number_of_days + 1)]
    daily = {day: {"loss_mcm_d": 0.0, "unavailable_capacity_mcm_d": 0.0,
                   "restricted_fraction": 0.0, "binding_fraction": 0.0} for day in days}
    weights = defaultdict(float)
    notice_allocation = defaultdict(float)
    examples = {}
    changing_ceiling = any(asset in interval.get("technical", {}) for interval in frame_rows)
    capacity_states = set()
    interval_effects = []
    for interval in frame_rows:
        day = interval["day"]
        weight = interval["weight"]
        if day not in daily or not 0 < weight <= 1:
            raise ValueError("Invalid calendar interval or day weight")
        if asset not in interval.get("available", {}) or asset not in interval.get("binding", {}):
            raise ValueError("Missing asset capacity or notice attribution in interval")
        available_capacity = interval["available"][asset]
        interval_ceiling = interval.get("technical", {}).get(asset, technical_capacity_mcm_d)
        capacity_states.add(interval_ceiling)
        without, with_maintenance, loss = throughput_loss(normal_rate, interval_ceiling, available_capacity)
        unavailable_capacity = interval_ceiling - available_capacity
        restricted = unavailable_capacity > 1e-9
        binding = loss > 1e-9
        weights[day] += weight
        daily[day]["loss_mcm_d"] += loss * weight
        daily[day]["unavailable_capacity_mcm_d"] += unavailable_capacity * weight
        daily[day]["restricted_fraction"] += restricted * weight
        daily[day]["binding_fraction"] += binding * weight
        if changing_ceiling:
            for key, value in (("technical_capacity_mcm_d", interval_ceiling), ("production_without_maintenance_mcm_d", without),
                               ("production_with_maintenance_mcm_d", with_maintenance)):
                daily[day][key] = daily[day].get(key, 0.0) + value * weight
        binding_notices = interval["binding"][asset]
        if include_intervals:
            interval_effects.append({
                "date": day, "fraction_of_day": weight, "hours": interval["hours"],
                "technical_capacity_mcm_d": interval_ceiling,
                "available_capacity_mcm_d": available_capacity,
                "normal_throughput_mcm_d": normal_rate,
                "production_without_maintenance_mcm_d": without,
                "production_with_maintenance_mcm_d": with_maintenance,
                "loss_mcm_d": loss, "binding_notice_ids": list(binding_notices),
            })
        for identifier in binding_notices:
            notice_allocation[identifier] += loss * weight / len(binding_notices) / number_of_days
        kind = "binding" if binding else "non_binding"
        if restricted and kind not in examples:
            examples[kind] = {
                "date": day, "asset": asset, "normal_throughput_mcm_d": normal_rate,
                "technical_capacity_mcm_d": interval_ceiling,
                "available_capacity_mcm_d": available_capacity,
                "production_without_maintenance_mcm_d": without,
                "production_with_maintenance_mcm_d": with_maintenance,
                "maintenance_loss_mcm_d": loss, "fraction_of_day": weight,
                "notice_ids": binding_notices,
            }
    if any(not math.isclose(weights[day], 1.0, abs_tol=1e-9) for day in days):
        raise ValueError("Incomplete interval coverage; do not fill missing observations with zero")
    monthly_loss = sum(value["loss_mcm_d"] for value in daily.values()) / number_of_days
    if not math.isclose(sum(notice_allocation.values()), monthly_loss, abs_tol=1e-9):
        raise ValueError("Merged field loss does not reconcile to notice allocations")
    result = {
        "asset": asset, "month": month, "unit": "mcm/d", "denominator_calendar_days": number_of_days,
        "normal_throughput_mcm_d": normal_rate, "technical_capacity_mcm_d": technical_capacity_mcm_d,
        "scope_status": scope["status"], "scope_explanation": scope["explanation"],
        "monthly_loss_mcm_d": monthly_loss,
        "monthly_unavailable_capacity_mcm_d": sum(value["unavailable_capacity_mcm_d"] for value in daily.values()) / number_of_days,
        "restricted_day_equivalents": sum(value["restricted_fraction"] for value in daily.values()),
        "binding_day_equivalents": sum(value["binding_fraction"] for value in daily.values()),
        "non_binding_day_equivalents": sum(value["restricted_fraction"] - value["binding_fraction"] for value in daily.values()),
        "daily": [{"date": day, **value} for day, value in daily.items()],
        "notice_allocation_monthly_mcm_d": dict(notice_allocation),
        "examples": examples,
        "aggregation_limit": "Standalone field/node estimate; no additional plant, route or national allocation",
    }
    if changing_ceiling:
        result.update({"technical_capacity_mcm_d": None, "technical_capacity_states_mcm_d": sorted(capacity_states),
                       "capacity_status": "Interval-specific technical states supplied by caller; daily values are calendar averages"})
    if include_intervals:
        result["intervals"] = interval_effects
    return result


def error_statistics(errors):
    if not errors:
        return {"cases": 0, "MAE": None, "RMSE": None, "bias": None}
    return {
        "cases": len(errors),
        "MAE": statistics.mean(abs(error) for error in errors),
        "RMSE": math.sqrt(statistics.mean(error * error for error in errors)),
        "bias": statistics.mean(errors),
    }
