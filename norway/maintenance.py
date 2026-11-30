"""Maintenance evidence, exact model deductions and vintage-safe revision samples.

Unavailability is capacity, not lost production. Field, plant and route series
are alternative overlapping views; this module never adds those views together.
"""
import calendar
from datetime import date, datetime, timedelta, timezone
import math
import re
import statistics
import unicodedata

from openpyxl.utils import get_column_letter

from . import production, sources
from .formulas import addresses, evaluate, references, tree
from .workbooks import cell, now

ORIGINAL = r'gassco\unavailability_fields_processing_plants'
MONTHLY_PREFIX = 'teams\\natural_gas\\EUR\\NO_maintenance_'
DAILY_PREFIX = 'teams\\natural_gas\\EUR\\daily_NO\\NO_maintenance_'
SCHEMA = 'maintenance-conditional-6'
SHEETS = ('maintenance', 'maintenance_asof', 'Y+1 maintenance_additions',
          'seasonal maintenance', 'UpstreamMaintenance', 'tech_cap',
          'Maintenance_charts_edits', 'Outlook_maintenance_chart')

# Physical routing evidence only. This is not a capacity-to-production conversion.
HALTEN_ROUTING = {'assets': ['Åsgard', 'Åsgard B', 'Kårstø'],
    'source_url': 'https://www.equinor.com/news/20250314-gas-to-europe-from-halten-east',
    'published_date': '2025-03-14', 'reviewed_date': '2026-10-19',
    'evidence': 'Halten East uses Åsgard B processing and sends gas onward to Kårstø',
    'production_impact': 'Event overlap and available capacity require verification; no loss inferred'}

DUVA_ROUTING = {'assets': ['Gjøa', 'Gjøa processing', 'FLAGS'],
    'source_url': 'https://factpages.sodir.no/en/field/PageView/OrderedBy/ByDateUpdatedMax/34833026',
    'published_date': '2026-02-20', 'reviewed_date': '2026-10-20',
    'evidence': 'NOD describes Duva processing at Gjøa and gas export through FLAGS. Additional platform capacity supported historical output; current headroom is not confirmed.',
    'production_impact': 'Shared processing and oil-producer performance constrain gas deliverability; no production loss or new gas-blowdown timing inferred'}

FLOW_PROBE_SID = r'ENTSOG\transport_point\NL-TSO-0001\Emden (EPT1) (GTS)\entry\Physical Flow'


def production_impact_assessment(state, evidence, observations, month, as_of, live=False, force=False):
    """Investigate a validated partial-route flow source; do not fit a causal loss factor."""
    probes = []
    if live:
        import pandas as pd
        import shooju
        conn = None
        for sample in evidence.get('historical_additions', {}).get('samples', []):
            period = f"{sample['year']}-{month[5:7]}"
            dates = calendar_dates(period)
            cutoff = sample['outcome_cutoff']
            if cutoff[:10] >= as_of:
                continue
            def load():
                nonlocal conn
                conn = conn or sources.connection()
                query = f'sid="{FLOW_PROBE_SID}"@asof:{cutoff}'
                r = conn.get_series(query,
                    fields=['unit', 'frequency', 'lifecycle_stage', 'timezone', 'description'],
                    df=dates[0], dt=dates[-1] + 'T23:59:59', max_points=-1, serializer=shooju.pd_series)
                fields = r.get('fields', {})
                # get_series returns the exact query prefixed with '$' for archived expressions.
                identity = r.get('series_id', '').lower()
                if identity not in (FLOW_PROBE_SID.lower(), ('$' + query).lower()) or fields.get('frequency') != 'daily' or fields.get('unit') not in ('kWh_d', 'kWh') or fields.get('lifecycle_stage') != 'actual':
                    raise ValueError('Historical partial-route flow identity/units unverified')
                points = {pd.Timestamp(day).isoformat(): float(value) for day, value in r.get('points', {}).items()
                          if pd.notna(value) and production.numeric(float(value))}
                return {'source_sid': FLOW_PROBE_SID, 'fields': fields, 'raw_energy_points': points,
                        'cutoff': cutoff, 'meaning': 'Partial destination energy flow, not aggregate Norwegian production'}
            result = sources.cached_read(state, 'historical', {'reader': 'production-impact-feasibility-1',
                'sid': FLOW_PROBE_SID, 'month': period, 'cutoff': cutoff}, load, force)
            data = result.get('data') or {}
            probes.append({'year': sample['year'], 'available': result['available'],
                'point_count': len(data.get('raw_energy_points', {})), 'source_sid': FLOW_PROBE_SID,
                'source_fields': data.get('fields'), 'cutoff': cutoff,
                'retrieved_at': result['retrieved_at'], 'reason': result.get('reason')})
    return {'method': 'Check paired aggregate production coverage and archived partial-route flows before considering capacity-to-production calibration',
        'historical_aggregate_observation_coverage': observations, 'partial_route_flow_probes': probes,
        'historical_as_of_definition': 'Each flow probe uses the matching historical outcome cutoff; no outcome is used as an origin predictor',
        'capacity_to_production_coefficient': None, 'independent_production_loss_mcm_d': None,
        'calibration_supported': False, 'backtest_supported': False,
        'missing_evidence': ['Verified historical aggregate daily production around the sampled outages',
            'Binding capacity and field/facility utilisation before each event',
            'Overlapping outages, rerouting, gas-day alignment, recoveries and embedded allowance attribution'],
        'conclusion': 'Partial-route energy flows cannot identify aggregate production loss: destinations may rebalance, gas-volume conversion and binding restrictions are not established. No empirical production-loss factor is applied.'}


def outlook_reconciliation(evidence, expectation, diagnostics):
    """Keep capacity exposure, embedded deductions and production-loss assumptions separate."""
    remaining, days = diagnostics['remaining_days'], diagnostics['days_in_month']
    schedule = evidence.get('remaining_scheduled_mean_mcm_d')
    scheduled_days = sum(r['date'] > evidence.get('effective_as_of', diagnostics['data_as_of'])
                         for r in evidence.get('daily_unavailability', []))
    losses = expectation['incremental_loss_transformations']
    volume = sum(loss['lost_volume_mcm'] for loss in losses)
    changed_assets = []
    for field in evidence.get('field_maintenance', []):
        old = field['source_assumption_mcm_d']
        latest = (field.get('latest_operational') or {}).get('monthly_assumption_mcm_d')
        if production.numeric(old) and production.numeric(latest) and old != latest:
            changed_assets.append({'field': field['field'], 'source_assumption_change_mcm_d': latest - old,
                'meaning': 'Monthly source assumption difference; not a verified incremental production loss'})
    return {'embedded_maintenance': 'Reproduced field deductions and manual offsets are in workbook net production. Future event timing and historical allowances are not fully reconciled; not all announced maintenance is verified as embedded.',
        'remaining_scheduled_capacity_mcm_d': schedule,
        'remaining_capacity_full_month_equivalent_mcm_d': schedule * scheduled_days / days if production.numeric(schedule) else None,
        'scheduled_remaining_days': scheduled_days,
        'changed_asset_assumptions': changed_assets, 'incremental_expected_production_loss_mcm_d': None,
        'specified_scenario_remaining_production_loss_mcm_d': volume / remaining if losses and remaining else None,
        'specified_scenario_full_month_production_loss_mcm_d': volume / days if losses else None,
        'additional_unplanned_production_risk': 'Unquantified beyond explicit analyst loss assumptions',
        'production_conversion_status': 'Not established: operating utilisation, workbook timing and overlap reconciliation require evidence'}


