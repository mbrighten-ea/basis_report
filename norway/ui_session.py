"""Review operations. Bounded maintenance-context loading lives in maintenance_loading."""
from datetime import date, datetime, timezone
from contextlib import closing
import json
import hashlib
import uuid
import sqlite3
from zipfile import BadZipFile
from xml.etree.ElementTree import ParseError

from . import ENGINE_VERSION, history, review, reporting, performance
from .workbooks import digest, ingest, opened, state_path, workbook_last_saved


def workbook_metadata():
    """Cheap change hint only; page visits and explicit refresh still hash bytes."""
    result = []
    for path in (reporting.DEFAULT_PRODUCTION, reporting.DEFAULT_FLOWS):
        stat = path.stat()
        result.append((str(path.resolve()), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino))
    return tuple(result)


def workbook_save_times(state, bundle):
    sources = bundle['sources']
    if all('workbook_last_saved_at' in source for source in sources.values()):
        return bundle
    return {**bundle, 'sources': {
        role: {**source, 'workbook_last_saved_at': workbook_last_saved(state / 'snapshots' / (source['sha256'] + '.xlsx'))}
        for role, source in sources.items()}}


def validate_current_pair(books):
    """Activation requires coherent dates, units and workbook-equivalent arithmetic."""
    month, _, _ = reporting.select(books)
    checks = review.validate(books, month)
    required = {'production aggregate': checks['production_aggregate']['verified'],
        'flows calculations': checks['flow_current']['verified'],
        **{role+' day count': ok for role, ok in checks['day_counts'].items()},
        **{role+' monthly volume': ok for role, ok in checks['monthly_volume_units'].items()}}
    failed = [name for name, ok in required.items() if not ok]
    if failed:
        raise ValueError('Incompatible workbook pair or missing required cached values: '+', '.join(failed))


