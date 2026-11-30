"""Bridge pure cases to the existing registry, constraints and scenario simulator."""
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
import re

from . import candidates, candidate_rules as rules, case_review, field_construction as construction
from . import field_knowledge, field_maintenance, maintenance, production, profiles, field_allocation, field_ranges, net_field_scenarios
from .workbooks import cell


@lru_cache(maxsize=512)
def _decision(serialized):
    args=json.loads(serialized)
    result=case_review.review_field(**args)
    result['evidence_identity']=hashlib.sha256(serialized.encode()).hexdigest()
    return result


def constrained(field,record,diagnostics,evidence):
    """Physical evidence limits cases; software limits only control execution."""
    decision=record['decision']; month=diagnostics['data_as_of'][:7]
    asof=diagnostics.get('review_as_of',diagnostics['data_as_of'])
    events=rules.current_constraints(field.get('operational_evidence') or
        maintenance.field_events({**evidence,'events':evidence.get('events') or {'available':False,'data':None}},field['field'],asof),month,asof)
    for case in decision['cases']:
        if case['id']=='workbook': continue
        target=case['forecast_mcm_d']; check=rules.feasibility(field,events,target,month,asof)
        case['unbounded_forecast_mcm_d']=target
        lower,upper=check['minimum_forecast_mcm_d'],check['maximum_forecast_mcm_d']
        remainder=rules.remaining(field,diagnostics,target)
        field_remaining=diagnostics['days_in_month']-int(asof[8:10])
        if remainder['field_actuals_verified'] and field_remaining:
            required=remainder['field_remaining_days_rate_mcm_d']
            weight=field_remaining/diagnostics['days_in_month']
            limits=check['verified_operating_limits'] or {}
            lower=max(lower,target+(limits.get('minimum_mcm_d',0.)-required)*weight)
            if limits.get('maximum_mcm_d') is not None:
                cap=target+(limits['maximum_mcm_d']-required)*weight
                upper=cap if upper is None else min(upper,cap)
        rate=max(lower,min(upper if upper is not None else float('inf'),target))
        case.update(requested_forecast_mcm_d=target,forecast_mcm_d=rate,
            constraints=check,remaining_period=rules.remaining(field,diagnostics,rate),
            evidence_operating_limit={'minimum_mcm_d':lower,'maximum_mcm_d':upper},
            operating_limiting_factor='Compatible operating or observed-volume bound' if rate!=target else None)
        case['trace'].update(requested_rate_mcm_d=target,rate_mcm_d=rate,
            full_month_volume_mcm=rate*diagnostics['days_in_month'])
        if rate!=target: case['counter_evidence'].append('Case constrained by compatible operating/remaining-volume evidence')
        if upper is not None and upper<lower: case['execution_blocker']='Inconsistent monthly bounds'
        if check['verified_operating_limits']: decision['physical_limit']=check['verified_operating_limits']
    selected=next((c for c in decision['cases'] if c['id']==decision['selected_case']),None)
    value=field['cached_mcm_d']
    if selected:
        decision['suggested_forecast_mcm_d']=selected['forecast_mcm_d']
        decision['suggested_change_mcm_d']=selected['forecast_mcm_d']-value
    alternatives=[c['forecast_mcm_d'] for c in decision['cases'] if c['kind'] not in ('baseline','balancing-only') and c.get('allocation_eligible',True)]
    decision['lower_review_mcm_d']=min(alternatives) if alternatives else None
    decision['upper_review_mcm_d']=max(alternatives) if alternatives else None
    if alternatives and production.numeric(value):
        decision['balancing_only'].update(lower_mcm_d=min(value,*alternatives),upper_mcm_d=max(value,*alternatives))
    record['generated_evidence']['event_constraints']=events
    return record


