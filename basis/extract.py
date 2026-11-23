"""Read-only basis evidence from Shooju, saved to outputs/basis/."""
import argparse
import contextlib
from datetime import date, datetime, time, timedelta, timezone
import io
import json
import math
import os
from pathlib import Path
import re
import sys

from dotenv import load_dotenv
import pandas as pd
import shooju
from report_outputs import ROOT, output_path
from .evidence import (argus_assessments, model_error, previous_vintage,
                       provenance, provenance_change)
from .source_quality import nbp_workbook_error, workbook_quality
from .report import write_outputs

# Exact workbook IDs. Flow observations are monthly totals, not daily rates.
SERIES = [
    ('NBP EA basis', r'teams\natural_gas\price\NBP-TTF', 'p_therm', 1),
    ('ZTP EA basis', r'teams\natural_gas\price\ZTP-TTF', 'eur/MWh', 1),
    ('UK LNG sendout', r'teams\natural_gas\EUR\GB_LNG_sendout', 'bcm', 1),
    ('UK continental imports', r'teams\natural_gas\EUR\GB_continental_imports', 'bcm', 1),
    ('UK continental exports', r'teams\natural_gas\EUR\GB_continental_exports', 'bcm', 1),
    ('Norway to UK', r'teams\natural_gas\EUR\NO\gassco_UK', 'bcm', 1),
    ('Norway total pipeline exports', r'teams\natural_gas\EUR\NO\gassco_total', 'bcm', 1),
    ('Belgian LNG sendout', r'teams\natural_gas\EUR\BE_LNG_sendout', 'bcm', 1),
    ('Belgian exports to DE/NL', r'teams\natural_gas\EUR\BE_DE-NL_exports', 'bcm', -1),
    ('Norway to Belgium (ZPT)', r'teams\natural_gas\EUR\BE_Norway_supply', 'bcm', 1),
]
# Workbook balance inputs; positive storage is withdrawal and Belgian flows are net imports.
BALANCE_SERIES = [(name, 'teams\\natural_gas\\EUR\\' + suffix, 'bcm', 1) for name, suffix in [
    ('UKCS production', 'GB_UKCS_supply'),
    ('UK local distribution demand', 'GB_local_distribution_demand'),
    ('UK industrial demand', 'GB_industrial_demand'),
    ('UK power demand', 'GB_power_demand'),
    ('UK own use/losses', 'GB_other_demand'),
    ('UK total demand', 'GB_total_demand'),
    ('UK storage withdrawals', 'GB_net_storage_withdrawal'),
    ('UK exports to Ireland', 'GB_exports_to_IE'),
    ('UK imports from Ireland', 'GB_imports_from_IE'),
    ('Belgian local distribution demand', 'BE_local_distribution_demand'),
    ('Belgian industrial demand', 'BE_industrial_demand'),
    ('Belgian power demand', 'BE_power_demand'),
    ('Belgian total demand', 'BE_total_demand'),
    ('Belgian storage withdrawals', 'BE_storage_inj_with'),
    ('Belgian net imports from UK', 'BE_UK_net_flows'),
    ('Belgian net imports from Luxembourg', 'BE_luxembourg_net_flows'),
    ('Belgian net imports from France (H-cal)', 'BE_France_net_flows'),
    ('Belgian net imports from France (L-cal)', 'BE_France_BlaregniesL_net_flows'),
    ('Belgian net imports from NL (L-cal)', 'BE_NL_lcal_net_flows'),
    ('Belgian DE/NL net imports', 'BE_DE-NL_net_flows'),
    ('Belgian DE net imports (unallocated)', 'BE_DE_net_flows'),
    ('Belgian NL net imports (unallocated)', 'BE_NL_net_flows'),
]]
UK_TERMS = {'UK local distribution demand': 1, 'UK industrial demand': 1,
            'UK power demand': 1, 'UK own use/losses': 1, 'UK exports to Ireland': 1,
            'UKCS production': -1, 'Norway to UK': -1, 'UK LNG sendout': -1,
            'UK storage withdrawals': -1}
BE_TERMS = {'Belgian local distribution demand': 1, 'Belgian industrial demand': 1,
            'Belgian power demand': 1, 'Belgian storage withdrawals': -1,
            'Norway to Belgium (ZPT)': -1, 'Belgian LNG sendout': -1,
            'Belgian net imports from UK': -1, 'Belgian net imports from Luxembourg': -1,
            'Belgian net imports from France (H-cal)': -1,
            'Belgian net imports from France (L-cal)': -1, 'Belgian net imports from NL (L-cal)': -1}
