"""Vintage-safe site capacity evidence and explicit headroom accounting.

Published event capacity is not unconstrained throughput. No field forecast or
exit nomination is promoted to site actuals. Unknown routing/operating scope
prevents automatic production deductions, while retaining the capacity evidence.
"""
from datetime import date, datetime, timedelta, timezone
import statistics

import pandas as pd

from . import maintenance, sources
from .production import numeric

VERSION = 'site-impact-2'
PRINCIPLES = 'https://gassco.eu/wp-content/uploads/2023/04/principles-for-publication_rev-01.12.2020.pdf'
CAPACITIES = ('Technical Capacity', 'Available Capacity', 'Unavailable Capacity')


def capture(state, month, cutoff, events, force=False):
    """Read only sibling capacity records of already-disclosed relevant events."""
    tables = ('EVENTS - Fields and Processing Plants', 'EVENTS - Exit terminals')
    # Event SIDs carry the table: St Fergus belongs to exit terminals.
    def event_table(event):
        parts = event.get('sid', '').split('\\')
        matched = [table for table in tables if table in parts]
        if len(matched) == 1:
            return matched[0]
        table = event.get('source_table') or event.get('table')
        if table in tables:
            return table
        if parts == ['']:
            return tables[0]  # Legacy field/plant fixtures without SIDs.
        return None  # Preserve the event schedule; missing mapping is not zero impact.
    identities = [list(item) for item in sorted({(e['event_id'], event_table(e)) for e in events},key=repr)]
    unknown_tables = [identifier for identifier,table in identities if table is None]
    def with_limitation(result):
        if unknown_tables:
            return {**result,'reader_limitation':'Source table unresolved for '+', '.join(unknown_tables)}
        return result
    ids = sorted({identifier for identifier, _ in identities})
    if not ids:
        return {'available':True,'data':{'records':[],'cutoff':cutoff},'identity':{'event_ids':[]}}
    identity = {'reader':'site-capacity-records-2','month':month,'cutoff':cutoff,
        'event_tables':identities}
    # Immutable legacy captures contain useful exact-cutoff evidence. Reuse them
    # offline, with their gaps visible; only explicit retry upgrades an old capture.
    legacy = {'reader':'site-capacity-records-1','month':month,'cutoff':cutoff,
        'event_ids':sorted({e['event_id'] for e in events if e['end_inclusive']>cutoff[:10]})}
    if not force:
        with sources.read_policy(False):
            current = sources.cached_read(state,'historical',identity,lambda:None)
            previous = sources.cached_read(state,'historical',legacy,lambda:None)
        if current.get('available'): return with_limitation(current)
        if previous.get('available'):
            return {**previous,'reader_limitation':'Legacy fields/plants-only capture; exit-terminal and elapsed-event triplets require explicit retry'}
    def load():
        import shooju
        conn, records = None, []
        for identifier, table in identities:
            if table is None:
                continue
            if conn is None:
                conn = sources.connection()
            if any(c not in '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-' for c in identifier):
                raise ValueError('Unverified event identifier')
            query = (r'sid:gassco\past_events source_obj.table="'+table+'" '
                     'source_obj.event_id="'+identifier+'" @asof:'+cutoff)
            rows = list(conn.scroll(query,fields=['source_obj','unit','frequency','timezone','source_url'],
                df=(date.fromisoformat(month+'-01')-timedelta(days=1)).isoformat(),
                dt=maintenance.calendar_dates(month)[-1]+'T23:59:59',max_points=-1,max_series=10,serializer=shooju.pd_series))
            if len(rows)>=10:
                raise ValueError('Site capacity catalogue truncated')
            for row in rows:
                records.append({'sid':row['series_id'].split('@')[0],'fields':row.get('fields',{}),
                    'points':{str(d):float(v) for d,v in row.get('points',{}).items()}})
        return {'records':records,'cutoff':cutoff}
    return with_limitation(sources.cached_read(state,'historical',identity,load,force))


def utc(value):
    stamp = pd.Timestamp(value)
    return stamp.tz_localize('UTC') if stamp.tzinfo is None else stamp.tz_convert('UTC')


