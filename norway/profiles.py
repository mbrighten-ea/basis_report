"""Read-only field history and generic depletion-profile contamination diagnostics."""
from datetime import date
import re

from openpyxl.utils import get_column_letter

from . import production, performance
from .formulas import evaluate, references, tree
from .workbooks import cell


def monthly_source_index(book):
    """Resolve the common NPD date/header lookup once for a field review."""
    columns, rows = {}, {}
    for address, record in book['sheets'].get('NPD_raw', {}).items():
        if re.fullmatch(r'[A-Z]+5', address):
            columns.setdefault(record.get('value'), address[:-1])
        elif re.fullmatch(r'D\d+', address) and int(address[1:]) >= 6:
            rows[record.get('value')] = int(address[1:])
    return columns, rows


@performance.timed('field.history')
def inspect(book, row, field, as_of=None, *, source_index=None):
    col = field['column']
    production_start = cell(book, production.SHEET, f'{col}6')
    name = cell(book, production.SHEET, f'{col}23')
    raw_columns, raw_rows = source_index if source_index is not None else monthly_source_index(book)
    raw_col = raw_columns.get(name)
    raw_months = [month[:7] for month, rr in raw_rows.items() if isinstance(month, str)
                  and production.numeric(cell(book, 'NPD_raw', f'{raw_col}{rr}'))
                  and (as_of is None or month[:10] <= as_of)] if raw_col else []
    latest = max(raw_months, default=None)
    points = []
    # Three prior calendar cycles plus the preceding neighbour allow recurrent
    # seasonality to be tested without borrowing future observations.
    for r in range(max(24, row - 37), row + 3):
        month, value = cell(book, production.SHEET, f'E{r}'), cell(book, production.SHEET, f'{col}{r}')
        formula = cell(book, production.SHEET, f'{col}{r}', True)
        if not isinstance(month, str) or not production.numeric(value):
            continue
        source_branch = bool(formula and ('NPD_raw!' in formula or "'NPD_raw'!" in formula))
        source_only = False
        if source_branch:
            try:
                refs = [ref.replace('$', '') for ref in references(tree(formula))]
                source_only = all(ref.startswith(('NPD_raw!', "'NPD_raw'!")) or
                                  ref in (f'E{r}', f'D{r}', f'{col}23') for ref in refs)
            except (ValueError, TypeError):
                pass
        observed = False
        point = {'month': month[:7], 'cell': f'{production.SHEET}!{col}{r}', 'cached_mcm_d': value,
                 'formula': formula, 'observed_mcm_d': None, 'modelled_mcm_d': None,
                 'lifecycle': 'source branch awaiting verification' if source_branch else 'modelled / forecast branch'}
        if source_branch:
            rr = raw_rows.get(month)
            volume = cell(book, 'NPD_raw', f'{raw_col}{rr}') if raw_col and rr else None
            days = cell(book, production.SHEET, f'D{r}')
            computed = volume / days * 1000 if production.numeric(volume) and production.numeric(days) and days > 0 else None
            point.update(source_cell=f'NPD_raw!{raw_col}{rr}' if raw_col and rr else None,
                         source_volume_bcm=volume, calendar_days=days,
                         source_branch_recalculated_mcm_d=computed,
                         source_conversion='NPD monthly bcm / calendar days * 1000',
                         observed_cache_difference_mcm_d=computed - value if computed is not None else None)
            available = book.get('observation_publications', {}).get(point['source_cell'])
            # Monthly observations must precede the review month. A future raw
            # value must never leak through an earlier latest-source boundary.
            cutoff_ok = as_of is None or month[:7] < as_of[:7]
            publication_ok = available is None or as_of is None or available[:10] <= as_of
            observed = bool(source_only and latest and month[:7] <= latest and cutoff_ok and publication_ok
                            and computed is not None and abs(computed - value) <= 1e-8)
            point.update(publication_timestamp=available, available_as_of_verified=bool(available and publication_ok),
                         cutoff_eligible=cutoff_ok and publication_ok)
            if observed:
                point.update(lifecycle='observed source branch', observed_mcm_d=value)
            else:
                point['unverified_source_mcm_d'] = value
        else:
            point['modelled_mcm_d'] = value
        points.append(point)
    declines = []
    for a, b, c in zip(points, points[1:], points[2:]):
        if isinstance(production_start, str) and b['month'] < production_start[:7]:
            continue  # Pre-start zeros are not evidence of temporary downtime.
        if all(p['observed_mcm_d'] is not None for p in (a, b, c)):
            anchor = (a['cached_mcm_d'] + c['cached_mcm_d']) / 2
            if anchor > 0 and b['cached_mcm_d'] < anchor * .5:
                declines.append({'month': b['month'], 'observed_mcm_d': b['cached_mcm_d'],
                    'counterfactual_neighbor_mean_mcm_d': anchor,
                    'cause': 'Temporary downtime candidate; maintenance/outage causation requires event evidence'})
    observed_points = [p for p in points if p['observed_mcm_d'] is not None]
    latest = max((p['month'] for p in observed_points), default=None)
    recent = observed_points[-3:]
    current_month = cell(book, production.SHEET, f'E{row}')[:7]
    month_index = lambda value: int(value[:4]) * 12 + int(value[5:7])
    span = month_index(recent[-1]['month']) - month_index(recent[0]['month']) if len(recent) > 1 else 0
    lead = month_index(current_month) - month_index(recent[-1]['month']) if recent else 0
    trend = {'recent_confirmed_months': [{'month': p['month'], 'mcm_d': p['observed_mcm_d']} for p in recent],
        'observed_change_per_month_mcm_d': (recent[-1]['observed_mcm_d'] - recent[0]['observed_mcm_d']) / span if span else None,
        'workbook_forecast_minus_latest_actual_mcm_d': field['cached_mcm_d'] - recent[-1]['observed_mcm_d']
            if recent and production.numeric(field['cached_mcm_d']) else None,
        'implied_forecast_change_per_month_mcm_d': (field['cached_mcm_d'] - recent[-1]['observed_mcm_d']) / lead
            if lead > 0 and production.numeric(field['cached_mcm_d']) else None,
        'production_start': production_start,
        'interpretation': 'Observed trends include outages and ramp-up; implied model changes include decline, maintenance and manual assumptions. No normal-rate or reservoir-decline fit is independently verified.'}
    result = {'history': points, 'exceptional_historical_declines': declines, 'operating_trend_review': trend,
        'observation_boundary': {'latest_confirmed_source_month': latest, 'source': 'NPD_raw marketed field production, monthly bcm',
            'publication_timestamp': None, 'review_as_of': as_of,
            'verification': 'Reconciled cached source monthly volume and days; publication/retrieval vintage unavailable. No daily field-meter series verified.',
            'historical_as_of_backtest_supported': False},
        'observed_vs_modelled_history': 'Separate formula branches; no independent model backcast at observed dates, so backcast error unavailable',
        'actuals_preserved': True, 'forecast_profile': None, 'alternatives': [],
        'manual_component_review': {'current_mcm_d': field['manual_component_mcm_d'],
            'interpretation': 'Manual magnitude requires operational evidence; historical field actuals do not verify current deliverability'}}
    formula = field['formula'] or ''
    if "'Depletion Profiles'!" not in formula:
        return result
    # Verify the workbook lookup rather than assuming a calendar-year repeat.
    try:
        start = date.fromisoformat(cell(book, production.SHEET, f'{col}6')[:10])
        month = date.fromisoformat(cell(book, production.SHEET, f'E{row}')[:10])
        age = (month.year - start.year) * 12 + month.month - start.month + 1
        profile_name = cell(book, production.SHEET, f'{col}5')
        pc = next(get_column_letter(i) for i in range(3, 11) if cell(book, 'Depletion Profiles', f'{get_column_letter(i)}2') == profile_name)
        pr = next(r for r in range(12, 635) if cell(book, 'Depletion Profiles', f'B{r}') == age)
        addresses = [f'{pc}{r}' for r in (pr - 1, pr, pr + 1)]
        factors = [cell(book, 'Depletion Profiles', a) for a in addresses]
        scale, manual = cell(book, production.SHEET, f'{col}12'), field['manual_component_mcm_d']
        computed = evaluate(tree(formula), lambda sn, a: cell(book, sn, a), production.SHEET)
        if not all(production.numeric(v) for v in [*factors, scale, manual, computed]):
            return result
        if abs(computed - field['cached_mcm_d']) > 1e-8 or abs(factors[1] * scale + manual - computed) > 1e-8:
            return result
        trace = [{'cell': f'Depletion Profiles!{a}', 'value': cell(book, 'Depletion Profiles', a),
                  'formula': cell(book, 'Depletion Profiles', a, True)} for a in addresses]
        source = {'start_date_cell': f'{production.SHEET}!{col}6', 'start_date': start.isoformat(),
            'profile_name_cell': f'{production.SHEET}!{col}5', 'profile_name': profile_name,
            'production_month_index': age, 'scale_cell': f'{production.SHEET}!{col}12', 'scale_mcm_d': scale,
            'manual_component_mcm_d': manual, 'lookup_cells': trace, 'recalculated_mcm_d': computed,
            'arithmetic': 'selected profile factor * scale + existing manual component',
            'construction': 'Stored profile constants; contributing fields and historical outage filtering unavailable' if all(t['formula'] is None for t in trace) else 'See lookup formulas',
            'construction_evidence': {'profile_field_count_cell': f'Depletion Profiles!{pc}6',
                'cached_contributing_field_count': cell(book, 'Depletion Profiles', f'{pc}6'),
                'contributing_observations': None,
                'historical_observations_affecting_selected_factor': 'Not recoverable from stored constants; no causal link to the field\'s 2025 output established'},
            'direct_repeat_of_previous_year_actual': False,
            'historical_contamination': 'Possible generic-profile downtime contamination; causal construction lineage unverified',
            'forward_maintenance_match': 'Not established: profile formula has no explicit maintenance deduction; event evidence must be reviewed'}
        mean = (factors[0] + factors[2]) / 2
        source['isolated_forecast_dip'] = mean > 0 and factors[1] < mean * .8
        if source['isolated_forecast_dip']:
            for label, factor in [('Adjacent-profile interpolation', mean), ('Conservative adjacent-profile level', min(factors[0], factors[2]))]:
                counterfactual = factor * scale + manual
                result['alternatives'].append({'label': label, 'counterfactual_factor': factor,
                    'value_type': 'conditional model counterfactual, not observed production or calibrated expectation',
                    'counterfactual_monthly_mcm_d': counterfactual,
                    'delta_mcm_d': counterfactual - computed,
                    'manual_component_mcm_d': manual + counterfactual - computed,
                    'reason': 'Remove isolated generic-profile dip while preserving scale and existing manual component',
                    'constraint_status': 'Conditional sensitivity; confirm field availability and shared-facility headroom before selecting magnitude'})
        result['forecast_profile'] = source
    except (ValueError, TypeError, IndexError, StopIteration, ZeroDivisionError):
        result['profile_trace_status'] = 'Unsupported or incomplete profile lookup; no quantified correction'
    return result