def remaining_assessment(evidence, diagnostics):
    """Seasonal net-capacity revision proxy, never an automatic production deduction."""
    history = evidence.get('historical_additions', {})
    remaining, days = diagnostics['remaining_days'], diagnostics['days_in_month']
    supported = bool(remaining and history.get('summary_supported') and
        history.get('as_of_day') == diagnostics['elapsed_days'] and production.numeric(history.get('median')))
    samples = history.get('samples', [])
    values = [s['remaining_month_addition_mcm_d_equivalent'] for s in samples
              if production.numeric(s.get('remaining_month_addition_mcm_d_equivalent'))]
    monthly = history['median'] if supported else None
    return {'method': 'Median net revisions after the same calendar-month review day; prior-year origin and outcome vintages frozen separately',
        'value_type': 'historical unavailable-capacity risk; planned/unplanned split unresolved',
        'sample_count': history.get('sample_count', 0), 'as_of_day': history.get('as_of_day'),
        'supported': supported, 'remaining_days': remaining,
        'additional_capacity_remaining_rate_mcm_d': monthly * days / remaining if supported else None,
        'additional_capacity_full_month_mcm_d': monthly,
        'observed_full_month_range_mcm_d': [min(values), max(values)] if supported and values else None,
        'observed_remaining_rate_range_mcm_d': [min(values) * days / remaining, max(values) * days / remaining] if supported and values else None,
        'additional_unplanned_capacity_mcm_d': None, 'incremental_production_loss_mcm_d': None,
        'known_remaining_capacity_mcm_d': evidence.get('remaining_scheduled_mean_mcm_d'),
        'embedded_allowance_status': 'Y+1 calibration/manual offsets retained in existing field deductions; additional capacity proxy is not deducted from production',
        'limitation': 'Net additions include scheduled changes, cancellations and unplanned outages. Production utilisation, shared-facility overlap and embedded event timing are unverified.',
        'missing_inputs': ['Vintage-verified event attribution', 'Net incremental production-loss conversion after embedded maintenance and shared restrictions'],
        'applied_to_production': False}


def field_events(evidence, field, data_as_of):
    names = [field]
    routing = {'HALTENOST': HALTEN_ROUTING, 'DUVA': DUVA_ROUTING}.get(key(field))
    if routing:
        names += routing['assets']
    events = evidence['events']
    matching = [{**e, 'relationship': 'direct field' if key(e['asset']) == key(field) else 'shared infrastructure'}
        for e in (events.get('data') or {}).get('events', [])
        if key(e['asset']) in {key(n) for n in names} and e['end_inclusive'] > data_as_of]
    return {'matching_events': matching, 'routing_evidence': routing,
        'event_read_available': events['available'], 'coverage_warnings': (events.get('data') or {}).get('warnings', []),
        'interpretation': 'Unavailable capacity only. No event match proves neither availability nor absence of maintenance. Shared restrictions may overlap.'}


def key(value):
    value = str(value).upper().replace('Ø', 'O').replace('Æ', 'AE').replace('Å', 'A')
    return ''.join(c for c in unicodedata.normalize('NFKD', value) if c.isalnum())


def dated_rows(book, sheet, column, month):
    return sorted(int(a[len(column):]) for a, c in book['sheets'].get(sheet, {}).items()
                  if re.fullmatch(column + r'\d+', a) and isinstance(c['value'], str)
                  and c['value'][:10] == month + '-01')


def workbook_sources(book):
    result = {}
    for a, c in book['sheets']['maintenance'].items():
        if re.fullmatch(r'B\d+', a) and isinstance(c['value'], str) and c['value'].startswith('sid='):
            asset = cell(book, 'maintenance', 'A' + a[1:])
            sid = c['value'][4:]
            if sid.startswith(MONTHLY_PREFIX):
                result[key(asset)] = {'asset': asset, 'sid': sid, 'cell': 'maintenance!' + a,
                                      'category': 'processing_facility' if sid.endswith(('Kollsnes', 'Nyhamna', 'Karsto')) else 'field'}
    return result


def manual_component(formula):
    match = re.search(r'([+-])\s*(\d+(?:\.\d+)?)\s*$', formula or '')
    if not match:
        return 0.0, None
    value = float(match[2]) * (-1 if match[1] == '-' else 1)
    return value, match


def model_value(book, address, row, formula_override=None):
    """Reproduce current deduction links, freezing source/calibration/history caches."""
    memo, trace, visiting = {}, {}, set()
    def resolve(sn, a):
        pair = sn, a
        if pair in memo:
            return memo[pair]
        if pair in visiting:
            raise ValueError('Cyclic maintenance dependency')
        f = formula_override if sn == production.SHEET and a == address and formula_override else cell(book, sn, a, True)
        calculate = sn == production.SHEET and a == address
        calculate |= sn == 'Y+1 maintenance_additions' and bool(re.fullmatch(r'E[B-T]\d+', a)) and int(re.search(r'\d+$', a)[0]) >= 5
        if calculate and f:
            visiting.add(pair)
            value = evaluate(tree(f), resolve, sn)
            visiting.remove(pair)
            trace[f'{sn}!{a}'] = {'formula': f, 'recalculated': value,
                                  'cached': cell(book, sn, a), 'boundary': False}
        else:
            value = cell(book, sn, a)
            if sn in ('maintenance', 'Y+1 maintenance_additions') and not isinstance(value, list):
                trace[f'{sn}!{a}'] = {'cached': value, 'formula': f, 'boundary': True}
        memo[pair] = value
        return value
    value = resolve(production.SHEET, address)
    # Keep calibration evidence and selected model links; omit full MATCH lookup arrays.
    relevant = {a: v for a, v in trace.items() if not v['boundary'] or v.get('formula')
                or (production.numeric(v.get('cached')) and not re.match(r'maintenance!A\d+', a))}
    return value, relevant