def triplets(records, cutoff):
    """Match revision/asset/time/unit boundaries before any arithmetic."""
    grouped, warnings = {}, []
    for record in records:
        fields = record.get('fields',{})
        meta = fields.get('source_obj') or {}
        try:
            publication = datetime.fromisoformat(meta['publication_date_time'])
            if publication.tzinfo is None or publication.astimezone(timezone.utc)>datetime.fromisoformat(cutoff).replace(tzinfo=timezone.utc):
                raise ValueError('Publication after selected cutoff or timezone unknown')
            kind = meta['capacity_type']
            if kind not in CAPACITIES:
                continue
            if fields.get('unit') not in ('mcm_d','mcm/d') or fields.get('timezone')!='Europe/Oslo':
                raise ValueError('Incompatible site capacity units/timezone')
            if meta.get('event_status')=='Dismissed':
                continue
            points={utc(t):v for t,v in record['points'].items()}
            if not points or any(not numeric(v) or v<0 for v in points.values()):
                raise ValueError('Missing or invalid capacity points')
            # Reuse the validated hourly-interval / DST adapter, not a daily SUM.
            maintenance.event_daily(record['points'],fields,cutoff[:7])
            identity=(meta['event_id'],meta['affected_asset_or_unit'],int(meta['revision']),meta['publication_date_time'])
            grouped.setdefault(identity,{})[kind]={**record,'points':points}
        except (ValueError,KeyError,TypeError) as exc:
            warnings.append({'sid':record.get('sid'),'reason':str(exc)})
    latest={}
    for identity, kinds in grouped.items():
        if set(kinds)!=set(CAPACITIES):
            warnings.append({'event_id':identity[0],'reason':'Incomplete matching capacity triplet'})
            continue
        c,a,u=(kinds[k]['points'] for k in CAPACITIES)
        if not (set(c)==set(a)==set(u)) or any(abs(c[t]-a[t]-u[t])>1e-6 for t in c):
            warnings.append({'event_id':identity[0],'reason':'Capacity identity or interval alignment failed'})
            continue
        key=identity[:2]
        if key not in latest or identity[2]>latest[key]['revision']:
            latest[key]={'event_id':identity[0],'asset':identity[1],'revision':identity[2],
                'publication_at':identity[3],'technical':c,'available':a,'unavailable':u,
                'metadata':kinds[CAPACITIES[0]]['fields']['source_obj']}
    return list(latest.values()),warnings


def operating_valid(record, cutoff):
    """Only comparable, vintage-safe site operating evidence authorises a loss."""
    c,q=record.get('effective_capacity_mcm_d'),record.get('normal_throughput_mcm_d')
    return (numeric(c) and numeric(q) and 0<=q<=c and c>0 and record.get('unit')=='mcm/d'
        and record.get('as_of','9999')<=cutoff[:10] and record.get('reporting_month')==cutoff[:7]
        and all(record.get(k) is True for k in ('scope_verified','throughput_verified','capacity_verified',
            'baseline_reconciled','overlap_reconciled','routing_reconciled'))
        and bool(record.get('overlap_group')) and bool(record.get('provenance')))


def loss_profiles(events, operating, month):
    """Screen binding capacity before averaging; integrate intervals into Oslo days.

    Max across serial restrictions on the same declared physical gas group; sum
    only independently reconciled groups. This is not a network optimiser.
    """
    dates=maintenance.calendar_dates(month)
    bounds=[pd.Timestamp(d,tz='Europe/Oslo').tz_convert('UTC') for d in dates]
    end=(pd.Timestamp(dates[-1],tz='Europe/Oslo')+pd.DateOffset(days=1)).tz_convert('UTC')
    bounds.append(end)
    changes={}
    for index,event in enumerate(events):
        for start,value in event['unavailable'].items():
            stop=start+pd.Timedelta(hours=1)
            start,stop=max(start,bounds[0]),min(stop,end)
            if start<stop:
                changes.setdefault(start,[]).append((index,value))
                changes.setdefault(stop,[]).append((index,None))
    timeline=sorted(set(bounds)|set(changes))
    active={}; volumes={asset:{d:0. for d in dates} for asset in operating}
    groups=sorted({r['overlap_group'] for r in operating.values()})
    net={g:{d:0. for d in dates} for g in groups}
    for start,stop in zip(timeline,timeline[1:]):
        # End intervals before replacing an event by its next hourly value.
        for i,value in sorted(changes.get(start,[]),key=lambda x:x[1] is not None):
            if value is None: active.pop(i,None)
            else: active[i]=value
        day=start.tz_convert('Europe/Oslo').date().isoformat()
        weight=(stop-start).total_seconds()/((pd.Timestamp(day,tz='Europe/Oslo')+pd.DateOffset(days=1))-pd.Timestamp(day,tz='Europe/Oslo')).total_seconds()
        losses={}
        for asset,r in operating.items():
            unavailable=max((v for i,v in active.items() if events[i]['asset']==asset),default=0.)
            losses[asset]=max(0.,r['normal_throughput_mcm_d']-max(0.,r['effective_capacity_mcm_d']-unavailable))
            volumes[asset][day]+=losses[asset]*weight
        for group in groups:
            net[group][day]+=max((losses[a] for a,r in operating.items() if r['overlap_group']==group),default=0.)*weight
    return volumes,{d:sum(net[g][d] for g in groups) for d in dates}