@performance.timed('workbook.refresh')
def current_workbooks(state, bundle=None, verified_hashes=None, *, verify_content=True, activate_changes=True):
    """Hash current defaults on each visit; activate both or retain verified evidence.

    The marker is the last successfully calculated default pair, never the newest
    registration by timestamp. It also permits an explicitly reopened saved review
    to survive ordinary reruns until the default files actually change.
    """
    # Dashboard callers may skip hashes only after comparing file metadata on an
    # ordinary interaction. The default remains a full content check for callers.
    if not verify_content and bundle and verified_hashes:
        return bundle, verified_hashes, None, False
    state = state_path(state)
    marker = state / 'active_workbooks.json'
    previous = json.loads(marker.read_text(encoding='utf-8')) if marker.exists() else None
    if not activate_changes and (bundle or previous):
        # The dashboard's accepted forecast is independent of actuals refresh.
        # Keep the exact daily calendar across navigation AND browser sessions.
        if bundle is None:
            bundle = pinned_forecast(state, previous['registration'])
        accepted = verified_hashes or (previous['hashes'] if previous else
            {role: source['sha256'] for role, source in bundle['sources'].items()})
        try:
            current = {role: digest(path) for role, path in
                (('production', reporting.DEFAULT_PRODUCTION), ('flows', reporting.DEFAULT_FLOWS))}
            warning = ('Workbook files changed. The accepted forecast remains pinned; use Reload forecast in Settings.'
                if current != accepted else None)
        except OSError:
            warning = 'Workbook files unavailable. The accepted forecast remains pinned; check files before Reload forecast.'
        return bundle, accepted, warning, False
    hashes, role = {}, 'production'
    try:
        for role, path in (('production', reporting.DEFAULT_PRODUCTION), ('flows', reporting.DEFAULT_FLOWS)):
            hashes[role] = digest(path)
        bundle_matches_defaults = bundle and {
            role: source['sha256'] for role, source in bundle['sources'].items()} == hashes
        if bundle_matches_defaults and hashes==verified_hashes and bundle.get('code_version',{}).get('files_sha256'):
            prior=bundle.get('calculation_fingerprint') or calculation_fingerprint(bundle['code_version'])
            if prior!=calculation_fingerprint(review.code_version()):
                # Same workbook bytes do not make a saved calculation current.
                # Recalculate this context offline; retain the prior immutable run.
                bundle=calculate(state,bundle['reporting_month'],bundle['requested_as_of'],bundle['registration_id'])
        if bundle_matches_defaults and hashes == verified_hashes:
            return bundle, hashes, None, False
        if previous and hashes == previous['hashes']:
            refreshed = calculate(state, None, None, previous['registration'])
            return refreshed, hashes, None, bool(bundle and refreshed['registration_id'] != bundle['registration_id'])
        changed = [name for name in hashes if not previous or hashes[name] != previous['hashes'][name]]
        role = ' and '.join(changed) or 'production/flows'
        record = ingest(reporting.DEFAULT_PRODUCTION, reporting.DEFAULT_FLOWS, state,
            validator=validate_current_pair)
        # Catch replacements between fingerprinting and snapshot capture.
        if hashes != {name: src['sha256'] for name, src in record['sources'].items()}:
            raise ValueError('Files changed while loading; retry after copying finishes')
        refreshed = calculate(state, None, None, record['id'])
        # A coherent registration is not active until the entire review succeeds.
        payload = {'hashes': hashes, 'registration': record['id']}
        temporary = marker.with_name('active_workbooks-'+uuid.uuid4().hex+'.tmp')
        temporary.write_text(json.dumps(payload), encoding='utf-8')
        temporary.replace(marker)
        return refreshed, hashes, None, bool(bundle and refreshed['registration_id'] != bundle['registration_id'])
    except (OSError, ValueError, TypeError, KeyError, BadZipFile, ParseError, IndexError) as exc:
        if isinstance(exc, OSError):
            reason = 'file is missing, locked or unavailable during copying'
        elif isinstance(exc, (BadZipFile, ParseError)):
            reason = 'file is incomplete or is not a valid Excel workbook'
        elif isinstance(exc, KeyError):
            reason = f'missing expected worksheet or cell {exc}'
        elif isinstance(exc, (TypeError, IndexError)):
            reason = 'missing required cached values or incompatible worksheet layout'
        else:
            reason = str(exc)
        warning = f'Could not activate {role} workbook: {reason}. '
        if bundle is None and previous:
            try:
                bundle = calculate(state, None, None, previous['registration'])
            except (OSError, ValueError, TypeError, KeyError):
                pass
        elif bundle is None:
            # Upgrade path: an earlier manually registered coherent pair can be
            # shown with a warning, but cannot masquerade as current folder data.
            for record in registrations(state):
                try:
                    with opened(state, record['id']) as (_, books):
                        validate_current_pair(books)
                    bundle = calculate(state, None, None, record['id'])
                    break
                except (OSError, ValueError, TypeError, KeyError):
                    continue
        warning += ('Showing the last verified snapshot; current folder contents are not active.' if bundle else
            'No verified workbook context is available. Check the files and reload.')
        return bundle, verified_hashes, warning, False


def pin_forecast(state, bundle):
    """Append a deliberate acceptance; never replace a historic run/capture."""
    from .workbooks import now, write_json
    path = state_path(state) / 'forecast_bundles' / bundle['registration_id']
    write_json(path / (now().replace(':', '-') + '-' + uuid.uuid4().hex + '.json'), bundle)


def pinned_forecast(state, registration):
    internal = state_path(state)
    paths = sorted((internal / 'forecast_bundles' / registration).glob('*.json'))
    if paths:
        return json.loads(paths[-1].read_text(encoding='utf-8'))
    # Upgrade without re-reading newer maintenance vintages. Prefer the already
    # calculated accepted workbook/date context, even if code hashes changed.
    with opened(state, registration) as (_, books):
        month, as_of, _ = reporting.select(books)
    database = internal / 'review.sqlite'
    if database.exists():
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
            row = db.execute('''SELECT payload FROM runs WHERE
                json_extract(payload,'$.registration_id')=? AND json_extract(payload,'$.reporting_month')=?
                AND json_extract(payload,'$.requested_as_of')=? AND json_type(payload,'$.source_run_id') IS NULL
                ORDER BY rowid DESC LIMIT 1''', (registration, month, as_of)).fetchone()
        if row:
            bundle = json.loads(row[0])
            pin_forecast(state, bundle)
            return bundle
    bundle = calculate(state, None, None, registration)
    pin_forecast(state, bundle)
    return bundle


