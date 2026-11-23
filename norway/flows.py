"""Exact Forecasts branch arithmetic conditional on explicit upstream caches."""
from dataclasses import asdict, dataclass, replace
import math

from .workbooks import cell
from . import performance

CONTROLS = ('K', 'S', 'AA', 'AG')
OUTPUTS = {'DK_PL': 'L', 'UK': 'AS', 'FR_BE': 'AX', 'NL_DE': 'BC'}
TEMPLATES = {
    'L': '=MIN(SUM(H{r}:I{r}),J{r})+K{r}', 'O': '=E{r}-L{r}',
    'T': '=MIN(Q{r}:R{r})+S{r}', 'V': '=O{r}-T{r}', 'Y': '=$V{r}*X{r}',
    'AB': '=MIN(Y{r}:Z{r})+AA{r}', 'AE': '=$V{r}*AD{r}',
    'AH': '=MIN(AE{r}:AF{r})+AG{r}', 'AK': '=E{r}-SUM(L{r},T{r},AB{r},AH{r})',
    'AL': '=IF(AB{r}>=Z{r},"Y","N")',
    'AM': '=IF(AND(AK{r}>0,AL{r}="N"),MIN(Z{r}-AB{r},AK{r}),0)',
    'AN': '=AK{r}-AM{r}', 'AO': '=IF(T{r}>=R{r},"Y","N")',
    'AP': '=IF(AND(AN{r}>0,AO{r}="N"),MIN(R{r}-T{r},AN{r}),0)',
    'AS': '=SUM(T{r},AP{r})', 'AX': '=SUM(AB{r},AM{r})', 'BC': '=AH{r}',
    'BH': '=E{r}-SUM(L{r},AS{r},AX{r},BC{r})',
}


@dataclass(frozen=True)
class Inputs:
    total: float
    h: float
    i: float
    j: float
    q: float
    r: float
    x: float
    z: float
    ad: float
    af_base: float
    k: float = 0
    s: float = 0
    aa: float = 0
    ag: float = 0


def calculate(p):
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in asdict(p).values()):
        raise ValueError('All flow inputs must be finite numbers')
    l = min(p.h + p.i, p.j) + p.k
    o = p.total - l
    t = min(p.q, p.r) + p.s
    v = o - t
    y, ae, af = v * p.x, v * p.ad, p.af_base - l
    ab, ah = min(y, p.z) + p.aa, min(ae, af) + p.ag
    ak = p.total - sum((l, t, ab, ah))
    al = 'Y' if ab >= p.z else 'N'
    am = min(p.z - ab, ak) if ak > 0 and al == 'N' else 0
    an = ak - am
    ao = 'Y' if t >= p.r else 'N'
    ap = min(p.r - t, an) if an > 0 and ao == 'N' else 0
    uk, fr_be = t + ap, ab + am
    bh = p.total - sum((l, uk, fr_be, ah))
    stages = dict(L=l, O=o, T=t, V=v, Y=y, AE=ae, AF=af, AB=ab, AH=ah,
                  AK=ak, AL=al, AM=am, AN=an, AO=ao, AP=ap, AS=uk, AX=fr_be, BC=ah, BH=bh)
    outputs = {name: stages[c] for name, c in OUTPUTS.items()}
    capacities = dict(DK_PL=p.j, UK=p.r, FR_BE=p.z, NL_DE=af)
    warnings = [f'{name}: negative allocation' for name, value in outputs.items() if value < -1e-8]
    warnings += [f'{name}: capacity exceeded' for name, value in outputs.items() if value > capacities[name] + 1e-8]
    if abs(bh) > 1e-8:
        warnings.append('Unallocated positive supply' if bh > 0 else 'Negative residual: allocations exceed supply')
    return {'outputs': outputs, 'stages': stages, 'capacities': capacities, 'residual': bh,
            'warnings': warnings, 'feasible': not warnings, 'unit': 'mcm/d'}


