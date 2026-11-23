"""Bounded read-only source discovery for the v8 maintenance-coverage study.

Reuses the established connection and capture adapter; never writes live caches.
Discovery of historical notice identities retrieves metadata, not 2026 outcomes.
"""
from datetime import datetime, timezone
from pathlib import Path
import argparse

from norway.analysis.maintenance_shadow_inputs import ROOT, read_json, save_json, error_evidence
from norway.analysis.maintenance_throughput_inputs import fetch_records
from norway.analysis.maintenance_tiers_research import protected_state


OUTPUT = ROOT / 'outputs/norway_review/maintenance-universe_20261117-v8'
BASELINE = ROOT / 'outputs/norway_review/maintenance-tiers_20261117-v7'


def initialise(folder=OUTPUT):
    if folder.exists():
        raise FileExistsError('Preserve existing research runs')
    before = protected_state()
    folder.mkdir()
    save_json(folder / 'safety-before.json', before)
    save_json(folder / 'raw-snapshot.json', read_json(BASELINE / 'raw-snapshot.json'))


def collect(folder=OUTPUT):
    from norway import sources
    connection = sources.connection()
    queries = {
        'historical-point-catalogue': (r'sid:gassco\past_events meta.dates_max>=2023-01-01 meta.dates_min<=2025-12-31', 12000),
        'current-year-point-catalogue': (r'sid:gassco\past_events meta.dates_max>=2026-01-01 meta.dates_min<=2026-11-30', 6000),
        'gassco-flow-catalogue': (r'sid:gassco NOT sid:gassco\past_events', 1500),
    }
    for name, (query, limit) in queries.items():
        path = folder / (name + '.json')
        if path.exists():
            continue
        try:
            capture = fetch_records(connection, query, start='2023-01-01', end='2025-12-31T23:59:59', series_limit=limit, points=0)
            save_json(path, {**capture, 'purpose': 'Identity/scope discovery only; no target-outcome points', 'outcome': 'success'})
            print(name, len(capture['records']), flush=True)
        except Exception as error:
            save_json(path, {'query': query, 'retrieved_at': datetime.now(timezone.utc).isoformat(),
                             'outcome': 'failure', 'error': error_evidence(error), 'records': []})
            print(name, type(error).__name__, flush=True)


def collect_targeted(folder=OUTPUT):
    """One additional field history and exit-route diagnostic, not a new feed.

    Identities are copied from the captured catalogues. The 2026 exit observations
    are descriptive only; Aasta Hansteen evaluation ends before the holdout.
    """
    from norway import sources
    connection = sources.connection()
    catalogue = read_json(folder / 'historical-point-catalogue.json')
    flows = read_json(folder / 'gassco-flow-catalogue.json')
    targets = {
        'aasta-capacity-pre2026': (
            [row['sid'] for row in catalogue['records']
             if row['fields']['source_obj']['affected_asset_or_unit'] == 'Aasta Hansteen'],
            '2023-01-01', '2025-12-31T23:59:59', ''),
        'st-fergus-route-observations': (
            [row['sid'] for row in flows['records'] if row['sid'].split('\\')[-1] in ('StFergus', 'St_Fergus')],
            '2025-10-31T23:00', '2026-11-01T00:00', '@localize:Europe/Oslo@A:d'),
    }
    for name, (identifiers, start, end, operators) in targets.items():
        path = folder / (name + '.json')
        if path.exists():
            continue
        # The bounded identity list has already been discovered; no SID is built.
        query = 'sid=(' + ','.join('"' + sid + '"' for sid in identifiers) + ') ' + operators
        try:
            capture = fetch_records(connection, query, start=start, end=end,
                                    series_limit=len(identifiers) + 1)
            save_json(path, {**capture, 'outcome': 'success', 'requested_ids': identifiers,
                             'window_start': start, 'window_end': end,
                             'purpose': 'Revised pre-2026 evaluation' if name.startswith('aasta') else
                             'Descriptive prior-year route nominations; not metered production or holdout scoring',
                             'publication_vintage_verified': False})
            print(name, len(capture['records']), flush=True)
        except Exception as error:
            save_json(path, {'query': query, 'retrieved_at': datetime.now(timezone.utc).isoformat(),
                             'outcome': 'failure', 'error': error_evidence(error), 'records': []})
            print(name, type(error).__name__, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--initialise', action='store_true')
    parser.add_argument('--collect', action='store_true')
    parser.add_argument('--targeted', action='store_true')
    parser.add_argument('--output', type=Path, default=OUTPUT)
    args = parser.parse_args()
    folder = args.output.resolve()
    if folder.parent != ROOT / 'outputs/norway_review':
        raise ValueError('Use one flat research output directory')
    if args.initialise:
        initialise(folder)
    if args.collect:
        collect(folder)
    if args.targeted:
        collect_targeted(folder)


if __name__ == '__main__':
    main()
