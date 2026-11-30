"""Presentation-facing field choices; existing engines own all numerical checks."""
import streamlit as st
from copy import deepcopy

from . import candidates, candidate_options, candidate_rules, performance, production, review_methods, field_knowledge, case_review, field_allocation, net_field_scenarios

INPUT_SEMANTICS='signed-net-field-adjustment-v1'


@st.cache_data(show_spinner=False,max_entries=8)
def _method_bundle(registration,month,as_of,run_id,method,version,config_id,knowledge_id,implementation_id,maintenance_id,_bundle,_books):
    return review_methods.activate(_bundle,_books,method)


@performance.timed('fields.method_bundle')
def method_bundle(bundle,books,method=review_methods.METHOD):
    if method!=review_methods.METHOD: raise ValueError('Legacy recommendations are retired')
    current=review_methods.identity(bundle)
    configuration=case_review.configuration_identity()
    knowledge=field_knowledge.identity()
    implementation=review_methods.implementation_identity()
    maintenance=review_methods.maintenance_identity(bundle)
    if (current.get('id')==method and current.get('version')==case_review.VERSION
            and current.get('configuration_identity')==configuration
            and current.get('knowledge_identity')==knowledge
            and current.get('implementation_identity')==implementation
            and current.get('maintenance_identity')==maintenance):
        return bundle
    return _method_bundle(bundle['registration_id'],bundle['reporting_month'],bundle['requested_as_of'],
        bundle['run_id'],method,case_review.VERSION,configuration,knowledge,implementation,maintenance,bundle,books)


@st.cache_data(show_spinner=False, max_entries=256)
def field_simulation(registration, month, as_of, run_id, changes, _book, _row, _fields, _deductions):
    return candidates.simulate(_book, _row, [{'cell':cell,'after':value} for cell,value in changes], _fields, _deductions)


def screen(bundle, books, expectation):
    return bundle['production']['candidates']


@st.cache_data(show_spinner=False,max_entries=32)
def _package(registration,month,as_of,run_id,method_scope,target,pinned,excluded,context,_bundle,_books):
    return _calculate_package(_bundle,_books,target,pinned,excluded,context)


