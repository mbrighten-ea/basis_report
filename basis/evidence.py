"""Dated source evidence for Basis; no price model or forecast calculations."""
from datetime import date, datetime, timedelta
import json
import math
import re

import pandas as pd
import shooju


def previous_vintage(folder, quarter, current, conn, price_sids):
    """Prefer an actual retained report cutoff from the preceding reporting cycle."""
    cycle_start = current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    candidates, skipped = [], []
    for path in folder.glob('*.json'):
        try:
            report = json.loads(path.read_text(encoding='utf-8'))
            report_quarter = report.get('quarter', '')
            if not re.fullmatch(r'\d{4}Q[1-4]', report_quarter):
                continue
            months = pd.date_range(pd.Period(report_quarter, freq='Q').start_time, periods=3, freq='MS')
            if report.get('periods') != [*months.strftime('%Y-%m'), report_quarter]:
                continue
            stamp = datetime.fromisoformat(report['asof']['current'].replace('Z', '+00:00'))
            if stamp.tzinfo is None or not stamp < cycle_start:
                continue
            if not all(report['hubs'][hub]['price_unit'] == unit
                       and report['hubs'][hub]['ea']['sid'] == 'price\\' + hub
                       and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                               for v in report['hubs'][hub]['ea']['values'][0])
                       and len(report['hubs'][hub]['ea']['values'][0]) == 4
                       for hub, unit in [('NBP-TTF', 'p/therm'), ('ZTP-TTF', 'EUR/MWh')]):
                continue
            candidates.append((stamp, path.name, report_quarter))
        except (ValueError, KeyError, TypeError, IndexError, OSError):
            skipped.append(path.name)
    if candidates:
        stamp, filename, report_quarter = max(candidates)
        return stamp, {'selection': 'latest retained report before current reporting month',
                       'report_file': filename, 'report_quarter': report_quarter,
                       'comparison_quarter': quarter,
                       'scope': 'Retained cutoff only; requested delivery periods re-read from Shooju',
                       'skipped_files': skipped}
    # Some feeds do not retain reported dates. Never invent a publication date.
    dates, errors = [], []
    for sid in price_sids:
        try:
            dates.append({pd.Timestamp(d).tz_localize('UTC').to_pydatetime()
                          if pd.Timestamp(d).tzinfo is None else pd.Timestamp(d).to_pydatetime()
                          for d in conn.get_reported_dates(series_query=f'sid="{sid}"',
                              df=cycle_start - timedelta(days=370), dt=cycle_start - timedelta(microseconds=1))})
        except Exception as exc:
            dates.append(set())
            errors.append({'sid': sid, 'error': type(exc).__name__})
    common = set.intersection(*dates) if dates else set()
    common = {d for d in common if d < cycle_start}
    if common:
        return max(common), {'selection': 'latest common Shooju reported timestamp before current reporting month',
                             'publication_status': 'archive timestamp; publication not established', 'errors': errors}
    return None, {'selection': 'unavailable', 'reason': 'No comparable retained report or common reported timestamp',
                  'errors': errors, 'skipped_files': skipped}


def provenance(fields, archive_cutoff):
    def present(key):
        value = fields.get(key)
        return value.strip() or None if isinstance(value, str) else value

    source_file = present('source_file')
    return {
        'archive_cutoff': archive_cutoff,
        'provider': present('source'), 'forecast_source': source_file,
        'model_id': present('source_model') or present('model_id') or present('model_name'),
        'model_version': present('model_version'), 'model_specification': present('model_specification'),
        'model_run_at': present('model_run_at'), 'published_at': present('published_at'),
        'forecast_start_date': present('forecast_start_date'),
        'training_evaluation': {k: v for k, v in fields.items()
                                if k.startswith(('training_', 'evaluation_'))},
        'documentation': list(dict.fromkeys(v for v in [source_file, present('documentation_url'),
                                  present('repository_url')] if isinstance(v, str) and v.startswith('https://'))),
    }


