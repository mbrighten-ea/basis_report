"""SID evidence and optional read-only disk-cached Shooju retrieval."""
from datetime import datetime, timezone
import hashlib
import json
import os
import re

from .workbooks import now, state_path, write_json
from . import performance

TTLS = {'operational': 1800, 'prices': 1800, 'metadata': 86400, 'historical': None}


def registry(books):
    entries = {}
    calls, expressions = [], []
    for role, book in books.items():
        for sn, cells in book['sheets'].items():
            for address, c in cells.items():
                for text in [c['formula'], c['value']]:
                    if not isinstance(text, str):
                        continue
                    if text == c['value'] and text.startswith('=') and c['formula'] is None:
                        expressions.append({'workbook': role, 'cell': f'{sn}!{address}', 'source_expression': text})
                    if text == c['formula'] and re.search(r'SJ(?:Write|Query)\s*\(', text, re.I):
                        calls.append({'workbook': role, 'cell': f'{sn}!{address}', 'formula': text,
                                      'operation': 'submission_text_only' if 'sjwrite' in text.lower() else 'read_text_only'})
                    if text == c['value'] and not text.lower().startswith(('=', 'sid=')):
                        continue  # Error/status strings are not source definitions or executable workbook functions.
                    # Full {{sid=...}} expressions can contain spaces in identifiers.
                    ids = re.findall(r'\{\{sid[=:]([^}@]+)', text, re.I)
                    if text.lower().startswith('sid='):
                        ids.append(text[4:].split('@', 1)[0])
                    for sid in ids:
                        sid = sid.strip()
                        if sid.startswith('"') and sid.endswith('"'):
                            sid = sid[1:-1]
                        if not sid:
                            continue
                        entry = entries.setdefault(sid.lower(), {'identifier': sid, 'references': [],
                                  'identifier_kind': 'query_expression' if any(x in sid for x in ('*', '"', '\n')) else 'exact_sid',
                                  'metadata_validation': 'unverified; workbook text is identity evidence only',
                                  'frequency': None, 'units': None, 'lifecycle': None,
                                  'conversion': None, 'source_vintage': None})
                        direction = 'output_identifier' if sn == 'SJ upload' or (
                            sn == 'Production mcm_d' and int(re.search(r'\d+$', address)[0]) == 2) else 'input'
                        entry['references'].append({'workbook': role, 'cell': f'{sn}!{address}',
                            'direction': direction, 'source_expression': text,
                            'model_stage': 'production' if role == 'production' else 'flows'})
    return {'identifiers': list(entries.values()), 'workbook_functions': calls, 'source_expressions': expressions,
            'note': 'Every source expression and submission formula is inspected as text; none is executed.'}


from contextlib import contextmanager
from contextvars import ContextVar

_NETWORK_ALLOWED = ContextVar('norway_network_allowed', default=True)


def network_allowed():
    return _NETWORK_ALLOWED.get()


@contextmanager
def read_policy(allow_network):
    """Offline reviews replay exact identities, including expired frozen evidence."""
    token = _NETWORK_ALLOWED.set(bool(allow_network))
    try:
        yield
    finally:
        _NETWORK_ALLOWED.reset(token)


def cached_read(state, category, identity, loader, force=False):
    """Expired or failed data never silently revert to an old cached record."""
    state = state_path(state)
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    folder = state / 'source_cache' / category / key
    ttl = TTLS[category]
    paths = sorted(folder.glob('*.json')) if folder.exists() else []
    if not _NETWORK_ALLOWED.get():
        if paths:
            prior = json.loads(paths[-1].read_text(encoding='utf-8'))
            if prior.get('identity') != identity:
                raise ValueError('Frozen source cache identity mismatch')
            return {**prior, 'frozen_replay': True,
                'freshness_note': 'Saved evidence for this exact cutoff; no claim of current freshness'}
        return {'available':False, 'identity':identity, 'retrieved_at':None, 'ttl_seconds':ttl,
            'data':None, 'reason':'No frozen evidence for selected cutoff; use Update external data',
            'frozen_replay':True}
    if paths and not force:
        prior = json.loads(paths[-1].read_text(encoding='utf-8'))
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(prior['retrieved_at'])).total_seconds()
        if ttl is None or age <= ttl:
            return prior
    stamp = now()
    try:
        with performance.measure('shooju.request.'+category):
            data = loader()
        result = {'available': True, 'retrieved_at': stamp, 'identity': identity, 'data': data, 'ttl_seconds': ttl}
    except Exception as exc:
        return {'available': False, 'retrieved_at': stamp, 'identity': identity,
                'reason': type(exc).__name__, 'stale_cache_available': bool(paths), 'data': None}
    write_json(folder / (stamp.replace(':', '-') + '.json'), result)
    return result


