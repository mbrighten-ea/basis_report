"""Observed-data boundary, separate from workbook forecasts and maintenance reads.

The live aggregate reproduces the dashboard's existing Tracking measure.
This empirical match does not establish wider saleable-production scope or a gas day.
Snapshots are append-only and saved reviews embed their original observations.
"""
import calendar
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from zoneinfo import ZoneInfo

from . import sources
from .production import numeric
from .workbooks import state_path, write_json

TTL_SECONDS = 3600
NATIONAL_SOURCE = {
    'sid': r'teams\natural_gas\EU_dashboard\norwegian_imports_actual',
    'provider': 'Gassco', 'definition': 'Daily aggregate empirically matching workbook Tracking',
    'scope': 'Existing dashboard Gassco-scope Tracking measure; wider saleable-production scope unverified',
    'unit': 'mcm', 'frequency': 'daily', 'lifecycle_stage': 'actual', 'country': 'Norway',
    'verified': True, 'acceptance': 'same_date_tracking', 'day_basis': 'date_label',
    'timezone': None, 'day_start_hour': None,
    'evidence': '20261103-01: 31 overlapping days, 29 same-vintage matches and two verified revisions; docs/norway-production-actuals.md',
    'metadata': {'description': 'EU dashboard, Norwegian imports actuals'},
    'unverified': ['destination coverage', 'gas-day start/timezone', 'publication policy',
        'wider net/saleable production boundary'],
}
BLOCKER = 'Live actuals unavailable; showing dated workbook Tracking observations, frozen at workbook capture.'