def assess(captured, evidence, diagnostics, operating_evidence=()):
    month,cutoff=diagnostics['data_as_of'][:7],diagnostics['data_as_of']+'T23:59:59'
    events,warnings=triplets((captured.get('data') or {}).get('records',[]),cutoff)
    disclosed = (evidence.get('events',{}).get('data') or {}).get('events',[])
    expected={e['event_id'] for e in disclosed}
    missing=expected-{e['event_id'] for e in events}
    missing_future = sorted({e['event_id'] for e in disclosed if e['event_id'] in missing
        and e['end_inclusive']>diagnostics['data_as_of']})
    missing_elapsed = sorted(missing-set(missing_future))
    if missing:
        warnings.append({'reason':'Matching capacity triplets missing for '+', '.join(sorted(missing))})
    future=[d for d in maintenance.calendar_dates(month) if d>diagnostics['data_as_of']]
    rows=[]; operating={}; assets=sorted({e['asset'] for e in events})
    for asset in assets:
        items=[e for e in events if e['asset']==asset]
        capacities=[v for e in items for t,v in e['available'].items() if t.tz_convert('Europe/Oslo').date().isoformat() in future]
        tech=[v for e in items for t,v in e['technical'].items() if t.tz_convert('Europe/Oslo').date().isoformat() in future]
        candidate=next((r for r in operating_evidence if r.get('asset')==asset and operating_valid(r,cutoff)),None)
        if candidate: operating[asset]=candidate
        rows.append({'asset':asset,'available_capacity_range_mcm_d':[min(capacities),max(capacities)] if capacities else None,
            'technical_capacity_range_mcm_d':[min(tech),max(tech)] if tech else None,
            'expected_throughput_mcm_d':candidate['normal_throughput_mcm_d'] if candidate else None,
            'potential_production_loss_remaining_mcm_d':None,'incremental_production_loss_remaining_mcm_d':None,
            'status':'unresolved','basis':'Published event-hour capacity; compatible unconstrained site throughput, effective routing and baseline attribution missing',
            'event_ids':[e['event_id'] for e in items], 'reasons':sorted({e['metadata'].get('reason_for_the_unavailability','Not disclosed') for e in items})})
    missing_assets = sorted({e['asset'] for e in disclosed if e['event_id'] in missing}-set(assets))
    for asset in missing_assets:
        rows.append({'asset':asset,'available_capacity_range_mcm_d':None,'technical_capacity_range_mcm_d':None,
            'expected_throughput_mcm_d':None,'potential_production_loss_remaining_mcm_d':None,
            'incremental_production_loss_remaining_mcm_d':None,'status':'capacity evidence missing',
            'basis':'Event schedule retained; matching site capacity/throughput and baseline attribution unavailable',
            'event_ids':[e['event_id'] for e in disclosed if e['asset']==asset], 'reasons':[]})
    profiles,net=loss_profiles(events,operating,month) if operating else ({},{})
    observed=[r['date'] for r in diagnostics.get('observations',[])] or maintenance.calendar_dates(month)[:diagnostics['elapsed_days']]
    for row in rows:
        asset=row['asset']
        if asset in profiles and future:
            base=statistics.mean(profiles[asset][d] for d in observed)
            remaining=statistics.mean(profiles[asset][d] for d in future)
            row.update(potential_production_loss_remaining_mcm_d=remaining,
                incremental_production_loss_remaining_mcm_d=remaining-base,status='headroom estimated',
                basis=operating[asset]['provenance'],daily_potential_loss_mcm_d=profiles[asset])
    complete=bool(assets and len(operating)==len(assets) and not warnings and captured.get('available') and diagnostics['complete_daily_coverage'])
    baseline=statistics.mean(net[d] for d in observed) if complete else None
    delta={d:net[d]-baseline for d in future} if complete else None
    # The Gassco entry aggregate already nets dependencies. Compare capacity
    # envelopes only; this does not establish a capacity-to-gas relationship.
    asset_daily={asset:{d:0. for d in future} for asset in assets}
    for event in events:
        daily=maintenance.event_daily({str(t):v for t,v in event['unavailable'].items()},
            {'unit':'mcm_d','timezone':'Europe/Oslo','frequency':'hourly'},month)
        for d in future:
            asset_daily[event['asset']][d]=max(asset_daily[event['asset']][d],daily.get(d,0.))
    aggregate={r['date']:r.get('unavailability_mcm_d') for r in evidence.get('daily_unavailability',[])}
    comparison=[{'date':d,'entry_unavailable_mcm_d':aggregate[d],
        'largest_asset_envelope_mcm_d':max((v[d] for v in asset_daily.values()),default=0.),
        'sum_asset_envelopes_mcm_d':sum(v[d] for v in asset_daily.values())}
        for d in future if numeric(aggregate.get(d))]
    from . import known_maintenance
    return {'version':VERSION,'source_available':bool(captured.get('available')),'source_identity':captured.get('identity'),
        'schedule_loaded':bool(evidence.get('known_future_schedule_complete')),
        'capacity_records_complete':bool(captured.get('available') and not missing and not warnings),
        'production_impact_quantified':complete,'missing_future_capacity_event_ids':missing_future,
        'missing_elapsed_capacity_event_ids':missing_elapsed,
        'throughput_unresolved_sites':sorted(set(assets+missing_assets)-set(operating)),
        'coverage_counts':{'matched_events':len(events),'missing_future_event_triplets':len(missing_future),
            'missing_elapsed_event_triplets':len(missing_elapsed),'unresolved_site_throughput':len(set(assets+missing_assets)-set(operating))},
        'reader_limitation':captured.get('reader_limitation'),
        'schedule_diagnostic':known_maintenance.schedule(evidence, diagnostics),
        'retrieved_at':captured.get('retrieved_at'),'reporting_month':month,'as_of':diagnostics['data_as_of'],
        'sites':rows,'matched_events':len(events),'warnings':warnings,'complete':complete,
        'known_incremental_daily_loss_mcm_d':delta,'baseline_potential_loss_mcm_d':baseline,
        'quantified_daily_production_loss_mcm_d':net,
        'quantified_operating_sites':sorted(operating),
        'aggregate_capacity_comparison':{'daily':comparison,
            'basis':'Entry capacity aggregate nets upstream/processing dependencies. Asset envelopes are diagnostics, not additive gas losses; matching throughput/routing is required before constraining gas impacts.'},
        'interpretation':'Signed incremental loss relative to observed-MTD restrictions; negative values are recoveries. No site losses are added without reconciled physical groups.',
        'principles_url':PRINCIPLES,'known_loss_status':'headroom estimate' if complete else 'known-site production impact unresolved; not assumed zero'}