NBP_CONTRACT = r'UKG UK NBP Natural Gas Calendar Month Futures\SETT'
TTF_CONTRACT = r'TTF Dutch TTF Natural Gas Calendar Month Futures\SETT'
FX_SID = r'ECB_exchange_rates\Euro_to_GBP'
# Quoted month and quarter tenors used in the workbook, identified before use.
ARGUS_MONTHS = [r'Argus\Prices\110730600\8', r'Argus\Prices\110730601\8',
                r'Argus\Prices\110730602\8', r'Argus\Prices\110730603\8']
ARGUS_QUARTERS = [r'Argus\Prices\110790601\8', r'Argus\Prices\110790602\8',
                  r'Argus\Prices\110790603\8', r'Argus\Prices\110790604\8']


def read(conn, query, origin, start, end, cutoff='23:59:59'):
    result = conn.get_series(query + f'@asof:{origin}T{cutoff}', fields=['*', 'meta.updated_at'],
                             df=str(start), dt=str(end), max_points=-1,
                             serializer=shooju.pd_series)
    values = result.get('points', pd.Series(dtype=float)).sort_index()
    if values.index.has_duplicates:
        raise ValueError('Duplicate observation dates')
    return values, result.get('fields', {})


def periods(values, months, unit):
    monthly = values.reindex(months)
    quarter = monthly.sum(min_count=3) if unit == 'bcm' else (
        monthly.mean() if monthly.notna().all() else float('nan'))
    return pd.Series([*monthly, quarter], index=[*months.strftime('%Y-%m'), 'Quarter'])


def show(name, current, previous, year_ago, unit):
    print(f'\n{name} [{unit}]')
    table = pd.DataFrame({'Value': current, 'y/y change': current - year_ago})
    if previous is not None:
        table['Previous'] = previous
        table['Revision'] = current - previous
    print(table.to_string(float_format=lambda x: f'{x:.3f}', na_rep='n/a'))
    if table.isna().any().any():
        print('  n/a: observation, comparable period or vintage unavailable; no substitution.')


def balance(evidence, country, terms, reported):
    """Linear workbook residual; leave missing inputs and reconciliation gaps visible."""
    residual = sum(evidence[name] * sign for name, sign in terms.items())
    rows = pd.DataFrame({name: evidence[name].loc['Quarter'] for name in terms}).T
    table = pd.DataFrame({'Total': rows.Current, 'y/y': rows.Current - rows.YearAgo,
                          'Revision': rows.Current - rows.Previous})
    signs = pd.Series(terms)
    table['Import y/y contribution'] = table['y/y'] * signs
    table['Import revision contribution'] = table.Revision * signs
    print(f'\n{country} balance components [quarterly bcm]; positive contribution raises net import requirement')
    print(table.to_string(float_format=lambda x: f'{x:.3f}', na_rep='n/a'))
    gap = reported - residual
    overview = pd.DataFrame({name: frame.loc['Quarter'] for name, frame in [
        ('Reconstructed net imports', residual), ('Reported net imports', reported),
        ('Reported minus reconstructed', gap)]}).T
    overview['y/y'] = overview.Current - overview.YearAgo
    overview['Revision'] = overview.Current - overview.Previous
    print(overview.to_string(float_format=lambda x: f'{x:.6f}', na_rep='n/a'))
    monthly = pd.DataFrame({'Reconstructed': residual.Current, 'Reported': reported.Current,
                            'Gap': gap.Current, 'Previous gap': gap.Previous}).drop(index='Quarter')
    print('Monthly reconciliation [bcm]:')
    print(monthly.to_string(float_format=lambda x: f'{x:.6f}', na_rep='n/a'))
    for column, label in [('Import y/y contribution', 'Y/y'), ('Import revision contribution', 'Revision')]:
        contributions = table[column]
        if contributions.isna().any():
            print(f'{label}: missing components; total attribution unavailable.')
            continue
        largest = contributions.reindex(contributions.abs().sort_values(ascending=False).index).head(3)
        print(f'{label} drivers [bcm]: ' + '; '.join(f'{name}: {value:+.3f}' for name, value in largest.items()))
    if gap.isna().any().any():
        print('Missing observations/vintages: n/a propagates; no zero-fill or forced reconciliation.')
    if (gap.abs() > 1e-6).any().any():
        print('Nonzero reconciliation gaps are not attributed to components; see YearAgo and y/y above.')
    return residual


