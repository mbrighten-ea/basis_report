"""Shared CLI/UI orchestration and compact ChatGPT handoff."""
import calendar
import json
from datetime import date, datetime, timezone
from pathlib import Path
import re
import subprocess
import uuid

from . import ENGINE_VERSION, VERSION
from . import flows, forecast as conditional, history, maintenance, maintenance_forecast, production, profiles, sources
from .workbooks import ROOT, cell, digest, month_row, now, opened, review_path, state_path, write_json


def daily_observations(book, month, as_of):
    records = []
    for address, c in book['sheets']['Tracking'].items():
        if not re.fullmatch(r'B\d+', address) or not isinstance(c['value'], str):
            continue
        dt = c['value'][:10]
        if dt[:7] != month or dt > as_of:
            continue
        row = int(address[1:])
        if not production.numeric(cell(book, 'Tracking', f'C{row}')):
            continue  # Exclude Start/End header dates; a daily row has a raw total.
        values = {key: cell(book, 'Tracking', f'{column}{row}') for key, column in
                  [('UK', 'M'), ('FR_BE', 'N'), ('NL_DE', 'O'), ('DK_PL', 'P')]}
        groups = {'UK': ['H', 'I', 'J'], 'FR_BE': ['D', 'E'], 'NL_DE': ['F', 'G'], 'DK_PL': ['K']}
        independent = {}
        for key, columns in groups.items():
            raw = [cell(book, 'Tracking', f'{col}{row}') for col in columns]
            if not all(production.numeric(v) for v in raw):
                break  # Incomplete day is not an observation, even if a SUM cache exists.
            # Subtotal formulas may not extend to the latest raw-data row. A
            # blank derived cache does not make its complete source values missing.
            cached = values[key]
            if cached is not None and not production.numeric(cached):
                break
            independent[key] = sum(raw)
            if cached is not None and abs(independent[key] - cached) > 1e-8:
                raise ValueError(f'Daily aggregate cache mismatch: {dt} {key}; refresh workbook')
        if len(independent) == len(groups):
            total = sum(independent.values())
            if abs(total-cell(book,'Tracking',f'C{row}')) > 1e-8:
                raise ValueError(f'Daily raw total mismatch: {dt}; refresh workbook')
            records.append({'date': dt, **independent, 'total': total})
    records.sort(key=lambda r: r['date'])
    if len(records) != len({r['date'] for r in records}):
        raise ValueError('Duplicate daily observation dates')
    return records


def code_version():
    files = [*Path(__file__).parent.glob('*.py'), ROOT / 'basis/extract.py', ROOT / 'eod/extract.py', ROOT / 'report_outputs.py']
    file_hashes = {p.relative_to(ROOT).as_posix(): digest(p) for p in files if p.is_file()}
    try:
        git = 'C:/Users/martell.brighten/AppData/Local/Programs/Git/cmd/git.exe'
        cmd = [git, '-c', f'safe.directory={ROOT.as_posix()}', '-C', str(ROOT)]
        commit = subprocess.check_output(cmd + ['rev-parse', 'HEAD'], text=True, stderr=subprocess.DEVNULL).strip()
        dirty = bool(subprocess.check_output(cmd + ['status', '--porcelain'], text=True, stderr=subprocess.DEVNULL).strip())
        return {'commit': commit, 'working_tree_dirty': dirty, 'package': VERSION, 'files_sha256': file_hashes}
    except (OSError, subprocess.CalledProcessError):
        return {'commit': None, 'package': VERSION, 'working_tree_dirty': None, 'files_sha256': file_hashes}


