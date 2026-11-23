"""Offline exploratory maintenance-risk audit; accepted application is untouched.

Run with the workspace interpreter from the repository, PYTHONPATH=., using
--probe for an inventory or --output <directory> for immutable experiment files.
"""
import argparse
import calendar
from copy import deepcopy
from datetime import date,timedelta
import hashlib
import json
from pathlib import Path
import sqlite3
import statistics
import subprocess
import re
import io
import unittest

from norway import maintenance,maintenance_forecast as empirical,total_maintenance,forecast,sources
from norway.workbooks import ROOT,DEFAULT_STATE,digest

FROZEN_EXPORT=DEFAULT_STATE/'norway-2026-10_2026-10-22_15-00.json'


def frozen():
    handoff=json.loads(FROZEN_EXPORT.read_text(encoding='utf-8'))
    path=DEFAULT_STATE/'.state/review.sqlite'
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
        run=handoff.get('source_run_id',handoff['run_id'])
        b=json.loads(db.execute('SELECT payload FROM runs WHERE id=?',(run,)).fetchone()[0])
    assert b['requested_as_of']=='2026-10-22' and b['registration_id']==handoff['registration_id']
    return b


def protections():
    paths=[p for folder in ('norway','basis','eod','docs') for p in (ROOT/folder).rglob('*')
        if p.is_file() and '__pycache__' not in p.parts and 'experiments' not in p.parts]
    paths+=list((ROOT/'excel_files').glob('Norwegian *.xlsx'))
    paths+=list((DEFAULT_STATE/'.state/snapshots').glob('*.xlsx'))
    paths += [DEFAULT_STATE/'.state/review.sqlite',ROOT/'launch_norway_review.cmd',ROOT/'.streamlit/config.toml']
    return {'files':{str(p):digest(p) for p in paths},
        'index':subprocess.check_output(['git','ls-files','--stage'],cwd=ROOT,text=True),
        'head':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()}


def read_archives(sample):
    before=maintenance.archive_events(DEFAULT_STATE,sample['month'],sample['origin_cutoff'])
    after=maintenance.archive_events(DEFAULT_STATE,sample['month'],sample['outcome_cutoff'])
    return before,after


def probe(b):
    samples=b['maintenance']['forecast_history']['samples']
    fixed=b['maintenance']['selected_forecast']['monthly_reconciliation']['validation']
    print('fixed holdouts',[p['month'] for p in fixed['predictions'] if p['method']=='B'])
    print('profile targets')
    for s in samples:
        if s['month'][5:7]!='10': continue
        a,z=read_archives(s); day=int(s['review_date'][-2:])
        days=calendar.monthrange(int(s['month'][:4]),10)[1]
        future=sum(y-x for x,y in zip(s['origin_profile_mcm_d'][day:],s['outcome_profile_mcm_d'][day:]))
        past=sum(y-x for x,y in zip(s['origin_profile_mcm_d'][:day],s['outcome_profile_mcm_d'][:day]))
        print(s['month'],'future',round(future,3),'past',round(past,3),'archives',a['available'],z['available'],
            'latest late revisions',[(e['event_id'],e['publication_at'],e['end_inclusive']) for e in (z.get('data') or {}).get('events',[]) if e['publication_at'][:10]>s['month']+f'-{days:02}'])
    print('cached horizons')
    for day in ('02','08','15','19','22','26','28','30'):
        with sqlite3.connect((DEFAULT_STATE/'.state/review.sqlite').as_uri()+'?mode=ro',uri=True) as db:
            row=db.execute("SELECT payload FROM runs WHERE json_extract(payload,'$.requested_as_of')=? AND json_type(payload,'$.source_run_id') IS NULL ORDER BY rowid DESC LIMIT 1",('2026-10-'+day,)).fetchone()
        if row:
            x=json.loads(row[0]); print(day,x['production']['diagnostics']['remaining_days'],len(x['maintenance'].get('forecast_history',{}).get('samples',[])),x['registration_id'])


def metrics(rows):
    errors=[r['prediction']-r['actual'] for r in rows]
    if not errors: return {'n':0}
    largest=max(rows,key=lambda r:abs(r['actual']))
    other=[r for r in rows if r is not largest]
    jackknife=[statistics.mean(abs(e) for j,e in enumerate(errors) if j!=i) for i in range(len(errors))] if len(errors)>1 else []
    sign=lambda x:1 if x>1e-8 else -1 if x< -1e-8 else 0
    return {'n':len(rows),'mae_mcm':statistics.mean(abs(v) for v in errors),'bias_mcm':statistics.mean(errors),
        'rmse_mcm':statistics.mean(v*v for v in errors)**.5,
        'median_absolute_error_mcm':statistics.median(abs(v) for v in errors),
        'direction_accuracy':statistics.mean(sign(r['prediction'])==sign(r['actual']) for r in rows),
        'mae_without_largest_realised_mcm':statistics.mean(abs(r['prediction']-r['actual']) for r in other) if other else None,
        'excluded_largest_origin':largest['month'],'delete_one_mae_range_mcm':[min(jackknife),max(jackknife)] if jackknife else None}