def field_deductions(book, row, month):
    mappings = workbook_sources(book)
    rows = dated_rows(book, 'maintenance', 'A', month)
    source_row = rows[0] if len(rows) == 1 else None
    source_columns = {key(cell(book, 'maintenance', f'{get_column_letter(i)}26')): get_column_letter(i)
                      for i in range(2, 27) if cell(book, 'maintenance', f'{get_column_letter(i)}26')}
    result = []
    for column in production.field_columns(book, row):
        formula = cell(book, production.SHEET, f'{column}{row}', True) or ''
        match = re.search(r'MAX\((\$?[A-Z]+\$?' + str(row) + r')-(\$?[A-Z]+\$?' + str(row) + r'),0\)', formula)
        if not match:
            continue
        gross_cell, deduction_cell = (s.replace('$', '') for s in match.groups())
        deduction_formula = cell(book, production.SHEET, deduction_cell, True)
        gross = cell(book, production.SHEET, gross_cell)
        effective = cell(book, production.SHEET, deduction_cell)
        net = cell(book, production.SHEET, f'{column}{row}')
        if not all(production.numeric(v) for v in (gross, effective, net)):
            continue
        asset = cell(book, production.SHEET, f'{column}23') or column
        source_match = re.search(r'MATCH\(([A-Z]+)\$23,', deduction_formula or '')
        source_asset = cell(book, production.SHEET, source_match[1] + '23') if source_match else asset
        mapping = mappings.get(key(source_asset), {})
        source_col = source_columns.get(key(source_asset))
        source_address = f'{source_col}{source_row}' if source_col and source_row else None
        source = cell(book, 'maintenance', source_address) if source_address else None
        offset, suffix = manual_component(deduction_formula)
        record = {'field': asset, 'column': column, 'net_cell': f'{production.SHEET}!{column}{row}',
                  'net_formula': formula, 'gross_cell': f'{production.SHEET}!{gross_cell}', 'gross_mcm_d': gross,
                  'deduction_cell': f'{production.SHEET}!{deduction_cell}', 'deduction_formula': deduction_formula,
                  'source_cell': 'maintenance!' + source_address if source_address else None,
                  'source_sid': mapping.get('sid'), 'source_assumption_mcm_d': source,
                  'effective_deduction_mcm_d': effective, 'manual_offset_mcm_d': offset,
                  'model_before_manual_mcm_d': effective - offset, 'net_forecast_mcm_d': net,
                  'net_recalculated_mcm_d': None, 'verified': False, 'source_vintage': None,
                  'source_model_difference_mcm_d': effective - source if production.numeric(source) else None,
                  'capacity_headroom_is_not_adjustment_headroom': True,
                  'latest_operational': None, 'previous_vintage_revision_mcm_d': None,
                  'constraints': 'Gross deliverability and regulatory limits remain cached; no free maintenance headroom inferred'}
        fill = book['sheets'][production.SHEET].get(deduction_cell, {}).get('fill', {})
        record['manual_driver_supported'] = bool(suffix and fill.get('rgb', '').upper() in ('FFFFFF00', '00FFFF00'))
        try:
            recalculated, trace = model_value(book, deduction_cell, row)
            net_recalculated = evaluate(tree(formula), lambda sn, a: recalculated if sn == production.SHEET and a == deduction_cell
                                        else cell(book, sn, a), production.SHEET)
            verified = abs(recalculated - effective) <= 1e-8 and abs(net_recalculated - net) <= 1e-8
            base = production.downstream(book, row)
            field_after = evaluate(tree(formula), lambda sn, a: effective - 1 if sn == production.SHEET and a == deduction_cell
                                   else cell(book, sn, a), production.SHEET)
            after = production.downstream(book, row, {f'{column}{row}': field_after})
            record.update(verified=verified, recalculated_deduction_mcm_d=recalculated,
                          net_recalculated_mcm_d=net_recalculated, evidence=trace,
                          net_sensitivity_for_minus_one_deduction_mcm_d=field_after - net,
                          gassco_sensitivity_for_minus_one_deduction_mcm_d=after[production.forecast_address(book,row)] - base[production.forecast_address(book,row)],
                          verification_scope='current deduction/net/aggregate arithmetic; upstream calibration and deliverability cached')
        except (ValueError, TypeError, IndexError, ZeroDivisionError) as exc:
            record['unverified_reason'] = str(exc)
        result.append(record)
    return result


def normalize(points, fields, *, sign=1, monthly=False):
    """Explicit daily volumes / rates; localised series must have midnight labels."""
    import pandas as pd
    unit, frequency = fields.get('unit'), fields.get('frequency')
    if frequency != ('monthly' if monthly else 'daily') or unit not in ('mcm', 'mcm_d', 'mcm/d', 'bcm'):
        raise ValueError('Unsupported maintenance units/frequency')
    result = {}
    for dt, value in points.items():
        dt = pd.Timestamp(dt)
        if dt.hour not in (0, 1, 2) or dt.minute or dt.second:
            raise ValueError('Daily source label/timezone cannot be normalised unambiguously')
        if monthly and dt.day != 1:
            raise ValueError('Monthly maintenance must be month-start labelled')
        if pd.isna(value) or not math.isfinite(float(value)):
            continue
        factor = 1000 if unit == 'bcm' else 1
        denominator = calendar.monthrange(dt.year, dt.month)[1] if monthly and unit in ('mcm', 'bcm') else 1
        label = dt.date().isoformat()
        if label in result:
            raise ValueError('Duplicate maintenance date')
        result[label] = float(value) * sign * factor / denominator
    return result


def calendar_dates(month):
    first = date.fromisoformat(month + '-01')
    return [(first + timedelta(days=i)).isoformat() for i in range(calendar.monthrange(first.year, first.month)[1])]


def read_series(conn, sid, start, end, cutoff, *, sign=1, monthly=False):
    import shooju
    localize = '' if monthly else '@localize:Europe/Oslo'
    r = conn.get_series(f'sid="{sid}"{localize}@asof:{cutoff}', fields=['unit', 'frequency', 'lifecycle_stage',
                        'source', 'description', 'timezone', 'forecast_start_date'], df=start, dt=end + 'T23:59:59',
                        max_points=-1, serializer=shooju.pd_series)
    fields = r.get('fields', {})
    points = normalize(r.get('points', {}), fields, sign=sign, monthly=monthly)
    outside = len([d for d in points if not start[:10] <= d <= end[:10]])
    points = {d: v for d, v in points.items() if start[:10] <= d <= end[:10]}
    return {'sid': sid, 'points': points, 'units': 'mcm/d', 'source_units': fields.get('unit'),
            'frequency': fields.get('frequency'), 'series_lifecycle': fields.get('lifecycle_stage'),
            'out_of_period_points_excluded': outside,
            'vintage_cutoff': cutoff, 'retrieved_at': now(), 'source': fields.get('source'),
            'conversion': f'source * {sign}; daily mcm is divided by one day, monthly volumes by calendar days; rates unchanged',
            'date_conversion': 'Shooju Europe/Oslo localisation to daily calendar labels' if not monthly else 'month-start labels'}


def quantile(values, fraction):
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    low = int(position)
    return ordered[low] + (ordered[min(low + 1, len(ordered) - 1)] - ordered[low]) * (position - low)


def revision_sample(origin, outcome, month, day):
    dates = calendar_dates(month)
    future = [d for d in dates if int(d[-2:]) > day]
    if not future or any(d not in origin or d not in outcome for d in dates):
        raise ValueError('Incomplete historical month: missing dates are not zero maintenance')
    changes = [outcome[d] - origin[d] for d in future]
    return {'remaining_month_addition_mcm_d_equivalent': sum(changes) / len(dates),
            'origin_realised_capacity_month_equivalent_mcm_d': sum(origin[d] for d in dates if d not in future) / len(dates),
            'origin_announced_remaining_capacity_month_equivalent_mcm_d': sum(origin[d] for d in future) / len(dates),
            'remaining_days_rate_revision_mcm_d': statistics.mean(changes),
            'full_month_revision_mcm_d': statistics.mean(outcome[d] - origin[d] for d in dates),
            'elapsed_days_revision_mcm_d_equivalent': sum(outcome[d] - origin[d] for d in dates if d not in future) / len(dates),
            'origin_month_mean_mcm_d': statistics.mean(origin[d] for d in dates),
            'outcome_month_mean_mcm_d': statistics.mean(outcome[d] for d in dates), 'remaining_days': len(future)}


def event_revisions(origin, outcome, month, day):
    """Attribute only complete frozen event evidence; never label aggregate revisions."""
    if not all(r.get('available') and not (r.get('data') or {}).get('warnings') for r in (origin, outcome)):
        return {'available': False, 'reason': 'Missing or incomplete archived event evidence; aggregate attribution unknown'}
    if not all(r['data'].get('metadata_vintage_verified') is True for r in (origin, outcome)):
        return {'available': False, 'reason': 'Point @asof cutoffs do not establish historical event metadata vintages; classifications unknown'}
    before, after = ({(e['event_id'], e['asset']): e for e in r['data']['events']} for r in (origin, outcome))
    future = [d for d in calendar_dates(month) if int(d[-2:]) > day]
    rows = []
    for identity in sorted(before.keys() | after.keys()):
        a, b = before.get(identity), after.get(identity)
        classifications = {e['classification'] for e in (a, b) if e}
        classification = next(iter(classifications)) if len(classifications) == 1 else 'unknown'
        points = {d: (b or {}).get('daily_unavailable_mcm_d', {}).get(d, 0) -
                     (a or {}).get('daily_unavailable_mcm_d', {}).get(d, 0) for d in future}
        change = sum(points.values()) / len(calendar_dates(month))
        if not any(points.values()):
            continue
        rows.append({'event_id': identity[0], 'asset': identity[1], 'classification': classification,
            'change_type': 'capacity reduction / cancellation' if change < 0 else
                'newly announced unplanned event' if not a and classification == 'unplanned' else
                'planned-maintenance revision' if classification == 'planned' else 'event revision; attribution incomplete',
            'daily_capacity_revision_mcm_d': points, 'full_month_capacity_revision_mcm_d': change,
            'production_loss_mcm_d': None, 'origin_event': a, 'outcome_event': b})
    return {'available': True, 'events': rows,
        'aggregation': 'Per-event capacity changes only; overlapping assets not summed and no production conversion'}


