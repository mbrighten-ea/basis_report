"""Verified field and shared constraints; no recommendation or residual sizing."""
import calendar
from datetime import date
from . import production
VERSION = "field-controls-4"
DEFAULTS = {"continuity_fraction": .25}


def index(month):
    return int(month[:4])*12+int(month[5:7])


def remaining(field, diagnostics, proposed):
    """Only independently sourced daily field measurements can verify a remainder."""
    actual = field.get('current_month_actuals') or {}
    points = actual.get('daily_mcm_d', {})
    as_of = diagnostics.get('review_as_of', diagnostics['data_as_of'])
    required_dates = [as_of[:8] + f'{d:02}' for d in range(1, date.fromisoformat(as_of).day + 1)]
    valid = actual.get('independent_source') and actual.get('unit') == 'mcm/d' and actual.get('available_at', '9999')[:10] <= as_of
    valid = valid and all(d in points and production.numeric(points[d]) and points[d] >= 0 for d in required_dates)
    days = diagnostics['days_in_month']
    left = days - len(required_dates)
    return {'field_remaining_days_rate_mcm_d': (proposed * days - sum(points[d] for d in required_dates)) / left if valid and left else None,
            'field_actuals_verified': bool(valid),
            'remaining_days_limitation': 'Independent daily field actuals used through review date' if valid else
                'No verified daily field actuals; monthly adjustment is conditional, without a verified remaining-day deliverability requirement'}



def within_limits(value, limits):
    maximum = limits.get('maximum_mcm_d')
    return limits.get('minimum_mcm_d',0.) <= value and (maximum is None or value <= maximum+1e-8)



def current_constraints(events, month, as_of):
    """Restrict saved event matches to information and periods relevant now."""
    last = calendar.monthrange(int(month[:4]), int(month[5:7]))[1]
    end = month + f'-{last:02}'
    matching, excluded = [], []
    for event in events.get('matching_events', []):
        publication = event.get('publication_at')
        if (publication and publication[:10] > as_of) or event.get('start', month + '-01') > end or event.get('end_inclusive', end) <= as_of:
            excluded.append({'event_id': event.get('event_id'), 'reason': 'Outside remaining review month or not yet published'})
        else:
            matching.append(event)
    return {**events, 'matching_events': matching, 'excluded_matches': excluded}



def feasibility(field, events, target, month, as_of):
    """Stage B: qualify a diagnostic without treating capacity outages as gas loss.

    Shared bounds require verified capacity AFTER restrictions, baseline expected
    throughput, a field response coefficient and compatible monthly-average units.
    Unavailable-capacity announcements alone supply none of these quantities.
    """
    current = field['cached_mcm_d']
    lower, upper = 0., float('inf')
    uncertainty, checks = [], []
    compatible = False
    limits = field.get('verified_operating_limits') or {}
    timely = lambda x: not x.get('available_at') or x['available_at'][:10] <= as_of
    if limits.get('evidence'):
        lo, hi = limits.get('minimum_mcm_d', 0.), limits.get('maximum_mcm_d')
        compatible = (limits.get('verified', True) and timely(limits) and limits.get('unit', 'mcm/d') == 'mcm/d'
                      and limits.get('month', month) == month and production.numeric(lo) and lo >= 0
                      and (hi is None or production.numeric(hi) and hi >= lo))
        if compatible:
            lower, upper = lo, hi if hi is not None else upper
        else:
            uncertainty.append('Operating limit has incompatible or unavailable evidence')
    assessed = set()
    for assessment in field.get('shared_facility_capacity', []):
        capacity, throughput, response = [assessment.get(k) for k in
            ('effective_capacity_mcm_d', 'expected_throughput_mcm_d', 'field_response_mcm_d_per_mcm_d')]
        verified = (assessment.get('verified') is True and assessment.get('evidence') and timely(assessment)
                    and assessment.get('month') == month and assessment.get('unit') == 'mcm/d'
                    and assessment.get('rate_basis') == 'monthly_average'
                    and all(production.numeric(v) and v >= 0 for v in (capacity, throughput, response)) and response > 0)
        if not verified:
            uncertainty.append('Shared-facility headroom, period, units or field response unverified')
            continue
        headroom = max(0., capacity - throughput)
        checks.append({**assessment, 'available_headroom_mcm_d': headroom,
            'maximum_field_increase_mcm_d': headroom / response,
            'calculation': 'max(0, effective capacity after restrictions - expected throughput) / verified field response'})
        assessed.add(maintenance_key(assessment.get('asset', '')))
        upper = min(upper, current + headroom / response)
    unknown_matches = [e for e in events.get('matching_events', []) if maintenance_key(e.get('asset', '')) not in assessed]
    if unknown_matches:
        uncertainty.append('Shared-facility capacity review required' if any(e.get('relationship') == 'shared infrastructure' for e in unknown_matches)
                           else 'Operating impact of announced restriction unverified')
    if not events.get('event_read_available') or events.get('coverage_warnings'):
        uncertainty.append('Operational data coverage incomplete')
    bounded = max(lower, min(upper, target))
    contradicted = upper < lower or bool((target-current) * (bounded-current) <= 0 and target != current and (lower > 0 or upper != float('inf')))
    outcome = 'Adjustment contradicted' if contradicted else 'Conditional candidate' if uncertainty else 'Adjustment supported'
    return {'outcome': outcome, 'scenario_available': not contradicted,
            'current_mcm_d': current, 'diagnostic_target_mcm_d': target, 'bounded_target_mcm_d': current if contradicted else bounded,
            'minimum_forecast_mcm_d': lower, 'maximum_forecast_mcm_d': None if upper == float('inf') else upper,
            'magnitude_limited': bounded != target, 'uncertainties': uncertainty,
            'shared_capacity_checks': checks, 'verified_operating_limits': limits if limits.get('evidence') and compatible else None,
            'unknown_constraint_assets': [e.get('asset') for e in unknown_matches],
            'interpretation': 'Review classification only; never approval or permission to edit/publish a forecast'}



def maintenance_key(value):
    # Use the established physical asset normalisation, without selecting names.
    from .maintenance import key
    return key(value)



def joint_capacity_supported(evaluations):
    """Check combined field increments against each shared capacity envelope."""
    groups = {}
    for evaluation in evaluations:
        for check in evaluation.get('feasibility', {}).get('shared_capacity_checks', []):
            key = maintenance_key(check['asset'])
            item = groups.setdefault(key, {'headroom': check['available_headroom_mcm_d'], 'increment': 0.})
            item['headroom'] = min(item['headroom'], check['available_headroom_mcm_d'])
            item['increment'] += evaluation['field_change_mcm_d'] * check['field_response_mcm_d_per_mcm_d']
    return all(g['increment'] <= g['headroom'] + 1e-8 for g in groups.values())

