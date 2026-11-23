"""Offline v7 tier export; never retrieves sources or changes v6 calculations.

Run from the repository root with ``python -m
norway.analysis.maintenance_tiers_research --output outputs/norway_review/<new-run>``.
"""
import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
from unittest.mock import patch

from norway.analysis.maintenance_shadow import calculate_snapshot
from norway.analysis.maintenance_shadow_inputs import ROOT, read_json, save_json, file_hash, protection_receipt
from norway.analysis.maintenance_tiers import build_contract, validate_contract


LATEST = ROOT / 'outputs/norway_review/maintenance-shadow_20261117-v6-refresh-fresh'
REPLAY = ROOT / 'outputs/norway_review/maintenance-shadow_20261117-v6-refresh-offline'


def csv_tables(contract):
    """Flat exports retain nested evidence as JSON cells, null as an empty cell."""
    return {
        'node-eligibility': [{key: value for key, value in row.items() if key != 'daily'} for row in contract['nodes']],
        'daily-effects': [{'node': node['node'], 'method': node['method'], 'unit': contract['unit'], **row}
                          for node in contract['nodes'] for row in node['daily']],
        'monthly-effects': [{'node': node['node'], 'method': node['method'], 'unit': contract['unit'], **node['monthly']}
                            for node in contract['nodes']],
        'notice-benchmarks': contract['notice_benchmarks'],
        'route-exit-items': contract['route_exit_items'],
        'source-status': contract['source_status']['production'],
        'network-daily': contract['network']['daily'],
    }


def csv_rows(rows):
    keys = list(dict.fromkeys(key for row in rows for key in row))
    values = [{key: row.get(key) for key in keys} for row in rows]
    return [{key: json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else
             '' if value is None else str(value) for key, value in row.items()} for row in values]


def write_csv(path, rows):
    keys = list(dict.fromkeys(key for row in rows for key in row))
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=keys)
        writer.writeheader()
        writer.writerows(csv_rows(rows))


def protected_state():
    receipt = protection_receipt()
    # The v6 receipt predates its last source correction. Protect every preserved
    # maintenance run and the existing implementation/tests as they stand now.
    paths = set()
    paths.update(path for path in (ROOT / '.git/index', ROOT / '.git/HEAD', ROOT / '.git/packed-refs') if path.is_file())
    for directory in (ROOT / 'outputs/norway_review').glob('maintenance-*'):
        if directory.is_dir():
            paths.update(path for path in directory.iterdir() if path.is_file())
    for directory in ('norway/analysis', 'norway/tests'):
        paths.update(path for path in (ROOT / directory).glob('*maintenance*.py') if 'tiers' not in path.name)
    receipt['files'].update({path.relative_to(ROOT).as_posix(): file_hash(path) for path in sorted(paths)})
    return receipt


def replay(folder):
    snapshot = read_json(folder / 'raw-snapshot.json')
    result = calculate_snapshot(snapshot)
    expected = read_json(folder / 'results.json')
    expected.pop('reproduction')
    if result != expected:
        raise ValueError(f'{folder.name}: existing v6 result does not reproduce exactly')
    return snapshot, result, {
        'directory': folder.relative_to(ROOT).as_posix(),
        'raw_snapshot_sha256': file_hash(folder / 'raw-snapshot.json'),
        'results_sha256': file_hash(folder / 'results.json'),
        'v6_equal_excluding_execution_metadata': True,
        'execution': 'offline; no retrieval attempted',
    }


def blocked_connection(*args, **kwargs):
    raise RuntimeError('Tier export is offline: network retrieval is forbidden')


def run(folder, source=LATEST, preserved_replay=REPLAY):
    if folder.parent != ROOT / 'outputs/norway_review' or not folder.name.startswith('maintenance-tiers_'):
        raise ValueError('Use a new flat maintenance-tiers_* output under outputs/norway_review')
    if folder.exists():
        raise FileExistsError('Preserve existing research outputs; select a new directory')
    before = protected_state()
    with patch.object(socket.socket, 'connect', blocked_connection), patch.object(socket, 'create_connection', blocked_connection):
        snapshot, calculation, evidence = replay(source)
        old_snapshot, old_calculation, old_evidence = replay(preserved_replay)
        contract = validate_contract(build_contract(calculation, snapshot))
        old_contract = validate_contract(build_contract(old_calculation, old_snapshot))
    folder.mkdir()
    save_json(folder / 'safety-before.json', before)
    save_json(folder / 'raw-snapshot.json', snapshot)
    save_json(folder / 'raw-replay-snapshot.json', old_snapshot)
    result = {'version': 'maintenance-tiers-v7', 'created_at': datetime.now(timezone.utc).isoformat(),
              'calculation': calculation, 'contract': contract, 'baseline_reconciliation': evidence,
              'preserved_replay': {'contract': old_contract, 'baseline_reconciliation': old_evidence},
              'research_decision': {'newly_covered_active_nodes': [], 'reserve_fallback_scope_nodes': ['Dvalin'],
                                    'operational_approval': False,
                                    'reason': 'No active unknown node has a reconciled direct production-stream basis for fixed80'}}
    save_json(folder / 'results.json', result)
    save_json(folder / 'dashboard-shadow.json', contract)
    save_json(folder / 'replay-dashboard-shadow.json', old_contract)
    for name, rows in csv_tables(contract).items():
        write_csv(folder / (name + '.csv'), rows)
    write_csv(folder / 'notice-ledger.csv', calculation['notice_ledger'])
    from norway.analysis.maintenance_tiers_report import render
    render(folder)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-run', type=Path, default=LATEST)
    parser.add_argument('--preserved-replay', type=Path, default=REPLAY)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = run(args.output.resolve(), args.source_run.resolve(), args.preserved_replay.resolve())
    print(json.dumps({'output': str(args.output.resolve()), 'execution': 'offline',
                      'coverage': result['contract']['coverage'], 'new_retrievals': 0}, ensure_ascii=False))


if __name__ == '__main__':
    main()