def historical(b,months=None):
    samples=b['maintenance']['forecast_history']['samples']; d=b['production']['diagnostics']; R=d['remaining_days']
    usable,validation=total_maintenance.compare(samples,b['reporting_month'],b['requested_as_of'],R)
    if months is None: months=[p['month'] for p in validation['predictions'] if p['method']=='B']
    by_month={s['month']:s for s in samples}; rows=[]; comparison=[]; risk_rows=[]; operational=[]
    for month in months:
        s=by_month.get(month)
        if not s: continue
        day=int(s['review_date'][-2:]); future=sum(y-x for x,y in zip(s['origin_profile_mcm_d'][day:],s['outcome_profile_mcm_d'][day:]))
        direct=empirical.estimate(usable,month,s['review_date'],R)
        train=empirical.eligible(usable,s['origin_cutoff'],int(month[5:]),R,'Same season','remaining_days_rate_revision_mcm_d')
        assert all(t['outcome_cutoff']<s['origin_cutoff'] for t in train)
        current=total_maintenance.sample(s)
        analogue=total_maintenance.analogue(train,current['realised_mean'],current['known_mean']) if current else None
        full_direct=empirical.estimate(samples,month,s['review_date'],R)
        if full_direct['supported']:
            prediction=full_direct['central_remaining_mcm_d']*R
            operational.append({'month':month,'prediction':prediction,'actual':future,'error_mcm':prediction-future})
        predictions={'Zero':0.,'Direct':direct['central_remaining_mcm_d']*R if direct['supported'] else None,
            'Conditional total':(analogue['future_rate_mcm_d']-current['known_mean'])*R if analogue else None}
        for method,prediction in predictions.items():
            if prediction is None: continue
            comparison.append({'month':month,'origin':s['origin_cutoff'],'method':method,'prediction':prediction,'actual':future,
                'error_mcm':prediction-future,'latest_training_outcome':max(t['outcome_cutoff'] for t in train) if train else None})
        rows.append({'month':month,'origin':s['origin_cutoff'],'outcome_cutoff':s['outcome_cutoff'],
            'remaining_days':R,'actual_net_mcm':future,'forecasts_mcm':predictions,
            'direct_method':direct['method'],'direct_scope':direct['sample_scope'],
            'past_revision_mcm':sum(y-x for x,y in zip(s['origin_profile_mcm_d'][:day],s['outcome_profile_mcm_d'][:day]))})
        risk=empirical.estimate(samples,month,s['review_date'],R,target='new_unplanned_remaining_mcm_d')
        if risk['supported'] and s.get('new_unplanned_remaining_mcm_d') is not None:
            for method,prediction in (('Zero',0.),('New-unplanned',risk['central_remaining_mcm_d']*R)):
                risk_rows.append({'month':month,'method':method,'prediction':prediction,'actual':s['new_unplanned_remaining_mcm_d']*R})
    common=[m for m in months if all(any(r['month']==m and r['method']==method for r in comparison) for method in ('Zero','Direct','Conditional total'))]
    stats={method:metrics([r for r in comparison if r['method']==method and r['month'] in common]) for method in ('Zero','Direct','Conditional total')}
    return {'remaining_days':R,'fixed_months':months,'common_months':common,'origins':rows,
        'scores_common_target':stats,'all_available_direct':metrics([r for r in comparison if r['method']=='Direct']),
        'all_available_zero':metrics([r for r in comparison if r['method']=='Zero']),
        'comparison_excluded_profiles':[{'month':s['month'],'origin_min':min(s['origin_profile_mcm_d']),
            'outcome_min':min(s['outcome_profile_mcm_d'])} for s in samples if total_maintenance.sample(s) is None],
        'operational_direct_full_sample_scores':metrics([r for r in operational if r['month'] in common]),
        'operational_direct_full_sample_predictions':operational,
        'new_unplanned_own_target':{m:metrics([r for r in risk_rows if r['method']==m]) for m in ('Zero','New-unplanned')},
        'new_unplanned_predictions':risk_rows}


def family(identifier):
    return re.sub(r'-[A-Z]+$','',identifier)