def _calculate_package(_bundle,_books,target,pinned,excluded,context=None,*,include_independent=True):
    options=catalogue(_bundle['production']['candidates'])
    def simulate(values):
        choices={col:{'include':True,'forecast':value} for col,value in values.items()}
        return simulate_choices(_bundle,_books,choices,options)
    analyst_pinned=dict(pinned); independent={}; independent_cases={}; independent_limits=[]
    for record in (_bundle['production']['field_reviews'] if include_independent else ()):
        col=record['column'];d=record['decision'];delta=d.get('suggested_change_mcm_d')
        if col in analyst_pinned or col in excluded or not field_allocation.actionable(delta):continue
        if col not in options or not executable(options[col]):continue
        case=next((c for c in d['cases'] if c['id']==d.get('selected_case')),None)
        if not case or not case.get('allocation_eligible',True):continue
        try:
            simulate({**analyst_pinned,**independent,col:d['suggested_forecast_mcm_d']})
            independent[col]=d['suggested_forecast_mcm_d'];independent_cases[col]=case
        except (ValueError,TypeError) as exc:independent_limits.append({'column':col,'reason':str(exc)})
    pinned=tuple(sorted({**independent,**analyst_pinned}.items()))
    pinned_effect=simulate(dict(pinned))['gassco_change_mcm_d'] if pinned else 0.
    # Alternatives answer the signed national target. A larger independent
    # correction can leave an opposite residual; it must not flip every field's
    # suggested direction merely to force a balanced package.
    ranked,inventory=field_allocation.rank(_bundle['production']['field_registry'],_bundle['production']['field_reviews'],options,target)
    withheld = not production.numeric(target) or bool(context and not context.get('automatic_balancing_allowed', True))
    usable = [r for r in ranked if r['priority'] <= 2] if withheld else ranked
    usable=sorted(usable,key=lambda case:(case['priority'],-abs(case['suggested_change_mcm_d']),case['ranking_key']))
    package=(field_allocation.allocate(usable,target,simulate,dict(pinned),excluded) if production.numeric(target) else
        {'target_mcm_d':None,'recommended_total_mcm_d':pinned_effect,'remaining_mcm_d':None,'complete':False,
         'selected_forecasts':dict(pinned),'allocations':{},'optional_balancing_total_mcm_d':0.,
         'status':'Maintenance requirement incomplete; independent field corrections only'})
    package['analyst_pinned_forecasts']=analyst_pinned
    package['independent_forecasts']=independent
    package['independent_total_mcm_d']=simulate(independent)['gassco_change_mcm_d'] if independent else 0.
    package['independent_limitations']=independent_limits
    for col,case in independent_cases.items():
        field=next(f for f in _bundle['production']['field_registry'] if f['column']==col)
        package['allocations'][col]={'column':col,'field':field['field'],'forecast_mcm_d':independent[col],
            'change_mcm_d':independent[col]-field['cached_mcm_d'],'priority':1,'rank':0,
            'case_id':case['id'],'mode':'discrete','role':'independent forecast correction',
            'allocation_reason':'Full independent conditional field correction, selected without regard to national residual',
            'recommendation_at_endpoint':True,'stages':[]}
    package['recommendation_context'] = context or {}
    package['optional_balancing_withheld'] = withheld
    package['scenario_order']=[{'column':case['column'],'case_id':case['case_id']} for case in usable]
    package['withheld_cases'] = [r for r in ranked if r not in usable]
    reconciliation=_bundle['production'].get('mtd_reconciliation',{})
    package['mtd_reconciliation_explained']=reconciliation.get('explained')
    package['validation_notice']=reconciliation.get('notice') if reconciliation.get('explained') is False else None
    for row in inventory:
        allocation=package['allocations'].get(row['column'])
        row['recommended_change_mcm_d']=allocation['change_mcm_d'] if allocation else 0.
        row['recommended_forecast_mcm_d']=allocation['forecast_mcm_d'] if allocation else None
        if row['column'] in analyst_pinned:
            field=next(f for f in _bundle['production']['field_registry'] if f['column']==row['column'])
            row.update(recommended_forecast_mcm_d=analyst_pinned[row['column']],
                recommended_change_mcm_d=analyst_pinned[row['column']]-field['cached_mcm_d'],pinned=True)
        row['allocation']=allocation
        row['preferred_case_rank']=row['rank']
        if allocation:
            row.update(rank=allocation['rank'],priority=allocation['priority'])
    package['balancing_forecasts']={col:value for col,value in package['selected_forecasts'].items() if col not in independent and col not in analyst_pinned}
    package['accounting_basis']='Manual net-field changes to enter separately in Excel; explain the national target, not an extra deduction from the conditional outlook'
    package['allocation_roles']={'independent_mcm_d':package['independent_total_mcm_d'],
        'optional_portfolio_allocation_mcm_d':package['recommended_total_mcm_d']-package['independent_total_mcm_d'],
        'unallocated_mcm_d':package['remaining_mcm_d'],
        'unknown_maintenance_is_field_prediction':False}
    return {**package,'inventory':inventory,'ranked_cases':ranked,'method_identity':review_methods.identity(_bundle)}


def recommended_package(bundle,books,expectation,pinned=None,excluded=()):
    target=expectation.get('difference_from_workbook_mcm_d')
    context=expectation.get('recommendation_context', {})
    if pinned or excluded:
        # Analyst choices and exclusions stay in the session. Only the common
        # unselected recommendation is held in the shared calculation cache.
        return _calculate_package(bundle,books,target,tuple(sorted((pinned or {}).items())),tuple(sorted(excluded)),context)
    return _package(bundle['registration_id'],bundle['reporting_month'],bundle['requested_as_of'],bundle['run_id'],
        review_methods.scope(bundle),target,tuple(sorted((pinned or {}).items())),tuple(sorted(excluded)),context,bundle,books)


def catalogue(result):
    return {option['field_evaluations'][0]['column']:option for option in result
        if not option.get('package_type') and option.get('field_evaluations')}


def split_options(options, package):
    rows={r['column']:r for r in package['inventory']}
    ordered=sorted(options.values(),key=lambda o:(rows.get(o['field_evaluations'][0]['column'],{}).get('rank') or 999,
        o['field_evaluations'][0]['field']))
    recommended=[o for o in ordered if o['field_evaluations'][0]['column'] in package['selected_forecasts']]
    recommended.sort(key=lambda o:-abs(package['selected_forecasts'][o['field_evaluations'][0]['column']]-o['field_evaluations'][0]['existing_forecast_mcm_d']))
    additional=[o for o in ordered if o not in recommended and any(
        rows.get(o['field_evaluations'][0]['column'],{}).get('adjustment_ranges',{}).get(side,{}).get('options')
        for side in ('down','up'))]
    return recommended,additional


