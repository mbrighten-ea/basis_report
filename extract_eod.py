"""Small, read-only TTF EOD evidence pack; see EOD_SOURCES.md for source limits."""
import argparse
from datetime import date, datetime, time, timezone
import json
import math
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
import pandas as pd
import shooju

ROOT = Path(__file__).resolve().parent
LONDON = ZoneInfo('Europe/London')
EUR = 'teams\\natural_gas\\EUR\\'
DASH = 'teams\\natural_gas\\EU_dashboard\\'
QA = 'teams\\ea_qa\\paper_balance\\ttf\\'
PRICE_PREFIX = r'ice\eodfut\159\Futures\TFM'
# Exact catalogue/workbook mappings. No metadata-free aliases or fallback providers.
DAILY = {
    'inventory': (EUR + 'EA_Europe_storage_underground_stock_level_mcm', 'mcm'),
    'fill': (EUR + 'EA_Europe_storage_underground_percentage_full', 'pct'),
    'withdrawal': (DASH + 'eu_storage_withdrawals_actual', 'mcm'),
    'lng': (DASH + 'LNG_sendout_actual', 'mcm'),
    'norway': (DASH + 'norwegian_imports_actual', 'mcm'),
    'hdd': (DASH + 'NWE_HDD', 'C'),
    'cta': (QA + r'speculative_length\cta', 'number_of'),
    'discretionary': (QA + r'speculative_length\discretionary', 'number_of'),
    'crowdedness': (QA + r'crowdedness\crowdedness', 'pct'),
    'cta_max': (QA + r'maximum_cta_position\0', 'number_of'),
    'hdd_de': (r'teams\weather\ea_model\europe\DE_HDD_forecast', 'C'),
}
# Catalogue-confirmed national daily feeds; an explicit NWE5 sum, not Europe.
DAILY.update({'lng_' + country: (DASH + country + '_lng_sendout_actual', 'mcm')
              for country in ('uk', 'nl', 'be', 'fr', 'de')})
BALANCE = {key: (EUR + 'EU_balance\\' + suffix, 'bcm') for key, suffix in [
    ('supply', 'europe_total_supply'), ('demand', 'europe_total_demand'),
    ('lng', 'europe_lng_imports'), ('storage_call', 'europe_total_call_on_storage'),
    ('carryout', 'europe_total_storage_level'),
]}
BALANCE['ttf'] = (r'teams\natural_gas\price\TTF', 'eur_MWh')


def number(value):
    return round(float(value), 4) if pd.notna(value) and math.isfinite(float(value)) else None


def local_path(value):
    path = Path(value).resolve()
    if not path.is_relative_to(ROOT):
        raise ValueError('Output and replay paths must remain inside report_data')
    return path


def fetch(conn, sid, cutoff, start, end):
    result = conn.get_series(f'sid="{sid}"@asof:{cutoff}', fields=['*', 'meta.updated_at'],
                             df=str(start), dt=str(end), max_points=-1, serializer=shooju.pd_series)
    points = result.get('points', pd.Series(dtype=float))
    points = points.sort_index()
    if points.index.has_duplicates or (not points.empty and
            (points.index.tz is not None or not (points.index == points.index.normalize()).all())):
        raise ValueError('Expected unique, date-labelled observations')
    return {'sid': sid, 'fields': result.get('fields', {}),
            'points': {d.isoformat(): float(v) if pd.notna(v) and math.isfinite(float(v)) else None
                       for d, v in points.items()}}


def values(record):
    return pd.Series(record['points'], dtype=float).rename(index=pd.Timestamp).sort_index()


def complete_mean(series, dates):
    window = series.reindex(dates)
    return window.mean() if window.notna().all() else float('nan')


