"""Comparable capacity-exposure accounting, separate from gas-loss assumptions.

A small conditional analogue comparator is accepted only after common rolling
holdouts beat direct signed revisions. No capacity target is a gas-loss estimate.
"""
import statistics
import json
from copy import deepcopy
from functools import lru_cache
from .production import numeric
from . import maintenance_forecast as empirical

VERSION='total-maintenance-1'
MIN_TRAINING=6
NEIGHBOURS=3


def sample(row):
    origin,outcome=row.get('origin_profile_mcm_d',[]),row.get('outcome_profile_mcm_d',[])
    remaining=row['remaining_days']; elapsed=len(origin)-remaining
    if not row.get('complete') or elapsed<=0 or remaining<=0 or len(origin)!=len(outcome) or any(
            not numeric(v) or v<0 for v in origin+outcome): return None
    return {**row,'realised_mean':statistics.mean(origin[:elapsed]),
        'known_mean':statistics.mean(origin[elapsed:]),'final_future_mean':statistics.mean(outcome[elapsed:]),
        'past_revision_exposure_mcm':sum(outcome[:elapsed])-sum(origin[:elapsed])}


def analogue(train, realised, known):
    """Three nearest seasonal operating/schedule states, with no extrapolation."""
    if len(train)<MIN_TRAINING: return None
    features=('realised_mean','known_mean'); current=(realised,known)
    if any(not min(s[k] for s in train)<=value<=max(s[k] for s in train) for k,value in zip(features,current)):
        return None
    scales=[]
    for k in features:
        values=[s[k] for s in train]; median=statistics.median(values)
        scales.append(max(statistics.median(abs(v-median) for v in values),1.))
    ordered=sorted(train,key=lambda s:(sum(abs(s[k]-v)/scale for k,v,scale in zip(features,current,scales)),s['origin_cutoff']))
    selected=ordered[:NEIGHBOURS]
    return {'future_rate_mcm_d':statistics.median(s['final_future_mean'] for s in selected),
        'neighbours':[s['month'] for s in selected],'training_sample_count':len(train),
        'conditioning':{'realised_mean_mcm_d':realised,'announced_future_mean_mcm_d':known},
        'calculation':'Median final remaining-period capacity rate of three nearest same-season origin states, distance scaled by historical MAD; no extrapolation'}


def compare(samples,month,as_of,remaining):
    """Pure bounded cache includes exact frozen arrays, dates and horizon."""
    keys=('month','origin_cutoff','outcome_cutoff','remaining_days','complete',
        'remaining_days_rate_revision_mcm_d','origin_profile_mcm_d','outcome_profile_mcm_d')
    payload=json.dumps([{k:s[k] for k in keys if k in s} for s in samples],sort_keys=True)
    return deepcopy(_comparison(payload,month,as_of,remaining))


@lru_cache(maxsize=64)
def _comparison(payload,month,as_of,remaining):
    samples=json.loads(payload)
    usable=[s for row in samples if (s:=sample(row)) is not None and s['outcome_cutoff']<as_of+'T23:59:59']
    predictions=[]
    for test in sorted(usable,key=lambda s:s['origin_cutoff']):
        if test['remaining_days']!=remaining: continue
        train=empirical.eligible(usable,test['origin_cutoff'],int(test['month'][5:]),remaining,'Same season','remaining_days_rate_revision_mcm_d')
        a=analogue(train,test['realised_mean'],test['known_mean'])
        if a is None: continue
        b=empirical.estimate(usable,test['month'],test['origin_cutoff'][:10],remaining)
        if not b['supported']: continue
        realised=(test['final_future_mean']-test['known_mean'])*remaining
        for method,rate in (('A',a['future_rate_mcm_d']-test['known_mean']),('B',b['central_remaining_mcm_d'])):
            error=rate*remaining-realised
            predictions.append({'month':test['month'],'review_cutoff':test['origin_cutoff'],'method':method,
                'latest_training_outcome':max(s['outcome_cutoff'] for s in train),
                'predicted_net_exposure_mcm':rate*remaining,'realised_net_exposure_mcm':realised,
                'error_exposure_mcm':error,'final_month_error_mcm_d':error/len(test['origin_profile_mcm_d']),
                'direct_estimator':{'method':b['method'],'scope':b['sample_scope']} if method=='B' else a})
    scores=[]
    for method in ('A','B'):
        group=[r for r in predictions if r['method']==method]
        if group:
            scores.append({'method':method,'holdout_count':len(group),
                'mae_net_exposure_mcm':statistics.mean(abs(r['error_exposure_mcm']) for r in group),
                'mae_final_month_mcm_d':statistics.mean(abs(r['final_month_error_mcm_d']) for r in group),
                'bias_exposure_mcm':statistics.mean(r['error_exposure_mcm'] for r in group)})
    return usable,{'predictions':predictions,'scores':scores,
        'definition':'Common rolling-origin holdouts; training outcomes strictly before each review. Final-month target fixes realised exposure at its review vintage and adds final future exposure.',
        'limitation':'Final-total and future-change errors share the same numerator; they are not independent validation. Retrospective revisions to elapsed days are reported separately.'}


