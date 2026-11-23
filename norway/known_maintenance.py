"""Known-event diagnostics and explicit gas scenarios, without capacity conversion.

The entry aggregate already nets overlapping facilities. Event envelopes explain
timing only; adding them cannot establish a national production effect.
"""
from datetime import date, timedelta
import statistics

from .production import numeric

VERSION = 'known-maintenance-scenario-2'


def schedule(evidence, diagnostics):
    cutoff = diagnostics['data_as_of']
    rows = evidence.get('daily_unavailability', [])
    elapsed = [r for r in rows if r['date'] <= cutoff]
    future = [r for r in rows if r['date'] > cutoff]
    def mean(items):
        return statistics.mean(r['unavailability_mcm_d'] for r in items) if items and all(
            numeric(r.get('unavailability_mcm_d')) for r in items) else None
    observed, remaining = mean(elapsed), mean(future)
    events = (evidence.get('events', {}).get('data') or {}).get('events', [])
    return {'observed_window': [r['date'] for r in elapsed],
        'remaining_window': [r['date'] for r in future],
        'observed_unavailable_capacity_mcm_d': observed,
        'remaining_unavailable_capacity_mcm_d': remaining,
        'signed_capacity_change_mcm_d': remaining-observed if observed is not None and remaining is not None else None,
        'daily_capacity_change': [{'date': r['date'],
            'release_mcm_d': max(0., observed-r['unavailability_mcm_d']),
            'tightening_mcm_d': max(0., r['unavailability_mcm_d']-observed)} for r in future
            if observed is not None and numeric(r.get('unavailability_mcm_d'))],
        'events': [{k: e.get(k) for k in ('event_id', 'asset', 'classification', 'start', 'end_inclusive')}
            for e in events],
        'basis': 'Entry capacity aggregate, not a sum of facility envelopes; capacity release is not gas recovery',
        'production_change_mcm_d': None}


def selected_profile(diagnostics, selection):
    """One net, dated gas change relative to MTD; analyst owns attribution.

    Reconciliation assertions prevent treating the same field/route restriction
    twice. A workbook-based or already adjusted operating baseline is deliberately
    excluded by the caller, rather than receiving a second form of outage relief.
    """
    if selection is None:
        return None
    if not isinstance(selection, dict):
        raise ValueError('Known-event assumption must be an object')
    if selection.get('baseline') not in ('observed_mtd', 'workbook_calendar') or any(selection.get(k) is not True for k in
            ('baseline_reconciled', 'overlap_reconciled')):
        raise ValueError('Known-event change requires reconciled observed-MTD baseline and shared-site overlap')
    if not isinstance(selection.get('basis'), str) or not selection['basis'].strip():
        raise ValueError('Explain the incremental production assumption and embedded workbook maintenance')
    rate = selection.get('change_mcm_d')
    if not numeric(rate):
        raise ValueError('Known-event production change must be finite; capacity is not a production input')
    first = date.fromisoformat(diagnostics['data_as_of']) + timedelta(days=1)
    dates = [(first + timedelta(days=i)).isoformat() for i in range(diagnostics['remaining_days'])]
    start, end = selection.get('start'), selection.get('end')
    if not dates or start not in dates or end not in dates or start > end:
        raise ValueError('Known-event production assumption must lie within the remaining production dates')
    return {d: rate if start <= d <= end else 0. for d in dates}