def executable(option):
    return bool((option.get('changes') or option.get('scenario_accounting')==net_field_scenarios.VERSION) and option.get('scenario_available', True) and not option.get('review_only'))


def baseline(bundle):
    return {'kind':'production', 'changes':[], 'gassco_change_mcm_d':0.,
        'gassco_mcm_d':bundle['production']['diagnostics']['forecast_mcm_d'], 'label':'No field adjustments',
        'field_assumptions':[], 'method_identity':review_methods.identity(bundle), 'applied':False, 'published':False}


def prepare(model, options, package=None):
    choices=model.setdefault('field_choices',{})
    suggestions=(package or {}).get('independent_forecasts',{})
    for column,option in options.items():
        e=option['field_evaluations'][0]; bounds=e['adjustment_range']
        suggested=suggestions.get(column,e['existing_forecast_mcm_d'] if package is not None else e['proposed_output_mcm_d'])
        high=bounds.get('maximum_forecast_mcm_d')
        if not production.numeric(suggested) or suggested<bounds.get('minimum_forecast_mcm_d',0.) or high is not None and suggested>high:
            suggested=e['existing_forecast_mcm_d']
        choice=choices.setdefault(column,{'include':False,'forecast':suggested,'edited':False,'excluded':False,
            'optional_allocation':False})
        if package is not None and not any(choice.get(key) for key in ('include','edited','excluded')):
            choice['forecast']=suggested
            choice['optional_allocation']=False
        baseline=e['existing_forecast_mcm_d']
        original=choice.setdefault('workbook_mcm_d',baseline)
        if abs(original-baseline)>1e-8:
            raise ValueError(e['field'].title()+': draft baseline differs from this workbook; reopen its original review context')
        choice['input_semantics']=INPUT_SEMANTICS
    return choices


def residual_package(model,bundle,books,package):
    if package.get('optional_balancing_withheld') or not production.numeric(package.get('target_mcm_d')):
        return package
    pinned={col:choice['forecast'] for col,choice in model['field_choices'].items() if choice['include']}
    excluded=[col for col,choice in model['field_choices'].items() if choice.get('excluded') and col not in pinned]
    return _calculate_package(bundle,books,package['target_mcm_d'],pinned,excluded,
        package.get('recommendation_context'),include_independent=False)


def use_recommended(model,bundle,books,options,package,fill=False):
    prepare(model,options,package)
    if fill:
        if package.get('optional_balancing_withheld') or not production.numeric(package.get('target_mcm_d')):
            return
        try:
            package=residual_package(model,bundle,books,package)
        except (ValueError,TypeError,KeyError) as exc:
            model['field_error']=str(exc)
            return
    changes=package['balancing_forecasts'] if fill else package['independent_forecasts']
    for col,choice in model['field_choices'].items():
        if choice.get('excluded') or (fill and choice['include']) or (not fill and choice.get('edited')):
            continue
        if col in changes:
            choice.update(include=True,forecast=changes[col],edited=False,excluded=False,
                          optional_allocation=fill)
    model['editor_revision']=model.get('editor_revision',0)+1
    model.pop('saved_notice',None)
    update(model,bundle,books,options)
    st.session_state.pop('prepared_bundle',None)


def editor_changes(model, columns, edited_rows):
    """Streamlit reports original row positions; persistent state uses field IDs."""
    for position, updates in edited_rows.items():
        if int(position) < 0 or int(position) >= len(columns):
            raise ValueError('Unknown field row')
        choice = model['field_choices'][columns[int(position)]]
        if 'Include' in updates:
            choice['include'] = bool(updates['Include'])
            choice['excluded'] = not choice['include']
        if 'Select' in updates:
            choice['include'] = bool(updates['Select'])
            choice['excluded'] = not choice['include']
        if 'Apply' in updates:
            choice['include'] = bool(updates['Apply'])
            choice['excluded'] = not choice['include']
        if 'My forecast' in updates:
            choice.update(forecast=updates['My forecast'], edited=True)
        if 'Your adjustment (mcm/d)' in updates:
            delta=updates['Your adjustment (mcm/d)']
            choice.update(forecast=choice['workbook_mcm_d']+delta if production.numeric(delta) else delta,edited=True)
        if 'Change' in updates:
            delta=updates['Change']
            choice.update(forecast=choice['workbook_mcm_d']+delta if production.numeric(delta) else delta,edited=True)


