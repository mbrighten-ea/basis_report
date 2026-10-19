"""One local review dashboard. All workbook controls are hypothetical."""
from datetime import date
import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from norway import flows, history, production, review
from norway.workbooks import DEFAULT_STATE, ROOT, ingest, opened, state_path


def chart(rows, forecast):
    frame = pd.DataFrame(rows)
    frame['MTD mean'] = frame['actual_mcm_d'].expanding().mean()
    fig = go.Figure()
    for name, values, color in [('Daily actual', frame.actual_mcm_d, '#8392a5'), ('MTD mean', frame['MTD mean'], '#1b3348')]:
        fig.add_trace(go.Scatter(x=frame.date, y=values, name=name, line=dict(color=color, width=1.5)))
    fig.add_hline(y=forecast, line_color='#AC0B3D', line_dash='dot', annotation_text='Forecast')
    fig.update_layout(height=250, margin=dict(l=0, r=5, t=15, b=0), template='plotly_white',
                      yaxis_title='mcm/d', legend=dict(orientation='h', y=1.15),
                      plot_bgcolor='white', font=dict(color='#1b3348'))
    fig.update_yaxes(gridcolor='#edf1f4')
    return fig


def main():
    st.set_page_config(page_title='Norwegian gas review', layout='wide')
    st.markdown('''<style>
    .stApp {background:#f1f5f8;color:#1b3348}
    .block-container {max-width:1550px;padding:1.2rem 1.5rem 2rem;background:white}
    h1 {font-size:1.6rem !important} h2 {font-size:1.1rem !important}
    [data-testid="stHorizontalBlock"] {gap:.8rem}
    </style>''', unsafe_allow_html=True)
    st.title('Norwegian gas review')
    st.caption('Read-only workbook evidence · all controls are scenarios · decisions never apply or publish forecasts')
    state = state_path(DEFAULT_STATE)
    with st.expander('Register refreshed workbooks', expanded=not (state / 'registrations').exists()):
        c1, c2 = st.columns(2)
        pp = c1.text_input('Production workbook path', value=str(ROOT / 'excel_files' / 'Norwegian production model MB_COPY.xlsx'))
        fp = c2.text_input('Flows workbook path', value=str(ROOT / 'excel_files' / 'Norwegian flows model MB_COPY.xlsx'))
        if st.button('Register immutable inputs'):
            try:
                ingest(Path(pp), Path(fp), state)
                st.session_state.pop('bundle', None)
                st.success('Registered; originals unchanged')
            except (OSError, ValueError) as exc:
                st.error(str(exc))
    c1, c2, c3, c4 = st.columns([2, 2, 2, 2])
    month = c1.text_input('Delivery month · YYYY-MM', date.today().strftime('%Y-%m'))
    as_of = c2.date_input('As-of date', date.today()).isoformat()
    live = c3.checkbox('Read publication / forward prices', value=False)
    refresh = c4.button('Force refresh')
    try:
        with opened(state) as (registration, _):
            latest_registration = registration['id']
        key = (month, as_of, live, latest_registration, tuple(registration['original_file_status'].items()),
               history.approved_policy(state).get('proposal_id'))
        # Parsed data live on disk keyed by hash; session state holds only this display's selection.
        if refresh or st.session_state.get('bundle_key') != key or 'bundle' not in st.session_state:
            bundle = review.analyse(state, month, as_of, live=live, force=refresh)
            history.save_run(state, bundle)
            st.session_state.update(bundle=bundle, bundle_key=key)
        bundle = st.session_state.bundle
    except (OSError, ValueError, TypeError, KeyError) as exc:
        st.error(str(exc))
        st.stop()
    p = bundle['production']
    d = p['diagnostics']
    st.caption(f"Daily data through {bundle['data_as_of']} · registered {bundle['source_freshness']['ingested_at']} · mcm/d unless labelled · workbook source vintages unknown")
    st.warning('Cached workbook inputs; operational feasibility, historical unplanned outages and publication remain unverified.'
               if not live else 'Read-only source checks enabled; inspect freshness and unavailable evidence below.')
    st.subheader('Production')
    st.write(f"Forecast **{d['forecast_mcm_d']:.3f}** · actual MTD **{d['actual_mtd_mcm_d']:.3f}** · deviation **{d['deviation_mcm_d']:+.3f} mcm/d**"
             f" / **{d['annualised_deviation_bcm']:+.3f} bcm/year** / **{d['full_month_equivalent_deviation_bcm']:+.3f} bcm this month**")
    left, right = st.columns([3, 2])
    left.plotly_chart(chart(p['daily_comparison'], d['forecast_mcm_d']), width='stretch')
    with right:
        required = d['required_remaining_rate_to_hold_forecast_mcm_d']
        st.write(f"{d['observed_days']} observed days · {d['remaining_days']} remaining")
        st.write(f'Required remaining rate to hold forecast: {required:.3f} mcm/d' if required is not None else 'Remaining-month calculation unverified: incomplete daily coverage')
        st.dataframe(pd.DataFrame(d['remaining_month_outcomes']), hide_index=True, width='stretch')
        policy_status = 'Analyst-approved policy' if d['policy']['approved'] else 'Provisional policy; not approved'
        st.caption(f"{policy_status}: threshold {d['policy']['threshold_annualised_bcm']:g} bcm/year = {d['policy']['threshold_mcm_d']:.3f} mcm/d = {d['policy']['threshold_monthly_bcm']:.4f} bcm/month.")
    candidates = [x for x in p['field_registry'] if x['eligible_for_sensitivity']]
    st.caption('Existing manual assumptions · conditional arithmetic only · no-change remains available')
    st.dataframe(pd.DataFrame([{'Field': x['field'], 'Cell': x['cell'], 'Forecast mcm/d': x['cached_mcm_d'],
                   'Manual mcm/d': x['manual_component_mcm_d'], 'Gassco sensitivity': x.get('sensitivity_mcm_d_per_unit'),
                   'Feasibility': 'requires evidence'} for x in candidates]), hide_index=True, width='stretch')
    if candidates:
        selected = st.selectbox('Inspect field', candidates, format_func=lambda x: x['field'])
        a, b = st.columns(2)
        a.code(selected['formula'], language=None)
        a.caption(selected['verification'] + ' · ' + selected['operational_feasibility'])
        with a.expander('Constraints, dependencies and source evidence'):
            st.json({k: v for k, v in selected.items() if k != 'history'})
        b.line_chart(pd.DataFrame(selected['history']).set_index('month'), height=160)
        manual = a.number_input('Scenario manual component · mcm/d', value=float(selected['manual_component_mcm_d']), key='field_' + selected['column'])
        try:
            with opened(state, bundle['registration_id']) as (_, books):
                production_scenario = production.simulate(books['production'], bundle['validation']['production_row'], selected['column'], manual)
            a.write(f"Scenario Gassco total: {production_scenario['gassco_mcm_d']:.3f} mcm/d · provisional")
            if a.button('Record field proposal'):
                st.success('Proposed: ' + history.propose(state, bundle['run_id'], production_scenario))
        except (ValueError, TypeError) as exc:
            a.warning(str(exc))
    with st.expander('Maintenance uncertainty and validation'):
        st.json(bundle['maintenance'])
        st.write(bundle['warnings'])
        st.json(bundle['validation'])
    st.subheader('Flows')
    st.caption('Absolute scenario control values · branch model checked against caches · total supply never increased automatically')
    baseline = bundle['flows']['baseline']
    publication = bundle['source_freshness']['published_production']
    st.caption('Published production matches the flows input at the recorded read cutoff.' if publication.get('matches_flows_input')
               else 'Published production consistency unverified; workbook totals alone do not prove submission.')
    if not bundle['prices']['available']:
        st.caption('Forward delivery-month prices unavailable · scenarios have no commercial endorsement')
    else:
        prices = bundle['prices']['data']
        st.write(f"NBP−TTF: {prices.get('nbp_ttf_p_therm')} p/therm · ZTP−TTF: {prices.get('ztp_ttf_eur_mwh')} EUR/MWh")
        st.caption('Quote timestamp and full destination economics remain unverified; inspect price evidence.')
    cols = st.columns(4)
    controls = {name: cols[i].number_input(name + ' · ' + label + ' mcm/d', value=float(baseline['controls'][name]),
                key=f'{month}_{bundle["registration_id"]}_{name}') for i, (name, label) in
                enumerate(zip(flows.CONTROLS, ['DK/PL', 'UK', 'FR/BE', 'NL/DE']))}
    provisional = st.checkbox('Use hypothetical production total')
    total = st.number_input('Provisional production total · mcm/d', min_value=0.0, value=float(baseline['total_supply'])) if provisional else None
    try:
        with opened(state, bundle['registration_id']) as (_, books):
            scenario = flows.simulate(books['flows'], bundle['validation']['flows_row'], controls, total)
        st.dataframe(pd.DataFrame([{'Destination': k, 'Forecast': baseline['outputs'][k],
                       'MTD actual': bundle['flows']['observed_mtd_mcm_d'][k], 'Scenario': v,
                       'Scenario − MTD': v - bundle['flows']['observed_mtd_mcm_d'][k],
                       'Capacity': scenario['capacities'][k]} for k, v in scenario['outputs'].items()]), hide_index=True, width='stretch')
        st.write(f"Supply {scenario['total_supply']:.3f} · residual {scenario['residual']:+.6f} mcm/d · {scenario['production_status']}")
        for warning in scenario['warnings']:
            st.warning(warning)
        if st.button('Record flows proposal'):
            scenario.update(kind='flows')
            st.success('Proposed: ' + history.propose(state, bundle['run_id'], scenario))
        with st.expander('Rebalancer steps and commercial evidence'):
            st.json(scenario['stages'])
            st.json(bundle['prices'])
            st.json(bundle['source_freshness']['published_production'])
            st.write(bundle['commercial_constraints'])
    except (ValueError, TypeError) as exc:
        st.error(str(exc))
    st.subheader('Review history')
    if st.button('Record no-change proposal'):
        st.success('Proposed: ' + history.propose(state, bundle['run_id'], {'kind': 'no-change', **d['no_change']}))
    events = history.history(state)
    st.dataframe(pd.DataFrame([{k: v for k, v in e.items() if k != 'evidence'} for e in events[-30:]]),
                 hide_index=True, width='stretch')
    with st.expander('Record decision or verify a manual change'):
        identifiers = list(dict.fromkeys(e['proposal_id'] for e in reversed(events)))
        if identifiers:
            identifier = st.selectbox('Saved proposal', identifiers)
            proposal, _ = history.proposal(state, identifier)
            st.json(proposal)
            status = st.selectbox('Analyst action', ['accepted', 'rejected', 'revised', 'manually applied', 'manually submitted'])
            reason = st.text_input('Reason · required')
            if st.button('Append analyst decision'):
                try:
                    history.decide(state, identifier, status, reason)
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
            if st.button('Verify against latest registered workbooks'):
                try:
                    result = review.verify(state, identifier)
                    st.json(result)
                    if result['matches']:
                        history.decide(state, identifier, 'verified', reason or 'Refreshed workbook matches saved scenario', result)
                        st.success('Verified; publication remains separate')
                except ValueError as exc:
                    st.error(str(exc))
    with st.expander('ChatGPT handoff and feedback'):
        export_bundle = {**bundle, 'previous_decisions': history.history(state)[-50:],
                         'saved_proposals': history.proposals(state)[-30:]}
        st.download_button('Download review_bundle.json', json.dumps(export_bundle, ensure_ascii=False, allow_nan=False),
                           file_name='review_bundle.json', mime='application/json')
        feedback = st.file_uploader('Recommendation JSON · imported as proposals only', type='json')
        if feedback and st.button('Import feedback as new proposals'):
            try:
                ids = history.import_feedback(state, bundle['run_id'], json.loads(feedback.getvalue().decode('utf-8-sig')))
                st.success(f'{len(ids)} new proposals; no rules or forecasts changed')
            except (ValueError, TypeError) as exc:
                st.error(str(exc))


if __name__ == '__main__':
    main()
