"""Production, maintenance and suggestion-only field simulations."""
import pandas as pd
from datetime import date,timedelta
import streamlit as st
from norway import forecast, observation_quality, ui, ui_session, field_scenarios, production_actuals
from norway.field_scenarios import field_simulation


def observed_source(bundle):
    snapshot = bundle.get('actuals_snapshot')
    _, description = production_actuals.status(bundle, {'snapshot': snapshot})
    if snapshot:
        captured = snapshot['retrieved_at']
        description += f". Retrieved {captured[:10]} {captured[11:16]} UTC."
        revisions = [r for r in snapshot.get('revisions', []) if r['date'] <= snapshot['observation_cutoff']]
        if revisions:
            description += ' Revised observations: ' + ', '.join(
                f"{r['date']} ({r['previous_mcm_d']:.2f} to {r['actual_mcm_d']:.2f} mcm/d)" for r in revisions) + '.'
    return description


def reporting_controls(state, bundle):
    """Keep the existing deliberate refresh actions beside their source context."""
    # Leave clearance below the fixed navigation when the context row wraps.
    st.space('xxsmall')
    actuals = st.session_state.get('actuals_status', {'snapshot':None, 'message':production_actuals.BLOCKER})
    forecast_status, observed_status = production_actuals.status(bundle, actuals)
    with st.container(horizontal=True,vertical_alignment='center',gap='small'):
        st.markdown('**Norwegian gas review** · '+ui.review_metadata(bundle),width='stretch',
            help=observed_status+' · '+forecast_status)
        with st.container(horizontal=True,width='content',gap='small',wrap=False):
            refresh=st.button('Refresh actuals', disabled=production_actuals.NATIONAL_SOURCE is None or bool(bundle.get('actuals_replay')),
                help=actuals['message'])
            if st.button('Settings',width='content'):
                st.session_state['settings_open'] = True
    if refresh:
        refreshed, status = ui_session.actuals_context(st.session_state, state, bundle, force=True)
        st.session_state.update(review_bundle=refreshed, actuals_status=status)
        st.rerun()
    if actuals.get('status') in ('disabled', 'error', 'offline', 'replay') or production_actuals.NATIONAL_SOURCE is None:
        st.caption(actuals['message'])


def maintenance(bundle, outlook):
    if bundle.get('maintenance_workflow'):
        bridge=ui.production_outlook(bundle)
        st.markdown('### Maintenance outlook')
        ui.plot(ui.workflow_maintenance_chart(bundle,bridge),
            'Known maintenance and outages with the future unknown outage allowance over remaining forecast dates')
        complete = bundle['maintenance_workflow']['accounting']['complete_known_adjustment']
        if not complete:
            st.caption('Known losses cover quantified restrictions only.' if bundle['maintenance_workflow']['accounting']['selected_nodes']
                       else 'Known production losses are unavailable.')
        st.caption('The chart shows daily losses. The waterfall shows changes in expected full-month production relative to MTD conditions. '
                   'The dashed allowance is a statistical period average.')
        return
    estimate = ui.maintenance_outlook(bundle)
    known=estimate['monthly_reconciliation']['announced_remaining_mean_mcm_d']
    extra=estimate['new_unplanned'].get('central_remaining_mcm_d') if estimate['new_unplanned']['supported'] else None
    st.markdown('### Maintenance outlook',help='Known '+ui.analytical_number(known)+
        ' · additional unplanned '+ui.analytical_number(extra)+' mcm/d. '+
        'Remaining-day unavailable capacity, not gas loss; future unplanned timing is unknown.')
    ui.plot(ui.maintenance_outlook_chart(bundle,estimate),
        'Known unavailable capacity and combined known plus expected future unplanned capacity')


