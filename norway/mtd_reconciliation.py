"""Compare source definitions/windows without changing either workbook's data."""
import calendar
import re
from . import production, sources
from .formulas import evaluate, tree
from .workbooks import cell, month_row


def capture_identity(hashes, month):
    return {'reader':'mtd-route-audit-1','month':month,'source_hashes':hashes}


def tracking_assessment(workbook_rows, observations=None):
    """Compare date-labelled actuals only; exclude the monthly forecast reference."""
    from .production_actuals import compare_tracking
    workbook=[{'date':r['date'],'actual_mcm_d':r.get('actual_mcm_d',r.get('total'))} for r in workbook_rows]
    observed=observations if observations is not None else workbook
    source={r['date']:r['actual_mcm_d'] for r in workbook}
    points={r['date']:r['actual_mcm_d'] for r in observed}
    dates=sorted(source.keys() & points.keys())
    mean=lambda values:sum(values)/len(values) if values else None
    audit=compare_tracking([{'date':r['date'],'total':r['actual_mcm_d']} for r in workbook],observed)
    differences=[{'date':d,'workbook_mcm_d':source[d],'actual_mcm_d':points[d],
        'difference_mcm_d':points[d]-source[d]} for d in dates if abs(points[d]-source[d])>1e-8]
    return {'comparison_basis':'dated-workbook-tracking','workbook_observations':workbook,
        'workbook_cached_mcm_d':mean(list(source.values())),
        'dashboard_mcm_d':mean(list(points.values())),'dashboard_days':len(points),'dashboard_dates':sorted(points),
        'dashboard_volume_bcm':sum(points.values())/1000,'matched_workbook_mcm_d':mean([source[d] for d in dates]),
        'matched_dashboard_mcm_d':mean([points[d] for d in dates]),
        'same_route_scope':True,'explained':not differences,'differences':differences,'alignment':audit,
        'notice':f'{len(dates)} matched dates; {len(differences)} captured-value differences; '+
            f'{len(points.keys()-source.keys())} additional live dates. Forecast reference excluded from actuals comparison.',
        'difference_mcm_d':mean([points[d]-source[d] for d in dates]),'unit':'mcm/d'}


def source_window(workbook_mtd, workbook_source, observations):
    """Separate HP's extra dates from different values on identical dates."""
    source={r['date']:r['actual_mcm_d'] for r in workbook_source}
    actual={r['date']:r['actual_mcm_d'] for r in observations}
    if not actual or not actual.keys()<=source.keys() or not production.numeric(workbook_mtd):return None
    source_mean=sum(source[d] for d in actual)/len(actual)
    actual_mean=sum(actual.values())/len(actual)
    return {'workbook_dates':sorted(source),'actual_dates':sorted(actual),
        'additional_workbook_dates':sorted(source.keys()-actual.keys()),
        'workbook_source_on_actual_dates_mcm_d':source_mean,'actual_mtd_mcm_d':actual_mean,
        'same_date_source_difference_mcm_d':source_mean-actual_mean,
        'additional_dates_effect_mcm_d':workbook_mtd-source_mean,
        'full_difference_mcm_d':workbook_mtd-actual_mean,
        'value_differences':[{'date':d,'workbook_source_mcm_d':source[d],'actual_mcm_d':actual[d]}
            for d in sorted(actual) if abs(source[d]-actual[d])>1e-8],
        'interpretation':'Numerical window/value reconciliation; source-value gaps are not silently corrected or certified as publication revisions'}