def balance_version(records, months):
    """Validate an available model run, not its editorial approval or publication date."""
    jobs = set()
    for key in BALANCE:
        if key == 'ttf':  # Price forecasts have a separate publishing job.
            continue
        record = records.get('balance_' + key, {})
        f = record.get('fields', {})
        job = f.get('api_obj', {})
        if (record.get('sid', '').lower() != BALANCE[key][0].lower()
                or f.get('unit') != 'bcm' or f.get('frequency') != 'monthly'
                or f.get('lifecycle_stage') != 'forecast'
                or not job.get('snap_uuid') or not job.get('snap_job_uuid')
                or not values(record).reindex(months).notna().all()):
            return None
        jobs.add((job.get('snap_shooju_job_id'), job['snap_job_uuid']))
    if len(jobs) != 1:
        return None
    job_id, job_uuid = jobs.pop()
    return {'job_id': job_id, 'job_uuid': job_uuid, 'approval': 'unverified', 'publication_at': None,
            'scope': 'physical balance; TTF price forecast is a separate source vintage'}


def contracts(trade):
    """Bounded strip: M1/M2, next full quarter, next two full gas seasons."""
    first = pd.Timestamp(trade).to_period('M').start_time + pd.offsets.MonthBegin()
    quarter = pd.Timestamp(trade).to_period('Q').end_time.normalize() + pd.DateOffset(days=1)
    seasons = sorted(pd.Timestamp(year=y, month=m, day=1)
                     for y in range(trade.year, trade.year + 3) for m in (4, 10)
                     if pd.Timestamp(year=y, month=m, day=1) > pd.Timestamp(trade))[:2]
    groups = {'nearby': pd.date_range(first, periods=3, freq='MS'),
              f'Q{quarter.quarter}_{quarter.year}': pd.date_range(quarter, periods=3, freq='MS')}
    groups.update({('summer_' + str(s.year) if s.month == 4 else f'winter_{s.year}-{s.year + 1}'):
                   pd.date_range(s, periods=6, freq='MS') for s in seasons})
    return groups


def collect(conn, report, trade, cutoff):
    groups = contracts(trade)
    months = sorted(set(d for group in groups.values() for d in group))
    raw = {'report_date': str(report), 'trade_date': str(trade), 'asof_utc': cutoff,
           'extracted_at': datetime.now(LONDON).isoformat(), 'records': {}, 'errors': {},
           'price_provider': 'ICE TFM settlement'}
    # Avoid key collisions between daily LNG and monthly balance LNG.
    specs = {**DAILY, **{'balance_' + k: v for k, v in BALANCE.items()}}
    for month in months:
        # Catalogue-verified family and template; metadata validates each returned contract.
        sid = PRICE_PREFIX + f'\\{month.year}\\{month.month}\\settle_price'
        specs['p_' + month.strftime('%Y-%m')] = (sid, 'eur_MWh')
    for key, (sid, unit) in specs.items():
        try:
            monthly = key.startswith('balance_')
            end = max(months) + pd.offsets.MonthEnd() if monthly else pd.Timestamp(report)
            if key in ('hdd', 'hdd_de'):
                end = pd.Timestamp(report) + pd.DateOffset(days=14)
            record = fetch(conn, sid, cutoff, (pd.Timestamp(trade) - pd.DateOffset(days=40)).date(), end.date())
            fields = record['fields']
            if key.startswith('p_'):
                contract = fields.get('contract_obj', {})
                if (fields.get('source') != 'ICE' or fields.get('code_id') != 'TFM'
                        or fields.get('economic_property_subtype') != 'settlement'
                        or contract.get('id') != r'TFM\Price'
                        or fields.get('unit') not in ('eur_MWh', 'usd_MWh')
                        or str(contract.get('contract_date', ''))[:7] != key[2:]):
                    raise ValueError('Settlement contract/provider/unit mismatch')
                # TFM is EUR/MWh per ICE specification 27996665. Shooju's USD
                # label is a verified metadata error; retain it in the raw fields.
                record['verified_unit'] = 'eur_MWh'
            elif fields.get('unit') != unit or fields.get('frequency') != ('monthly' if monthly else 'daily'):
                raise ValueError('Unit/frequency mismatch')
            raw['records'][key] = record
        except Exception as exc:
            raw['records'][key] = {'sid': sid, 'fields': {'unit': unit}, 'points': {}}
            raw['errors'][key] = type(exc).__name__
    return raw


