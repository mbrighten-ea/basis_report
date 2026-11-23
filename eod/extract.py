"""Small, read-only TTF EOD evidence pack; see eod/README.md for source limits."""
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

from report_outputs import ROOT, output_path

LONDON = ZoneInfo('Europe/London')
AMSTERDAM = ZoneInfo('Europe/Amsterdam')
STRIP_METHOD = 'synthetic delivery-hour-weighted ICE TFM monthly settlements; 06:00 Europe/Amsterdam boundaries'
EUR = 'teams\\natural_gas\\EUR\\'
DASH = 'teams\\natural_gas\\EU_dashboard\\'
QA = 'teams\\ea_qa\\paper_balance\\ttf\\'
DEALER_PREFIX = 'teams\\ea_qa\\quant_options\\dealers\\TTF\\'
DEALER = {f'dealer_gamma_m{i}': (DEALER_PREFIX + f'dealer_gamma_exposure_m{i}', 'contracts per euro')
          for i in range(1, 5)}
DEALER.update({f'dealer_gamma_{part}': (DEALER_PREFIX + f'dealer_gamma_exposure_{part}_m1', 'contracts per euro')
               for part in ('downside', 'upside', 'imbalance')})
DEALER.update({f'dealer_flow_{direction}_{move}':
              (DEALER_PREFIX + f'dealer_hedging_flow_aggregated\\{direction}_{move}', 'lots')
              for direction in ('down', 'up') for move in (1, 2, 3, 4, '1sigma')})
PRICE_PREFIX = r'ice\eodfut\159\Futures\TFM'
MAINT_PREFIX = EUR + r'daily_NO\NO_maintenance_'
TERMINALS = {name: ('gassco\\' + name, 'mcm') for name in ('Dunkerque', 'Zeebrugge', 'Emden', 'Dornum')}
TERMINALS['nl_entry'] = (r'ENTSOG\transport_point\NL-TSO-0001\Emden (EPT1) (GTS)\entry\Physical Flow', 'kWh_d')
MAINT_ASSETS = {
    'plant': ('Kollsnes', 'Karsto', 'Nyhamna'),
    'field': ('Troll', 'Visund', 'Kvitebjorn', 'Asgard', 'Kristin', 'Norne', 'Njord', 'Draugen',
              'Heimdal', 'Skarv', 'Gullfaks', 'Heidrun', 'Ormen_Lange', 'Aasta_Hansteen', 'Dvalin',
              'Oseberg', 'Ekofisk', 'Martin_Linge', 'Gina_Krog', 'Sleipner'),
    'terminal': ('Nybro', 'Zeebrugge', 'St_Fergus', 'SEGAL', 'Emden', 'Easington', 'Dunkerque', 'Dornum')}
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
STORAGE = {country + '_' + metric: (EUR + country.upper() + '_storage_underground_' + suffix, unit)
           for country in ('de', 'nl') for metric, suffix, unit in (
               ('inventory', 'stock_level_mcm', 'mcm'), ('fill', 'percentage_full', 'pct'))}
QUANT = {'active_contract': (QA + 'active_contract', 'YYYYMM')}
QUANT.update({f'{name}_{i}': (QA + folder + '\\' + str(i), unit)
              for i in range(1, 17) for name, folder, unit in (
                  ('trigger', 'flipping_level', 'eur_MWh'), ('flow', 'flow_to_trade', 'number_of'))})
DAILY.update(STORAGE)
DAILY.update(QUANT)
SCOPES = {'inventory': 'source-defined Europe underground storage; EU+UK continuity unverified',
          'fill': 'source-defined Europe underground storage; EU+UK continuity unverified',
          'lng': 'source-defined European LNG sendout aggregate; includes UK; country coverage not independently fixed',
          'norway': 'Gassco Norwegian pipeline deliveries; continental Europe and UK may be included; destination split unverified',
          'hdd': 'source-defined NWE', 'hdd_de': 'Germany'}
SCOPES.update({'lng_' + c: country + ' LNG sendout' for c, country in (
    ('uk', 'UK'), ('be', 'Belgium'), ('nl', 'Netherlands'), ('fr', 'France'), ('de', 'Germany'))})
SCOPES.update({key: ('Germany' if key.startswith('de_') else 'Netherlands') + ' underground storage'
               for key in STORAGE})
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
        raise ValueError('Replay paths must remain inside the repository')
    return path


def fetch(conn, sid, cutoff, start, end, intraday=False):
    result = conn.get_series(f'sid="{sid}"@asof:{cutoff}', fields=['*', 'meta.updated_at'],
                             df=str(start), dt=str(end), max_points=-1, serializer=shooju.pd_series)
    points = result.get('points', pd.Series(dtype=float))
    points = points.sort_index()
    original = None
    if intraday and not points.empty:
        if points.index.has_duplicates:
            raise ValueError('Duplicate intraday timestamps')
        original = {d.isoformat(): float(v) if pd.notna(v) and math.isfinite(float(v)) else None
                    for d, v in points.items()}
        if points.index.tz is not None:
            points.index = points.index.tz_convert('UTC').tz_localize(None)
        points = points.resample('D').mean()
    if points.index.has_duplicates or (not points.empty and
            (points.index.tz is not None or not (points.index == points.index.normalize()).all())):
        raise ValueError('Expected unique, date-labelled observations')
    record = {'sid': sid, 'archive_cutoff': cutoff + 'Z', 'fields': result.get('fields', {}),
            'points': {d.isoformat(): float(v) if pd.notna(v) and math.isfinite(float(v)) else None
                       for d, v in points.items()}}
    if original is not None:
        record.update(intraday_points=original, sampling='arithmetic daily mean of available UTC intraday rate observations')
    return record


