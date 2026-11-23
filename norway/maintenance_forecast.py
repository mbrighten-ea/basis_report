"""Small, vintage-safe empirical forecasts of additional capacity restrictions.

Targets are net capacity revisions unless archived event classifications and physical
overlap groups are verified. Nothing in this module converts capacity to production.
"""
import calendar
import re
import statistics

from .production import numeric

VERSION = 'maintenance-rolling-1'
SEASONS = ((12, 1, 2), (3, 4, 5), (6, 7, 8), (9, 10, 11))


def season(month):
    return next(s for s in SEASONS if month in s)


def classified_additions(origin, outcome, month, review_day, metadata_verified):
    """Classified new-event risk without adding field and processing restrictions.

    The forecast target is the maximum daily asset exposure of newly announced
    unplanned event families, net of same-asset restrictions already announced.
    A sum of asset maxima is retained as an aggregation sensitivity, never as supply.
    This envelope is not the exact change in system-wide available capacity.
    """
    empty = {'supported':False,'lower_remaining_mcm_d':None,'upper_remaining_mcm_d':None,
        'new_event_count':None,'events':[]}
    if not metadata_verified or not all(s.get('catalogue_complete') and s.get('row_count',0) > 0 for s in (origin,outcome)):
        return {**empty,'reason':'Archived metadata or complete event catalogue coverage is unverified; revisions remain unclassified'}
    def latest(snapshot):
        result = {}
        for e in snapshot['events']:
            if e['publication_at'][:19] > snapshot['cutoff']:
                raise ValueError('Future disclosure in historical event snapshot')
            identity = (re.sub(r'-[A-Z]+$','',e['event_id']),e['asset'])
            if identity not in result or int(e['revision']) > int(result[identity]['revision']):
                result[identity] = e
        return result
    before, after = latest(origin), latest(outcome)
    known_families = set(before) | {tuple(v) for v in origin.get('known_families',[])}
    known_ids = {identity[0] for identity in known_families}
    uncertain = {tuple(v) for v in origin.get('uncertain_families',[])} - known_families
    if ({identity[0] for identity in uncertain} - known_ids) & {identity[0] for identity,e in after.items() if e['classification']=='unplanned'}:
        return {**empty,'reason':'A potentially new unplanned family has unverified origin metadata; its event history cannot be classified reliably'}
    dates = [f'{month}-{d:02}' for d in range(review_day+1,calendar.monthrange(int(month[:4]),int(month[5:7]))[1]+1)]
    new = [e for identity,e in after.items() if identity[0] not in known_ids and
        e['classification']=='unplanned' and e['publication_at'][:10] > origin['cutoff'][:10] and
        any(e['daily_unavailable_mcm_d'].get(d,0)>0 for d in dates)]
    assets = {}
    for e in new:
        values = assets.setdefault(e['asset'],{d:0. for d in dates})
        for d in dates:
            values[d] = max(values[d],e['daily_unavailable_mcm_d'].get(d,0.))
    for asset, values in assets.items():
        for d in dates:
            known = max((e['daily_unavailable_mcm_d'].get(d,0.) for e in before.values() if e['asset']==asset),default=0.)
            values[d] = max(0.,values[d]-known)
    lower = {d:max((v[d] for v in assets.values()),default=0.) for d in dates}
    upper = {d:sum(v[d] for v in assets.values()) for d in dates}
    rows = []
    for identity in before.keys() | after.keys():
        a,b = before.get(identity),after.get(identity)
        e = b or a
        change = sum((b or {}).get('daily_unavailable_mcm_d',{}).get(d,0.)-(a or {}).get('daily_unavailable_mcm_d',{}).get(d,0.) for d in dates)
        if not change: continue
        classification = e['classification'] if not a or not b or a['classification']==b['classification'] else 'unknown'
        rows.append({**e,'new_family':identity[0] not in known_ids,
            'classification':classification,
            'relevance':'new unplanned event' if e in new else 'planned revision' if classification=='planned' else 'existing-event revision / unresolved attribution',
            'remaining_capacity_volume_change_mcm':change})
        # Event-level changes are classifications, never an additive system total.
        rows[-1]['change_kind']=('cancellation / reduction' if change<0 else
            'new unplanned announcement' if e in new else 'new planned announcement' if not a and identity[0] not in known_ids and classification=='planned' else
            'existing event extension / upward revision' if a or identity[0] in known_ids else 'unresolved addition')
    return {'supported':True,'lower_remaining_mcm_d':statistics.mean(lower.values()),
        'upper_remaining_mcm_d':statistics.mean(upper.values()), 'new_event_count':len(new),
        'exposed_days':sum(v>0 for v in lower.values()),'new_unplanned_unavailable_volume_mcm':sum(lower.values()),
        'mean_exposed_day_rate_mcm_d':statistics.mean([v for v in lower.values() if v>0]) if any(lower.values()) else 0.,
        'daily_envelope_mcm_d':lower,'events':rows,
        'event_change_counts':{kind:sum(r['change_kind']==kind for r in rows) for kind in sorted({r['change_kind'] for r in rows})},
        'planned_event_revisions':sum(r['relevance']=='planned revision' for r in rows),
        'cancellations_or_reductions':sum(r['remaining_capacity_volume_change_mcm']<0 for r in rows),
        'unclassified_event_revisions':sum(r['classification']=='unknown' for r in rows),
        'definition':'New unplanned event-family capacity envelope, net of same-asset known restrictions. Asset maxima avoid duplicate/overlapping restrictions; cross-asset sum is only an upper aggregation sensitivity.',
        'limitation':'Incomplete physical routing prevents an exact system-capacity attribution. Planned revisions, existing unplanned revisions and cancellations are separate from the new-event target.'}


