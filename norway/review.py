"""Shared CLI/UI orchestration and compact ChatGPT handoff."""
import calendar
from datetime import date, datetime, timezone
from pathlib import Path
import re
import subprocess
import uuid

from . import ENGINE_VERSION, VERSION
from . import flows, history, production, sources
from .workbooks import ROOT, cell, digest, month_row, now, opened, state_path, write_json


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
        if all(production.numeric(v) for v in values.values()):
            groups = {'UK': ['H', 'I', 'J'], 'FR_BE': ['D', 'E'], 'NL_DE': ['F', 'G'], 'DK_PL': ['K']}
            independent = {}
            for key, columns in groups.items():
                raw = [cell(book, 'Tracking', f'{col}{row}') for col in columns]
                if not all(production.numeric(v) for v in raw):
                    raise ValueError(f'Daily raw inputs missing: {dt} {key}')
                independent[key] = sum(raw)
                if abs(independent[key] - values[key]) > 1e-8:
                    raise ValueError(f'Daily aggregate cache mismatch: {dt} {key}; refresh workbook')
            records.append({'date': dt, **independent, 'total': sum(independent.values())})
    records.sort(key=lambda r: r['date'])
    if len(records) != len({r['date'] for r in records}):
        raise ValueError('Duplicate daily observation dates')
    return records


def code_version():
    files = [*Path(__file__).parent.glob('*.py'), ROOT / 'norway_dashboard.py', ROOT / 'extract_basis.py', ROOT / 'extract_eod.py']
    file_hashes = {p.relative_to(ROOT).as_posix(): digest(p) for p in files if p.is_file()}
    try:
        git = 'C:/Users/martell.brighten/AppData/Local/Programs/Git/cmd/git.exe'
        cmd = [git, '-c', f'safe.directory={ROOT.as_posix()}', '-C', str(ROOT)]
        commit = subprocess.check_output(cmd + ['rev-parse', 'HEAD'], text=True, stderr=subprocess.DEVNULL).strip()
        dirty = bool(subprocess.check_output(cmd + ['status', '--porcelain'], text=True, stderr=subprocess.DEVNULL).strip())
        return {'commit': commit, 'working_tree_dirty': dirty, 'package': VERSION, 'files_sha256': file_hashes}
    except (OSError, subprocess.CalledProcessError):
        return {'commit': None, 'package': VERSION, 'working_tree_dirty': None, 'files_sha256': file_hashes}


def maintenance(book, row, month):
    # Monthly maintenance is already embedded in the forecast. Never add it again.
    rows = []
    sn = 'maintenance'
    try:
        r = month_row(book, sn, 'A', month)
        for i in range(2, 27):
            from openpyxl.utils import get_column_letter
            column = get_column_letter(i)
            name, value = cell(book, sn, column + '26'), cell(book, sn, f'{column}{r}')
            if name and production.numeric(value):
                rows.append({'asset': name, 'monthly_mean_mcm_d': value, 'cell': f'{sn}!{column}{r}',
                             'classification': 'model maintenance assumption; planned/unplanned attribution unverified'})
    except ValueError:
        pass
    return {'embedded_monthly_assumptions': rows, 'additional_maintenance_applied_mcm_d': 0,
            'remaining_month_schedule': None, 'historical_unplanned_expectation': None,
            'historical_vintage_coverage': 'unavailable before immutable local registrations began',
            'warnings': ['Embedded maintenance is not incremental lost supply.',
                         'No credible daily remaining-month additions without event disclosure vintages.',
                         'Historical planned and unplanned outages cannot be separated from these caches; no backtest claim.']}