def collect_dashboard(conn, report, cutoff):
    """Read mapped dashboard feeds without importing or executing that repository."""
    result = {'rates': {}, 'storage': {}, 'maintenance': {}, 'errors': {}}
    for key, (sid, unit) in TERMINALS.items():
        try:
            r = fetch(conn, sid, cutoff, report - pd.DateOffset(days=40), report + pd.DateOffset(days=1),
                      intraday=key != 'nl_entry')
            f = r['fields']
            if f.get('unit') != unit or f.get('frequency') != ('daily' if key == 'nl_entry' else 'intraday'):
                raise ValueError('Terminal unit/frequency mismatch')
            if key != 'nl_entry' and f.get('lifecycle_stage') != 'actual':
                raise ValueError('Terminal actual-state mismatch')
            if key == 'nl_entry' and (f.get('source_obj', {}).get('indicator') != 'Physical Flow'
                                      or f['source_obj'].get('directionkey') != 'entry'):
                raise ValueError('ENTSOG entry identity mismatch')
            result['rates'][key] = r
        except Exception as exc:
            result['errors']['terminal_' + key] = type(exc).__name__
    for cc, country in (('de', 'Germany'), ('nl', 'Netherlands')):
        try:
            query = (r'sid:GIE\AGSI\Storage\ByFacility\* source_obj.country_name="' + country + '" '
                     '(source_obj.attribute="gasInStorage" OR source_obj.attribute="workingGasVolume")@asof:' + cutoff)
            rows = list(conn.scroll(query, fields=['*'], df=str((report - pd.DateOffset(days=140)).date()),
                                    dt=str(report.date()), max_points=-1, max_series=1000, serializer=shooju.pd_series))
            if len(rows) == 1000:
                raise ValueError('Storage query reached series limit')
            records = []
            for row in rows:
                f = row['fields']
                if f.get('unit') != 'TWh' or f.get('frequency') != 'daily' or f.get('source_obj', {}).get('country_name') != country:
                    raise ValueError('AGSI unit/frequency/country mismatch')
                if f['source_obj'].get('attribute') not in ('gasInStorage', 'workingGasVolume') or not f['source_obj'].get('facility_name'):
                    raise ValueError('AGSI facility/metric identity missing')
                points = row.get('points', pd.Series(dtype=float)).sort_index()
                if points.index.has_duplicates or (not points.empty and
                        (points.index.tz is not None or not (points.index == points.index.normalize()).all())):
                    raise ValueError('Invalid AGSI observation dates')
                records.append({'sid': row['series_id'], 'fields': f, 'points': {
                    d.isoformat(): float(v) if pd.notna(v) and math.isfinite(float(v)) else None for d, v in points.items()}})
            result['storage'][cc] = records
        except Exception as exc:
            result['errors']['agsi_' + cc] = type(exc).__name__
    try:
        rows = list(conn.scroll('sid:' + MAINT_PREFIX + '*@asof:' + cutoff, fields=['*'],
                               df=str((report - pd.DateOffset(days=7)).date()),
                               dt=str((report + pd.DateOffset(days=7)).date()),
                               max_points=-1, max_series=200, serializer=shooju.pd_series))
        if len(rows) == 200:
            raise ValueError('Maintenance query reached series limit')
        for row in rows:
            sid = row['series_id'].split('@asof:', 1)[0]
            if not sid.lower().startswith(MAINT_PREFIX.lower()):
                raise ValueError('Unexpected maintenance identity')
            f = row['fields']
            if f.get('unit') != 'mcm_d' or f.get('frequency') != 'daily' or f.get('lifecycle_stage') != 'forecast':
                raise ValueError('Maintenance unit/frequency/state mismatch')
            points = row.get('points', pd.Series(dtype=float))
            if points.index.has_duplicates or (not points.empty and
                    (points.index.tz is not None or not (points.index == points.index.normalize()).all())):
                raise ValueError('Invalid maintenance observation dates')
            result['maintenance'][sid.lower()] = {'sid': sid, 'fields': f, 'points': {
                d.isoformat(): float(v) if pd.notna(v) and math.isfinite(float(v)) else None for d, v in points.items()}}
    except Exception as exc:
        result['maintenance'] = {}
        result['errors']['maintenance'] = type(exc).__name__
    return result


def agsi_fill(records, report):
    """Matched active-facility ratio in native TWh; no EA-volume substitution."""
    unavailable = {'value': None, 'date': None, 'reason': 'complete matched active-facility inventory/capacity unavailable'}
    pairs = {}
    for r in records:
        f = r['fields'].get('source_obj', {})
        name = f.get('facility_name', '')
        if (any(word in name.lower() for word in ('historical', 'decommissioned', 'prior to'))
                or (f.get('country_name') == 'Germany' and name == 'UGS N\u00fcttermoor H-1')):
            continue
        metric = f.get('attribute')
        if not name or metric not in ('gasInStorage', 'workingGasVolume'):
            continue
        s = values(r).loc[:report]
        previous = pairs.setdefault(name, {}).get(metric)
        if previous is not None:
            overlap = pd.concat([previous, s], axis=1).dropna()
            if not overlap.empty and ((overlap.iloc[:, 0] - overlap.iloc[:, 1]).abs() > 1e-9).any():
                return {**unavailable, 'reason': 'conflicting duplicate facility observations'}
            s = previous.combine_first(s)
        pairs[name][metric] = s
    active = {name: pair for name, pair in pairs.items() if 'gasInStorage' in pair
              and pair['gasInStorage'].loc[report - pd.DateOffset(days=100):report].notna().any()}
    if not active or any('workingGasVolume' not in pair for pair in active.values()):
        return unavailable
    stocks = pd.concat({name: pair['gasInStorage'] for name, pair in active.items()}, axis=1)
    days = pd.date_range(report - pd.DateOffset(days=40), report)
    stocks = stocks.reindex(days)
    capacities = {}
    for name, pair in active.items():
        s = pair['workingGasVolume'].dropna()
        if s.empty:
            return unavailable
        # Carry capacity for at most 100 days; inventories are never forward-filled.
        capacities[name] = s.reindex(s.index.union(days)).sort_index().ffill(limit=100).reindex(days)
        last_dates = pd.Series(s.index, index=s.index).reindex(s.index.union(days)).sort_index().ffill().reindex(days)
        oldest = pd.Series([d - pd.DateOffset(days=100) for d in days], index=days)
        capacities[name] = capacities[name].where(last_dates >= oldest)
    caps = pd.DataFrame(capacities)
    valid = stocks.notna().all(axis=1) & caps.notna().all(axis=1) & (caps > 0).all(axis=1) & (stocks >= 0).all(axis=1)
    if not valid.any():
        return unavailable
    d = valid[valid].index[-1]
    stock, capacity = stocks.loc[d].sum(), caps.loc[d].sum()
    return {'value': number(stock / capacity * 100), 'unit': 'pct', 'date': str(d.date()),
            'inventory_twh': number(stock), 'capacity_twh': number(capacity), 'facility_count': len(active),
            'status': 'stale' if (report - d).days > 2 else 'available',
            'method': 'matched active AGSI facilities; stock/capacity * 100; capacity carried at most 100 days',
            'scope': 'AGSI reporting cohort; separate from EA inventory geography'}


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
    for legs in curve_periods(trade).values():
        groups.update(legs)
    return groups


def curve_periods(trade):
    """Next full Q1 pair, January pair, March pair and summer/winter pair."""
    trade = pd.Timestamp(trade)
    january = pd.Timestamp(year=trade.year + 1, month=1, day=1)
    march = pd.Timestamp(year=trade.year + (trade.month >= 3), month=3, day=1)
    summer = pd.Timestamp(year=trade.year + (trade.month >= 4), month=4, day=1)
    return {
        'Q1-Q2': {f'Q{q}_{january.year}': pd.date_range(january + pd.DateOffset(months=offset), periods=3, freq='MS')
                  for q, offset in ((1, 0), (2, 3))},
        'January-March': {d.strftime('%Y-%m'): pd.DatetimeIndex([d])
                          for d in (january, january + pd.DateOffset(months=2))},
        'March-April': {d.strftime('%Y-%m'): pd.DatetimeIndex([d])
                        for d in (march, march + pd.DateOffset(months=1))},
        'summer-winter': {name: pd.date_range(start, periods=6, freq='MS') for name, start in (
            (f'summer_{summer.year}', summer),
            (f'winter_{summer.year}-{summer.year + 1}', summer + pd.DateOffset(months=6)))},
    }


def delivery_hours(month):
    # Subtract in UTC: same-zone datetime subtraction would ignore DST offset changes.
    month = pd.Timestamp(month)
    end = month + pd.offsets.MonthBegin()
    start_at = datetime.combine(month.date(), time(6), AMSTERDAM).astimezone(timezone.utc)
    end_at = datetime.combine(end.date(), time(6), AMSTERDAM).astimezone(timezone.utc)
    return int((end_at - start_at).total_seconds() / 3600)


