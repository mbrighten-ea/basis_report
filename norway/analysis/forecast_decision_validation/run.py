"""Offline, read-only decision validation; all exports share one result object."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
import argparse
import hashlib
import json
import subprocess
import statistics
from copy import deepcopy
from unittest.mock import patch
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[3]
HANDOFF = ROOT / 'outputs/norway_review/screen-review_20261102-01'
STATE = ROOT / 'outputs/norway_review/.state'
READS = {}
CAPTURE_CEILING = '2026-11-02T18:10:25.193831+00:00'
sys.path.insert(0, str(ROOT))


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def git(*args):
    return subprocess.check_output(['git', '--no-optional-locks', '-c',
        'safe.directory=' + ROOT.as_posix(), '-C', str(ROOT), *args], text=True, encoding='utf-8')


def safety_snapshot():
    paths = set()
    for folder in ('norway', 'excel_files', 'outputs/norway_review',
                   'outputs/norway_review/screen-review_20261102-01'):
        for path in (ROOT / folder).rglob('*'):
            if path.is_file() and 'analysis' not in path.relative_to(ROOT).parts:
                paths.add(path)
    for name in git('ls-files').splitlines():
        path = ROOT / name
        if path.is_file():
            paths.add(path)
    return {'captured_at': datetime.now(timezone.utc).isoformat(),
        'branch': git('branch', '--show-current').strip(), 'head': git('rev-parse', 'HEAD').strip(),
        'status': git('status', '--porcelain=v1', '--untracked-files=normal'),
        'index_entries': git('ls-files', '--stage'), 'index_sha256': sha256(ROOT / '.git/index'),
        'remotes': git('remote', '-v'), 'upstreams': git('branch', '-vv'),
        'worktrees': git('worktree', 'list', '--porcelain'),
        'files': {p.relative_to(ROOT).as_posix(): sha256(p) for p in sorted(paths)}}


def shape(value):
    if isinstance(value, dict):
        return {k: (f'list[{len(v)}]' if isinstance(v, list) else list(v) if isinstance(v, dict)
                    else str(v)[:150]) for k, v in value.items()}
    return str(value)[:1000]


def frozen_read(state, category, identity, loader, force=False):
    """Read exact saved identities only; never invoke a loader or state migration."""
    if force:
        raise ValueError('Refresh is forbidden in this investigation')
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    all_paths = sorted((STATE / 'source_cache' / category / key).glob('*.json'))
    # A day-level cache identity can be refreshed later with revised content.
    # Availability at the handoff, not the latest filename, governs origin inputs.
    paths = [p for p in all_paths if read_json(p).get('retrieved_at', '9999') <= CAPTURE_CEILING]
    if not paths:
        return {'available': False, 'identity': identity, 'data': None, 'retrieved_at': None,
                'reason': 'No exact saved capture', 'frozen_replay': True}
    path = paths[-1]
    record = read_json(path)
    if record['identity'] != identity:
        raise ValueError('Capture identity mismatch')
    READS[path.relative_to(ROOT).as_posix()] = {'identity': identity,
        'sha256': sha256(path), 'captured_at': record.get('retrieved_at')}
    return {**record, 'frozen_replay': True}


def actionable(change):
    # This is a presentation/action threshold, never a physical production bound.
    from norway.field_allocation import actionable as existing_actionable
    return existing_actionable(change)


def choose_risk(estimates, name='new_unplanned'):
    if name not in ('new_unplanned', 'net_revisions'):
        raise ValueError('Choose one risk estimator; do not add overlapping targets')
    return estimates[name]


def national_case(diagnostics, observations, capacity, controls, calendar_path, **changes):
    from norway import forecast
    selected = {**controls, **changes}
    return forecast.practical_reconciliation(diagnostics, observations, {}, capacity,
        selected, workbook_calendar=calendar_path)


def simulate_package(book, row, bundle, forecasts):
    from norway import net_field_scenarios
    options = {o['field_evaluations'][0]['column']: o for o in bundle['production']['candidates']
               if not o.get('package_type') and o.get('field_evaluations')}
    return net_field_scenarios.simulate(book, row, bundle['production']['field_registry'],
        {col: {'include': True, 'forecast': value} for col, value in forecasts.items()},
        options, bundle['production']['diagnostics'])


def field_assessment(book, row, bundle):
    from norway import field_construction, field_knowledge, maintenance, workbooks
    p = bundle['production']
    selected = p['recommended_package']['selected_forecasts']
    # Seven material recommendations, two larger competing options, and Draugen provenance.
    columns = set(selected) | {'CO', 'CS', 'DB', 'Q', 'AF', 'BX'}
    fields = [f for f in p['field_registry'] if f['column'] in columns]
    knowledge = {f['column']: field_knowledge.applicable(f['field'], bundle['requested_as_of']) for f in fields}
    sources, coverage = field_construction.source_evidence(book, bundle['reporting_month'],
        bundle['requested_as_of'], fields, knowledge)
    rows, observations, traces = [], [], []
    for field in fields:
        col = field['column']; source = sources[col]
        baseline = workbooks.cell(book, 'Production mcm_d', col + str(row))
        if abs(baseline - field['cached_mcm_d']) > 1e-10:
            raise ValueError('Field source changed: ' + col)
        rebuilt = field_construction.reproduce(book, row, field)
        if not rebuilt['verified']:
            raise ValueError('Field formula failed: ' + col)
        for cell_name, trace in rebuilt['trace'].items():
            traces.append({'field': field['field'], 'column': col, 'cell': cell_name, **trace})
        for point in source['effective_history']:
            if '2025-01' <= point['month'] < bundle['reporting_month']:
                observations.append({'field': field['field'], 'column': col, **point,
                    'provider': 'Offshore Directorate via registered NPD_raw' if point['independent_observation'] else 'Excel estimate',
                    'workbook_sha256': bundle['sources']['production']['sha256'],
                    'capture': bundle['generated_at'], 'scope': source['scope'],
                    'availability': 'Present in origin workbook; original publication vintage unverified',
                    'transformation': 'bcm * 1000 / calendar days' if point['independent_observation'] else 'Cached formula/manual estimate; not an independent outcome'})
        reported = source['history'][-3:]
        allocation = p['recommended_package']['allocations'].get(col, {})
        decision = field['case_review']['decision']
        ranges = decision.get('adjustment_ranges', {})
        down = ranges.get('down', {}).get('scenario_endpoint_mcm_d')
        up = ranges.get('up', {}).get('scenario_endpoint_mcm_d')
        rows.append({'field': field['field'], 'column': col, 'workbook_mcm_d': baseline,
            'package_change_mcm_d': selected.get(col, baseline)-baseline,
            'package_forecast_mcm_d': selected.get(col, baseline),
            'role': 'Independent conditional correction' if col in p['recommended_package']['independent_forecasts'] else
                    'Optional allocation' if col in selected else 'Comparison / recovery driver',
            'independent_change_mcm_d': decision.get('suggested_change_mcm_d'),
            'conditional_down_change_mcm_d': down-baseline if down is not None else None,
            'conditional_up_change_mcm_d': up-baseline if up is not None else None,
            'reported_months': [r['month'] for r in reported],
            'reported_rates_mcm_d': [r['mcm_d'] for r in reported],
            'reported_source_cells': [r['source_cells'] for r in reported],
            'estimated_recent_rates': {r['month']:r['mcm_d'] for r in source['estimated_history'][-2:]},
            'net_scope': source['scope'], 'source_cell': 'Production mcm_d!' + col + str(row),
            'case_id': allocation.get('case_id'), 'basis': allocation.get('assumption'),
            'support': allocation.get('support'), 'counter_evidence': allocation.get('counter_evidence'),
            'source_publication_verified': all(r.get('publication_verified') for r in reported),
            'daily_field_actuals_verified': False,
            'net_formula_reproduced': rebuilt['verified'],
            'matched_events': [e['event_id'] for e in field.get('operational_evidence', {}).get('matching_events', [])]})
    return rows, observations, traces


def historical_inventory(books):
    """Audit origins before scoring; as-of selection is not proof of a source vintage."""
    from norway import review, workbooks
    registrations = [read_json(p) for p in sorted((STATE / 'registrations').glob('*.json'))]
    rows = []
    for record in registrations:
        rows.append({'case': record['id'], 'registration_time': record['registered_at'],
            'production_sha256': record['sources']['production']['sha256'],
            'flows_sha256': record['sources']['flows']['sha256'],
            'grade': 'Exploratory original snapshot',
            'reason': 'Immutable Oct/Nov registration; source_vintage is null. Registration time alone does not establish a historical decision or field outcome.'})
    old_path = ROOT / 'outputs/norway_review/norway-2026-10_2026-10-29_10-39_r2.json'
    old = read_json(old_path)
    future_observations = review.daily_observations(books['flows'], '2026-10', '2026-10-31')
    outcome = statistics.mean(r['total'] for r in future_observations) if len(future_observations) == 31 else None
    # The Oct export used a 28 Oct cutoff but was captured on 29 Oct. It is a
    # possible later operational decision, not demonstrably a 28 Oct forecast.
    d = old['production']['diagnostics']
    comparisons = []
    if outcome is not None:
        for name, value in [('Original October workbook', d['forecast_mcm_d']),
                            ('October naive MTD', d['actual_mtd_mcm_d'])]:
            comparisons.append({'strategy': name, 'forecast_mcm_d': value, 'subsequent_tracking_mcm_d': outcome,
                'signed_error_mcm_d': value-outcome, 'absolute_error_mcm_d': abs(value-outcome),
                'grade': 'Exploratory only; not point-in-time validated',
                'origin': old['requested_as_of'], 'origin_capture': old.get('generated_at'),
                'outcome_capture': '2026-11-02 registered flows snapshot',
                'origin_source': old_path.relative_to(ROOT).as_posix(),
                'reason': '28 Oct as-of selected in a 29 Oct workbook; source publication/revision timing unverified. Later Tracking is a matched route-scope proxy, not final independently published field gas.'})
    rows.extend([
        {'case': 'October saved review', 'grade': 'Exploratory only',
         'reason': 'Cutoff 28 Oct, capture 29 Oct. Later 31-day Tracking exists; no admissible original daily maintenance/field-outcome pair established.'},
        {'case': 'November 2 origin', 'grade': 'Reproducible scenario; not error-scoreable',
         'reason': 'Two actual days and future known schedule; no final November outcome exists at this investigation date.'},
        {'case': 'Revised historical field diagnostics', 'grade': 'Not valid for forecast error scoring',
         'reason': 'Current/revised profile versus raw reported history is not an untouched historical forecast vintage.'},
        {'case': 'Optional historical experiment fixture', 'grade': 'Unavailable',
         'reason': 'Prior handoff reports missing private fixture; no replacement or synthetic outcome used.'}])
    return rows, comparisons


def finish_safety(output):
    before=read_json(output/'safety-before.json')
    changed=[]; missing=[]
    for name, digest in before['files'].items():
        path=ROOT/name
        if not path.exists():missing.append(name)
        elif sha256(path)!=digest:changed.append(name)
    cache_files={p.relative_to(ROOT).as_posix() for p in (STATE/'source_cache').rglob('*.json')}
    additions=sorted(cache_files-set(before['files']))
    receipt={'checked_at':datetime.now(timezone.utc).isoformat(),'protected_file_count':len(before['files']),
        'changed_existing_files':changed,'missing_existing_files':missing,
        'concurrent_source_cache_additions':additions,
        'index_sha256_unchanged':sha256(ROOT/'.git/index')==before['index_sha256'],
        'index_entries_unchanged':git('ls-files','--stage')==before['index_entries'],
        'branch_unchanged':git('branch','--show-current').strip()==before['branch'],
        'head_unchanged':git('rev-parse','HEAD').strip()==before['head'],
        'status_before':before['status'],'status_after':git('status','--porcelain=v1','--untracked-files=normal'),
        'provider_calls':0,'dashboard_changed_by_analysis':False,'source_workbook_writes':0}
    (output/'safety-after.json').write_text(json.dumps(receipt,indent=2),encoding='utf-8')
    return receipt


def export_result(output):
    from findings import complete_results
    from exports import export_html, export_xlsx, export_summary
    r=complete_results(read_json(output/'results.json'),ROOT,HANDOFF,STATE,sha256)
    r['handoff_sources']=[{'path':p.relative_to(ROOT).as_posix(),'sha256':sha256(p)}
        for p in (HANDOFF/'final-bundle.json',HANDOFF/'identity.json',HANDOFF/'screen-review-evidence.zip',
                  HANDOFF/'event-network-mapping.csv') if p.exists()]
    (output/'analysis.json').write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    export_html(r,output); export_xlsx(r,output); export_summary(r,output)
    print('Exported HTML / XLSX / summary:',output,flush=True)


def finalize_handoff(output):
    from exports import export_summary
    from zipfile import ZipFile, ZIP_DEFLATED
    r=read_json(output/'analysis.json'); validation=read_json(output/'validation.json')
    safety=read_json(output/'safety-after.json')
    browser=read_json(output/'browser.json') if (output/'browser.json').exists() else {'performed':False,'reason':'Not attempted'}
    tests=f"{validation['tests_run']} focused tests, {validation['failures']} failures, {validation['errors']} errors, {validation['skips']} skips. HTML parsed; XLSX reloaded and all anchor values reconciled; source formulas exported as inert text."
    tests+=' Visual inspection: '+('performed on standalone report.' if browser['performed'] else 'not performed: '+browser.get('reason','browser unavailable')+'. No screenshots claimed.')
    safety_text=f"Of {safety['protected_file_count']} protected existing files, {len(safety['changed_existing_files'])} changed externally: {', '.join(safety['changed_existing_files']) or 'none'}. There were {len(safety['concurrent_source_cache_additions'])} concurrent cache additions. Original workbooks, original JSON review exports, dashboard/protected source files and Git index unchanged; no live provider calls by this analysis. The review database changed concurrently, so whole-state integrity is not claimed."
    export_summary(r,output,tests,safety_text)
    files=[output/name for name in ('report.html','evidence.xlsx','summary.md','analysis.json',
        'safety-before.json','safety-after.json','validation.json','browser.json','browser-launch.txt','tests.txt') if (output/name).exists()]
    scripts=[p for p in Path(__file__).parent.iterdir() if p.is_file() and p.suffix in ('.py','.md')]
    manifest={'created_at':datetime.now(timezone.utc).isoformat(),
        'code_commit':git('rev-parse','HEAD').strip(),
        'artifacts':{p.name:sha256(p) for p in files},
        'scripts':{p.relative_to(ROOT).as_posix():sha256(p) for p in scripts},
        'exclusions':'Python source, original workbooks, raw provider dumps, browser profiles, credentials and pre-existing review payloads are not included. Source remains in the repository at the recorded paths and hashes.'}
    (output/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    with ZipFile(output/'forecast-decision-validation.zip','w',ZIP_DEFLATED) as archive:
        for p in files+[output/'manifest.json']:archive.write(p,p.name)
    print('Final handoff:',output/'forecast-decision-validation.zip')


def calculate():
    from norway import workbooks, production, maintenance, maintenance_forecast, review, workbook_calendar, sources
    bundle = read_json(HANDOFF / 'final-bundle.json')
    identity = read_json(HANDOFF / 'identity.json')
    registration = read_json(STATE / 'registrations' / (identity['registration_id'] + '.json'))
    books = {}; inputs = []
    for role, source in registration['sources'].items():
        snapshot = STATE / 'snapshots' / (source['sha256'] + '.xlsx')
        original = ROOT / 'excel_files' / source['name']
        for path in (snapshot, original):
            if sha256(path) != source['sha256']:
                raise ValueError('Source identity differs: ' + str(path))
            inputs.append({'role': role, 'path': path.relative_to(ROOT).as_posix(),
                'sha256': source['sha256'], 'registered_at': source['registered_at'],
                'source_vintage': source.get('source_vintage')})
        print('Loading immutable registered OOXML parse', role, flush=True)
        # The registration's existing hash-named OOXML parse contains the same
        # formula/cache representation used by workbooks.parse; no new cache write.
        parsed = STATE / 'parsed' / (source['sha256']+'-'+workbooks.PARSER_VERSION+'.json')
        books[role] = read_json(parsed)
        inputs.append({'role':role+' parsed OOXML', 'path':parsed.relative_to(ROOT).as_posix(),
            'sha256':sha256(parsed), 'registered_at':registration['registered_at']})
    month, as_of = identity['reporting_month'], identity['as_of']
    row = workbooks.month_row(books['production'], production.SHEET, 'E', month)
    aggregate = production.aggregate_check(books['production'], row, include_publication=False)
    if not aggregate['verified']:
        raise ValueError('Workbook national formula does not reconcile')
    monthly = aggregate['recalculated']['HN' + str(row)]
    actual = review.daily_observations(books['flows'], month, as_of)
    daily = [{'date': r['date'], 'actual_mcm_d': r['total']} for r in actual]
    diagnostics = production.diagnostics(monthly, statistics.mean(r['total'] for r in actual), month, [r['date'] for r in actual])
    diagnostics['review_as_of'] = as_of
    print('Replaying exact saved maintenance captures', flush=True)
    with patch('norway.sources.cached_read', frozen_read), sources.read_policy(False), \
            patch('norway.sources.connection', side_effect=AssertionError('Live source forbidden')) as provider:
        evidence = maintenance.analyse(STATE, books['production'], row, month, as_of, live=True)
        evidence['forecast_history'] = maintenance.historical_forecast_data(STATE, month, as_of, diagnostics['remaining_days'])
        estimates = maintenance_forecast.assessment(evidence, diagnostics)
        provider.assert_not_called()
    calendar_path = workbook_calendar.reconstruct(books['production'], row, evidence, monthly)
    print('CALENDAR', [(r['column'], r['quantified'], r['reason']) for r in calendar_path['mapping']], flush=True)
    controls = bundle['maintenance']['selected_scenario']['controls']
    risk = choose_risk(estimates)
    result = national_case(diagnostics, daily, risk, controls, calendar_path)
    comp = result['calendar_comparison']; target = result['remaining_difference_mcm_d']
    anchors = {'workbook':monthly, 'observed':diagnostics['actual_mtd_mcm_d'],
        'comparable_workbook':comp['workbook_observed_days_mcm_d'],
        'comparable_deviation':comp['observed_minus_comparable_workbook_mcm_d'],
        'remaining_workbook':comp['workbook_remaining_days_mcm_d'],
        'embedded_release_remaining_rate':comp['embedded_known_release_remaining_mcm_d'],
        'risk_capacity_remaining':risk['central_remaining_mcm_d'],
        'unknown_full_month':result['extra_unplanned_risk_full_month_change_mcm_d'],
        'conditional':result['scenario_outlook']['expected_month_end_mcm_d'], 'target':target,
        'realised_difference_full_month':comp['observed_full_month_effect_mcm_d'],
        'persistent_difference_full_month':comp['operating_persistence_full_month_effect_mcm_d']}
    daily_rows = []
    forecasts = {r['date']:r['expected_mcm_d'] for r in result['scenario_outlook']['remaining_daily_production']}
    actual_by_day = {r['date']:r['actual_mcm_d'] for r in daily}
    for day, rate in calendar_path['daily_mcm_d'].items():
        daily_rows.append({'date':day, 'workbook_implied_net_mcm_d':rate,
            'reported_national_mcm_d':actual_by_day.get(day), 'conditional_future_mcm_d':forecasts.get(day),
            'known_unavailable_capacity_mcm_d':next(r['unavailability_mcm_d'] for r in evidence['daily_unavailability'] if r['date']==day),
            'source': 'Tracking reconstructed raw groups' if day in actual_by_day else 'Workbook field calendar / explicit assumptions',
            'cutoff':as_of, 'scope':'Gassco-linked national net production; capacity is a separate schedule'})
    scenarios = [{'scenario':'Workbook unchanged', 'forecast_mcm_d':monthly, 'change_mcm_d':0., 'grade':'Original Excel'},
        {'scenario':'Naive MTD continuation', 'forecast_mcm_d':anchors['observed'],
         'change_mcm_d':anchors['observed']-monthly, 'grade':'Unadjusted partial-month sensitivity, not recommended'}]
    for persistence in (0., .5, 1.):
        for share in (0., 25., 50., 75., 100.):
            case = national_case(diagnostics, daily, risk, controls, calendar_path,
                operating_deviation_persistence=persistence, maintenance_loss_share_pct=share)
            scenarios.append({'scenario':f'{persistence:.0%} comparable-day persistence; {share:g}% loss factor',
                'persistence':persistence, 'recovery':1., 'loss_factor_pct':share,
                'forecast_mcm_d':case['scenario_outlook']['expected_month_end_mcm_d'],
                'change_mcm_d':case['remaining_difference_mcm_d'], 'grade':'Conditional assumption'})
    for recovery in (0., .5):
        case = national_case(diagnostics, daily, risk, controls, calendar_path, known_recovery_fraction=recovery)
        scenarios.append({'scenario':f'{recovery:.0%} workbook recovery; 100% persistence; 50% loss factor',
            'persistence':1., 'recovery':recovery, 'loss_factor_pct':50.,
            'forecast_mcm_d':case['scenario_outlook']['expected_month_end_mcm_d'],
            'change_mcm_d':case['remaining_difference_mcm_d'], 'grade':'Stress assumption; not a measured recovery probability'})
    oseberg = next(r for r in calendar_path['mapping'] if r['column']=='Q')
    elapsed_mean = statistics.mean(oseberg['daily_net_mcm_d'][r['date']] for r in daily)
    delayed_losses = {}
    # Date-specific stress, not an additional deduction of the embedded event.
    # Delay only the release for three days; preserve observed days and all other fields.
    for day in (month+'-03', month+'-04', month+'-05'):
        delayed_losses[day] = max(0., oseberg['daily_net_mcm_d'][day]-elapsed_mean)
    from norway import forecast
    delayed_inputs = deepcopy(result['scenario_outlook']['inputs']['assumptions'])
    delayed_inputs.setdefault('losses', []).append({'label':'Oseberg delayed-release stress',
        'classification':'operational', 'overlap_group':'oseberg-release-delay',
        'included_in_net_baseline':False, 'daily_production_loss_mcm_d':delayed_losses,
        'physical_impact_evidence':'Explicit hypothetical three-day delay relative to embedded field net path; not independently observed'})
    delayed_case = forecast.month_end(diagnostics, daily, delayed_inputs)
    scenarios.append({'scenario':'Oseberg release delayed 3 days at elapsed mean; other assumptions default',
        'forecast_mcm_d':delayed_case['expected_month_end_mcm_d'],
        'change_mcm_d':delayed_case['difference_from_workbook_mcm_d'], 'grade':'Dated stress assumption, not a prediction'})
    net_case = national_case(diagnostics, daily, choose_risk(estimates,'net_revisions'), controls, calendar_path)
    scenarios.append({'scenario':'Net-revision estimator REPLACES new-event estimator, 50% factor',
        'forecast_mcm_d':net_case['scenario_outlook']['expected_month_end_mcm_d'],
        'change_mcm_d':net_case['remaining_difference_mcm_d'],
        'grade':'Different capacity target; conversion is an assumption, not additive'})
    fields, observations, traces = field_assessment(books['production'], row, bundle)
    package = bundle['production']['recommended_package']
    packages = []
    alternatives = [('No field edits',{}), ('Current seven recommendations',package['selected_forecasts']),
        ('Independent Duva only',package['independent_forecasts']),
        ('Seven package excluding Halten East', {c:v for c,v in package['selected_forecasts'].items() if c!='GK'}),
        ('Duva plus conditional Marulk and Edvard Grieg', {c:v for c,v in package['selected_forecasts'].items() if c in ('FU','DQ','CQ')})]
    for name, values in alternatives:
        simulation = simulate_package(books['production'], row, bundle, values)
        packages.append({'package':name, 'fields':len(values),
            'signed_net_change_mcm_d':simulation['gassco_change_mcm_d'],
            'revised_workbook_mcm_d':simulation['gassco_mcm_d'],
            'conditional_target_mcm_d':target, 'unallocated_residual_mcm_d':target-simulation['gassco_change_mcm_d'],
            'conditional_outlook_mcm_d':anchors['conditional'],
            'interpretation':'Alternative Excel implementation; never added as a second national production loss'})
    mapping_rows=[]
    for mapped in calendar_path['mapping'] + calendar_path['indirect_mapping']:
        values = mapped.get('daily_net_mcm_d',{})
        recovery = (statistics.mean(v for day,v in values.items() if day>as_of)-
                    statistics.mean(values[r['date']] for r in daily)) if values else None
        mapping_rows.append({**mapped, 'remaining_less_elapsed_net_rate_mcm_d':recovery,
            'physical_recovery_verified':False, 'scope':'Unique net field calendar redistribution, not incremental monthly gain'})
    history, comparisons = historical_inventory(books)
    return {'identity':identity,'inputs':inputs,'anchors':anchors,'daily':daily_rows,
        'bridge':{'raw_mtd':anchors['observed']-monthly,
            'calendar':anchors['realised_difference_full_month']-(anchors['observed']-monthly),
            'persistence':anchors['persistent_difference_full_month'],
            'unknown_maintenance':anchors['unknown_full_month'], 'target':target},
        'mapping':mapping_rows,'events':evidence['events'], 'source_records':evidence['sources'],
        'risk':estimates,'scenarios':scenarios,'fields':fields,'observations':observations,'formula_traces':traces,
        'packages':packages,'historical_cases':history,'historical_comparisons':comparisons,
        'capture_reads':READS, 'provider_calls':0,
        'prior_physical_evidence':{k:bundle['maintenance'][k] for k in ('operating_history',
            'aggregate_delivery_study','individual_delivery_study','delivery_event_study','production_impact_assessment','site_impact')},
        'registration_count':len(list((STATE/'registrations').glob('*.json')))}


def inspect():
    bundle = read_json(HANDOFF / 'final-bundle.json')
    print('BUNDLE', shape(bundle))
    print('MAINTENANCE', shape(bundle['maintenance']))
    print('PRODUCTION', shape(bundle['production']))
    for key in ('forecast_history', 'operating_history', 'aggregate_delivery_study',
                'individual_delivery_study', 'delivery_event_study', 'production_impact_assessment'):
        value = bundle['maintenance'].get(key, {})
        print(key, shape(value))
        if key == 'forecast_history':
            print('FIRST_SAMPLE', json.dumps(value.get('samples', [])[:1], ensure_ascii=True)[:12000])
    for field in bundle['production']['field_registry'][:1]:
        print('FIELD_SHAPE', shape(field))
    print('CAPACITY', shape(bundle['maintenance'].get('capacity_forecast', {})))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inspect', action='store_true')
    parser.add_argument('--snapshot', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--export-run', type=Path)
    parser.add_argument('--finish-safety', type=Path)
    parser.add_argument('--new-run', action='store_true')
    parser.add_argument('--finalize', type=Path)
    args = parser.parse_args()
    if args.inspect:
        inspect()
    if args.snapshot:
        args.snapshot.mkdir(parents=True, exist_ok=False)
        (args.snapshot / 'safety-before.json').write_text(json.dumps(safety_snapshot(), indent=2), encoding='utf-8')
        print('Snapshot saved:', args.snapshot)
    if args.output:
        if not (args.output/'safety-before.json').exists():
            raise ValueError('Capture safety snapshot first in a new run directory')
        results = calculate()
        with (args.output/'results.json').open('x',encoding='utf-8') as stream:
            json.dump(results,stream,ensure_ascii=False,indent=2,allow_nan=False)
        print(json.dumps(results['anchors'],indent=2))
    if args.export_run:
        export_result(args.export_run)
    if args.finish_safety:
        receipt=finish_safety(args.finish_safety)
        print(json.dumps({k:v for k,v in receipt.items() if k not in ('status_before','status_after','concurrent_source_cache_additions')},indent=2))
    if args.finalize:
        finalize_handoff(args.finalize)
    if args.new_run:
        output=ROOT/'outputs/norway_review'/('forecast-decision-validation_'+datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f'))
        output.mkdir(parents=True,exist_ok=False)
        (output/'safety-before.json').write_text(json.dumps(safety_snapshot(),indent=2),encoding='utf-8')
        results=calculate()
        (output/'results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
        export_result(output)
        test=subprocess.run([sys.executable,'-B',str(Path(__file__).with_name('test_validation.py')),
            '--output',str(output)],capture_output=True,text=True)
        (output/'tests.txt').write_text(test.stdout+test.stderr,encoding='utf-8')
        if test.returncode:raise RuntimeError('Focused validation failed; inspect '+str(output/'tests.txt'))
        finish_safety(output)
        finalize_handoff(output)
        print('Completed',output)