def historical_additions(state, book, month, as_of, force=False):
    report = date.fromisoformat(month + '-01')
    day = min(max((date.fromisoformat(as_of) - report).days + 1, 0), len(calendar_dates(month)))
    years = sorted({int(c['value'][:4]) for a, c in book['sheets']['Y+1 maintenance_additions'].items()
                    if re.fullmatch(r'C\d+', a) and isinstance(c['value'], str)
                    and c['value'][5:7] == month[5:7] and c['value'][:4].isdigit()
                    and int(c['value'][:4]) < min(report.year, int(as_of[:4]))})
    # The sheet's formula history can lag the current year; do not cap source queries at its last row.
    years = list(range(max(min(years, default=report.year - 5), report.year - 5), report.year))
    samples, missing = [], []
    conn = None
    for year in years:
        historical_month = f'{year}-{report.month:02d}'
        dates = calendar_dates(historical_month)
        origin_date = date(year, report.month, min(day, len(dates)))
        origin_cutoff = origin_date.isoformat() + 'T23:59:59'
        outcome_date = date.fromisoformat(dates[-1]) + timedelta(days=7)
        outcome_cutoff = outcome_date.isoformat() + 'T23:59:59'
        if outcome_date.isoformat() >= as_of:
            continue
        def load():
            nonlocal conn
            conn = conn or sources.connection()
            origin = read_series(conn, ORIGINAL, dates[0], dates[-1], origin_cutoff, sign=-1)
            outcome = read_series(conn, ORIGINAL, dates[0], dates[-1], outcome_cutoff, sign=-1)
            calculated = revision_sample(origin['points'], outcome['points'], historical_month, origin_date.day)
            origin_events = events(state, historical_month, origin_cutoff, force, historical=True)
            outcome_events = events(state, historical_month, outcome_cutoff, force, historical=True)
            return {'year': year, **calculated, 'origin_cutoff': origin_cutoff,
                    'outcome_cutoff': outcome_cutoff, 'source_sid': ORIGINAL,
                    'origin_profile_mcm_d': [origin['points'][d] for d in dates],
                    'outcome_profile_mcm_d': [outcome['points'][d] for d in dates],
                    'event_attribution': event_revisions(origin_events, outcome_events, historical_month, origin_date.day),
                    'classification': 'aggregate net additions/revisions; classifications only from separate event evidence', 'retrieved_at': now()}
        result = sources.cached_read(state, 'historical', {'reader': SCHEMA, 'sid': ORIGINAL,
                     'month': historical_month, 'origin': origin_cutoff, 'outcome': outcome_cutoff}, load, force)
        if result['available']:
            sample = dict(result['data'])
            # Older immutable archives retain the origin array: derive the new
            # covariates from that same frozen vintage, without requerying history.
            origin_values = sample.get('origin_profile_mcm_d', [])
            if len(origin_values) == len(dates):
                sample['origin_realised_capacity_month_equivalent_mcm_d'] = sum(origin_values[:origin_date.day]) / len(dates)
                sample['origin_announced_remaining_capacity_month_equivalent_mcm_d'] = sum(origin_values[origin_date.day:]) / len(dates)
            samples.append(sample)
        else:
            missing.append({'year': year, 'reason': result['reason']})
    values = [s['remaining_month_addition_mcm_d_equivalent'] for s in samples]
    supported = len(values) >= 5
    return {'method': 'Same calendar month and review day; origin frozen before remaining days, outcome frozen seven days after month end',
            'conditioning': {'used': ['calendar month', 'review day', 'remaining days'],
                'sample_covariates': ['origin realised unavailable capacity', 'origin announced remaining unavailable capacity'],
                'not_estimated': 'Conditional production losses given realised maintenance and announced work; event metadata vintages and deliverability conversion unverified'},
            'unit': 'mcm/d monthly equivalent', 'as_of_day': day, 'samples': samples, 'missing_years': missing,
            'sample_count': len(values), 'minimum_sample_for_summary': 5, 'summary_supported': supported,
            'classification': 'net unavailability revisions; planned/unplanned attribution unknown',
            'event_attribution': {'available': any(s.get('event_attribution', {}).get('available') for s in samples),
                'reason': 'See per-sample frozen event comparisons. Aggregate revisions remain unclassified; no overlapping event sum or capacity-to-production conversion.'},
            'median': statistics.median(values) if supported else None,
            'p10': quantile(values, .1) if supported else None, 'p90': quantile(values, .9) if supported else None,
            'limitation': 'Empirical five-year same-month sample, not a calibrated confidence interval. Negative revisions retained. '
                          'No forecast input uses later data; outcome is not assumed immutable truth. '
                          'Net revisions cannot by themselves distinguish new unplanned events from revised scheduled outages.'}


def read_many(conn, sids, month, cutoff, monthly=False):
    import shooju
    days = calendar_dates(month)
    ids = {sid.lower(): sid for sid in sids}
    query = 'sid=(' + ','.join('"' + sid + '"' for sid in sids) + ')'
    query += ('' if monthly else '@localize:Europe/Oslo') + '@asof:' + cutoff
    records, warnings = {}, []
    rows = conn.scroll(query, fields=['unit', 'frequency', 'lifecycle_stage', 'source', 'timezone'],
                       df=days[0], dt=days[-1] + 'T23:59:59', max_points=-1, max_series=len(sids) + 1, serializer=shooju.pd_series)
    for r in rows:
        sid = r['series_id'].split('@', 1)[0]
        if sid.lower() not in ids:
            raise ValueError('Unexpected maintenance identifier')
        f = r.get('fields', {})
        try:
            points = normalize(r.get('points', {}), f, sign=-1 if sid.lower() == ORIGINAL.lower() else 1, monthly=monthly)
            outside = len([d for d in points if d[:7] != month])
            points = {d: v for d, v in points.items() if d[:7] == month}
            if outside:
                warnings.append({'sid': sid, 'reason': f'{outside} localised out-of-month points excluded'})
            if not points:
                warnings.append({'sid': sid, 'reason': 'No valid reporting-month points'})
            records[sid.lower()] = {'sid': ids[sid.lower()], 'points': points, 'unit': 'mcm/d',
                'source_unit': f.get('unit'), 'frequency': f.get('frequency'), 'series_lifecycle': f.get('lifecycle_stage'),
                'vintage_cutoff': cutoff, 'retrieved_at': now(), 'available': bool(points),
                'conversion': 'Original signed daily mcm * -1 / one day; model rates unchanged; monthly volumes / calendar days',
                'date_conversion': 'Europe/Oslo localised daily labels' if not monthly else 'month-start labels'}
        except ValueError as exc:
            warnings.append({'sid': sid, 'reason': str(exc)})
    warnings += [{'sid': sid, 'reason': 'No series returned at requested vintage'} for sid in sids if sid.lower() not in records]
    return {'records': records, 'warnings': warnings, 'retrieved_at': now(), 'cutoff': cutoff}