def reconcile(evidence,diagnostics,net,new,allow_analogue=True):
    month,as_of=diagnostics['data_as_of'][:7],diagnostics['data_as_of']; remaining=diagnostics['remaining_days']
    days=diagnostics['days_in_month']; elapsed=diagnostics['elapsed_days']
    values={r['date']:r.get('unavailability_mcm_d') for r in evidence.get('daily_unavailability',[])}
    dates=[month+f'-{d:02}' for d in range(1,days+1)]
    past=[values.get(d) for d in dates[:elapsed]]; future=[values.get(d) for d in dates[elapsed:]]
    good=lambda xs:all(numeric(v) and v>=0 for v in xs)
    realised=sum(past) if good(past) else None; announced=sum(future) if good(future) else None
    usable,validation=compare(evidence.get('forecast_history',{}).get('samples',[]),month,as_of,remaining)
    train=empirical.eligible(usable,as_of+'T23:59:59',int(month[5:]),remaining,'Same season','remaining_days_rate_revision_mcm_d')
    a=analogue(train,realised/elapsed,announced/remaining) if realised is not None and announced is not None and remaining else None
    b=net.get('central_remaining_mcm_d') if net.get('supported') else None
    scores={s['method']:s for s in validation['scores']}
    select_a=bool(allow_analogue and a and set(scores)=={'A','B'} and scores['A']['holdout_count']>=3 and scores['A']['mae_net_exposure_mcm']<scores['B']['mae_net_exposure_mcm'])
    chosen='A' if select_a else 'B'
    rate=(a['future_rate_mcm_d']-announced/remaining) if select_a else b
    raw_rate=rate
    if rate is not None and announced is not None and remaining:
        rate=max(rate,-announced/remaining)  # Cancellations cannot remove more than the future schedule.
    if not remaining: rate=0.; chosen='Completed month'
    extra=rate*remaining if rate is not None else None
    baseline=realised+announced if realised is not None and announced is not None else None
    total=baseline+extra if baseline is not None and extra is not None else None
    risk=new.get('central_remaining_mcm_d') if new.get('supported') else None
    return {'version':VERSION,'unit':'mcm unavailable-capacity exposure; not lost gas',
        'reporting_month':month,'as_of':as_of,'elapsed_days':elapsed,'remaining_days':remaining,'calendar_days':days,
        'realised_exposure_mcm':realised,'realised_mean_mcm_d':realised/elapsed if realised is not None else None,
        'announced_future_exposure_mcm':announced,'announced_remaining_mean_mcm_d':announced/remaining if announced is not None and remaining else 0. if announced==0 else None,
        'known_month_exposure_mcm':baseline,'expected_final_month_exposure_mcm':total,
        'expected_final_month_mean_mcm_d':total/days if total is not None else None,
        'further_net_exposure_mcm':extra,'further_net_remaining_mean_mcm_d':rate,
        'further_net_full_month_mcm_d':extra/days if extra is not None else None,
        'unbounded_net_rate_mcm_d':raw_rate,'future_exposure_floor_applied':rate!=raw_rate and bool(remaining),
        'new_unplanned_envelope_remaining_mcm_d':risk,'new_unplanned_envelope_exposure_mcm':risk*remaining if risk is not None else None,
        'selected_method':chosen,'selected_sample_count':len(train) if select_a else net.get('sample_count',0),
        'total_is_derived_from_direct_changes':chosen=='B',
        'method_a':a,'method_b':{'rate_mcm_d':b,'method':net.get('method'),'scope':net.get('sample_scope'),'sample_count':net.get('sample_count',0)},
        'validation':validation,'selection_reason':'Conditional analogue improves common rolling holdouts' if select_a else 'Analyst-selected direct revision estimator' if not allow_analogue else 'Retain direct signed-revision model: conditional total comparator unavailable or not better on at least three common holdouts',
        'interpretation':'Realised exposure + announced future exposure + signed further net changes = expected total. New-unplanned event envelope is a separate, non-additive risk target. Negative net changes mean cancellations/reductions, not negative new outages.',
        'production_conversion':'Signed net capacity revisions do not establish gas recoveries/losses. Existing gas-loss hierarchy and positive new-outage fallback remain separate; no double deduction.'}
