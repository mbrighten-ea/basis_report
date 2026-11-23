"""Local Streamlit entry point and deliberate Settings operations."""
from datetime import date
from contextlib import nullcontext
import os

import streamlit as st

from norway import ui, ui_session, maintenance_loading, performance, production_actuals
from norway.workbooks import DEFAULT_STATE, opened, state_path


def activate_scope(bundle):
    from norway import review_methods
    scope = (bundle['registration_id']+':'+bundle['reporting_month']+':'+bundle['requested_as_of']+':'+review_methods.scope(bundle)) if bundle else None
    if scope != st.session_state.get('active_draft_scope'):
        for key in list(st.session_state):
            if key.startswith(('_flow_', '_field_', '_candidate_', '_loss_', '_scheduled_loss_', '_maintenance_', '_impact_', '_operating_', '_use_maintenance_')) or key in ('_selected_field', '_production_suggestion', '_supply', '_provisional_supply'):
                del st.session_state[key]
        st.session_state['active_draft_scope'] = scope


def main():
    st.set_page_config(page_title='Norwegian gas review', layout='wide')
    st.markdown('''<style>
    .stApp {background:#F1F4F6;color:#0A1728}
    [data-testid="stMainBlockContainer"] {max-width:1800px;padding:2.5rem 1.5rem 2rem}
    h1 {font-size:1.55rem!important} h2 {font-size:1.35rem!important}
    h3 {font-size:1.12rem!important;font-weight:650!important;border-left:3px solid #AC0B3D;padding-left:.55rem}
    h1,h2,h3,[data-testid="stMetricValue"] {color:#0A1728}
    [data-testid="stMetricValue"] {font-size:1.7rem;font-weight:650}
    [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {color:#354a5f!important}
    .st-key-month_end_projection [data-testid="stMetricValue"] {color:#AC0B3D;font-size:1.5rem}
    .st-key-production_outlook_panel,.st-key-maintenance_outlook_panel,
    .st-key-maintenance_history_panel,.st-key-maintenance_detail_panel {background:white;border-radius:6px}
    [data-testid="stTable"] td {background:#fff!important;color:#0A1728;border-bottom:1px solid #e0e7ef}
    [data-testid="stTable"] th {background:#e4edf5!important;color:#0A1728}
    .st-key-final_residual {background:#fff;border-left:4px solid #AC0B3D;padding:.7rem 1rem}
    @media (max-width:1000px) {
      [data-testid="stHorizontalBlock"] {flex-wrap:wrap}
      [data-testid="stColumn"] {min-width:100%!important}
    }
    [data-testid="stHorizontalBlock"] {gap:1rem}
    [data-testid="stVerticalBlock"] {gap:.55rem}
    [data-testid="stNumberInput"] button {display:none}
    [data-testid="stNumberInput"] input {text-align:right}
    [data-testid="stAppDeployButton"] {display:none}
    [data-testid="stElementContainer"] {--st-spacing-md:.65rem}
    .st-key-candidate_table td,.st-key-candidate_table th {white-space:normal!important;overflow-wrap:break-word}
    .st-key-candidate_table table {table-layout:fixed;width:100%}
    .st-key-candidate_table td:last-child,.st-key-candidate_table th:last-child {width:40%}
    .st-key-candidate_table td {background:#fff!important;color:#0A1728;border-bottom:1px solid #e0e7ef}
    .st-key-candidate_table th {background:#e4edf5!important;color:#0A1728;font-weight:650}
    .st-key-candidate_table td:first-child,.st-key-candidate_table th:first-child {width:14%}
    .st-key-candidate_table td:nth-child(2),.st-key-candidate_table th:nth-child(2),
    .st-key-candidate_table td:nth-child(3),.st-key-candidate_table th:nth-child(3),
    .st-key-candidate_table td:nth-child(4),.st-key-candidate_table th:nth-child(4) {width:11%}
    .st-key-candidate_table td:last-child,.st-key-candidate_table th:last-child {width:53%}
    </style>''', unsafe_allow_html=True)
    pages = st.navigation([st.Page(str(ui.ROOT/'norway/production_page.py'), title='Production', default=True),
        st.Page(str(ui.ROOT/'norway/fields_page.py'), title='Fields', url_path='fields'),
        st.Page(str(ui.ROOT/'norway/maintenance_page.py'), title='Maintenance', url_path='maintenance'),
        st.Page(str(ui.ROOT/'norway/flows_page.py'), title='Flows', url_path='flows'), st.Page(str(ui.ROOT/'norway/reviews_page.py'), title='Reviews', url_path='reviews')], position='top')
    page = pages.url_path
    if page=='':
        st.html('<style>.block-container {max-width:1800px}</style>')
    visiting = page != st.session_state.get('_last_source_page')
    try:
        metadata = ui_session.workbook_metadata()
    except OSError:
        metadata = None
    requested_refresh = st.session_state.pop('force_workbook_check', False)
    verify = (visiting or not st.session_state.get('review_bundle') or metadata is None
        or metadata != st.session_state.get('_workbook_metadata') or st.session_state.get('workbook_warning')
        or requested_refresh)
    st.session_state['_performance_context'] = {'page':page, 'kind':'startup' if not st.session_state.get('review_bundle')
        else 'navigation' if visiting else 'interaction', 'content_check':bool(verify)}
    state = state_path(DEFAULT_STATE)
    bundle, hashes, warning, updated = ui_session.current_workbooks(state,
        st.session_state.get('review_bundle'), st.session_state.get('verified_workbook_hashes'),
        verify_content=verify, activate_changes=requested_refresh)
    if bundle and (requested_refresh or updated):
        ui_session.pin_forecast(state, bundle)
    if bundle:
        bundle = ui_session.workbook_save_times(state, bundle)
        bundle, actuals_status = ui_session.actuals_context(st.session_state, state, bundle)
        st.session_state['actuals_status'] = actuals_status
    st.session_state['_last_source_page'] = page
    if not warning:
        st.session_state['_workbook_metadata'] = metadata
    st.session_state['review_bundle'] = bundle
    st.session_state['verified_workbook_hashes'] = hashes
    st.session_state['workbook_warning'] = warning
    if warning:
        st.warning(warning)
        st.caption('Last verified snapshot retained')
    if updated:
        st.session_state.pop('prepared_bundle', None)
        st.session_state['review_notice'] = 'Updated workbooks active. Previous scenario retained separately; new source context starts with no selected field changes.'
    if bundle:
        attempts = st.session_state.setdefault('maintenance_load_attempts', set())
        # Navigation/reruns reuse saved captures. Only explicit Retry / Update
        # may invoke Shooju; incomplete capacity attribution is not a trigger.
    field_context = None
    if page=='' and bundle:
        from norway.production_page import reporting_controls
        reporting_controls(state,bundle)
    else:
        with st.container(horizontal=True,vertical_alignment='center',gap='small'):
            if page=='fields' and bundle:
                st.markdown('**Fields**',help=ui.review_metadata(bundle),width='stretch')
                field_context = st.popover('Maintenance notes',help='Maintenance qualifications, reporting dates and existing retry control')
            else:
                st.markdown('**Norwegian gas review**',width='stretch')
            if st.button('Settings',width='content'):
                st.session_state['settings_open'] = True
    if st.session_state.get('settings_open'):
        ui.settings(state, bundle)
    if notice := st.session_state.pop('review_notice', None):
        st.toast(notice)
    if bundle:
        # Only Fields relocates this existing disclosure/control group. The
        # retry path is identical and popover opening does not trigger loading.
        with field_context if field_context is not None else nullcontext():
            gaps = maintenance_loading.missing(bundle)
            if page!='' and (notice := maintenance_loading.coverage_notice(bundle)):
                st.caption(notice)
            if gaps and page!='':
                if st.button('Retry maintenance forecast'):
                    with st.spinner('Reloading maintenance evidence for the selected cutoff…'):
                        try:
                            st.session_state['review_bundle'] = maintenance_loading.ensure(state, bundle, attempts, retry=True)
                            st.session_state.pop('maintenance_load_error', None)
                            st.rerun()
                        except (ValueError, OSError, TypeError) as exc:
                            st.error('Maintenance retrieval failed ('+type(exc).__name__+'). Retry when the source is available.')
            if page!='':
                st.caption(ui.review_metadata(bundle))
        if bundle['data_as_of'] < bundle['requested_as_of']:
            st.markdown(':red[Observed data end before the selected as-of date.]')
        try:
            previous = st.session_state.get('_review_context')
            if verify or not previous or not previous[1] or previous[1]['registration_id'] != bundle['registration_id']:
                with opened(state, bundle['registration_id']) as (record, books):
                    st.session_state['_original_file_status'] = record['original_file_status']
            else:
                books = previous[2]
            with performance.measure('page.render'):
                from norway import field_scenarios
                if bundle.get('actuals_snapshot') and (not bundle.get('actuals_replay') or bundle.get('maintenance_workflow')):
                    retry = st.session_state.pop('refresh_maintenance_workflow', False)
                    bundle=maintenance_loading.workflow_context(state,bundle,books['production'],attempts,retry=retry)
                    st.session_state['review_bundle']=bundle
                bundle=field_scenarios.method_bundle(bundle,books)
                activate_scope(bundle)
                st.session_state['_review_context'] = (state, bundle, books)
                pages.run()
        except (ValueError, OSError, TypeError) as exc:
            st.error(str(exc))
    else:
        st.session_state['_review_context'] = (state, None, None)
        if st.session_state.get('initial_error') and not st.session_state['initial_error'].startswith('No registered workbooks'):
            st.error(st.session_state['initial_error'])
        pages.run()


if __name__ == '__main__':
    with performance.capture(os.getenv('NORWAY_PROFILE') == '1') as timings:
        with performance.measure('dashboard.rerun'):
            main()
    if timings is not None:
        st.session_state['_performance_timings'] = timings
