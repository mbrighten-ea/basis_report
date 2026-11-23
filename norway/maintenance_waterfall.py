"""Backend adapters to the existing six-component monthly review.

The pinned v11 adapter retains its original strict subset semantics. The current
workflow adapter consumes the qualified workbook-reference scenario and the
authorised daily-exposure fallback. Both reuse the same forecast equations.
"""
from copy import deepcopy
import math

from norway import forecast
from norway.analysis.maintenance_accounting import timing_account


def workflow_review(workflow, diagnostics, actuals, evidence, *, field_revision_mcm_d=0., controls=None):
    """Replace legacy known maintenance once; keep the established forecast engine."""
    from .maintenance_forecast import workflow_assessment
    account = workflow['accounting']
    dates = [r['date'] for r in actuals]
    checked = timing_account(account['daily_loss_mcm_d'], workflow['month'], dates)
    if checked != account['timing'] or diagnostics['data_as_of'] != checked['observation_cutoff']:
        raise ValueError('Known maintenance and actuals must share the same observed dates')
    if diagnostics['observed_days'] != len(actuals) or not diagnostics['complete_daily_coverage']:
        raise ValueError('Complete contiguous MTD actuals required')
    if any(not forecast.numeric(row['actual_mcm_d']) or row['actual_mcm_d'] < 0 for row in actuals):
        raise ValueError('Actual production must be finite and nonnegative')
    if (diagnostics['remaining_days'] != checked['remaining_days']
            or diagnostics['days_in_month'] != checked['calendar_days']
            or not math.isclose(sum(r['actual_mcm_d'] for r in actuals)/len(actuals), diagnostics['actual_mtd_mcm_d'], abs_tol=1e-9)):
        raise ValueError('Actual-production means or calendar denominators disagree')
    estimate = workflow_assessment(evidence, diagnostics)
    standard = forecast.standard_maintenance(evidence, diagnostics, estimate['new_unplanned'])
    selected = deepcopy(standard['controls'] if controls is None else controls)
    selected['known_maintenance_change'] = None
    incompatible = any(selected.get(k) for k in ('scheduled_loss_mcm_d',
        'additional_loss_mcm_d', 'maintenance_total_loss_override_mcm_d', 'maintenance_prior_sensitivity'))
    # Coupled legacy controls must never replace the authoritative known profile.
    if incompatible:
        selected = deepcopy(standard['controls'])
        selected['known_maintenance_change'] = None
    unavailable_conversion = (diagnostics['remaining_days'] > 0 and not estimate['new_unplanned']['supported']
        and selected.get('maintenance_impact_method') in ('Effective loss share', 'Capacity headroom'))
    if unavailable_conversion:
        # Retain the caller's saved controls, but do not convert absent exposure.
        selected.update(maintenance_impact_method='No loss selected', maintenance_headroom=None)
    unknown_conversion = None
    if selected.get('maintenance_impact_method') == 'Capacity headroom':
        # The existing screen returns an incremental UNKNOWN-outage loss as well
        # as its own known-schedule change. Retain only the former: the interval
        # profile below is the single authority for known maintenance.
        unknown_conversion = forecast.maintenance_production_assumption(
            estimate['new_unplanned'], method='Capacity headroom',
            capacity_case=selected.get('maintenance_capacity_case', 'Central'),
            headroom=selected.get('maintenance_headroom'))
        selected.update(maintenance_impact_method='Direct production loss', maintenance_headroom=None,
            maintenance_direct_loss_mcm_d=unknown_conversion['assumed_production_loss_remaining_mcm_d'])
    bridge = forecast.monthly_review(diagnostics, actuals, {}, estimate['new_unplanned'], selected,
        field_revision_mcm_d=field_revision_mcm_d,
        site_impact={'quantified_daily_production_loss_mcm_d': account['daily_loss_mcm_d'],
            'quantified_operating_sites': account['selected_nodes'],
            'production_impact_quantified': account['complete_known_adjustment']})
    if not math.isclose(bridge['planned_maintenance_effect_mcm_d'], checked['delta_known_mcm_d'], abs_tol=1e-9):
        raise ValueError('MTD waterfall and interval accounting disagree')
    limitations = [r['reason'] for r in account['unresolved']]
    if limitations:
        bridge['unresolved_components'] += limitations
        for key in ('planned_maintenance_effect_mcm_d', 'known_incremental_production_change_mcm_d',
                    'remaining_difference_mcm_d', 'unexplained_residual_mcm_d', 'quantified_subtotal_mcm_d',
                    'maintenance_full_month_change_mcm_d'):
            bridge[key] = None
        bridge['complete'] = False
        bridge['scenario_outlook'].update(expected_month_end_mcm_d=None, expected_remaining_days_mcm_d=None,
                                          difference_from_workbook_mcm_d=None, status='; '.join(limitations))
        bridge['recommendation_context']['automatic_balancing_allowed'] = False
    bridge.update(review_method='workbook-reference-maintenance-workflow-1',
        known_maintenance_accounting=checked, known_quantified_subset_change_mcm_d=checked['delta_known_mcm_d'],
        known_maintenance_scope='Conditional central production scenario; export-routing displacement excluded',
        material_assumptions=workflow['assumptions'], route_risks=workflow['route_risks'],
        future_unknown_forecast=estimate['new_unplanned'], future_unknown_standard=standard,
        isolated_future_unknown_conversion=unknown_conversion,
        legacy_known_adjustment_added=False, full_month_substitution_applied=False,
        ignored_coupled_legacy_controls=incompatible, operationally_applied=False)
    bridge['unavailable_future_unknown_conversion'] = unavailable_conversion
    bridge['excluded_known_risks'] = [{'asset': r['node'], 'treatment': r['reason']} for r in workflow['route_risks'] + account['unresolved']]
    bridge['waterfall_steps'] = forecast.monthly_review_steps(bridge)
    return bridge


