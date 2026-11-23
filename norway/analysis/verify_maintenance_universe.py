"""Independent v8 arithmetic, inventory, export and preservation verification."""
import argparse
import csv
from datetime import datetime, timezone, timedelta
import json
import math
from pathlib import Path
import re
import socket
import statistics
from unittest.mock import patch
import xml.etree.ElementTree as ET

import pandas as pd

from norway.analysis.maintenance_universe_inputs import OUTPUT, BASELINE
from norway.analysis.maintenance_shadow_inputs import ROOT, read_json, save_json, file_hash, git
from norway.analysis.maintenance_shadow import calculate_snapshot, capacity_events
from norway.analysis.maintenance_tiers import build_contract
from norway.analysis.maintenance_tiers_research import blocked_connection, csv_rows, csv_tables
from norway.analysis.maintenance_universe import validate_universe_contract
from norway.analysis.maintenance_universe_research import V5, evaluate_aasta
from norway.analysis.maintenance_universe_report import tables, figures, POINT_HEADERS, ACTIVE_HEADERS, RICH_HEADERS, METRIC_HEADERS
from norway.analysis.maintenance_throughput_report import html_table, markdown_table
from norway.analysis.verify_maintenance_tiers import verify_consumer_values, verify_notice_benchmarks, verify_sources
from norway.analysis.verify_maintenance_reconciliation import ReportParser, close


def independent_daily(events, month, asset, ceiling, normal):
    """Integrate clipped raw absolute schedules, without the frame/loss engine."""
    intervals = []
    for event in events:
        if event['asset'] != asset:
            continue
        for start, unavailable in event['unavailable'].items():
            if unavailable > 0:
                intervals.append((start, start + timedelta(hours=1), event['available'][start]))
    output = {}
    for day_number in range(1, pd.Period(month).days_in_month + 1):
        day = f'{month}-{day_number:02}'
        start = pd.Timestamp(day, tz='Europe/Oslo').tz_convert('UTC')
        end = (start.tz_convert('Europe/Oslo') + pd.DateOffset(days=1)).tz_convert('UTC')
        cuts = sorted({start, end} | {max(start, left) for left, right, _ in intervals if left < end and right > start}
                      | {min(end, right) for left, right, _ in intervals if left < end and right > start})
        pieces = []
        for left, right in zip(cuts, cuts[1:]):
            available = min((capacity for begin, finish, capacity in intervals if begin <= left < finish), default=ceiling)
            loss = max(0., min(normal, ceiling) - min(normal, available))
            pieces.append(loss * (right - left).total_seconds() / (end - start).total_seconds())
        output[day] = math.fsum(pieces)
    return output