def row_inputs(book, row):
    get = lambda c: cell(book, 'Forecasts', f'{c}{row}')
    for column, formula in TEMPLATES.items():
        if cell(book, 'Forecasts', f'{column}{row}', True) != formula.format(r=row):
            raise ValueError(f'Unsupported flow formula: Forecasts!{column}{row}')
    # AF changes with L; all upstream maintenance terms remain fixed in a scenario.
    af_formula = cell(book, 'Forecasts', f'AF{row}', True) or ''
    if not af_formula.endswith(f'-L{row}'):
        raise ValueError('Unsupported NL/DE capacity dependence')
    values = {c: get(c) for c in ('E', 'H', 'I', 'J', 'Q', 'R', 'X', 'Z', 'AD', 'AF', 'L')}
    if any(not isinstance(v, (int, float)) or isinstance(v, bool) for v in values.values()):
        raise ValueError(f'Missing numeric upstream cache at row {row}')
    controls = {c.lower(): 0 if get(c) is None else get(c) for c in CONTROLS}
    return Inputs(values['E'], values['H'], values['I'], values['J'], values['Q'],
                  values['R'], values['X'], values['Z'], values['AD'], values['AF'] + values['L'], **controls)


def validate_row(book, row):
    try:
        result = calculate(row_inputs(book, row))
        errors = {}
        for c in TEMPLATES:
            cached = cell(book, 'Forecasts', f'{c}{row}')
            actual = result['stages'][c]
            if isinstance(actual, str):
                if cached != actual:
                    errors[c] = 'branch mismatch'
            elif not isinstance(cached, (int, float)) or abs(cached - actual) > 1e-8:
                errors[c] = None if not isinstance(cached, (int, float)) else actual - cached
        diffs = [abs(cell(book, 'Forecasts', f'{c}{row}') - result['stages'][c])
                 for c in TEMPLATES if isinstance(result['stages'][c], (int, float))
                 and isinstance(cell(book, 'Forecasts', f'{c}{row}'), (int, float))]
        return {'row': row, 'month': cell(book, 'Forecasts', f'D{row}')[:7],
                'verified': not errors, 'errors': errors, 'max_difference_mcm_d': max(diffs, default=0)}
    except (ValueError, TypeError) as exc:
        return {'row': row, 'verified': False, 'reason': str(exc)}


def benchmark(book):
    rows = sorted(int(a[1:]) for a, c in book['sheets']['Forecasts'].items()
                  if a.startswith('K') and a[1:].isdigit()
                  and cell(book, 'Forecasts', 'L' + a[1:], True) == TEMPLATES['L'].format(r=a[1:]))
    return [validate_row(book, r) for r in rows]


@performance.timed('flows.simulate')
def simulate(book, row, changes=None, total=None):
    check = validate_row(book, row)
    if not check['verified']:
        raise ValueError(f'Flow baseline unverified: {check}')
    changes = changes or {}
    if not isinstance(changes, dict):
        raise ValueError('Scenario controls must be a mapping of K, S, AA or AG to numbers')
    if set(changes) - set(CONTROLS):
        raise ValueError('Only K, S, AA and AG scenario controls are allowed')
    inputs = row_inputs(book, row)
    baseline = calculate(inputs)
    overrides = {c.lower(): value for c, value in changes.items()}
    if total is not None:
        overrides['total'] = total
    result = calculate(replace(inputs, **overrides))
    result.update(baseline=baseline['outputs'], controls={c: overrides.get(c.lower(), getattr(inputs, c.lower())) for c in CONTROLS},
                  changes=[{'cell': f'Forecasts!{c}{row}', 'before': getattr(inputs, c.lower()), 'after': v}
                           for c, v in changes.items() if v != getattr(inputs, c.lower())],
                  effects={k: v - baseline['outputs'][k] for k, v in result['outputs'].items()},
                  total_supply=overrides.get('total', inputs.total),
                  production_status='provisional production scenario' if total is not None else 'cached flows input; publication not verified',
                  verification='branch arithmetic verified against caches; upstream inputs frozen',
                  commercial_status='mathematical scenario; commercial evidence required')
    if total is not None and total != inputs.total:
        result['changes'].append({'cell': f'Forecasts!E{row}', 'before': inputs.total, 'after': total,
                                  'note': 'provisional; must reach flows through manually published production'})
    result['predicted_cells'] = {f'Forecasts!{c}{row}': value for c, value in result['stages'].items()
                                 if isinstance(value, (float, int))}
    result['predicted_cells'][f'Forecasts!E{row}'] = result['total_supply']
    if result['changes'] and all(abs(v) < 1e-8 for v in result['effects'].values()):
        result['warnings'].append('Adjustment has no effect on final destinations')
    return result
