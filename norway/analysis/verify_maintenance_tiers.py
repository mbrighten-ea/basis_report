"""Independent v7 export, interval-denominator and preservation checks; no browser."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import socket
import statistics
from unittest.mock import patch
import xml.etree.ElementTree as ET

import pandas as pd

from norway.analysis.maintenance_shadow import calculate_snapshot, capacity_events
from norway.analysis.maintenance_shadow_inputs import ROOT, read_json, save_json, file_hash, git
from norway.analysis.maintenance_tiers import build_contract, validate_contract
from norway.analysis.maintenance_tiers_research import csv_tables, csv_rows, blocked_connection
from norway.analysis.maintenance_tiers_report import figures, tables, NODE_HEADERS, EXAMPLE_HEADERS, EXCEL_HEADERS, ELIGIBILITY_HEADERS
from norway.analysis.maintenance_throughput_report import html_table, markdown_table
from norway.analysis.verify_maintenance_shadow import verify_accounting, close
from norway.analysis.verify_maintenance_reconciliation import ReportParser


def verify_notice_benchmarks(contract, snapshot):
    """Integrate normalised hourly records directly, without the frame merger."""
    events, ledger, _, _ = capacity_events(snapshot)
    by_notice = {(event['asset'], event['event_id']): event for event in events}
    month_start = pd.Timestamp(contract['month'] + '-01', tz='Europe/Oslo')
    month_end = month_start + pd.DateOffset(months=1)
    assert {(row['node'], row['notice_id']) for row in contract['notice_benchmarks']} == {(row['asset'], row['event_id']) for row in ledger}
    for row in contract['notice_benchmarks']:
        event = by_notice.get((row['node'], row['notice_id']))
        if event is None:
            assert row['isolated_fixed80_benchmark_mcm_d'] is None
            continue
        ceiling = max(event['technical'].values())
        weighted_parts = []
        for time, unavailable in event['unavailable'].items():
            if unavailable <= 0:
                continue
            cursor = max(time, month_start)
            stop = min(time + pd.Timedelta(hours=1), month_end)
            # Some real schedules start at :36. Clip the hour to the month and
            # split at Oslo midnight, including the part after a DST boundary.
            while cursor < stop:
                day = cursor.tz_convert('Europe/Oslo').normalize()
                next_midnight = day + pd.DateOffset(days=1)
                part_end = min(stop, next_midnight)
                weight = (part_end - cursor).total_seconds() / (next_midnight - day).total_seconds()
                weighted_parts.append(.8 * (ceiling - event['available'][time]) * weight)
                cursor = part_end
        close(row['isolated_fixed80_benchmark_mcm_d'], math.fsum(weighted_parts) / pd.Period(contract['month']).days_in_month)


def verify_consumer_values(contract, calculation):
    """Compare exported values to original v6 quantities and simple identities."""
    validate_contract(contract)
    verify_accounting(calculation)
    for node in contract['nodes']:
        original = next(row for row in calculation['nodes'] if row['asset'] == node['node'])
        for exported, source in (('physical_loss_mcm_d', 'physical_loss_mcm_d'), ('fixed80_benchmark_mcm_d', 'fixed80_loss_mcm_d'),
                                 ('delta_known_mcm_d', 'delta_known_mcm_d')):
            assert node['monthly'][exported] == original[source]
        assert node['monthly']['fallback_estimate_mcm_d'] is None  # Actual capture never invokes the reserve.
        assert not node['fallback']['available']
        days = node['daily']
        for day in days:
            original_day = next(row for row in calculation['daily_effects'] if row['asset'] == node['node'] and row['date'] == day['date'])
            assert day['physical_loss_mcm_d'] == original_day['physical_loss_mcm_d']
            assert day['fixed80_benchmark_mcm_d'] == original_day['fixed80_loss_mcm_d']
            assert day['available_capacity_mcm_d'] == original_day['available_capacity_mcm_d']
        physical = node['monthly']['physical_loss_mcm_d']
        if physical is not None:
            close(node['monthly']['estimated_loss_mcm_d'], physical)
            without = statistics.mean(row['production_without_maintenance_mcm_d'] for row in days)
            with_maintenance = statistics.mean(row['production_with_maintenance_mcm_d'] for row in days)
            close(physical, without - with_maintenance)
        else:
            assert node['monthly']['estimated_loss_mcm_d'] is None
    assert contract['coverage']['fallback_selected_nodes'] == []
    assert contract['coverage']['fallback_scope_eligible_nodes'] == ['Dvalin']
    assert len(contract['notice_benchmarks']) == len(calculation['notice_ledger'])
    assert contract['national_additive_loss_mcm_d'] is None


def verify_sources(contract, snapshot):
    rows = contract['source_status']['production']
    previous = read_json(ROOT / 'outputs/norway_review/maintenance-shadow_20261117-v6-current/raw-snapshot.json')
    previous_points = {record['sid']: record['points'] for source in previous['production'] for record in source['records']}
    assert len(rows) == len(snapshot['production']) == 21
    for row, source in zip(rows, snapshot['production']):
        assert row['retrieved_at'] == source['retrieved_at']
        assert row['analysis_as_of'] == snapshot['as_of']
        assert row['retrieval_outcome'] == source['source_attempt']['outcome'] == 'success'
        assert row['fallback'] is False
        digest = hashlib.sha256(json.dumps(source['records'], sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
        assert digest == source['source_attempt']['response']['records_sha256']
        assert source['observation_comparison']['returned_points_change'] == 'unchanged'
        assert all(record['points'] == previous_points[record['sid']] for record in source['records'])
        assert row['latest_observation_month'] == '2026-08'
        assert row['missing_completed_months'] == ['2026-09', '2026-10']
    summary = contract['source_status']['production_summary']
    assert summary['successful_retrievals'] == summary['successful_identical_returned_points'] == 21
    assert summary['failed_with_fallback'] == 0
    assert 'no new source retrieval' in contract['execution']


def verify_report(folder, result):
    html = (folder / 'report.html').read_text(encoding='utf-8')
    review = (folder / 'review.md').read_text(encoding='utf-8')
    parser = ReportParser()
    parser.feed(html)
    assert not parser.stack
    assert len(parser.ids) == len(set(parser.ids))
    for link in parser.links:
        assert not link.startswith(('https:', 'http:')), 'Report must work offline'
        assert (folder / link).is_file(), link
    data = tables(result)
    assert read_json(folder / 'report-tables.json') == data
    for headers, rows in ((NODE_HEADERS, data['nodes']), (EXAMPLE_HEADERS, data['examples']),
                          (EXCEL_HEADERS, data['workbook']), (ELIGIBILITY_HEADERS, data['eligibility'])):
        assert html_table(headers, rows) in html
        assert markdown_table(headers, rows) in review
    expected_charts = {name: json.loads(figure.to_json()) for name, figure in figures(result['contract']).items()}
    assert read_json(folder / 'charts.json') == expected_charts
    embedded = re.search(r'<script id="chart-specifications" type="application/json">(.*?)</script>', html, re.S)
    assert json.loads(embedded.group(1).replace('<\\/', '</')) == expected_charts
    comparison = expected_charts['physical-benchmark']['data']
    active = [row for row in result['contract']['nodes'] if row['active']]
    assert comparison[0]['x'] == [row['node'] for row in active]
    assert comparison[0]['y'] == [row['monthly']['fixed80_benchmark_mcm_d'] for row in active]
    assert comparison[1]['y'] == [row['monthly']['physical_loss_mcm_d'] for row in active]
    assert comparison[1]['marker']['pattern']['shape'] == ['/' if row['method'] == 'conditional_physical' else '' for row in active]
    for trace, node in zip(expected_charts['daily-timeline']['data'], [row for row in active if row['physical_method_available']]):
        assert trace['x'] == [row['date'] for row in node['daily']]
        assert trace['y'] == [row['physical_loss_mcm_d'] for row in node['daily']]
        assert 'stackgroup' not in trace
    assert all(name in parser.ids for name in expected_charts)
    assert 'Plotly.newPlot(id,figure.data,figure.layout' in html and 'plotly.js' in html
    for phrase in ('No additional active node', '78 days old', 'No new retrieval', 'Dornum', 'null', 'national', 'Oseberg'):
        assert phrase.lower() in html.lower() and phrase.lower() in review.lower(), phrase
    assert '\ufffd' not in html.split('</main>')[0] and '\ufffd' not in review
    return len(expected_charts)


def verify(folder):
    result = read_json(folder / 'results.json')
    contract = result['contract']
    save_json(folder / 'verification.json', {'status': 'Checks in progress'})
    with patch.object(socket.socket, 'connect', blocked_connection), patch.object(socket, 'create_connection', blocked_connection):
        for raw_name, calculated, exported, evidence in (
            ('raw-snapshot.json', result['calculation'], contract, result['baseline_reconciliation']),
            ('raw-replay-snapshot.json', None, result['preserved_replay']['contract'], result['preserved_replay']['baseline_reconciliation'])):
            snapshot = read_json(folder / raw_name)
            original_folder = ROOT / evidence['directory']
            assert file_hash(folder / raw_name) == file_hash(original_folder / 'raw-snapshot.json') == evidence['raw_snapshot_sha256']
            assert file_hash(original_folder / 'results.json') == evidence['results_sha256']
            actual = calculate_snapshot(snapshot)
            expected = read_json(original_folder / 'results.json')
            expected.pop('reproduction')
            assert actual == expected
            if calculated is not None:
                assert actual == calculated
            assert build_contract(actual, snapshot) == exported
            verify_consumer_values(exported, actual)
            verify_notice_benchmarks(exported, snapshot)
            verify_sources(exported, snapshot)
    assert read_json(folder / 'dashboard-shadow.json') == contract
    assert read_json(folder / 'replay-dashboard-shadow.json') == result['preserved_replay']['contract']
    exports = {**csv_tables(contract), 'notice-ledger': result['calculation']['notice_ledger']}
    for name, rows in exports.items():
        with (folder / (name + '.csv')).open(encoding='utf-8-sig', newline='') as stream:
            actual = list(csv.DictReader(stream))
        assert actual == csv_rows(rows), name
    chart_count = verify_report(folder, result)
    before = read_json(folder / 'safety-before.json')
    changed = [name for name, digest in before['files'].items() if not (ROOT / name).is_file() or file_hash(ROOT / name) != digest]
    assert not changed, changed
    assert before['head'] == git('rev-parse', 'HEAD')
    assert before['branch'] == git('branch', '--show-current')
    test_path = folder / 'tests.xml'
    suites = list(ET.parse(test_path).getroot().iter('testsuite'))
    counts = {key: sum(int(suite.get(key, 0)) for suite in suites) for key in ('tests', 'failures', 'errors', 'skipped')}
    assert counts['tests'] > 0 and counts['failures'] == counts['errors'] == counts['skipped'] == 0
    receipt = {'status': 'Passed', 'verified_at': datetime.now(timezone.utc).isoformat(), 'tests': counts,
               'offline_v6_replays_exact': 2, 'csvs_checked': len(exports), 'interactive_charts_checked': chart_count,
               'protected_files_unchanged': len(before['files']), 'changed_protected_files': changed,
               'head_unchanged': True, 'branch_unchanged': True, 'index_unchanged': True,
               'execution_retrievals': 0, 'captured_production_successes': 21, 'captured_production_failures': 0,
               'production_points_equal_original_v6_current': True,
               'checks': ['22-node tier contract, null propagation and reserve eligibility',
                          'Independent daily/monthly, elapsed/remaining, notice and network identities',
                          'Per-notice capacity benchmarks integrated independently from hourly records',
                          'Actual captured successful-response hashes and unchanged August observations',
                          'JSON/CSV/report tables and embedded Plotly specifications reconcile; links exist offline'],
               'historical_fitting_or_scoring': False, 'browser_rendered': False, 'operational_integration': False,
               'limitations': ['Final visual acceptance belongs to analyst', 'Production observation lag and unverified publication vintages',
                               'Conditional scope unchanged; reserve fixed80 is a research proposal, no actual fallback selected']}
    save_json(folder / 'safety-after.json', {key: receipt[key] for key in ('verified_at', 'protected_files_unchanged', 'changed_protected_files', 'head_unchanged', 'branch_unchanged', 'index_unchanged')})
    save_json(folder / 'verification.json', receipt)
    code = [ROOT / 'norway/analysis' / name for name in ('maintenance_tiers.py', 'maintenance_tiers_research.py', 'maintenance_tiers_report.py', 'verify_maintenance_tiers.py')]
    code.extend([ROOT / 'norway/tests/test_maintenance_tiers.py', ROOT / 'docs/maintenance-shadow-contract.md'])
    save_json(folder / 'manifest.json', {'head': before['head'], 'branch': before['branch'],
              'code': {path.relative_to(ROOT).as_posix(): file_hash(path) for path in code},
              'checkpoint_sha256': file_hash(ROOT / 'docs/norwegian-review.md'),
              'outputs': {path.name: file_hash(path) for path in folder.iterdir() if path.is_file() and path.name != 'manifest.json'}})
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.folder.resolve()), ensure_ascii=False))


if __name__ == '__main__':
    main()