def flow_constraints(book, row, maintenance_evidence):
    """Expose the already maintenance-adjusted workbook limits, without deducting twice."""
    return {'destination_limits': [{'destination': key, 'cell': f'Forecasts!{column}{row}',
                'formula': cell(book, 'Forecasts', f'{column}{row}', True),
                'cached_mcm_d': cell(book, 'Forecasts', f'{column}{row}'),
                'meaning': 'Workbook maintenance-adjusted capacity boundary; upstream capacity/maintenance sources remain cached'}
                for key, column in [('DK_PL', 'J'), ('UK', 'R'), ('FR_BE', 'Z'), ('NL_DE', 'AF')]],
            'upstream_profiles': [s for s in maintenance_evidence['daily_model_profiles'] if 'upstream_maintenance_' in s['sid']],
            'events': (maintenance_evidence['events'].get('data') or {}).get('events', []),
            'mapping_status': 'Shared Norwegian processing/routes constrain supply; event-to-destination capacity mapping unverified. No additional destination deduction applied.'}


def validate(books, month):
    pr = month_row(books['production'], production.SHEET, 'E', month)
    fr = month_row(books['flows'], 'Forecasts', 'D', month)
    p, f = books['production'], books['flows']
    forecast_cell = production.forecast_address(p, pr)
    baseline = cell(p, production.SHEET, forecast_cell)
    flow_input = cell(f, 'Forecasts', f'E{fr}')
    days = calendar.monthrange(int(month[:4]), int(month[5:7]))[1]
    warnings = []
    if not production.numeric(baseline) or not production.numeric(flow_input):
        raise ValueError('Missing production/flows total caches')
    if abs(baseline - flow_input) > 1e-8:
        warnings.append('Production workbook total differs from flows input')
    day_checks = {'production': cell(p, production.SHEET, f'D{pr}') == days,
                  'flows': cell(f, 'Forecasts', f'B{fr}') == days}
    volume_checks = {'production': abs(cell(p, production.SHEET, production.column(p, 'HM')+str(pr)) - baseline * days / 1000) <= 1e-8,
                     'flows': abs(cell(f, 'Forecasts', f'F{fr}') - flow_input * days / 1000) <= 1e-8}
    errors = []
    missing_caches = []
    for role, book in books.items():
        for sn, cells in book['sheets'].items():
            for address, c in cells.items():
                if c['type'] == 'e':
                    errors.append({'workbook': role, 'cell': f'{sn}!{address}', 'error': c['value']})
                elif isinstance(c['value'], str) and 'error' in c['value'].lower() and 'sjquery' in c['value'].lower():
                    errors.append({'workbook': role, 'cell': f'{sn}!{address}', 'error': 'Cached Shooju retrieval error text'})
                if c['formula'] and c['value'] is None:
                    missing_caches.append(f'{role}:{sn}!{address}')
    formula = cell(p, production.SHEET, forecast_cell, True) or ''
    anomaly = len(re.findall(r'\bEB' + str(pr) + r'\b', formula)) == 2
    if anomaly:
        warnings.append(f'Formula anomaly: {production.SHEET}!{forecast_cell} subtracts EB{pr} twice (cached EB={cell(p, production.SHEET, f"EB{pr}")})')
    if errors:
        warnings.append(f'{len(errors)} workbook cached Excel errors; inspect relevant paths before use')
    if missing_caches:
        warnings.append(f'{len(missing_caches)} formulas have no numeric/text cache')
    return {'production_row': pr, 'flows_row': fr, 'production_aggregate': production.aggregate_check(p, pr),
            'flow_benchmark': flows.benchmark(f), 'flow_current': flows.validate_row(f, fr),
            'production_flows_match': abs(baseline - flow_input) <= 1e-8,
            'day_counts': day_checks, 'monthly_volume_units': volume_checks,
            'cached_formula_errors': errors[:30], 'missing_formula_cache_examples': missing_caches[:15],
            'warnings': warnings, 'cached_values_freshness_verified': False,
            'published_production_consistency': 'unverified in workbook-only mode'}


def analyse(state, month=None, as_of=None, registration=None, live=False, force=False, forecast_inputs=None):
    with sources.read_policy(live):
        return _analyse(state, month, as_of, registration, live, force, forecast_inputs)