def decomposition(s):
    """Exact aggregate time/sign split plus explicitly non-exact event attribution.

    Family profiles retain the latest revision per ID, then net overlapping IDs
    on each asset. A maximum-asset envelope avoids cross-facility summation. Its
    attribution plus an unallocated scope residual reconciles to the aggregate.
    """
    before,after=read_archives(s); month=s['month']; day=int(s['review_date'][-2:])
    dates=maintenance.calendar_dates(month); future=dates[day:]; past=dates[:day]
    delta={d:z-a for d,a,z in zip(dates,s['origin_profile_mcm_d'],s['outcome_profile_mcm_d'])}
    base={'month':month,'origin':s['origin_cutoff'],'outcome':s['outcome_cutoff'],
        'future_net_mcm':sum(delta[d] for d in future),'future_positive_mcm':sum(max(0.,delta[d]) for d in future),
        'future_negative_mcm':sum(min(0.,delta[d]) for d in future),'elapsed_revision_mcm':sum(delta[d] for d in past),
        'full_month_revision_mcm':sum(delta.values()),'new_unplanned_target_mcm':s.get('new_unplanned_remaining_mcm_d',0.)*len(future)}
    assert abs(base['future_net_mcm']-s['remaining_days_rate_revision_mcm_d']*len(future))<1e-8
    if not before['available'] or not after['available']:
        return {**base,'event_attribution_available':False}
    def groups(snapshot):
        unique={}
        for e in snapshot['data']['events']:
            assert e['publication_at'][:19]<=snapshot['data']['cutoff']
            key=(e['event_id'],e['asset'])
            if key not in unique or e['revision']>unique[key]['revision']:unique[key]=e
        result={}
        for e in unique.values():result.setdefault((family(e['event_id']),e['asset']),[]).append(e)
        return result
    a,z=groups(before),groups(after)
    late=[{'event_id':e['event_id'],'asset':e['asset'],'latest_publication':e['publication_at'],
        'future_effective_dates':[d for d in future if e['daily_unavailable_mcm_d'].get(d,0)>0]}
        for records in z.values() for e in records if e['publication_at'][:10]>dates[-1]
        and any(e['daily_unavailable_mcm_d'].get(d,0)>0 for d in future)]
    inventory=maintenance.known_event_families(DEFAULT_STATE,s['origin_cutoff'])
    known={v[0] for v in (inventory.get('data') or {}).get('families',[])} | {k[0] for k in a}
    rows=[]; initial={}; changes={}
    for key in sorted(a.keys()|z.keys()):
        av={d:max((e['daily_unavailable_mcm_d'].get(d,0.) for e in a.get(key,[])),default=0.) for d in future}
        zv={d:max((e['daily_unavailable_mcm_d'].get(d,0.) for e in z.get(key,[])),default=0.) for d in future}
        initial[key]=av; classes={e['classification'] for e in a.get(key,[])+z.get(key,[])}
        classification=next(iter(classes)) if len(classes)==1 else 'unknown'
        publication=max((e['publication_at'] for e in z.get(key,[]) or a.get(key,[])))
        for d in future:
            change=zv[d]-av[d]
            if abs(change)<1e-10:continue
            category=('recoveries / cancellations' if change<0 else 'new unplanned' if key[0] not in known and classification=='unplanned' else
                'new planned' if key[0] not in known and classification=='planned' else
                'existing extension' if key[0] in known and av[d]==0 else 'existing severity / revision' if key[0] in known else 'unclassified')
            changes.setdefault(category,{}).setdefault(key,{})[d]=change
            rows.append({'family':key[0],'asset':key[1],'date':d,'category':category,'change_mcm_d':change,
                'latest_publication':publication,'latest_revision_after_month_end':publication[:10]>dates[-1]})
    categories=['new unplanned','new planned','existing extension','existing severity / revision','recoveries / cancellations','unclassified']
    def envelope(state):
        # Same-asset max first; global max equals max across family profiles.
        return sum(max((v[d] for v in state.values()),default=0.) for d in future)
    def stages(order):
        state=deepcopy(initial); last=envelope(state); result={}
        for category in order:
            for key,points in changes.get(category,{}).items():
                state.setdefault(key,{d:0. for d in future})
                for d,v in points.items():state[key][d]+=v
            value=envelope(state);result[category]=value-last;last=value
        return result
    attrib=stages(categories); reverse=stages(list(reversed(categories)))
    residual=base['future_net_mcm']-sum(attrib.values())
    assert abs(sum(attrib.values())+residual-base['future_net_mcm'])<1e-8
    by_category={k:{'positive_nonadditive_event_exposure_mcm':sum(max(0.,r['change_mcm_d']) for r in rows if r['category']==k),
        'negative_nonadditive_event_exposure_mcm':sum(min(0.,r['change_mcm_d']) for r in rows if r['category']==k),
        'max_asset_diagnostic_contribution_mcm':attrib[k],
        'order_sensitivity_mcm':[min(attrib[k],reverse[k]),max(attrib[k],reverse[k])]} for k in categories}
    return {**base,'event_attribution_available':True,'categories':by_category,'unallocated_aggregate_scope_difference_mcm':residual,
        'event_day_ledger':rows,'latest_post_month_end_revision_count':len({r['family'] for r in rows if r['latest_revision_after_month_end']}),
        'all_future_active_latest_post_month_end_records':late,
        'method':'Daily maximum-asset envelope diagnostic plus explicit unallocated scope difference = published aggregate net revision. Category order affects overlap allocation; both orders retained. Event sums are nonadditive and never production losses.'}


def sensitivities(b):
    p=b['production'];d=p['diagnostics'];m=b['maintenance'];R=d['remaining_days'];D=d['days_in_month']
    risk=m['selected_forecast']['new_unplanned'];capacity=risk['central_remaining_mcm_d']*R
    net=m['selected_forecast']['monthly_reconciliation']['further_net_exposure_mcm']
    packages={s['package_type']:s['gassco_change_mcm_d'] for s in p['candidates'] if s.get('package_type')}
    specs=[('Current baseline',capacity,.5,1.)]
    for fraction in (.25,.5,1.):
        for beta in (0.,.25,.5,.75):specs.append((f'Net {fraction:.0%} physical / {beta:.0%} gas conversion',net*fraction,beta,fraction))
    result=[]
    for label,exposure,beta,fraction in specs:
        rate=exposure*beta/R
        c=forecast.practical_reconciliation(d,p['daily_comparison'],p.get('operating_assumptions') or {},risk,
            {'maintenance_total_loss_override_mcm_d':rate},site_impact=m.get('site_impact'))
        rates=c['maintenance_impact_summary'];residual=c['remaining_difference_mcm_d']
        assert abs(rates['total_lost_volume_mcm']-exposure*beta)<1e-8
        result.append({'scenario':label,'additional_capacity_exposure_mcm':exposure,'additional_capacity_remaining_mcm_d':exposure/R,
            'physical_realisation_fraction_assumption':fraction,'gas_conversion_assumption':beta,
            'remaining_gas_loss_mcm_d':rate,'lost_gas_mcm':rates['total_lost_volume_mcm'],
            'full_month_production_effect_mcm_d':rates['full_month_production_effect_mcm_d'],
            'forecast_remaining_production_mcm_d':c['scenario_outlook']['expected_remaining_days_mcm_d'],
            'illustrative_month_end_mcm_d':c['scenario_outlook']['expected_month_end_mcm_d'],
            'residual_before_fields_mcm_d':residual,'frozen_package_residuals_mcm_d':{k:residual-v for k,v in packages.items()},
            'frozen_conditional_capacity_mcm_d':p['candidate_coverage']['including_conditional_coverage_mcm_d'],
            'supported_capacity_mcm_d':p['candidate_coverage']['supported_coverage_mcm_d'],
            'uncovered_upward_gap_mcm_d':max(0.,residual-p['candidate_coverage']['including_conditional_coverage_mcm_d']),
            'appropriate_direction':'Upward review' if residual>0 else 'Downward review' if residual<0 else 'No directional discrepancy'})
    assert abs(result[0]['full_month_production_effect_mcm_d']+4.82/31)<1e-8
    return {'scenarios':result,'unchanged_package_effects_mcm_d':packages,
        'threshold_conversion_for_full_net_package_overshoot':{k:(d['observed_discrepancy_mcm_d']-v)*D/net for k,v in packages.items()},
        'interpretation':'Each case REPLACES the baseline allowance. The physical-realisation fraction is an uncalibrated credibility/timing sensitivity on the future-labelled net prediction, not an inferred retrospective share. No accepted inputs or packages are changed.'}