def identity(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def compare_tracking(workbook_rows, observations, *, recording_decimals=2, revisions=None):
    """Same labelled dates, unchanged values, and explicitly evidenced revisions.

    Precision affects the match flag only; errors always use unrounded values.
    Shift diagnostics compare alternative labels without shifting any input.
    """
    actual = {}
    for row in observations:
        day, value = row['date'], row['actual_mcm_d']
        date.fromisoformat(day)
        if not numeric(value) or value < 0 or day in actual and actual[day] != value:
            raise ValueError('Invalid or conflicting comparison observation')
        actual[day] = value
    rows, differences = [], []
    revisions = revisions or {}
    for row in workbook_rows:
        day, workbook = row['date'], row['total']
        value = actual.get(day)
        if not numeric(workbook):
            raise ValueError('Invalid Tracking comparator')
        difference = value-workbook if value is not None else None
        same = value is not None and round(value,recording_decimals)==round(workbook,recording_decimals)
        revision = revisions.get(day)
        revised = revision and abs(revision['at_workbook_vintage']-workbook)<1e-8
        flag = 'match' if same else 'revision' if value is not None and revised else 'missing' if value is None else 'mismatch'
        explanation = ('Same value within floating-point tolerance' if abs(difference or 0)<1e-8 else
            'Matches only at stated recording precision') if same else revision['explanation'] if flag=='revision' else flag
        rows.append({'date':day,'workbook_value':workbook,'shooju_value':value,
            'signed_difference':difference,'flag':flag,'explanation':explanation})
        if difference is not None:
            differences.append(difference)
    shifts = {}
    for offset in (-1,0,1):
        errors = [actual[shifted]-r['total'] for r in workbook_rows
            if (shifted:=(date.fromisoformat(r['date'])+timedelta(days=offset)).isoformat()) in actual]
        shifts[str(offset)] = {'overlap':len(errors),
            'mean_absolute_error':sum(abs(v) for v in errors)/len(errors) if errors else None}
    count = len(differences)
    return {'rows':rows,'overlapping_days':count,'recording_decimals':recording_decimals,
        'match_rate':sum(r['flag']=='match' for r in rows)/count if count else None,
        'explained_revisions':sum(r['flag']=='revision' for r in rows),
        'mean_absolute_error':sum(abs(v) for v in differences)/count if count else None,
        'maximum_absolute_error':max(map(abs,differences),default=None),
        'bias':sum(differences)/count if count else None,
        'missing_dates':[r['date'] for r in rows if r['flag']=='missing'],
        'provider_only_dates':sorted(set(actual)-{r['date'] for r in workbook_rows}),
        'date_shift_diagnostics':shifts}


def validate_source(source):
    required = ('sid', 'provider', 'definition', 'scope',
        'unit', 'evidence', 'verified', 'frequency', 'lifecycle_stage', 'country', 'metadata')
    if not source or any(k not in source for k in required) or source['verified'] is not True:
        raise ValueError('No verified national daily actuals mapping')
    if (source['frequency'] != 'daily' or source['lifecycle_stage'] != 'actual'
            or source['country'] != 'Norway' or source['unit'] not in ('mcm', 'mcm_d', 'bcm')
            or not isinstance(source['metadata'], dict) or not source['metadata']
            or any(not isinstance(source[k], str) or not source[k].strip()
                for k in ('sid', 'provider', 'definition', 'scope', 'evidence'))):
        raise ValueError('Incompatible national daily actuals contract')
    if source.get('acceptance') == 'same_date_tracking':
        if source.get('day_basis') != 'date_label':
            raise ValueError('Empirical Tracking mapping requires unchanged date labels')
    else:
        if not isinstance(source.get('day_start_hour'), int) or not 0 <= source['day_start_hour'] < 24:
            raise ValueError('Missing verified reporting-day convention')
        ZoneInfo(source['timezone'])


def request_parameters(source, month, retrieved_at):
    validate_source(source)
    first = date.fromisoformat(month + '-01')
    stamp = datetime.fromisoformat(retrieved_at)
    if stamp.tzinfo is None:
        raise ValueError('Retrieval time must include timezone')
    return {'sid': source['sid'], 'df': first.isoformat(),
        'dt': first.replace(day=calendar.monthrange(first.year, first.month)[1]).isoformat(),
        'cutoff': stamp.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')}


def normalize(response, source, month, retrieved_at):
    """Accept only complete, date-labelled days; never average intraday points.

    A daily mcm volume divided by its one labelled reporting day is mcm/d.
    Monthly bcm and intraday rates require different adapters and are rejected.
    Duplicate identical dates collapse; conflicting duplicates fail closed.
    """
    request = request_parameters(source, month, retrieved_at)
    fields = response.get('fields', {})
    if response.get('sid', '').split('@', 1)[0].lower() != source['sid'].lower():
        raise ValueError('Actuals SID mismatch')
    expected = {'unit': source['unit'], 'frequency': 'daily', 'lifecycle_stage': 'actual',
        'country': 'Norway', 'source': source['provider']}
    if any(fields.get(k) != v for k, v in expected.items()):
        raise ValueError('Actuals definition/metadata mismatch')
    empirical = source.get('acceptance') == 'same_date_tracking'
    if not empirical and any(fields.get(k) != v for k, v in source['metadata'].items()):
        raise ValueError('Actuals scope/definition metadata changed')
    stamp = datetime.fromisoformat(retrieved_at)
    # A conservative date-label cutoff, not an invented physical gas-day boundary.
    if empirical:
        complete_through = stamp.astimezone(timezone.utc).date() - timedelta(days=1)
    else:
        local = stamp.astimezone(ZoneInfo(source['timezone']))
        complete_through = (local - timedelta(hours=source['day_start_hour'])).date() - timedelta(days=1)
    points = response.get('points', {})
    items = points.items() if isinstance(points, dict) else points
    values, excluded = {}, []
    for label, raw in items:
        dt = datetime.fromisoformat(str(label))
        if dt.tzinfo is not None and not empirical:
            dt = dt.astimezone(ZoneInfo(source['timezone']))
        if (dt.hour, dt.minute, dt.second, dt.microsecond) != (0, 0, 0, 0):
            raise ValueError('Expected daily date labels, not intraday observations')
        day = dt.date().isoformat()
        details = raw if isinstance(raw, dict) else {'value': raw}
        published = details.get('published_at')
        if published and (datetime.fromisoformat(published).tzinfo is None
                or datetime.fromisoformat(published) > stamp):
            excluded.append({'date': day, 'reason': 'publication unavailable at retrieval'})
            continue
        if day[:7] != month or dt.date() > complete_through or details.get('complete') is False:
            excluded.append({'date': day, 'reason': 'outside complete reporting days'})
            continue
        value = details.get('value')
        if value is None:
            excluded.append({'date': day, 'reason': 'missing observation'})
            continue
        if not numeric(value) or value < 0:
            raise ValueError('Invalid daily observation')
        value = float(value) * (1000 if source['unit'] == 'bcm' else 1)
        if day in values and values[day] != value:
            raise ValueError('Conflicting duplicate daily actuals')
        values[day] = value
    if not values:
        raise ValueError('No complete observed production days')
    last = max(values)
    missing = [month + f'-{d:02}' for d in range(1, int(last[-2:]) + 1)
        if month + f'-{d:02}' not in values]
    snapshot = {'source': deepcopy(source), 'month': month, 'request': request,
        'retrieved_at': retrieved_at, 'source_publication_at': response.get('publication_at'),
        'provider_updated_at': fields.get('meta.updated_at'),
        'observation_cutoff': last, 'unit': 'mcm/d', 'missing_dates': missing,
        'observations': [{'date': d, 'actual_mcm_d': values[d]} for d in sorted(values)],
        'excluded': excluded, 'content_sha256': identity(response),
        'original_response': deepcopy(response),
        'cutoff_policy': 'Exclude current/future UTC date labels and explicitly partial points; physical gas-day convention unverified'
            if empirical else 'Verified source reporting-day convention',
        'publication_note': 'Retrieval time is not a source publication time'}
    snapshot['snapshot_id'] = identity(snapshot)
    return snapshot


def folder(state, source, month):
    return state_path(state) / 'production_actuals' / identity(source) / month


def latest(state, source, month):
    validate_source(source)
    records = []
    for path in folder(state, source, month).glob('*.json'):
        record = json.loads(path.read_text(encoding='utf-8'))
        if record.get('source') != source or record.get('month') != month:
            raise ValueError('Actuals cache identity mismatch')
        if identity({k: v for k, v in record.items() if k != 'snapshot_id'}) != record['snapshot_id']:
            raise ValueError('Actuals snapshot content mismatch')
        records.append(record)
    return max(records, key=lambda r: r['retrieved_at'], default=None)


def fetch(source, request):
    """One explicit read through the existing credential/provider adapter."""
    from eod.extract import fetch as provider_fetch
    return provider_fetch(sources.connection(), source['sid'], request['cutoff'], request['df'], request['dt'])


def refresh(state, source, month, *, now=None, force=False, loader=None):
    """Whole-month overlap detects revisions; failed responses retain valid cache."""
    if source is None:
        return {'snapshot': None, 'status': 'disabled', 'message': BLOCKER}
    loader = loader or fetch
    validate_source(source)
    stamp = datetime.fromisoformat(now).astimezone(timezone.utc).isoformat() if now else datetime.now(timezone.utc).isoformat()
    prior = latest(state, source, month)
    age = (datetime.fromisoformat(stamp) - datetime.fromisoformat(prior['retrieved_at'])).total_seconds() if prior else None
    if not force and prior and age <= TTL_SECONDS:
        return {'snapshot': prior, 'status': 'cached', 'message': 'Last successful Shooju observations'}
    if not sources.network_allowed():
        return {'snapshot': prior, 'status': 'offline', 'message': 'Offline replay; no actuals request'}
    try:
        response = loader(source, request_parameters(source, month, stamp))
        current = normalize(response, source, month, stamp)
        # A delayed request must not supersede a newer successful capture.
        newest = latest(state, source, month)
        if newest and newest['retrieved_at'] > stamp:
            return {'snapshot': newest, 'status': 'cached', 'message': 'Newer actuals capture retained'}
        if newest and (current['observation_cutoff'] < newest['observation_cutoff']
                or set(r['date'] for r in newest['observations']) - set(r['date'] for r in current['observations'])):
            raise ValueError('Response would remove previously reported days')
        revised = [r['date'] for r in current['observations'] if newest and any(
            p['date'] == r['date'] and p['actual_mcm_d'] != r['actual_mcm_d'] for p in newest['observations'])]
        current['previous_snapshot_id'] = newest['snapshot_id'] if newest else None
        current['revisions'] = [{'date': day,
            'previous_mcm_d': next(r['actual_mcm_d'] for r in newest['observations'] if r['date']==day),
            'actual_mcm_d': next(r['actual_mcm_d'] for r in current['observations'] if r['date']==day)} for day in revised]
        current['snapshot_id'] = identity({k:v for k,v in current.items() if k != 'snapshot_id'})
        path = folder(state, source, month) / (current['snapshot_id'] + '.json')
        if not path.exists():
            write_json(path, current)
        return {'snapshot': current, 'status': 'updated', 'revised_dates': revised,
            'message': 'Shooju observations refreshed' + ('; earlier days revised' if revised else '')}
    except Exception as exc:
        # Provider exceptions can contain authentication/query details: expose type only.
        return {'snapshot': latest(state, source, month) or prior, 'status': 'error',
            'message': 'Actuals refresh failed (' + type(exc).__name__ + '); last successful observations retained'}


def session_actuals(session, state, bundle, *, force=False, source=None, loader=None, now=None):
    """At most one opening fetch; widgets/navigation never check the TTL again."""
    if bundle.get('actuals_replay'):
        return {'snapshot': bundle.get('actuals_snapshot'), 'status': 'replay',
            'message': 'Saved actuals evidence; refresh disabled during replay'}
    key = identity({'source': source, 'month': bundle['reporting_month'], 'forecast': bundle['registration_id']})
    results = session.setdefault('actuals_sessions', {})
    if force or key not in results:
        results[key] = refresh(state, source, bundle['reporting_month'], force=force, loader=loader, now=now)
    return results[key]


def observation_window(snapshot, cutoff):
    """Select an earlier observation window without inventing a source vintage."""
    date.fromisoformat(cutoff)
    if cutoff >= snapshot['observation_cutoff']:
        return snapshot
    result=deepcopy(snapshot)
    rows=[r for r in snapshot['observations'] if r['date']<=cutoff]
    if not rows:raise ValueError('No complete actuals in the selected observation window')
    result.update(observations=rows,observation_cutoff=rows[-1]['date'],
        parent_snapshot_id=snapshot['snapshot_id'],selected_observation_cutoff=cutoff,
        window_note='Observation dates limited by analyst; original retrieval and source revision cutoff retained')
    result['missing_dates']=[d for d in snapshot['missing_dates'] if d<=result['observation_cutoff']]
    result['excluded']=[*snapshot.get('excluded',[]),*[
        {'date':r['date'],'reason':'After selected review observation cutoff'}
        for r in snapshot['observations'] if r['date']>cutoff]]
    result['snapshot_id']=identity({k:v for k,v in result.items() if k!='snapshot_id'})
    return result


def status(bundle, result):
    forecast = bundle['sources']['production']
    saved = forecast.get('workbook_last_saved_at') or 'unknown'
    registered = forecast.get('registered_at') or 'unknown'
    snapshot = result.get('snapshot')
    cutoff = snapshot['observation_cutoff'] if snapshot else bundle['production']['diagnostics']['data_as_of']
    origin = 'Shooju (validated against workbook Tracking)' if snapshot else 'workbook Tracking; frozen'
    return (f'Forecast snapshot registered {registered}. Workbook last saved {saved}.',
            f'Actuals through {cutoff} · {origin}')


def advance_assumptions(controls, old_diagnostics, diagnostics):
    """Consume elapsed dates without reapplying their selected future losses.

    Scalar loss volumes already mean a uniform remaining-day spread in the
    existing engine. Preserve that rate on the surviving dates; never move a
    consumed loss volume into the future. Keep the original controls as evidence.
    """
    if diagnostics['data_as_of'] <= old_diagnostics['data_as_of']:
        return
    dates = [diagnostics['data_as_of'][:7] + f'-{day:02}'
        for day in range(diagnostics['elapsed_days'] + 1, diagnostics['days_in_month'] + 1)]
    controls.setdefault('actuals_rollforward', []).append({'from':old_diagnostics['data_as_of'],
        'through':diagnostics['data_as_of'], 'forecast_inputs':deepcopy(controls.get('forecast_inputs', {})),
        'known_maintenance_change':deepcopy(controls.get('known_maintenance_change'))})
    known = controls.get('known_maintenance_change')
    if known:
        if not dates or known['end'] < dates[0]:
            controls['known_maintenance_change'] = None
        else:
            controls['known_maintenance_change'] = {**known, 'start':max(known['start'], dates[0])}
    inputs = deepcopy(controls.get('forecast_inputs', {}))
    for key in ('remaining_daily_net_production_mcm_d', 'embedded_daily_production_loss_mcm_d'):
        if isinstance(inputs.get(key), dict):
            inputs[key] = {d:v for d,v in inputs[key].items() if d in dates}
    losses = []
    for original in inputs.get('losses', []):
        loss = deepcopy(original)
        profile = loss.get('daily_production_loss_mcm_d')
        if profile is None and old_diagnostics['remaining_days']:
            volume = loss.get('total_lost_volume_mcm')
            if volume is None:
                volume = loss['full_month_average_loss_mcm_d'] * diagnostics['days_in_month']
            profile = {d:volume / old_diagnostics['remaining_days'] for d in dates}
            loss.pop('total_lost_volume_mcm', None)
            loss.pop('full_month_average_loss_mcm_d', None)
        profile = {d:v for d,v in (profile or {}).items() if d in dates}
        if profile:
            loss['daily_production_loss_mcm_d'] = profile
            losses.append(loss)
    if 'losses' in inputs:
        inputs['losses'] = losses
    controls['forecast_inputs'] = inputs


def attach(bundle, snapshot, *, maintenance_history=None):
    """Recompute through the existing engine; never reconstruct the forecast path.

    requested_as_of remains the draft/forecast origin, so advancing observations
    cannot clear selections. Diagnostics carry the independent actual cutoff.
    Matching-horizon maintenance history must come from saved evidence, not from
    rolling an old as-of event catalogue forward or reusing a different horizon.
    """
    from . import production, forecast, maintenance_forecast
    validate_source(snapshot['source'])
    if identity({k:v for k,v in snapshot.items() if k != 'snapshot_id'}) != snapshot['snapshot_id']:
        raise ValueError('Actuals snapshot content mismatch')
    if snapshot['month'] != bundle['reporting_month']:
        raise ValueError('No matching workbook forecast for actuals month')
    # Copy only the branches changed below. The field registry and field reviews
    # (~100 MB of the bundle) are shared read-only with the input; deep-copying
    # them took several seconds per actuals refresh without changing any output.
    result = {**bundle, 'production': dict(bundle['production']),
              'maintenance': deepcopy(bundle['maintenance'])}
    for key in ('mtd_reconciliation', 'operating_assumptions'):
        if key in result['production']:
            result['production'][key] = deepcopy(result['production'][key])
    if 'warnings' in result:
        result['warnings'] = list(result['warnings'])
    daily = deepcopy(snapshot['observations'])
    d = production.diagnostics(bundle['production']['diagnostics']['forecast_mcm_d'],
        sum(r['actual_mcm_d'] for r in daily) / len(daily), snapshot['month'], [r['date'] for r in daily])
    d['review_as_of'] = snapshot['observation_cutoff']
    result['production'].update(diagnostics=d, daily_comparison=daily)
    comparison = result['production'].get('mtd_reconciliation')
    if comparison:
        original = comparison.setdefault('frozen_workbook_comparison',deepcopy(comparison))
        dates = [r['date'] for r in daily]
        same_window = dates == original.get('dashboard_dates')
        comparison.update(dashboard_mcm_d=d['actual_mtd_mcm_d'], dashboard_days=len(daily),
            dashboard_dates=dates,dashboard_volume_bcm=sum(r['actual_mcm_d'] for r in daily)/1000,
            difference_mcm_d=(comparison['workbook_cached_mcm_d']-d['actual_mtd_mcm_d'])
                if numeric(comparison.get('workbook_cached_mcm_d')) else None,
            matched_dashboard_mcm_d=d['actual_mtd_mcm_d'] if same_window else None,
            matched_workbook_mcm_d=original.get('matched_workbook_mcm_d') if same_window else None,
            notice='Workbook actual MTD is a frozen cache; the independent actuals snapshot has its own dates and vintage.')
        if original.get('tracking_actuals'):
            from .mtd_reconciliation import tracking_assessment
            comparison['tracking_actuals']=tracking_assessment(original['tracking_actuals']['workbook_observations'],daily)
        if original.get('workbook_source_observations'):
            from .mtd_reconciliation import source_window
            window=source_window(comparison['workbook_cached_mcm_d'],original['workbook_source_observations'],daily)
            if window:
                comparison['source_window_reconciliation']=window
                comparison['matched_workbook_mcm_d']=window['workbook_source_on_actual_dates_mcm_d']
                comparison['matched_dashboard_mcm_d']=d['actual_mtd_mcm_d']
    result['actuals_snapshot'] = deepcopy(snapshot)
    result['source_run_id'] = bundle.get('source_run_id', bundle['run_id'])
    result['data_as_of'] = snapshot['observation_cutoff']
    if maintenance_history is not None:
        # Keep verified historical daily exposure when the exact horizon moves.
        # It is not rolled forward as a monthly estimate; the workflow's labelled
        # fallback revalidates each original classification and exposure date.
        previous = (bundle['maintenance'].get('exposure_history', {}).get('samples', [])
                    + bundle['maintenance'].get('forecast_history', {}).get('samples', []))
        unique = {(s['month'], s['origin_cutoff'], s['outcome_cutoff']): s for s in previous}
        result['maintenance']['exposure_history'] = {'samples': deepcopy(list(unique.values())),
            'source_run_id': bundle.get('source_run_id', bundle.get('run_id')),
            'definition': 'Original historical daily exposure windows; not an exact-horizon forecast'}
        result['maintenance']['forecast_history'] = deepcopy(maintenance_history)
    result['run_id'] = identity({'forecast_run':result['source_run_id'],'actuals':snapshot['snapshot_id'],
        'workbook_calendar':identity(result['maintenance'].get('workbook_calendar')),
        'maintenance_history':identity(result['maintenance'].get('forecast_history')),
        'known_maintenance':identity({k:result['maintenance'].get(k) for k in
            ('as_of','requested_vintage_cutoff','daily_unavailability','events','site_impact')})})
    estimate = maintenance_forecast.assessment(result['maintenance'], d)
    old_risk=bundle['maintenance'].get('selected_forecast',{}).get('new_unplanned',{})
    if not estimate['new_unplanned']['supported'] and old_risk.get('supported'):
        result['maintenance']['prior_risk_sensitivity']={
            'as_of':bundle['production']['diagnostics']['data_as_of'],
            'remaining_days':bundle['production']['diagnostics']['remaining_days'],
            'capacity_mcm_d':old_risk['central_remaining_mcm_d'],
            'history_sha256':identity(bundle['maintenance'].get('forecast_history')),
            'source_run_id':bundle['run_id'],'status':'Prior vintage only; not a current-cutoff estimate'}
    active = {'forecast_inputs':deepcopy(result['production'].get('operating_assumptions', {}))}
    advance_assumptions(active, bundle['production']['diagnostics'], d)
    inputs = active['forecast_inputs']
    result['production']['operating_assumptions'] = inputs
    result['actuals_assumptions_rollforward'] = active.get('actuals_rollforward', [])
    standard = forecast.standard_maintenance(result['maintenance'], d, estimate['new_unplanned'], operating_assumptions=inputs)
    bridge = forecast.monthly_review(d, daily, inputs, estimate['new_unplanned'], standard['controls'],
        site_impact=result['maintenance'].get('site_impact'), workbook_calendar=result['maintenance'].get('workbook_calendar'))
    result['production']['conditional_forecast'] = bridge['scenario_outlook']
    result['production'].pop('recommended_package',None)
    result['forecast_discrepancy_bridge']={k:v for k,v in bridge.items()
        if k not in ('baseline_outlook','scenario_outlook','central_outlook')}
    saved=result['maintenance'].get('selected_scenario',{})
    for controls in (saved.get('controls',{}),saved.get('standard',{}).get('controls',{})):
        for obsolete in ('operating_deviation_persistence','known_recovery_fraction'):
            controls.pop(obsolete,None)
    if saved:
        # This is a derived live copy. Keep its export consistent with the same
        # reconciliation; the original saved review remains immutable.
        saved['production_outlook']=deepcopy(bridge['scenario_outlook'])
        saved['actuals_as_of']=snapshot['observation_cutoff']
    result['maintenance']['selected_forecast'] = estimate
    result['maintenance']['production_rates'] = bridge['maintenance_impact_summary']
    if d['remaining_days'] and not estimate['new_unplanned']['supported']:
        result['warnings'] = [*result.get('warnings', []),
            'Additional maintenance risk unavailable for this actuals horizon; no zero-loss inference. Load matching saved history or select an explicit assumption.']
    return result