def connection():
    """Only private consumers use this object, exclusively through read helpers."""
    import shooju
    from dotenv import load_dotenv
    from .workbooks import ROOT
    load_dotenv(ROOT / '.env')
    key = os.getenv('SHOOJU_READ_ONLY_KEY') or os.getenv('SHOOJU_KEY')
    if not key or not os.getenv('SHOOJU_SERVER') or not os.getenv('SHOOJU_USER'):
        raise ValueError('Shooju credentials unavailable')
    return shooju.Connection(server=os.environ['SHOOJU_SERVER'], user=os.environ['SHOOJU_USER'], api_key=key)


def published_production(state, month, cutoff, force=False):
    sid = r'teams\natural_gas\EUR\NO\gassco_total'
    def load():
        from eod.extract import fetch
        r = fetch(connection(), sid, cutoff, month + '-01', month + '-01')
        fields = r['fields']
        if fields.get('unit') != 'bcm' or fields.get('frequency') != 'monthly':
            raise ValueError('Production publication metadata mismatch')
        return {'sid': sid, 'fields': {k: fields.get(k) for k in ('unit', 'frequency', 'forecast_start_date', 'lifecycle_stage')},
                'points': r['points'], 'as_of': cutoff}
    return cached_read(state, 'operational', {'sid': sid, 'month': month, 'as_of_day': cutoff[:10]}, load, force)


def forward_prices(state, month, quote_date, force=False):
    """Reuse verified delivery-contract and FX helpers, never a spot or rolled proxy."""
    cutoff = min(quote_date + 'T23:59:59', datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S'))
    def load():
        import pandas as pd
        from basis.extract import market_on_date, NBP_CONTRACT, TTF_CONTRACT, FX_SID
        sources = {}
        # Existing helper expects three monthly points and a quarter; select the requested month explicitly.
        start = pd.Timestamp(month + '-01')
        months = pd.date_range(start, periods=3, freq='MS')
        nbp, ztp = market_on_date(connection(), quote_date, months, cutoff[11:], sources)
        finite = lambda v: float(v) if pd.notna(v) else None
        return {'delivery_month': month, 'price_timestamp': None, 'query_cutoff': cutoff + 'Z',
                'timestamp_meaning': 'actual quote time unavailable; query cutoff is not a quote timestamp',
                'comparable_for_recommendation': False,
                'nbp_ttf_p_therm': finite(nbp.iloc[0]), 'ztp_ttf_eur_mwh': finite(ztp.iloc[0]),
                'identifiers': [NBP_CONTRACT, TTF_CONTRACT, FX_SID], 'fx_gbp_per_eur': finite(sources.get('fx')),
                'conversion': 'TTF EUR/MWh * same-session GBP/EUR * 100 * 0.0293 -> p/therm',
                'missing': ['confirmed quote timestamps', 'PEG/THE forwards', 'tariffs', 'booked capacity',
                            'contractual flexibility', 'nominations', 'route commercial preferences']}
    result = cached_read(state, 'prices', {'month': month, 'quote_date': quote_date, 'reader_version': '2'}, load, force)
    data = result.get('data')
    if data and data['nbp_ttf_p_therm'] is None and data['ztp_ttf_eur_mwh'] is None:
        result = {**result, 'available': False, 'reason': 'Comparable forward delivery-month quotes unavailable'}
    return result


def metadata(state, identifiers, cutoff, force=False):
    ids = sorted(set(identifiers))
    if any('"' in sid or '\n' in sid for sid in ids):
        raise ValueError('Invalid SID literal')
    def load():
        conn = connection()
        query = 'sid=(' + ','.join('"' + sid + '"' for sid in ids) + ')@asof:' + cutoff
        result = {}
        for row in conn.scroll(query, fields=['unit', 'frequency', 'lifecycle_stage', 'forecast_start_date',
                                             'description', 'source'], max_points=0, max_series=len(ids) + 1):
            sid = row['series_id'].split('@', 1)[0]
            if sid.lower() not in {s.lower() for s in ids}:
                raise ValueError('Unexpected catalogue identifier')
            result[sid.lower()] = {k: str(v) if v is not None else None for k, v in row.get('fields', {}).items()
                                   if k in ('unit', 'frequency', 'lifecycle_stage', 'forecast_start_date', 'description', 'source')}
        return {'series': result, 'as_of': cutoff}
    return cached_read(state, 'metadata', {'identifiers': ids, 'as_of_day': cutoff[:10]}, load, force)