def event_daily(points, fields, month):
    """Gassco event points are hourly rates despite the daily catalogue label.

    Raw Shooju timestamps are UTC. Integrate one-hour intervals into Oslo
    calendar days (23/24/25 hours), treating outside-event hours as zero.
    Do not use this adapter for aggregate daily-volume series.
    """
    import pandas as pd
    if fields.get('unit') not in ('mcm_d', 'mcm/d') or fields.get('timezone') != 'Europe/Oslo':
        raise ValueError('Unverified event unit/timezone')
    values = pd.Series(points, dtype=float).dropna().sort_index()
    if values.empty:
        return {}
    index = pd.DatetimeIndex(values.index)
    if index.tz is None:
        index = index.tz_localize('UTC')
    index = index.tz_convert('Europe/Oslo')
    if index.has_duplicates:
        raise ValueError('Event interval labels are not unique hours')
    if len(index) > 1 and any((b - a).total_seconds() != 3600 for a, b in zip(index, index[1:])):
        raise ValueError('Event has gaps or unsupported interval length')
    totals = {}
    for timestamp, value in zip(index, values):
        if not math.isfinite(value) or value < 0:
            raise ValueError('Invalid unavailable capacity')
        # Events are hourly intervals anchored at their actual start minute.
        # Split an interval crossing local midnight; do not round its start down.
        cursor, end = timestamp, timestamp + pd.Timedelta(hours=1)
        while cursor < end:
            midnight = pd.Timestamp(cursor.date() + timedelta(days=1),tz='Europe/Oslo')
            stop = min(end,midnight)
            label = cursor.date().isoformat()
            if label[:7] == month:
                totals[label] = totals.get(label,0.) + float(value)*(stop-cursor).total_seconds()/3600
            cursor = stop
    result = {}
    for label, total in totals.items():
        start = pd.Timestamp(label, tz='Europe/Oslo')
        end = pd.Timestamp(date.fromisoformat(label) + timedelta(days=1), tz='Europe/Oslo')
        result[label] = total / ((end - start).total_seconds() / 3600)
    return result


def events(state, month, cutoff, force=False, *, historical=False):
    def load():
        import shooju
        conn = sources.connection()
        days = calendar_dates(month)
        query = (r'sid:gassco\past_events source_obj.capacity_type="Unavailable Capacity" '
                 r'NOT source_obj.event_status="Dismissed" NOT source_obj.event_status="Inactive" '
                 r'@asof:' + cutoff)
        rows = list(conn.scroll(query, fields=['unit', 'frequency', 'source_obj', 'source_url', 'timezone'],
                               df=(date.fromisoformat(days[0]) - timedelta(days=1)).isoformat(),
                               dt=days[-1] + 'T23:59:59', max_points=-1, max_series=2000, serializer=shooju.pd_series))
        if len(rows) >= 2000:
            raise ValueError('Event catalogue limit reached; event coverage unverified')
        result, warnings = [], []
        for r in rows:
            f, meta = r.get('fields', {}), r.get('fields', {}).get('source_obj', {})
            if meta.get('capacity_type') != 'Unavailable Capacity' or meta.get('event_status') == 'Dismissed':
                continue
            publication = meta.get('publication_date_time')
            try:
                disclosed = datetime.fromisoformat(publication)
                if disclosed.tzinfo is None or disclosed.astimezone(timezone.utc) > datetime.fromisoformat(cutoff).replace(tzinfo=timezone.utc):
                    raise ValueError('Unverified event vintage')
                points = event_daily(r.get('points', {}), f, month)
            except (TypeError, ValueError):
                warnings.append('Excluded event with unverified disclosure time or date/unit semantics')
                continue
            positive = {d: v for d, v in points.items() if v > 0}
            if not positive:
                continue
            asset, event_id = meta.get('affected_asset_or_unit'), meta.get('event_id')
            if not asset or not event_id:
                warnings.append('Excluded event missing asset or identity')
                continue
            classification = {'Planned': 'planned', 'Unplanned': 'unplanned'}.get(meta.get('type_of_unavailability'), 'unknown')
            result.append({'event_id': event_id, 'asset': asset, 'classification': classification,
                'publication_at': publication, 'revision': meta.get('revision'), 'source_status': meta.get('event_status'),
                'start': min(positive), 'end_inclusive': max(positive), 'daily_unavailable_mcm_d': positive,
                'sid': r['series_id'].split('@')[0], 'source_url': f.get('source_url'),
                'status_as_of': 'upcoming' if min(positive) > cutoff[:10] else 'active' if max(positive) >= cutoff[:10] else 'elapsed',
                'period_scope': 'dates within reporting month, not necessarily the complete event duration'})
        unique = {}
        for event in result:
            identity = event['event_id'], event['asset']
            if identity not in unique or str(event['revision']) > str(unique[identity]['revision']):
                unique[identity] = event
        return {'events': list(unique.values()), 'warnings': warnings,
                'conversion': 'Hourly unavailable rates integrated over Oslo calendar days, including DST; not summed across events',
                'history_attribution': 'Aggregate revision history has no verified event-metadata vintages. New unplanned versus scheduled revisions remains unknown.',
                'metadata_vintage_verified': False,
                'metadata_vintage_limitation': 'Disclosure timestamps are checked; historical revision/classification metadata archival semantics not independently verified',
                'cutoff': cutoff, 'retrieved_at': now(), 'aggregation': 'never summed across assets/facilities'}
    return sources.cached_read(state, 'historical' if historical else 'operational',
        {'reader': SCHEMA, 'kind': 'events', 'month': month,
         'cutoff': cutoff if historical else cutoff[:10]+'T23:59:59'}, load, force)


def archive_events(state, month, cutoff, force=False):
    """Archived catalogue includes elapsed/inactive events, not just active work."""
    def load():
        import shooju
        conn = sources.connection()
        dates = calendar_dates(month)
        rows = list(conn.scroll(r'sid:gassco\past_events source_obj.table="EVENTS - Fields and Processing Plants" '
            r'source_obj.capacity_type="Unavailable Capacity" @asof:' + cutoff,
            fields=['unit', 'frequency', 'source_obj', 'timezone'], df=(date.fromisoformat(dates[0])-timedelta(days=1)).isoformat(),
            dt=dates[-1] + 'T23:59:59', max_points=-1, max_series=8000, serializer=shooju.pd_series))
        if len(rows) >= 8000:
            raise ValueError('Historical catalogue truncated')
        result, warnings = [], []
        for row in rows:
            f = row.get('fields', {})
            meta = f.get('source_obj') or {}
            if meta.get('capacity_type') != 'Unavailable Capacity':
                warnings.append('Unexpected capacity classification')
                continue
            try:
                raw = row.get('points', {})
                if not any(production.numeric(float(v)) and float(v)>0 for _,v in raw.items()):
                    continue
                if meta.get('event_status') == 'Dismissed':
                    continue
                points = event_daily(row.get('points', {}), f, month)
                if not any(points.values()):
                    continue
                stamp = datetime.fromisoformat(meta['publication_date_time'])
                if stamp.tzinfo is None or stamp.astimezone(timezone.utc) > datetime.fromisoformat(cutoff).replace(tzinfo=timezone.utc):
                    raise ValueError('Future event metadata in historical snapshot')
                event = {'event_id': meta['event_id'], 'asset': meta['affected_asset_or_unit'],
                    'revision': int(meta['revision']), 'publication_at': stamp.astimezone(timezone.utc).isoformat(),
                    'classification': {'Planned':'planned', 'Unplanned':'unplanned'}.get(meta.get('type_of_unavailability'), 'unknown'),
                    'source_status': meta.get('event_status'), 'sid': row['series_id'].split('@')[0],
                    'start': min(d for d,v in points.items() if v > 0), 'end_inclusive': max(d for d,v in points.items() if v > 0),
                    'daily_unavailable_mcm_d': points}
                result.append(event)
            except (ValueError, TypeError, KeyError) as exc:
                warnings.append({'event_id':meta.get('event_id'),'reason':str(exc)})
        return {'events': result, 'cutoff': cutoff, 'warnings': warnings, 'row_count':len(rows),
            'catalogue_complete': not warnings, 'metadata_vintage_verified': False,
            'scope': 'Fields and Processing Plants; inactive historical events retained; dismissed events excluded'}
    return sources.cached_read(state, 'historical', {'reader':'event-archive-3','month':month,'cutoff':cutoff}, load, force)


