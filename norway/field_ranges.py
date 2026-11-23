"""Exploratory reported deviations around this workbook's own field trajectory.

These are revised-workbook diagnostics, never forecast-vintage validation or
physical capacity. Missing profile reconstruction leaves the range unknown.
"""
import calendar
import statistics
from openpyxl.formula.translate import Translator
from . import production
from .formulas import evaluate, tree
from .field_construction import month_index
from .workbooks import cell


def expected_history(book, row, field, construction, source, month):
    """Translate the active forecast method, not historical actual branches.

    Current-row helper formulas are translated together; old reference months
    remain cached boundaries. Reject a path consuming the observation it tests.
    Existing current manual judgement is held separately, exactly once.
    """
    trace=construction['reproduction'].get('trace',{})
    templates={name.split('!')[-1]:v['formula'] for name,v in trace.items()
        if name.startswith(production.SHEET+'!') and not v.get('boundary') and v.get('formula')}
    templates[field['column']+str(row)]=field.get('formula')
    dates={str(cell(book,production.SHEET,'E'+str(r)))[:7]:r for r in range(max(24,row-36),row)}
    points=[]
    manual=construction.get('existing_manual_mcm_d') or 0.
    for point in source.get('history',[]):
        if not 0<month_index(month)-month_index(point['month'])<=24: continue
        r=dates.get(point['month'])
        if not r: continue
        formulas={a.replace(str(row),str(r)):Translator(f,origin=a).translate_formula(a.replace(str(row),str(r)))
            for a,f in templates.items() if f}
        memo={}; visiting=set()
        def resolve(sheet,address):
            name=sheet+'!'+address
            if name in point.get('source_cells',[]): raise ValueError('Profile consumes its own observation')
            if sheet!=production.SHEET or address not in formulas: return cell(book,sheet,address)
            if address in memo:return memo[address]
            if address in visiting:raise ValueError('Profile cycle')
            visiting.add(address)
            value=evaluate(tree(formulas[address]),resolve,sheet)
            visiting.remove(address);memo[address]=value
            return value
        try:
            value=resolve(production.SHEET,field['column']+str(r))-manual
            if production.numeric(value) and value>0:
                points.append({**point,'expected_profile_mcm_d':value,
                    'profile_formula':formulas[field['column']+str(r)],
                    'profile_basis':'Active workbook formula translated using revised cached boundaries; current manual input separated'})
        except (ValueError,TypeError,IndexError,KeyError,ZeroDivisionError,AttributeError):continue
    return points


def percentile(values, q):
    values=sorted(values); location=(len(values)-1)*q
    lower=int(location);upper=min(lower+1,len(values)-1)
    return values[lower]+(values[upper]-values[lower])*(location-lower)


def comparable_range(points, current, month, facts=(), events=(), manual=0.):
    """P10/P90 and P20/P80 sensitivity, with transparent exclusion receipts."""
    regime=max([str(f.get('regime_from','0000-00'))[:7] for f in facts]+
        [str(f.get('commissioned','0000-00'))[:7] for f in facts]+['0000-00'])
    suitable=[];excluded=[]
    for p in points:
        reason=None
        age=month_index(month)-month_index(p['month'])
        expected=p.get('expected_profile_mcm_d')
        if not 0<age<=24:reason='Outside preceding 24 months'
        elif p.get('source_type')=='Estimated actuals' or not p.get('independent_observation',True):reason='Estimate is not an independent observation'
        elif p['month']<regime:reason='Before identified operating regime'
        elif p.get('maintenance_disruption') or any(e.get('start','9999')[:7]<=p['month']<=e.get('end_inclusive','0000')[:7] for e in events):reason='Identified maintenance or restriction'
        elif p.get('regime_change'):reason='Identified regime change'
        elif not production.numeric(expected) or expected<=0:reason='Expected workbook profile unavailable'
        elif not production.numeric(p.get('mcm_d')) or p['mcm_d']<=0:reason='Zero/missing output; normal operation not established'
        if reason:excluded.append({'month':p['month'],'reason':reason});continue
        suitable.append({**p,'relative_deviation':p['mcm_d']/expected-1})
    result={'window_months':24,'minimum_reported_observations':12,'count':len(suitable),
        'observations':suitable,'excluded':excluded,'available':False,'lower_mcm_d':None,'upper_mcm_d':None,
        'sensitivity':None,'interpretation':'Exploratory P10/P90 of reported deviations from the active workbook profile; not physical bounds or calibrated confidence intervals',
        'validation':'Revised cached workbook diagnostic; historical forecast vintages not established'}
    core=current-manual if production.numeric(current) else None
    if len(suitable)<12 or not production.numeric(core) or core<=0:
        result['limitation']='At least 12 comparable reported months and a positive reconstructed profile are required';return result
    deviations=[p['relative_deviation'] for p in suitable]
    def rate(q):return max(0.,core*(1+percentile(deviations,q))+manual)
    result.update(available=True,lower_mcm_d=rate(.1),upper_mcm_d=rate(.9),
        sensitivity={'percentiles':[20,80],'lower_mcm_d':rate(.2),'upper_mcm_d':rate(.8)},
        median_relative_deviation=statistics.median(deviations))
    return result
