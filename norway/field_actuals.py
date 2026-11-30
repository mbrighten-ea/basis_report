"""Read-only marketed field gas observations, distinct from workbook estimates."""
import calendar
from datetime import datetime, timezone

from . import maintenance, production, sources

VERSION='field-actuals-1'
QUERY=r'sid:NPD\monthly_by_field\marketed_production energy_product=natural_gas unit=bcm row_level=field'


def normalize(capture, month, as_of):
    observations={}
    for record in capture['records']:
        metadata=record['fields']
        name=metadata.get('source_obj',{}).get('discovery_field_name')
        if (not record['sid'].startswith('NPD\\monthly_by_field\\marketed_production\\')
                or not record['sid'].endswith('\\gas-saleable') or not name
                or metadata.get('unit')!='bcm' or metadata.get('frequency')!='monthly'
                or metadata.get('lifecycle_stage')!='actual' or metadata.get('country')!='Norway'
                or metadata.get('energy_product')!='natural_gas'):
            raise ValueError('Incompatible marketed field gas source')
        identity=maintenance.key(name)
        if identity in observations:
            raise ValueError('Ambiguous marketed field identity')
        points={}
        for stamp,value in record['points'].items():
            period=stamp[:7]
            date=datetime.fromisoformat(stamp)
            if date.day!=1 or date.hour or date.minute or date.second:
                raise ValueError('Expected monthly date-labelled field observations')
            if period>=min(month,as_of[:7]):
                continue
            forecast_start=metadata.get('forecast_start_date')
            if forecast_start and period>=str(forecast_start)[:7]:
                continue
            if not production.numeric(value) or value<0:
                continue
            if period in points:
                raise ValueError('Duplicate marketed field observation month')
            points[period]=value
        observations[identity]={'field':name,'sid':record['sid'],'points_bcm':points}
    if not observations or not any(row['points_bcm'] for row in observations.values()):
        raise ValueError('No completed-month field observations')
    return {'sources':observations,'retrieved_at':capture['retrieved_at'],'as_of':as_of,
        'provider':'NPD via Shooju','original_publication_vintage':None}


def context(session, state, bundle, *, force=False):
    if bundle.get('actuals_replay'):
        return bundle
    month=bundle['reporting_month']
    manual=bundle.get('reporting_context',{}).get('manual_override')
    stamp=datetime.now(timezone.utc).isoformat()
    as_of=min(bundle['requested_as_of']+'T23:59:59+00:00',stamp) if manual else stamp
    identity={'reader':VERSION,'query':QUERY,'month':month,'as_of_day':as_of[:10]}
    key=(bundle['registration_id'],month,as_of[:10])
    results=session.setdefault('field_actuals_sessions',{})
    if force or key not in results:
        def load():
            from .analysis.maintenance_throughput_inputs import fetch_records
            year,number=map(int,month.split('-'))
            capture=fetch_records(sources.connection(),QUERY+' @asof:'+as_of[:19],
                start=f'{year-3:04}-{number:02}-01',end=month+'-01',series_limit=250)
            return normalize(capture,month,as_of)
        result=sources.cached_read(state,'operational',identity,load,force)
        prior=bundle.get('field_actuals',{})
        if not result.get('data') and prior.get('data'):
            result={**result,'data':prior['data'],'fallback':True}
        results[key]=result
    return {**bundle,'field_actuals':results[key]}


def merge(source, capture, book, column, model_rows):
    result={**source}
    records=(capture.get('data') or {}).get('sources',{})
    members=[records.get(maintenance.key(name)) for name in source['scope']]
    if capture.get('fallback') and records:
        result['actuals_source_status']='Shooju refresh unavailable; previous dated Shooju capture retained where matched'
    elif not capture.get('available'):
        result['actuals_source_status']='Shooju capture unavailable; dated workbook source retained'
    else:
        result['actuals_source_status']='Shooju observations where matched; workbook source elsewhere'
    if not members or any(member is None for member in members):
        if capture.get('available'):
            result['actuals_source_status']='Complete Shooju field-scope match unavailable; dated workbook source retained'
        return result
    common=set.intersection(*(set(member['points_bcm']) for member in members))
    common.intersection_update(model_rows)
    history={point['month']:{**point,'observation_source':'Workbook NPD_raw cache'} for point in source['history']}
    for period in sorted(common):
        volume=sum(member['points_bcm'][period] for member in members)
        days=calendar.monthrange(int(period[:4]),int(period[5:]))[1]
        row=model_rows.get(period)
        address=f'{column}{row}' if row else None
        cached=book['sheets']['Production mcm_d'].get(address,{}) if address else {}
        history[period]={'month':period,'mcm_d':volume*1000/days,'volume_bcm':volume,
            'source_type':'Reported actuals','independent_observation':True,'quality':'unverified',
            'observation_source':'NPD via Shooju','source_sids':[member['sid'] for member in members],
            'retrieved_at':capture['data']['retrieved_at'],'source_as_of':capture['data']['as_of'],
            'publication_verified':False,'source_cells':[],
            'model_cell':'Production mcm_d!'+address if address else None,
            'model_value':cached.get('value'),'model_state':'numeric' if production.numeric(cached.get('value')) else 'missing',
            'model_is_actual':bool('NPD_raw' in (cached.get('formula') or ''))}
    result['history']=[history[period] for period in sorted(history)]
    result['estimated_history']=[point for point in source['estimated_history'] if point['month'] not in common]
    result['effective_history']=sorted(result['history']+result['estimated_history'],key=lambda point:point['month'])
    return result