def market_on_date(conn, origin, months, cutoff, sources=None):
    start, end = months[0].date(), (months[-1] + pd.offsets.MonthEnd()).date()
    curves = []
    for contract in [NBP_CONTRACT, TTF_CONTRACT]:
        values, _ = read(conn, f'=F.futcurv("{contract}","{origin}")', origin, start, end, cutoff)
        curves.append(values.reindex(months))
    fx, _ = read(conn, f'sid="{FX_SID}"', origin, origin, origin, cutoff)
    if sources is not None:
        sources['fx'] = fx.iloc[-1] if not fx.empty else float('nan')
        sources['ztp'] = [None] * 4
    # Same 0.0293 MWh/therm factor as NBP Curve!E3:E4.
    nbp = curves[0] - curves[1] * (fx.iloc[-1] if not fx.empty else float('nan')) * 100 * 0.0293
    ztp = pd.Series(float('nan'), index=months)
    quoted_quarter = float('nan')
    query = 'sid=(' + ','.join(f'"{s}"' for s in ARGUS_MONTHS + ARGUS_QUARTERS) + ')'
    for result in conn.scroll(query + f'@asof:{origin}T{cutoff}', fields=['contract_obj', 'unit'],
                              df=origin, dt=origin, max_points=-1, serializer=shooju.pd_series):
        fields, points = result['fields'], result.get('points', pd.Series(dtype=float))
        if points.empty:
            continue
        if fields.get('unit') != 'eur_MWh':
            raise ValueError('Unexpected Argus unit')
        contract = fields.get('contract_obj', {})
        year, period = int(contract['forward_year']), int(contract['forward_period'])
        sid = result['series_id'].split('@')[0]
        if sid in ARGUS_MONTHS:
            month = pd.Timestamp(year=year, month=period, day=1)
            if month in months:
                ztp.loc[month] = points.iloc[-1]
                if sources is not None:
                    sources['ztp'][months.get_loc(month)] = sid
        elif year == months[0].year and period == months[0].quarter:
            quoted_quarter = points.iloc[-1]
            if sources is not None:
                sources['ztp'][3] = sid
    ztp = periods(ztp, months, 'EUR/MWh')
    ztp.loc['Quarter'] = quoted_quarter  # Actual quarterly quote, not a monthly average.
    return periods(nbp, months, 'p/therm'), ztp


def market(conn, origin, months, cutoff, sources=None, historical_cutoff=None):
    """Latest complete NBP strip and latest available ZTP quote session, <= origin."""
    empty = periods(pd.Series(dtype=float), months, '')
    selected = [empty.copy(), empty.copy()]
    dates = [None, None]
    provenance = [{}, {}]
    archive_cutoffs = [None, None]
    # A bounded search covers weekends/holidays without silently using old prices.
    for lag in range(32):
        quote_date = str(date.fromisoformat(origin) - timedelta(days=lag))
        quote_cutoff = cutoff if lag == 0 else (historical_cutoff or cutoff)
        daily_sources = {}
        quotes = market_on_date(conn, quote_date, months, quote_cutoff, daily_sources)
        available = [quotes[0].notna().all(), quotes[1].notna().any()]
        for i in range(2):
            if dates[i] is None and available[i]:
                selected[i], dates[i], provenance[i] = quotes[i], quote_date, daily_sources.copy()
                archive_cutoffs[i] = f'{quote_date}T{quote_cutoff}Z'
        if all(dates):
            break
    if sources is not None:
        sources.update(fx=provenance[0].get('fx', float('nan')),
                       ztp=provenance[1].get('ztp', [None] * 4),
                       quote_dates=dates, quote_archive_cutoffs=archive_cutoffs, lookback_days=31)
    return tuple(selected)


def vintage_cutoffs(args, now):
    """Freeze all archive cutoffs before retrieval, never beyond the UTC run start."""
    return {str(day): min(datetime.combine(day, args.cutoff_time, timezone.utc), now)
            for day in [args.as_of, args.previous_as_of] if day is not None}


def vintage_timestamp(args, day):
    cutoffs = getattr(args, 'vintage_cutoffs', {})
    if str(day) in cutoffs:
        return cutoffs[str(day)].isoformat().replace('+00:00', 'Z')
    return f'{day}T{args.cutoff_time.isoformat()}Z'