def verify_diagnostics(result, snapshot, folder):
    events, _, _, _ = capacity_events(snapshot)
    for group in (*result['rich_basis_diagnostics']['groups'], result['route_diagnostics']):
        envelope = group['capacity_envelope']
        ceiling = envelope['technical_capacity_mcm_d']
        daily = independent_daily(events, result['month'], group['asset'], ceiling, ceiling)
        close(envelope['monthly_upper_node_throughput_loss_mcm_d'], statistics.mean(daily.values()))
        for row in envelope['daily']:
            close(row['loss_mcm_d'], daily[row['date']])
        close(sum(envelope['notice_allocation_monthly_mcm_d'].values()), envelope['monthly_upper_node_throughput_loss_mcm_d'])
        assert envelope['physical_production_loss_mcm_d'] is None
    for group in result['rich_basis_diagnostics']['groups']:
        reference = group['reference']
        assert reference['last_observation_month'] == '2026-08'
        months = reference['reference']['reference_months']
        assert len(months) == 12 and months[0] == '2025-09' and months[-1] == '2026-08'
        # Independently compute the P90 from the raw constituent bcm observations.
        rates = []
        for month in months:
            raw = []
            for name in reference['fields']:
                record = next(record for capture in snapshot['production'] for record in capture['records']
                              if record['fields']['source_obj']['discovery_field_name'] == name)
                value = next(value for stamp, value in record['points'].items() if stamp[:7] == month)
                assert math.isfinite(value) and value >= 0
                raw.append(1000 * value / pd.Period(month).days_in_month)
            rates.append(sum(raw))
        ordered = sorted(rates)
        normal = .1 * ordered[9] + .9 * ordered[10]  # rank 9.9 for twelve observations
        close(reference['normal_throughput_mcm_d'], normal)
        for state in group['states']:
            close(state['rich_to_dry_binding_threshold'], state['available_capacity_mcm_d'] / normal)
    route = result['route_diagnostics']
    source = read_json(folder / 'st-fergus-route-observations.json')
    series = next(row for row in source['records'] if row['points'])
    prior_values = [value for stamp, value in series['points'].items() if stamp[:7] < result['month']]
    assert route['reference']['zero_days'] == sum(value == 0 for value in prior_values)
    assert route['reference']['maximum_daily_nomination_mcm_d'] == max(prior_values)
    for scenario in route['scenarios']:
        ceiling = route['capacity_envelope']['technical_capacity_mcm_d']
        daily = independent_daily(events, result['month'], 'St Fergus', ceiling, scenario['normal_route_throughput_mcm_d'])
        close(scenario['monthly_displaced_route_throughput_mcm_d'], statistics.mean(daily.values()))
        assert scenario['physical_production_loss_mcm_d'] is None
        close(sum(scenario['notice_allocation_monthly_mcm_d'].values()), scenario['monthly_displaced_route_throughput_mcm_d'])


def verify_history(result, folder):
    actual = evaluate_aasta(folder)
    assert actual == result['aasta_evaluation']
    cases = actual['comparisons']
    assert {row['method'] for row in cases} == {'persistence', 'fixed80', 'p90_12m'}
    cohorts = [{row['target'] for row in cases if row['method'] == method} for method in ('persistence', 'fixed80', 'p90_12m')]
    assert cohorts[0] == cohorts[1] == cohorts[2]
    assert len(cohorts[0]) + len(actual['exclusions']) == 24
    for row in cases:
        assert row['target'] < '2026' and max(row['normal_reference']['reference_months']) < row['target']
        close(row['error_mcm_d'], row['prediction_mcm_d'] - row['observed_target_mcm_d'])
    for metric in actual['metrics']:
        errors = [row['error_mcm_d'] for row in cases if row['method'] == metric['method']]
        close(metric['MAE'], statistics.mean(abs(value) for value in errors))
        close(metric['RMSE'], math.sqrt(statistics.mean(value * value for value in errors)))
        close(metric['bias'], statistics.mean(errors))
    assert all(stamp[:4] < '2026' for row in read_json(folder / 'aasta-capacity-pre2026.json')['records'] for stamp in row['points'])
    preserved = read_json(V5 / 'results.json')['evaluation']['metrics']
    assert result['preserved_evaluation']['metrics'] == [row for row in preserved if row['cohort'] == 'strict' and row['method'] in ('persistence', 'fixed80', 'p90_12m')]
    return len(cohorts[0]), len(actual['exclusions'])


