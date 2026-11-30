"""Calendar redistribution of maintenance already deducted in the workbook.

Daily model deductions are gas-model inputs, unlike facility capacity envelopes.
Only reproduced, unique net-field paths with a matching monthly source qualify.
"""
import statistics
import re
import json
import hashlib
from copy import deepcopy

from . import maintenance, production
from .formulas import evaluate, tree
from .workbooks import cell

VERSION = 'workbook-known-maintenance-calendar-1'


def recover_embedded(state, book, row, evidence, monthly_forecast, forecast_source=None):
    """Recover uniquely matching embedded profiles, never adopt a later schedule.

    Day-keyed maintenance caches can contain several intraday vintages. A newer
    monthly mean is not the source embedded in this unchanged workbook. Recovery
    requires complete dated values, the exact embedded mean and a unique path.
    Ambiguous or absent evidence remains unresolved; captures are read-only.
    """
    from .workbooks import state_path
    calendar = evidence.get('workbook_calendar', {})
    rejected = {r['column'] for r in calendar.get('mapping', []) if not r.get('quantified')}
    if not rejected:
        return calendar
    dates = maintenance.calendar_dates(evidence['reporting_month'])
    records=[]
    for day in dates:
        identity={'reader':maintenance.SCHEMA,'kind':'daily','month':evidence['reporting_month'],'as_of_day':day}
        key=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
        records.extend((p,json.loads(p.read_text(encoding='utf-8'))) for p in
            sorted((state_path(state)/'source_cache/operational'/key).glob('*.json')))
    def has_saved_match(field):
        sid=field['source_sid'].replace(maintenance.MONTHLY_PREFIX,maintenance.DAILY_PREFIX,1)
        for _,record in records:
            points=next((v.get('points',{}) for k,v in record.get('data',{}).get('records',{}).items() if k.lower()==sid.lower()),{})
            if (set(points)==set(dates) and all(production.numeric(v) and v>=0 for v in points.values())
                    and abs(statistics.mean(points.values())-field['source_assumption_mcm_d'])<1e-8):return True
        return False
    missing_fields=[f for f in evidence['field_maintenance'] if f['column'] in rejected and f.get('verified') and not has_saved_match(f)]
    if missing_fields and forecast_source and forecast_source.get('registered_at'):
        from . import sources
        cutoff=forecast_source['registered_at'][:19]
        # Re-registering an unchanged production file alongside a changed flows
        # file does not create a different production forecast vintage.
        for path in (state_path(state)/'registrations').glob('*.json'):
            original=json.loads(path.read_text(encoding='utf-8')).get('sources',{}).get('production',{})
            if original.get('sha256')==forecast_source['sha256'] and original.get('registered_at'):
                cutoff=min(cutoff,original['registered_at'][:19])
        identity={'reader':'workbook-profile-recovery-1','month':evidence['reporting_month'],
            'workbook_sha256':forecast_source['sha256'],'cutoff':cutoff}
        fields=missing_fields
        def load():
            conn=sources.connection(); captured={}
            for field in fields:
                sid=field['source_sid'].replace(maintenance.MONTHLY_PREFIX,maintenance.DAILY_PREFIX,1)
                response=maintenance.read_series(conn,sid,dates[0],dates[-1],cutoff)
                points=response['points']
                if (set(points)!=set(dates) or any(not production.numeric(v) or v<0 for v in points.values())
                        or abs(statistics.mean(points.values())-field['source_assumption_mcm_d'])>1e-8):
                    raise ValueError('Registration-cutoff daily path does not reproduce embedded workbook mean')
                captured[sid]=response
            return {'records':captured,'request_cutoff':cutoff}
        # Immutable, workbook-specific recovery receipt. It cannot replace the
        # general maintenance schedule cache or adopt a newer forecast vintage.
        capture=sources.cached_read(state,'operational',identity,load)
        if capture.get('available'):
            key=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
            paths=sorted((state_path(state)/'source_cache/operational'/key).glob('*.json'))
            if paths:records.append((paths[-1],capture))
    working = deepcopy(evidence)
    recovered = []
    for field in evidence['field_maintenance']:
        if field['column'] not in rejected or not field.get('verified'):
            continue
        sid = (field.get('source_sid') or '').replace(maintenance.MONTHLY_PREFIX,maintenance.DAILY_PREFIX,1)
        candidates = {}
        for path,record in records:
            source = next((v for k,v in record.get('data',{}).get('records',{}).items() if k.lower()==sid.lower()),None)
            points = source.get('points',{}) if source else {}
            if set(points)!=set(dates) or any(not production.numeric(v) or v<0 for v in points.values()):
                continue
            if abs(statistics.mean(points.values())-field['source_assumption_mcm_d'])>1e-8:
                continue
            values = [points[d] for d in dates]
            signature = tuple(values)
            candidates.setdefault(signature,(values,{'sid':sid,'capture':str(path),
                'retrieved_at':record['retrieved_at'],'identity':record['identity'],
                'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}))
        if len(candidates)!=1:
            continue
        values,receipt = next(iter(candidates.values()))
        working['daily_model_profiles'] = [r for r in working['daily_model_profiles'] if r['sid'].lower()!=sid.lower()]
        working['daily_model_profiles'].append({'sid':sid,'profile_mcm_d':values})
        recovered.append(receipt)
    if not recovered:
        return calendar
    result = reconstruct(book,row,working,monthly_forecast)
    result['embedded_profile_recovery'] = recovered
    return result


def reconstruct(book, row, evidence, monthly_forecast):
    dates = maintenance.calendar_dates(evidence['reporting_month'])
    profiles = {r['sid'].lower(): r['profile_mcm_d'] for r in evidence['daily_model_profiles']}
    daily = dict.fromkeys(dates, monthly_forecast)
    audit, used = [], set()
    for field in evidence['field_maintenance']:
        source = field.get('source_sid') or ''
        sid = source.replace(maintenance.MONTHLY_PREFIX, maintenance.DAILY_PREFIX, 1)
        points = profiles.get(sid.lower(), [])
        record = {k: field.get(k) for k in ('field', 'column', 'net_cell', 'gross_cell', 'deduction_cell',
            'source_cell', 'effective_deduction_mcm_d', 'manual_offset_mcm_d', 'net_forecast_mcm_d')}
        record.update(daily_source_sid=sid, embedding='direct', quantified=False,
            overlap_exclusion='Facility and upstream-route series are not added to this net field path')
        reason = None
        if not field.get('verified'):
            reason = 'Current field formula not reproduced'
        elif field['column'] in used:
            reason = 'Duplicate net field contribution'
        elif len(points) != len(dates) or not all(production.numeric(v) and v >= 0 for v in points):
            reason = 'Complete dated field-model deduction unavailable'
        elif not production.numeric(field.get('source_assumption_mcm_d')) or abs(statistics.mean(points)-field['source_assumption_mcm_d']) > 1e-8:
            reason = 'Saved daily mean differs from embedded monthly source; no replacement inferred'
        elif abs(field['model_before_manual_mcm_d']-field['source_assumption_mcm_d']) > 1e-8:
            reason = 'Active historical/helper deduction differs from this daily source'
        if reason:
            record['reason'] = reason
            audit.append(record)
            continue
        deduction_address = field['deduction_cell'].rsplit('!', 1)[1]
        net = []
        try:
            for point in points:
                deduction = point + field['manual_offset_mcm_d']
                net.append(evaluate(tree(field['net_formula']),
                    lambda sn, a: deduction if sn == production.SHEET and a == deduction_address else cell(book, sn, a), production.SHEET))
            mean = statistics.mean(net)
            # Clipping can make mean(MAX(gross-daily_loss,0)) differ from
            # MAX(gross-monthly_loss,0). Centre deviations, retaining both values.
            changes = {day: value-mean for day, value in zip(dates, net)}
            base = production.downstream(book, row, include_publication=False)
            for delta in ((-.01, .01) if any(abs(v)>1e-10 for v in changes.values()) else ()):
                after = production.downstream(book, row,
                    {field['column']+str(row): field['net_forecast_mcm_d']+delta}, include_publication=False)
                if abs(after[production.forecast_address(book,row)]-base[production.forecast_address(book,row)]-delta) > 1e-8:
                    raise ValueError('Net field does not have a unique +1 national contribution')
            for day, value in changes.items():
                daily[day] += value
            used.add(field['column'])
            record.update(quantified=True, matched_daily_mean_mcm_d=statistics.mean(points),
                daily_net_mcm_d=dict(zip(dates, net)), daily_national_deviation_mcm_d=changes,
                daily_net_mean_mcm_d=mean, clipping_mean_difference_mcm_d=mean-field['net_forecast_mcm_d'],
                reason='Exact field formula; manual offset once; daily deviation centred on unchanged monthly forecast')
        except (ValueError, TypeError, IndexError, ZeroDivisionError) as exc:
            record['reason'] = str(exc)
        audit.append(record)
    excluded = [{'source_sid': r['sid'], 'reason': 'No separate national deduction: overlapping site/route or non-direct path; production effect not established'}
        for r in evidence['daily_model_profiles'] if r['sid'].lower() not in
        {r['daily_source_sid'].lower() for r in audit if r['quantified']}]
    indirect = indirect_profiles(book, row, evidence, profiles, dates)
    for record in indirect:
        if record.get('quantified'):
            for day, value in record['daily_national_deviation_mcm_d'].items():
                daily[day] += value
    matched_indirect={r['daily_source_sid'].lower() for r in indirect if r.get('quantified')}
    excluded=[r for r in excluded if r['source_sid'].lower() not in matched_indirect]
    if abs(statistics.mean(daily.values())-monthly_forecast) > 1e-8:
        raise ValueError('Daily workbook calendar does not preserve monthly forecast')
    return {'version': VERSION, 'reporting_month': evidence['reporting_month'],
        'daily_mcm_d': daily, 'monthly_forecast_mcm_d': monthly_forecast,
        'mapped_fields': len(used), 'mapping': audit, 'indirect_mapping':indirect, 'excluded_profiles': excluded,
        'unresolved_model_paths': [r for r in indirect if not r.get('quantified')],
        'basis': 'Calendar redistribution of verified embedded field deductions; other components held at workbook monthly rates',
        'unmatched_incremental_gas_effect_mcm_d': None,
        'limitation': 'Partial field mapping. Unmatched site/host capacity is not added; no blanket capacity-to-gas conversion.'}


def indirect_profiles(book, row, evidence, profiles, dates):
    """Trace active regression/helper links, retaining cached calibration constants.

    Only the matched monthly maintenance source is varied. This is the actual
    workbook coefficient, never a facility capacity-to-production assumption.
    """
    from . import field_construction
    result=[]
    for path in evidence.get('unsupported_model_paths', []):
        record={**path,'embedding':'indirect','quantified':False}
        column=path['cell'].rsplit('!',1)[1].removesuffix(str(row))
        field={'column':column,'cached_mcm_d':cell(book,production.SHEET,column+str(row))}
        source=next((r for r in evidence['embedded_monthly_assumptions'] if r['sid']==path['source_sid']),None)
        sid=path['source_sid'].replace(maintenance.MONTHLY_PREFIX,maintenance.DAILY_PREFIX,1)
        record['daily_source_sid']=sid
        points=profiles.get(sid.lower(),[])
        reproduction=field_construction.reproduce(book,row,field)
        targets={name:item for name,item in reproduction['trace'].items() if item.get('selection') and item.get('formula')}
        record['source_cells']=list(targets)
        if not targets:
            record['reason']='No active external helper formula; field is inactive or represented through a different unique net path'
            result.append(record);continue
        if not source or len(points)!=len(dates) or not all(production.numeric(v) for v in points) or abs(statistics.mean(points)-source['cached_mcm_d'])>1e-8:
            record['reason']='Indirect path daily source does not match embedded monthly assumption'
            result.append(record);continue
        used_source=set();trace={}
        def value(point):
            overrides={}
            for name in targets:
                sheet,address=name.rsplit('!',1);helper_row=re.search(r'\d+$',address)[0]
                visiting=set()
                def resolve(sn,a):
                    ref=sn+'!'+a
                    if ref==source['assumption_cell']:
                        used_source.add(ref)
                        return point
                    formula=cell(book,sn,a,True)
                    if sn!=sheet or re.search(r'\d+$',a)[0]!=helper_row or not formula:
                        return cell(book,sn,a)
                    if ref in visiting:raise ValueError('Indirect maintenance cycle')
                    visiting.add(ref)
                    v=evaluate(tree(formula),resolve,sn)
                    visiting.remove(ref);trace[ref]={'formula':formula,'cached':cell(book,sn,a)}
                    return v
                overrides[name]=resolve(sheet,address)
            return field_construction.reproduce(book,row,field,overrides)['recalculated_mcm_d']
        try:
            if not reproduction['verified'] or abs(value(source['cached_mcm_d'])-field['cached_mcm_d'])>1e-8:
                raise ValueError('Indirect monthly field formula does not reproduce')
            net=[value(p) for p in points]
            if not used_source:raise ValueError('Matched source not used by the active helper formula')
            base=production.downstream(book,row,include_publication=False)
            after=production.downstream(book,row,{column+str(row):field['cached_mcm_d']+.01},include_publication=False)
            if abs(after[production.forecast_address(book,row)]-base[production.forecast_address(book,row)]-.01)>1e-8:
                raise ValueError('Indirect field does not have unique +1 national accounting')
            mean=statistics.mean(net)
            record.update(quantified=True,source_cells=sorted(used_source|set(trace)),formula_trace=trace,
                source_cell=source['assumption_cell'],matched_daily_mean_mcm_d=statistics.mean(points),
                embedded_monthly_source_mcm_d=source['cached_mcm_d'],
                gas_sensitivity_per_model_deduction=value(source['cached_mcm_d']+1.)-value(source['cached_mcm_d']),
                daily_net_mcm_d=dict(zip(dates,net)),daily_national_deviation_mcm_d={d:v-mean for d,v in zip(dates,net)},
                reason='Active workbook helper/regression reproduced; calibrated coefficient and manual terms retained once; no independent site or route loss added')
        except (ValueError,TypeError,IndexError,KeyError,ZeroDivisionError) as exc:
            record['reason']=str(exc)
        result.append(record)
    return result
