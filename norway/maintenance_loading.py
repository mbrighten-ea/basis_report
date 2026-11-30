"""Bounded, read-only loading of maintenance evidence for an active review.

One attempt per source/date context in a dashboard session. Navigation and failed
reruns cannot start a request loop; an explicit retry is available on failure.
"""
from functools import lru_cache
import hashlib
import json
from pathlib import Path

from . import maintenance, maintenance_workflow, sources, performance
from .workbooks import opened

# Captured at import so a test patch of maintenance_workflow.calculate is
# detected and its stub output is never written to the persistent cache.
GENUINE_CALCULATE = maintenance_workflow.calculate

VERSION = 'maintenance-load-4'
WORKFLOW_CONTEXT_VERSION = 'physical-workflow-7'


def verified_notice_snapshot(snapshot, month, as_of):
    from .analysis.maintenance_shadow_inputs import utc_timestamp
    events = (snapshot or {}).get('events') or {}
    cutoff = events.get('source_asof_query') or events.get('cutoff') or (snapshot or {}).get('as_of')
    return bool(events.get('forecast_month') == month and events.get('records')
        and events.get('retrieved_at') and cutoff and utc_timestamp(cutoff) <= utc_timestamp(as_of))


def notice_cache(state, identity, month, as_of):
    import hashlib
    import json
    from .workbooks import state_path
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    folder = state_path(state) / 'source_cache' / 'operational' / key
    paths = sorted(folder.glob('*.json'), reverse=True)
    latest_invalid = False
    for index, path in enumerate(paths):
        record = json.loads(path.read_text(encoding='utf-8'))
        snapshot = record.get('data')
        valid = record.get('identity') == identity and verified_notice_snapshot(snapshot, month, as_of)
        if index == 0:
            latest_invalid = not valid
        if valid:
            return snapshot, latest_invalid
    return None, latest_invalid


@lru_cache(maxsize=4)
def _source_digest(signature):
    digest = hashlib.sha256()
    for name, _, _ in signature:
        path = Path(name)
        digest.update(path.parent.name.encode() + b'/' + path.name.encode() + b'\0' + path.read_bytes())
    return digest.hexdigest()


