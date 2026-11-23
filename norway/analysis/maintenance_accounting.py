"""Accounting of existing loss profiles; no estimation, retrieval or dashboard.

Losses are positive daily-average mcm/d. Production changes are gain-positive.
The MTD baseline already includes realised operating conditions. A workbook
substitution and an MTD timing correction are alternative accounting bases.
"""
import calendar
from datetime import date
import math
import statistics


def month_dates(month):
    year, number = map(int, month.split("-"))
    return [date(year, number, day).isoformat()
            for day in range(1, calendar.monthrange(year, number)[1] + 1)]


def validate_profile(profile, month):
    """Missing effects stay unknown, including missing nominally inactive days."""
    if profile is None:
        return False
    if set(profile) != set(month_dates(month)):
        raise ValueError("Loss profile must cover exactly the forecast month")
    if any(value is None for value in profile.values()):
        return False
    if any(isinstance(value, bool) or not isinstance(value, (int, float))
           or not math.isfinite(value) or value < 0 for value in profile.values()):
        raise ValueError("Losses must be finite nonnegative daily production rates")
    return True


def timing_account(profile, month, observed_dates):
    """Condition on represented MTD dates, never on the retrieval/as-of day.

    Complete contiguous observations are required by the existing forecast.
    Calendar-day rates already contain the interval engine's DST/hour weights;
    accounting must not apply a second duration weighting.
    """
    dates = month_dates(month)
    observed = list(observed_dates)
    if not observed or observed != dates[:len(observed)]:
        raise ValueError("MTD observations must be unique contiguous month-start dates")
    remaining = dates[len(observed):]
    result = {"month": month, "unit": "monthly-average mcm/d",
              "observation_cutoff": observed[-1], "observed_dates": observed,
              "remaining_dates": remaining, "calendar_days": len(dates),
              "observed_days": len(observed), "remaining_days": len(remaining),
              "monthly_loss_mcm_d": None, "observed_loss_rate_mcm_d": None,
              "remaining_loss_rate_mcm_d": None, "K_observed_mcm_d": None,
              "K_remaining_mcm_d": None, "delta_known_mcm_d": None,
              "estimated_realised_loss_volume_mcm": None,
              "remaining_loss_volume_mcm": None, "remaining_production_change_mcm_d": None,
              "daily_remaining_change_mcm_d": None,
              "realisation_status": "Estimated event contribution within observed operating conditions; not independently measured field loss"}
    if not validate_profile(profile, month):
        result["reason"] = "Complete comparable production-loss profile unavailable"
        return result
    elapsed_rate = statistics.mean(profile[day] for day in observed)
    remaining_rate = statistics.mean(profile[day] for day in remaining) if remaining else None
    changes = {day: elapsed_rate - profile[day] for day in remaining}
    result.update(monthly_loss_mcm_d=statistics.mean(profile.values()),
                  observed_loss_rate_mcm_d=elapsed_rate,
                  remaining_loss_rate_mcm_d=remaining_rate,
                  K_observed_mcm_d=-elapsed_rate,
                  K_remaining_mcm_d=-remaining_rate if remaining_rate is not None else None,
                  delta_known_mcm_d=sum(changes.values()) / len(dates),
                  estimated_realised_loss_volume_mcm=sum(profile[day] for day in observed),
                  remaining_loss_volume_mcm=sum(profile[day] for day in remaining),
                  remaining_production_change_mcm_d=statistics.mean(changes.values()) if changes else None,
                  daily_remaining_change_mcm_d=changes, reason=None)
    return result


def substitution_account(forecast, original_field_net, substituted_field_net,
                         national_coefficient, *, compatible, reason):
    """Use nets evaluated by the workbook's own formula, including any clipping."""
    result = {"basis": "full_month_substitution", "compatible": compatible,
              "reason": reason, "original_forecast_mcm_d": forecast,
              "field_net_before_mcm_d": original_field_net,
              "field_net_after_mcm_d": None, "national_coefficient": national_coefficient,
              "forecast_change_mcm_d": None, "hypothetical_forecast_mcm_d": None}
    if not compatible:
        return result
    values = (forecast, original_field_net, substituted_field_net, national_coefficient)
    if any(value is None or not math.isfinite(value) for value in values):
        raise ValueError("Compatible substitution requires reproduced finite workbook values")
    if original_field_net < 0 or substituted_field_net < 0:
        raise ValueError("Substitution cannot produce negative field output")
    change = national_coefficient * (substituted_field_net - original_field_net)
    result.update(field_net_after_mcm_d=substituted_field_net, forecast_change_mcm_d=change,
                  hypothetical_forecast_mcm_d=forecast + change)
    return result


def select_disjoint(items, basis):
    """Reject overlapping streams and mixed accounting before adding changes.

    Only explicitly reviewed items can form a bounded subset. This does not
    establish a complete national loss or permit adding route displacement.
    """
    if basis not in ("full_month_substitution", "observed_mtd"):
        raise ValueError("Unsupported accounting basis")
    used_streams, used_groups = set(), set()
    for item in items:
        if item["accounting_basis"] != basis:
            raise ValueError("Do not combine substitution and MTD timing for one effect")
        if item["quantity_role"] != "production" or not item["joint_accounting_eligible"]:
            raise ValueError("Unreviewed or route-only effect cannot enter a production subset")
        streams = set(item["stream_ids"])
        groups = set(item.get("overlap_groups", []))
        if not streams or streams & used_streams or groups & used_groups:
            raise ValueError("Duplicate stream or unresolved upstream/downstream overlap")
        if item["change_mcm_d"] is None or not math.isfinite(item["change_mcm_d"]):
            raise ValueError("Unknown contribution cannot become zero")
        used_streams.update(streams)
        used_groups.update(groups)
    return {"accounting_basis": basis, "nodes": [row["node"] for row in items],
            "stream_ids": sorted(used_streams),
            "change_mcm_d": sum(row["change_mcm_d"] for row in items),
            "coverage": "Explicit non-overlapping subset; other forecast treatments retained",
            "national_total_loss_mcm_d": None}


def remaining_substitution(old_loss, new_loss, month, observed_dates):
    """Replace future deductions only on an independently specified net path.

    This is a diagnostic identity, not an invented daily Excel forecast. The
    live monthly-review path uses observed MTD continuation instead.
    """
    old = timing_account(old_loss, month, observed_dates)
    new = timing_account(new_loss, month, observed_dates)
    if old["monthly_loss_mcm_d"] is None or new["monthly_loss_mcm_d"] is None:
        return {"remaining_only_substitution_mcm_d": None,
                "difference_between_timing_corrections_mcm_d": None,
                "full_month_substitution_mcm_d": None}
    future_delta = (old["remaining_loss_volume_mcm"] - new["remaining_loss_volume_mcm"]) / old["calendar_days"]
    return {"remaining_only_substitution_mcm_d": future_delta,
            "difference_between_timing_corrections_mcm_d": new["delta_known_mcm_d"] - old["delta_known_mcm_d"],
            "full_month_substitution_mcm_d": old["monthly_loss_mcm_d"] - new["monthly_loss_mcm_d"],
            "role": "Different accounting bases; none is added to the others"}