def source_revision(state):
    """Immutable capture inventory; edits/new source vintages invalidate reuse."""
    folder=state_path(state)/'source_cache'
    entries=[(p.relative_to(folder).as_posix(),p.stat().st_size,p.stat().st_mtime_ns)
             for p in sorted(folder.rglob('*.json'))] if folder.exists() else []
    return hashlib.sha256(json.dumps(entries,separators=(',',':')).encode()).hexdigest()


@performance.timed('actuals.context')
def actuals_context(session, state, bundle, *, force=False):
    """Actuals-only refresh: never ingest Excel, refresh events, or write runs."""
    from . import production_actuals, maintenance, sources, workbook_calendar
    repaired = False
    if (not bundle.get('actuals_replay') and bundle['production'].get('mtd_reconciliation')
            and not bundle['production']['mtd_reconciliation'].get('tracking_actuals')):
        from copy import deepcopy
        from . import mtd_reconciliation
        with opened(state,bundle['registration_id']) as (_,books):
            rows=review.daily_observations(books['flows'],bundle['reporting_month'],bundle['reporting_month']+'-31')
            audit=mtd_reconciliation.assess(books,bundle['reporting_month'],bundle['requested_as_of'],rows,
                mtd_reconciliation.saved_capture(state,{k:v['sha256'] for k,v in bundle['sources'].items()},bundle['reporting_month']))
        bundle=deepcopy(bundle)
        audit['tracking_actuals']=mtd_reconciliation.tracking_assessment(rows)
        bundle['production']['mtd_reconciliation']=audit
        repaired = True
    result = production_actuals.session_actuals(session, state, bundle, force=force,
        source=production_actuals.NATIONAL_SOURCE)
    snapshot = result.get('snapshot')
    if (snapshot and not bundle.get('actuals_replay') and
            bundle.get('reporting_context',{}).get('manual_override')):
        snapshot=production_actuals.observation_window(snapshot,bundle['requested_as_of'])
        result={**result,'snapshot':snapshot}
    if snapshot and not bundle.get('actuals_replay') and (repaired or snapshot['snapshot_id'] != bundle.get('actuals_snapshot', {}).get('snapshot_id')):
        remaining = bundle['production']['diagnostics']['days_in_month'] - int(snapshot['observation_cutoff'][-2:])
        # Read matching archived risk horizons offline; never use refresh actuals
        # as permission to refresh maintenance or rebuild the workbook calendar.
        with sources.read_policy(False):
            evidence = maintenance.historical_forecast_data(state, bundle['reporting_month'],
                snapshot['observation_cutoff'], remaining) if remaining else {'samples': [], 'missing': []}
        risk_key=(bundle['reporting_month'],snapshot['observation_cutoff'],remaining)
        attempted=session.setdefault('actuals_risk_attempts',set())
        if (remaining and not any(r.get('new_unplanned_remaining_mcm_d') is not None for r in evidence.get('samples',[]))
                and sources.network_allowed() and risk_key not in attempted
                and (production_actuals.NATIONAL_SOURCE or {}).get('acceptance')=='same_date_tracking'):
            # A new live cutoff may need its exact seasonal horizon. Attempt once
            # here, alongside the opening/explicit actuals request, never on a
            # chart render or page visit. Event schedules and the forecast stay pinned.
            attempted.add(risk_key)
            evidence=maintenance.historical_forecast_data(state,bundle['reporting_month'],
                snapshot['observation_cutoff'],remaining)
        refreshed = production_actuals.attach(bundle, snapshot, maintenance_history=evidence)
        prefix = bundle['registration_id'] + ':' + bundle['reporting_month'] + ':' + bundle['requested_as_of'] + ':'
        for scope, model in session.get('scenario_drafts', {}).items():
            if scope.startswith(prefix):
                for controls in model.get('forecast_by_as_of', {}).values():
                    production_actuals.advance_assumptions(controls, bundle['production']['diagnostics'],
                        refreshed['production']['diagnostics'])
        bundle = refreshed
    if (snapshot or production_actuals.NATIONAL_SOURCE is not None) and not bundle.get('actuals_replay'):
        from . import field_actuals
        bundle=field_actuals.context(session,state,bundle,force=force)
    return bundle, result