def _analyse(state, month, as_of=None, registration=None, live=False, force=False, forecast_inputs=None):
    invalidation = {'policy':'Historical records retained; retired recommendation calculations are never rerun'}
    with opened(state, registration) as (record, books):
        from . import reporting
        month, as_of, reporting_context = reporting.select(books,month,as_of)
        validation = validate(books, month)
        pr, fr = validation['production_row'], validation['flows_row']
        p, f = books['production'], books['flows']
        daily = daily_observations(f, month, as_of)
        if not daily:
            raise ValueError('No complete cached daily Tracking observations for this reporting month/as-of')
        actual = sum(r['total'] for r in daily) / len(daily)
        forecast = cell(p, production.SHEET, production.forecast_address(p, pr))
        diagnostics = production.diagnostics(forecast, actual, month, [r['date'] for r in daily])
        diagnostics['review_as_of'] = as_of
        hp = cell(p, production.SHEET, production.actuals_address(p, pr))
        diagnostics['workbook_hp_cache_mcm_d'] = hp
        diagnostics['hp_matches_reconstructed_mtd'] = production.numeric(hp) and abs(hp - actual) <= 1e-8
        from . import mtd_reconciliation
        mtd_check=mtd_reconciliation.assess(books,month,as_of,daily,
            mtd_reconciliation.saved_capture(state,{k:v['sha256'] for k,v in record['sources'].items()},month))
        mtd_check['tracking_actuals']=mtd_reconciliation.tracking_assessment(daily)
        fields = production.registry(p, pr)
        # Consult saved exact-cutoff evidence offline; only explicit live actions
        # can invoke loaders. Date changes must not discard the source history.
        maintenance_evidence = maintenance.analyse(state, p, pr, month, as_of, True, force)
        from . import maintenance_loading
        maintenance_evidence['operating_history']=maintenance_loading.operating_history(state,month,as_of)
        monthly_sources = profiles.monthly_source_index(p)
        for field in fields:
            field['profile_diagnostics'] = profiles.inspect(p, pr, field, as_of, source_index=monthly_sources)
            field['operational_evidence'] = maintenance.field_events(maintenance_evidence, field['field'], diagnostics['data_as_of'])
            trace = field['profile_diagnostics']['forecast_profile']
            if trace:
                trace['forward_event_evidence'] = field['operational_evidence']
        daily_production = [{'date': r['date'], 'actual_mcm_d': r['total']} for r in daily]
        expectation = conditional.month_end(diagnostics, daily_production, forecast_inputs)
        maintenance_evidence['remaining_assessment'] = maintenance.remaining_assessment(maintenance_evidence, diagnostics)
        maintenance_evidence['forecast_history'] = maintenance.historical_forecast_data(state, month, as_of,
            diagnostics['remaining_days'], force) if diagnostics['remaining_days'] else {'samples':[], 'missing':[],
                'limitation':'Explicit external refresh required for seasonal event history; no navigation-triggered reads'}
        maintenance_evidence['aggregate_delivery_study'] = maintenance.aggregate_delivery_study(state,
            maintenance_evidence['forecast_history']['samples'],month,force)
        from . import flow_evidence
        maintenance_evidence['individual_delivery_study']=flow_evidence.audit(state,f,month,as_of,force)
        maintenance_evidence['delivery_event_study']=flow_evidence.event_study(state,f,
            maintenance_evidence['forecast_history']['samples'],force)
        historical_observations = []
        for year in range(int(month[:4]) - 5, int(month[:4])):
            period = f'{year}-{month[5:7]}'
            try:
                actuals = daily_observations(f, period, period + '-31')
                historical_observations.append({'year': year, 'daily_observation_count': len(actuals)})
            except ValueError as exc:
                historical_observations.append({'year': year, 'daily_observation_count': 0, 'reason': str(exc)})
        maintenance_evidence['production_impact_assessment'] = maintenance.production_impact_assessment(
            state, maintenance_evidence, historical_observations, month, as_of, True, force)
        from . import site_impacts
        site_capture=site_impacts.capture(state,month,as_of+'T23:59:59',
            (maintenance_evidence['events'].get('data') or {}).get('events',[]),force)
        maintenance_evidence['site_impact']=site_impacts.assess(site_capture,maintenance_evidence,diagnostics,
            maintenance_evidence['production_impact_assessment'].get('site_operating_evidence',[]))
        from . import workbook_calendar
        maintenance_evidence['workbook_calendar'] = workbook_calendar.reconstruct(p, pr, maintenance_evidence, forecast)
        selected_forecast=maintenance_forecast.assessment(maintenance_evidence,diagnostics)
        standard=conditional.standard_maintenance(maintenance_evidence,diagnostics,selected_forecast['new_unplanned'],
            operating_assumptions=forecast_inputs)
        reconciliation=conditional.monthly_review(diagnostics,daily_production,forecast_inputs or {},
            selected_forecast['new_unplanned'],standard['controls'],site_impact=maintenance_evidence['site_impact'],
            workbook_calendar=maintenance_evidence['workbook_calendar'])
        maintenance_evidence['production_rates']=reconciliation['maintenance_impact_summary']
        expectation=reconciliation['scenario_outlook']
        maintenance_evidence['selected_forecast']=selected_forecast
        maintenance_evidence['review_context'] = {'registration_id':record['id'], 'month':month,'as_of':as_of,
            'remaining_days':diagnostics['remaining_days'], 'forecast_version':maintenance_forecast.VERSION,
            'history_sample_count':len(maintenance_evidence['forecast_history']['samples']),
            'missing_historical_samples':len(maintenance_evidence['forecast_history'].get('missing',[])),
            'source_access':'explicit read-only refresh' if live else 'frozen exact-cutoff cache replay only',
            'known_schedule_available':production.numeric(maintenance_evidence['remaining_scheduled_mean_mcm_d']),
            'event_catalogue_available':maintenance_evidence['events']['available'],
            'workbook_forecast_vintage_reconstructed':False,
            'limitation':'Source @asof evidence can be replayed where saved. Observation overrides do not reconstruct historical workbook forecasts. Missing cutoff evidence requires an explicit read-only update.'}
        maintenance_evidence['selected_scenario']={'as_of':as_of,'selection_mode':'standard',
            'standard':standard,'analyst_overrides':{},'controls':standard['controls'],
            'operating_assumptions':forecast_inputs or {},'production_loss_assumption':reconciliation['maintenance_production_assumption'],
            'production_outlook':expectation}
        candidates = [{'kind':'no-change','candidate_coverage':{}}]
        for field in fields:
            field['maintenance'] = next((m for m in maintenance_evidence['field_maintenance'] if m['column'] == field['column']), None)
            field['eligibility'] = ('Conditional arithmetic only; operational headroom requires evidence'
                                    if field['eligible_for_sensitivity'] else 'No supported additive forecast driver')
        baseline = flows.simulate(f, fr)
        observed = {key: sum(r[key] for r in daily) / len(daily) for key in flows.OUTPUTS}
        scenarios = []
        for label, change in [('No change', {}), ('AA +1 diagnostic', {'AA': baseline['controls']['AA'] + 1}),
                               ('UK -1', {'S': baseline['controls']['S'] - 1}),
                               ('NL/DE -1', {'AG': baseline['controls']['AG'] - 1})]:
            s = flows.simulate(f, fr, change)
            s.update(label=label, deviation_from_mtd_mcm_d={k: v - observed[k] for k, v in s['outputs'].items()})
            scenarios.append(s)
        lineage = sources.registry(books)
        for field in fields:
            affected_columns = {a['cell'].split('!')[1].rstrip('0123456789') for a in field['dependency_path']}
            field['published_series'] = [e['identifier'] for e in lineage['identifiers']
                if any(ref['workbook'] == 'production' and ref['direction'] == 'output_identifier'
                       and ref['cell'].split('!')[1].rstrip('0123456789') in affected_columns for ref in e['references'])]
        prices = {'available': False, 'reason': 'workbook Tracking prices lack delivery month, quote timestamp and currency evidence',
                  'data': None}
        publication = {'available': False, 'reason': 'workbook-only mode; matching caches do not prove publication'}
        if live:
            cutoff = min(as_of + 'T23:59:59', datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S'))
            publication = sources.published_production(state, month, cutoff, force)
            if publication['available']:
                points = publication['data']['points']
                published = points.get(month + '-01T00:00:00')
                publication['matches_flows_input'] = production.numeric(published) and abs(
                    published * 1000 / diagnostics['days_in_month'] - baseline['total_supply']) <= 1e-8
            prices = sources.forward_prices(state, month, as_of, force)
            catalog = sources.metadata(state, [e['identifier'] for e in lineage['identifiers'] if e['identifier_kind'] == 'exact_sid'], cutoff, force)
            lineage['catalogue_freshness'] = {k: v for k, v in catalog.items() if k != 'data'}
            if catalog['available']:
                for entry in lineage['identifiers']:
                    meta = catalog['data']['series'].get(entry['identifier'].lower())
                    if meta:
                        entry.update(metadata_validation='exact catalogue identity found; stage semantics require workbook mapping',
                                     metadata=meta, frequency=meta.get('frequency'), units=meta.get('unit'),
                                     lifecycle=meta.get('lifecycle_stage'), metadata_as_of=catalog['data']['as_of'])
        warnings = validation['warnings'] + ['Operational/regulatory limits and commercial route preferences are not verified.',
                   'Aggregate maintenance revisions are not production-loss or unplanned-outage forecasts.']
        warnings += maintenance_evidence['warnings']
        if diagnostics['data_as_of'] < as_of:
            warnings.append('Daily data end before the requested as-of date')
        if mtd_check['notice']:
            warnings.append(mtd_check['notice'])
        warnings += [role + ': ' + status for role, status in record['original_file_status'].items()
                     if status != 'unchanged since registration']
        bundle = {'schema_version': '1.3', 'workflow_version':reporting.VERSION,
                  'reporting_context':reporting_context, 'run_id': str(uuid.uuid4()), 'reporting_month': month,
                  'data_as_of': diagnostics['data_as_of'], 'requested_as_of': as_of, 'generated_at': now(),
                  'registration_id': record['id'], 'sources': {k: {a: v for a, v in s.items() if a != 'original_path'}
                                                             for k, s in record['sources'].items()},
                  'code_version': code_version(), 'formula_engine_version': ENGINE_VERSION,
                  'configuration': {'mode': 'live reads' if live else 'workbook-only', 'cache_ttl_seconds': sources.TTLS,
                                    'policy': diagnostics['policy']},
                  'sid_lineage': lineage, 'source_freshness': {'cache_vintages_verified': False,
                       'original_file_status': record['original_file_status'],
                       'daily_effective_as_of': diagnostics['data_as_of'], 'ingested_at': record['registered_at'],
                       'published_production': publication},
                  'validation': validation, 'warnings': warnings,
                  'production': {'diagnostics': diagnostics, 'mtd_reconciliation':mtd_check, 'field_registry': fields, 'candidates': candidates,
                                 'candidate_coverage': candidates[0]['candidate_coverage'],
                                 'candidate_selection': {},
                                 'operating_assumptions':forecast_inputs or {},
                                 'conditional_forecast': expectation,
                                 'daily_comparison': [{'date': r['date'], 'actual_mcm_d': r['total']} for r in daily]},
                  'maintenance': maintenance_evidence,
                  'flows': {'baseline': baseline, 'observed_mtd_mcm_d': observed, 'scenarios': scenarios,
                            'maintenance_constraints': flow_constraints(f, fr, maintenance_evidence)},
                  'prices': prices, 'commercial_constraints': ['Transport tariffs, booked capacity, contracts and nominations unavailable'],
                  'previous_decisions': history.history(state)[-50:],
                  'saved_proposals': history.proposals(state)[-30:],
                  'superseded_policy': invalidation,
                  'safety': {'source_hashes_checked': True, 'workbook_writes': False, 'shooju_writes': False,
                             'all_changes_scenario_only': True}}
    from . import review_methods,field_scenarios
    bundle=review_methods.activate(bundle,books)
    package=field_scenarios.recommended_package(bundle,books,expectation)
    return {**bundle,'production':{**bundle['production'],'recommended_package':package},
        'forecast_discrepancy_bridge':{k:v for k,v in reconciliation.items()
            if k not in ('baseline_outlook','scenario_outlook','central_outlook')}}


def compact_bundle(bundle):
    """One authoritative evidence object; historical records remain as stored."""
    from .review_methods import exportable
    return exportable(bundle)


def export(state, bundle, diagnostics=False):
    # Same repository outputs convention, scoped to the review's chosen state and run.
    from report_outputs import dated_path
    from .review_methods import exportable
    bundle=exportable(bundle)
    folder = review_path(state)
    month = bundle['reporting_month']
    date.fromisoformat(month + '-01')
    # Direct backend callers get the same permanent record as CLI/UI callers.
    with history.database(state) as db:
        db.execute('INSERT OR IGNORE INTO runs VALUES(?,?,?)',
                   (bundle['run_id'], bundle.get('generated_at', now()), history.encode(bundle)))
    # Validate the full run before projection so invalid evidence cannot be hidden.
    json.dumps(bundle, allow_nan=False)
    prefix = 'norway-diagnostics-' if diagnostics else 'norway-'
    previous = list(folder.glob(f'{prefix}{month}_*.json'))
    path = dated_path(folder, prefix + month)
    write_json(path, bundle if diagnostics else compact_bundle(bundle))
    # The immutable run remains in SQLite; the visible folder keeps one current handoff per month.
    for old in previous:
        if old.resolve().parent != folder or old.is_symlink():
            raise ValueError('Refusing export cleanup outside the review folder')
        old.unlink()
    return path


def verify(state, identifier, registration=None):
    proposed, run = history.proposal(state, identifier)
    if proposed.get('kind') == 'imported' and proposed.get('input_validation', {}).get('verified'):
        proposed = {**proposed, 'kind': proposed.get('scenario_kind')}
    if proposed.get('kind') == 'production':
        from .policy import VERSION as POLICY_VERSION
        if proposed.get('policy_version') != POLICY_VERSION:
            raise ValueError('Production proposal relied on superseded policy; recalculate before verification')
    net_scenario=proposed.get('kind')=='production' and proposed.get('scenario_accounting')=='net-field-output-v1' and bool(proposed.get('net_field_overrides'))
    if not proposed.get('predicted_cells') or not (proposed.get('changes') or net_scenario):
        raise ValueError('Proposal has no verified numerical path to compare')
    if proposed['kind'] not in ('production', 'flows'):
        raise ValueError('Imported suggestions must be recalculated locally before verification')
    role = proposed['kind'] if proposed['kind'] == 'production' else 'flows'
    with opened(state, registration) as (record, books):
        if record['sources'][role]['sha256'] == run['sources'][role]['sha256']:
            raise ValueError('Verification requires a new content hash for the manually edited workbook')
        mismatches = []
        for reference, predicted in proposed['predicted_cells'].items():
            sn, address = reference.rsplit('!', 1)
            value = cell(books[role], sn, address)
            if not production.numeric(value) or abs(value - predicted) > 1e-8:
                mismatches.append({'cell': reference, 'predicted': predicted, 'observed': value})
        for change in proposed['changes']:
            sn, address = change['cell'].rsplit('!', 1)
            expected = change.get('after_formula', change['after'])
            observed = cell(books[role], sn, address, bool(change.get('after_formula')))
            if observed != expected:
                mismatches.append({'cell': change['cell'], 'expected_driver': expected, 'observed_driver': observed})
        # Independent baseline reconciliation prevents stale aggregate caches claiming success.
        check = validate(books, run['reporting_month'])
        valid = check['production_aggregate']['verified'] if role == 'production' else check['flow_current']['verified']
        if not valid:
            mismatches.append({'reason': 'Refreshed baseline arithmetic does not reconcile'})
        return {'proposal_id': identifier, 'registration_id': record['id'], 'matches': not mismatches,
                'mismatches': mismatches, 'checked_at': now(), 'source_sha256': record['sources'][role]['sha256'],
                'publication_verified': False, 'scope': 'net field outputs and exact aggregate; analyst input implementation unverified' if net_scenario else 'manual driver and predicted cells; upstream caches remain conditional'}