def structured_report(args, months, evidence, markets, market_sources, errors, checks,
                      metadata=None, assessments=None, nbp_error=None):
    """Small arrays share their axes and source prefix; missing numbers are JSON null."""
    def number(value, digits=4):
        return round(float(value), digits) + 0.0 if math.isfinite(float(value)) else None

    def array(values):
        return [number(x) for x in values]

    def pack(frame, yoy=True):
        rows = [frame.Current, frame.Previous, frame.Current - frame.YearAgo,
                frame.Current - frame.Previous]
        item = {'values': [array(row) for row in rows]}
        missing = {}
        for col in ['Current', 'YearAgo', 'Previous']:
            if (col == 'Previous' and args.previous_as_of is None) or (col == 'YearAgo' and not yoy):
                continue
            gaps = [args.quarter if period == 'Quarter' else str(period)
                    for period, value in frame[col].items() if not math.isfinite(float(value))]
            if gaps:
                missing[col] = gaps
        if missing:
            item['missing'] = missing
        return item

    def market_frame(i):
        return pd.DataFrame({'Current': markets[0][i], 'YearAgo': float('nan'),
                             'Previous': markets[1][i] if len(markets) == 2 else float('nan')})

    metadata = metadata or {}
    assessments = assessments or {}
    prefix = 'teams\\natural_gas\\'
    terms = dict(UK_TERMS, **BE_TERMS)
    physical = {}
    for name, sid, unit, sign in SERIES + BALANCE_SERIES:
        if unit != 'bcm':
            continue
        item = {'sid': sid.removeprefix(prefix), **pack(evidence[name])}
        fields = metadata.get(name, [])
        item['source_metadata'] = {
            vintage: {k: field[k] for k in ['source', 'source_file', 'forecast_start_date', 'assumptions', 'adjustments']
                      if k in field} for vintage, field in zip(['current', 'previous'], fields)}
        if name == 'Norway total pipeline exports':
            # National context must not be counted again as UK or Belgian supply.
            item['definition'] = 'Total Norwegian Gassco pipeline exports from the Norwegian flows model; excludes LNG exports and is not gross gas production'
            item['role'] = 'national_export_context; not an additional country balance component'
            for vintage, field in zip(['current', 'previous'], fields):
                item['source_metadata'][vintage].update({k: field[k] for k in
                    ['description', 'economic_property', 'country', 'frequency', 'unit'] if k in field})
        if name in terms:
            item['residual_sign'] = terms[name]
            item['contributions'] = [array((evidence[name].Current - evidence[name][base]) * terms[name])
                                     for base in ['YearAgo', 'Previous']]
        if name == 'Belgian exports to DE/NL':
            item['definition'] = 'Positive export leg of monthly H-cal net flows; not gross physical exports'
            item['stored_sign'] = sign
        if 'unallocated' in name:
            item['flags'] = ['forecast_country_split_unallocated']
        if name == 'Belgian net imports from France (H-cal)':
            item['flags'] = ['future_flow_assumptions_not_fully_traceable']
        physical[name] = item
    hubs = {}
    for i, (hub, ea_name, unit, balance_terms, reported) in enumerate([
        ('NBP-TTF', 'NBP EA basis', 'p/therm', UK_TERMS,
         evidence['UK continental imports'] - evidence['UK continental exports']),
        ('ZTP-TTF', 'ZTP EA basis', 'EUR/MWh', BE_TERMS, evidence['Belgian DE/NL net imports']),
    ]):
        market_values = market_frame(i)
        residual = sum(evidence[name] * sign for name, sign in balance_terms.items())
        gap = reported - residual
        source = {'contracts': [NBP_CONTRACT, TTF_CONTRACT], 'fx_sid': FX_SID,
                  'fx_current_previous': [number(market_sources[j].get('fx', float('nan')), 5)
                                          if j < len(market_sources) else None for j in [0, 1]],
                  'ttf_to_p_therm_factor': 100 * .0293} if i == 0 else {
                      'current_sids': market_sources[0].get('ztp', [None] * 4),
                      'previous_sids': market_sources[1].get('ztp', [None] * 4) if len(market_sources) == 2 else None}
        source['quote_dates_current_previous'] = [
            market_sources[j].get('quote_dates', [None, None])[i]
            if j < len(market_sources) else None for j in [0, 1]]
        source['quote_policy'] = ('latest complete NBP/TTF monthly strip with same-session FX'
                                  if i == 0 else 'latest available ZTP quote session; unquoted tenors stay null')
        source['max_lookback_days'] = 31
        source['quote_archive_cutoffs_current_previous'] = [
            market_sources[j].get('quote_archive_cutoffs', [
                f'{day}T{args.cutoff_time.isoformat()}Z' if day else None
                for day in market_sources[j].get('quote_dates', [None, None])])[i]
            if j < len(market_sources) else None for j in [0, 1]]
        flags = []
        for col in ['Current', 'YearAgo', 'Previous']:
            if col == 'Previous' and args.previous_as_of is None:
                continue
            if (gap[col].abs() > 1e-6).any():
                flags.append(f'{col}: unresolved reported-minus-reconstructed imbalance')
        if i == 0:
            flags.append('UK workbook boundary excludes Irish imports and Isle of Man exports; no verified AT adjustment')
        else:
            flags.append('DE/NL country split unallocated; export leg differs from net exports when a month imports')
        hubs[hub] = {
            'price_unit': unit,
            'ea': {'sid': f'price\\{hub}', **pack(evidence[ea_name])},
            'market': {'source': source, 'quarter_aggregation': 'equal_month_mean' if i == 0 else 'direct_quarter_quote',
                       'kind': 'synthetic_exchange_spread' if i == 0 else 'direct_argus_assessment',
                       'role': 'supplementary' if i == 0 else 'market_benchmark',
                       **pack(market_values, yoy=False)},
            'ea_minus_market': {'benchmark_ref': 'market',
                                'role': 'supplementary_exchange_comparison' if i == 0 else 'legacy_argus_comparison',
                                **pack(evidence[ea_name] - market_values, yoy=False)},
            'balance': {'components': list(balance_terms), 'reconstructed_net_imports': pack(residual),
                        'reported_net_imports': pack(reported), 'gap': {
                            **pack(gap), 'year_ago': array(gap.YearAgo)}, 'flags': flags},
        }
        hub_report = hubs[hub]
        fields = metadata.get(ea_name, [])
        models = [provenance(field, vintage_timestamp(args, day)) if field else None
                  for field, day in zip(fields, [args.as_of, args.previous_as_of]) if day]
        hub_report['model_provenance'] = {
            'current': models[0] if models else None, 'previous': models[1] if len(models) == 2 else None,
            'comparison': provenance_change(models[0] if models else {}, models[1] if len(models) == 2 else None)}
        hub_report['forecast_comparison'] = {
            'values_ref': 'ea.values', 'previous_vintage': vintage_timestamp(args, args.previous_as_of) if args.previous_as_of else None,
            'status': 'available' if evidence[ea_name].Previous.notna().all() else 'previous_forecast_unavailable_or_incomplete',
            'cross_model_revision': hub_report['model_provenance']['comparison']['cross_model_revision'],
            'balance_changes_ref': 'physical.*.values[3] and physical.*.contributions[1]'}
        direct = assessments.get(hub, [])
        quoted = []
        for item in direct:
            quoted.append(pd.Series([r['value'] if r is not None else float('nan') for r in item['observations']],
                                    index=evidence[ea_name].index))
        empty = evidence[ea_name].Current * float('nan')
        direct_frame = pd.DataFrame({'Current': quoted[0] if quoted else empty,
                                     'Previous': quoted[1] if len(quoted) == 2 else empty, 'YearAgo': empty})
        hub_report['market_assessments'] = {
            'price_unit': unit, 'current': direct[0] if direct else None,
            'previous': direct[1] if len(direct) == 2 else None,
            'revision': array(direct_frame.Current - direct_frame.Previous),
            'revision_definition': 'market-forward change, distinct from EA forecast revision'}
        hub_report['primary_benchmark'] = 'market_assessments (Argus only; unavailable tenors remain null)'
        hub_report['ea_minus_argus'] = pack(evidence[ea_name] - direct_frame, yoy=False)
        reference = {'value': 1.38 if i == 0 else .30, 'unit': unit,
                     'source': 'Latest published benchmark supplied in November 2026 analyst task',
                     'model_id': None, 'metric': 'rolling error; exact specification unvalidated',
                     'horizon': None, 'window': None, 'published_at': None,
                     'status': 'historical reference only; date and current-model applicability unvalidated',
                     'point_in_time_usable': False}
        hub_report['model_error'] = model_error(fields[0] if fields else {}, models[0] if models and models[0] else {},
                                                unit, vintage_timestamp(args, args.as_of), reference,
                                                workbook_statistic=nbp_error if i == 0 else None)
        hub_report['balance']['reconciliation_status'] = {
            col: 'unavailable' if gap[col].isna().any() else (
                'reconciled' if (gap[col].abs() <= 1e-6).all() else 'residual_adjustment_unresolved')
            for col in ['Current', 'Previous', 'YearAgo']}
        hub_report['balance']['balancing_difference'] = {
            'definition': 'Reconstructed minus reported; opposite sign to gap; diagnostic, not an applied forecast adjustment',
            'values_ref': 'gap.values', 'year_ago_ref': 'gap.year_ago', 'multiplier': -1}
    return {
        'quarter': args.quarter,
        'asof': {'current': vintage_timestamp(args, args.as_of),
                 'previous': vintage_timestamp(args, args.previous_as_of) if args.previous_as_of else None},
        'extraction_started_at': getattr(args, 'extraction_started_at', None),
        'previous_vintage_selection': getattr(args, 'previous_vintage_selection', {'selection': 'explicit' if args.previous_as_of else 'unavailable'}),
        'periods': [*months.strftime('%Y-%m'), args.quarter],
        'value_rows': ['current', 'previous', 'yoy_change', 'revision'],
        'contribution_rows': ['yoy_change', 'revision'],
        'conventions': {'physical_unit': 'bcm', 'physical_quarter': 'sum', 'ea_quarter': 'equal_month_mean',
                        'changes': 'absolute; y/y uses current-vintage prior-year deliveries',
                        'net_flows': 'positive imports; negative exports', 'storage': 'positive withdrawals',
                        'contributions': 'positive raises net import requirement',
                        'market_yoy': 'unavailable for expired delivery contracts; null',
                        'precision': '4 decimals; FX 5; reconciliation checks use unrounded values',
                        'asof_timezone': 'UTC; archive query uses the timestamp without the Z suffix'},
        'sid_prefix': prefix, 'hubs': hubs, 'physical': physical,
        'checks': {name: pack(frame) for name, frame in checks.items()}, 'retrieval_errors': errors,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('quarter', help='Calendar quarter, e.g. 2027Q1')
    parser.add_argument('--as-of', required=True, type=date.fromisoformat)
    parser.add_argument('--previous-as-of', type=date.fromisoformat,
                        help='Override automatic previous reporting-cycle vintage selection')
    parser.add_argument('--json', action='store_true', help='Print compact JSON instead of the readable summary')
    parser.add_argument('--output', help='JSON path inside outputs/basis/; default is a timestamped file')
    parser.add_argument('--cutoff-time', type=time.fromisoformat, default=time(23, 59, 59),
                        help='UTC cutoff for both dates; 00:00:00 matches workbook date-only archives')
    args = parser.parse_args()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    if args.cutoff_time.tzinfo is not None:
        parser.error('cutoff-time must be a UTC clock time without an offset')
    if not re.fullmatch(r'\d{4}Q[1-4]', args.quarter):
        parser.error('quarter must be YYYYQ1 through YYYYQ4')
    if args.as_of > now.date() or (args.previous_as_of and args.previous_as_of >= args.as_of):
        parser.error('as-of must not be future; previous-as-of must be earlier than as-of')
    args.vintage_cutoffs = vintage_cutoffs(args, now)
    args.extraction_started_at = now.isoformat().replace('+00:00', 'Z')
    try:
        output = output_path('basis', f'basis-{args.quarter}-{args.as_of}', args.output)
        if any(output.with_suffix(suffix).exists() for suffix in ['.html', '.csv']):
            raise ValueError('A companion output already exists; choose a new output filename')
    except ValueError as exc:
        parser.error(str(exc))
    load_dotenv(ROOT / '.env' if (ROOT / '.env').exists() else Path.home() / '.env')
    if not all(os.getenv(k) for k in ['SHOOJU_SERVER', 'SHOOJU_USER', 'SHOOJU_KEY']):
        parser.error('Shooju credentials missing: use the existing environment or .env convention')
    conn = shooju.Connection(server=os.environ['SHOOJU_SERVER'], user=os.environ['SHOOJU_USER'],
                             api_key=os.environ['SHOOJU_KEY'])
    args.previous_vintage_selection = {'selection': 'explicit --previous-as-of'}
    if args.previous_as_of is None:
        previous, args.previous_vintage_selection = previous_vintage(
            ROOT / 'outputs' / 'basis', args.quarter, args.vintage_cutoffs[str(args.as_of)], conn,
            [row[1] for row in SERIES[:2]])
        if previous:
            args.previous_as_of = previous.date()
            args.vintage_cutoffs[str(args.previous_as_of)] = previous
    quarter = pd.Period(args.quarter, freq='Q')
    months = pd.date_range(quarter.start_time, periods=3, freq='MS')
    last_year = months - pd.DateOffset(years=1)
    origins = [str(args.as_of)] + ([str(args.previous_as_of)] if args.previous_as_of else [])
    print(f'{args.quarter} | as-of {vintage_timestamp(args, args.as_of)}'
          + (f' | previous {vintage_timestamp(args, args.previous_as_of)}' if len(origins) == 2 else ''))
    print('Flows: monthly bcm summed for quarter; basis: equal-month quarterly mean.')
    print('Changes are absolute in row units; y/y uses prior-year deliveries at the same as-of.')
    failures, evidence, errors, metadata = 0, {}, [], {}
    for name, sid, unit, sign in SERIES + BALANCE_SERIES:
        summaries, baseline, metadata[name] = [], None, []
        for origin in origins:
            cutoff = args.vintage_cutoffs[origin].time().isoformat()
            try:
                values, fields = read(conn, f'sid="{sid}"', origin, last_year[0].date(), quarter.end_time.date(), cutoff)
                if fields.get('frequency') != 'monthly' or fields.get('unit') != unit:
                    raise ValueError('Monthly frequency/unit not verified at this vintage')
                if not values.empty and not (values.index.day == 1).all():
                    raise ValueError('Unexpected monthly observation dates')
                values = values.replace([float('inf'), -float('inf')], float('nan')) * sign
                summaries.append(periods(values, months, unit))
                if origin == origins[0]:
                    baseline = periods(values, last_year, unit).set_axis(summaries[0].index)
                metadata[name].append(fields)
            except Exception as exc:
                print(f'{name}: {origin} unavailable ({type(exc).__name__}); no latest-data fallback.')
                errors.append({'series': name, 'asof': f'{origin}T{cutoff}Z', 'error': type(exc).__name__})
                summaries.append(periods(pd.Series(dtype=float), months, unit))
                metadata[name].append({})
                failures += 1
        if baseline is None:
            baseline = summaries[0] * float('nan')
        evidence[name] = pd.DataFrame({'Current': summaries[0], 'YearAgo': baseline,
                                       'Previous': summaries[1] if len(summaries) == 2 else float('nan')})
        if (name, sid, unit, sign) in SERIES:
            show(name, summaries[0], summaries[1] if len(summaries) == 2 else None, baseline, unit)
    uk_net = evidence['UK continental imports'] - evidence['UK continental exports']
    show('UK net continental imports', uk_net.Current,
         uk_net.Previous if len(origins) == 2 else None, uk_net.YearAgo, 'bcm')
    balance(evidence, 'UK', UK_TERMS, uk_net)
    balance(evidence, 'Belgium (H-cal DE/NL residual)', BE_TERMS, evidence['Belgian DE/NL net imports'])
    print('\nQuarterly balance checks [bcm]:')
    be_export_leg = (-evidence['Belgian DE/NL net imports']).clip(lower=0)
    be_export_leg.loc['Quarter'] = be_export_leg.drop(index='Quarter').sum(min_count=3)
    checks = {
        'UK sector demand minus total': sum(evidence[n] for n in list(UK_TERMS)[:4]) - evidence['UK total demand'],
        'Belgian sector demand minus total': sum(evidence[n] for n in list(BE_TERMS)[:3]) - evidence['Belgian total demand'],
        'UK Irish imports (outside workbook residual)': evidence['UK imports from Ireland'],
        'Belgian DE + NL minus combined (split unresolved)': evidence['Belgian DE net imports (unallocated)']
            + evidence['Belgian NL net imports (unallocated)'] - evidence['Belgian DE/NL net imports'],
        'Belgian monthly-net export leg minus reported exports': be_export_leg - evidence['Belgian exports to DE/NL'],
    }
    print(pd.DataFrame({name: frame.loc['Quarter'] for name, frame in checks.items()}).T.to_string(
        float_format=lambda x: f'{x:.6f}', na_rep='n/a'))
    print('UK residual follows Balance!AH before AT; no verified Shooju AT adjustment. Irish imports are checked separately.')
    print('Belgian positive net imports are inflows; L-cal France/NL are separate from the residual H-cal DE/NL flow.')
    print('Belgian DE/NL forecast split remains unallocated; zeros are not evidence of no physical flows.')
    markets, market_sources = [], []
    for origin in origins:
        cutoff = args.vintage_cutoffs[origin].time().isoformat()
        sources = {}
        try:
            markets.append(market(conn, origin, months, cutoff, sources,
                                  historical_cutoff=args.cutoff_time.isoformat()))
        except Exception as exc:
            print(f'Market curves: {origin} unavailable ({type(exc).__name__}).')
            empty = periods(pd.Series(dtype=float), months, '')
            markets.append((empty, empty.copy()))
            errors.append({'series': 'market curves', 'asof': f'{origin}T{cutoff}Z', 'error': type(exc).__name__})
            failures += 1
        market_sources.append(sources)
    for i, (name, unit) in enumerate([('NBP market basis', 'p/therm'), ('ZTP quoted market basis', 'EUR/MWh')]):
        show(name, markets[0][i], markets[1][i] if len(markets) == 2 else None,
             markets[0][i] * float('nan'), unit)
    print('\nMarket quotes use the latest available session on/before each as-of (31-day maximum lookback).')
    for origin, sources in zip(origins, market_sources):
        print(f"  {origin}: NBP/TTF+FX, ZTP quote dates = {sources.get('quote_dates', [None, None])}")
    print('ZTP Quarter is a direct Argus quote; unquoted months remain n/a (no curve shaping).')
    print('Market y/y unavailable: no comparison to expired contracts or different quote dates.')
    print('Belgian exports displayed positive; DE/NL split excluded because forecast zeros do not reconcile.')
    print('Belgian exports are the export leg of monthly combined net flows, not gross physical exports.')
    assessments = {}
    for hub in ['NBP-TTF', 'ZTP-TTF']:
        assessments[hub] = []
        for origin in origins:
            cutoff = args.vintage_cutoffs[origin].time().isoformat()
            try:
                assessment = argus_assessments(conn, origin, months, cutoff, args.cutoff_time.isoformat(), hub)
            except Exception as exc:
                assessment = {'provider': 'Argus', 'kind': 'direct_assessment', 'observations': [None] * 4,
                              'status': 'retrieval_or_metadata_validation_failed', 'error': type(exc).__name__}
                errors.append({'series': hub + ' Argus', 'asof': f'{origin}T{cutoff}Z', 'error': type(exc).__name__})
                failures += 1
            assessments[hub].append(assessment)
        print(f'{hub} direct Argus current/previous: ' + str([
            [r['value'] if r else None for r in a['observations']] for a in assessments[hub]]))
    nbp_error = nbp_workbook_error(ROOT, vintage_timestamp(args, args.as_of), args.extraction_started_at)
    report = structured_report(args, months, evidence, markets, market_sources, errors, checks,
                               metadata, assessments, nbp_error=nbp_error)
    nbp_error = report['hubs']['NBP-TTF']['model_error']['workbook_statistic']
    if nbp_error['value'] is not None:
        print(f"NBP-TTF workbook trailing 12-month MAE: {nbp_error['value']:.4f} p/therm "
              f"({nbp_error['window_start']} to {nbp_error['window_end']}; fitted regression residuals)")
    else:
        print('NBP-TTF workbook MAE unavailable: ' + '; '.join(nbp_error['reasons']))
    report['data_quality'] = {'source_workbooks': workbook_quality(
                                  ROOT, months, vintage_timestamp(args, args.as_of), args.extraction_started_at),
                              'missing_bilateral_forecasts': {
                                  name: item.get('missing', {}).get('Current', []) for name, item in report['physical'].items()
                                  if 'net imports from' in name and item.get('missing', {}).get('Current')},
                              'flags': ['DE/NL forecast zeros represent an unallocated country split',
                                        'Local workbook assumptions are separate from archived model provenance']}
    paths = write_outputs(report, output)
    print(f'JSON saved: {output}')
    print(f'HTML saved: {paths[1]}')
    print(f'CSV saved: {paths[2]}')
    if args.json:
        return report, 1 if failures else 0
    return 1 if failures else 0


def cli():
    if '--json' in sys.argv and not any(flag in sys.argv for flag in ['-h', '--help']):
        with contextlib.redirect_stdout(io.StringIO()):
            report, status = main()
        print(json.dumps(report, allow_nan=False, separators=(',', ':')))
        return status
    return main()


if __name__ == '__main__':
    raise SystemExit(cli())