def excel_control_option(book,row,field,record,diagnostics,evidence):
    d=record['decision']; current=field['cached_mcm_d']; column=field['column']
    d['executable_control_range']=None
    if not production.numeric(current):
        d['execution_status']='No numeric baseline; investigation only'
        return None
    target=d['suggested_forecast_mcm_d']
    deduction=record['generated_evidence']['construction'].get('explicit_deduction')
    independent=field.get('independent_accounting',True)
    direct=independent and bool(field.get('sensitivity_mcm_d_per_unit'))
    loss_driver=independent and deduction and deduction.get('verified') and deduction.get('manual_driver_supported')
    safe=record['generated_evidence']['construction']['reproduction']['verified'] and (direct or loss_driver)
    # This preserves the legacy operational continuity envelope solely as an
    # editable software bound. It never changes an analytical target or range.
    fraction=rules.DEFAULTS['continuity_fraction']
    low,high=max(0.,current*(1-fraction)),current*(1+fraction)
    reference=target if production.numeric(target) and low<=target<=high else current
    assessment=rules.feasibility(field,record['generated_evidence']['event_constraints'],reference,
        diagnostics['data_as_of'][:7],diagnostics.get('review_as_of',diagnostics['data_as_of']))
    low=max(low,assessment['minimum_forecast_mcm_d'])
    if assessment['maximum_forecast_mcm_d'] is not None: high=min(high,assessment['maximum_forecast_mcm_d'])
    actuals=rules.remaining(field,diagnostics,current)
    asof=diagnostics.get('review_as_of',diagnostics['data_as_of'])
    field_remaining=diagnostics['days_in_month']-int(asof[8:10])
    if actuals['field_actuals_verified'] and field_remaining:
        required=actuals['field_remaining_days_rate_mcm_d']
        weight=field_remaining/diagnostics['days_in_month']
        limits=assessment['verified_operating_limits'] or {}
        low=max(low,current+(limits.get('minimum_mcm_d',0.)-required)*weight)
        if limits.get('maximum_mcm_d') is not None:
            high=min(high,current+(limits['maximum_mcm_d']-required)*weight)
    driver=field['cell'] if direct else deduction['deduction_cell'] if loss_driver else None
    before=field['manual_component_mcm_d'] if direct else deduction['manual_offset_mcm_d'] if loss_driver else None
    def input_for(rate):
        return before+rate-current if direct else before+deduction['gross_mcm_d']-rate-deduction['effective_deduction_mcm_d']
    if safe and high>=low:
        lower_input,upper_input=sorted((input_for(low),input_for(high)))
        d['executable_control_range']={'minimum_forecast_mcm_d':low,'maximum_forecast_mcm_d':high,
            'software_minimum_mcm_d':max(0.,current*(1-fraction)),
            'software_maximum_mcm_d':current*(1+fraction),
            'minimum_manual_input':lower_input,'maximum_manual_input':upper_input,'cell':driver,
            'basis':'Verified software continuity/control safeguard; not physical capacity',
            'legacy_continuity_fraction':fraction}
    for case in d['cases']:
        allowed=safe and low-1e-8<=case['forecast_mcm_d']<=high+1e-8 and not record['generated_evidence']['scope_issues']
        case['execution_status']='Inside existing control range; conditional' if allowed else 'Analytical review only; outside control range or unresolved mapping/scope'
    blockers=list(record['generated_evidence']['scope_issues'])
    if not safe or high<low: blockers.append('Safe reconciled input path unavailable or no feasible remaining-period control interval')
    if production.numeric(target) and (target<low-1e-8 or target>high+1e-8):
        d['suggestion_execution_status']='Independent case outside existing executable control range; only compatible alternatives are editable'
    remainder=rules.remaining(field,diagnostics,reference)
    if remainder['field_remaining_days_rate_mcm_d'] is not None and remainder['field_remaining_days_rate_mcm_d']<0:
        blockers.append('Full-month revision contradicts already observed field volume')
    if field.get('pipeline_coefficient',0)<=0: blockers.append('Outside positive pipeline aggregate scope')
    simulated=None
    if not blockers:
        try:
            simulated=candidates.simulate(book,row,[{'cell':driver,'after':input_for(reference)}],
                [field],evidence.get('field_maintenance',[]))
            if abs(simulated['predicted_cells'][field['cell']]-reference)>1e-8:
                raise ValueError('Nonlinear control cannot reproduce the requested field value exactly')
        except (ValueError,TypeError,IndexError,ZeroDivisionError) as exc:
            blockers.append(str(exc))
    d['execution_status']='Conditional executable control' if not blockers else 'Review only: '+'; '.join(dict.fromkeys(blockers))
    d['simulator_result']=simulated
    ranges=d['executable_control_range'] or {'minimum_forecast_mcm_d':0.,'maximum_forecast_mcm_d':None,
        'minimum_manual_input':None,'maximum_manual_input':None}
    ranges={**ranges,'minimum_change_mcm_d':d['lower_review_mcm_d']-current if d['lower_review_mcm_d'] is not None else None,
        'maximum_change_mcm_d':d['upper_review_mcm_d']-current if d['upper_review_mcm_d'] is not None else None}
    e={'field':field['field'],'column':column,'existing_forecast_mcm_d':current,'proposed_output_mcm_d':target,
        'field_change_mcm_d':d['suggested_change_mcm_d'],'rule_id':'CONSTRUCTION_CASE',
        'source_metrics':{'case':d['selected_case'],'references':record['generated_evidence']['operating']['references']},
        'reason_for_review':d['reason'],'adjustment_outcome':d['status'],'adjustment_range':ranges,
        'feasibility':assessment,'maintenance':deduction,'manual_adjustment':simulated['changes'][0] if simulated else None,
        **remainder}
    return {'kind':'production','label':field['field']+' — '+str(d['selected_case'] or 'review cases'),
        'changes':simulated['changes'] if simulated else [],'scenario_available':not blockers,'review_only':bool(blockers),
        'independent_suggestion':production.numeric(d['suggested_change_mcm_d']) and abs(d['suggested_change_mcm_d'])>1e-8,
        'field_evaluations':[e],'gassco_change_mcm_d':simulated['gassco_change_mcm_d'] if simulated else None,
        'gassco_mcm_d':simulated['gassco_mcm_d'] if simulated else diagnostics['forecast_mcm_d'],
        'method_identity':case_review.VERSION,'applied':False,'published':False}


