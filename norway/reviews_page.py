"""Dashboard scenario loading and the JSON analysis handoff."""
from datetime import datetime, timezone
import json
import uuid

import streamlit as st

from norway import field_scenarios, history, maintenance, review, review_methods, ui, ui_session


def load_scenario(state, identifier, selected):
    restored, scenario = ui_session.reopen_scenario(state, identifier)
    st.session_state['review_bundle'] = restored
    model = ui.draft(restored)
    if selected['kind'] == 'maintenance':
        ui.use_maintenance_draft(restored, selected)
    elif scenario['kind'] == 'production':
        options = field_scenarios.catalogue(restored['production']['candidates'])
        model.update(simulation=scenario,
            pending_changes=[{'cell': change['cell'], 'after': change['after']} for change in scenario['changes']],
            fields={}, field=None, suggestion='No change', loaded_suggestion='No change')
        model['field_choices'] = (scenario.get('field_workspace') or {}).get('field_choices', {})
        if not model['field_choices']:
            field_scenarios.restore_choices(model, restored, options)
        from norway.workbooks import opened
        with opened(state, restored['registration_id']) as (_, restored_books):
            field_scenarios.update(model, restored, restored_books, options)
        if selected.get('maintenance_scenario'):
            ui.use_maintenance_draft(restored, selected)
        model['editor_revision'] = model.get('editor_revision', 0) + 1
    ui.notify('Scenario loaded across the dashboard. Excel is unchanged.')
    st.session_state.pop('prepared_bundle', None)


def export_analysis(state, bundle, books, proposals):
    bridge = ui.production_outlook(bundle)
    expectation = bridge['scenario_outlook']
    export_bundle = {**bundle, 'production': {**bundle['production'], 'conditional_forecast': expectation},
        'maintenance': {**bundle['maintenance'],
            'remaining_assessment': maintenance.remaining_assessment(bundle['maintenance'], bundle['production']['diagnostics']),
            'selected_forecast': ui.maintenance_outlook(bundle), 'selected_scenario': ui.maintenance_snapshot(bundle),
            'production_rates': bridge['maintenance_impact_summary']},
        'current_simulation': ui.draft(bundle).get('simulation', {}),
        'forecast_discrepancy_bridge': {key: value for key, value in bridge.items()
            if key not in ('baseline_outlook', 'scenario_outlook', 'central_outlook')},
        'previous_decisions': history.history(state)[-50:], 'saved_proposals': proposals[-30:],
        'display_freshness': {'checked_at': datetime.now(timezone.utc).isoformat(),
            'external_ttl_expired': ui_session.external_expired(bundle),
            'original_file_status': st.session_state['_original_file_status']}}
    export_bundle = review_methods.exportable(export_bundle)
    model = ui.draft(bundle)
    package = field_scenarios.recommended_package(bundle, books, expectation)
    export_bundle['production']['recommended_package'] = package
    model['forecast_overlays'] = ui.forecast_overlays(bundle['production']['diagnostics']['forecast_mcm_d'],
        expectation, package, model.get('simulation'))
    export_bundle['field_workspace'] = field_scenarios.workspace_export(model)
    export_bundle['production']['forecast_overlays'] = model['forecast_overlays']
    export_bundle['scenario_context'] = review_methods.scope(bundle)
    export_bundle['production']['candidates'] = field_scenarios.screen(bundle, books, expectation)
    export_bundle['production']['candidate_coverage'] = export_bundle['production']['candidates'][0]['candidate_coverage']
    export_bundle.update(source_run_id=bundle['run_id'], run_id=str(uuid.uuid4()),
        generated_at=datetime.now(timezone.utc).isoformat(), code_version=review.code_version())
    export_bundle['adjustment_import_template'] = history.field_import_template(export_bundle)
    path = review.export(state, export_bundle)
    st.session_state['prepared_bundle'] = {'run_id': bundle['run_id'], 'name': path.name,
        'field_method_scope': review_methods.scope(bundle), 'export_run_id': export_bundle['run_id'],
        'payload': path.read_text(encoding='utf-8')}


def main():
    st.header('Reviews')
    st.caption('Load a scenario to preview it across Production and Fields. Excel is read-only.')
    state, bundle, books = ui.context()
    proposals = history.proposals(state)
    saved, exchange = st.columns([1, 1.4], gap='large')
    with saved:
        st.markdown('**Saved scenarios**')
        available = [proposal for proposal in reversed(proposals)
            if proposal['kind'] != 'flows' and proposal.get('scenario_kind') != 'flows']
        if available:
            lookup = {proposal['proposal_id']: proposal for proposal in available}
            identifier = st.selectbox('Saved scenario', list(lookup),
                format_func=lambda value: lookup[value].get('label', lookup[value]['kind'].title()) + ' / ' + value[:8])
            selected = lookup[identifier]
            load_label = 'Load imported scenario' if selected['kind'] == 'imported' else 'Open saved review and scenario'
            if st.button(load_label, type='primary', help='Replaces the active draft using its saved forecast and date context. No approval or Excel write.'):
                try:
                    load_scenario(state, identifier, selected)
                    st.rerun()
                except (ValueError, OSError, TypeError) as exc:
                    st.error(str(exc))
            if reason := selected.get('reason'):
                st.caption(reason)
            st.page_link(str(ui.ROOT / 'norway/production_page.py'), label='View Production')
        else:
            st.caption('No saved production scenarios. Import JSON or save a draft from Production or Maintenance.')
    with exchange:
        st.markdown('**ChatGPT exchange**')
        with st.container(horizontal=True, gap='small'):
            if st.button('Export analysis for ChatGPT'):
                export_analysis(state, bundle, books, proposals)
            prepared = st.session_state.get('prepared_bundle')
            prepared_method = prepared.get('field_method_scope') if prepared else None
            method_matches = (prepared_method == review_methods.scope(bundle) or
                prepared_method is None and review_methods.selected(bundle) == 'legacy')
            if prepared and prepared['run_id'] == bundle['run_id'] and method_matches:
                st.download_button('Download ChatGPT analysis', prepared['payload'], file_name=prepared['name'],
                    mime='application/json', on_click='ignore')
        feedback = st.file_uploader('Proposed adjustments file', type='json',
            help='Use the exported schema 1.2 template: field_adjustments with field and signed adjustment_mcm_d. Saved context and field constraints are validated.')
        if feedback and st.button('Import as new proposals'):
            try:
                document = json.loads(feedback.getvalue().decode('utf-8-sig'))
                if not isinstance(document, dict):
                    raise ValueError('Import a JSON object using the exported adjustment template.')
                if any(str(change.get('cell', '')).rsplit('!', 1)[0].strip("'").casefold() == 'forecasts'
                        for row in document.get('recommendations', []) for change in row.get('changes', [])):
                    raise ValueError('The dashboard supports production and maintenance scenarios, not flow adjustments.')
                target_run = prepared['export_run_id'] if prepared and prepared['run_id'] == bundle['run_id'] and method_matches else bundle['run_id']
                identifiers = history.import_feedback(state, target_run, document)
                ui.notify(f'{len(identifiers)} proposals saved. Select a saved scenario and load it to preview.')
                st.rerun()
            except (ValueError, TypeError, AttributeError) as exc:
                st.error(str(exc))


if __name__ == '__main__':
    main()