def verify_event_archives(state, month, as_of, force=False):
    """Verify archive semantics independently of a quiet forecast horizon.

    A late-month window may contain no new announcement to probe. Retry once
    from month start, retaining the same complete-catalogue, revision-change
    and metadata-only absence requirements. Forecast sample cutoffs do not move.
    """
    period = f'{int(month[:4])-1}-{month[5:7]}'
    dates = calendar_dates(period)
    origin = f'{period}-{min(int(as_of[-2:]),len(dates)):02}T23:59:59'
    outcome = (date.fromisoformat(dates[-1]) + timedelta(days=7)).isoformat() + 'T23:59:59'
    proof = event_archive_proof(state, period, origin, outcome, force)
    data = proof.get('data') or {}
    if data.get('verified') or origin == period+'-01T23:59:59':
        return proof
    # An actual failed membership probe must remain a failure. Only absence of
    # a suitable example warrants trying the wider, still historical window.
    if not proof['available'] or data.get('new_event_probe') and data.get('revision_changes'):
        return proof
    return event_archive_proof(state, period, period+'-01T23:59:59', outcome, force)


def event_archive_proof(state, period, origin, outcome, force=False):
    """Retain the exact cutoffs and evidence for one archive-semantics probe."""
    def load():
        before, after = archive_events(state,period,origin,force), archive_events(state,period,outcome,force)
        a, b = before.get('data') or {}, after.get('data') or {}
        by_sid = {e['sid']:e for e in a.get('events',[])}
        new = next((e for e in b.get('events',[]) if e['sid'] not in by_sid and e['publication_at'][:10] > origin[:10]), None)
        changed = [e['event_id'] for e in b.get('events',[]) if e['sid'] in by_sid and
            e['revision'] != by_sid[e['sid']]['revision'] and e['publication_at'] != by_sid[e['sid']]['publication_at']]
        absent = False
        if new:
            conn = sources.connection()
            rows = list(conn.scroll(f'sid="{new["sid"]}"@asof:{origin}',fields=['source_obj'],max_points=0,max_series=2))
            absent = not rows
        return {'verified':bool(a.get('catalogue_complete') and b.get('catalogue_complete') and absent and changed),
            'origin_cutoff':origin,'outcome_cutoff':outcome, 'new_event_probe':new,
            'metadata_only_origin_absent':absent,'revision_changes':changed,
            'definition':'Exact metadata-only new-event query is absent before publication; existing event revision/publication metadata changes between vintages.',
            'limitation':'Empirical provider archive check, not proof of exhaustive historical reporting. Per-snapshot completeness and disclosure checks still apply.'}
    return sources.cached_read(state,'historical',{'reader':'event-metadata-proof-3','month':period,'origin':origin,'outcome':outcome},load,force)


def known_event_families(state, cutoff, force=False):
    """Include families known via available/technical capacity or earlier months."""
    def load():
        conn = sources.connection()
        rows = list(conn.scroll(r'sid:gassco\past_events source_obj.table="EVENTS - Fields and Processing Plants" @asof:'+cutoff,
            fields=['source_obj'],max_points=0,max_series=12000))
        if len(rows) >= 12000: raise ValueError('Event-family catalogue truncated')
        families, uncertain, unidentified = set(),set(),0
        for row in rows:
            m = row.get('fields',{}).get('source_obj',{})
            try:
                stamp = datetime.fromisoformat(m['publication_date_time'])
                if stamp.tzinfo is None or stamp.astimezone(timezone.utc) > datetime.fromisoformat(cutoff).replace(tzinfo=timezone.utc):
                    raise ValueError('Unverified metadata disclosure')
                families.add((re.sub(r'-[A-Z]+$','',m['event_id']),m['affected_asset_or_unit']))
            except (ValueError,TypeError,KeyError):
                if m.get('event_id') and m.get('affected_asset_or_unit'):
                    uncertain.add((re.sub(r'-[A-Z]+$','',m['event_id']),m['affected_asset_or_unit']))
                else:
                    unidentified += 1
        return {'families':[list(v) for v in sorted(families)],'complete':not uncertain and not unidentified,
            'uncertain_families':[list(v) for v in sorted(uncertain-families)],'unidentified_records':unidentified,
            'excluded_metadata':len(uncertain)+unidentified,'cutoff':cutoff,'row_count':len(rows),
            'definition':'Any family already in the origin catalogue, across all three capacity types and event dates, is an existing event, including later letter-suffix extensions.'}
    return sources.cached_read(state,'historical',{'reader':'known-event-families-2','cutoff':cutoff},load,force)


def historical_forecast_data(state, month, as_of, remaining, force=False):
    """Collect the five-year seasonal comparison with an identical remaining horizon."""
    from .maintenance_forecast import season, classified_additions
    proof = verify_event_archives(state, month, as_of, force)
    verified = bool((proof.get('data') or {}).get('verified'))
    samples, missing = [], []
    for year in range(int(month[:4])-5, int(month[:4])+1):
        for number in season(int(month[5:7])):
            period = f'{year}-{number:02}'
            dates = calendar_dates(period)
            if not 0 < remaining < len(dates):
                continue
            day = len(dates)-remaining
            origin = f'{period}-{day:02}T23:59:59'
            outcome = (date.fromisoformat(dates[-1])+timedelta(days=7)).isoformat()+'T23:59:59'
            if outcome[:10] >= as_of:
                continue
            def load():
                conn = sources.connection()
                a = read_series(conn, ORIGINAL, dates[0], dates[-1], origin, sign=-1)
                b = read_series(conn, ORIGINAL, dates[0], dates[-1], outcome, sign=-1)
                sample = revision_sample(a['points'], b['points'], period, day)
                before, after = archive_events(state,period,origin,force), archive_events(state,period,outcome,force)
                classified = classified_additions(before.get('data') or {},after.get('data') or {},period,day,False)
                return {'month':period,'year':year,'review_date':origin[:10],'origin_cutoff':origin,'outcome_cutoff':outcome,
                    'remaining_days':remaining,'complete':True,**sample,
                    'classification': classified, 'new_unplanned_remaining_mcm_d': classified['lower_remaining_mcm_d'],
                    'new_unplanned_upper_remaining_mcm_d': classified['upper_remaining_mcm_d'],
                    'source_sid':ORIGINAL,'retrieved_at':now(),
                    'origin_profile_mcm_d':[a['points'][d] for d in dates], 'outcome_profile_mcm_d':[b['points'][d] for d in dates]}
            # Raw rates do not change when an archive proof becomes available.
            # Replay either legacy identity before fetching; attribution always
            # follows the current proof below, never a saved classification.
            identity = {'reader':'seasonal-forecast-sample-3','month':period,'origin':origin,'outcome':outcome,'metadata_verified':False}
            with sources.read_policy(False):
                result = sources.cached_read(state,'historical',identity,load)
                if not result['available']:
                    result = sources.cached_read(state,'historical',{**identity,'metadata_verified':True},load)
            if force or not result['available']:
                result = sources.cached_read(state,'historical',identity,load,force)
            if result['available']:
                # Derived attribution follows the current algorithm; immutable raw
                # snapshots remain the same. Replaying never rewrites a source cache.
                before,after = archive_events(state,period,origin),archive_events(state,period,outcome)
                inventory = known_event_families(state,origin,force)
                metadata = inventory.get('data') or {}
                a = {**(before.get('data') or {}),'known_families':metadata.get('families',[]),
                    'uncertain_families':metadata.get('uncertain_families',[])}
                attribution = classified_additions(a,after.get('data') or {},period,day,
                    verified and inventory['available'] and not metadata.get('unidentified_records',1))
                samples.append({**result['data'],'classification':attribution,
                    'new_unplanned_remaining_mcm_d':attribution['lower_remaining_mcm_d'],
                    'new_unplanned_upper_remaining_mcm_d':attribution['upper_remaining_mcm_d'],
                    'event_family_inventory':{'identity':inventory.get('identity'),'retrieved_at':inventory.get('retrieved_at'),
                        'complete':(inventory.get('data') or {}).get('complete'),
                        'uncertain_family_count':len(metadata.get('uncertain_families',[])),
                        'family_count':len((inventory.get('data') or {}).get('families',[]))}})
            else:
                missing.append({'month':period,'reason':result['reason']})
    return {'samples':samples,'missing':missing,'archive_verification':proof,
        'conditioning':'Same calendar season, five prior years plus completed current-year seasonal months, exactly matching remaining calendar days',
        'production_conversion':'Not applied; no unavailable capacity is confirmed lost production'}


