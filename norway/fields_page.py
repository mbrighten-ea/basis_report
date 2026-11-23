"""Field history, existing signed scenario editor and supporting evidence."""
import streamlit as st

from norway import case_ui, field_scenarios, performance, production, ui


def remember_field():
    st.session_state['inspection_column'] = st.session_state['_inspect_field']


def signed_input_changed(identity):
    """Switch only edited inputs from compact automatic to exact display."""
    st.session_state.setdefault('_field_detail_manual',{})[identity] = True


def limitations(field, evaluation):
    messages = []
    if evaluation:
        feasibility = evaluation.get('feasibility', {})
        messages.extend(feasibility.get('uncertainties', []))
        messages.extend(feasibility.get('conflicting_evidence', []))
    if not field.get('verified_operating_limits'):
        messages.append('Historical ranges are statistical; technical capacity and shared-facility headroom are unverified.')
    return list(dict.fromkeys(str(message) for message in messages))


@performance.timed('field.profile')
def main():
    _, bundle, books = ui.context()
    expectation = ui.production_outlook(bundle)['scenario_outlook']
    options = field_scenarios.catalogue(field_scenarios.screen(bundle, books, expectation))
    fields = {field['column']:field for field in bundle['production']['field_registry']
        if field.get('profile_diagnostics', {}).get('history') or field.get('case_review')}
    if not fields:
        st.caption('No comparable monthly field history is available in this snapshot.')
        st.page_link(str(ui.ROOT/'norway/production_page.py'),label='Return to Production')
        return
    columns = sorted(fields, key=lambda column:fields[column]['field'])
    selected = st.session_state.get('inspection_column')
    if selected not in fields:
        selected = columns[0]
    if st.session_state.get('_inspect_field') not in fields:
        st.session_state['_inspect_field'] = selected
    with st.container(horizontal=True,vertical_alignment='center',gap='small',key='fields_selector'):
        column = st.selectbox('Field',columns,format_func=lambda value:fields[value]['field'].title(),
            key='_inspect_field',on_change=remember_field,label_visibility='collapsed',width=320)
        st.page_link(str(ui.ROOT/'norway/production_page.py'),label='Return to Production',width='content')
    st.session_state['inspection_column'] = column
    field=fields[column]
    model=ui.draft(bundle)
    if model.get('field_error'): st.caption('Showing the last valid active scenario until the pending input is corrected.')
    package=field_scenarios.recommended_package(bundle,books,expectation)
    chart,editor=st.columns([.65,.35],gap='medium')
    with chart.container(key='field_history'):
        case_ui.history(field,field['case_review'],bundle,model.get('active_fields',{}).get(column),package)
    with editor.container(key='field_adjustment_editor'):
        adjustment_editor(field,model,bundle,books,options,package)
        case_ui.recommendations(field,field['case_review'],package)
    case_ui.technical_details(field,field['case_review'],bundle,model.get('active_fields',{}).get(column),package)


def adjustment_editor(field,model,bundle,books,options,package):
    """Preview inputs locally; only Apply changes the existing national scenario."""
    column=field['column']; option=options.get(column)
    number=ui.analytical_number
    st.markdown('**Field adjustment**')
    base=field['cached_mcm_d']
    allocation=package.get('allocations',{}).get(column)
    independent=package.get('independent_forecasts',{}).get(column)
    st.caption('Workbook forecast **'+number(base)+' mcm/d**')
    if production.numeric(independent):
        st.caption('Independent recommendation **'+number(independent-base,True)+' mcm/d**')
    elif allocation:
        st.caption('Optional balancing example **'+number(allocation['change_mcm_d'],True)+' mcm/d**')
    if option and field_scenarios.executable(option):
        field_scenarios.prepare(model,options,package)
        evaluation=option['field_evaluations'][0]
        base=evaluation['existing_forecast_mcm_d']
        ranges=field['case_review']['decision'].get('adjustment_ranges',{})
        low=ranges.get('down',{}).get('scenario_endpoint_mcm_d')
        high=ranges.get('up',{}).get('scenario_endpoint_mcm_d')
        # Revision keys follow the existing table/reset lifecycle. Preview widget
        # state never becomes an active selection before explicit Apply.
        key=column+'_'+str(model.get('editor_revision',0))
        forecast=model['field_choices'][column]['forecast']
        entered=st.session_state.get('_field_detail_inputs',{}).get(column,{})
        # Keep the analyst's exact signed input for display instead of exposing
        # subtraction round-off after Apply. A changed workbook/table choice
        # invalidates this presentation value; the simulator still uses forecast.
        initial_delta=(entered['change'] if entered.get('forecast')==forecast and entered.get('workbook')==base
            else forecast-base)
        remembered=entered.get('forecast')==forecast and entered.get('workbook')==base
        manual=st.session_state.get('_field_detail_manual',{}).get(key,
            entered.get('manual',True) if remembered else model['field_choices'][column].get('edited',False))
        delta=st.number_input('Signed adjustment (mcm/d)',
            value=float(initial_delta),step=.01,format='%.16g' if manual else '%.3g',
            key='_field_detail_change_'+key,
            on_change=signed_input_changed,args=(key,),
            help='Signed Excel change to this full-month forecast. Automatic values display three significant figures; Apply retains their full precision. Typed values remain exact. Positive raises production; negative lowers it.')
        alternatives=['Manual signed change']+(['Lower bound'] if low is not None else [])+(['Upper bound'] if high is not None else [])
        alternative=st.selectbox('Field alternative',alternatives,key='_field_detail_alternative_'+key,
            help=('Conditional forecast range: '+number(low)+' to '+number(high)+' mcm/d. ' if low is not None and high is not None else
                'Conditional range not established; accounting constraints still apply. ')+
                'Lower/upper bound replaces the manual input. One-month alternatives, not verified physical limits; wider exploratory cases remain in technical details.')
        value=low if alternative=='Lower bound' else high if alternative=='Upper bound' else base+delta
        with st.container(horizontal=True,vertical_alignment='center',gap='small'):
            st.markdown('Resulting field forecast **'+number(value)+' mcm/d**',width='stretch')
            apply=st.button('Apply field change',key='_field_detail_apply_'+key,type='primary',width='content')
        active=model.get('active_fields',{}).get(column)
        choice=model['field_choices'][column]
        if production.numeric(active) and choice.get('optional_allocation') and not choice.get('edited'):
            st.caption('Active change was selected using Fill remainder.')
        applied=production.numeric(active) and abs(value-active)<1e-10
        st.caption('Applied '+number(active-base,True)+' mcm/d' if applied else
            'Preview · not applied'+(' (active '+number(active-base,True)+' mcm/d)' if production.numeric(active) else ''))
        if apply:
            model['field_choices'][column].update(forecast=value,include=True,edited=True,excluded=False)
            field_scenarios.update(model,bundle,books,options)
            if model.get('field_error'):st.error(model['field_error'])
            else:
                st.session_state.setdefault('_field_detail_inputs',{})[column]={
                    'workbook':base,'forecast':value,'change':delta if alternative=='Manual signed change' else value-base,
                    'manual':bool(manual and alternative=='Manual signed change')}
                model['editor_revision']=model.get('editor_revision',0)+1
                model.pop('saved_notice',None)
                model['field_apply_notice']={'column':column,'message':'Applied to draft'}
                st.session_state.pop('prepared_bundle',None)
                st.rerun()
    else:
        st.caption('Discovery only: '+str((option or {}).get('scenario_unavailable_reason') or
            'A verified executable national accounting path is not established for this field.'))


if __name__ == '__main__':
    main()