def annotate(result, diagnostics, site_impact, selection=None, applied_known=False):
    """Carry scenario identity into allocation and exports, not just UI wording."""
    known = bool(applied_known or not diagnostics['remaining_days'])
    unresolved = not known
    scenario = result['scenario_outlook']
    context = {'version': VERSION, 'conditional': bool(diagnostics['remaining_days']),
        'observed_days': diagnostics['observed_days'], 'baseline': result['baseline_outlook']['baseline'],
        'known_maintenance_quantified': known, 'known_maintenance_selection': selection,
        'known_maintenance_status': 'Explicit incremental production scenario' if selection else
            'Reconciled known-event production effect' if known else 'Scheduled recovery/loss amount and range not established',
        'automatic_balancing_allowed': not unresolved,
        'limitation': 'MTD is an observed continuation scenario, not a diagnosed field forecast error. '
            'Unresolved known-event recovery cannot justify allocating the residual to weaker balancing cases.'}
    scenario['recommendation_context'] = context
    result['recommendation_context'] = context
    result['known_maintenance_schedule'] = (site_impact or {}).get('schedule_diagnostic', {})
    profile = result.get('known_event_daily_change_mcm_d')
    result['known_incremental_production_change_mcm_d'] = (
        sum((profile or {}).values()) / diagnostics['days_in_month'] if known else None)
    result['continuation_reference'] = {'remaining_baseline_rate_mcm_d': diagnostics['actual_mtd_mcm_d'],
        'basis': 'Observed MTD including restrictions on elapsed dates; no workbook maintenance relief applied',
        'selected_operating_baseline': result['baseline_outlook']['baseline']}
    risk = result['maintenance_production_assumption']
    loss = risk.get('assumed_production_loss_remaining_mcm_d')
    result['extra_unplanned_risk_full_month_change_mcm_d'] = (
        -loss*diagnostics['remaining_days']/diagnostics['days_in_month'] if loss is not None and
        risk['method'] != 'Total maintenance gas-loss override' else 0. if not diagnostics['remaining_days'] else None)
    result['observed_mtd_mcm_d'] = diagnostics['actual_mtd_mcm_d']
    result['original_workbook_forecast_mcm_d'] = diagnostics['forecast_mcm_d']
    baseline = result['baseline_outlook']['baseline']
    recovery = result.get('known_site_recovery_remaining_mcm_d') or 0.
    result['remaining_days_baseline'] = {
        'rate_mcm_d': baseline['remaining_net_rate_mcm_d']-recovery if baseline['remaining_net_rate_mcm_d'] is not None else None,
        'basis': 'Observed MTD continuation before known-event change' if selection or applied_known else baseline['basis']}

    result['maintenance_impact_summary']['known_recovery_remaining_mcm_d'] = (
        result.get('known_site_recovery_remaining_mcm_d', 0.) if known else None)
    if not known:
        result['known_site_recovery_remaining_mcm_d'] = None
    known_rate = sum((profile or {}).values())/diagnostics['remaining_days'] if known and diagnostics['remaining_days'] else 0. if known else None
    result['known_incremental_remaining_rate_change_mcm_d'] = known_rate
    # Historical scheduled_change uses loss-positive sign. The separate known
    # production change above uses gain-positive sign, with both periods named.
    result['maintenance_production_assumption']['scheduled_change_remaining_mcm_d'] = -known_rate if known_rate is not None else None
    sensitivities = [{'label': 'No quantified known-event change applied',
        'change_mcm_d': 0., 'expected_month_end_mcm_d': scenario['expected_month_end_mcm_d'],
        'gap_mcm_d': scenario['difference_from_workbook_mcm_d']}]
    if selection and scenario['expected_month_end_mcm_d'] is not None:
        profile = selected_profile(diagnostics, selection)
        effect = sum(profile.values()) / diagnostics['days_in_month']
        for fraction in (0., .5, 1.):
            value = scenario['expected_month_end_mcm_d'] - effect + fraction*effect
            sensitivities.append({'label': f'{fraction:.0%} of explicitly selected dated gas change',
                'change_mcm_d': fraction*effect, 'expected_month_end_mcm_d': value,
                'gap_mcm_d': value-diagnostics['forecast_mcm_d']})
        sensitivities = sensitivities[1:]
    result['known_maintenance_sensitivity'] = {'cases': sensitivities,
        'range_established': bool(selection),
        'basis': 'Reversible gas-production assumptions, not probabilities, capacity conversion or a calibrated forecast interval'}
    result['maintenance_cases'] = maintenance_cases(result)
    scenario['maintenance_cases'] = result['maintenance_cases']
    return result


def maintenance_cases(result):
    """Two gas-production cases with unknowns preserved and applied sums auditable.

    Announced unplanned events belong with the known schedule. Classification as
    unplanned alone cannot establish whether an explicitly supplied loss is an
    announced event or future unknown risk. Keep such assumptions unallocated.
    A combined override also cannot establish either case independently.
    """
    scenario = result['scenario_outlook']
    days = scenario['inputs']['calendar_days']
    dates = scenario['inputs']['remaining_dates']
    remaining = len(dates)
    effect = result.get('maintenance_production_assumption', {})
    override = effect.get('method') == 'Total maintenance gas-loss override'
    known_quantified = result.get('recommendation_context', {}).get('known_maintenance_quantified', not remaining)
    values = {'known_events': sum(result.get('known_site_recovery_daily_mcm_d', {}).values()) / days,
        'unknown_unplanned': 0., 'unallocated': 0.}
    for loss in scenario['incremental_loss_transformations']:
        role = loss.get('bridge_role', 'maintenance' if loss['classification'] in ('planned', 'unplanned') else 'manual')
        if role not in ('maintenance', 'prudential'):
            continue
        case = loss.get('maintenance_case')
        if override:
            case = 'unallocated'
        elif case not in ('known_events', 'unknown_unplanned'):
            case = 'known_events' if loss['classification']=='planned' or loss.get('announced') is True else 'unallocated'
        values[case] -= loss['full_month_average_loss_mcm_d']
    unknown_selected = effect.get('assumed_production_loss_remaining_mcm_d') is not None and not override
    # Direct discrepancy_bridge callers have no method selection metadata.
    if not effect:
        unknown_selected = any(loss.get('maintenance_case')=='unknown_unplanned'
            for loss in scenario['incremental_loss_transformations'])
    labels = {'known_events': 'Known maintenance',
        'unknown_unplanned': 'Forecast additional maintenance'}
    cases = {}
    for key, quantified in (('known_events', (known_quantified and not override) or not remaining),
                            ('unknown_unplanned', unknown_selected or not remaining)):
        value = values[key]
        cases[key] = {'label': labels[key], 'full_month_change_mcm_d': value if quantified else None,
            'remaining_rate_change_mcm_d': value*days/remaining if quantified and remaining else 0. if quantified else None,
            'applied_full_month_change_mcm_d': value,
            'applied_remaining_rate_change_mcm_d': value*days/remaining if remaining else 0.,
            'quantified': bool(quantified),
            'status': 'Explicit conditional assumption' if quantified and remaining else 'No remaining forecast days' if not remaining else
                'Unknown: combined override has no verified split' if override else
                'Unknown: known-event gas effect not fully quantified' if key=='known_events' else 'No loss selected; risk is not assumed absent'}
    return {**cases, 'unallocated_full_month_change_mcm_d': values['unallocated'],
        'combined_override': override, 'remaining_dates': dates, 'calendar_days': days,
        'applied_total_full_month_change_mcm_d': sum(values.values()),
        'sign_convention': 'Positive adds gas production; negative reduces gas production',
        'definition': 'Known includes planned and already-announced unplanned events; unknown is additional not-yet-announced unplanned risk. Applied values are conditional bookkeeping, not proof of zero unresolved impact.'}