def aggregate_delivery_study(state, samples, month, force=False):
    """Check actual aggregate deliveries, not nominations or a partial energy route."""
    probes = []
    import shooju
    conn = None
    for sample in samples:
        if sample['month'][5:7] != month[5:7]: continue
        period,cutoff = sample['month'],sample['outcome_cutoff']
        for sid in (r'gassco\Aggregated_Entry_Flow',r'gassco\Aggregated_Exit_Flow'):
            def load():
                nonlocal conn
                conn = conn or sources.connection()
                r = conn.get_series(f'sid="{sid}"@asof:{cutoff}',fields=['unit','frequency','description','lifecycle_stage'],
                    df=period+'-01',dt=calendar_dates(period)[-1]+'T23:59:59',max_points=-1,serializer=shooju.pd_series)
                fields = r.get('fields',{})
                points = {str(d):float(v) for d,v in r.get('points',{}).items() if production.numeric(float(v))}
                return {'sid':sid,'fields':fields,'points':points,
                    'definition_verified':fields.get('frequency')=='intraday' and fields.get('unit')=='mcm' and fields.get('lifecycle_stage')=='actual' and 'mcm/d' in fields.get('description','')}
            r = sources.cached_read(state,'historical',{'reader':'aggregate-flow-study-1','sid':sid,'month':period,'cutoff':cutoff},load,force)
            data = r.get('data') or {}
            probes.append({'month':period,'sid':sid,'cutoff':cutoff,'available':r['available'],
                'point_count':len(data.get('points',{})),'fields':data.get('fields'),
                'definition_verified':data.get('definition_verified',False),'retrieved_at':r['retrieved_at']})
    presence = []
    for sid in (r'gassco\Aggregated_Entry_Flow',r'gassco\Aggregated_Exit_Flow'):
        def load_presence():
            nonlocal conn
            conn = conn or sources.connection()
            r=conn.get_series(f'sid="{sid}"',fields=['unit','frequency','description','lifecycle_stage'],
                df=f'{int(month[:4])-5}-01-01',dt=month+'-01',max_points=5)
            return {'fields':r.get('fields'), 'point_count':len(r.get('points',[])),
                'purpose':'Current-vintage presence check only, up to five points; not a historical predictor or calibrated production-loss sample'}
        check=sources.cached_read(state,'operational',{'reader':'aggregate-flow-presence-1','sid':sid,'month':month},load_presence,force)
        presence.append({'sid':sid,'available':check['available'],'retrieved_at':check['retrieved_at'],**(check.get('data') or {})})
    return {'probes':probes,'current_vintage_presence':presence,'production_loss_coefficient':None,'independent_production_loss_mcm_d':None,
        'usable_observations':sum(r['point_count'] for r in probes if r['definition_verified']),
        'conclusion':'Aggregate delivery series were queried at historical outcome cutoffs. Empty histories cannot calibrate losses. Even populated flows require gas-day alignment, binding capacity, rerouting and event-level controls before a production-impact estimate is defensible.'}


def inspect_workbook(book, month):
    summaries = []
    for sn in SHEETS:
        cells = book['sheets'].get(sn, {})
        definitions = [{'cell': f'{sn}!{a}', 'expression': c['formula'] or c['value']}
                       for a, c in cells.items() if int(re.search(r'\d+$', a)[0]) <= 5
                       and isinstance(c['formula'] or c['value'], str)
                       and any(x in (c['formula'] or c['value']) for x in ('sid=', '@asof:', 'FILTER('))]
        summaries.append({'sheet': sn, 'inspected': bool(cells), 'source_definitions': definitions[:8]})
    return {'sheets': summaries,
        'ignored_static_filters': {'UpstreamMaintenance': ['I2', 'I3'], 'Y+1 maintenance_additions': ['EB2'],
                                  'maintenance_asof': 'fixed 2025-06-30 baseline'},
        'historical_error_caveat': 'Y+1 tab mixes bias signs and IFERROR(...,0) for missing archives. Those zero caches are not valid historical samples.',
        'month_ahead_calibration_is_not_day_of_month_distribution': True,
        'calibration_usage': 'Existing Y+1 uplift remains in the workbook deduction; new remaining-month uncertainty is shown separately, never added twice'}


