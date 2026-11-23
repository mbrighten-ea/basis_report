"""Observation completeness labels; never filter values or change forecasts.

Evidence must describe this observation's reporting period and source vintage.
Series lifecycle labels such as ``actual`` and elapsed dates are not finality.
"""
from datetime import datetime

from .production import numeric


def classify(value, evidence=None):
    """Return a deterministic status using explicit, point-specific evidence.

    Confirmed means a complete observation on its stated source definition;
    it does not turn exit nominations into measured field production.
    """
    if not numeric(value) or value < 0:
        return 'Missing'
    evidence = evidence or {}
    status = evidence.get('source_status')
    if status in ('estimate', 'preliminary', 'provisional', 'incomplete'):
        return 'Provisional'
    if evidence.get('reporting_convention_verified') is not True:
        return 'Unverified'
    try:
        end = datetime.fromisoformat(evidence['period_end'])
        cutoff = datetime.fromisoformat(evidence['source_cutoff'])
        if end.tzinfo is None or cutoff.tzinfo is None:
            return 'Unverified'
    except (KeyError, TypeError, ValueError):
        return 'Unverified'
    if end > cutoff:
        return 'Provisional'
    return 'Confirmed' if status in ('final', 'complete') else 'Unverified'


def summary(bundle):
    """Annotate immutable saved runs at display time, without rewriting them."""
    daily = bundle['production']['daily_comparison']
    rows = sorted(daily, key=lambda row: row['date'])
    counts = dict.fromkeys(('Confirmed', 'Provisional', 'Unverified', 'Missing'), 0)
    for row in rows:
        counts[classify(row.get('actual_mcm_d'), row.get('quality_evidence'))] += 1
    latest = rows[-1] if rows else {}
    return {'date': latest.get('date'),
            'status': classify(latest.get('actual_mcm_d'), latest.get('quality_evidence')),
            'counts': counts}