def flow_check(b):
    """Use the existing 96 route comparisons; no new external evidence request."""
    from norway import flow_evidence
    cases=b['maintenance']['delivery_event_study']['cases']; eligible=[]; inventory=[]
    for case in cases:
        parsed=maintenance.archive_events(DEFAULT_STATE,case['month'],case['outcome_cutoff'])
        events=(parsed.get('data') or {}).get('events',[])
        lookup={e['event_id']:e for e in events}
        for e in case['event_responses']:
            row={**e,'month':case['month'],'source_identity':case['source_identity']}
            # Month-edge dates may truncate the true outage and spoil pre/post.
            interior=e['from']>case['month']+'-01' and e['through']<maintenance.calendar_dates(case['month'])[-1]
            row['month_edge_excluded']=not interior
            inventory.append({k:row[k] for k in ('month','event_id','asset','month_edge_excluded','coincident_events')})
            if interior and len(e['delivery_comparisons'])>=7 and e['event_id'] in lookup:
                row['event']=lookup[e['event_id']];eligible.append(row)
    # Predeclared choice: fewest coincident restrictions, material capacity first.
    chosen=[];used=set()
    for r in sorted(eligible,key=lambda r:(len(r['coincident_events']),-r['restriction_peak_mcm_d'],r['month'],r['event_id'])):
        if (r['month'],r['asset']) in used: continue
        used.add((r['month'],r['asset']));chosen.append(r)
        if len(chosen)==3: break
    results=[]
    for row in chosen:
        identity=row['source_identity']
        captured=sources.cached_read(DEFAULT_STATE,'historical',identity,lambda:(_ for _ in ()).throw(AssertionError('Network forbidden')))
        raw=(captured.get('data') or {}).get('records',[])
        normalized,notes=flow_evidence.daily(raw)
        # Alias groups are metadata identities. Reject conflicting overlap; do
        # not add multiple St Fergus spellings as independent deliveries.
        groups={}
        for r in raw:
            sid=r['sid'];point=(r['fields'].get('source_obj') or {}).get('measure_point',sid)
            key=re.sub('[^a-z0-9]','',point.lower())
            for d,v in normalized.get(sid,{}).items():
                prior=groups.setdefault(key,{}).get(d)
                if prior is not None and abs(prior-v)>1e-8:raise ValueError('Conflicting delivery aliases')
                groups[key][d]=v
        groups={k:p for k,p in groups.items() if p}
        dates=set.intersection(*(set(p) for p in groups.values())) if groups else set()
        basket={d:sum(p[d] for p in groups.values()) for d in dates}
        active=sorted(d for d,v in row['event']['daily_unavailable_mcm_d'].items() if v>0)
        results_by_lag=[]
        for lag in (0,2):
            shifted=[(date.fromisoformat(d)+timedelta(days=lag)).isoformat() for d in active]
            first,last=map(date.fromisoformat,(shifted[0],shifted[-1]))
            before=[(first-timedelta(days=i)).isoformat() for i in range(1,8)]
            after=[(last+timedelta(days=i)).isoformat() for i in range(1,8)]
            if not all(d in basket for d in before+shifted+after):continue
            pre,during,post=[statistics.median(basket[d] for d in group) for group in (before,shifted,after)]
            capacity=statistics.mean(row['event']['daily_unavailable_mcm_d'][d] for d in active)
            results_by_lag.append({'lag_days':lag,'basket_pre_mcm_d':pre,'basket_during_mcm_d':during,'basket_post_mcm_d':post,
                'mean_event_restriction_mcm_d':capacity,'before_vs_during_response_fraction':(pre-during)/capacity,
                'pre_post_interpolated_response_fraction':((pre+post)/2-during)/capacity,
                'route_days':len(active),'basket_route_count':len(groups)})
        results.append({'month':row['month'],'event_id':row['event_id'],'asset':row['asset'],
            'from':row['from'],'through':row['through'],'coincident_event_count':len(row['coincident_events']),
            'route_comparisons':row['delivery_comparisons'],'lag_sensitivities':results_by_lag,'warnings':notes})
    ratios=[r['pre_post_interpolated_response_fraction'] for c in results for r in c['lag_sensitivities']]
    return {'candidate_events':inventory,'selection_rule':'Interior-month events with >=7 route comparisons, ranked by fewest concurrent events then largest capacity; one per month/asset; no selection on observed flow response',
        'selected':results,'uncapped_delivery_association_fraction_range':[min(ratios),max(ratios)] if ratios else None,
        'interpretation':'Workbooks-style delivery basket, not independently verified production. Signed associations may be negative or >100%; no clipping or causal loss coefficient. Route aliases netted, physical network attribution/linepack and coincident restrictions unresolved.'}