def control_value(field, evaluation, value):
    name = field['field'].title()
    if not production.numeric(value):
        raise ValueError(name+': enter a finite full-month forecast in mcm/d')
    bounds = evaluation['adjustment_range']
    lower, upper = bounds.get('minimum_forecast_mcm_d', 0.), bounds.get('maximum_forecast_mcm_d')
    if value < lower-1e-8 or upper is not None and value > upper+1e-8:
        interval = f'{lower:.6g} to {upper:.6g}' if upper is not None else f'at least {lower:.6g}'
        raise ValueError(f'{name}: permitted forecast is {interval} mcm/d (executable control bound); entered {value:.6g}')
    manual = evaluation.get('manual_adjustment')
    if not manual:
        raise ValueError(name+': no verified executable workbook control')
    driver, before = manual['cell'], manual['before']
    if driver == field['cell'] and 'sensitivity_mcm_d_per_unit' in field:
        return before + value - field['cached_mcm_d']
    deduction = evaluation.get('maintenance')
    if deduction and driver == deduction['deduction_cell'] and deduction['verified'] and deduction['manual_driver_supported']:
        return before + deduction['gross_mcm_d'] - value - deduction['effective_deduction_mcm_d']
    raise ValueError(name+': requested output has no verified manual adjustment path')


def simulate_choices(bundle, books, choices, options):
    fields = bundle['production']['field_registry']
    if any(o.get('scenario_accounting')==net_field_scenarios.VERSION for o in options.values()):
        combined=net_field_scenarios.simulate(books['production'],bundle['validation']['production_row'],fields,choices,options,bundle['production']['diagnostics'])
        combined['method_identity']=review_methods.identity(bundle)
        return combined
    by_column = {field['column']:field for field in fields}
    def calculate(changes):
        return field_simulation(bundle['registration_id'],bundle['reporting_month'],bundle['requested_as_of'],
            bundle['run_id'],tuple((c['cell'],c['after']) for c in changes),books['production'],
            bundle['validation']['production_row'],fields,bundle['maintenance']['field_maintenance'])
    changes, evaluations, assumptions = [], [], []
    for column, choice in sorted(choices.items()):
        if not choice['include']:
            continue
        option = options.get(column)
        if not option or not executable(option):
            raise ValueError(by_column.get(column, {}).get('field', column).title()+': investigation only; cannot simulate')
        field, evaluation = by_column[column], option['field_evaluations'][0]
        value = choice['forecast']
        original=choice.get('workbook_mcm_d',field['cached_mcm_d'])
        if abs(original-field['cached_mcm_d'])>1e-8:
            raise ValueError(field['field'].title()+': draft belongs to a different workbook baseline')
        after = control_value(field, evaluation, value)
        bounds=evaluation['adjustment_range']
        after=candidate_options.solve_output(option['changes'][0]['cell'],field['cell'],value,
            bounds['minimum_manual_input'],bounds['maximum_manual_input'],calculate,after)
        checked = candidate_options.at_input(option, after, calculate, fields, bundle['production']['diagnostics'])
        if checked is None or abs(checked['predicted_cells'][field['cell']]-value)>1e-8:
            raise ValueError(field['field'].title()+': value violates the verified control or remaining-period bounds')
        changes.extend(checked['changes'])
        evaluations.extend(checked['field_evaluations'])
        assumptions.append({'column':column,'field':field['field'], 'workbook_mcm_d':field['cached_mcm_d'],
            'forecast_mcm_d':value,'change_mcm_d':value-field['cached_mcm_d'],
            'suggested_mcm_d':evaluation['proposed_output_mcm_d'],'input_semantics':INPUT_SEMANTICS})
    if not candidate_rules.joint_capacity_supported(evaluations):
        assets = sorted({check['asset'] for evaluation in evaluations
            for check in evaluation['feasibility'].get('shared_capacity_checks',[])})
        raise ValueError('Selected fields exceed a verified shared-facility capacity envelope: '+', '.join(assets))
    if not assumptions:
        return baseline(bundle)
    combined = calculate(changes)
    for assumption in assumptions:
        cell = by_column[assumption['column']]['cell']
        if abs(combined['predicted_cells'][cell]-assumption['forecast_mcm_d'])>1e-8:
            raise ValueError(assumption['field'].title()+': joint calculation changes another selected field')
    combined.update(label='Analyst field assumptions',field_assumptions=assumptions,field_evaluations=evaluations)
    combined['method_identity']=review_methods.identity(bundle)
    combined['joint_feasibility']='Verified shared constraints checked where supplied; remaining unverified headroom stays conditional'
    return combined


