"""Compact destination allocation sandbox using the unchanged exact rebalancer."""
import streamlit as st
import plotly.graph_objects as go

from norway import flows, ui, ui_session


def reset(model, baseline):
    model['flows'] = dict(baseline['controls'])
    model['provisional'] = False
    model['supply'] = baseline['total_supply']
    for name, value in model['flows'].items():
        st.session_state['_flow_' + name] = float(value)
    st.session_state['_provisional_supply'] = False
    st.session_state['_supply'] = float(baseline['total_supply'])


def test_production(model):
    model['provisional'] = True
    model['supply'] = model['simulation']['gassco_mcm_d']
    st.session_state['_provisional_supply'] = True
    st.session_state['_supply'] = float(model['supply'])
    st.session_state.pop('prepared_bundle', None)


def main():
    st.header('Flows')
    state, bundle, books = ui.context()
    baseline = bundle['flows']['baseline']
    model = ui.draft(bundle)
    publication = bundle['source_freshness']['published_production']
    verification = [e for e in bundle.get('previous_decisions', []) if e['status'] == 'verified'
        and e.get('evidence', {}).get('registration_id') == bundle['registration_id']
        and e.get('evidence', {}).get('source_sha256') == bundle['sources']['production']['sha256']]
    st.caption(f"Registered flows production input {baseline['total_supply']:.2f} mcm/d · " +
        ('Published value matched at the saved query cutoff' if publication.get('matches_flows_input') else 'Published production not independently confirmed') +
        (' · Manual workbook verification recorded' if verification else ' · Approval after manual workbook update not verified'))
    st.caption('Scenario adjustments · mcm/d · total supply is never increased automatically')
    columns = st.columns(4)
    for column, name, route in zip(columns, flows.CONTROLS, flows.OUTPUTS):
        with column:
            ui.number(ui.DESTINATIONS[route], model['flows'], name, '_flow_' + name)
    with st.expander('Hypothetical supply'):
        if model.get('simulation', {}).get('gassco_change_mcm_d'):
            st.button('Test production simulation', on_click=test_production, args=(model,))
        if '_provisional_supply' not in st.session_state:
            st.session_state['_provisional_supply'] = model['provisional']
        provisional = st.checkbox('Use provisional production total', key='_provisional_supply',
            on_change=ui.remember, args=(model, 'provisional', '_provisional_supply'))
        if provisional:
            ui.number('Provisional production (mcm/d)', model, 'supply', '_supply', min_value=0.)
            st.caption('Hypothetical production only. Approved production requires a manually updated workbook snapshot and recorded verification; publication is a separate step outside this tool.')
    try:
        scenario = flows.simulate(books['flows'], bundle['validation']['flows_row'], model['flows'],
                                 model['supply'] if model['provisional'] else None)
    except (ValueError, TypeError) as exc:
        st.error(str(exc))
        return
    st.markdown(f"Available supply **{scenario['total_supply']:.2f}** · balancing residual **{scenario['residual']:+.3f} mcm/d**" +
                (' · provisional supply' if model['provisional'] else ''))
    routes = list(scenario['outputs'])
    destinations = [ui.DESTINATIONS[k] for k in routes]
    fig = go.Figure()
    for label,values,color in [('Registered allocation',baseline['outputs'],ui.BLUE),('Simulated allocation',scenario['outputs'],ui.RED)]:
        fig.add_trace(go.Bar(y=destinations,x=[values[k] for k in routes],name=label,orientation='h',
            marker_color=color,hovertemplate='%{y}: %{x:.2f} mcm/d<extra>%{fullData.name}</extra>'))
    fig.add_trace(go.Scatter(y=destinations,x=[bundle['flows']['observed_mtd_mcm_d'][k] for k in routes],
        mode='markers',marker=dict(color=ui.NAVY,size=10,symbol='diamond'),name='Actual MTD',
        hovertemplate='%{y}: %{x:.2f} mcm/d<extra>Actual MTD</extra>'))
    ui.outlook_chart_style(fig,unit=None)
    fig.update_layout(barmode='group',bargap=.3,hovermode='closest',margin=dict(l=140),legend=dict(y=-.25))
    fig.update_xaxes(type='linear',tickformat='.0f',title='mcm/d',rangemode='tozero')
    fig.update_yaxes(type='category',autorange='reversed')
    ui.plot(fig,'Registered and simulated destination allocations compared with actual month-to-date flows')
    ui.table([{'Destination': ui.DESTINATIONS[key], 'Baseline': baseline['outputs'][key],
        'MTD actual': bundle['flows']['observed_mtd_mcm_d'][key], 'Scenario': value,
        'Gap to actual': bundle['flows']['observed_mtd_mcm_d'][key] - value,
        'Capacity headroom': scenario['capacities'][key] - value} for key, value in scenario['outputs'].items()])
    for warning in scenario['warnings']:
        for code, name in ui.DESTINATIONS.items():
            warning = warning.replace(code, name)
        if 'no effect' in warning:
            st.caption(warning)
        else:
            st.markdown(':red[' + warning + ']')
    st.caption('Mathematical scenarios only. Published input, current route conditions and commercial evidence must be checked before action.')
    a, b, _ = st.columns([1, 1, 5])
    a.button('Reset scenario', on_click=reset, args=(model, baseline))
    if b.button('Save draft'):
        scenario['kind'] = 'flows'
        identifier = ui_session.save_scenario(state, bundle, scenario, 'Flows allocation')
        st.success(f'Draft {identifier[:8]} saved in Reviews for {bundle["reporting_month"]}: supply {scenario["total_supply"]:.2f} mcm/d. Not applied to Excel or published.')
    saved = ui_session.comparable_flows(state, bundle)
    if saved:
        with st.expander('Compare saved scenarios'):
            selected = st.multiselect('Saved flows', [s['proposal_id'] for s in saved],
                format_func=lambda identifier: next(s.get('label', 'Flows allocation') + ' · ' + identifier[:8] for s in saved if s['proposal_id'] == identifier))
            ui.table([{'Scenario': s.get('label', 'Flows allocation') + ' · ' + s['proposal_id'][:8],
                       **{ui.DESTINATIONS[k]: v for k, v in s['outputs'].items()}, 'Residual': s['residual']}
                      for s in saved if s['proposal_id'] in selected])
    with st.expander('Rebalancer mechanics and commercial evidence'):
        st.caption('The exact workbook rebalancer is used. All stages and source constraints remain in the analysis export.')
        ui.table([{'Destination': ui.DESTINATIONS[key], 'Route limit': scenario['capacities'][key],
            'Scenario allocation': scenario['outputs'][key]} for key in scenario['outputs']])
        st.write('Commercial review: ' + '; '.join(bundle['commercial_constraints']))


if __name__ == '__main__':
    main()