def baseline(b):
    d=b['production']['diagnostics']; m=b['maintenance']; a=m['selected_forecast']['monthly_reconciliation']
    for key,value in (('realised_exposure_mcm',755.27),('announced_future_exposure_mcm',252.9),
        ('further_net_exposure_mcm',98.8),('expected_final_month_exposure_mcm',1106.97)):
        assert abs(a[key]-value)<1e-8,(key,a[key])
    assert d['remaining_days']==9 and d['elapsed_days']==22
    r=forecast.practical_reconciliation(d,b['production']['daily_comparison'],b['production'].get('operating_assumptions') or {},
        m['selected_forecast']['new_unplanned'],forecast.standard_maintenance(m,d,m['selected_forecast']['new_unplanned'])['controls'],site_impact=m.get('site_impact'))
    assert abs(r['maintenance_impact_summary']['total_lost_volume_mcm']-4.82)<1e-8
    return {'run_id':b['run_id'],'registration_id':b['registration_id'],'reporting_month':b['reporting_month'],
        'as_of':b['requested_as_of'],'remaining_dates':r['scenario_outlook']['inputs']['remaining_dates'],
        'workbook_sources':b['sources'],'monthly_capacity_accounting':a,
        'new_capacity_remaining_mcm_d':m['selected_forecast']['new_unplanned']['central_remaining_mcm_d'],
        'new_capacity_exposure_mcm':m['selected_forecast']['new_unplanned']['central_remaining_mcm_d']*9,
        'display_rounded_exposure_mcm':1.07*9,'production':r,
        'source_cutoff':m.get('requested_vintage_cutoff'),
        'definition':'Capacity mcm/d × calendar day = mcm unavailable-capacity exposure, not lost gas. Nine future dates October 23–31; observed days October 1–22. Historical outcomes are month-end+7 cutoffs.'}


def cached_horizon(day):
    with sqlite3.connect((DEFAULT_STATE/'.state/review.sqlite').as_uri()+'?mode=ro',uri=True) as db:
        row=db.execute("SELECT payload FROM runs WHERE json_extract(payload,'$.requested_as_of')=? AND json_type(payload,'$.source_run_id') IS NULL ORDER BY rowid DESC LIMIT 1",('2026-10-'+day,)).fetchone()
    return json.loads(row[0]) if row else None


def run(b):
    current=baseline(b); performance=historical(b)
    frozen_check=b['maintenance']['selected_forecast']['monthly_reconciliation']['validation']['scores']
    for old in frozen_check:
        new=performance['scores_common_target']['Conditional total' if old['method']=='A' else 'Direct']
        assert abs(new['mae_mcm']-old['mae_net_exposure_mcm'])<1e-8
        assert abs(new['bias_mcm']-old['bias_exposure_mcm'])<1e-8
    timing=[decomposition(s) for s in b['maintenance']['forecast_history']['samples']]
    h12=cached_horizon('19')
    horizon=historical(h12,performance['fixed_months']) if h12 else None
    shared=set(performance['common_months']) & set((horizon or {}).get('common_months',[]))
    horizon_stats={}
    for item in [performance]+([horizon] if horizon else []):
        horizon_stats[str(item['remaining_days'])]={method:metrics([
            {'month':r['month'],'prediction':r['forecasts_mcm'][method],'actual':r['actual_net_mcm']}
            for r in item['origins'] if r['month'] in shared]) for method in ('Zero','Direct','Conditional total')}
    return {'experiment':'norway-maintenance-risk-2026-10-22-v1','stage':'exploratory; no accepted forecast changes',
        'frozen_export':str(FROZEN_EXPORT),'frozen_export_sha256':digest(FROZEN_EXPORT),
        'baseline':current,'fixed_holdout_comparison':performance,'historical_revision_decomposition':timing,
        'current_estimators':{k:{name:v for name,v in b['maintenance']['selected_forecast'][k].items()
            if name not in ('samples','backtest')} for k in ('net_revisions','new_unplanned')},
        'horizon_12_days':horizon,'cross_horizon_common_months':sorted(shared),'matched_horizon_scores':horizon_stats,
        'production_sensitivities':sensitivities(b),'flow_evidence':flow_check(b),
        'design':'Initial seven origins frozen before analysis. Zero baseline added without tuning. Same-month/season methods unchanged; diagnostics do not refit after removing outliers. Only cached 9/12-day horizons used. Current October outcome is not inspected.'}


def checks(result):
    """Proportionate existing regression checks, isolated from review history."""
    names=['norway.tests.test_total_maintenance','norway.tests.test_maintenance_forecast',
        'norway.tests.test_daily_maintenance','norway.tests.test_site_impacts',
        'norway.tests.test_flow_evidence','norway.tests.test_refresh_safety',
        'norway.tests.test_review.WorkbookBenchmarkTests.test_at_least_37_consecutive_rows_and_all_intermediate_caches',
        'norway.tests.test_review.WorkbookBenchmarkTests.test_aa_plus_one_critical_regression']
    stream=io.StringIO()
    suite=unittest.defaultTestLoader.loadTestsFromNames(names)
    run=unittest.TextTestRunner(stream=stream,verbosity=1).run(suite)
    if not run.wasSuccessful(): raise AssertionError(stream.getvalue())
    from norway.tests.reference import reference_opened
    from norway import flows
    with reference_opened() as (_,books): rows=flows.benchmark(books['flows'])
    assert len(rows)==51 and all(row['verified'] for row in rows)
    for row in result['historical_revision_decomposition']:
        assert abs(row['future_positive_mcm']+row['future_negative_mcm']-row['future_net_mcm'])<1e-8
        assert abs(row['future_net_mcm']+row['elapsed_revision_mcm']-row['full_month_revision_mcm'])<1e-8
    effects=result['production_sensitivities']['unchanged_package_effects_mcm_d']
    for s in result['production_sensitivities']['scenarios']:
        assert abs(s['remaining_gas_loss_mcm_d']*9-s['lost_gas_mcm'])<1e-8
        assert abs(s['full_month_production_effect_mcm_d']*31+s['lost_gas_mcm'])<1e-8
        for k,effect in effects.items():
            assert abs(s['residual_before_fields_mcm_d']-s['frozen_package_residuals_mcm_d'][k]-effect)<1e-8
    return {'tests_run':run.testsRun,'failures':len(run.failures),'errors':len(run.errors),
        'skipped':len(run.skipped),'test_modules':names,'flows_rows':len(rows),
        'flows_max_difference_mcm_d':max(r['max_difference_mcm_d'] for r in rows),
        'checks':'Exact frozen baseline; aggregate time/sign/category residual identities; original seven MAE/bias reproduction; strict training cutoffs; daily/volume/monthly conversions; unchanged package effects; 51 flows rows and source-safety regressions',
        'unittest_output':stream.getvalue()}


