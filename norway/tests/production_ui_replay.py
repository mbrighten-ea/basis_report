"""Offline visual replay of the accepted November capture through the real app.

Run with the shared workspace inspector. No source refreshes or live state writes.
"""
from contextlib import contextmanager
import json
from unittest.mock import patch

import streamlit as st

from norway import dashboard, field_scenarios, sources, ui
from norway.workbooks import DEFAULT_STATE, ROOT, opened


@st.cache_resource(show_spinner=False)
def inputs():
    path = ROOT / 'outputs/norway_review/forecast-repair_20261109-01/prepared.json'
    bundle = json.loads(path.read_text(encoding='utf-8'))
    with opened(DEFAULT_STATE, bundle['registration_id']) as (record, books):
        return bundle, record, books


@contextmanager
def replay_opened(*args, **kwargs):
    _, record, books = inputs()
    yield record, books


def main():
    bundle, _, _ = inputs()
    if 'review_bundle' not in st.session_state:
        # Isolate per-session scenario state from cached replay inputs.
        replay = json.loads(json.dumps(bundle))
        # Pin maintenance notices to the capture's own cutoff. Without this, a
        # "current" review reads notices as of today, so a 9 Nov replay could
        # silently use a later live capture from the shared source cache.
        replay['reporting_context']['manual_override'] = True
        st.session_state['review_bundle'] = replay

    def current(state, previous, *args, **kwargs):
        return previous or st.session_state['review_bundle'], {}, None, False

    def actuals(session, state, selected, **kwargs):
        if kwargs.get('force'):
            session['_replay_actuals_refreshes'] = session.get('_replay_actuals_refreshes', 0) + 1
        return selected, {'status': 'replay', 'snapshot': selected.get('actuals_snapshot'),
                          'message': 'Offline replay · accepted capture from 9 Nov 2026'}

    def maintenance(state, selected, attempts, **kwargs):
        if kwargs.get('retry'):
            st.session_state['_replay_maintenance_refreshes'] = st.session_state.get('_replay_maintenance_refreshes', 0) + 1
        return selected

    with patch('norway.ui_session.current_workbooks', side_effect=current), \
         patch('norway.ui_session.workbook_metadata', return_value={'replay': True}), \
         patch('norway.ui_session.actuals_context', side_effect=actuals), \
         patch('norway.ui_session.pin_forecast'), \
         patch('norway.dashboard.opened', replay_opened), \
         patch('norway.maintenance_loading.ensure', side_effect=maintenance), \
         patch('norway.sources.connection', side_effect=AssertionError('Offline replay queried provider')), \
         sources.read_policy(False):
        # Offline policy: no live attempt and no new entries in the live .state store.
        dashboard.main()
        change = st.query_params.get('field_change')
        if change is not None and not st.session_state.get('_visual_scenario_applied'):
            # Visual-only replay input, validated by the same committed-editor
            # transformation and whole-workbook simulation as the real table.
            _, active, books = ui.context()
            model = ui.draft(active)
            column = next(f['column'] for f in active['production']['field_registry'] if f['field'].casefold()=='duva')
            field_scenarios.editor_changes(model,[column],{0:{'Apply':True,'Change':float(change)}})
            options = field_scenarios.catalogue(active['production']['candidates'])
            if not field_scenarios.update(model,active,books,options):
                raise ValueError(model['field_error'])
            st.session_state['_visual_scenario_applied'] = True
            st.rerun()


if __name__ == '__main__':
    main()