def maintenance_actions(bundle, outlook, notices):
    """Keep actions in the chart card and variable qualifications in its context."""
    from norway import maintenance_loading
    outlook, d, scope = ui.maintenance_controls(bundle)
    estimate = ui.maintenance_outlook(bundle)
    actions=st.container(horizontal=True,horizontal_alignment='right',gap='small')
    if actions.button('Retry maintenance forecast' if maintenance_loading.missing(bundle) else 'Refresh maintenance',
            disabled=bool(bundle.get('actuals_replay'))):
        with st.spinner('Loading maintenance for the actuals cutoff…'):
            updated=maintenance_loading.ensure(ui.context()[0],bundle,
                st.session_state.setdefault('maintenance_load_attempts',set()),retry=True)
            st.session_state['review_bundle']=updated
            st.rerun()
    with notices:
        maintenance_notices(bundle, outlook, d, estimate)
    if actions.button('Adjust assumptions'):
        st.session_state['open_maintenance_adjustments']=True
        st.switch_page(str(ui.ROOT/'norway/maintenance_page.py'))


def maintenance_notices(bundle, outlook, d, estimate):
    if bundle.get('maintenance_workflow'):
        workflow=bundle['maintenance_workflow']
        bridge=ui.production_outlook(bundle)
        source=workflow['source_context']
        if source['maintenance_retrieved_at']:
            st.caption(f"Actuals through {d['data_as_of']}. Gassco notices retrieved {source['maintenance_retrieved_at']}.")
            if source['maintenance_fallback']:
                st.warning('Maintenance retrieval unavailable. Showing the last verified notice capture.')
        else:
            st.warning('No verified notice capture for the selected period.')
        if bridge['future_unknown_forecast'].get('fallback'):
            st.caption('Future unknown outages: same-season historical daily-exposure fallback, scaled to '+str(d['remaining_days'])+
                ' remaining days. Original exposure windows and conversion are retained in evidence.')
        st.caption('Rich-gas groups use assumed alpha=1.00 with 0.90–1.20 sensitivities. '+
            'No additional induced gas-lift loss is estimated. St Fergus/routing effects remain separate risks.')
        stale=workflow['production_refresh_summary'].get('latest_observation_months',[])
        st.caption('Historical capability observations end '+(', '.join(stale) or 'unavailable')+
            '; workbook references are primary where comparable. Oseberg retains its conditional historical exception.')
        if bridge.get('ignored_coupled_legacy_controls'):
            st.warning('Coupled legacy maintenance overrides are retained as evidence but not applied to this calculation.')
        return
    if not estimate['new_unplanned']['supported']:
        st.warning('Future unplanned risk not determined; requirement incomplete.')
        prior=bundle['maintenance'].get('prior_risk_sensitivity')
        if prior:
            st.caption(f"Prior estimate: {prior['as_of']}, {prior['remaining_days']} remaining days; {ui.analytical_number(prior['capacity_mcm_d'])} mcm/d capacity. Sensitivity only.")
            if st.button('Use prior estimate as sensitivity'):
                share=outlook.get('maintenance_loss_share_pct')
                if share is None:share=outlook['maintenance_standard']['provenance']['configuration']['heuristic_effective_loss_share_pct']
                outlook.update(maintenance_mode='override',maintenance_impact_method='Direct production loss',
                    maintenance_direct_loss_mcm_d=prior['capacity_mcm_d']*share/100,
                    maintenance_prior_sensitivity={**prior,'gas_loss_share_pct':share,
                        'applied_future_start':(date.fromisoformat(d['data_as_of'])+timedelta(days=1)).isoformat(),
                        'applied_remaining_days':d['remaining_days']})
                st.rerun()
    elif not ui.production_outlook(bundle)['complete']:
        st.caption('Quantified risk is shown separately. Other required dated inputs remain unavailable.')


def set_rate(outlook, key, diagnostics, daily, capacity_forecast=None):
    inputs = dict(outlook['forecast_inputs'])
    for name in ('remaining_daily_net_production_mcm_d', 'normal_remaining_rate_mcm_d', 'embedded_daily_production_loss_mcm_d', 'remaining_rate_range_mcm_d'):
        inputs.pop(name, None)
    inputs.update(remaining_net_rate_mcm_d=st.session_state[key],
        basis='Analyst remaining net operating-rate scenario; relative to observed MTD production. Changes and event overlap require analyst confirmation.')
    try:
        if capacity_forecast is not None:
            forecast.practical_reconciliation(diagnostics,daily,inputs,capacity_forecast,outlook)
        else:
            forecast.loss_sensitivity(diagnostics, daily, inputs, outlook.get('additional_loss_mcm_d', 0.), outlook.get('scheduled_loss_mcm_d', 0.))
    except (ValueError, TypeError) as exc:
        outlook['input_error'] = 'Operating rate not applied: ' + str(exc)
        return
    outlook['forecast_inputs'] = inputs
    outlook.pop('input_error', None)
    st.session_state.pop('prepared_bundle', None)



