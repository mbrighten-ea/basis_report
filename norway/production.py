"""Production diagnostics and conservative, auditable driver sensitivities."""
import calendar
from datetime import date
import math
import re

from openpyxl.utils import get_column_letter

from .formulas import Unverified, addresses, evaluate, references, tree
from .workbooks import cell, production_column as column
from .policy import VERSION as POLICY_VERSION

SHEET = 'Production mcm_d'
AGGREGATES = ('H', 'HB', 'HC', 'HD', 'HE', 'HF', 'HG', 'HH', 'GY', 'HN', 'HM')


def aggregate_columns(book):
    return tuple(column(book, aggregate) for aggregate in AGGREGATES)


def forecast_address(book, row):
    return column(book, 'HN') + str(row)


def actuals_address(book, row):
    return column(book, 'HP') + str(row)


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def downstream(book, row, overrides=None, *, include_publication=True):
    """Recalculate only aggregate paths; field and source caches are explicit boundaries."""
    overrides = overrides or {}
    memo, visiting = {}, set()
    owned = {f'{c}{row}' for c in aggregate_columns(book)}
    def resolve(sheet, address):
        if sheet == SHEET and address in overrides:
            return overrides[address]
        key = sheet, address
        if key in memo:
            return memo[key]
        if key in visiting:
            raise Unverified('Cyclic aggregate dependency')
        if sheet == SHEET and address in owned:
            formula = cell(book, sheet, address, True)
            if not formula:
                raise Unverified(f'Missing aggregate formula {address}')
            visiting.add(key)
            value = evaluate(tree(formula), resolve, sheet)
            visiting.remove(key)
        else:
            value = cell(book, sheet, address)
        if value is None:
            # Blank is allowed in SUM ranges, but arithmetic on it remains an error.
            return None
        memo[key] = value
        return value
    outputs = {a: resolve(SHEET, a) for a in owned}
    # Publication fields are inspected and calculated without executing submission UDFs.
    for i in (range(236, 254) if include_publication else ()):  # IB:IS
        address = f'{column(book, get_column_letter(i))}{row}'
        formula = cell(book, SHEET, address, True)
        if formula:
            outputs[address] = evaluate(tree(formula), resolve, SHEET)
    return outputs


def aggregate_check(book, row, *, include_publication=True):
    try:
        computed = downstream(book, row, include_publication=include_publication)
        gaps = {a: v - cell(book, SHEET, a) for a, v in computed.items()
                if numeric(v) and numeric(cell(book, SHEET, a)) and abs(v - cell(book, SHEET, a)) > 1e-8}
        missing = [a for a, v in computed.items() if not numeric(v) or not numeric(cell(book, SHEET, a))]
        return {'verified': not gaps and not missing, 'gaps': gaps, 'missing': missing,
                'recalculated': computed, 'scope': 'aggregate arithmetic with cached field/source boundaries'}
    except (ValueError, TypeError, IndexError, ZeroDivisionError) as exc:
        return {'verified': False, 'reason': str(exc)}


def field_columns(book, row):
    # Derive field leaves from aggregate formulas, including fields excluded from Gassco.
    found, visited = set(), set()
    def walk(address):
        if address in visited:
            return
        visited.add(address)
        formula = cell(book, SHEET, address, True)
        if not formula:
            return
        for ref in references(tree(formula)):
            sn, rows = addresses(ref, SHEET)
            if sn != SHEET:
                continue
            for cells in rows:
                for a in cells:
                    column = re.sub(r'\d+', '', a)
                    if column in aggregate_columns(book):
                        walk(a)
                    elif re.search(r'\d+$', a)[0] == str(row) and column not in ('D', 'E'):
                        found.add(column)
    walk(f'{column(book, "HG")}{row}')
    walk(forecast_address(book, row))
    return sorted(found, key=lambda c: (len(c), c))