def validate(books, month):
    pr = month_row(books['production'], production.SHEET, 'E', month)
    fr = month_row(books['flows'], 'Forecasts', 'D', month)
    p, f = books['production'], books['flows']
    baseline = cell(p, production.SHEET, f'HN{pr}')
    flow_input = cell(f, 'Forecasts', f'E{fr}')
    days = calendar.monthrange(int(month[:4]), int(month[5:7]))[1]
    warnings = []
    if not production.numeric(baseline) or not production.numeric(flow_input):
        raise ValueError('Missing production/flows total caches')
    if abs(baseline - flow_input) > 1e-8:
        warnings.append('Production workbook total differs from flows input')
    day_checks = {'production': cell(p, production.SHEET, f'D{pr}') == days,
                  'flows': cell(f, 'Forecasts', f'B{fr}') == days}
    volume_checks = {'production': abs(cell(p, production.SHEET, f'HM{pr}') - baseline * days / 1000) <= 1e-8,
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
    formula = cell(p, production.SHEET, f'HN{pr}', True) or ''
    anomaly = len(re.findall(r'\bEB' + str(pr) + r'\b', formula)) == 2
    if anomaly:
        warnings.append(f'Formula anomaly: {production.SHEET}!HN{pr} subtracts EB{pr} twice (cached EB={cell(p, production.SHEET, f"EB{pr}")})')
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


def analyse(state, month, as_of=None, registration=None, live=False, force=False, threshold=None):
    date.fromisoformat(month + '-01')
    as_of = as_of or date.today().isoformat()
    date.fromisoformat(as_of)
    with opened(state, registration) as (record, books):
        validation = validate(books, month)
        pr, fr = validation['production_row'], validation['flows_row']
        p, f = books['production'], books['flows']
        daily = daily_observations(f, month, as_of)
        if not daily:
            raise ValueError('No complete cached daily Tracking observations for this reporting month/as-of')
        actual = sum(r['total'] for r in daily) / len(daily)
        forecast = cell(p, production.SHEET, f'HN{pr}')
        policy = history.approved_policy(state)
        if threshold is not None:
            if not production.numeric(threshold) or threshold <= 0:
                raise ValueError('Provisional threshold must be finite and positive')
            policy = {**policy, 'threshold': threshold, 'approved': False, 'reason': 'One-run provisional CLI override'}
        diagnostics = production.diagnostics(forecast, actual, month, [r['date'] for r in daily],
                                            policy['threshold'], policy['residual_range'])
        diagnostics['policy'].update(approved=policy['approved'], approval_record=policy)
        hp = cell(p, production.SHEET, f'HP{pr}')
        diagnostics['workbook_hp_cache_mcm_d'] = hp
        diagnostics['hp_matches_reconstructed_mtd'] = production.numeric(hp) and abs(hp - actual) <= 1e-8
        fields = production.registry(p, pr)
        candidates = [{'kind': 'no-change', **diagnostics['no_change']}]
        # Review existing assumptions first; never manufacture field flexibility to close a total gap.
        eligible = [r for r in fields if 'sensitivity_mcm_d_per_unit' in r and r['manual_component_mcm_d'] != 0]
        eligible.sort(key=lambda r: (not r['affects_gassco'], abs(r['manual_component_mcm_d']), r['field']))
        for entry in eligible[:4]:
            scenario = production.simulate(p, pr, entry['column'], 0)
            scenario.update(field=entry['field'], reason='Investigate removal of an existing explicit manual assumption',
                            rank_basis='supported arithmetic; existing assumption; smaller intervention first',
                            confidence='investigation only; no commercial or operational recommendation')
            candidates.append(scenario)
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
        warnings = validation['warnings'] + ['Workbook caches may be stale; source retrieval vintages are unknown.',
                   'Operational/regulatory limits and commercial route preferences are not verified.',
                   'Historical unplanned-maintenance expectation unavailable; no hindsight backtest performed.']
        if diagnostics['data_as_of'] < as_of:
            warnings.append('Daily data end before the requested as-of date')
        if not diagnostics['hp_matches_reconstructed_mtd']:
            warnings.append('Production HP cache differs from the selected daily MTD coverage')
        warnings += [role + ': ' + status for role, status in record['original_file_status'].items()
                     if status != 'unchanged since registration']
        bundle = {'schema_version': '1.0', 'run_id': str(uuid.uuid4()), 'reporting_month': month,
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
                  'production': {'diagnostics': diagnostics, 'field_registry': fields, 'candidates': candidates,
                                 'daily_comparison': [{'date': r['date'], 'actual_mcm_d': r['total']} for r in daily]},
                  'maintenance': maintenance(p, pr, month),
                  'flows': {'baseline': baseline, 'observed_mtd_mcm_d': observed, 'scenarios': scenarios},
                  'prices': prices, 'commercial_constraints': ['Transport tariffs, booked capacity, contracts and nominations unavailable'],
                  'previous_decisions': history.history(state)[-50:],
                  'saved_proposals': history.proposals(state)[-30:],
                  'safety': {'source_hashes_checked': True, 'workbook_writes': False, 'shooju_writes': False,
                             'all_changes_scenario_only': True}}
    return bundle


def export(state, bundle):
    # Same repository outputs convention, scoped to the review's chosen state and run.
    identifier = str(uuid.UUID(bundle['run_id']))
    path = state_path(state) / 'exports' / identifier / 'review_bundle.json'
    write_json(path, bundle)
    return path


def verify(state, identifier, registration=None):
    proposed, run = history.proposal(state, identifier)
    if not proposed.get('predicted_cells') or not proposed.get('changes'):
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
                'publication_verified': False, 'scope': 'manual driver and predicted cells; upstream caches remain conditional'}