def provenance_change(current, previous):
    if not previous or not current:
        return {'status': 'provenance_comparison_unavailable', 'changed_fields': [], 'cross_model_revision': None}
    keys = ['provider', 'forecast_source', 'model_id', 'model_version', 'model_specification']
    changes = [k for k in keys if current.get(k) != previous.get(k) and (current.get(k) or previous.get(k))]
    known = any(current.get(k) and previous.get(k) for k in keys)
    return {'status': 'changed' if changes else ('no_observed_change' if known else 'identity_unavailable'),
            'changed_fields': changes, 'cross_model_revision': True if changes else (False if known else None),
            'attribution': 'Numerical archive difference; model change prevents sole attribution to physical fundamentals'
                           if changes else 'Numerical archive difference; driver attribution not performed'}


def model_error(fields, model, unit, cutoff, historical_reference, workbook_statistic=None):
    """Distinguish validated source errors from the analyst-selected workbook MAE."""
    candidate = fields.get('rolling_model_error')
    reasons = []
    if not isinstance(candidate, dict):
        candidate = None
        reasons.append('No approved rolling_model_error record in source metadata')
    else:
        required = ['model_id', 'metric', 'horizon', 'window_start', 'window_end', 'unit', 'published_at']
        reasons.extend('Missing ' + k for k in required if not candidate.get(k))
        value = candidate.get('value')
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value < 0:
            reasons.append('Invalid error value')
        if not model.get('model_id') or candidate.get('model_id') != model['model_id']:
            reasons.append('Error model identity does not match forecast model')
        if model.get('model_version') and candidate.get('model_version') != model['model_version']:
            reasons.append('Error model version does not match forecast model')
        if candidate.get('unit') != unit:
            reasons.append('Error unit does not match forecast unit')
        if candidate.get('approved') is not True or candidate.get('rolling') is not True:
            reasons.append('Rolling measure and approval not established')
        try:
            publication = pd.Timestamp(candidate['published_at'])
            window_start = pd.Timestamp(candidate['window_start'])
            window_end = pd.Timestamp(candidate['window_end'])
            if pd.isna(publication) or publication.tzinfo is None or publication > pd.Timestamp(cutoff):
                reasons.append('Error publication is undated or beyond archive cutoff')
            if (pd.isna(window_start) or pd.isna(window_end) or window_start > window_end
                    or window_end.date() > publication.date()):
                reasons.append('Invalid evaluation window')
        except (ValueError, KeyError, TypeError):
            reasons.append('Error publication/window dates unavailable')
    if candidate is not None and isinstance(candidate.get('value'), float) and not math.isfinite(candidate['value']):
        candidate = {**candidate, 'value': None}  # Keep invalid metadata JSON-safe without inventing a statistic.
    result = {'status': 'validated' if not reasons else 'current_validation_outstanding',
            'current': candidate if not reasons else None,
            'unvalidated_source_statistic': candidate if reasons else None,
            'reasons': reasons, 'historical_published_reference': historical_reference,
            'classification': None}
    if workbook_statistic is not None:
        # The analyst explicitly chose the workbook residual MAE for NBP. Keep
        # that reporting choice distinct from validated forecast-error metadata.
        result['source_metadata_validation'] = {
            'status': result['status'], 'current': result['current'], 'reasons': reasons}
        workbook_statistic = {**workbook_statistic, 'reasons': list(workbook_statistic['reasons'])}
        if (workbook_statistic['status'] == 'available'
                and (workbook_statistic.get('forecast_source') != model.get('forecast_source')
                     or not model.get('forecast_source'))):
            workbook_statistic.update(status='unavailable', value=None)
            workbook_statistic['reasons'].append('Workbook upload source does not match current forecast source metadata')
        result.update(status='user_specified_workbook_mae' if workbook_statistic['status'] == 'available'
                      else 'workbook_mae_unavailable',
                      current=workbook_statistic if workbook_statistic['status'] == 'available' else None,
                      reasons=workbook_statistic['reasons'], workbook_statistic=workbook_statistic)
    return result