def quantile(values, q):
    values = sorted(values)
    position = (len(values) - 1) * q
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    return values[lower] + (values[upper] - values[lower]) * (position - lower)


def eligible(samples, cutoff, month_number, remaining, scope, target):
    months = (month_number,) if scope == 'Same month' else season(month_number)
    result = []
    for s in samples:
        if not (s.get('complete') and s.get('remaining_days') == remaining and
                int(s['month'][5:7]) in months and s['origin_cutoff'] < s['outcome_cutoff'] < cutoff and
                s['origin_cutoff'][:7] == s['month'] and
                int(s['origin_cutoff'][8:10]) == calendar.monthrange(int(s['month'][:4]),int(s['month'][5:7]))[1] - remaining and
                s['outcome_cutoff'][:10] > f"{s['month']}-{calendar.monthrange(int(s['month'][:4]),int(s['month'][5:7]))[1]}" and numeric(s.get(target))):
            continue
        result.append(s)
    return sorted(result, key=lambda s: s['origin_cutoff'])


def backtest(samples, remaining, target='remaining_days_rate_revision_mcm_d'):
    """Rolling-origin comparison on common holdouts, never leave-one-out across time."""
    rows = []
    configurations = [(scope, method) for scope in ('Same month', 'Same season') for method in ('Mean', 'Median')]
    for test in sorted(samples, key=lambda s: s['origin_cutoff']):
        if not test.get('complete') or not numeric(test.get(target)) or test['remaining_days'] != remaining:
            continue
        training = {scope: eligible(samples, test['origin_cutoff'], int(test['month'][5:7]), remaining, scope, target)
                    for scope in ('Same month', 'Same season')}
        # Evaluate all alternatives on the same observations for a fair comparison.
        if any(len(v) < 3 for v in training.values()):
            continue
        for scope, method in configurations:
            train = training[scope]
            values = [s[target] for s in train]
            estimate = statistics.mean(values) if method == 'Mean' else statistics.median(values)
            low, high = quantile(values, .1), quantile(values, .9)
            rows.append({'month': test['month'], 'review_cutoff': test['origin_cutoff'], 'outcome_cutoff': test['outcome_cutoff'],
                'scope': scope, 'method': method, 'training_sample_count': len(train),
                'latest_training_outcome': max(s['outcome_cutoff'] for s in train),
                'forecast_remaining_mcm_d': estimate, 'realised_remaining_mcm_d': test[target],
                'error_mcm_d': estimate - test[target], 'range_mcm_d': [low, high],
                'in_range': low <= test[target] <= high})
    scores = []
    for scope, method in configurations:
        group = [r for r in rows if (r['scope'], r['method']) == (scope, method)]
        if group:
            scores.append({'scope': scope, 'method': method, 'holdout_count': len(group),
                'mae_mcm_d': statistics.mean(abs(r['error_mcm_d']) for r in group),
                'rmse_mcm_d': statistics.mean(r['error_mcm_d']**2 for r in group)**.5,
                'bias_mcm_d': statistics.mean(r['error_mcm_d'] for r in group),
                'empirical_10_90_range_coverage': statistics.mean(r['in_range'] for r in group)})
    objective = 'rmse_mcm_d' if target.startswith('new_unplanned') else 'mae_mcm_d'
    ranked = sorted(scores, key=lambda s: (s[objective], abs(s['bias_mcm_d']), s['method'] != 'Mean'))
    return {'method': 'Rolling origin; training outcomes must be strictly before each held-out review. Common holdouts across all four estimators.',
        'target': target, 'selection_objective':objective, 'scores': scores, 'predictions': rows,
        'selected': ranked[0] if ranked and ranked[0]['holdout_count'] >= 3 else None,
        'limitation': 'Small, dependent monthly sample. Empirical ranges are not calibrated probabilities; no production-loss backtest is implied.'}


