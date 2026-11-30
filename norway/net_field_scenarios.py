"""Read-only net field scenarios through the workbook's exact aggregate formulas."""
from copy import deepcopy
from . import production, candidate_rules

VERSION='net-field-output-v1'


def blockers(field, record):
    g=record['generated_evidence']; source=g['source']; reasons=[]
    if not production.numeric(field.get('cached_mcm_d')) or field['cached_mcm_d']<0:reasons.append('Net field baseline unavailable')
    if field.get('pipeline_coefficient')!=1:reasons.append('Unique positive national contribution not verified')
    if not field.get('independent_accounting',True):reasons.append('Shared host component accounting unresolved')
    if not source.get('scope'):reasons.append('Net gas field identity not mapped')
    if source.get('duplicate_mapping'):reasons.append('Source maps to multiple components')
    reasons.extend(s for s in g['scope_issues'] if any(term in s.lower() for term in ('scope','licence','commissioning','predates')))
    return list(dict.fromkeys(reasons))


def simulate(book,row,fields,choices,options,diagnostics):
    # Field scenarios need net outputs and aggregates. Publication lookup cells
    # are unchanged cached boundaries and are expensive to expand on every trial;
    # retain the original default for all workbook-control verification callers.
    baseline=production.aggregate_check(book,row,include_publication=False)
    if not baseline['verified']:raise ValueError('National baseline aggregate does not reconcile')
    by_col={f['column']:f for f in fields};overrides={};assumptions=[];evaluations=[]
    for col,choice in sorted(choices.items()):
        if not choice.get('include'):continue
        field=by_col.get(col);option=options.get(col)
        if not field or not option or not option.get('scenario_available') or option.get('review_only'):
            raise ValueError(col+': net field scenario accounting unavailable')
        reasons=blockers(field,field['case_review'])
        if reasons:raise ValueError(field['field']+': '+'; '.join(reasons))
        value=choice.get('forecast');current=field['cached_mcm_d']
        if not production.numeric(value) or value<0:raise ValueError(field['field']+': enter a finite nonnegative net forecast')
        if abs(choice.get('workbook_mcm_d',current)-current)>1e-8:raise ValueError(field['field']+': draft belongs to a different workbook baseline')
        e=deepcopy(option['field_evaluations'][0]);bounds=e['adjustment_range']
        if value<bounds['minimum_forecast_mcm_d']-1e-8 or bounds['maximum_forecast_mcm_d'] is not None and value>bounds['maximum_forecast_mcm_d']+1e-8:
            raise ValueError(field['field']+': forecast violates observed-volume or verified operating bounds')
        feasibility=candidate_rules.feasibility(field,field['case_review']['generated_evidence']['event_constraints'],value,diagnostics['data_as_of'][:7],diagnostics.get('review_as_of',diagnostics['data_as_of']))
        if abs(feasibility['bounded_target_mcm_d']-value)>1e-8:raise ValueError(field['field']+': verified physical dependency contradicts scenario')
        remainder=candidate_rules.remaining(field,diagnostics,value)
        required=remainder['field_remaining_days_rate_mcm_d']
        if required is not None and required<0:raise ValueError(field['field']+': contradicts observed field volume')
        e.update(field_change_mcm_d=value-current,proposed_output_mcm_d=value,feasibility=feasibility,**remainder)
        evaluations.append(e);overrides[col+str(row)]=value
        ranges=field['case_review']['decision'].get('adjustment_ranges',{})
        down=ranges.get('down',{}).get('scenario_endpoint_mcm_d')
        up=ranges.get('up',{}).get('scenario_endpoint_mcm_d')
        supported=(value>=current-1e-8 or production.numeric(down) and value>=down-1e-8) and (value<=current+1e-8 or production.numeric(up) and value<=up+1e-8)
        assumptions.append({'range_classification':'Within conditional field alternatives' if supported else 'Wider exploratory analyst edit; operating magnitude not established',
            'column':col,'field':field['field'],'workbook_mcm_d':current,'forecast_mcm_d':value,
            'change_mcm_d':value-current,'suggested_mcm_d':option['field_evaluations'][0]['proposed_output_mcm_d'],
            'input_semantics':'signed-net-field-adjustment-v1','accounting':VERSION,
            'excel_mapping':option.get('excel_mapping')})
    if not candidate_rules.joint_capacity_supported(evaluations):raise ValueError('Selected fields exceed verified shared-facility capacity')
    after=production.downstream(book,row,overrides,include_publication=False)
    forecast_cell=production.forecast_address(book,row)
    return {'kind':'production','changes':[],'net_field_overrides':overrides,
        'predicted_cells':{production.SHEET+'!'+a:v for a,v in {**after,**overrides}.items()},
        'gassco_mcm_d':after[forecast_cell],'gassco_change_mcm_d':after[forecast_cell]-baseline['recalculated'][forecast_cell],
        'field_assumptions':assumptions,'field_evaluations':evaluations,'scenario_accounting':VERSION,
        'verification':'Unique net field outputs with exact national aggregate formulas; workbook inputs untouched',
        'joint_feasibility':'Verified shared dependencies checked; unquantified operating headroom remains conditional',
        'label':'Analyst net field scenarios','applied':False,'published':False}