# Family discovery is restricted to verified Argus month/quarter midpoint products.
# These rolling SIDs are never mapped to delivery months by their numeric suffix.
ARGUS_CODES = {'NBP-TTF': ('25095', '25096', 'p_therm'),
               'ZTP-TTF': ('11073', '11079', 'eur_MWh')}


def argus_on_date(conn, day, months, cutoff, hub):
    month_code, quarter_code, unit = ARGUS_CODES[hub]
    query = '(' + ' OR '.join(f'sid:Argus\\Prices\\{code}*' for code in [month_code, quarter_code]) + ')'
    records = [None] * 4
    for row in conn.scroll(query + f'@asof:{day}T{cutoff}', fields=['*'], df=day, dt=day,
                           max_points=-1, serializer=shooju.pd_series):
        fields, points = row.get('fields', {}), row.get('points', pd.Series(dtype=float))
        if points.empty:
            continue
        sid = row['series_id'].split('@')[0]
        if not sid.endswith('\\8'):
            continue  # Bid/ask products are not the midpoint benchmark.
        code = fields.get('code_id')
        kind = 'month' if code == month_code else 'quarter'
        product = f'Natural gas {hub} {"p/th" if hub == "NBP-TTF" else "Eur/MWh"} basis {kind}'
        if (code not in [month_code, quarter_code] or fields.get('source') != 'Argus'
                or fields.get('unit') != unit or fields.get('product') != product
                or fields.get('pricetype') != 'midpoint' or fields.get('timestamp') != 'London close'
                or not re.fullmatch(rf'Argus\\Prices\\{code}\d+\\8', sid)):
            raise ValueError('Argus product, midpoint, session or units not verified')
        contract = fields.get('contract_obj', {})
        year, period = int(contract['forward_year']), int(contract['forward_period'])
        if not 1 <= period <= (12 if kind == 'month' else 4):
            raise ValueError('Invalid Argus delivery period')
        delivery = pd.Timestamp(year=year, month=period, day=1) if kind == 'month' else None
        index = months.get_loc(delivery) if delivery in months else (
            3 if kind == 'quarter' and year == months[0].year and period == months[0].quarter else None)
        if index is None:
            continue
        if points.index.has_duplicates or any(pd.Timestamp(d).date().isoformat() != day for d in points.index):
            raise ValueError('Argus observations outside requested session or duplicated')
        value = float(points.iloc[-1])
        if not math.isfinite(value):
            continue
        record = {'value': value, 'sid': sid, 'argus_id': fields.get('quote_id'),
                  'instrument': product, 'contract': f'{year}-{period:02}' if kind == 'month' else f'{year}Q{period}'}
        if records[index] is not None and records[index] != record:
            raise ValueError('Ambiguous Argus assessments for delivery period')
        records[index] = record
    return records


def argus_assessments(conn, origin, months, cutoff, historical_cutoff, hub):
    for lag in range(32):
        day = (date.fromisoformat(origin) - timedelta(days=lag)).isoformat()
        clock = cutoff if lag == 0 else historical_cutoff
        records = argus_on_date(conn, day, months, clock, hub)
        if any(r is not None for r in records):
            return {'provider': 'Argus', 'kind': 'direct_assessment', 'assessment_date': day,
                    'archive_cutoff': f'{day}T{clock}Z', 'session': 'London close', 'price_type': 'midpoint',
                    'quarter_aggregation': 'direct_quarter_quote', 'observations': records}
    return {'provider': 'Argus', 'kind': 'direct_assessment', 'assessment_date': None,
            'archive_cutoff': None, 'quarter_aggregation': 'direct_quarter_quote', 'observations': [None] * 4,
            'status': 'unavailable within 31 calendar days; no synthetic substitution'}