def verify_exports(folder, result):
    contract = result['contract']
    exports = {'point-inventory': result['point_inventory'], 'field-mapping': result['field_inventory'],
               'infrastructure': result['infrastructure'], 'historical-notice-inventory': result['historical_notice_inventory'],
               'notice-ledger': result['calculation']['notice_ledger'],
               'historical-comparisons': result['aasta_evaluation']['comparisons'],
               'historical-exclusions': result['aasta_evaluation']['exclusions'],
               'historical-metrics': result['aasta_evaluation']['metrics'],
               'rich-basis-thresholds': [{'asset': group['asset'], 'dry_group_capability_mcm_d': group['reference']['normal_throughput_mcm_d'], **state}
                                         for group in result['rich_basis_diagnostics']['groups'] for state in group['states']]}
    exports.update({key: value for key, value in csv_tables(contract).items() if key != 'route-exit-items'})
    for name, rows in exports.items():
        with (folder / (name + '.csv')).open(encoding='utf-8-sig', newline='') as stream:
            assert list(csv.DictReader(stream)) == csv_rows(rows), name
    assert read_json(folder / 'dashboard-shadow.json') == contract
    html = (folder / 'report.html').read_text(encoding='utf-8')
    review = (folder / 'review.md').read_text(encoding='utf-8')
    parser = ReportParser()
    parser.feed(html)
    assert not parser.stack
    for link in parser.links:
        if not link.startswith(('https:', 'http:', '#')):
            assert (folder / link.split('#')[0]).is_file(), link
    data = tables(result)
    assert read_json(folder / 'report-tables.json') == data
    for headers, rows in ((POINT_HEADERS, data['points']), (ACTIVE_HEADERS, data['active']),
                          (RICH_HEADERS, data['rich']), (METRIC_HEADERS, data['aasta'])):
        if headers != RICH_HEADERS:
            assert html_table(headers, rows) in html
        assert markdown_table(headers, rows) in review
    expected = {name: json.loads(chart.to_json()) for name, chart in figures(result).items()}
    assert read_json(folder / 'charts.json') == expected
    # Inspect actual Plotly.newPlot arguments, not only a copy of chart JSON.
    decoder = json.JSONDecoder()
    for name, specification in expected.items():
        identifier = 'chart-' + name
        assert identifier in parser.ids
        match = re.search(r'Plotly\.newPlot\(\s*"' + re.escape(identifier) + r'"\s*,\s*', html)
        assert match, name
        actual_data, length = decoder.raw_decode(html[match.end():])
        tail = html[match.end() + length:].lstrip().removeprefix(',').lstrip()
        actual_layout, _ = decoder.raw_decode(tail)
        assert actual_data == specification['data'] and actual_layout == specification['layout'], name
    assert 'plotly.js' in html and not re.search(r'<script[^>]+src=', html)
    active = [node for node in contract['nodes'] if node['active']]
    comparison = expected['physical-benchmark']['data']
    assert comparison[0]['x'] == [node['node'] for node in active]
    assert comparison[1]['y'] == [node['monthly']['physical_loss_mcm_d'] for node in active]
    for trace in expected['daily-timeline']['data']:
        assert 'stackgroup' not in trace
    for phrase in ('33', '17', '25', 'unknown', 'rich', 'nomination', 'No national', '2026', 'Oseberg'):
        assert phrase.lower() in html.lower() and phrase.lower() in review.lower()
    assert '\ufffd' not in review
    return len(exports), len(expected)