def inspect_field(action_key, columns):
    click = st.session_state.get(action_key)
    if click and 0 <= click['row'] < len(columns):
        column = columns[click['row']]
        st.session_state['inspection_column'] = column
        st.session_state['_inspect_field'] = column
        st.switch_page(str(ui.ROOT/'norway/fields_page.py'))


def remember_edits(model, columns, key):
    field_scenarios.editor_changes(model,columns,st.session_state.get(key,{}).get('edited_rows',{}))
    _,bundle,_=ui.context()
    field_scenarios.update(model,bundle,ui.context()[2],field_scenarios.catalogue(bundle['production']['candidates']))
    model.pop('saved_notice',None)
    st.session_state.pop('prepared_bundle',None)


def field_table(options, model, bundle, name, package):
    """Signed edits are additional net changes to this draft's original baseline."""
    if not options: return
    ranks={r['column']:r for r in package['inventory']}
    def suggested_change(option):
        col=option['field_evaluations'][0]['column']; row=ranks.get(col,{})
        allocation=row.get('allocation') or {}
        return allocation.get('change_mcm_d',0.) if allocation.get('role')=='independent forecast correction' else 0.
    options=sorted(options,key=lambda o:-abs(suggested_change(o)))
    columns=[o['field_evaluations'][0]['column'] for o in options]
    from norway import review_methods
    scope=bundle['registration_id']+bundle['reporting_month']+bundle['requested_as_of']+review_methods.scope(bundle)
    # New widget schema; durable field_choices retain earlier signed drafts.
    key='_field_editor_'+name+'_decision3_'+scope+str(model.get('editor_revision',0))+'_'+'_'.join(columns)
    action_key='_candidate_inspect_'+name+scope
    field_scenarios.editor_changes(model,columns,st.session_state.get(key,{}).get('edited_rows',{}))
    field_scenarios.update(model,bundle,ui.context()[2],field_scenarios.catalogue(bundle['production']['candidates']))
    rows=[]
    for option in options:
        e=option['field_evaluations'][0]; col=e['column']; choice=model['field_choices'][col]; row=ranks.get(col,{})
        allocation=row.get('allocation')
        reason=('Manual alternative' if choice.get('edited') else
            'Optional balancing allocation' if choice.get('include') and choice.get('optional_allocation') else
            'Independent correction' if allocation and allocation.get('role')=='independent forecast correction' else
            'Field alternative')
        explanation=('Selected using Fill remainder' if reason=='Optional balancing allocation' else
            allocation.get('allocation_reason') if reason=='Independent correction' else
            row.get('directional_suggestion_reason') or 'See field evidence')
        delta=suggested_change(option)
        rows.append({'Field':e['field'].title(),'Workbook':e['existing_forecast_mcm_d'],
            'Suggested':e['existing_forecast_mcm_d']+delta if delta else None,
            'Lower':row.get('adjustment_ranges',{}).get('down',{}).get('scenario_endpoint_mcm_d'),
            'Upper':row.get('adjustment_ranges',{}).get('up',{}).get('scenario_endpoint_mcm_d'),
            'Change':choice['forecast']-choice['workbook_mcm_d'] if ui.numeric(choice['forecast']) else choice['forecast'],
            'Basis':reason+': '+explanation,'Inspect':'Inspect','Apply':choice['include']})
    config={'Field':st.column_config.TextColumn(width=135),
        'Inspect':st.column_config.ButtonColumn('Inspect',width=75,type='tertiary',key=action_key,
                help='Open field evidence',on_click=inspect_field,args=(action_key,columns)),
        'Workbook':st.column_config.NumberColumn(format='%.3g',width=95),
        'Suggested':st.column_config.NumberColumn('Recommended',format='%.3g',width=110,help='Full-month field forecast supported by independent field evidence.'),
        'Lower':st.column_config.NumberColumn(format='%.3g'),
        'Upper':st.column_config.NumberColumn(format='%.3g'),
        'Change':st.column_config.NumberColumn(format='%+.3f',width=110,
            help='Your signed full-month net field change (mcm/d). Tick Apply to include it. Manual edits may be smaller than the 0.05 automated recommendation minimum.'),
        'Basis':st.column_config.TextColumn(width='large'),
        'Apply':st.column_config.CheckboxColumn(width=65)}
    st.data_editor(pd.DataFrame(rows,index=columns),key=key,hide_index=True,column_config=config,width='stretch',
        disabled=['Field','Workbook','Suggested','Lower','Upper','Basis'],num_rows='fixed',on_change=remember_edits,args=(model,columns,key),
        alt='Field, workbook, suggested forecast, signed change, basis, inspect and apply; largest material changes first')