def estimate(samples, month, as_of, remaining, method='Rolling validation choice', scope='Rolling validation choice',
             target='remaining_days_rate_revision_mcm_d'):
    cutoff = as_of + 'T23:59:59'
    # Future outcomes are removed before model selection as well as final fitting.
    known = [s for s in samples if s['outcome_cutoff'] < cutoff]
    validation = backtest(known, remaining, target)
    selected = validation['selected']
    selected_scope = (selected['scope'] if selected else 'Same month') if scope == 'Rolling validation choice' else scope
    selected_method = (selected['method'] if selected else 'Mean') if method == 'Rolling validation choice' else method
    if selected_scope not in ('Same month', 'Same season') or selected_method not in ('Mean', 'Median'):
        raise ValueError('Unsupported maintenance estimator')
    train = eligible(known, cutoff, int(month[5:7]), remaining, selected_scope, target)
    if len(train)<3 and scope=='Rolling validation choice' and selected is None:
        seasonal = eligible(known,cutoff,int(month[5:7]),remaining,'Same season',target)
        if len(seasonal)>=3:
            train,selected_scope = seasonal,'Same season'
    values = [s[target] for s in train]
    supported = len(values) >= 3 and remaining > 0
    central = (statistics.mean(values) if selected_method == 'Mean' else statistics.median(values)) if supported else None
    days = calendar.monthrange(int(month[:4]), int(month[5:7]))[1]
    recent = [s[target] for s in train if int(s['month'][:4]) >= int(month[:4]) - 2]
    older = [s[target] for s in train if int(s['month'][:4]) < int(month[:4]) - 2]
    positive = [v for v in values if v > 0]
    event_samples = [s['classification'] for s in train if s.get('classification',{}).get('supported')]
    return {'version': VERSION, 'target': target, 'supported': supported,
        'value_type': 'newly announced unplanned event-capacity envelope; not an exact system-capacity sum' if target.startswith('new_unplanned') else 'unclassified net unavailable-capacity revisions',
        'method': selected_method, 'sample_scope': selected_scope, 'sample_count': len(train),
        'selection': 'Rolling validation choice' if selected and method == scope == 'Rolling validation choice' else 'Explicit analyst comparison or small-sample empirical fallback',
        'central_remaining_mcm_d': central, 'central_full_month_mcm_d': central * remaining / days if supported else None,
        'mean_remaining_mcm_d': statistics.mean(values) if values else None,
        'median_remaining_mcm_d': statistics.median(values) if values else None,
        'positive_revision_frequency': len(positive) / len(values) if values else None,
        'positive_severity_mean_mcm_d': statistics.mean(positive) if positive else None,
        'probability_weighted_positive_revision_mcm_d': sum(positive) / len(values) if values else None,
        'event_frequency':statistics.mean(s['new_event_count']>0 for s in event_samples) if event_samples else None,
        'mean_new_event_families':statistics.mean(s['new_event_count'] for s in event_samples) if event_samples else None,
        'mean_remaining_exposed_calendar_days':statistics.mean(s['exposed_days'] for s in event_samples) if event_samples else None,
        'observed_range_remaining_mcm_d': [min(values), max(values)] if values else None,
        'empirical_10_90_remaining_mcm_d': [quantile(values, .1), quantile(values, .9)] if supported else None,
        'recent_vs_older': {'recent_count':len(recent), 'recent_mean_mcm_d':statistics.mean(recent) if recent else None,
            'older_count':len(older), 'older_mean_mcm_d':statistics.mean(older) if older else None,
            'comparability': 'Same aggregate source, calendar season and remaining horizon. Facility configuration and reporting-regime stability are not fully verified; inspect recent/older differences.'},
        'samples': train, 'backtest': validation, 'estimated_production_loss_mcm_d': None,
        'production_conversion': 'Not established. Capacity revisions are never passed to Production as gas losses.'}


def assessment(evidence, diagnostics, method='Rolling validation choice', scope='Rolling validation choice'):
    samples = evidence.get('forecast_history', {}).get('samples', [])
    arguments = (samples, diagnostics['data_as_of'][:7], diagnostics['data_as_of'], diagnostics['remaining_days'])
    net = estimate(*arguments, method=method, scope=scope)
    unplanned = estimate(*arguments, method=method, scope=scope, target='new_unplanned_remaining_mcm_d')
    upper = estimate(*arguments, method=unplanned['method'], scope=unplanned['sample_scope'], target='new_unplanned_upper_remaining_mcm_d')
    unplanned['aggregation_sensitivity_upper_remaining_mcm_d'] = upper['central_remaining_mcm_d']
    unplanned['aggregation_definition'] = 'Daily maximum new-event asset exposure, net of known same-asset restrictions; an envelope, not an exact system-capacity sum. Asset-sum sensitivity is separate.'
    from . import total_maintenance
    return {'net_revisions':net,'new_unplanned':unplanned,
        'monthly_reconciliation':total_maintenance.reconcile(evidence,diagnostics,net,unplanned,
            allow_analogue=method==scope=='Rolling validation choice'),
        'scheduled_remaining_capacity_mcm_d':evidence.get('remaining_scheduled_mean_mcm_d'),
        'estimated_production_loss_mcm_d':None,
        'production_impact_status':'No validated capacity-to-production conversion; use a separately declared analyst loss scenario.'}