def report(r):
    def table(headers,rows):
        return '\n'.join(['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |']+
            ['| '+' | '.join(map(str,row))+' |' for row in rows])
    def f(value): return f'{value:.2f}'
    h=r['fixed_holdout_comparison']; scores=h['scores_common_target']; a=r['baseline']['monthly_capacity_accounting']
    october=[s for s in r['historical_revision_decomposition'] if s['month'].endswith('-10')]
    selected=[s for s in r['production_sensitivities']['scenarios'] if s['scenario']=='Current baseline' or
        (s['physical_realisation_fraction_assumption']==1.) or
        (s['physical_realisation_fraction_assumption']==.5 and s['gas_conversion_assumption']==.5)]
    lines=['# Norwegian maintenance risk: frozen 22 October 2026 experiment','',
        '**Recommendation: keep both as sensitivities; retain the accepted new-unplanned/50% operational allowance pending approval of any change.** '+
        'The larger revision target concerns future operating dates, not elapsed-day maintenance. It contains predictive information about capacity revisions, '+
        'but its conversion into additional lost gas is unvalidated. The current narrower allowance may omit material future restriction risk; '+
        'this experiment cannot establish that it understates actual production loss.','',
        '## Reproduced baseline','',
        table(['Capacity-exposure component','mcm'],[
            ['Recorded realised maintenance, 1–22 October',f(a['realised_exposure_mcm'])],
            ['Schedule known at cutoff for 23–31 October',f(a['announced_future_exposure_mcm'])],
            ['Forecast further signed revisions',f(a['further_net_exposure_mcm'])],
            ['Derived expected final-month exposure',f(a['expected_final_month_exposure_mcm'])]]),'',
        'Capacity exposure means unavailable mcm/d × calendar days, not gas lost. Known future capacity is 28.10 mcm/d × 9 = 252.90 mcm, '+
        'not a 31-day rate. The total is **known baseline plus the direct revision forecast**, not an independently estimated total-month forecast. '+
        'Neither realised nor known future exposure is deducted again as incremental gas loss. Known-site gas effects remain unresolved, not verified zero.','',
        'The operational new-unplanned median is 1.071111 mcm/d × 9 = **9.64 mcm**; 9.63 is the product of rounded 1.07 × 9. '+
        'At 50%, gas loss is 0.535556 mcm/d, 4.82 mcm in total, and −0.155484 mcm/d on the 31-day average. '+
        'Workbook forecast 326.379112; confirmed MTD 330.128636; raw discrepancy +3.749524 mcm/d. '+
        'Conditional remaining production is 329.593081 and illustrative month end 329.973152 mcm/d; residual before fields +3.594040 mcm/d.','',
        'Source: registered pair `'+r['baseline']['registration_id']+'`, frozen source run `'+r['baseline']['run_id']+'`. '+
        'The source-information query cutoff is 22 October 23:59:59; the actual frozen capture is the supplied handoff, not later refreshed evidence. '+
        'Historical outcomes use month-end + seven days, with training outcomes strictly preceding each review. All source identities, retrieval times, '+
        'workbook hashes and historical cutoffs are retained in results.json. Event publications are checked in UTC; '+
        'daily capacity/flow labels follow the existing Europe/Oslo calendar aggregation. Current October outcomes were not inspected.','',
        '## What the two forecasts measure','',
        'The **98.80 mcm** is the median of five October future-date aggregate revision outcomes '+
        '(98.80, 5.00, 229.90, 121.14, 19.22 mcm). For each case the target is sum(outcome capacity − origin capacity) '+
        'over the last nine dates only. Elapsed-date revisions are zero in all 16 cached seasonal samples. '+
        'The target can include new planned/unplanned work, extensions, severity changes and negative cancellations/recoveries. '+
        'The aggregate series does not classify these contributions or independently verify physical overlap accounting.','',
        'The **9.64 mcm** separately forecasts new unplanned event-family exposure: daily maximum across affected assets, '+
        'net of already-known same-asset restrictions. Existing-family extensions/revisions, planned additions and cancellations are outside this positive target. '+
        'It is an envelope, not the exact aggregate revision. New unplanned events conceptually overlap the net-revision target, '+
        'but different aggregation and separate medians prevent an exact additive decomposition. **Do not add the forecasts or label their 89.16 mcm difference as a specific outage category.**','',
        'Both current estimators select same-month medians from five October observations. The new-event historical mean is '+
        f"{r['current_estimators']['new_unplanned']['mean_remaining_mcm_d']:.3f} mcm/d, versus the selected median 1.071; "+
        'observed outcomes range from 0 to 8.147 mcm/d. The median is a central-case estimate, not an arithmetic expected loss. '+
        'Rare larger events matter for risk even within this narrower target; the five-observation sample cannot establish a calibrated tail allowance.','',
        table(['Historical October','Future net','Positive','Negative','Elapsed revisions','Latest post-month-end records*'],[
            [s['month'],f(s['future_net_mcm']),f(s['future_positive_mcm']),f(s['future_negative_mcm']),f(s['elapsed_revision_mcm']),
                len(s['all_future_active_latest_post_month_end_records'])] for s in october]),'',
        '*Publication timing and physical dates differ. An event can revise an October date after October ends. '+
        'The table counts future-active records whose latest revision is post-month-end, not first announcements or attributable mcm. '+
        'Latest revision timestamps cannot establish when each incremental change was first known. The +7-day outcome can therefore include post-month-end backfills '+
        'to future-at-origin dates even though it excludes already-elapsed dates.','',
        'The saved event/day ledger distinguishes new planned/unplanned work, existing-family extensions, severity changes and reductions. '+
        'Same-asset family maxima and a global maximum-asset envelope avoid adding shared gas twice, but cannot reproduce the published aggregate. '+
        'An explicit unallocated scope difference makes every diagnostic reconcile; it is **not** an identified physical category. '+
        'For example, September 2026 aggregate +318.172 mcm decomposes diagnostically into +59.650 extension, +26.600 severity and +231.922 unallocated. '+
        'October 2025 includes +47.375 planned, +7.700 severity and −11.600 reductions in that envelope, with −24.255 unallocated = +19.220 aggregate. '+
        'Changing category order changes overlap attribution; both orders and nonadditive event ledgers are saved. No category forecast for the current 98.80 is invented.','',
        'For 23–31 October the known 252.90 mcm is already scheduled. The 98.80 forecast is entirely future-labelled by construction, '+
        'but the share representing newly material future physical restrictions is unidentified. We test 25%, 50% and 100% '+
        '(24.70, 49.40 and 98.80 mcm; 2.74–10.98 mcm/d), with zero gas impact as a headroom/rerouting case. '+
        'This is a conditional scenario range, not a confidence interval or physical upper bound. It does not estimate a retrospective share.','',
        '## Historical comparisons: seven fixed origins, nine days remaining','',
        table(['Same future-net target','MAE mcm','Bias mcm','Direction correct'],[
            [k,f(v['mae_mcm']),f(v['bias_mcm']),f"{v['direction_accuracy']:.0%}"] for k,v in scores.items()]),'',
        'Bias = prediction − outcome. Methods use the same origins, horizons, units and information cutoffs. '+
        'Final-month total error equals future-change error when realised exposure is fixed at its origin vintage; these are not independent scores. '+
        'All seven nine-day outcomes are positive: directional success does not establish skill on cancellations.','',
        table(['Origin','Outcome mcm','Direct error','Total-model error','Zero error'],[
            [s['month'],f(s['actual_net_mcm']),f(s['forecasts_mcm']['Direct']-s['actual_net_mcm']),
                f(s['forecasts_mcm']['Conditional total']-s['actual_net_mcm']),f(-s['actual_net_mcm'])] for s in h['origins']]),'',
        'The largest outcome is September 2026 (+318.172 mcm); direct underpredicts by 180.414, '+
        'while the total analogue predicts a cancellation and misses by 465.270. Direct also overpredicts October/November 2025 by 99.460/93.909 mcm. '+
        'Excluding the largest outcome from scoring only (no refit), MAEs remain direct 72.03, zero 103.26 and total 98.02. '+
        'Delete-one score ranges are direct 72.03–100.73, zero 103.26–155.62, total 98.02–172.41. '+
        'Small dependent samples and reused development holdouts limit inference; no model was tuned here and no fresh final holdout is claimed.','',
        'The original A/B comparison excludes two profiles with small negative readings (October 2021 −0.1, November 2023 −0.2 mcm/d). '+
        'Both compared methods share that filter. The operational direct estimator retains their revision targets: replaying it on the same seven origins '+
        'gives MAE **'+f(h['operational_direct_full_sample_scores']['mae_mcm'])+'**, bias **'+f(h['operational_direct_full_sample_scores']['bias_mcm'])+' mcm**. '+
        'Inputs are not clamped or repaired; this distinction does not reverse the result.','',
        table(['Matched six origins','Zero MAE','Direct MAE','Total MAE'],[
            [str(k)+' days',f(v['Zero']['mae_mcm']),f(v['Direct']['mae_mcm']),f(v['Conditional total']['mae_mcm'])]
            for k,v in r['matched_horizon_scores'].items()]),'',
        'Only cached 9/12-day histories were compared. Six common origins exclude September 2026, for which the 12-day analogue is unsupported. '+
        'Longer horizons change both target exposure and available training; scores are not a universal horizon response. '+
        'For its own **new-unplanned envelope target**, the seven-origin forecast MAE is 30.03 mcm (bias −8.21), '+
        'versus zero 39.23 (bias −39.23). These errors must not be compared with aggregate-net errors as a model contest.','',
        '## Exploratory production implications','',
        'Every case **replaces** the baseline allowance; it never adds 9.64 to 98.80. Rates are remaining-nine-day averages. '+
        'Gas volume = capacity exposure × illustrative conversion; monthly effect = −gas volume / 31. '+
        'The MTD-continuation operating baseline and existing candidate/package evidence are fixed. Known maintenance is not deducted twice.','',
        table(['Case: capacity exposure / gas share','Capacity mcm/d','Gas loss mcm/d','Lost gas mcm','Month effect','Residual pre-fields','After evidence','After balanced','After broad'],[
            ['Current 9.64 / 50%' if s['scenario']=='Current baseline' else f"{s['additional_capacity_exposure_mcm']:.1f} / {s['gas_conversion_assumption']:.0%}",
                f(s['additional_capacity_remaining_mcm_d']),f(s['remaining_gas_loss_mcm_d']),f(s['lost_gas_mcm']),
                f(s['full_month_production_effect_mcm_d']),f(s['residual_before_fields_mcm_d'])]+
                [f(s['frozen_package_residuals_mcm_d'][k]) for k in ('Evidence-led','Balanced','Broad-coverage')] for s in selected]),'',
        'Complete 13-case outputs also retain remaining production and illustrative month-end averages. At full net exposure / 50%, '+
        'these are 324.640 and 328.535 mcm/d; at 75%, 321.895 and 327.738. '+
        'Upward evidence remains directionally relevant in every tested pre-field case, but larger packages can become excessive. '+
        'Unchanged exact simulator package effects are evidence-led +1.743339, balanced +2.268397, broad +2.485425 mcm/d. '+
        'All are conditional; verified supported coverage remains **0**, conditional broad capacity **2.485425**. '+
        'The baseline broad shortfall is +1.108615. Full-net conversion above 39.66% makes the broad package overshoot; '+
        'thresholds for balanced/evidence-led are 46.47%/62.95%. These are arithmetic comparisons, not zero-residual targets or automatic selections. '+
        'Individual candidate rankings were not regenerated: their evidence is fixed, while the residual-based incentive for larger upward changes weakens.','',
        '## Existing delivery-flow evidence','',
        'Eight populated individual routes and 96 archived comparisons were available. We selected three interior-month events by '+
        'fewest concurrent restrictions then largest capacity, one per month/asset, without selecting on response. '+
        'No genuinely isolated event exists in this small inventory. Seven-day pre/post medians and complete during-event delivery days are compared below.','',
        table(['Event / asset','Concurrent IDs','Restriction mcm/d','Delivery pre / during / post','Association at lag 0 / 2 days'],[
            [s['event_id']+' / '+s['asset'],s['coincident_event_count'],f(s['lag_sensitivities'][0]['mean_event_restriction_mcm_d']),
                ' / '.join(f(s['lag_sensitivities'][0][key]) for key in ('basket_pre_mcm_d','basket_during_mcm_d','basket_post_mcm_d')),
                ' / '.join(f"{v['pre_post_interpolated_response_fraction']:.0%}" for v in s['lag_sensitivities'])]
            for s in r['flow_evidence']['selected']]),'',
        'Association = (mean(pre, post) − during) / event restriction, signed and unclipped. '+
        'The workbook-style route basket uses Oslo calendar aggregation, metadata units and complete shared dates; duplicate route aliases are netted. '+
        'It measures deliveries, not independently observed production. Concurrent IDs include revisions of shared families; counts are not independent outages. '+
        'Responses range from −654% to +69% across the two fixed lags, driven by recoveries, simultaneous work, routing and timing. '+
        'They cannot calibrate a 50% coefficient, justify a causal zero, or verify unconstrained site headroom. '+
        'Current site capacity records cover six assets, but compatible throughput and baseline attribution remain missing. '+
        'Keep the transparent 50% fallback for now, rather than replace it with these confounded correlations.','',
        '## Decision and next experiment','',
        '1. **Operational default:** leave the accepted new-unplanned median and 50% heuristic unchanged; no change has been implemented.\n'+
        '2. **Evidence:** direct signed revisions outperform zero and the tested total analogue on capacity revisions. They must not be dismissed as mostly elapsed-day changes. '+
        'The narrower event envelope omits classes that may matter, but capacity skill is not production-loss skill.\n'+
        '3. **Exploratory use:** keep the larger signed-revision exposure as a replacement sensitivity, with explicit timing/materialisation and gas-conversion assumptions. '+
        'Do not add targets or automatically scale upward field recommendations to the smaller allowance.\n'+
        '4. **Single next experiment:** for the same fixed origins, reconstruct event/aggregate vintages through month-end (not only +7 days), '+
        'split revisions by announcement time and physical future dates, then test the resulting future-effective target against '+
        'the same delivery windows. This directly tests whether existing extensions/planned revisions carry omitted predictive production risk, '+
        'without building a full network model. Approval is needed before operational adoption.','',
        '## Reproduction and safeguards','',
        'Run from the repository with PYTHONPATH=. and PYTHONDONTWRITEBYTECODE=1; use a fresh output directory:',
        '```powershell',
        f"& '{ROOT.parent / '.envs/env1.0/python.exe'}' norway/experiments/maintenance_risk.py --checks --output outputs/norway_review/maintenance-risk-2026-10-22-repeat",
        '```','',
        'Only the experiment script and this analysis output were added. Strict offline cache reads and SQLite mode=ro; no source refresh, '+
        'Excel execution, workbook saves, Shooju writes, accepted setting changes, candidate changes or saved-review writes. '+
        (f"Validation: {r['verification']['tests_run']} targeted existing tests passed; {r['verification']['flows_rows']} flows reconciliation rows passed. "
            if r.get('verification') else 'Validation: experiment assertions only; existing regressions were not run (add --checks). ')+
        'Protected source/snapshot/application/history hashes, Git index and HEAD are unchanged; exact hashes and test output are in results.json. '+
        'No commit or push. Branch feature/general-field-candidates; HEAD '+r['safeguards']['git_head']+'.','']
    return '\n'.join(lines)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--probe',action='store_true');parser.add_argument('--output',type=Path)
    parser.add_argument('--checks',action='store_true',help='Run targeted existing regressions and the 51-row flows benchmark')
    args=parser.parse_args()
    guard=protections()
    with sources.read_policy(False):
        b=frozen()
        if args.probe: probe(b)
        elif args.output:
            result=run(b)
            result['verification']=checks(result) if args.checks else None
            assert protections()==guard,'Protected application, inputs, history or index changed'
            result['safeguards']={'all_protected_hashes_unchanged':True,'git_head':guard['head'],
                'git_index_sha256':hashlib.sha256(guard['index'].encode()).hexdigest(),
                'files_sha256':guard['files'],'script_sha256':digest(Path(__file__)),
                'source_access':'Strict offline policy; SQLite mode=ro; no source refresh, saved scenario or accepted setting writes'}
            args.output.mkdir(parents=True,exist_ok=True)
            with (args.output/'results.json').open('x',encoding='utf-8') as stream:
                json.dump(result,stream,ensure_ascii=False,indent=2,allow_nan=False)
            with (args.output/'REPORT.md').open('x',encoding='utf-8') as stream:
                stream.write(report(result))
            print(json.dumps({'scores':result['fixed_holdout_comparison']['scores_common_target'],
                'new_risk_own_target':result['fixed_holdout_comparison']['new_unplanned_own_target'],
                'verification':result['verification'],'protected_hashes_unchanged':True,
                'report':str(args.output/'REPORT.md')},ensure_ascii=False,indent=2))


if __name__=='__main__': main()