def selected_adjustments(simulation, bridge):
    """Summarise the validated whole scenario, including edits hidden by search."""
    st.markdown('**Selected field adjustments**')
    st.markdown('Selected total **'+ui.analytical_number(simulation['gassco_change_mcm_d'],True)+' mcm/d**')
    remaining=bridge['unexplained_residual_mcm_d']
    st.markdown(ui.RESIDUAL_LABEL+' **'+(ui.analytical_number(remaining,True)+' mcm/d' if ui.numeric(remaining) else 'Unavailable')+'**',
        help='Maintenance-implied outlook minus the workbook forecast with selected field changes. The gap can remain open.')
    fields=sorted(simulation.get('field_assumptions',[]),key=lambda row:-abs(row['change_mcm_d']))
    if fields:
        st.markdown('\n'.join('- '+row['field'].title()+': **'+ui.analytical_number(row['change_mcm_d'],True)+' mcm/d**'
            for row in fields[:5]))
        if len(fields)>5:st.caption('Other selected fields are shown in the table.')
    else:
        st.caption('No fields selected. Choose recommendations or edit the table below.')


def main():
    state, bundle, books = ui.context()
    from norway import review_methods
    p, d = bundle['production'], bundle['production']['diagnostics']
    model, outlook = ui.draft(bundle), ui.forecast_draft(bundle)
    reconciliation=ui.production_outlook(bundle)
    expectation=reconciliation['scenario_outlook']
    headline=st.container()
    quality = observation_quality.summary(bundle)
    if quality['counts']['Provisional']:
        st.caption('Provisional production observations remain included in actual MTD; see Assumptions & sources.')
    # Fill earlier containers after committed table edits, so charts and the
    # waterfall display this rerun's validated whole scenario immediately.
    charts, workbench = st.container(),st.container(key='forecast_workbench')
    try:
        expectation = ui.production_outlook(bundle)['scenario_outlook']
        discovered = field_scenarios.screen(bundle,books,expectation)
    except (ValueError,TypeError) as exc:
        st.error(str(exc))
        return
    options = field_scenarios.catalogue(discovered)
    package=field_scenarios.recommended_package(bundle,books,expectation)
    bundle['production']['recommended_package']=package
    field_scenarios.prepare(model,options,package)
    with workbench:
        st.markdown('### Forecast review')
        requirement=st.container()
        bridge_column,selection_column=st.columns([3,2],gap='medium')
        with bridge_column:
            waterfall=st.container(key='forecast_bridge_panel')
        with selection_column,st.container(key='selected_adjustments_panel'):
            selected_totals=st.container(key='selected_adjustment_totals')
            actions=st.container(horizontal=True,gap='small')
            actions.button('Use recommended changes',disabled=not bool(package['independent_forecasts']),
                help='Apply independent field recommendations. Existing manual choices and exclusions are kept.',
                on_click=field_scenarios.use_recommended,args=(model,bundle,books,options,package))
            actions.button('Fill remainder',disabled=package['target_mcm_d'] is None or package.get('optional_balancing_withheld',False),
                help='Try optional allocations to narrow the gap to the maintenance-implied outlook. Keeps selected fields and exclusions.',
                on_click=field_scenarios.use_recommended,args=(model,bundle,books,options,package,True))
            actions.button('Reset',on_click=field_scenarios.reset,args=(model,bundle,options,package))
            assumptions=st.expander('Assumptions & sources')
        editor=st.container(key='forecast_field_editor')
        results=st.container()
    with editor:
        if model.get('restore_notice'):st.caption(model['restore_notice'])
        filters=st.columns([3,2])
        decision_scope=bundle['registration_id']+bundle['reporting_month']+bundle['requested_as_of']+review_methods.scope(bundle)
        for name,default in (('field_search',''),('field_show_all',False)):
            key='_decision_'+name+decision_scope
            if key not in st.session_state:st.session_state[key]=model.get(name,default)
        search=filters[0].text_input('Search fields',key='_decision_field_search'+decision_scope,on_change=ui.remember,
            args=(model,'field_search','_decision_field_search'+decision_scope),placeholder='Find a field to inspect or adjust')
        show_all=filters[1].checkbox('Show all eligible fields',key='_decision_field_show_all'+decision_scope,on_change=ui.remember,
            args=(model,'field_show_all','_decision_field_show_all'+decision_scope))
        eligible=[o for o in options.values() if field_scenarios.executable(o)]
        visible=eligible
        if search.strip():visible=[o for o in visible if search.casefold().strip() in o['field_evaluations'][0]['field'].casefold()]
        field_table(visible,model,bundle,'decisions',package)
        if not visible:st.caption('No matching fields. Clear the search or show all eligible fields.')
        if not package['independent_forecasts']:
            st.caption('No independent field recommendations for this review.')
    field_scenarios.update(model,bundle,books,options)
    independent={r['column']:r['decision'].get('suggested_forecast_mcm_d') for r in p['field_reviews']}
    discretionary=[f['field'].title() for f in p['field_registry'] if f['column'] in model.get('active_fields',{})
        and (not ui.numeric(independent.get(f['column'])) or abs(model['active_fields'][f['column']]-independent[f['column']])>1e-8)]
    if discretionary:
        with editor:
            st.caption('Your selection includes discretionary assumptions: '+', '.join(discretionary)+'. A simulated total does not validate these field forecasts.')
    model['recommended_package_reference']={k:package[k] for k in ('target_mcm_d','independent_total_mcm_d','independent_forecasts')}
    simulation = model['simulation']
    model['forecast_overlays'] = ui.forecast_overlays(d['forecast_mcm_d'],expectation,package,simulation)
    bridge = ui.production_outlook(bundle)
    bundle['production']['conditional_forecast']=bridge['scenario_outlook']
    bundle['forecast_discrepancy_bridge']={k:v for k,v in bridge.items()
        if k not in ('baseline_outlook','scenario_outlook','central_outlook')}
    with headline,st.container(horizontal=True,gap='medium'):
        for label,value,help_text in (
                ('Workbook forecast',d['forecast_mcm_d'],'Original workbook full-month average.'),
                ('Actual MTD',d['actual_mtd_mcm_d'],observed_source(bundle)),
                (ui.MAINTENANCE_OUTLOOK_LABEL,bridge['scenario_outlook']['expected_month_end_mcm_d'],
                 'Actual MTD plus the full-month effects of known maintenance and future unknown outages.'),
                (ui.FIELD_SCENARIO_LABEL,simulation['gassco_mcm_d'],
                 'Original workbook forecast plus selected full-month field changes.')):
            st.metric(label,f'{value:.2f} mcm/d' if ui.numeric(value) else 'Unavailable',width='stretch',help=help_text)
    with charts:
        left,right = st.columns([3,2],gap='medium')
        with left,st.container(border=True,height='stretch',key='production_outlook_panel'):
            st.markdown('### Production outlook',help='The three monthly references are full-month averages. The required rate covers the remaining days.')
            ui.plot(ui.production_chart(p['daily_comparison'],bridge['scenario_outlook'],d['forecast_mcm_d'],
                simulation=simulation,show_maintenance_outlook=True),
                'Daily production, MTD average, workbook forecast, maintenance-implied outlook and selected field scenario')
        with right,st.container(border=True,height='stretch',key='maintenance_outlook_panel'):
            maintenance(bundle,outlook)
            maintenance_actions(bundle,outlook,assumptions)
    with requirement:
        if not bridge['complete']:
            st.warning('Monthly adjustment unavailable. See the maintenance details for the missing inputs.')
        for notice in bundle.get('maintenance_workflow', {}).get('notices', []):
            if notice.get('conditional_mapping'):
                st.caption(notice['conditional_mapping'])
    with waterfall:
        ui.plot(ui.decision_bridge_chart(bridge,compact=True),'Current MTD, maintenance effects, selected changes and the gap to the workbook scenario')
    with selected_totals:
        selected_adjustments(simulation,bridge)
    with assumptions:
        if bridge.get('excluded_known_risks'):
            assets=list(dict.fromkeys(r['asset'] for r in bridge['excluded_known_risks'] if r.get('asset')))
        if outlook.get('known_maintenance_change'):st.caption('Conditional analyst scenario; adoption in Excel requires analyst approval.')
        with st.container():
            st.caption('Full-month effects; selected workbook changes are subtracted. Unquantified maintenance risks excluded.')
            st.caption(ui.production_period_note(bundle))
            st.caption(ui.maintenance_label(bundle))
            if bridge.get('excluded_known_risks'):
                st.caption('Excluded risks: '+(', '.join(assets) or 'incremental known maintenance')+
                    '. A zero quantified planned contribution does not establish zero production impact.')
            ui.maintenance_case_metrics(bridge)
            st.caption(observed_source(bundle))
            st.caption('Gassco-scope Tracking actuals; retrieval time is not publication time. '+quality.get('status',''))
            # Display terminology is independent of the preserved backend labels.
            ui.table([{**step,'label':label} for step,label in zip(bridge['waterfall_steps'],ui.WATERFALL_DISPLAY_LABELS)],
                significant_figures=True)
            st.json({'method':bridge['review_method'],'sources':bundle['sources'],
                'actuals_request':bundle.get('actuals_snapshot',{}).get('request'),
                'maintenance_source':bundle.get('maintenance_workflow',{}).get('source_context'),
                'risk':{k:v for k,v in ui.maintenance_outlook(bundle)['new_unplanned'].items() if k not in ('samples','backtest')},
                'unresolved':bridge.get('unresolved_components',[])},expanded=False)
            st.json({'excluded_known_maintenance_risks':bridge.get('excluded_known_risks',[])},expanded=False)
            mtd=p.get('mtd_reconciliation',{})
            audit=mtd.get('tracking_actuals',{})
            if audit:
                st.caption(audit['notice'])
                ui.table(audit['alignment']['rows'],significant_figures=True)
            window=mtd.get('source_window_reconciliation')
            if window:
                st.caption(f"HP actual MTD covers {len(window['workbook_dates'])} source dates; live MTD covers {len(window['actual_dates'])}. "
                    f"Same-date source gap {ui.analytical_number(window['same_date_source_difference_mcm_d'],True)} mcm/d; "
                    f"additional-date effect {ui.analytical_number(window['additional_dates_effect_mcm_d'],True)} mcm/d. "
                    'Dates beyond the selected complete-observation cutoff are excluded from live MTD.')
            st.json({'workbook_actuals_HP':{k:mtd.get(k) for k in
                ('workbook_cached_mcm_d','workbook_formula','workbook_implied_days','same_route_scope')},
                'actuals_cutoff':d['data_as_of'],'window_reconciliation':mtd.get('source_window_reconciliation')},expanded=False)
    with results:
        if model.get('field_error'):
            st.error(model['field_error']+'. Last valid whole scenario remains active.')
        if st.button('Save draft',disabled=bool(model.get('field_error'))):
            saved = ui_session.save_scenario(state,bundle,{**simulation,
                'forecast_assumptions':outlook['forecast_inputs'],
                'maintenance_scenario':ui.maintenance_snapshot(bundle),
                'field_workspace':field_scenarios.workspace_export(model),
                'scenario_context':review_methods.scope(bundle)},simulation['label'])
            model['saved_notice'] = f'Draft {saved[:8]} saved in Reviews. Excel is unchanged; no forecast approval or publication.'
        st.caption('Simulated values, mcm/d. Reset clears field adjustments; maintenance assumptions remain on Maintenance.')
        if model.get('saved_notice'):
            st.success(model['saved_notice'])


if __name__ == '__main__':
    main()