def summarize(raw):
    report, trade = pd.Timestamp(raw['report_date']), pd.Timestamp(raw['trade_date'])
    specs = {**DAILY, **{'balance_' + k: v for k, v in BALANCE.items()}}
    records = {k: {'sid': sid, 'fields': {'unit': unit}, 'points': {}} for k, (sid, unit) in specs.items()}
    records.update(raw['records'])  # Old snapshots replay with new optional sources explicitly missing.
    months = pd.date_range(report.to_period('M').start_time, periods=6, freq='MS')
    selected_vintage = balance_version(records, months)
    previous = raw.get('previous_balance', {})
    prior_version = balance_version(previous.get('records', {}), months)
    revision_records = None
    selection = 'latest_valid_at_cutoff' if selected_vintage else 'no_valid_complete_run'
    if prior_version:
        if selected_vintage and selected_vintage['job_uuid'] != prior_version['job_uuid']:
            revision_records = previous['records']
        else:
            # No new valid run: retain the supplied earlier forecast, even if
            # actual-dependent calculations within the same archive run changed.
            records.update({k: v for k, v in previous['records'].items()
                            if k.startswith('balance_') and k != 'balance_ttf'})
            selection = 'unchanged_from_previous' if selected_vintage else 'retained_previous_valid_run'
            selected_vintage = prior_version
    quality = {'missing': [], 'stale': [], 'unverified': [], 'provisional': [], 'not_yet_due': []}
    sources = {}
    data = {}
    for key, record in records.items():
        f = record['fields']
        data[key] = values(record)
        sources[key] = {'sid': record['sid'], 'unit': record.get('verified_unit', f.get('unit', 'eur_MWh')),
                        'state': f.get('lifecycle_stage', 'unknown'), 'frequency': f.get('frequency', 'unknown')}
        if record.get('verified_unit') and f.get('unit') != record['verified_unit']:
            sources[key]['reported_unit'] = f.get('unit')
            sources[key]['unit_basis'] = 'ICE TFM specification 27996665: EUR/MWh'
        if f.get('forecast_start_date'):
            sources[key]['forecast_start'] = f['forecast_start_date'][:10]
        snap = f.get('api_obj', {}).get('snap_uuid')
        if snap:
            sources[key]['archive_snapshot'] = snap
        if sources[key]['state'] in ('estimate', 'provisional'):
            quality['provisional'].append(key)
    for key, error in raw['errors'].items():
        quality['missing'].append(key + ': ' + error)
    prefixes = {'e': EUR, 'd': DASH, 'q': QA, 'i': PRICE_PREFIX + '\\'}
    for source in sources.values():
        for prefix, path in prefixes.items():
            if source['sid'].lower().startswith(path.lower()):
                source['sid'] = prefix + ':' + source['sid'][len(path):]
                break
    sources['sid_prefixes'] = prefixes
    lng_keys = ['lng_' + c for c in ('uk', 'nl', 'be', 'fr', 'de')]
    data['lng_nwe5'] = pd.concat([data.get(k, pd.Series(dtype=float)) for k in lng_keys], axis=1).sum(
        axis=1, min_count=5)
    sources['lng_nwe5'] = {'components': lng_keys, 'unit': 'mcm', 'state': 'actual',
                           'geography': 'UK,NL,BE,FR,DE; strict same-day sum'}

    def daily(key, lag=2):
        series = data.get(key, pd.Series(dtype=float)).loc[:report].dropna()
        if series.empty:
            quality['missing'].append(key + ': no observations in 40-day window')
            return {'source': key, 'value': None, 'date': None, 'status': 'unavailable'}
        d, v = series.index[-1], series.iloc[-1]
        lag_days = (report - d).days
        if (report - d).days > lag:
            quality['stale'].append(key + ': observation ' + d.date().isoformat())
        # date_to_max is an access boundary, not a verified historical release schedule.
        item = {'source': key, 'value': number(v), 'date': str(d.date()), 'lag_days': lag_days,
                'status': 'stale' if lag_days > lag else 'available_in_archive'}
        if key in ('inventory', 'fill'):
            return item
        dates = pd.date_range(d - pd.DateOffset(days=6), d)
        current = complete_mean(series, dates)
        previous = complete_mean(series, pd.date_range(d - pd.DateOffset(days=13), d - pd.DateOffset(days=7)))
        if pd.isna(current) or pd.isna(previous):
            quality['missing'].append(key + ': incomplete seven-day comparison window')
        return {**item,
                'mean7': number(current), 'mean7_dates': [str(dates[0].date()), str(d.date())],
                'mean7_wow': number(current - previous)}

    # Observed settlement sessions, union across fixed delivery contracts. A gap in
    # one contract remains missing rather than shifting its comparison back a session.
    sessions = sorted(set(d for k, s in data.items() if k.startswith('p_')
                          for d in s.dropna().index if d <= trade))
    prior = [d for d in sessions if d < trade]
    bases = [prior[-1] if prior else None, prior[-5] if len(prior) >= 5 else None]
    price_data = {}
    eligible = []
    for key in sorted(k for k in data if k.startswith('p_')):
        f = records[key]['fields']
        expiration = f.get('expiration', f.get('contract_obj', {}).get('expiration_date'))
        if not expiration or pd.Timestamp(expiration).date() >= trade.date():
            eligible.append(key)
    front = eligible[0] if eligible else None
    selected = eligible[:2]
    for key in selected:
        s = data[key]
        v = s.get(trade, float('nan'))
        price_data[key[2:]] = {'source': key, 'value': number(v),
                              'changes': [number(v - s.get(d, float('nan'))) if d is not None else None for d in bases]}
        if pd.isna(v) or any(x is None for x in price_data[key[2:]]['changes']):
            quality['missing'].append(key + ': settlement/comparison gap')
    if front is None or data[front].get(trade) is None or pd.isna(data[front].get(trade)):
        quality['missing'].append('front_month: settlement absent on requested trade date')
    if any(d is None for d in bases):
        quality['missing'].append('price comparison sessions: fewer than five observed sessions')

    def strip(months):
        keys = ['p_' + m.strftime('%Y-%m') for m in months]
        out = []
        weights = [m.days_in_month for m in months]
        for d in [trade, *bases]:
            obs = [data.get(k, pd.Series(dtype=float)).get(d, float('nan')) for k in keys]
            out.append(sum(v * w for v, w in zip(obs, weights)) / sum(weights)
                       if d is not None and all(pd.notna(v) for v in obs) else float('nan'))
        return out, keys

    strips = {}
    for name, months in contracts(trade.date()).items():
        if name == 'nearby':
            continue
        obs, keys = strip(months)
        strips[name] = {'sources': keys, 'value': number(obs[0]),
                        'changes': [number(obs[0] - v) for v in obs[1:]]}
        if any(pd.isna(v) for v in obs):
            quality['missing'].append(name + ': incomplete monthly strip/comparison')
    spreads = {}
    if len(selected) == 2:
        a, b = selected
        obs = [data[a].get(d, float('nan')) - data[b].get(d, float('nan')) for d in [trade, *bases]]
        spreads['M1-M2'] = {'sources': [a, b], 'value': number(obs[0]),
                            'changes': [number(obs[0] - v) for v in obs[1:]]}

    storage = {'inventory': daily('inventory'), 'fill': daily('fill'), 'withdrawal': daily('withdrawal')}
    storage['withdrawal']['definition'] = 'Source-labelled withdrawal; sign/netting unverified; not combined with inventories'
    storage['withdrawal'].update(status='unverified_definition', usable_for_drafting=False)
    quality['unverified'].append('withdrawal sign/netting and geographic comparability with inventories')
    # Stock differences are inventory changes, not a substitute for measured injection.
    inv = storage['inventory']
    if inv['date']:
        d = pd.Timestamp(inv['date'])
        inv['change1'] = number(data['inventory'].get(d) - data['inventory'].get(d - pd.DateOffset(days=1), float('nan')))
        inv['change7'] = number(data['inventory'].get(d) - data['inventory'].get(d - pd.DateOffset(days=7), float('nan')))
        inv['change7_dates'] = [str((d - pd.DateOffset(days=7)).date()), inv['date']]
        inv['change_sign'] = 'positive inventory build; not measured injection'
    storage['model_comparison'] = {'value': None, 'status': 'blocked: geography and approved vintage unverified'}
    positioning = {}
    for key in ('cta', 'discretionary', 'crowdedness', 'cta_max'):
        s = data.get(key, pd.Series(dtype=float)).loc[:report].dropna()
        item = {'source': key, 'value': None, 'observation_date': None, 'release_date': None,
                'definition': ('EA model maximum position in lots' if key == 'cta_max' else
                    'EA estimated position in lots' if key != 'crowdedness' else
                    'EA percentile rank; source unit pct, scale unverified')}
        if not s.empty:
            item.update(value=number(s.iloc[-1]), observation_date=str(s.index[-1].date()))
            item['change_previous'] = number(s.iloc[-1] - s.iloc[-2]) if len(s) > 1 else None
            item['previous_date'] = str(s.index[-2].date()) if len(s) > 1 else None
            if (report - s.index[-1]).days > 4:
                quality['stale'].append(key)
                item['status'] = 'stale'
        else:
            quality['missing'].append(key)
        positioning[key] = item
    positioning['crowdedness'].update(status='unverified_scale', usable_for_drafting=False)
    quality['unverified'].append('crowdedness scale; raw source values are not percent-rescaled')
    cta, maximum = positioning['cta'], positioning['cta_max']
    if (cta['observation_date'] and cta['observation_date'] == maximum['observation_date']
            and maximum['value'] and records.get('cta', {}).get('fields', {}).get('api_obj', {}).get('snap_job_uuid')
            == records.get('cta_max', {}).get('fields', {}).get('api_obj', {}).get('snap_job_uuid')
            and records.get('cta', {}).get('fields', {}).get('api_obj', {}).get('snap_job_uuid')):
        d = pd.Timestamp(cta['observation_date'])
        positioning['cta_fraction_of_max'] = {'sources': ['cta', 'cta_max'], 'unit': 'fraction',
            'date': cta['observation_date'], 'value': number(data['cta'].get(d) / data['cta_max'].get(d))}

    forecasts = {'approval': 'unverified; archive snapshots are not approved model vintages',
                 'revisions': None, 'months': [], 'snapshot': {}}
    months = pd.date_range(report.to_period('M').start_time, periods=6, freq='MS')
    forecasts['months'] = list(months.strftime('%Y-%m'))
    for key in BALANCE:
        ref = 'balance_' + key
        forecasts['snapshot'][key] = {'source': ref, 'values': [number(v) for v in
            data.get(ref, pd.Series(dtype=float)).reindex(months)]}
        if any(v is None for v in forecasts['snapshot'][key]['values']):
            quality['missing'].append(ref + ': incomplete six-month snapshot')
    carryout_months = [pd.Timestamp(year=report.year + (report.month > m), month=m, day=1)
                       for m in (10, 3)]
    forecasts['carryout'] = {'source': 'balance_carryout', 'period': 'end of labelled month',
        'values': {d.strftime('%Y-%m'): number(data.get('balance_carryout', pd.Series(dtype=float)).get(d))
                   for d in carryout_months}}
    forecasts = {'status': 'unverified', 'usable_for_drafting': False, 'revisions': None,
                 'selected_vintage': selected_vintage, 'selection': selection,
                 'checked_at_cutoff': raw['asof_utc'] + 'Z', 'unverified_archive': forecasts}
    if not selected_vintage:
        # Partial or mixed model runs are evidence only, never a valid selected view.
        quality['missing'].append('complete coherent EA balance vintage at cutoff')
    if selection in ('unchanged_from_previous', 'retained_previous_valid_run'):
        forecasts['retained_from_cutoff'] = previous['asof_utc'] + 'Z'
    if revision_records:
        forecasts['unverified_archive']['revisions'] = {
            'previous_vintage': prior_version, 'current_vintage': selected_vintage,
            'values': {k: [number(v) for v in (data['balance_' + k].reindex(months)
                       - values(revision_records['balance_' + k]).reindex(months))]
                       for k in BALANCE if k != 'ttf'},
            'approval': 'unverified; diagnostic archive differences only'}
    quality['unverified'].extend(['EA model approval and publication vintage; archive values quarantined',
                                  'original source availability before EOD publication'])
    quality['missing'].extend(['approved current/previous balance vintages',
                              'verified EU+UK coverage and consistent y/y/five-year history',
                              'positioning release dates', 'HDD normal and comparable model runs'])
    hdd = data.get('hdd', pd.Series(dtype=float))
    horizon = pd.date_range(report + pd.DateOffset(days=1), periods=7)
    weather = {'source': 'hdd', 'forecast_dates': [str(horizon[0].date()), str(horizon[-1].date())],
               'mean7': number(complete_mean(hdd, horizon))}
    updated = records.get('hdd', {}).get('fields', {}).get('meta.updated_at')
    if updated and (report.date() - pd.Timestamp(updated, unit='ms').date()).days > 3:
        quality['stale'].append('hdd: source feed update older than 3 days; no revision calculated')
        weather.update(status='stale', archived_mean7=weather['mean7'], mean7=None, usable_for_drafting=False)
    else:
        weather.update(status='unverified_issue_time', usable_for_drafting=False)
    de = data.get('hdd_de', pd.Series(dtype=float))
    weather['germany'] = {'source': 'hdd_de', 'mean7': number(complete_mean(de, horizon)),
                          'status': 'unverified_issue_time', 'geography': 'DE only; not NWE',
                          'usable_for_drafting': False}
    if weather['germany']['mean7'] is None:
        weather['germany']['status'] = 'unavailable'
        quality['missing'].append('hdd_de: incomplete forecast horizon')
    for item in strips.values():
        item['delivery_months'] = [k[2:] for k in item['sources']]
    for item in spreads.values():
        item['contracts'] = [k[2:] for k in item['sources']]
        item['definition'] = 'first contract minus second; fixed deliveries across comparison sessions'
    lng = daily('lng')
    lng['nwe5'] = daily('lng_nwe5')
    return {'meta': {'schema': 3, 'report_date': raw['report_date'], 'trade_date': raw['trade_date'],
                     'asof_utc': raw['asof_utc'] + 'Z', 'extracted_at': raw['extracted_at'],
                     'publication_at': raw.get('publication_at'),
                     'publication_time_reconstruction': 'unverified; archive cutoff is not proof of original source release',
                     'suitable_for_unattended_drafting': False,
                     'archive_limit': 'retained Shooju archive; not proof of original publication; replay snapshot retained',
                     'geography': 'source-defined Europe; EU+UK membership continuity unverified',
                     'timing': 'no verified settlement publication clock; require exact trade-date observation'},
            'prices': {'provider': raw.get('price_provider', 'legacy snapshot; inspect source IDs'),
                       'policy': 'ICE fixed-contract settlements; unavailable quotes null; no commentary-price matching',
                       'eex_fallback': 'unavailable: no verified current fixed-contract mapping',
                       'unit': 'EUR/MWh', 'front_month': front[2:] if front else None,
                       'date': raw['trade_date'], 'comparison_sessions': [str(d.date()) if d is not None else None for d in bases],
                       'change_order': ['previous_session', 'five_sessions'], 'contracts': price_data,
                       'strips': strips, 'strip_method': 'delivery-day-weighted monthly settlements; not direct quoted quarter/season',
                       'spreads': spreads},
            'physical': {'storage': storage, 'lng': lng, 'norway': daily('norway'), 'weather': weather},
            'forecasts': forecasts, 'positioning': positioning, 'sources': sources, 'quality': quality}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('report_date', type=date.fromisoformat)
    parser.add_argument('--trade-date', type=date.fromisoformat, help='Exact settlement session; default report date')
    parser.add_argument('--as-of', help='Timezone-aware ISO timestamp; default London end of report date, capped at now')
    parser.add_argument('--publication-at', help='Known timezone-aware EOD publication timestamp; caps default as-of')
    parser.add_argument('--output', required=True, help='JSON path inside repository; existing files are preserved')
    parser.add_argument('--replay', help='Rebuild from saved .snapshot.json without Shooju access')
    parser.add_argument('--previous-snapshot', help='Earlier raw snapshot for vintage checks and quarantined revisions')
    args = parser.parse_args()
    try:
        output = local_path(args.output)
        snapshot = output.with_suffix('.snapshot.json')
        if output == snapshot or output.exists() or (not args.replay and snapshot.exists()):
            raise ValueError('Choose a new output path; outputs/snapshots are never overwritten')
        now = datetime.now(LONDON)
        trade = args.trade_date or args.report_date
        publication = datetime.fromisoformat(args.publication_at) if args.publication_at else None
        if publication and (publication.tzinfo is None or publication > now
                            or publication.astimezone(LONDON).date() != args.report_date):
            raise ValueError('Publication must be timezone-aware, nonfuture and on the London report date')
        cutoff = datetime.fromisoformat(args.as_of) if args.as_of else min(
            datetime.combine(args.report_date, time(23, 59, 59), LONDON), now)
        if publication:
            if not args.as_of:
                cutoff = min(cutoff, publication)
            elif cutoff.tzinfo is not None and cutoff > publication:
                raise ValueError('As-of cannot be after publication')
        if cutoff.tzinfo is None or cutoff > now or trade > args.report_date or args.report_date > now.date():
            raise ValueError('Require nonfuture dates, trade <= report, and timezone-aware as-of <= now')
        if cutoff.astimezone(LONDON).date() > args.report_date:
            raise ValueError('Historical as-of cannot be later than report date')
        if cutoff.astimezone(LONDON).date() < trade:
            raise ValueError('As-of cannot precede requested trade date')
        cutoff = cutoff.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
        if args.replay:
            raw = json.loads(local_path(args.replay).read_text(encoding='utf-8'))
            if raw['report_date'] != str(args.report_date) or raw['trade_date'] != str(trade):
                raise ValueError('Replay report/trade dates must match saved snapshot')
            if args.as_of and raw['asof_utc'] != cutoff:
                raise ValueError('Replay as-of must match saved snapshot')
            if publication and (raw.get('publication_at') != publication.astimezone(timezone.utc).isoformat()
                                or raw['asof_utc'] > cutoff):
                raise ValueError('Replay publication/cutoff must match saved snapshot')
        else:
            load_dotenv(ROOT / '.env' if (ROOT / '.env').exists() else Path.home() / '.env')
            conn = shooju.Connection(server=os.environ['SHOOJU_SERVER'], user=os.environ['SHOOJU_USER'],
                                     api_key=os.environ['SHOOJU_KEY'])
            raw = collect(conn, args.report_date, trade, cutoff)
            raw['publication_at'] = publication.astimezone(timezone.utc).isoformat() if publication else None
        if args.previous_snapshot:
            previous = json.loads(local_path(args.previous_snapshot).read_text(encoding='utf-8'))
            if previous['asof_utc'] >= raw['asof_utc']:
                raise ValueError('Previous snapshot must precede extraction cutoff')
            prior_records = dict(previous['records'])
            if previous.get('previous_balance') and summarize(previous)['forecasts']['selection'] in (
                    'unchanged_from_previous', 'retained_previous_valid_run'):
                prior_records.update({k: v for k, v in previous['previous_balance']['records'].items()
                                      if k != 'balance_ttf'})
            raw['previous_balance'] = {'asof_utc': previous['asof_utc'], 'records': {
                k: v for k, v in prior_records.items() if k.startswith('balance_')}}
        result = summarize(raw)
        output.parent.mkdir(parents=True, exist_ok=True)
        if not args.replay:
            with snapshot.open('x', encoding='utf-8') as handle:
                json.dump(raw, handle, allow_nan=False, separators=(',', ':'))
        with output.open('x', encoding='utf-8') as handle:
            json.dump(result, handle, allow_nan=False, separators=(',', ':'))
        print(str(output))
        return 0  # Missing settlements are explicit data gaps, not extraction failures.
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    raise SystemExit(main())