def restore_choices(model, bundle, options):
    """Translate an explicitly reopened legacy scenario; never rewrite its record."""
    saved = model.get('simulation') or {}
    workspace=saved.get('field_workspace') or {}
    if workspace.get('field_choices'):
        model['field_choices']=deepcopy(workspace['field_choices'])
        prepare(model,options)
        if workspace.get('input_semantics')==INPUT_SEMANTICS:
            for col,choice in model['field_choices'].items():
                delta=choice.get('adjustment_mcm_d')
                if not choice.get('include') and delta is None and not production.numeric(choice.get('forecast')): continue
                if not production.numeric(delta) or abs(choice['forecast']-choice['workbook_mcm_d']-delta)>1e-8:
                    raise ValueError(col+': saved signed adjustment and original baseline do not reconcile')
        return
    prepare(model, options)
    if not saved.get('changes'):
        return
    selected = {}
    for change in saved['changes']:
        match = None
        for column, option in options.items():
            if not executable(option):
                continue
            controls = option.get('changes') or (option.get('excel_mapping') or {}).get('changes')
            if controls and controls[0]['cell'] == change['cell']:
                match = column, option
                break
        if match is None:
            raise ValueError('Saved scenario contains a field unavailable under the current evidence; keep it as a historical review')
        column, option = match
        field = next(f for f in bundle['production']['field_registry'] if f['column']==column)
        value = saved.get('predicted_cells', {}).get(field['cell'])
        if not production.numeric(value):raise ValueError('Saved scenario has no verified field output')
        if option.get('scenario_accounting')!=net_field_scenarios.VERSION:
            control_value(field, option['field_evaluations'][0], value)
        selected[column] = {'include':True,'forecast':value,'edited':True,'excluded':False,
            'workbook_mcm_d':field['cached_mcm_d'],'input_semantics':INPUT_SEMANTICS}
    model['field_choices'].update(selected)


def update(model, bundle, books, options):
    try:
        proposed = simulate_choices(bundle, books, model['field_choices'], options)
    except (ValueError, TypeError, KeyError) as exc:
        model['field_error'] = str(exc)
        if not model.get('simulation'):
            model['simulation'] = baseline(bundle)
        return False
    model['simulation'] = proposed
    model['pending_changes'] = [{'cell':c['cell'],'after':c['after']} for c in proposed['changes']]
    model['active_fields'] = {row['column']:row['forecast_mcm_d'] for row in proposed['field_assumptions']}
    model['constraint_validation'] = proposed.get('joint_feasibility','No field changes selected')
    model.pop('field_error', None)
    return True


def reset(model, bundle, options, package=None):
    model['field_choices'] = {}
    model.pop('recommended_package',None)
    prepare(model, options,package)
    model.update(simulation=baseline(bundle),pending_changes=[],active_fields={},fields={})
    model['editor_revision'] = model.get('editor_revision',0)+1
    model.pop('field_error',None)
    model.pop('saved_notice',None)
    model.pop('restore_notice',None)
    st.session_state.pop('prepared_bundle',None)


def workspace_export(model):
    """Explicit signed input contract while retaining readable absolute drafts."""
    choices={col:{**c,'adjustment_mcm_d':c['forecast']-c['workbook_mcm_d'] if production.numeric(c.get('forecast')) else None}
             for col,c in model.get('field_choices',{}).items()}
    return {'input_semantics':INPUT_SEMANTICS,'field_choices':choices,
        **{k:model.get(k) for k in ('recommended_package_reference','constraint_validation','forecast_overlays')}}