def verified_settlement(record, month):
    fields = record.get('fields', {})
    contract = fields.get('contract_obj', {})
    sid = PRICE_PREFIX + f'\\{month.year}\\{month.month}\\settle_price'
    return (record.get('sid', '').lower() == sid.lower()
            and fields.get('source') == 'ICE' and fields.get('code_id') == 'TFM'
            and fields.get('economic_property_subtype') == 'settlement'
            and contract.get('id') == r'TFM\Price'
            and fields.get('unit') in ('eur_MWh', 'usd_MWh')
            and str(contract.get('contract_date', ''))[:7] == month.strftime('%Y-%m'))


def settlement_at(record, session):
    if session is None:
        return float('nan')
    fields = record.get('fields', {})
    expiration = fields.get('expiration', fields.get('contract_obj', {}).get('expiration_date'))
    if expiration and pd.Timestamp(expiration).date() < session.date():
        return float('nan')
    value = values(record).get(session, float('nan'))
    return value if pd.notna(value) and math.isfinite(float(value)) else float('nan')


def strip_value(records, months, session):
    weights = [delivery_hours(m) for m in months]
    return sum(settlement_at(records.get('p_' + m.strftime('%Y-%m'), {'points': {}}), session) * weight
               for m, weight in zip(months, weights)) / sum(weights)


def price_observation(records, months, session, previous=False):
    keys = ['p_' + m.strftime('%Y-%m') for m in months]
    weights = [delivery_hours(m) for m in months]
    missing = [key for key in keys if pd.isna(settlement_at(records.get(key, {'points': {}}), session))]
    value = strip_value(records, months, session)
    verified = all(verified_settlement(records.get(k, {}), m) for k, m in zip(keys, months))
    if missing:
        status = 'unavailable'
    elif len(months) > 1:
        status = 'synthetic_calculated_value'
    elif verified:
        status = 'previous_session_official_settlement' if previous else 'verified_official_settlement'
    else:
        status = 'unverified_archive_observation'
    return {'value': number(value), 'status': status,
            'settlement_date': str(session.date()) if session is not None and not missing else None,
            'requested_session': str(session.date()) if session is not None else None,
            'reason': ('comparable session unavailable' if session is None else
                       'missing settlement: ' + ', '.join(missing)) if missing else None,
            'inputs_verified': verified, 'sources': keys,
            'contract_identities': [records.get(k, {}).get('sid') for k in keys],
            'delivery_months': [m.strftime('%Y-%m') for m in months], 'delivery_hours': weights,
            'method': STRIP_METHOD if len(months) > 1 else 'direct fixed-month ICE settlement'}


def price_leg(records, name, months, trade, bases):
    observations = [price_observation(records, months, d, previous=i > 0)
                    for i, d in enumerate([trade, *bases])]
    current, previous = observations[:2]
    # Differences use raw prices, not independently rounded leg values.
    changes = [number(strip_value(records, months, trade) - strip_value(records, months, d))
               if current['value'] is not None and observation['value'] is not None else None
               for d, observation in zip(bases, observations[1:])]
    return {'period': name, 'sources': current['sources'], 'delivery_months': current['delivery_months'],
            'value': current['value'], 'previous_value': previous['value'], 'change': changes[0],
            'changes': changes, 'current': current, 'previous': previous, 'method': current['method']}


def desk_price_context(raw, front, previous_session):
    """Compact verified settlement context; unavailable feeds never become estimates."""
    record = raw['records'].get(front, {'points': {}}) if front else {'points': {}}
    month = pd.Timestamp(front[2:] + '-01') if front else None
    cutoff = pd.Timestamp(raw['asof_utc'] + 'Z').tz_convert(LONDON).date()

    def settlement(session, previous=False):
        item = {'value': None, 'settlement_date': None, 'observed_at': None,
                'status': 'unavailable', 'source': record.get('sid'),
                'reason': 'comparable official settlement unavailable at extraction'}
        if month is None or session is None:
            return item
        session = pd.Timestamp(session)
        # A date-labelled settlement is not a timestamped trade. Neither the
        # retrieval clock nor midnight on its label establishes an observation time.
        if (session.tzinfo is not None or session != session.normalize()
                or session.date() > cutoff or session.date() > date.fromisoformat(raw['report_date'])
                or (previous and session >= pd.Timestamp(raw['trade_date']))):
            item['reason'] = 'settlement session is not aligned with report and archive cutoff'
            return item
        if not verified_settlement(record, month):
            item['reason'] = 'fixed-contract ICE settlement identity unverified'
            return item
        observation = price_observation(raw['records'], [month], session, previous=previous)
        if observation['value'] is not None:
            item.update(value=observation['value'], settlement_date=observation['settlement_date'],
                        status=observation['status'], reason=None)
        return item

    return {'contract': front[2:] if front else None, 'unit': 'EUR/MWh',
            'requested_session': raw['trade_date'],
            'official_settlement': settlement(raw['trade_date']),
            'previous_official_settlement': settlement(previous_session, previous=True),
            'unavailable': {
                'current_indicative_observation': 'no verified timestamped current-day price feed',
                'intraday_range': 'no verified current-session high/low feed',
                'session_sequence': 'no verified timestamped intraday observations; no movement or cause inferred',
                'historical_milestone': 'no verified rolling front-month history with consistent rolls and coverage'}}


def dealer_contracts(day, records):
    """Expected rolling labels, respecting a verified front contract's expiry."""
    front = day.to_period('M').start_time + pd.offsets.MonthBegin()
    record = records.get('p_' + front.strftime('%Y-%m'), {})
    fields = record.get('fields', {})
    expiration = fields.get('expiration', fields.get('contract_obj', {}).get('expiration_date'))
    if verified_settlement(record, front) and expiration and pd.Timestamp(expiration).date() < day.date():
        front += pd.offsets.MonthBegin()
    return list(pd.date_range(front, periods=4, freq='MS').strftime('%Y-%m'))