def calculation_code_identity():
    """Hash of the norway and norway/analysis Python sources (~0.04 s).

    review.code_version() covers norway/*.py only, but the workflow also relies
    on norway/analysis/*.py. Any edit to either invalidates saved calculations.
    Size/mtime select the memoised content hash; content is still hashed.
    """
    package = Path(__file__).parent
    paths = sorted([*package.glob('*.py'), *(package / 'analysis').glob('*.py')])
    return _source_digest(tuple((str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in paths))


def calculate_workflow(state, snapshot, book, registration_id, observed_dates):
    """Reuse an identical pure calculation from an earlier dashboard session.

    maintenance_workflow.calculate depends only on the notice snapshot, the
    production workbook and the observed dates. The key hashes all three plus
    the code, so a new notice capture, workbook, actuals window or code change
    always recalculates. Entries are append-only, like the source cache.
    """
    from . import maintenance_workflow, production_actuals
    from .workbooks import publish_json, read_saved_json, state_path
    calculator = maintenance_workflow.calculate
    genuine = calculator is GENUINE_CALCULATE
    key = production_actuals.identity({'version': maintenance_workflow.VERSION, 'snapshot': snapshot,
        'registration_id': registration_id, 'observed_dates': observed_dates, 'code': calculation_code_identity()})
    path = state_path(state) / 'workflow_cache' / (key + '.json')
    if genuine:
        with performance.measure('maintenance.saved_calculation'):
            saved = read_saved_json(path)
        if saved is not None and saved.get('schema_version') == maintenance_workflow.VERSION:
            return saved
    with performance.measure('maintenance.calculate'):
        workflow = calculator(snapshot, book, observed_dates)
    # Never persist a substituted (e.g. test-stubbed) or incomplete result.
    # Offline replays and tests may reuse saved entries but never add to the store.
    if (not genuine or workflow.get('schema_version') != maintenance_workflow.VERSION
            or not sources.network_allowed()):
        return workflow
    publish_json(path, workflow)
    return workflow


@performance.timed('maintenance.workflow')
def workflow_context(state, bundle, book, attempts, *, retry=False, live=True):
    """One bounded current-month capture, then pure assembly; no widget I/O loop.

    Uses the existing snapshot adapter and immutable source cache. A failed read
    keeps the last verifiable capture with its original timestamps and warning.
    The workbook registration is pinned independently of refreshed observations.
    """
    from copy import deepcopy
    from datetime import datetime, timezone
    from . import maintenance_workflow, production_actuals
    from .analysis.maintenance_shadow_inputs import refresh_snapshot, read_json, utc_timestamp, ROOT
    now = datetime.now(timezone.utc).isoformat()
    manual = bundle.get('reporting_context', {}).get('manual_override')
    as_of = min(bundle['requested_as_of']+'T23:59:59+00:00', now) if manual else now
    identity = {'reader': maintenance_workflow.VERSION, 'month': bundle['reporting_month'],
                'as_of_day': as_of[:10], 'include_dismissed': True}
    diagnostics = bundle['production']['diagnostics']
    actuals_id = bundle.get('actuals_snapshot', {}).get('snapshot_id') or production_actuals.identity(bundle['production']['daily_comparison'])
    context = (WORKFLOW_CONTEXT_VERSION, bundle['registration_id'], actuals_id, as_of[:10])
    existing = bundle.get('maintenance_workflow')
    existing_context = tuple((existing or {}).get('context', []))
    if existing and (bundle.get('actuals_replay') or
                     (not retry and existing_context == context)):
        return bundle
    observed_dates = [r['date'] for r in bundle['production']['daily_comparison']]
    # The known-loss ledger uses observation dates, not production volumes.
    # A same-window Shooju revision should retain the exact notice capture.
    if (existing and not retry and existing_context[:2] == context[:2] and existing_context[3:] == context[3:]
            and existing['month'] == bundle['reporting_month']
            and (existing['accounting'].get('timing') or {}).get('observed_dates') == observed_dates):
        workflow = {**existing, 'context': list(context),
                    'source_context': {**existing['source_context'],
                        'actuals_retrieved_at': bundle.get('actuals_snapshot', {}).get('retrieved_at')}}
        return {**bundle, 'maintenance_workflow': workflow,
                'run_id': production_actuals.identity({'parent': bundle['run_id'], 'workflow': workflow})}
    result = {**bundle, 'production': dict(bundle['production'])}
    fallback = result.get('maintenance_snapshot')
    if not verified_notice_snapshot(fallback, bundle['reporting_month'], as_of):
        fallback = None
    with performance.measure('maintenance.notice_cache'):
        saved, latest_invalid = notice_cache(state, identity, bundle['reporting_month'], as_of)
    if saved and (fallback is None or utc_timestamp(saved['events'].get('source_asof_query')
            or saved['events'].get('cutoff') or saved['as_of']) > utc_timestamp(
                fallback['events'].get('source_asof_query') or fallback['events'].get('cutoff') or fallback['as_of'])):
        fallback = saved
    if fallback is None:
        # Keep the reviewed mappings and historical reference inventory for the
        # loader. Research notices are not evidence of current schedule coverage.
        template = read_json(ROOT / 'outputs/norway_review/maintenance-backend_20261118-v11/raw-snapshot.json')
        fallback = {**template, 'month': bundle['reporting_month'], 'as_of': as_of,
                    'events': {**template['events'], 'forecast_month': None, 'records': []}}
    allow = live and not bundle.get('actuals_replay') and sources.network_allowed()
    key = ('physical_workflow', *context)
    attempt = allow and (retry or key not in attempts)
    if attempt:
        attempts.add(key)
    def capture_notices():
        snapshot = refresh_snapshot(as_of, bundle['reporting_month'], fallback=fallback, include_dismissed=True)
        if not verified_notice_snapshot(snapshot, bundle['reporting_month'], as_of):
            raise ValueError('Maintenance refresh returned no verified notice capture')
        return snapshot

    with sources.read_policy(attempt):
        captured = sources.cached_read(state, 'operational', identity,
            capture_notices, retry or latest_invalid)
    available = verified_notice_snapshot(captured.get('data'), bundle['reporting_month'], as_of)
    snapshot = captured['data'] if available else fallback
    if snapshot['month'] != bundle['reporting_month']:
        snapshot = {**snapshot, 'month': bundle['reporting_month']}
    result['maintenance_snapshot'] = snapshot
    # The registration ID is the SHA-256 of both workbook hashes, so it
    # identifies the exact production workbook content used by the calculation.
    workflow = calculate_workflow(state, snapshot, book, bundle['registration_id'], observed_dates)
    events = snapshot['events']
    workflow.update(context=list(context), analysis_at=now,
        refresh_outcome={k:v for k,v in captured.items() if k != 'data'},
        source_context={'maintenance_as_of': (events.get('source_asof_query') or events.get('cutoff') or snapshot['as_of']) if events['records'] else None,
            'maintenance_retrieved_at': events['retrieved_at'] if events['records'] else None,
            'maintenance_fallback': bool(events.get('fallback') or not available),
            'notice_snapshot_id': production_actuals.identity(events['records']) if events['records'] else None,
            'workbook_sources': deepcopy(bundle['sources']), 'actuals_retrieved_at': bundle.get('actuals_snapshot', {}).get('retrieved_at'),
            'actuals_cutoff': diagnostics['data_as_of'],
            'notice': 'Workbook baseline, actuals, notices and monthly capability observations have independent vintages; retrieval is not publication'})
    result['maintenance_workflow'] = workflow
    # The historical fallback consumes original classified daily windows, not the
    # previous forecast's monthly scalar. Retain them across evidence refreshes.
    result['run_id'] = production_actuals.identity({'parent': bundle['run_id'], 'workflow': workflow})
    return result


def operating_history(state,month,as_of,*,live=False):
    """Two month event captures; only an explicit refresh may read the network."""
    from datetime import date,timedelta
    prior=(date.fromisoformat(month+'-01')-timedelta(days=1)).isoformat()[:7]
    with sources.read_policy(live):
        return {period:maintenance.archive_events(state,period,as_of+'T23:59:59')
                for period in (prior,month)}


def context_key(bundle):
    return (VERSION, bundle['registration_id'], bundle['reporting_month'],
        bundle['production']['diagnostics'].get('data_as_of',bundle['requested_as_of']))


def refresh_fields(state,bundle):
    """Bounded field reads via existing adapters; no estimator recalibration.

    The monthly model assumptions and event catalogue have different quantities.
    Both keep existing immutable cache identities and historical cutoffs.
    """
    from datetime import datetime,timezone
    month=bundle['reporting_month']
    cutoff=min(bundle['requested_as_of']+'T23:59:59',datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S'))
    with opened(state,bundle['registration_id']) as (_,books),sources.read_policy(True):
        ids=sorted({m['sid'] for m in maintenance.workbook_sources(books['production']).values()})
        if len(ids)>40: raise ValueError('Field maintenance request exceeds the reviewed 40-series bound')
        result=sources.cached_read(state,'operational',{'reader':maintenance.SCHEMA,'kind':'monthly',
            'month':month,'as_of_day':cutoff[:10]},
            lambda:maintenance.read_many(sources.connection(),ids,month,cutoff,True),True)
        events=maintenance.events(state,month,cutoff,True)
        from . import site_impacts
        site=site_impacts.capture(state,month,cutoff,(events.get('data') or {}).get('events',[]),False)
        operating=operating_history(state,month,bundle['requested_as_of'],live=True)
    return {'monthly':{k:v for k,v in result.items() if k!='data'},
        'events':{k:v for k,v in events.items() if k!='data'},
        'site':{k:v for k,v in site.items() if k!='data'},
        'operating_history':{m:{k:v for k,v in r.items() if k!='data'} for m,r in operating.items()},
        'series_requested':len(ids),'cutoff':cutoff}


def missing(bundle):
    if bundle.get('maintenance_workflow'):
        from .maintenance_forecast import workflow_assessment
        workflow=bundle['maintenance_workflow']
        gaps=['known production restrictions'] if workflow['accounting']['unresolved'] else []
        d=bundle['production']['diagnostics']
        if d['remaining_days'] and not workflow_assessment(bundle['maintenance'],d)['new_unplanned']['supported']:
            gaps.append('additional unplanned forecast')
        return gaps
    if not bundle['production']['diagnostics']['remaining_days']:
        return []
    evidence = bundle['maintenance']
    gaps = []
    if evidence.get('remaining_scheduled_mean_mcm_d') is None:
        gaps.append('known future schedule')
    if not evidence.get('selected_forecast', {}).get('new_unplanned', {}).get('supported'):
        gaps.append('additional unplanned forecast')
    if not evidence.get('events', {}).get('available'):
        gaps.append('known event details')
    if not evidence.get('site_impact',{}).get('capacity_records_complete',evidence.get('site_impact',{}).get('source_available')):
        gaps.append('site capacity records')
    if any(d.get('source_sid') and not d.get('latest_operational') for d in evidence.get('field_maintenance',[])):
        gaps.append('field maintenance sources')
    return gaps


def coverage_notice(bundle):
    """Schedule availability and unquantified gas effects are separate facts."""
    if bundle.get('maintenance_workflow'):
        workflow=bundle['maintenance_workflow']
        gaps=missing(bundle)
        return ('Maintenance requirement incomplete: '+', '.join(gaps)+'. Unknowns are not zero.' if gaps else
                'Conditional workbook-reference maintenance scenario; rich-gas conversion and routing qualifications apply.')
    evidence = bundle['maintenance']
    sites = evidence.get('site_impact', {})
    if evidence.get('known_future_schedule_complete') and not sites.get('complete'):
        counts = sites.get('coverage_counts', {})
        missing_triplets = counts.get('missing_future_event_triplets', 0) + counts.get('missing_elapsed_event_triplets', 0)
        reason = f"{missing_triplets} event capacity triplets missing; " if missing_triplets else ''
        reason += 'compatible site throughput, baseline and shared-route attribution unresolved'
        return 'Maintenance schedule loaded; gas-production impact not fully quantified — '+reason+'.'
    gaps = missing(bundle)
    return 'Maintenance evidence incomplete: '+', '.join(gaps)+'. Missing evidence is not zero loss.' if gaps else None


@performance.timed('maintenance.load')
def load(state, bundle, *, force=False, live=True):
    """Capture maintenance only; leave workbook selection and other feeds alone.

    Historical successes are immutable and reused. Missing histories are queried
    at the selected origin/outcome cutoffs, never at today's information cutoff.
    The subsequent offline review recalculates the whole dependency chain.
    """
    from . import ui_session
    if bundle.get('actuals_snapshot'):
        # Refresh known evidence as well as the matching historical risk horizon.
        # Forecast identity and workbook assumptions remain pinned.
        from copy import deepcopy
        from . import production_actuals, site_impacts
        d=bundle['production']['diagnostics']
        month,cutoff=bundle['reporting_month'],d['data_as_of']
        with opened(state,bundle['registration_id']) as (_,books),sources.read_policy(live):
            known=maintenance.analyse(state,books['production'],bundle['validation']['production_row'],
                month,cutoff,live=True,force=force)
            known['operating_history']=operating_history(state,month,cutoff,live=live)
            captured=site_impacts.capture(state,month,known['requested_vintage_cutoff'],
                (known.get('events',{}).get('data') or {}).get('events',[]),force)
            known['site_impact']=site_impacts.assess(captured,known,d,
                bundle['maintenance'].get('production_impact_assessment',{}).get('site_operating_evidence',[]))
            evidence=maintenance.historical_forecast_data(state,month,cutoff,d['remaining_days']) if d['remaining_days'] else {'samples':[],'missing':[]}
        result=deepcopy(bundle)
        # Retain forecast-embedded evidence and selections; replace operational facts.
        for key in ('workbook_calendar','selected_scenario','production_impact_assessment','exposure_history'):
            if key in bundle['maintenance']:known[key]=deepcopy(bundle['maintenance'][key])
        result['maintenance']=known
        for field in result['production'].get('field_registry',[]):
            field['operational_evidence']=maintenance.field_events(known,field['field'],cutoff)
            profile=field.get('profile_diagnostics',{}).get('forecast_profile')
            if profile is not None:profile['forward_event_evidence']=field['operational_evidence']
        result['maintenance']['refresh_receipt']={'as_of':cutoff,'forced':force,
            'sources':known.get('retrieval_evidence',[]),'events_available':known.get('events',{}).get('available',False)}
        return production_actuals.attach(result,bundle['actuals_snapshot'],maintenance_history=evidence)
    if missing(bundle)==['field maintenance sources']:
        refresh_fields(state,bundle)
        return ui_session.calculate(state,bundle['reporting_month'],bundle['requested_as_of'],bundle['registration_id'])
    month, cutoff = bundle['reporting_month'], bundle['requested_as_of']
    remaining = bundle['production']['diagnostics']['remaining_days']
    if not remaining:
        return bundle
    with opened(state, bundle['registration_id']) as (_, books), sources.read_policy(True):
        evidence=maintenance.analyse(state, books['production'], bundle['validation']['production_row'],
                            month, cutoff, live=True, force=force)
        maintenance.historical_forecast_data(state, month, cutoff, remaining, force=False)
        from . import site_impacts
        site_impacts.capture(state,month,cutoff+'T23:59:59',(evidence['events'].get('data') or {}).get('events',[]),force)
    return ui_session.calculate(state, month, cutoff, bundle['registration_id'])


def ensure(state, bundle, attempts, *, retry=False, loader=None):
    """Attempt once, including failures. Caller owns the per-session attempt set."""
    key = context_key(bundle)
    if bundle.get('actuals_replay') or not bundle['production']['diagnostics']['remaining_days']:
        return bundle
    if not retry and (not missing(bundle) or key in attempts):
        return bundle
    attempts.add(key)  # Mark before I/O, so an exception cannot cause a rerun loop.
    result = (loader or load)(state, bundle, force=retry)
    if loader is None and result.get('actuals_snapshot'):
        with opened(state, result['registration_id']) as (_, books):
            result = workflow_context(state, result, books['production'], attempts, retry=retry)
    return result
