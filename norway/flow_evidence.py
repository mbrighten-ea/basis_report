"""Read-only audit of the individual delivery series actually used by Tracking.

Delivery responses are descriptive. No coefficient is promoted to a production
loss without independently verified routing, timing and out-of-sample validation.
"""
import re
import statistics
from datetime import date,timedelta
import pandas as pd
from . import sources
from .production import numeric

VERSION='workbook-delivery-evidence-1'


def identifiers(book):
    return sorted({sid for c in book['sheets'].get('Tracking',{}).values()
        for text in [c.get('formula') or c.get('value')]
        if isinstance(text,str) for sid in re.findall(r'sid=(gassco\\[^}@]+)',text)})


def capture(state,sids,start,end,cutoff,force=False):
    def load():
        import shooju
        query='sid=('+','.join('"'+s+'"' for s in sids)+')@localize:Europe/Oslo@A:d@asof:'+cutoff
        rows=list(sources.connection().scroll(query,fields=['unit','frequency','lifecycle_stage','description','timezone','source','source_url','source_obj'],
            df=start,dt=end+'T23:59:59',max_points=-1,max_series=len(sids)+1,serializer=shooju.pd_series))
        if len(rows)>len(sids): raise ValueError('Delivery catalogue truncated')
        return {'records':[{'sid':r['series_id'].split('@')[0],'fields':r.get('fields',{}),
            'points':{str(t):float(v) for t,v in r.get('points',{}).items()}} for r in rows],
            'query_semantics':'Individual workbook SIDs; Oslo-local daily mean matching Tracking @A:d, never intraday SUM or energy conversion'}
    if not sids: return {'available':False,'data':None,'reason':'No Tracking delivery definitions'}
    return sources.cached_read(state,'historical',{'reader':'workbook-delivery-audit-1','sids':sids,
        'from':start,'through':end,'cutoff':cutoff},load,force)


def daily(records):
    rows,notes={},[]
    for r in records:
        f=r['fields']; sid=r['sid']
        if f.get('unit')!='mcm' or f.get('frequency')!='intraday' or f.get('lifecycle_stage')!='actual':
            notes.append({'sid':sid,'reason':'Unsupported delivery metadata; no automatic unit/energy conversion'})
            continue
        points={}
        for t,v in r.get('points',{}).items():
            stamp=pd.Timestamp(t)
            if stamp.hour or stamp.minute or stamp.second or not numeric(v) or v<0:
                notes.append({'sid':sid,'reason':'Invalid daily label/value'}); continue
            key=stamp.date().isoformat()
            if key in points: raise ValueError('Duplicate daily delivery observation')
            points[key]=v
        rows[sid]=points
    return rows,notes


def response(records,events):
    """Median pre/during/post delivery comparisons, retaining coincident events."""
    series,notes=daily(records); output=[]
    for event in events:
        active=sorted(d for d,v in event['daily_unavailable_mcm_d'].items() if v>0)
        if not active: continue
        first,last=date.fromisoformat(active[0]),date.fromisoformat(active[-1])
        before=[(first-timedelta(days=i)).isoformat() for i in range(1,8)]
        after=[(last+timedelta(days=i)).isoformat() for i in range(1,8)]
        coinciding=sorted({e['event_id'] for e in events if e['event_id']!=event['event_id'] and
            any(e['daily_unavailable_mcm_d'].get(d,0)>0 for d in active+before+after)})
        comparisons=[]
        for sid,p in series.items():
            if not all(d in p for d in before+active+after): continue
            pre,during,post=[statistics.median(p[d] for d in group) for group in (before,active,after)]
            comparisons.append({'sid':sid,'pre_median_mcm_d':pre,'during_median_mcm_d':during,
                'post_median_mcm_d':post,'during_minus_pre_mcm_d':during-pre,'post_minus_during_mcm_d':post-during})
        output.append({'event_id':event['event_id'],'asset':event['asset'],'from':active[0],'through':active[-1],
            'restriction_peak_mcm_d':max(event['daily_unavailable_mcm_d'].values()),'coincident_events':coinciding,
            'delivery_comparisons':comparisons,'attributable_production_loss_mcm_d':None,
            'basis':'Seven complete pre/post calendar days and all active days; medians, no missing-day zero fill',
            'limitation':'Descriptive delivery response only: site-to-route attribution, rerouting, linepack and coincident outages unresolved. No causal production-loss coefficient fitted.'})
    return output,notes