def analyse(state, book, row, month, as_of, live=False, force=False):
    fields = field_deductions(book, row, month)
    mappings = workbook_sources(book)
    unsupported = [{'field': cell(book, production.SHEET, f'{c}23'), 'cell': f'{production.SHEET}!{c}{row}',
                    'formula': cell(book, production.SHEET, f'{c}{row}', True),
                    'source_sid': mappings[key(cell(book, production.SHEET, f'{c}23'))]['sid'],
                    'effective_deduction_mcm_d': None,
                    'reason': 'No independently reproduced explicit maintenance deduction; upstream regression/calibration may include it'}
                   for c in production.field_columns(book, row)
                   if key(cell(book, production.SHEET, f'{c}23')) in mappings and not any(f['column'] == c for f in fields)]
    dates = calendar_dates(month)
    warnings = ['Capacity unavailability does not equal lost production.',
                'Field, facility and upstream-route series overlap and must not be summed.',
                'The source aggregate overlap methodology is not independently verified; its revisions are not incremental supply losses.',
                'Existing historical uplift and manual offsets are already included in effective model deductions.']
    warnings += [f"{u['field']}: maintenance effect through upstream calculation unverified" for u in unsupported]
    records, previous = {}, {}
    evidence = []
    event_result = {'available': False, 'reason': 'Live source reads disabled', 'data': None}
    history_result = {'summary_supported': False, 'samples': [], 'sample_count': 0, 'median': None, 'p10': None, 'p90': None,
                      'limitation': 'Live historical as-of reads disabled; no cached workbook error zeros substituted'}
    cutoff = (min(as_of + 'T23:59:59', datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S'))
              if sources.network_allowed() else as_of+'T23:59:59')
    effective_as_of = min(as_of, cutoff[:10])
    if effective_as_of != as_of:
        warnings.append('Requested as-of is in the future; observation labels limited to retrieval date')
    if live:
        monthly_ids = [m['sid'] for m in mappings.values()]
        upstream = [c['value'][4:] for a, c in book['sheets']['UpstreamMaintenance'].items()
                    if re.fullmatch(r'A[1-5]', a) and isinstance(c['value'], str) and c['value'].startswith('sid=')]
        daily_ids = [ORIGINAL] + [DAILY_PREFIX + sid[len(MONTHLY_PREFIX):] for sid in monthly_ids] + upstream
        prior_cutoff = (date.fromisoformat(effective_as_of) - timedelta(days=1)).isoformat() + 'T23:59:59'
        conn = None
        for kind, ids, vintage, monthly in [('monthly', monthly_ids, cutoff, True),
                ('daily', daily_ids, cutoff, False), ('previous_monthly', monthly_ids, prior_cutoff, True)]:
            def load():
                nonlocal conn
                conn = conn or sources.connection()
                return read_many(conn, ids, month, vintage, monthly)
            cached = sources.cached_read(state, 'operational', {'reader': SCHEMA, 'kind': kind, 'month': month,
                        'as_of_day': vintage[:10]}, load, force)
            evidence.append({k: v for k, v in cached.items() if k != 'data'})
            if cached['available']:
                if kind == 'previous_monthly':
                    previous = cached['data']['records']
                else:
                    records.update(cached['data']['records'])
                warnings += [w['sid'] + ': ' + w['reason'] for w in cached['data']['warnings']]
            else:
                warnings.append(f'{kind} maintenance unavailable: {cached["reason"]}; no stale fallback used')
        event_result = events(state, month, cutoff, force)
        history_result = historical_additions(state, book, month, effective_as_of, force)
        if not event_result['available']:
            warnings.append('Event details unavailable; daily totals do not identify individual outages')
        elif event_result['data']['warnings']:
            warnings.append(f"{len(event_result['data']['warnings'])} events excluded for unverified dates/units/disclosures; event coverage incomplete")
    else:
        warnings.append('Maintenance update unavailable; workbook assumptions are retained')
    for field in fields:
        sid = field.get('source_sid')
        current = records.get((sid or '').lower())
        prior = previous.get((sid or '').lower())
        if current:
            rate = current['points'].get(month + '-01')
            field['latest_operational'] = {'monthly_assumption_mcm_d': rate, 'sid': sid,
                'vintage_cutoff': current['vintage_cutoff'], 'retrieved_at': current['retrieved_at'],
                'meaning': 'EA maintenance model forecast, not measured production loss',
                'revision_basis': 'Same reporting month compared with previous calendar-day source vintage'}
            old = prior['points'].get(month + '-01') if prior else None
            if production.numeric(rate) and production.numeric(old):
                field['previous_vintage_revision_mcm_d'] = rate - old
                field['previous_vintage_cutoff'] = prior['vintage_cutoff']
        relevant_events = (event_result.get('data') or {}).get('events', [])
        field['event_evidence'] = [e['event_id'] for e in relevant_events if key(e['asset']) == key(field['field'])]
        field['technical_constraints'] = []
        for ref in references(tree(field['net_formula'])):
            sn, cells = addresses(ref, production.SHEET)
            if sn == 'tech_cap':
                for group in cells:
                    for a in group:
                        field['technical_constraints'].append({'cell': f'{sn}!{a}', 'cached_mcm_d': cell(book, sn, a),
                            'formula': cell(book, sn, a, True), 'independently_verified': False})
    original = records.get(ORIGINAL.lower())
    daily = [{'date': d, 'unavailability_mcm_d': original['points'].get(d) if original else None,
              'stage': 'source observation' if d <= effective_as_of else 'known future schedule',
              'classification': 'unknown', 'production_loss_mcm_d': None} for d in dates]
    complete = bool(original and all(d in original['points'] for d in dates))
    scheduled_mean = statistics.mean(original['points'][d] for d in dates) if complete else None
    future = [d for d in dates if d > effective_as_of]
    future_complete = bool(original and future and all(d in original['points'] for d in future))
    scenarios = [{'label': 'No further revision', 'month_mean_unavailability_mcm_d': scheduled_mean,
                  'incremental_production_loss_assumed_mcm_d': None}]
    if complete and history_result['summary_supported']:
        for label, value in [('Lower revision', history_result['p10']), ('Median net revision', history_result['median']),
                             ('Upper revision', history_result['p90'])]:
            scenarios.append({'label': label, 'month_mean_unavailability_mcm_d': scheduled_mean + value,
                              'incremental_unavailability_mcm_d': value, 'incremental_production_loss_assumed_mcm_d': None})
    if history_result['samples'] and not history_result['summary_supported']:
        warnings.append('Historical sample too small for a central maintenance revision estimate; inspect individual observations')
    # Dependencies are discovered from model source references, not inferred from asset size.
    dependencies = []
    for f in fields:
        dependencies.append({'field': f['field'], 'maintenance_source_sid': f['source_sid'],
            'processing_facility': 'Nyhamna' if key(f['field']) in ('ORMENLANGE', 'DVALIN', 'AASTAHANSTEEN') else None,
            'link_evidence': 'https://www.shell.no/var-virksomhet/drift-og-prosjekter/nyhamna.html' if key(f['field']) in ('ORMENLANGE', 'DVALIN', 'AASTAHANSTEEN') else 'facility routing not established by these workbook formulas',
            'overlap_resolution': 'No cross-asset sums or independent plant losses applied'})
    return {'schema_version': SCHEMA, 'reporting_month': month, 'as_of': as_of, 'effective_as_of': effective_as_of,
        'requested_vintage_cutoff': cutoff,
        'workbook_evidence': inspect_workbook(book, month), 'field_maintenance': fields,
        'unsupported_model_paths': unsupported,
        'embedded_monthly_assumptions': [{'asset': m['asset'], 'sid': m['sid'], 'sid_definition_cell': m['cell'],
            'assumption_cell': f'maintenance!{get_column_letter(i)}{r}',
            'cached_mcm_d': cell(book, 'maintenance', f'{get_column_letter(i)}{r}')}
            for r in dated_rows(book, 'maintenance', 'A', month) for i in range(2, 27)
            for m in [mappings.get(key(cell(book, 'maintenance', f'{get_column_letter(i)}26')))] if m],
        'sources': [{k: v for k, v in r.items() if k != 'points'} for r in records.values()], 'retrieval_evidence': evidence,
        'daily_unavailability': daily, 'daily_model_profiles': [{'sid': r['sid'], 'profile_mcm_d': [r['points'].get(d) for d in dates]}
            for r in records.values() if r['frequency'] == 'daily' and r['sid'] != ORIGINAL],
        'remaining_scheduled_mean_mcm_d': statistics.mean(original['points'][d] for d in future) if future_complete else None,
        'scheduled_month_mean_mcm_d': scheduled_mean, 'events': event_result, 'historical_additions': history_result,
        'month_end_alternatives': scenarios, 'dependencies': dependencies, 'warnings': warnings,
        'overlap_groups': [{'facility': 'Nyhamna', 'fields': [d['field'] for d in dependencies if d['processing_facility'] == 'Nyhamna'],
                            'handling': 'Shared interruption possible; no field-plus-facility or route sums permitted'}],
        'additional_maintenance_applied_mcm_d': 0,
        'saved_operational_data_available':complete,
        'known_future_schedule_complete':future_complete,
        'fresh_operational_data_available':complete and not any(r.get('frozen_replay') for r in evidence),
        'historical_unplanned_expectation': None,
        'unplanned_limitation': 'Event classifications shown when disclosed; no unplanned allocation is imputed from aggregate revisions'}