def calculation_fingerprint(code):
    return hashlib.sha256(json.dumps(code['files_sha256'],sort_keys=True).encode()).hexdigest()


def reusable(state, registration, month, as_of):
    fingerprint=calculation_fingerprint(review.code_version())
    with history.database(state) as db:
        row=db.execute('''SELECT payload FROM runs WHERE
            json_extract(payload,'$.registration_id')=? AND json_extract(payload,'$.reporting_month')=?
            AND json_extract(payload,'$.requested_as_of')=? AND json_extract(payload,'$.workflow_version')=?
            AND json_extract(payload,'$.calculation_fingerprint')=? AND json_extract(payload,'$.source_cache_revision')=?
            AND json_type(payload,'$.source_run_id') IS NULL ORDER BY rowid DESC LIMIT 1''',
            (registration,month,as_of,reporting.VERSION,fingerprint,source_revision(state))).fetchone()
    return json.loads(row[0]) if row else None


@performance.timed('review.calculate')
def calculate(state, month, as_of, registration=None, *, live=False):
    if not live:
        if not month or not as_of or not registration:
            with opened(state,registration) as (record,books):
                month,as_of,_=reporting.select(books,month,as_of)
                registration=record['id']
        if prior:=reusable(state,registration,month,as_of):
            return prior
    bundle = review.analyse(state, month, as_of, registration, live=live, force=live)
    bundle['calculation_fingerprint']=calculation_fingerprint(bundle['code_version'])
    bundle['source_cache_revision']=source_revision(state)
    history.save_run(state, bundle)
    return bundle


def initial(state):
    """Reuse the last compatible run. First calculation is always workbook-only."""
    with opened(state) as (record, books):
        registration = record['id']
        month, as_of, _ = reporting.select(books)
    if prior:=reusable(state,registration,month,as_of):
        return prior
    return calculate(state, month, as_of, registration)


def register_inputs(state, production_path, flows_path, month=None, as_of=None):
    try:
        record = ingest(production_path, flows_path, state, force=False)
    except (BadZipFile,ParseError,KeyError) as exc:
        raise ValueError('Incompatible workbook file: expected a valid production/flows .xlsx model ('+str(exc)+')') from None
    return calculate(state, month, as_of, record['id'])


def update_external(state, bundle):
    return calculate(state, bundle['reporting_month'], bundle['requested_as_of'], bundle['registration_id'], live=True)


def change_period(state, bundle, month, as_of):
    snapshot=(bundle or {}).get('actuals_snapshot')
    if snapshot and month==bundle['reporting_month'] and not bundle.get('actuals_replay'):
        from . import production_actuals, maintenance_loading, sources
        from copy import deepcopy
        # Live complete observations may extend beyond frozen Tracking. Select
        # their dates without pretending that their retrieval vintage rewinds.
        full=production_actuals.normalize(snapshot['original_response'],snapshot['source'],month,snapshot['retrieved_at'])
        if month+'-01'<=as_of<=full['observation_cutoff']:
            with opened(state,bundle['registration_id']) as (_,books):
                book_cutoff=reporting.observation_context(books,month)['latest_complete_actual_date']
            base=deepcopy(calculate(state,month,min(as_of,book_cutoff),bundle['registration_id']))
            base['requested_as_of']=as_of
            base['reporting_context'].update(manual_override=True,active_as_of=as_of)
            selected=production_actuals.observation_window(full,as_of)
            with sources.read_policy(False):
                base=production_actuals.attach(base,selected)
                return maintenance_loading.load(state,base,live=False)
    return calculate(state, month, as_of, bundle['registration_id'] if bundle else None)


def reset_dates(state, bundle):
    return calculate(state, None, None, bundle['registration_id'])


def registrations(state):
    return [json.loads(p.read_text(encoding='utf-8')) for p in
            sorted((state_path(state)/'registrations').glob('*.json'),key=lambda p:p.stat().st_mtime_ns,reverse=True)]


def select_snapshot(state, registration):
    return calculate(state, None, None, registration)