def replay(capacity_forecast, diagnostics):
    """Replay only training events with operating evidence known at their origin.

    Current site capacities/forecasts cannot be transferred into historical cases.
    The raw origin/outcome triplets and explicit operating evidence are optional
    source-backed sample inputs; absent inputs leave the heuristic hierarchy intact.
    """
    results=[]
    for sample in capacity_forecast.get('samples',[]):
        case=sample.get('site_replay_evidence') or {}
        if not (sample.get('complete') and sample['outcome_cutoff']<diagnostics['data_as_of']+'T23:59:59'
                and sample['remaining_days']==diagnostics['remaining_days'] and sample.get('classification',{}).get('supported')):
            continue
        before,a=triplets(case.get('origin_records',[]),sample['origin_cutoff'])
        after,b=triplets(case.get('outcome_records',[]),sample['outcome_cutoff'])
        new_ids={e['event_id'] for e in sample['classification'].get('events',[]) if e.get('relevance')=='new unplanned event' and e.get('new_family')}
        new=[e for e in after if e['event_id'] in new_ids]
        operating={r['asset']:r for r in case.get('operating_evidence',[]) if operating_valid(r,sample['origin_cutoff'])}
        required={e['asset'] for e in before+new}
        if a or b or not case.get('catalogue_complete') or not new_ids<={e['event_id'] for e in new} or not required<=set(operating):
            continue
        if any(utc(e['publication_at'])<=utc(sample['origin_cutoff']) for e in new):
            continue  # A previously disclosed event is not newly announced risk.
        _,known=loss_profiles(before,operating,sample['month'])
        _,combined=loss_profiles(before+new,operating,sample['month'])
        dates=[d for d in maintenance.calendar_dates(sample['month']) if d>sample['review_date']]
        loss=statistics.mean(max(0.,combined[d]-known[d]) for d in dates)
        results.append({'month':sample['month'],'origin_cutoff':sample['origin_cutoff'],'outcome_cutoff':sample['outcome_cutoff'],
            'production_loss_remaining_mcm_d':loss,'source_basis':'Vintage-verified site capacity triplets and origin operating evidence; overlapping physical groups netted before averaging'})
    supported=bool(len(results)>=3 and len(results)==capacity_forecast.get('sample_count') and diagnostics['remaining_days'])
    values=[r['production_loss_remaining_mcm_d'] for r in results]
    central=(statistics.median(values) if capacity_forecast.get('method')=='Median' else statistics.mean(values)) if supported else None
    return {'supported':supported,'samples':results,'sample_count':len(results),'central_remaining_loss_mcm_d':central,
        'limitation':'All fitted capacity samples need comparable historical site/operating scope. Missing cases are not zero loss and current capacity cannot fill historical gaps.'}