def registry(book, row):
    check = aggregate_check(book, row)
    forecast_cell = forecast_address(book, row)
    result = []
    columns = field_columns(book, row)
    # A cached derived component must not become an independent control alongside
    # a field it consumes. Keep the workbook accounting, exclude both proposals.
    coupled, helper_consumers = set(), {}
    def field_dependencies(address, visiting, owner):
        if address in visiting:
            raise Unverified('Cyclic field/helper dependency')
        if len(visiting) > 100:
            raise Unverified('Field dependency depth exceeds supported scope')
        formula = cell(book, SHEET, address, True)
        if not formula:
            return set()
        found = set()
        for ref in references(tree(formula)):
            if '!' in ref and ref.rsplit('!', 1)[0].strip("'") != SHEET:
                continue
            sn, cells = addresses(ref, SHEET)
            for line in cells:
                for target in line:
                    column = re.sub(r'\d+', '', target)
                    if target != f'{column}{row}':
                        continue  # Historical caches/metadata are frozen boundaries.
                    if column in columns:
                        found.add(column)
                    elif column not in ('D', 'E'):
                        helper_consumers.setdefault(target, set()).add(owner)
                        found.update(field_dependencies(target, visiting | {address}, owner))
        return found
    for column in columns:
        try:
            for other in field_dependencies(f'{column}{row}', set(), column):
                coupled.update((column, other))
        except (ValueError, TypeError, IndexError):
            coupled.add(column)
    for consumers in helper_consumers.values():
        if len(consumers) > 1:
            coupled.update(consumers)
    for column in columns:
        address = f'{column}{row}'
        cached = cell(book, SHEET, address)
        formula = cell(book, SHEET, address, True)
        suffix = re.search(r'([+-])\s*(\d+(?:\.\d+)?)\s*$', formula or '')
        manual = float(suffix[2]) * (-1 if suffix and suffix[1] == '-' else 1) if suffix else None
        fill = book['sheets'][SHEET].get(address, {}).get('fill', {})
        yellow = fill.get('rgb', '').upper() in ('FFFFFF00', '00FFFF00') or fill.get('indexed') == '6'
        # Cell fill is presentation, not authority: require the existing literal
        # additive suffix, exact baseline reproduction and downstream probes.
        driver = bool(suffix and numeric(cached) and column not in coupled
                      and cell(book, SHEET, f'{column}23'))
        constraints = {cell(book, SHEET, f'D{r}') or str(r): {'cell': f'{SHEET}!{column}{r}',
                       'cached_value': cell(book, SHEET, f'{column}{r}'),
                       'formula': cell(book, SHEET, f'{column}{r}', True)} for r in range(6, 13)}
        history = [{'month': cell(book, SHEET, f'E{r}')[:7], 'cached_mcm_d': cell(book, SHEET, f'{column}{r}')}
                   for r in range(max(24, row - 24), row)
                   if isinstance(cell(book, SHEET, f'E{r}'), str) and numeric(cell(book, SHEET, f'{column}{r}'))]
        record = {'field': cell(book, SHEET, f'{column}23') or column, 'cell': f'{SHEET}!{address}',
                  'column': column, 'formula': formula, 'cached_mcm_d': cached,
                  'history_lifecycle': 'cached model outputs; actual/forecast boundary not independently validated',
                  'manual_component_mcm_d': manual, 'eligible_for_sensitivity': driver,
                  'yellow': yellow, 'constraints_rows_6_to_12': constraints, 'history': history,
                  'operational_feasibility': 'unverified: reservoir, regulatory and deliverability limits require analyst evidence',
                  'verification': 'unverified', 'affects_gassco': None,
                  'exclusions': [] if driver else ['No supported field-specific additive manual component'],
                  'source_vintage': None, 'confidence': 'investigation only',
                  'published_series': [], 'dependency_path': []}
        record['independent_accounting'] = column not in coupled
        if column in coupled:
            record['exclusions'].append('Same-month field/helper dependency or shared component; independent control accounting unverified')
        if driver:
            try:
                recalculated = evaluate(tree(formula), lambda sn, a: cell(book, sn, a), SHEET)
                if not numeric(recalculated) or abs(recalculated - cached) > 1e-8 or not check['verified']:
                    raise Unverified('Field or downstream baseline does not reconcile')
                changed = downstream(book, row, {address: cached + 1})
                baseline = check['recalculated']
                sensitivity = changed[forecast_cell] - baseline[forecast_cell]
                probes = {str(delta): downstream(book, row, {address: cached + delta})[forecast_cell] - baseline[forecast_cell]
                          for delta in (-.5, .5, 2.)}
                record.update(verification='conditional downstream arithmetic verified; source and history caches frozen',
                              independently_verified=False, field_recalculated_mcm_d=recalculated,
                              sensitivity_mcm_d_per_unit=sensitivity,
                              sensitivity_probes=probes,
                              locally_linear=all(abs(value - float(delta) * sensitivity) < 1e-8 for delta, value in probes.items()),
                              affects_gassco=abs(sensitivity) > 1e-8,
                              dependency_path=[{'cell': f'{SHEET}!{a}', 'formula': cell(book, SHEET, a, True)}
                                               for a in baseline if abs(changed[a] - baseline[a]) > 1e-8],
                              impact_scope='current month and mapped publication cells only; future formula propagation unverified')
            except (ValueError, TypeError, IndexError, ZeroDivisionError) as exc:
                record['exclusions'].append(str(exc))
        result.append(record)
    return result