def audit(state,book,month,as_of,force=False):
    sids=identifiers(book)
    captured=capture(state,sids,f'{int(month[:4])-5}-01-01',as_of,as_of+'T23:59:59',force)
    records=(captured.get('data') or {}).get('records',[])
    normalized,notes=daily(records)
    coverage=[{'sid':sid,'daily_observation_count':len(p),'first_date':min(p,default=None),'last_date':max(p,default=None)} for sid,p in normalized.items()]
    # Distinct aliases can overlap. Preserve their source identity and never
    # manufacture an aggregate by adding both into the same route.
    measure_groups={}
    for r in records:
        measure=(r['fields'].get('source_obj') or {}).get('measure_point')
        if measure: measure_groups.setdefault(re.sub('[^a-z0-9]','',measure.lower()),[]).append(r['sid'])
    overlaps=[{'measure_point':k,'sids':v,'overlapping_dates':len(set.intersection(*(set(normalized.get(s,{})) for s in v)))} for k,v in measure_groups.items() if len(v)>1]
    return {'version':VERSION,'source_available':captured['available'],'source_identity':captured.get('identity'),
        'retrieved_at':captured.get('retrieved_at'),'series_coverage':coverage,'warnings':notes,'aliases':overlaps,
        'unit_basis':'Oslo-local daily means via the same @A:d operator as Tracking; source mcm/intraday metadata. No energy conversion or intraday summation.',
        'production_loss_coefficient':None,'calibrated':False,
        'limitation':'Current-vintage coverage audit only; not historical predictor data. Actual-labelled delivery series are not independent field production or unconstrained site throughput. Alias overlap prevents naive aggregation.'}


def event_study(state,book,samples,force=False):
    """Bounded material-event research, retained separately from forecast inputs."""
    selected=sorted((s for s in samples if s.get('complete') and s.get('new_unplanned_remaining_mcm_d',0)),
        key=lambda s:(-s['new_unplanned_remaining_mcm_d'],s['month']))[:3]
    cases=[]
    for s in selected:
        start=(date.fromisoformat(s['month']+'-01')-timedelta(days=7)).isoformat()
        end=s['outcome_cutoff'][:10]
        captured=capture(state,identifiers(book),start,end,s['outcome_cutoff'],force)
        events=[e for e in s.get('classification',{}).get('events',[]) if e.get('relevance')=='new unplanned event']
        capacities=event_capacities(state,events,start,end,s['outcome_cutoff'],force)
        from . import maintenance
        archived=maintenance.archive_events(state,s['month'],s['outcome_cutoff'])
        concurrent=(archived.get('data') or {}).get('events',s.get('classification',{}).get('events',[]))
        comparisons,notes=response((captured.get('data') or {}).get('records',[]),concurrent)
        cases.append({'month':s['month'],'source_available':captured['available'],'source_identity':captured.get('identity'),
            'origin_cutoff':s['origin_cutoff'],'outcome_cutoff':s['outcome_cutoff'],
            'new_unplanned_event_ids':[e['event_id'] for e in events],
            'concurrent_archive_complete':bool((archived.get('data') or {}).get('catalogue_complete')),
            'event_responses':[r for r in comparisons if r['event_id'] in {e['event_id'] for e in events}],
            'published_capacity_evidence':capacities,
            'warnings':notes,'physical_headroom_comparison':'Comparable site throughput/routing unavailable; no calibrated capacity-to-production factor'} )
    return {'cases':cases,'calibrated':False,'production_loss_coefficient':None,
        'limitation':'Retrospective descriptive delivery evidence, not a causal production model or historical predictor. Complete archived concurrent events are used where available; routing and other system changes remain unresolved.'}


def event_capacities(state,events,start,end,cutoff,force=False):
    from . import site_impacts
    ids=sorted({e['sid'].rsplit('\\',1)[0]+'\\'+kind for e in events for kind in site_impacts.CAPACITIES})
    def load():
        import shooju
        rows=list(sources.connection().scroll('sid=('+','.join('"'+s+'"' for s in ids)+')@asof:'+cutoff,
            fields=['unit','timezone','frequency','source_obj'],df=start,dt=end+'T23:59:59',max_points=-1,
            max_series=len(ids)+1,serializer=shooju.pd_series))
        if len(rows)>len(ids): raise ValueError('Historical capacity catalogue truncated')
        return {'records':[{'sid':r['series_id'].split('@')[0],'fields':r.get('fields',{}),
            'points':{str(t):float(v) for t,v in r.get('points',{}).items()}} for r in rows]}
    if not ids: return {'available':False,'sites':[],'warnings':[]}
    captured=sources.cached_read(state,'historical',{'reader':'event-impact-capacity-1','sids':ids,'from':start,'through':end,'cutoff':cutoff},load,force)
    parsed,warnings=site_impacts.triplets((captured.get('data') or {}).get('records',[]),cutoff)
    return {'available':captured['available'],'source_identity':captured.get('identity'),'warnings':warnings,
        'sites':[{'event_id':e['event_id'],'asset':e['asset'],
            'technical_range_mcm_d':[min(e['technical'].values()),max(e['technical'].values())],
            'available_range_mcm_d':[min(e['available'].values()),max(e['available'].values())],
            'headroom_production_loss_mcm_d':None,'basis':'Matched published event capacity; compatible unconstrained site throughput/routing not established by delivery series'} for e in parsed]}
