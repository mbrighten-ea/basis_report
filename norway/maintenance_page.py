"""Known schedule and forecast additional maintenance, with explicit units."""
import streamlit as st
from norway import forecast, production_page, ui, ui_session


def reset(bundle):
    ui.reset_maintenance_standard(bundle)


def chart(bundle, estimate):
    return ui.maintenance_outlook_chart(bundle,estimate)


def capacity_text(values):
    if not values: return 'Not determined'
    return f'{values[0]:.2f}' if abs(values[1]-values[0])<1e-6 else f'{values[0]:.2f}–{values[1]:.2f}'


def main():
    st.header('Maintenance')
    state,bundle,_=ui.context()
    outlook,d,scope=ui.maintenance_controls(bundle)
    outlook.setdefault('maintenance_method','Rolling validation choice')
    outlook.setdefault('maintenance_scope','Rolling validation choice')
    estimate=ui.maintenance_outlook(bundle)
    risk,net=estimate['new_unplanned'],estimate['net_revisions']
    accounting=estimate['monthly_reconciliation']
    bridge=ui.production_outlook(bundle)
    expectation=bridge['scenario_outlook']
    sites=bundle['maintenance'].get('site_impact',{}).get('sites',[])
    from norway import maintenance_loading
    if st.button('Retry maintenance forecast' if maintenance_loading.missing(bundle) else 'Refresh maintenance',
            disabled=bool(bundle.get('actuals_replay'))):
        updated=maintenance_loading.ensure(state,bundle,st.session_state.setdefault('maintenance_load_attempts',set()),retry=True)
        st.session_state['review_bundle']=updated
        st.rerun()
    workflow = bundle.get('maintenance_workflow')
    if workflow:
        production_page.maintenance(bundle, outlook)
        production_page.maintenance_notices(bundle, outlook, d, estimate)
        with st.expander('Known restrictions and production impact'):
            ui.table([{'Notice': notice['event_id'], 'Asset': notice['asset'],
                       'Type': notice['source_metadata'].get('type_of_unavailability') or 'Unclassified',
                       'Start (UTC)': notice['start_utc'], 'End (UTC)': notice['end_exclusive_utc'],
                       'Capacity status': notice['capacity_status'], 'Assessment': notice['method'],
                       'Allocated month loss (mcm/d)': notice['attributed_monthly_loss_mcm_d']}
                      for notice in workflow['notices']], significant_figures=True)
            st.caption('Overlap allocations share the merged production loss between binding notices for accounting.')
            for basis in dict.fromkeys(n['estimated_feed_basis'] for n in workflow['notices'] if n.get('estimated_feed_basis')):
                st.caption(basis)
            for notice in workflow['notices']:
                if notice.get('conditional_mapping'):
                    st.caption(notice['conditional_mapping'] + ' ' + notice['physical_reason'])
                    st.caption(f"Workbook feed reference {notice['normal_throughput_mcm_d']:.6f} mcm/d "
                               f"({', '.join(notice['assumed_fields'])}).")
            for blocker in workflow['accounting']['unresolved']:
                st.warning(blocker['reason'])
            st.json(workflow['source_context'], expanded=False)
    else:
        ui.plot(chart(bundle,estimate),'Known unavailable capacity and combined future capacity outlook')
        ui.maintenance_decision_metrics(bundle,estimate,bridge)
    st.caption(ui.maintenance_label(bundle))
    with st.expander('Adjust assumptions',expanded=st.session_state.get('open_maintenance_adjustments',False)):
        ui.known_maintenance_control(bundle,disclosure=False)
        st.caption('Edits are analyst-defined overrides. Reset restores the automatically selected standard method.')
        ui.maintenance_loss_control(bundle,detailed=True)
        a,b=st.columns(2)
        for panel,label,name,key,choices in (
            (a,'Forecast method','maintenance_method','_maintenance_method_', ['Rolling validation choice','Mean','Median']),
            (b,'Historical comparison','maintenance_scope','_maintenance_scope_', ['Rolling validation choice','Same month','Same season'])):
            widget=key+scope
            if widget not in st.session_state: st.session_state[widget]=outlook[name]
            panel.selectbox(label,choices,key=widget,on_change=ui.remember,args=(outlook,name,widget))
        if any(outlook.get(k) for k in ('additional_loss_mcm_d','scheduled_loss_mcm_d','maintenance_total_loss_override_mcm_d')):
            st.warning('Legacy combined/operating overrides are incompatible with the six-step review. Reset to automatic, then select a dated known case or future unplanned loss.')
            st.button('Reset legacy overrides',on_click=reset,args=(bundle,))
        standard=outlook['maintenance_standard']['provenance']
        st.caption('Automatic selection: '+standard['reason'])
    a,b,c = st.columns([1,1,3])
    if a.button('Save maintenance draft'):
        snapshot = ui.maintenance_snapshot(bundle)
        proposal = {'kind':'maintenance','label':'Maintenance / '+risk['method']+' / '+risk['sample_scope'],
            'maintenance_scenario':snapshot,'changes':[], 'gassco_change_mcm_d':0.,
            'forecast_assumptions':outlook['forecast_inputs'],
            'expected_month_end_mcm_d':expectation['expected_month_end_mcm_d'],
            'unexplained_residual_mcm_d':bridge['unexplained_residual_mcm_d'],
            'evidence_notes':'Classified event-capacity evidence and net revisions are separate from analyst-defined production loss.'}
        saved = ui_session.save_scenario(state,bundle,proposal,proposal['label'])
        st.success(f'Draft {saved[:8]} saved in Reviews with source version, assumptions and effects. No Excel update or publication.')
    c.page_link(str(ui.ROOT / 'norway/production_page.py'),label='Return to Production reconciliation')
    with st.expander('Historical evidence & assumptions'):
        if workflow:
            ui.plot(chart(bundle,estimate),'Historical capacity analysis and remaining capacity outlook in mcm/d')
        ui.plot(ui.maintenance_history_chart(bundle,estimate),'Historical new-event capacity envelopes and selected scenario, not gas production')
        st.caption(ui.production_period_note(bundle))
        ui.table([{'Component':label,'Capacity exposure (mcm)':value,'Period':period} for label,value,period in (
            ('Realised maintenance',accounting['realised_exposure_mcm'],'Elapsed days'),
            ('Announced future maintenance',accounting['announced_future_exposure_mcm'],'Remaining days'),
            ('Expected further net change',accounting['further_net_exposure_mcm'],'Remaining days; signed'),
            ('Expected remaining capacity exposure',accounting['expected_final_month_exposure_mcm']-accounting['realised_exposure_mcm']
                if accounting['expected_final_month_exposure_mcm'] is not None else None,'Remaining days; announced + signed net change'),
            ('Expected final total',accounting['expected_final_month_exposure_mcm'],'Full reporting month'))])
        st.caption('Capacity exposure = sum of daily unavailable-capacity rates × calendar days. This is restricted capacity exposure, not lost gas.')
        st.caption(accounting['selection_reason']+f"; fitted samples: {accounting['selected_sample_count']}.")
        st.caption('Total is derived from the known baseline plus direct signed revisions.' if accounting['total_is_derived_from_direct_changes'] else 'Total uses the conditional historical analogue comparator.')
        st.caption('Positive new-unplanned event risk is separate and is not added again to the signed net change.')
        ui.table(accounting['validation']['scores'])
        ui.table([{k:r.get(k) for k in ('field','effective_deduction_mcm_d','matched_daily_mean_mcm_d','embedding','quantified','reason','source_cell')}
            for r in bridge.get('workbook_calendar',{}).get('mapping',[])+bridge.get('workbook_calendar',{}).get('indirect_mapping',[])])
        st.json(bridge.get('workbook_calendar',{}).get('excluded_profiles',[]),expanded=False)
        deliveries=bundle['maintenance'].get('individual_delivery_study',{})
        st.caption('Individual workbook delivery history: '+deliveries.get('limitation','Not captured; use the explicit external-data refresh to audit individual delivery sources.'))
        ui.table(deliveries.get('series_coverage',[]))
        study=bundle['maintenance'].get('delivery_event_study',{})
        for case in study.get('cases',[]):
            st.caption(case['month']+' delivery-response study: '+case['physical_headroom_comparison'])
            ui.table([{'Event':r['event_id'],'Asset':r['asset'],'Route':c['sid'].rsplit('\\',1)[-1],
                'Before mcm/d':c['pre_median_mcm_d'],'During mcm/d':c['during_median_mcm_d'],
                'After mcm/d':c['post_median_mcm_d'],'Coincident events':len(r['coincident_events'])}
                for r in case['event_responses'] for c in r['delivery_comparisons']])
        st.caption('Flow changes are descriptive delivery responses, not causal production losses. No coefficient replaces the provisional fallback without compatible site routing and validation.')
        for warning in bundle['maintenance'].get('site_impact',{}).get('warnings',[]):
            st.caption(warning['reason'])
        ui.table([{'Asset':s['asset'],'Technical capacity':capacity_text(s['technical_capacity_range_mcm_d']),
            'Events':', '.join(s['event_ids']),'Reason':'; '.join(s['reasons'])} for s in sites])
        if net['supported']:
            st.write(f"Net capacity revisions: {net['central_remaining_mcm_d']:+.2f} mcm/d remaining "
                f"({net['central_full_month_mcm_d']:+.2f} monthly equivalent). Includes planned revisions and cancellations; never added to the new-event envelope.")
        if risk['supported']:
            low,high = risk['observed_range_remaining_mcm_d']
            st.write(f"Observed unplanned envelopes: {low:.2f} to {high:.2f} mcm/d remaining. "
                f"New events in {risk['event_frequency']:.0%} of fitted months; mean {risk['mean_new_event_families']:.1f} event families and {risk['mean_remaining_exposed_calendar_days']:.1f} exposed calendar days.")
            st.caption(f"Cross-asset aggregation sensitivity: {risk['aggregation_sensitivity_upper_remaining_mcm_d']:.2f} mcm/d. Not added to the envelope or net revisions.")
        events = (bundle['maintenance'].get('events',{}).get('data') or {}).get('events',[])
        ui.table([{'Asset':e['asset'],'Type':e['classification'],'From':e['start'],'Through':e['end_inclusive'],
            'Capacity mcm/d':max(e['daily_unavailable_mcm_d'].values(),default=0),
            'Relevance':'Already elapsed / in MTD' if e['end_inclusive'] <= d['data_as_of'] else 'Continuing restriction' if e['start'] <= d['data_as_of'] else 'Upcoming schedule'} for e in events])
        ui.table([{'Month':s['month'],'Review date':s['review_date'],'Net revision mcm/d':s['remaining_days_rate_revision_mcm_d'],
            'New unplanned envelope mcm/d':s.get('new_unplanned_remaining_mcm_d'),
            'New event families':s['classification'].get('new_event_count'),
            'Classified archive':s['classification']['supported']} for s in bundle['maintenance'].get('forecast_history',{}).get('samples',[])])
        for label,model in [('New unplanned envelope',risk),('Net revisions',net)]:
            st.write(label+' — rolling validation')
            ui.table([{'Sample':s['scope'],'Method':s['method'],'Holdouts':s['holdout_count'],'MAE mcm/d':s['mae_mcm_d'],
                'RMSE mcm/d':s['rmse_mcm_d'],
                'Bias mcm/d':s['bias_mcm_d'],'Range coverage':s['empirical_10_90_range_coverage']} for s in model['backtest']['scores']])
        st.caption(risk['backtest']['method']+' '+risk['backtest']['limitation'])
        st.caption('Estimator selection: RMSE for expected unplanned exposure; MAE for signed net revisions. No residual is used in model selection.')
        st.caption(risk['aggregation_definition'])
        st.caption(bundle['maintenance'].get('production_impact_assessment',{}).get('conclusion','Production-loss conversion requires binding utilisation, rerouting and event attribution.'))


if __name__ == '__main__':
    main()