def control_option(book,row,field,record,diagnostics,evidence):
    """Excel mappings are optional; analytical net-output accounting is the gate."""
    d=record['decision'];g=record['generated_evidence'];current=field['cached_mcm_d']
    excel=excel_control_option(book,row,field,record,diagnostics,evidence)
    excel_range=d.get('executable_control_range')
    d['excel_control_range']=excel_range
    reasons=net_field_scenarios.blockers(field,record)
    target=d.get('suggested_forecast_mcm_d')
    if not production.numeric(current):
        d['scenario_range']=None;return excel
    assessment=rules.feasibility(field,g['event_constraints'],current,diagnostics['data_as_of'][:7],
        diagnostics.get('review_as_of',diagnostics['data_as_of']))
    low=assessment['minimum_forecast_mcm_d'];high=assessment['maximum_forecast_mcm_d']
    remainder=rules.remaining(field,diagnostics,current)
    asof=diagnostics.get('review_as_of',diagnostics['data_as_of'])
    left=diagnostics['days_in_month']-int(asof[8:10])
    if remainder['field_actuals_verified']:
        required=remainder['field_remaining_days_rate_mcm_d']
        if left:
            limits=assessment['verified_operating_limits'] or {}
            weight=left/diagnostics['days_in_month']
            low=max(low,current+(limits.get('minimum_mcm_d',0.)-required)*weight)
            if limits.get('maximum_mcm_d') is not None:
                cap=current+(limits['maximum_mcm_d']-required)*weight
                high=cap if high is None else min(high,cap)
        else:
            actual=field['current_month_actuals']['daily_mcm_d']
            low=high=sum(actual[asof[:8]+f'{day:02}'] for day in range(1,diagnostics['days_in_month']+1))/diagnostics['days_in_month']
    if high is not None and high<low:reasons.append('Inconsistent observed-volume and operating bounds')
    bounds={'minimum_forecast_mcm_d':low,'maximum_forecast_mcm_d':high,
        'minimum_manual_input':None,'maximum_manual_input':None,
        'basis':'Exploratory net field edits: nonnegative output and verified physical/observed-volume constraints; no generic percentage envelope',
        'accounting':net_field_scenarios.VERSION}
    d['scenario_range']=None if reasons else bounds
    # Retain the established export key for readers; accounting identifies the
    # new contract and the real Excel mapping is exported separately.
    d['executable_control_range']=d['scenario_range']
    d['execution_status']='Conditional net field scenario' if not reasons else 'Inspect only: '+'; '.join(reasons)
    d['scenario_blockers']=reasons
    d['simulator_result']=None
    d['suggestion_execution_status']='Net field scenario; Excel mapping optional'
    for case in d['cases']:
        rate=case.get('forecast_mcm_d')
        allowed=not reasons and production.numeric(rate) and rate>=low-1e-8 and (high is None or rate<=high+1e-8)
        case['execution_status']='Conditional net field scenario' if allowed else 'Inspect only or outside verified bounds'
    e={'field':field['field'],'column':field['column'],'existing_forecast_mcm_d':current,
        'proposed_output_mcm_d':target if production.numeric(target) else current,
        'field_change_mcm_d':d.get('suggested_change_mcm_d'),'rule_id':'NET_FIELD_CASE',
        'source_metrics':{'case':d['selected_case'],'references':g['operating']['references']},
        'reason_for_review':d['reason'],'adjustment_outcome':d['status'],'adjustment_range':bounds,
        'feasibility':assessment,'maintenance':g['construction'].get('explicit_deduction'),
        'manual_adjustment':None,**remainder}
    mapping={'range':excel_range,'changes':excel.get('changes',[]) if excel else [],
        'verified':bool(excel and excel.get('scenario_available') and excel.get('changes'))}
    delta=(target-current) if production.numeric(target) else 0.
    return {'kind':'production','label':field['field']+' net field scenario','changes':[],
        'scenario_accounting':net_field_scenarios.VERSION,'excel_mapping':mapping,
        'scenario_available':not reasons,'review_only':bool(reasons),'independent_suggestion':abs(delta)>1e-8,
        'field_evaluations':[e],'gassco_change_mcm_d':None,'gassco_mcm_d':diagnostics['forecast_mcm_d'],
        'method_identity':case_review.VERSION,'applied':False,'published':False}


