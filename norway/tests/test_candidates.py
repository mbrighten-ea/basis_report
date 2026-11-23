"""Synthetic rule fixtures, plus read-only checks on the registered private vintage.

Synthetic observations are explicitly fabricated test inputs, never replay evidence.
"""
import calendar
import copy
import json
import unittest
from datetime import date
from unittest.mock import patch

from norway import candidate_rules as rules, candidates, maintenance, production, profiles
from norway.workbooks import cell, digest, month_row, opened


def shifted(month, amount):
    n = rules.index(month) + amount - 1
    return f'{n // 12:04}-{n % 12 + 1:02}'


def fixture(month='2026-10', day=15, values=(6.,), factor=1., observations=True):
    """Small workbook-equivalent synthetic model with independently named fields."""
    sheet, raw = {}, {}
    book = {'sheets': {production.SHEET: sheet, 'NPD_raw': raw}, 'observation_publications': {}}
    def put(target, address, value, formula=None, yellow=False):
        target[address] = {'value': value, 'formula': formula, 'fill': {'rgb': 'FFFFFF00'} if yellow else {}}
    cols = ['J', 'K', 'M', 'N'][:len(values)]
    for r in range(63, 103):
        m = shifted(month, r - 100)
        days = calendar.monthrange(int(m[:4]), int(m[5:7]))[1]
        put(sheet, f'E{r}', m + '-01T00:00:00')
        put(sheet, f'D{r}', days)
        put(raw, f'D{r}', m + '-01T00:00:00')
        for i, (col, value) in enumerate(zip(cols, values)):
            rc = chr(ord('E') + i)
            name = f'Synthetic field {i}'
            put(sheet, f'{col}23', name)
            put(raw, f'{rc}5', name)
            put(sheet, f'{col}6', shifted(month, -30) + '-01')
            put(sheet, 'D12', 'Max m3/d')
            put(sheet, f'{col}12', 15.)
            historic = 9. + (r % 3 - 1) * .3
            if r < 99 and observations:
                put(raw, f'{rc}{r}', historic * days / 1000)
                put(sheet, f'{col}{r}', historic, f'=NPD_raw!{rc}{r}/D{r}*1000')
                book['observation_publications'][f'NPD_raw!{rc}{r}'] = shifted(m, 1) + '-05'
            else:
                rate = value if r == 100 else 10.
                put(sheet, f'{col}{r}', rate, f'={rate}+0', True)
    formulas = {c: '=0' for c in production.AGGREGATES}
    formulas.update(HB='=' + '+'.join(f'{c}100' for c in cols), HG='=HB100',
                    HN=f'=HG100*{factor}', HM='=HN100*D100/1000')
    total = sum(values)
    for col, f in formulas.items():
        value = total if col in ('HB', 'HG') else total * factor if col == 'HN' else total * factor * cell(book, production.SHEET, 'D100') / 1000 if col == 'HM' else 0.
        put(sheet, f'{col}100', value, f)
    fields = production.registry(book, 100)
    for f in fields:
        f['profile_diagnostics'] = profiles.inspect(book, 100, f, month + f'-{day:02}')
        f['operational_evidence'] = {'matching_events': [], 'event_read_available': True, 'coverage_warnings': []}
    d = production.diagnostics(total * factor, total * factor + 4., month, [month + f'-{n:02}' for n in range(1, day + 1)])
    evidence = {'field_maintenance': []}
    return book, fields, d, evidence


def run(f, residual=4., **kwargs):
    book, fields, d, evidence = f
    result = candidates.generate(book, 100, d, fields, evidence,
        {'difference_from_workbook_mcm_d': residual}, **kwargs)
    return [s for s in result if s.get('changes')]


def maintenance_fixture(effective=4., source=2., gross=10.):
    f = fixture(values=(max(gross - effective, 0.),))
    sheet = f[0]['sheets'][production.SHEET]
    sheet['J100']['formula'] = '=MAX(P100-Q100,0)'
    sheet['P100'] = {'value': gross, 'formula': None}
    sheet['Q100'] = {'value': effective, 'formula': f'=2{effective-2:+g}', 'fill': {'rgb':'FFFFFF00'}}
    for row in (99, 101):
        sheet[f'Q{row}'] = {'value':0., 'formula':None}
    f[1][:] = production.registry(f[0], 100)
    d = {'field': f[1][0]['field'], 'column':'J', 'net_cell': production.SHEET+'!J100',
         'net_formula':'=MAX(P100-Q100,0)', 'deduction_cell':production.SHEET+'!Q100',
         'deduction_formula':sheet['Q100']['formula'], 'verified':True, 'manual_driver_supported':True,
         'gross_mcm_d':gross, 'effective_deduction_mcm_d':effective, 'manual_offset_mcm_d':effective-2,
         'gross_cell':production.SHEET+'!P100',
         'source_assumption_mcm_d':source, 'source_model_difference_mcm_d':effective-source,
         'source_cell':'maintenance!B100', 'source_sid':'synthetic/monthly/unavailable_capacity'}
    f[3]['field_maintenance'] = [d]
    return f






if __name__ == '__main__':
    unittest.main()