def assess(books, month, as_of, daily, capture=None):
    p,f=books['production'],books['flows']
    row=month_row(p,production.SHEET,'E',month)
    formula=cell(p,production.SHEET,production.actuals_address(p,row),True)
    cached=cell(p,production.SHEET,production.actuals_address(p,row))
    try:
        reproduced=evaluate(tree(formula),lambda sn,a:cell(p,sn,a),production.SHEET)
    except (ValueError,TypeError,KeyError,IndexError): reproduced=None
    # Follow the sheet in the active INDEX, then identify its rate/volume labels.
    match=re.search(r"INDEX\((?:'([^']+)'|([A-Za-z_]+))!",formula or '',re.I)
    sheet=(match[1] or match[2]) if match else None
    cells=p['sheets'].get(sheet,{})
    raw_row=next((int(a[1:]) for a,c in cells.items() if re.fullmatch(r'A\d+',a)
                  and isinstance(c.get('value'),str) and c['value'][:10]==month+'-01'),None)
    volume_col=next((re.sub(r'\d+','',a) for a,c in cells.items()
                     if c.get('value')=='bcm/m' and re.fullmatch(r'[A-Z]+5',a)),None)
    volume=cell(p,sheet,volume_col+str(raw_row)) if raw_row and volume_col else None
    denominator=volume*1000/cached if production.numeric(volume) and production.numeric(cached) and cached>0 else None
    implied_days=round(denominator) if denominator is not None and abs(denominator-round(denominator))<1e-7 else None
    routes=lambda text:sorted(re.findall(r'\{\{sid=([^}@]+)',text or '',re.I))
    rate_expression=next((c['value'] for a,c in cells.items() if re.fullmatch(r'B\d+',a)
                          and isinstance(c.get('value'),str) and c['value'].endswith('@A:d@A:M')),None)
    same_routes=routes(rate_expression)==routes(cell(f,'Tracking','B1')) if rate_expression else None
    observed=sum(r['total'] for r in daily)/len(daily) if daily else None
    result={'workbook_cached_mcm_d':cached,'workbook_reproduced_mcm_d':reproduced,
        'workbook_formula':formula,'workbook_volume_bcm':volume,'workbook_implied_days':implied_days,
        'dashboard_mcm_d':observed,'dashboard_volume_bcm':sum(r['total'] for r in daily)/1000,
        'dashboard_days':len(daily),'dashboard_dates':[r['date'] for r in daily],
        'same_route_scope':same_routes,'source_rate_expression':rate_expression,
        'difference_mcm_d':cached-observed if production.numeric(cached) and observed is not None else None,
        'matched_workbook_mcm_d':None,'matched_dashboard_mcm_d':observed,'components':[],
        'explained':False,'window_policy':'Use loaded Tracking observations through selected cutoff; keep real zeros and source date labels',
        'unit':'mcm/d; summed daily mcm / number of included dates',
        'notice':None,'capture_cutoff':None}
    if production.numeric(cached) and observed is not None and abs(cached-observed)<1e-8 and same_routes is not False:
        result.update(explained=True,matched_workbook_mcm_d=observed)
    data=(capture or {}).get('data') or {}
    points=data.get('points',{})
    # Captures are diagnostic evidence, never appended to the loaded observations.
    if points and same_routes and all(r['date'] in points for r in daily):
        all_dates=sorted(points)
        rate=sum(points.values())/len(points)
        if abs(rate-cached)<1e-8 and production.numeric(volume) and abs(sum(points.values())/1000-volume)<1e-8:
            matched=sum(points[r['date']] for r in daily)/len(daily)
            revisions=[{'date':r['date'],'kind':'source revision','volume_change_mcm':points[r['date']]-r['total']}
                       for r in daily if abs(points[r['date']]-r['total'])>1e-8]
            extras=[{'date':d,'kind':'additional source date','volume_mcm':points[d]} for d in all_dates
                    if d not in result['dashboard_dates']]
            result.update(explained=True,matched_workbook_mcm_d=matched,components=revisions+extras,
                workbook_source_observations=[{'date':d,'actual_mcm_d':points[d]} for d in all_dates],
                matched_difference_mcm_d=matched-observed,capture_cutoff=data.get('cutoff'),
                current_source_on_loaded_dates_mcm_d=matched,route_revisions=data.get('route_revisions',[]),
                workbook_dates=all_dates,refresh_effect_mcm_d=matched-observed,
                additional_dates_effect_mcm_d=cached-matched)
            earlier=data.get('earlier_points',{})
            if all(r['date'] in earlier and abs(earlier[r['date']]-r['total'])<1e-8 for r in daily):
                result.update(matched_workbook_mcm_d=sum(earlier[r['date']] for r in daily)/len(daily),
                    matched_difference_mcm_d=0.,matched_cutoff=data.get('earlier_cutoff'))
    if not result['explained']:
        result['notice']='The workbook MTD and loaded daily MTD differ; source dates or revisions remain unresolved. Residual-filling suggestions are unvalidated.'
    elif abs(result['difference_mcm_d'] or 0)>1e-8:
        result['notice']='The two MTD calculations use different source dates or revisions; the dashboard uses loaded daily observations through '+as_of+'.'
    return result


def saved_capture(state, hashes, month):
    # This read is always offline, even during a live review. Capture is explicit.
    with sources.read_policy(False):
        return sources.cached_read(state,'historical',capture_identity(hashes,month),lambda:None)