def analyse(book,row,diagnostics,fields,evidence,context,config=None,knowledge=None):
    facts=knowledge or field_knowledge.load()
    asof=diagnostics.get('review_as_of',diagnostics['data_as_of']); month=asof[:7]
    fields=construction.components(book,row,fields)
    curated={f['column']:field_knowledge.applicable(f['field'],asof,facts) for f in fields}
    sources,coverage=construction.source_evidence(book,month,asof,fields,curated,evidence.get('field_actuals'))
    aggregate_limitation=None
    try:
        coefficients=construction.aggregate_coefficients(book,row,[f['column'] for f in fields])
    except (ValueError,TypeError,IndexError) as exc:
        coefficients={}; aggregate_limitation='Aggregate inclusion cannot be verified: '+str(exc)
    deductions={d['column']:d for d in evidence.get('field_maintenance',[])}
    records=[]; options=[]
    for field in fields:
        col=field['column']; field['pipeline_coefficient']=coefficients.get(col,0)
        if not field.get('profile_diagnostics'):
            field['profile_diagnostics']=profiles.inspect(book,row,field,asof)
        source=sources[col]
        field['profile_diagnostics']=deepcopy(field['profile_diagnostics'])
        actuals={p['month']:p for p in source['history']}
        for point in field['profile_diagnostics']['history']:
            if point['month'] in actuals:
                point['observed_mcm_d']=actuals[point['month']]['mcm_d']
                point['lifecycle']='Raw source gas; helper remains modelled where applicable'
        source['duplicate_mapping']=any(col in x['components'] for x in coverage['duplicate_source_mappings'])
        reconstruction=construction.reproduce(book,row,field)
        generated=construction.construction(book,row,field,deductions.get(col),reconstruction)
        # Match exact curated host identities. Monthly operating context includes
        # elapsed restrictions; executable checks still use their future window.
        original=field.get('operational_evidence') or {}
        names={maintenance.key(field['field'])}
        names.update(maintenance.key(n) for fact in curated[col] for n in fact.get('shared_assets',[]))
        names.update(maintenance.key(n) for n in (original.get('routing_evidence') or {}).get('assets',[]))
        captures=list(evidence.get('operating_history',{}).values())
        archived=[event for capture in captures for event in (capture.get('data') or {}).get('events',[])]
        matched={}
        for event in [*original.get('matching_events',[]),*archived]:
            if maintenance.key(event.get('asset')) not in names or event.get('publication_at','0000')[:10]>asof: continue
            event={**event,'relationship':'direct field' if maintenance.key(event.get('asset'))==maintenance.key(field['field']) else 'shared infrastructure'}
            matched[(event.get('event_id'),event.get('start'))]=event
        operating_events={**original,'matching_events':list(matched.values()),
            'event_read_available':any(c.get('available') for c in captures) or original.get('event_read_available',False)}
        generated['operating_events']=operating_events
        field['operational_evidence']=operating_events
        generated['aggregate_scope_limitation']=aggregate_limitation
        generated['maintenance_comparison']=field_maintenance.reconcile(book,row,field,generated,
            field.get('operational_evidence') or maintenance.field_events({**evidence,'events':evidence.get('events') or {'available':False,'data':None}},field['field'],asof),asof)
        if deductions.get(col) and source['history']:
            point=source['history'][-1]
            if point.get('model_cell'):
                historical_row=re.search(r'\d+$',point['model_cell'])[0]
                helper_col=re.sub(r'\d+','',deductions[col]['gross_cell'].split('!')[1])
                helper=helper_col+historical_row
                generated['helper_actual_comparison']={'month':point['month'],'helper_cell':production.SHEET+'!'+helper,
                    'helper_value_mcm_d':cell(book,production.SHEET,helper),'helper_formula':cell(book,production.SHEET,helper,True),
                    'raw_field_mcm_d':point['mcm_d'],'lifecycle':'Modelled underlying helper; not promoted to observed field gas',
                    'scope':'Gross/helper versus marketed net gas; reconcile loss and host scope before re-anchoring'}
        if generated['forecast_construction']=='specialised model':
            generated['annual_diagnostics']=construction.annual_diagnostics(book,row,field)
        source['profile_comparisons']=field_ranges.expected_history(book,row,field,generated,source,month) if reconstruction['verified'] else []
        independent_field={k:v for k,v in field.items() if k not in ('candidate_diagnostics','case_review')}
        args={'field':independent_field,'construction':generated,'source':source,'facts':curated[col],
            'diagnostics':{k:diagnostics[k] for k in ('data_as_of','days_in_month','remaining_days')}
                | {'review_as_of':asof},'config':config}
        record=deepcopy(_decision(json.dumps(args,sort_keys=True,ensure_ascii=False,allow_nan=False)))
        record['context']=context
        record=constrained(field,record,diagnostics,evidence)
        option=control_option(book,row,field,record,diagnostics,evidence)
        record['decision']['adjustment_ranges']=field_allocation.adjustment_ranges(field,record,option)
        field['case_review']=record
        records.append(record)
        if option and record['decision']['status']!='Outside target / inactive': options.append(option)
    summary={'kind':'no-change','method_identity':case_review.VERSION,'candidate_coverage':{
        'fields_screened':len(fields),'eligible_controls':sum(bool(o.get('excel_mapping',{}).get('verified')) for o in options),
        'eligible_field_scenarios':sum(o.get('scenario_available',False) for o in options),
        'statistical_range_coverage':sum(r['generated_evidence'].get('comparable_range',{}).get('available',False) for r in records),
        'normal_variability_range_coverage':sum(any(c['id'].startswith('profile-deviation-') and c.get('scenario_eligible') for c in r['decision']['cases']) for r in records),
        'supported_coverage_mcm_d':0.,'including_conditional_coverage_mcm_d':0.,
        'interpretation':'Individual cases are not additive deliverability; selected fields are simulated jointly',
        'conditional_candidates':sum(r['decision']['status']=='Conditional adjustment' for r in records)}}
    return {'fields':fields,'records':records,'source_coverage':coverage,'candidates':[summary,*options],
        'method':{'id':'case-based','version':case_review.VERSION,'configuration':{**case_review.DEFAULTS,**(config or {})},
            'configuration_identity':case_review.configuration_identity(config),'knowledge_identity':field_knowledge.identity() if knowledge is None else hashlib.sha256(json.dumps(knowledge,sort_keys=True).encode()).hexdigest(),
            'adoption':'Sole active field adjustment engine; analyst scenario selection remains explicit'}}