def monthly_review(accounting, diagnostics, actuals, capacity_forecast, controls,
                   *, field_revision_mcm_d=0., operating_assumptions=None):
    observed_dates = [row["date"] for row in actuals]
    if not observed_dates or accounting["timing"] is None:
        raise ValueError("MTD accounting requires actual production observations")
    checked = timing_account(accounting["daily_loss_mcm_d"], accounting["timing"]["month"], observed_dates)
    if checked != accounting["timing"] or diagnostics["data_as_of"] != checked["observation_cutoff"]:
        raise ValueError("Maintenance and actual-production cutoffs differ")
    if diagnostics["observed_days"] != len(actuals) or not diagnostics["complete_daily_coverage"]:
        raise ValueError("Complete contiguous MTD production observations required")
    if (diagnostics["remaining_days"] != checked["remaining_days"]
            or diagnostics["days_in_month"] != checked["calendar_days"]):
        raise ValueError("Forecast calendar denominators differ from the maintenance accounting")
    if any(not isinstance(row["actual_mcm_d"], (int, float)) or not math.isfinite(row["actual_mcm_d"])
           or row["actual_mcm_d"] < 0 for row in actuals):
        raise ValueError("Actual production must be finite and nonnegative")
    expected_mean = sum(row["actual_mcm_d"] for row in actuals) / len(actuals)
    if not math.isclose(expected_mean, diagnostics["actual_mtd_mcm_d"], abs_tol=1e-9):
        raise ValueError("Actual MTD mean differs from forecast diagnostics")
    if controls.get("maintenance_headroom") or any(controls.get(k) for k in (
            "scheduled_loss_mcm_d", "additional_loss_mcm_d", "maintenance_total_loss_override_mcm_d")):
        raise ValueError("Coupled legacy maintenance override requires explicit separation before replacement")
    selected_controls = deepcopy(controls)
    selected_controls["known_maintenance_change"] = None
    engine = forecast.monthly_review(diagnostics, actuals, operating_assumptions or {}, capacity_forecast,
        selected_controls, field_revision_mcm_d=field_revision_mcm_d,
        site_impact={"quantified_daily_production_loss_mcm_d": accounting["daily_loss_mcm_d"],
                     "quantified_operating_sites": accounting["selected_nodes"],
                     "production_impact_quantified": accounting["complete_known_adjustment"]})
    partial = accounting["timing"]["delta_known_mcm_d"]
    if not math.isclose(engine["planned_maintenance_effect_mcm_d"], partial, abs_tol=1e-9):
        raise ValueError("Existing monthly-review equation and authoritative accounting disagree")
    planned = partial if accounting["complete_known_adjustment"] else None
    future_unknown = engine["extra_unplanned_risk_full_month_change_mcm_d"]
    limitations = list(dict.fromkeys(engine["unresolved_components"] + [r["reason"] for r in accounting["unresolved"]]))
    complete = planned is not None and future_unknown is not None and not limitations
    target = diagnostics["deviation_mcm_d"] + planned + future_unknown if complete else None
    output = {"forecast_basis": "observed_mtd", "actuals_cutoff": diagnostics["data_as_of"],
        "forecast_month": accounting["timing"]["month"], "unit": "monthly-average mcm/d",
        "forecast_reference_mcm_d": diagnostics["forecast_mcm_d"], "actual_mtd_mcm_d": diagnostics["actual_mtd_mcm_d"],
        "observed_days": len(actuals), "remaining_days": diagnostics["remaining_days"],
        "current_deviation_mcm_d": diagnostics["deviation_mcm_d"],
        "planned_maintenance_effect_mcm_d": planned,
        "quantified_subset_adjustment_mcm_d": partial,
        "known_categories": {kind: {key: value[key] for key in (
            "monthly_loss_mcm_d", "observed_loss_rate_mcm_d", "remaining_loss_rate_mcm_d", "delta_known_mcm_d")}
            for kind, value in accounting["category_timing"].items()},
        "known_category_scope": "Quantified subset only; not complete national scheduled/unplanned adjustments",
        "extra_unplanned_risk_full_month_change_mcm_d": future_unknown,
        "remaining_difference_mcm_d": target, "proposed_field_revision_mcm_d": field_revision_mcm_d,
        "unexplained_residual_mcm_d": target - field_revision_mcm_d if complete else None,
        "expected_month_end_mcm_d": diagnostics["forecast_mcm_d"] + target if complete else None,
        "quantified_subset_monthly_before_unknown_and_unresolved_mcm_d": diagnostics["actual_mtd_mcm_d"] + partial,
        "complete": complete, "known_maintenance_complete": accounting["complete_known_adjustment"],
        "main_drivers": [{"node": r["node"], "change_mcm_d": r["timing"]["delta_known_mcm_d"], "status": r["status"]}
                         for r in accounting["streams"] if r["joint_eligible"]],
        "assumption_status": "Conditional research backend; analyst approval required",
        "material_limitations": limitations, "legacy_known_adjustment_added": False,
        "future_unknown_method_unchanged": True, "full_month_substitution_applied": False,
        "operationally_applied": False}
    output["waterfall_steps"] = forecast.monthly_review_steps(output)
    return output