def simulate(book, row, column, manual_value, field_registry=None):
    if not numeric(manual_value):
        raise ValueError('Manual component must be finite')
    entries = {r['column']: r for r in (field_registry if field_registry is not None else registry(book, row))}
    entry = entries.get(column)
    if not entry or 'sensitivity_mcm_d_per_unit' not in entry:
        raise Unverified('Unsupported or unreconciled production driver; investigation required')
    delta = manual_value - entry['manual_component_mcm_d']
    address = f'{column}{row}'
    field_value = entry['cached_mcm_d'] + delta
    if field_value < 0:
        raise ValueError('Negative field output is infeasible')
    before, after = downstream(book, row), downstream(book, row, {address: field_value})
    formula = cell(book, SHEET, address, True)
    suffix = re.search(r'([+-])\s*(\d+(?:\.\d+)?)\s*$', formula)
    proposed_formula = formula[:suffix.start()] + f'{manual_value:+.15g}'
    proposed_field = evaluate(tree(proposed_formula), lambda sn, a: cell(book, sn, a), SHEET)
    if abs(proposed_field - field_value) > 1e-8:
        raise Unverified('Proposed formula does not match supported additive path')
    return {'kind': 'production', 'column': column, 'changes': [{'cell': entry['cell'],
            'before_formula': formula, 'after_formula': proposed_formula,
            'before': entry['manual_component_mcm_d'], 'after': manual_value}],
            'predicted_cells': {**{f'{SHEET}!{a}': v for a, v in after.items()}, f'{SHEET}!{address}': field_value},
            'effects': {a: after[a] - v for a, v in before.items() if abs(after[a] - v) > 1e-10},
            'gassco_mcm_d': after[forecast_address(book, row)], 'field_mcm_d': field_value,
            'verification': entry['verification'], 'operational_feasibility': entry['operational_feasibility'],
            'status': 'proposed', 'applied': False, 'published': False}


def diagnostics(forecast, actual, month, observed_dates):
    first = date.fromisoformat(month[:7] + '-01')
    days = calendar.monthrange(first.year, first.month)[1]
    dates = sorted(set(d[:10] for d in observed_dates if d[:7] == month[:7]))
    n = len(dates)
    if not numeric(forecast) or not numeric(actual) or not 0 < n <= days:
        raise ValueError('Forecast, MTD actual and observed daily coverage are required')
    elapsed = date.fromisoformat(dates[-1]).day
    complete = n == elapsed and dates[0] == first.isoformat()
    remaining = days - elapsed
    deviation = actual - forecast
    required = (forecast * days - actual * n) / remaining if remaining and complete else None
    return {'forecast_mcm_d': forecast, 'actual_mtd_mcm_d': actual, 'deviation_mcm_d': deviation,
            'observed_discrepancy_mcm_d': deviation, 'discrepancy_sign': 'actual MTD minus workbook monthly forecast',
            'annualised_deviation_bcm': deviation * 365 / 1000,
            'full_month_equivalent_deviation_bcm': deviation * days / 1000,
            'observed_days': n, 'elapsed_days': elapsed, 'days_in_month': days, 'remaining_days': remaining,
            'complete_daily_coverage': complete, 'data_as_of': dates[-1],
            'required_remaining_rate_to_hold_forecast_mcm_d': required,
            'remaining_month_outcomes': [{'remaining_rate_mcm_d': rate,
                 'resulting_month_average_mcm_d': (actual * n + rate * remaining) / days if complete else None,
                 'month_volume_bcm': (actual * n + rate * remaining) / 1000 if complete else None}
                 for rate in sorted(set([forecast, actual] + ([required] if required is not None else [])))],
            'policy': {'approved': False, 'policy_version': POLICY_VERSION, 'unit': 'mcm/d',
                       'method': 'conditional remaining-days production outlook'},
            'review_status': 'Review field assumptions and remaining-days outlook',
            'no_change': {'status': 'proposed', 'reason': 'Retain baseline pending operational and vintage evidence',
                          'forecast_mcm_d': forecast, 'applied': False, 'published': False}}
