"""Maintenance outlook, known restrictions and optional analyst overrides."""
import streamlit as st
from norway import maintenance_loading, production_page, ui, ui_session


def reset(bundle):
    ui.reset_maintenance_standard(bundle)


def chart(bundle, estimate):
    return ui.maintenance_outlook_chart(bundle, estimate)


def assumption_controls(bundle, outlook, scope):
    ui.known_maintenance_control(bundle, disclosure=False)
    ui.maintenance_loss_control(bundle, detailed=True)
    left, right = st.columns(2)
    for panel, label, name, prefix, choices in (
            (left, 'Forecast method', 'maintenance_method', '_maintenance_method_', ['Rolling validation choice', 'Mean', 'Median']),
            (right, 'Historical comparison', 'maintenance_scope', '_maintenance_scope_', ['Rolling validation choice', 'Same month', 'Same season'])):
        widget = prefix + scope
        if widget not in st.session_state:
            st.session_state[widget] = outlook[name]
        panel.selectbox(label, choices, key=widget, on_change=ui.remember, args=(outlook, name, widget))
    if any(outlook.get(key) for key in ('additional_loss_mcm_d', 'scheduled_loss_mcm_d', 'maintenance_total_loss_override_mcm_d')):
        st.warning('Legacy combined overrides cannot be applied. Reset to automatic before selecting dated known losses or future unplanned loss.')
        st.button('Reset legacy overrides', on_click=reset, args=(bundle,))
    st.caption('Automatic selection: ' + outlook['maintenance_standard']['provenance']['reason'])


def main():
    state, bundle, _ = ui.context()
    with st.container(horizontal=True, vertical_alignment='center'):
        st.header('Maintenance', width='stretch')
        if st.button('Retry maintenance forecast' if maintenance_loading.missing(bundle) else 'Refresh maintenance',
                disabled=bool(bundle.get('actuals_replay'))):
            updated = maintenance_loading.ensure(state, bundle,
                st.session_state.setdefault('maintenance_load_attempts', set()), retry=True)
            st.session_state['review_bundle'] = updated
            st.rerun()
    outlook, diagnostics, scope = ui.maintenance_controls(bundle)
    outlook.setdefault('maintenance_method', 'Rolling validation choice')
    outlook.setdefault('maintenance_scope', 'Rolling validation choice')
    estimate = ui.maintenance_outlook(bundle)
    bridge = ui.production_outlook(bundle)
    workflow = bundle.get('maintenance_workflow')
    if workflow:
        production_page.maintenance(bundle, outlook)
        unresolved = list(dict.fromkeys(row['reason'] for row in workflow['accounting']['unresolved']))
        if unresolved and workflow['source_context'].get('maintenance_retrieved_at'):
            st.warning('Production impact incomplete: ' + '; '.join(unresolved))
        ui.table([{'Notice': production_page.notice_label(notice), 'Asset': notice['asset'],
            'Type': notice['source_metadata'].get('type_of_unavailability') or 'Unclassified',
            'From (UTC)': notice['start_utc'], 'Through (UTC, exclusive)': notice['end_exclusive_utc'],
            'Month loss (mcm/d)': notice['attributed_monthly_loss_mcm_d'], 'Assessment': notice['method']}
            for notice in workflow['notices']], significant_figures=True)
        st.caption('Restriction allocations share the merged full-month loss; overlaps are not added twice.')
        production_page.conditional_notice_captions(workflow['notices'], detail=True)
    else:
        ui.plot(chart(bundle, estimate), 'Known unavailable capacity and future capacity outlook, not production loss')
        ui.maintenance_decision_metrics(bundle, estimate, bridge)
    production_page.maintenance_notices(bundle, outlook, diagnostics, estimate)
    adjustments = st.expander('Adjust assumptions',
        expanded=st.session_state.get('open_maintenance_adjustments', False), on_change='rerun', key='maintenance_assumptions')
    if adjustments.open:
        with adjustments:
            assumption_controls(bundle, outlook, scope)
    with st.container(horizontal=True, vertical_alignment='center', gap='small'):
        if st.button('Save maintenance draft'):
            risk = estimate['new_unplanned']
            proposal = {'kind': 'maintenance', 'label': 'Maintenance / ' + risk['method'] + ' / ' + risk['sample_scope'],
                'maintenance_scenario': ui.maintenance_snapshot(bundle), 'changes': [], 'gassco_change_mcm_d': 0.,
                'forecast_assumptions': outlook['forecast_inputs'],
                'expected_month_end_mcm_d': bridge['scenario_outlook']['expected_month_end_mcm_d'],
                'unexplained_residual_mcm_d': bridge['unexplained_residual_mcm_d'],
                'evidence_notes': 'Classified event capacity and signed revisions are separate from assumed production loss.'}
            ui_session.save_scenario(state, bundle, proposal, proposal['label'])
            st.success('Draft saved in Reviews. Excel is unchanged.')
        st.page_link(str(ui.ROOT / 'norway/production_page.py'), label='Return to Production')
    evidence = st.expander('Historical evidence', on_change='rerun', key='maintenance_history')
    if evidence.open:
        with evidence:
            ui.plot(ui.maintenance_history_chart(bundle, estimate),
                'Historical unplanned capacity envelopes and selected scenario, not gas production')
            st.caption(estimate['new_unplanned']['backtest']['limitation'])
            ui.table([{'Component': label, 'Sample': score['scope'], 'Method': score['method'],
                'MAE (mcm/d)': score['mae_mcm_d'], 'RMSE (mcm/d)': score['rmse_mcm_d']}
                for label, model in [('New unplanned envelope', estimate['new_unplanned']), ('Net revisions', estimate['net_revisions'])]
                for score in model['backtest']['scores']], significant_figures=True)


if __name__ == '__main__':
    main()
