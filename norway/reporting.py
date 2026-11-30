"""Validated reporting context from saved workbook metadata and actual observations."""
import calendar
from datetime import date

from . import production
from .workbooks import ROOT, cell, month_row

VERSION = 'weekly-workflow-1'
DEFAULT_PRODUCTION = ROOT / 'excel_files/Norwegian production model.xlsx'
DEFAULT_FLOWS = ROOT / 'excel_files/Norwegian flows model.xlsx'


def metadata_month(book, sheet, address):
    value = cell(book, sheet, address)
    try:
        observed = date.fromisoformat(value[:10])
    except (ValueError, TypeError):
        raise ValueError(f'Missing or incompatible reporting-period metadata: {sheet}!{address}') from None
    if observed.day != 1:
        raise ValueError(f'Reporting period is not a month start: {sheet}!{address}')
    return observed.isoformat()[:7]


def discover(books):
    p, f = books['production'], books['flows']
    for book, sheet, address in ((p,production.SHEET,'D18'),(f,'Forecasts','A3')):
        if 'current month' not in str(cell(book,sheet,address)).lower():
            raise ValueError(f'Unrecognised reporting metadata label: {sheet}!{address}')
    periods = {'production': metadata_month(p, production.SHEET,'E18'),
               'flows': metadata_month(f,'Forecasts','B3'), 'flows_cover':metadata_month(f,'Cover','A1')}
    if len(set(periods.values())) != 1:
        raise ValueError('Workbook reporting periods disagree: '+', '.join(f'{k}={v}' for k,v in periods.items()))
    month = periods['production']
    return {**observation_context(books,month), 'reporting_month':month, 'period_metadata':periods,
        'period_cells':['Production mcm_d!E18','Forecasts!B3','Cover!A1'],
        'version':VERSION, 'vintage_limitation':'Observation cutoff does not rewind workbook forecasts. asof worksheets contain archived forecast series, not the current observation cutoff.'}


def observation_context(books, month):
    from .review import daily_observations
    date.fromisoformat(month+'-01')
    pr = month_row(books['production'],production.SHEET,'E',month)
    fr = month_row(books['flows'],'Forecasts','D',month)
    last = calendar.monthrange(int(month[:4]),int(month[5:7]))[1]
    points = daily_observations(books['flows'],month,month+f'-{last:02}')
    by_date = {r['date']:r for r in points}
    complete = []
    for day in range(1,last+1):
        key = month+f'-{day:02}'
        if key not in by_date:
            break
        complete.append(by_date[key])
    if not complete:
        raise ValueError('No complete consecutive daily actual observations from month start for '+month)
    actual = sum(r['total'] for r in complete)/len(complete)
    hp = cell(books['production'],production.SHEET,production.actuals_address(books['production'],pr))
    return {'latest_complete_actual_date':complete[-1]['date'], 'complete_observation_count':len(complete),
        'production_row':pr,'flows_row':fr,'detected_actual_mtd_mcm_d':actual,
        'production_mtd_matches_tracking':abs(hp-actual)<1e-8 if production.numeric(hp) else None,
        'actual_source':'Tracking dated daily raw destination observations, reconciled groups and raw total; contiguous from month start',
        'excluded_later_dates':[r['date'] for r in points if r['date']>complete[-1]['date']]}


def select(books, month=None, as_of=None):
    detected = discover(books)
    month = month or detected['reporting_month']
    observations = detected if month==detected['reporting_month'] else observation_context(books,month)
    as_of = as_of or observations['latest_complete_actual_date']
    date.fromisoformat(as_of)
    if as_of[:7] != month or as_of > observations['latest_complete_actual_date']:
        raise ValueError('As-of override must be in the reporting month and within complete actual observations (through '+observations['latest_complete_actual_date']+')')
    return month, as_of, {**detected,'active_reporting_month':month,'active_as_of':as_of,
        'active_observations':observations,
        'manual_override':month!=detected['reporting_month'] or as_of!=detected['latest_complete_actual_date']}


def candidate_snapshot_cutoff(context, registered_at):
    """Current snapshot reviews use its latest observations, not a rewound book.

    Registration can follow the last daily observation. Only an explicitly
    earlier review requires the workbook to have existed at that cutoff.
    Unknown contexts retain the historical-vintage safeguard.
    """
    return None if context.get('manual_override') is False else registered_at