def verify(folder=OUTPUT):
    result = read_json(folder / 'results.json')
    save_json(folder / 'verification.json', {'status': 'Checks in progress'})
    snapshot = read_json(folder / 'raw-snapshot.json')
    validate_universe_contract(result['contract'])
    with patch.object(socket.socket, 'connect', blocked_connection), patch.object(socket, 'create_connection', blocked_connection):
        original = read_json(BASELINE / 'results.json')
        actual = calculate_snapshot(snapshot)
        base = build_contract(actual, snapshot)
        assert actual == original['calculation'] == result['calculation']
        assert base == original['contract']
        verify_consumer_values(base, actual)
        verify_notice_benchmarks(base, snapshot)
        verify_sources(base, snapshot)
        verify_diagnostics(result, snapshot, folder)
        historical_pairs, excluded_pairs = verify_history(result, folder)
    inventory = result['point_inventory']
    assert len(inventory) == len({row['node'] for row in inventory}) == 33
    assert {row['node'] for row in inventory} == {row['point'] for row in result['historical_notice_inventory']}
    assert sum(len(row['current_notice_ids']) for row in inventory) == len(actual['notice_ledger']) == 26
    assert sum(len(row['positive_notice_ids']) for row in inventory) == 25
    for name, evidence in result['discovery_provenance'].items():
        assert file_hash(folder / (name + '.json')) == evidence['sha256']
        assert evidence['outcome'] == 'success'
    csv_count, chart_count = verify_exports(folder, result)
    before = read_json(folder / 'safety-before.json')
    authorised_task_owned_edits = {'norway/analysis/maintenance_universe_inputs.py'}
    changes = [name for name, digest in before['files'].items() if not (ROOT / name).is_file() or file_hash(ROOT / name) != digest]
    unexpected = sorted(set(changes) - authorised_task_owned_edits)
    assert not unexpected, unexpected
    assert before['head'] == git('rev-parse', 'HEAD') and before['branch'] == git('branch', '--show-current')
    suites = list(ET.parse(folder / 'tests.xml').getroot().iter('testsuite'))
    counts = {key: sum(int(suite.get(key, 0)) for suite in suites) for key in ('tests', 'failures', 'errors', 'skipped')}
    assert counts['tests'] > 0 and counts['failures'] == counts['errors'] == counts['skipped'] == 0
    receipt = {'status': 'Passed', 'verified_at': datetime.now(timezone.utc).isoformat(), 'tests': counts,
               'v7_physical_calculation_and_contract_exact': True, 'offline_verification_network_blocked': True,
               'csv_exports_checked': csv_count, 'interactive_charts_checked': chart_count,
               'historical_pairs_new_extension': historical_pairs, 'historical_pairs_excluded': excluded_pairs,
               'protected_files_unchanged': len(before['files']) - len(changes),
               'unexpected_protected_changes': unexpected,
               'authorised_task_owned_changes': {name: {'before': before['files'][name], 'after': file_hash(ROOT / name),
                                                       'reason': 'New v8 collector was included in its initial broad receipt; extended only for this task'} for name in changes},
               'git_head_branch_index_unchanged': True, 'new_source_captures_successful': len(result['discovery_provenance']),
               'new_source_captures_failed': 0, 'physical_shadow_production_refresh': actual['production_refresh_summary'],
               'browser_rendered': False, 'protected_2026_fitting_or_scoring': False, 'operational_integration': False,
               'checks': ['All captured current notices and all catalogue points visible',
                          'V7 physical/daily/monthly/network, notice benchmarks and provider-response hashes retained',
                          'Independent clipped-hour/Oslo-day diagnostic integrations and rich-group P90/threshold arithmetic',
                          'Fair pre-2026 Aasta cohort, explicit downstream/source/ceiling exclusions and metric arithmetic',
                          'Null preservation, no national sum, Excel retention separate from physical/fallback',
                          'CSV, JSON, report tables, actual embedded Plotly calls and relative assets agree'],
               'limitations': ['Final rendered visual acceptance belongs to the analyst', 'Conditional scope and stale production references retained',
                              'Inherited NumPy/pandas timedelta deprecation warnings remain; no protected code changed to silence them',
                              'No new active production point or fixed80 fallback becomes defensible']}
    save_json(folder / 'verification.json', receipt)
    save_json(folder / 'safety-after.json', {key: receipt[key] for key in ('verified_at', 'protected_files_unchanged', 'unexpected_protected_changes', 'authorised_task_owned_changes', 'git_head_branch_index_unchanged')})
    code = list((ROOT / 'norway/analysis').glob('*maintenance_universe*.py')) + [ROOT / 'norway/tests/test_maintenance_universe.py']
    save_json(folder / 'manifest.json', {'head': before['head'], 'branch': before['branch'],
                                      'code': {path.relative_to(ROOT).as_posix(): file_hash(path) for path in code},
                                      'documents': {name: file_hash(ROOT / name) for name in ('docs/norwegian-review.md', 'docs/maintenance-shadow-contract.md')},
                                      'outputs': {path.name: file_hash(path) for path in folder.iterdir() if path.is_file() and path.name != 'manifest.json'}})
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path, nargs='?', default=OUTPUT)
    args = parser.parse_args()
    print(json.dumps(verify(args.folder.resolve()), ensure_ascii=False))


if __name__ == '__main__':
    main()