def dealer_gamma(raw, positioning, sources, quality):
    """Bounded, separately dated model observations; no realised-flow inference."""
    records = raw['records']
    cutoff = pd.Timestamp(raw['asof_utc'] + 'Z').tz_localize(None)
    limit = min(pd.Timestamp(raw['report_date']), cutoff.normalize())
    items, unrounded = {}, {}
    for key, (sid, unit) in DEALER.items():
        record = records.get(key, {'points': {}, 'fields': {}})
        fields = record['fields']
        flow = key.startswith('dealer_flow_')
        source = {'sid': sid, 'description': fields.get('description'), 'unit': fields.get('unit'),
                  'current_tenor': fields.get('current_tenor'), 'underlying_contracts': [],
                  'state': 'model_estimate', 'frequency': fields.get('frequency'),
                  'archive_cutoff': record.get('archive_cutoff'), 'snapshot_cutoff': raw['asof_utc'] + 'Z',
                  'model_vintage': {k: fields.get('api_obj', {}).get(k)
                                    for k in ('snap_uuid', 'snap_job_uuid', 'snap_shooju_job_id')}}
        sources[key] = source
        item = {'source': key, 'value': None, 'unit': unit, 'classification': 'model_estimate',
                'status': 'unavailable', 'observation_date': None, 'release_date': None,
                'previous_value': None, 'previous_observation_date': None,
                'change_previous': None, 'underlying_contracts': []}
        items[key] = item
        try:
            series = values(record)
            if (series.index.has_duplicates or (not series.empty and
                    (series.index.tz is not None or not (series.index == series.index.normalize()).all()))):
                raise ValueError('invalid UTC daily observation labels')
            if any(series.index > limit):
                quality['unverified'].append(key + ': observations after report/cutoff excluded')
            series = series.loc[:limit].dropna()
            series = series[series.map(math.isfinite)]
            if series.empty:
                item['reason'] = 'no observations at or before report/cutoff'
                quality['missing'].append(key + ': ' + item['reason'])
                continue
            day = series.index[-1]
            item['observation_date'] = day.isoformat() + 'Z'
            expected = dealer_contracts(day, records)
            labels = str(fields.get('current_tenor', '')).split(',')
            tenors = [datetime.strptime(label.strip(), '%b-%y').strftime('%Y-%m') for label in labels]
            rank = int(key[-1]) if key[-1].isdigit() and not flow else 1
            wanted = expected if flow else [expected[rank - 1]]
            if (record.get('sid', '').lower() != sid.lower() or fields.get('unit') != unit
                    or fields.get('frequency') != 'daily' or fields.get('asset') != 'TTF'
                    or not fields.get('description') or tenors != wanted):
                raise ValueError('SID, unit, frequency, asset or current_tenor mismatch')
            if flow:
                _, _, direction, move = key.split('_')
                offset_valid = (fields.get('offset_sigma') == 1 if move == '1sigma' else
                                fields.get('offset_price') == int(move) and fields.get('unit_price') == 'eur_MWh')
                if (fields.get('direction') != direction
                        or 'positive = dealers buy' not in fields['description'].lower()
                        or not offset_valid):
                    raise ValueError('scenario size, direction or dealer-flow sign unverified')
                item['price_move_eur_mwh'] = None if move == '1sigma' else int(move) * (-1 if direction == 'down' else 1)
                if move == '1sigma':
                    item['price_move_sigma'] = -1 if direction == 'down' else 1
            else:
                rank_label = fields.get('ea_client_additional_fields_obj', {}).get('front_month')
                if str(rank_label) != str(rank):
                    raise ValueError('front_month metadata mismatch')
            if record.get('archive_cutoff') and pd.Timestamp(record['archive_cutoff']) > cutoff.tz_localize('UTC'):
                raise ValueError('source vintage after extraction cutoff')
            source['underlying_contracts'] = tenors
            value = float(series.iloc[-1])
            unrounded[key] = value
            item.update(value=number(value), underlying_contracts=tenors,
                        status='stale' if (limit - day).days > 4 else 'available_in_archive')
            if flow:
                item['dealer_action'] = 'buy' if value > 0 else 'sell' if value < 0 else 'flat'
            else:
                item['regime'] = 'positive_gamma' if value > 0 else 'negative_gamma' if value < 0 else 'zero_gamma'
            if item['status'] == 'stale':
                quality['stale'].append(key + ': observation ' + item['observation_date'])
            previous = series.iloc[:-1]
            # A rolling series' current_tenor does not identify older contracts
            # across a roll. Never turn that boundary into a fixed-contract change.
            previous = previous[[dealer_contracts(d, records) == expected for d in previous.index]]
            if not flow:
                previous = previous.reindex([day - pd.offsets.BDay()]).dropna()
            if not previous.empty:
                item.update(previous_value=number(previous.iloc[-1]),
                            previous_observation_date=previous.index[-1].isoformat() + 'Z',
                            change_previous=number(value - previous.iloc[-1]))
            else:
                quality['missing'].append(key + ': previous comparable model observation unavailable')
            if not flow:
                item['daily_change'] = item['change_previous']
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            item.update(status='unverified_metadata', reason=str(exc))
            quality['unverified'].append(key + ': ' + str(exc))

    def aligned(keys):
        rows = [items[k] for k in keys]
        jobs = {sources[k]['model_vintage']['snap_job_uuid'] for k in keys
                if sources[k]['model_vintage']['snap_job_uuid']}
        return (all(k in unrounded for k in keys)
                and len({r['observation_date'] for r in rows}) == 1
                and len({tuple(r['underlying_contracts']) for r in rows}) == 1
                and len({sources[k]['archive_cutoff'] for k in keys}) == 1 and len(jobs) <= 1)

    exposures = {f'm{i}': items[f'dealer_gamma_m{i}'] for i in range(1, 5)}
    components = {part: items['dealer_gamma_' + part] for part in ('downside', 'upside', 'imbalance')}
    keys = ['dealer_gamma_' + part for part in ('m1', 'downside', 'upside', 'imbalance')]
    components['validation'] = {'status': 'unavailable', 'downside_plus_upside': None,
                                'downside_minus_upside': None,
                                'definition': 'total = downside + upside; imbalance = downside - upside'}
    if aligned(keys):
        total, down, up, imbalance = [unrounded[k] for k in keys]
        valid = math.isclose(down + up, total, abs_tol=1e-4) and math.isclose(down - up, imbalance, abs_tol=1e-4)
        components['validation'].update(status='validated' if valid else 'failed',
                                        downside_plus_upside=number(down + up), downside_minus_upside=number(down - up))
        if not valid:
            quality['unverified'].append('dealer_gamma: M1 component algebra does not reconcile')
    else:
        quality['unverified'].append('dealer_gamma: M1 component dates/contracts/source vintages not aligned')

    scenarios = {key.removeprefix('dealer_flow_'): item for key, item in items.items() if key.startswith('dealer_flow_')}
    marginal, asymmetry = {}, {}
    for direction in ('down', 'up'):
        for move in range(1, 5):
            key = f'dealer_flow_{direction}_{move}'
            prior = f'dealer_flow_{direction}_{move - 1}' if move > 1 else None
            keys = [prior, key] if prior else [key]
            valid = aligned(keys)
            value = number(unrounded[key] - (unrounded[prior] if prior else 0)) if valid else None
            marginal[f'{direction}_{move}'] = {'value': value, 'unit': 'lots', 'sources': keys,
                'observation_date': items[key]['observation_date'] if valid else None,
                'status': items[key]['status'] if valid else 'unavailable',
                'definition': 'cumulative scenario minus preceding EUR1 scenario; first step from zero move'}
            if not valid:
                quality['unverified'].append(key + ': marginal inputs missing or not aligned')
    for move in range(1, 5):
        keys = [f'dealer_flow_{direction}_{move}' for direction in ('down', 'up')]
        valid = aligned(keys)
        down, up = [unrounded.get(k) for k in keys]
        asymmetry[str(move)] = {'down': items[keys[0]]['value'], 'up': items[keys[1]]['value'],
            'sources': keys, 'unit': 'lots', 'observation_date': items[keys[0]]['observation_date'] if valid else None,
            'status': 'aligned_model_estimates' if valid else 'unavailable',
            'down_minus_up': number(down - up) if valid else None,
            'abs_down_minus_abs_up': number(abs(down) - abs(up)) if valid else None}
        if not valid:
            quality['unverified'].append('dealer_gamma: asymmetry inputs missing or not aligned at EUR' + str(move))

    m1 = exposures['m1']
    reference = {'value': None, 'unit': 'EUR/MWh', 'contract': None, 'settlement_date': None,
                 'status': 'unavailable', 'reason': 'matching fixed-contract/date ICE settlement unavailable'}
    if m1['value'] is not None:
        contract = m1['underlying_contracts'][0]
        month = pd.Timestamp(contract + '-01')
        record = records.get('p_' + contract, {})
        day = pd.Timestamp(m1['observation_date']).tz_localize(None)
        reference['contract'] = contract
        if verified_settlement(record, month):
            value = number(settlement_at(record, day))
            if value is not None:
                reference.update(value=value, settlement_date=str(day.date()), source='p_' + contract,
                                 status='verified_official_settlement', reason=None)
        reference['applies_to'] = [k for k, item in items.items() if item['value'] is not None
                                  and item['observation_date'] == m1['observation_date']
                                  and item['underlying_contracts'][0] == contract]
    if reference['value'] is None:
        quality['missing'].append('dealer_gamma: ' + reference['reason'])
    dates = {item['observation_date'] for item in items.values() if item['value'] is not None}
    required = [k for k in DEALER if not k.endswith('1sigma')]
    complete = all(items[k]['value'] is not None for k in required)
    cutoffs = {sources[k]['archive_cutoff'] for k in required if items[k]['value'] is not None}
    jobs = {sources[k]['model_vintage']['snap_job_uuid'] for k in required
            if items[k]['value'] is not None and sources[k]['model_vintage']['snap_job_uuid']}
    vintage_aligned = len(cutoffs) <= 1 and len(jobs) <= 1
    if not vintage_aligned:
        quality['unverified'].append('dealer_gamma: required source vintages/model jobs differ')
    if not unrounded:
        status = 'unavailable'
    elif not complete:
        status = 'partial'
    elif len(dates) != 1:
        status = 'misaligned'
    elif any(items[k]['status'] == 'stale' for k in required):
        status = 'stale'
    elif not vintage_aligned or components['validation']['status'] != 'validated':
        status = 'unverified'
    else:
        status = 'available_in_archive'
    cta = positioning['cta']
    cta_valid = cta['observation_date'] and pd.Timestamp(cta['observation_date']) <= limit
    quality['unverified'].append('dealer_gamma: calculation/release times and historical tenor metadata unverified; catalogue updated_at is not publication')
    return {'status': status, 'classification': 'model_estimate',
            'observation_date': next(iter(dates)) if len(dates) == 1 else None, 'release_date': None,
            'calculation_time': None, 'value': m1['value'], 'sign': m1.get('regime'), 'price_bands': None,
            'reason': None if status == 'available_in_archive' else 'see per-input statuses and quality conditions',
            'contract_exposures': exposures, 'm1_components': components,
            'hedging_scenarios': scenarios, 'marginal_hedging_flows': marginal, 'flow_asymmetry': asymmetry,
            'reference_price': reference,
            'cta_comparison': {'dealer_observation_date': m1['observation_date'],
                'cta': {**cta, 'value': cta['value'] if cta_valid else None,
                        'reference_contract': positioning['reference_contract']},
                'definition': 'separately dated model estimates; no combined flow or common horizon inferred'},
            'interpretation_constraints': [
                'Positive conditional flow = dealers buy; negative = dealers sell; lots, M1-M4 IV-weighted.',
                'Conditional model estimates are not realised dealer activity, market impact or a price floor.',
                'UTC midnight observation labels are not verified model calculation or release timestamps.',
                'Changes compare observations in this archive vintage, not verified original-release revisions.',
                'Gamma daily changes require the preceding weekday; unresolved holidays/gaps stay null.',
                'CTA positions and projected flows have separate dates/horizons and are not actual trading.',
                'Reference settlement applies only to listed matching-date contracts; no intraday rebasing.',
                'Percentage moneyness is not an absolute EUR strike; absolute strike positions are omitted.']}