def daily_exposure_fallback(samples, month, as_of, remaining):
    """Deterministic same-season daily exposure when exact-horizon risk is absent.

    Each historical month contributes its longest complete classified window
    once. Zero-exposure days stay in the denominator. This transfers an average
    daily new-event capacity envelope, not an event calendar or net revisions.
    The protected 2026 outcomes are not used to establish this fallback.
    """
    selected = {}
    cutoff = as_of + 'T23:59:59'
    for sample in samples:
        classification = sample.get('classification', {})
        profile = classification.get('daily_envelope_mcm_d', {})
        period = sample['month']
        days = calendar.monthrange(int(period[:4]), int(period[5:7]))[1]
        origin_day = int(sample['origin_cutoff'][8:10])
        expected = {f'{period}-{d:02}' for d in range(origin_day + 1, days + 1)}
        if not (sample.get('complete') and classification.get('supported') and profile
                and sample['origin_cutoff'] < sample['outcome_cutoff'] < cutoff
                and sample['origin_cutoff'][:7] == period
                and sample['outcome_cutoff'][:10] > f'{period}-{days:02}'
                and int(period[:4]) < 2026 and int(period[:4]) >= int(month[:4])-5
                and int(period[5:7]) in season(int(month[5:7]))
                and set(profile) == expected and len(profile) == sample.get('remaining_days')
                and all(numeric(v) and v >= 0 for v in profile.values())):
            continue
        prior = selected.get(period)
        if prior is not None and sample['origin_cutoff'] == prior['origin_cutoff'] and profile != prior['classification']['daily_envelope_mcm_d']:
            raise ValueError('Conflicting historical classified exposure for the same origin')
        if prior is None or len(profile) > len(prior['classification']['daily_envelope_mcm_d']):
            selected[period] = sample
    train = [selected[k] for k in sorted(selected)]
    exposure = sum(len(s['classification']['daily_envelope_mcm_d']) for s in train)
    volume = sum(sum(s['classification']['daily_envelope_mcm_d'].values()) for s in train)
    supported = len(train) >= 3 and remaining > 0
    central = volume / exposure if supported else None
    days = calendar.monthrange(int(month[:4]), int(month[5:7]))[1]
    return {'version': VERSION, 'target': 'new_unplanned_remaining_mcm_d', 'supported': supported,
        'method': 'Same-season daily exposure fallback', 'sample_scope': 'Same season',
        'selection': 'Deterministic fallback; no current-production tuning or horizon-mismatched monthly estimate',
        'central_remaining_mcm_d': central,
        'central_full_month_mcm_d': central*remaining/days if supported else None,
        'sample_count': len(train), 'eligible_daily_exposure_days': exposure,
        'historical_capacity_volume_mcm': volume, 'applied_remaining_days': remaining,
        'samples': train, 'backtest': {'scores': [], 'selected': None},
        'empirical_10_90_remaining_mcm_d': None, 'fallback': True,
        'value_type': 'New unplanned event-family daily capacity envelope; not measured production loss',
        'limitation': 'Daily exposure transfers across remaining horizons; announcement hazard is not constant in reality. No dated future event profile is inferred.',
        'production_conversion': 'Apply the existing standard production-loss conversion once, then remaining/month weighting once'}


def workflow_assessment(evidence, diagnostics, method='Rolling validation choice', scope='Rolling validation choice'):
    """Existing exact-horizon estimator first; authorised exposure fallback only."""
    result = assessment(evidence, diagnostics, method, scope)
    if not result['new_unplanned']['supported'] and diagnostics['remaining_days']:
        samples = evidence.get('forecast_history', {}).get('samples', []) + evidence.get('exposure_history', {}).get('samples', [])
        fallback = daily_exposure_fallback(samples, diagnostics['data_as_of'][:7], diagnostics['data_as_of'], diagnostics['remaining_days'])
        fallback['exact_horizon_unavailable'] = {k:v for k,v in result['new_unplanned'].items() if k not in ('samples', 'backtest')}
        result['new_unplanned'] = fallback
    return result