def reopen_scenario(state, identifier):
    """Explicitly return to a draft's source/date context; never transplant it."""
    from . import candidates, flows, review_methods
    proposal, original = history.proposal(state,identifier)
    if proposal['kind']=='imported':
        context=proposal.get('input_validation',{}).get('context')
        if 'field_adjustments' in proposal:
            checked=history.validate_field_import(state,original,proposal['field_adjustments'],context)
        else:
            checked=history.validate_import(state,original,
                [{'cell':change['cell'],'after':change['after']} for change in proposal.get('changes',[])],context)
        if not checked['verified']:
            raise ValueError('Imported proposal has no verifiable workbook context; export and import a new review')
        proposal={**proposal,**checked['scenario']}
        if proposal['kind']=='production' and 'field_adjustments' not in proposal:
            proposal['field_workspace']={'field_choices':{
                field['column']:{'include':True,'edited':True,'excluded':False,
                    'forecast':proposal['predicted_cells'][field['cell']],
                    'workbook_mcm_d':field['cached_mcm_d']}
                for field in original['production']['field_registry'] if field['cell'] in proposal['predicted_cells']}}
    with opened(state,original['registration_id']) as (_,books):
        method=proposal.get('field_method',original.get('production',{}).get('field_method',{'id':'legacy'}))
        # This function is called only by explicit reapplication. Saved source
        # and maintenance captures remain the evidence origin. Retired method
        # outputs are readable records, never calculators or current targets.
        bundle=review_methods.activate(original,books)
        if proposal['kind'] in ('production','no-change'):
            from . import field_scenarios
            options=field_scenarios.catalogue(bundle['production']['candidates'])
            model={'simulation':proposal}
            field_scenarios.restore_choices(model,bundle,options)
            scenario=field_scenarios.simulate_choices(bundle,books,model['field_choices'],options)
            scenario['field_workspace']=field_scenarios.workspace_export(model)
            if proposal.get('maintenance_scenario'):
                scenario['maintenance_scenario']=proposal['maintenance_scenario']
            scenario['historical_method']=method
        elif proposal['kind']=='flows':
            scenario={'kind':'flows',**flows.simulate(books['flows'],bundle['validation']['flows_row'],proposal['controls'])}
        else:
            scenario=dict(proposal)
    bundle = {**bundle, 'actuals_replay':True}
    scenario.update(label=proposal.get('label','Saved scenario'),source_proposal_id=identifier,applied=False,published=False)
    return bundle,scenario


def external_expired(bundle):
    records = bundle['maintenance'].get('retrieval_evidence', []) + [bundle['prices'],
        bundle['source_freshness'].get('published_production', {})]
    now = datetime.now(timezone.utc)
    return any(r.get('available') and r.get('ttl_seconds') is not None and r.get('retrieved_at') and
        (now - datetime.fromisoformat(r['retrieved_at'])).total_seconds() > r['ttl_seconds'] for r in records)


def save_scenario(state, bundle, scenario, label):
    # initial() may reuse a run; calculate() has already persisted new ones.
    from .workbooks import now
    from . import review_methods
    if bundle.get('actuals_snapshot'):
        # Actuals-derived runs are persisted only on explicit Save. The embedded
        # immutable snapshot makes replay independent of the latest cache.
        with history.database(state) as db:
            exists = db.execute('SELECT 1 FROM runs WHERE id=?', (bundle['run_id'],)).fetchone()
        if not exists:
            history.save_run(state, bundle)
    return history.propose(state, bundle['run_id'], {**scenario, 'label': label,
        'reporting_month': bundle['reporting_month'], 'registration_id': bundle['registration_id'],
        'requested_as_of':bundle['requested_as_of'], 'data_as_of':bundle['data_as_of'],
        'field_method':review_methods.identity(bundle),
        'source_hashes': {role: source['sha256'] for role, source in bundle['sources'].items()},
        'created_at': now(), 'applied': False, 'published': False})


def comparable_flows(state, bundle):
    saved = []
    for scenario in history.proposals(state)[-50:]:
        if scenario['kind'] != 'flows' or not scenario.get('outputs'):
            continue
        _, run = history.proposal(state, scenario['proposal_id'])
        if (run.get('registration_id') == bundle['registration_id'] and run.get('reporting_month') == bundle['reporting_month']
                and run.get('requested_as_of') == bundle['requested_as_of']):
            saved.append(scenario)
    return saved[-10:]