def collect(conn, report, trade, cutoff):
    groups = contracts(trade)
    months = sorted(set(d for group in groups.values() for d in group))
    raw = {'report_date': str(report), 'trade_date': str(trade), 'asof_utc': cutoff,
           'extracted_at': datetime.now(LONDON).isoformat(), 'records': {}, 'errors': {},
           'price_provider': 'ICE TFM settlement'}
    # Avoid key collisions between daily LNG and monthly balance LNG.
    specs = {**DAILY, **DEALER, **{'balance_' + k: v for k, v in BALANCE.items()}}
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
            start = pd.Timestamp(trade) - pd.DateOffset(days=40)
            if key.startswith('lng') or key == 'norway':
                september = pd.Timestamp(year=report.year, month=9, day=30)
                if september > pd.Timestamp(report):
                    september -= pd.DateOffset(years=1)
                start = min(start, september - pd.DateOffset(days=6))
            if key in STORAGE and key.endswith('inventory'):
                start = pd.Timestamp(report) - pd.DateOffset(years=5, days=40)
            record = fetch(conn, sid, cutoff, start.date(), end.date())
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
            elif key in DEALER:
                pass  # Preserve metadata for dealer-specific validation and quality reporting.
            elif key == 'active_contract':
                if fields.get('ea_client_description') != 'TTF CTA active futures contract':
                    raise ValueError('Active contract identity mismatch')
                record['verified_unit'] = unit
            elif fields.get('unit') != unit or fields.get('frequency') != ('monthly' if monthly else 'daily'):
                raise ValueError('Unit/frequency mismatch')
            if key in STORAGE and (fields.get('country') != ('Germany' if key.startswith('de_') else 'Netherlands')
                                   or fields.get('lifecycle_stage') != 'actual'):
                raise ValueError('National storage scope/state mismatch')
            raw['records'][key] = record
        except Exception as exc:
            raw['records'][key] = {'sid': sid, 'fields': {'unit': unit}, 'points': {}}
            raw['errors'][key] = type(exc).__name__
    raw['dashboard'] = collect_dashboard(conn, pd.Timestamp(report), cutoff)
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
        if key in DEALER:
            continue  # Dealer inputs retain their exact SIDs and model classification below.
        f = record['fields']
        data[key] = values(record)
        sources[key] = {'sid': record['sid'], 'unit': record.get('verified_unit', f.get('unit', 'eur_MWh')),
                        'state': f.get('lifecycle_stage', 'unknown'), 'frequency': f.get('frequency', 'unknown')}
        if key in SCOPES:
            sources[key]['scope'] = SCOPES[key]
        if key in QUANT or key in ('cta', 'cta_max', 'discretionary', 'crowdedness'):
            sources[key].update(state='model_estimate', scope='TTF; see positioning reference contract')
        if record.get('verified_unit') and key.startswith('p_') and f.get('unit') != record['verified_unit']:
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
    # One pair of verified SID templates replaces 32 repetitive source records.
    for key in QUANT:
        if key != 'active_contract':
            sources.pop(key)
    sources['cta_strategies'] = {'sid_templates': ['q:flipping_level\\{strategy}', 'q:flow_to_trade\\{strategy}'],
        'state': 'model_estimate', 'scope': 'TTF active contract; strategies 1-16', 'frequency': 'daily'}
    lng_keys = ['lng_' + c for c in ('uk', 'nl', 'be', 'fr', 'de')]
    data['lng_nwe5'] = pd.concat([data.get(k, pd.Series(dtype=float)) for k in lng_keys], axis=1).sum(
        axis=1, min_count=5)
    sources['lng_nwe5'] = {'components': lng_keys, 'unit': 'mcm', 'state': 'actual',
                           'geography': 'UK,NL,BE,FR,DE; strict same-day sum'}
    dashboard = raw.get('dashboard', {})
    for key, (sid, unit) in TERMINALS.items():
        record = dashboard.get('rates', {}).get(key, {'points': {}})
        name = 'terminal_' + key
        factor = 0.095 / 1e6 if key == 'nl_entry' else 1
        data[name] = values(record).loc[:report] * factor
        sources[name] = {'sid': sid, 'unit': 'mcm/d', 'reported_unit': unit, 'state': 'actual',
            'method': 'kWh/d * 0.095/1e6; dashboard fixed conversion' if key == 'nl_entry' else
                      'daily mean of available UTC intraday rate observations; dashboard rate convention'}
    for cc, components in {'fr': ['Dunkerque'], 'be': ['Zeebrugge'], 'nl': ['nl_entry'],
                            'de': ['Emden', 'Dornum', 'nl_entry']}.items():
        keys = ['terminal_' + k for k in components]
        data['norway_' + cc] = data[keys[0]] if len(keys) == 1 else data[keys[0]] + data[keys[1]] - data[keys[2]]
        sources['norway_' + cc] = {'components': keys, 'unit': 'mcm/d', 'state': 'derived_actual',
            'scope': cc.upper() + ('; Emden + Dornum minus NL Emden entry, on aligned dates' if cc == 'de' else ''),
            'definition': 'receiving terminal/TSO flow; not a sum with the existing Norwegian aggregate'}
    for cc, country in (('de', 'Germany'), ('nl', 'Netherlands')):
        sources['agsi_' + cc] = {'sid_pattern': r'GIE\AGSI\Storage\ByFacility\*',
            'metrics': ['gasInStorage', 'workingGasVolume'], 'unit': 'TWh; derived fill pct',
            'state': 'derived_actual', 'scope': country + ' active reporting facilities'}
    sources['norway_maintenance'] = {'sid_template': MAINT_PREFIX + '{asset}', 'unit': 'mcm/d',
        'state': 'forecast', 'scope': 'Norwegian assets; plant/field/terminal views overlap; do not sum categories'}
    for key, error in dashboard.get('errors', {}).items():
        quality['missing'].append('dashboard ' + key + ': ' + error)

    def daily(key, lag=2):
        series = data.get(key, pd.Series(dtype=float)).loc[:report].dropna()
        if series.empty:
            quality['missing'].append(key + ': no observations in retrieved history')
            return {'source': key, 'value': None, 'date': None, 'status': 'unavailable',
                    'reason': 'no observations in retrieved history'}
        d, v = series.index[-1], series.iloc[-1]
        lag_days = (report - d).days
        if (report - d).days > lag:
            quality['stale'].append(key + ': observation ' + d.date().isoformat())
        # date_to_max is an access boundary, not a verified historical release schedule.
        item = {'source': key, 'value': number(v), 'date': str(d.date()), 'lag_days': lag_days,
                'status': 'stale' if lag_days > lag else 'available_in_archive'}
        item['change1'] = number(v - series.get(d - pd.DateOffset(days=1), float('nan')))
        if key in ('inventory', 'fill') or key in STORAGE:
            return item
        dates = pd.date_range(d - pd.DateOffset(days=6), d)
        current = complete_mean(series, dates)
        previous = complete_mean(series, pd.date_range(d - pd.DateOffset(days=13), d - pd.DateOffset(days=7)))
        if pd.isna(current) or pd.isna(previous):
            quality['missing'].append(key + ': incomplete seven-day comparison window')
        return {**item,
                'mean7': number(current), 'mean7_dates': [str(dates[0].date()), str(d.date())],
                'previous_mean7': number(previous),
                'previous_mean7_dates': [str((d - pd.DateOffset(days=13)).date()),
                                         str((d - pd.DateOffset(days=7)).date())],
                'mean7_wow': number(current - previous)}

    def flow(key):
        item = daily(key)
        anchor = pd.Timestamp(year=report.year, month=9, day=30)
        if anchor > report:
            anchor -= pd.DateOffset(years=1)
        series = data.get(key, pd.Series(dtype=float)).loc[:report]
        baseline = series.get(anchor, float('nan'))
        baseline_mean = complete_mean(series, pd.date_range(anchor - pd.DateOffset(days=6), anchor))
        item['end_september'] = {'date': str(anchor.date()), 'value': number(baseline),
            'mean7': number(baseline_mean),
            'mean7_dates': [str((anchor - pd.DateOffset(days=6)).date()), str(anchor.date())],
            'change_since': None, 'mean7_change': None}
        # Comparisons use unrounded retrieved values, never the rounded display value.
        if item['date']:
            latest = series.get(pd.Timestamp(item['date']), float('nan'))
            current_mean = complete_mean(series, pd.date_range(pd.Timestamp(item['date']) - pd.DateOffset(days=6),
                                                               pd.Timestamp(item['date'])))
            item['end_september'].update(change_since=number(latest - baseline),
                                         mean7_change=number(current_mean - baseline_mean))
        if pd.isna(baseline) or pd.isna(baseline_mean):
            item['end_september']['reason'] = 'exact September 30 observation or complete September 24-30 window missing'
        return item

    # Observed settlement sessions, union across fixed delivery contracts. A gap in
    # one contract remains missing rather than shifting its comparison back a session.
    sessions = sorted(set(d for k, s in data.items() if k.startswith('p_')
                          for d in s.dropna().index if d <= trade))
    prior = [d for d in sessions if d < trade]
    bases = [prior[-1] if prior else None, prior[-5] if len(prior) >= 5 else None]
    session_gaps = []
    for i, base in enumerate(bases):
        if base is None:
            continue
        candidates = [d for d in pd.bdate_range(base, trade, inclusive='neither') if d not in sessions]
        if candidates:
            session_gaps.extend(str(d.date()) for d in candidates)
            bases[i] = None
    session_gaps = sorted(set(session_gaps))
    if session_gaps:
        quality['unverified'].append('possible whole-session gaps or exchange holidays: ' + ', '.join(session_gaps))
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
                              'settlement_date': str(trade.date()) if pd.notna(v) else None,
                              'previous_settlement': number(s.get(bases[0], float('nan'))) if bases[0] is not None else None,
                              'previous_settlement_date': str(bases[0].date()) if bases[0] is not None else None,
                              'changes': [number(v - s.get(d, float('nan'))) if d is not None else None for d in bases]}
        month = pd.Timestamp(key[2:] + '-01')
        price_data[key[2:]].update(
            delivery_month=key[2:], contract_identity=records[key]['sid'],
            current=price_observation(records, [month], trade),
            previous=price_observation(records, [month], bases[0], previous=True))
        if pd.isna(v) or any(x is None for x in price_data[key[2:]]['changes']):
            quality['missing'].append(key + ': settlement/comparison gap')
    if front is None or data[front].get(trade) is None or pd.isna(data[front].get(trade)):
        quality['missing'].append('front_month: settlement absent on requested trade date')
    if any(d is None for d in bases):
        quality['missing'].append('price comparison sessions: insufficient observations or unresolved whole-session gap')

    def strip(months):
        keys = ['p_' + m.strftime('%Y-%m') for m in months]
        out = [strip_value(records, months, d) for d in [trade, *bases]]
        return out, keys

    strips = {}
    for name, months in contracts(trade.date()).items():
        if name == 'nearby' or len(months) == 1:
            continue
        obs, keys = strip(months)
        strips[name] = {'sources': keys, 'value': number(obs[0]),
                        'changes': [number(obs[0] - v) for v in obs[1:]]}
        strips[name].update(price_leg(records, name, months, trade, bases))
        if any(pd.isna(v) for v in obs):
            quality['missing'].append(name + ': incomplete monthly strip/comparison')
    spreads = {}
    if len(selected) == 2:
        a, b = selected
        obs = [data[a].get(d, float('nan')) - data[b].get(d, float('nan')) for d in [trade, *bases]]
        spreads['M1-M2'] = {'sources': [a, b], 'value': number(obs[0]),
                            'changes': [number(obs[0] - v) for v in obs[1:]]}
    for name, periods in curve_periods(trade).items():
        legs = [price_leg(records, period, months, trade, bases) for period, months in periods.items()]
        raw_legs = [strip(months)[0] for months in periods.values()]
        spread_values = [raw_legs[0][i] - raw_legs[1][i]
                         if all(leg['current' if i == 0 else 'previous']['value'] is not None for leg in legs)
                         else float('nan') for i in range(2)]
        current, previous_spread = spread_values
        spreads[name] = {'legs': legs, 'sources': [source for leg in legs for source in leg['sources']],
                         'value': number(current), 'previous_value': number(previous_spread),
                         'change': number(current - previous_spread), 'unit': 'EUR/MWh',
                         'status': 'synthetic_calculated_value' if pd.notna(current) else 'unavailable',
                         'method': 'first leg minus second; fixed delivery months across sessions',
                         'definition': 'first leg minus second; fixed deliveries across comparison sessions',
                         'quotation_policy': 'monthly settlements only; no verified direct ICE strip mapping',
                         'reason': None if pd.notna(current) and pd.notna(previous_spread) else
                                   'incomplete leg settlements or comparable session unavailable'}
        if spreads[name]['reason']:
            quality['missing'].append(name + ': ' + spreads[name]['reason'])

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
    storage['seasonal'] = {'value': None, 'reason': 'five-year Europe membership continuity unverified'}
    storage['countries'] = {}
    for country in ('de', 'nl'):
        stock_key = country + '_inventory'
        stock = daily(stock_key)
        fill = daily(country + '_fill')
        seasonal = {'mean': None, 'min': None, 'max': None, 'difference': None,
                    'method': 'same series and calendar month/day in five preceding years; current archive vintage',
                    'dates': [], 'reason': 'latest inventory or five complete matching dates unavailable'}
        if stock['date']:
            d = pd.Timestamp(stock['date'])
            # Never silently map leap day to February 28.
            dates = [pd.Timestamp(year=y, month=d.month, day=d.day) for y in range(d.year - 5, d.year)
                     if d.month != 2 or d.day != 29 or pd.Timestamp(year=y, month=12, day=31).is_leap_year]
            history = data[stock_key].reindex(dates)
            seasonal['dates'] = [str(x.date()) for x in dates]
            if len(dates) == 5 and history.notna().all():
                seasonal.update(mean=number(history.mean()), min=number(history.min()), max=number(history.max()),
                                difference=number(data[stock_key].get(d) - history.mean()))
                seasonal.pop('reason')
        stock['seasonal'] = seasonal
        storage['countries'][country] = {'inventory': stock, 'fill': fill}
        matched_fill = agsi_fill(dashboard.get('storage', {}).get(country, []), report)
        matched_fill['source'] = 'agsi_' + country
        storage['countries'][country]['agsi_fill'] = matched_fill
        if matched_fill.get('value') is None:
            quality['missing'].append('agsi_' + country + ': ' + matched_fill['reason'])
        elif matched_fill['status'] == 'stale':
            quality['stale'].append('agsi_' + country + ': observation ' + matched_fill['date'])
    storage['matched_europe_fill'] = {'value': None,
        'reason': 'EU+UK requires facility-history reconciliation and UK stock/capacity mapping; national AGSI fills are separate'}
    positioning = {}
    for key in ('cta', 'discretionary', 'crowdedness', 'cta_max'):
        s = data.get(key, pd.Series(dtype=float)).loc[:report].dropna()
        item = {'source': key, 'value': None, 'observation_date': None, 'release_date': None,
                'classification': 'model_estimate',
                'definition': ('EA model maximum position in lots' if key == 'cta_max' else
                    'EA estimated position in lots' if key != 'crowdedness' else
                    'EA percentile rank; source unit pct, scale unverified')}
        if not s.empty:
            item.update(value=number(s.iloc[-1]), observation_date=str(s.index[-1].date()))
            item['change1'] = number(s.iloc[-1] - s.get(s.index[-1] - pd.DateOffset(days=1), float('nan')))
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
    quant_date = cta['observation_date']
    quant_run = records['cta']['fields'].get('api_obj', {}).get('snap_job_uuid')

    def matched_quant(key):
        record = records[key]
        if not quant_date or not quant_run or record['fields'].get('api_obj', {}).get('snap_job_uuid') != quant_run:
            return None
        return number(data[key].get(pd.Timestamp(quant_date), float('nan')))

    active = matched_quant('active_contract')
    contract = None
    if active is not None and active == int(active):
        text = str(int(active))
        if len(text) == 6 and 1 <= int(text[4:]) <= 12 and 2000 <= int(text[:4]) <= 2100:
            contract = text[:4] + '-' + text[4:]
    positioning['reference_contract'] = {'source': 'active_contract', 'value': contract,
        'raw_value': active, 'encoding': 'YYYYMM', 'calculation_date': quant_date,
        'reason': None if contract else 'matching model run/date and valid YYYYMM contract unavailable'}
    positioning['calculation_date'] = quant_date
    positioning['calculation_time'] = None  # Observation date is not proof of model issuance time.
    positioning['model_run'] = quant_run
    positioning['cta_max']['volatility_adjustment'] = {'value': None, 'reason': 'maximum series does not document adjustment method'}
    positioning['strategies'] = {'calculation_date': quant_date, 'classification': 'model_estimate',
        'columns': ['strategy', 'flipping_price', 'flow_to_trade'], 'units': ['id', 'EUR/MWh', 'lots'],
        'source': 'cta_strategies',
        'rows': [[i, matched_quant(f'trigger_{i}'), matched_quant(f'flow_{i}')] for i in range(1, 17)],
        'definition': 'strategy flipping level and same-date model flow; flow is not a verified conditional size at that price',
        'buy_sell_scenarios': {'value': None, 'reason': 'direction and conditional flow at each threshold not documented'}}
    if contract is None:
        # Do not publish tradable prices/flows without a matched reference contract.
        positioning['strategies']['rows'] = [[i, None, None] for i in range(1, 17)]
        positioning['strategies']['reason'] = 'matched reference contract unavailable'
    if any(row[1] is None or row[2] is None for row in positioning['strategies']['rows']):
        quality['missing'].append('quant strategies: missing contract, point or matching model run/date')
    positioning['dealer_gamma'] = dealer_gamma(raw, positioning, sources, quality)

    forecasts = {'approval': 'unverified; archive snapshots are not approved model vintages',
                 'revisions': None, 'months': [], 'snapshot': {}}
    months = pd.date_range(report.to_period('M').start_time, periods=6, freq='MS')
    forecasts['months'] = list(months.strftime('%Y-%m'))
    for key in BALANCE:
        ref = 'balance_' + key
        forecasts['snapshot'][key] = {'source': ref, 'values': [number(v) for v in
            data.get(ref, pd.Series(dtype=float)).reindex(months)]}
        record = records[ref]
        fields = record['fields']
        job = fields.get('api_obj', {})
        retained = key != 'ttf' and selection in ('unchanged_from_previous', 'retained_previous_valid_run')
        forecasts['snapshot'][key]['provenance'] = {
            'sid': record['sid'], 'source': fields.get('source'),
            'model_vintage': {k: job.get(k) for k in ('snap_uuid', 'snap_job_uuid', 'snap_shooju_job_id')},
            'archive_cutoff': record.get('archive_cutoff') or (None if retained else raw['asof_utc'] + 'Z'),
            'snapshot_cutoff': (previous['asof_utc'] if retained else raw['asof_utc']) + 'Z',
            'calculation_date': None, 'publication_at': None, 'release_state': 'unverified_archive',
            'approval': 'not determined by extractor',
            'reason': 'archive identity and forecast delivery dates do not establish calculation or release dates'}
        if any(v is None for v in forecasts['snapshot'][key]['values']):
            quality['missing'].append(ref + ': incomplete six-month snapshot')
    carryout_months = [pd.Timestamp(year=report.year + (report.month > m), month=m, day=1)
                       for m in (10, 3)]
    forecasts['carryout'] = {'source': 'balance_carryout', 'period': 'end of labelled month',
        'values': {d.strftime('%Y-%m'): number(data.get('balance_carryout', pd.Series(dtype=float)).get(d))
                   for d in carryout_months}}
    forecasts = {'status': 'unverified', 'release_state': 'unverified_archive',
                 'approval': 'not determined by extractor', 'usable_for_drafting': False, 'revisions': None,
                 'selected_vintage': selected_vintage, 'selection': selection,
                 'checked_at_cutoff': raw['asof_utc'] + 'Z', 'unverified_archive': forecasts}
    forecasts['desk_context'] = {
        'status': 'unavailable', 'latest_approved_forecast': None,
        'previous_approved_forecast': None, 'approved_revision': None,
        'documented_revision_drivers': None,
        'reason': 'configured inputs do not establish dated EA publication or approval; archive calculations are quarantined'}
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
    weather['previous_run_change'] = {'value': None, 'reason': 'comparable forecast run identity and issue times unavailable'}
    if weather['germany']['mean7'] is None:
        weather['germany']['status'] = 'unavailable'
        quality['missing'].append('hdd_de: incomplete forecast horizon')
    for item in strips.values():
        item['delivery_months'] = [k[2:] for k in item['sources']]
    for item in spreads.values():
        item['contracts'] = [k[2:] for k in item['sources']]
        item.setdefault('definition', 'first contract minus second; fixed deliveries across comparison sessions')
    lng = flow('lng')
    lng['nwe5'] = flow('lng_nwe5')
    lng['countries'] = {c: flow('lng_' + c) for c in ('uk', 'be', 'nl', 'fr', 'de')}
    lng['qatar_departures'] = {'value': None, 'reason': 'OilX route/product tracking exists; total departure coverage and event-date basis unverified'}
    lng['hormuz'] = {'value': None, 'dark_transits': None, 'reason': 'inspected transit series cover oil tankers; no verified LNG or dark-transit series'}
    norway = flow('norway')
    norway['destinations'] = {cc: daily('norway_' + cc) for cc in ('fr', 'be', 'de', 'nl')}
    maintenance = {r.get('sid', key).split('@asof:', 1)[0].lower(): r
                   for key, r in dashboard.get('maintenance', {}).items()}
    maintenance_rows = []
    for kind, assets in MAINT_ASSETS.items():
        for asset in assets:
            r = maintenance.get((MAINT_PREFIX + asset).lower(), {'points': {}})
            s = values(r)
            horizon = s.reindex(pd.date_range(report + pd.DateOffset(days=1), periods=7))
            maintenance_rows.append([kind, asset, number(s.get(report, float('nan'))),
                                     number(horizon.max()) if horizon.notna().all() else None])
    norway['outages'] = {'source': 'norway_maintenance', 'classification': 'maintenance_forecast',
        'date': str(report.date()), 'next7_dates': [str((report + pd.DateOffset(days=1)).date()),
                                                  str((report + pd.DateOffset(days=7)).date())],
        'columns': ['category', 'asset', 'report_day', 'next7_max'], 'unit': 'mcm/d', 'rows': maintenance_rows,
        'definition': 'EA maintenance forecast; not realised lost production or event announcements; categories overlap'}
    if any(row[2] is None or row[3] is None for row in maintenance_rows):
        quality['missing'].append('Norway maintenance: incomplete report-day or seven-day asset forecasts')
    return {'meta': {'schema': 3, 'report_date': raw['report_date'], 'trade_date': raw['trade_date'],
                     'asof_utc': raw['asof_utc'] + 'Z', 'extracted_at': raw['extracted_at'],
                     'source_vintage': 'new daily datasets share asof_utc; model run/date are separate from issuance time',
                     'daily_volume_units': 'mcm per labelled day; seven-day means average daily volumes without rate conversion',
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
                       'desk_context': desk_price_context(raw, front, bases[0]),
                       'session_coverage': {'basis': 'observed settlement dates across retrieved contracts; exchange calendar unavailable',
                                            'unresolved_weekday_gaps': session_gaps,
                                            'policy': 'gaps may be holidays; affected comparisons withheld, no session invented'},
                       'strips': strips, 'strip_method': STRIP_METHOD,
                       'spreads': spreads},
            'physical': {'storage': storage, 'lng': lng, 'norway': norway, 'weather': weather},
            'forecasts': forecasts, 'positioning': positioning, 'sources': sources, 'quality': quality}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('report_date', type=date.fromisoformat)
    parser.add_argument('--trade-date', type=date.fromisoformat, help='Exact settlement session; default report date')
    parser.add_argument('--as-of', help='Timezone-aware ISO timestamp; default London end of report date, capped at now')
    parser.add_argument('--publication-at', help='Known timezone-aware EOD publication timestamp; caps default as-of')
    parser.add_argument('--output', help='JSON path inside outputs/eod/; default is a timestamped file')
    parser.add_argument('--replay', help='Rebuild from saved .snapshot.json without Shooju access')
    parser.add_argument('--previous-snapshot', help='Earlier raw snapshot for vintage checks and quarantined revisions')
    args = parser.parse_args()
    try:
        output = output_path('eod', f'eod-{args.report_date}', args.output)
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
