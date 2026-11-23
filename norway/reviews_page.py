"""Scenario decisions, manual verification and compact ChatGPT exchange."""
from datetime import datetime, timezone
import json
import uuid

import streamlit as st

from norway import candidates, history, maintenance, reporting, review, ui, ui_session, review_methods, field_scenarios


def main():
    st.header('Reviews')
    st.caption('Saved drafts and analyst decisions are local records. Excel updates and forecast publication remain manual.')
    state, bundle, books = ui.context()
    proposals = history.proposals(state)
    events = history.history(state)
    if proposals:
        ui.table([{'Scenario': p.get('label', p['kind'].title()), 'Type': p['kind'].title(),
                   'Status': p['review_status'], 'Workbook revision (mcm/d)': p.get('gassco_change_mcm_d'),
                   'Assumed gross loss (full-month mcm/d)':sum(r['full_month_average_loss_mcm_d'] for r in
                    p.get('maintenance_scenario',{}).get('production_outlook',{}).get('incremental_loss_transformations',[]))
                    if p.get('maintenance_scenario') else None}
                  for p in reversed(proposals[-30:])], height=min(310, 34 + 28 * len(proposals[-30:])))
        identifiers = [p['proposal_id'] for p in reversed(proposals)]
        lookup = {p['proposal_id']: p for p in proposals}
        identifier = st.selectbox('Saved scenario', identifiers,
            format_func=lambda i: lookup[i].get('label', lookup[i]['kind'].title()) + ' / ' + i[:8])
        is_maintenance = lookup[identifier]['kind'] == 'maintenance'
        with st.form('review_decision'):
            a, b = st.columns([1, 3])
            status = a.selectbox('Decision / manual status', ['accepted','rejected','revised'] if is_maintenance else ['accepted', 'rejected', 'revised', 'manually applied', 'manually submitted'])
            reason = b.text_input('Reason')
            record = st.form_submit_button('Record decision')
        if record:
            try:
                if is_maintenance and status in ('accepted','revised'):
                    ui.use_maintenance_draft(bundle,lookup[identifier],validate_only=True)
                history.decide(state, identifier, status, reason)
                if is_maintenance and status in ('accepted','revised'):
                    ui.use_maintenance_draft(bundle,lookup[identifier])
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
        if st.button('Verify manually changed snapshot',disabled=is_maintenance):
            try:
                result = review.verify(state, identifier)
                if result['matches']:
                    history.decide(state, identifier, 'verified', 'Registered manual edit matches saved scenario', result)
                    st.success('Verified; manual submission remains a separate attestation.')
                else:
                    st.error('The registered manual edit differs from the saved scenario.')
                ui.table([{'Check': 'Registered manual edit', 'Result': 'Matches' if result['matches'] else 'Mismatch'},
                    {'Check': 'Publication', 'Result': 'Not verified by this application'}])
            except ValueError as exc:
                st.error(str(exc))
        with st.expander('Selected scenario evidence'):
            selected = lookup[identifier]
            _, saved_run = history.proposal(state,identifier)
            st.caption('Saved context: '+saved_run['reporting_month']+' / '+saved_run['requested_as_of']+' / '+saved_run['registration_id'][:12])
            st.caption('Original saved evidence remains unchanged. Reapplication checks field accounting and dependencies explicitly.')
            if st.button('Open saved review and scenario'):
                try:
                    restored,scenario=ui_session.reopen_scenario(state,identifier)
                    st.session_state['review_bundle']=restored
                    model=ui.draft(restored)
                    if selected['kind']=='maintenance':
                        ui.use_maintenance_draft(restored,selected)
                    elif selected['kind']=='production':
                        options=field_scenarios.catalogue(restored['production']['candidates'])
                        model.update(simulation=scenario,pending_changes=[{'cell':c['cell'],'after':c['after']} for c in scenario['changes']],
                            fields={},field=None,suggestion='No change',loaded_suggestion='No change')
                        workspace=scenario.get('field_workspace') or {}
                        model['field_choices']=workspace.get('field_choices',{})
                        if not model['field_choices']: field_scenarios.restore_choices(model,restored,options)
                        from norway.workbooks import opened
                        with opened(state,restored['registration_id']) as (_,restored_books):
                            field_scenarios.update(model,restored,restored_books,options)
                        if selected.get('maintenance_scenario'): ui.use_maintenance_draft(restored,selected)
                        model['editor_revision']=model.get('editor_revision',0)+1
                    elif selected['kind']=='flows':
                        model['flows']=dict(scenario['controls'])
                    st.session_state.pop('prepared_bundle',None)
                    st.rerun()
                except (ValueError,OSError,TypeError) as exc:
                    st.error(str(exc))
            note = selected.get('reason') or selected.get('evidence_notes')
            st.write(note if isinstance(note, str) else 'Saved hypothetical assumptions; source and input checks are retained with the draft.')
            if selected.get('maintenance_scenario'):
                snapshot = selected['maintenance_scenario']
                ui.table([{'Assumption':k.replace('_',' '),'Value':str(v),
                    'Unit / period':snapshot.get('unit_conventions',ui.MAINTENANCE_UNITS).get(k,'Configuration')}
                    for k,v in snapshot['controls'].items()])
                saved_outlook = snapshot.get('production_outlook') or {}
                saved_month_end = saved_outlook.get('expected_month_end_mcm_d')
                if saved_month_end is not None:
                    st.caption(f'Saved conditional month end: {saved_month_end:.2f} mcm/d. Reusing maintenance controls keeps the current operating baseline and field simulation separate.')
                if st.button('Use saved maintenance assumptions'):
                    try:
                        ui.use_maintenance_draft(bundle,selected)
                        st.success('Maintenance assumptions are active in Production. Workbook field simulation is unchanged.')
                    except (ValueError,TypeError) as exc:
                        st.error(str(exc))
            if selected.get('field_assumptions'):
                ui.table([{'Field':a['field'],'Workbook mcm/d':a['workbook_mcm_d'],'Your forecast mcm/d':a['forecast_mcm_d'],
                    'Adjustment mcm/d':a['change_mcm_d'],'Basis':a.get('range_classification','Saved conditional scenario')} for a in selected['field_assumptions']])
            if selected.get('changes'):
                ui.table(ui.manual_input_rows(selected, bundle['production']['field_registry'], bundle['maintenance']['field_maintenance']))
    else:
        st.caption('No saved scenarios. Save a suggestion or scenario from Production or Flows.')
    st.markdown('**ChatGPT exchange**')
    bridge = ui.production_outlook(bundle)
    expectation = bridge['scenario_outlook']
    export_bundle = {**bundle, 'production': {**bundle['production'], 'conditional_forecast': expectation},
        'maintenance': {**bundle['maintenance'], 'remaining_assessment': maintenance.remaining_assessment(bundle['maintenance'], bundle['production']['diagnostics']),
            'selected_forecast':ui.maintenance_outlook(bundle),'selected_scenario':ui.maintenance_snapshot(bundle),
            'production_rates':bridge['maintenance_impact_summary']},
        'current_simulation': ui.draft(bundle).get('simulation', {}),
        'forecast_discrepancy_bridge': {k: v for k, v in bridge.items() if k not in ('baseline_outlook', 'scenario_outlook', 'central_outlook')},
        'previous_decisions': events[-50:], 'saved_proposals': proposals[-30:],
        'display_freshness': {'checked_at': datetime.now(timezone.utc).isoformat(),
                              'external_ttl_expired': ui_session.external_expired(bundle),
                              'original_file_status': st.session_state['_original_file_status']}}
    st.caption('Export evidence and scenario context for analytical review; this is a data handoff, not a forecast publication.')
    if st.button('Export analysis for ChatGPT'):
        export_bundle=review_methods.exportable(export_bundle)
        model=ui.draft(bundle)
        package=field_scenarios.recommended_package(bundle,books,expectation)
        export_bundle['production']['recommended_package']=package
        model['forecast_overlays']=ui.forecast_overlays(bundle['production']['diagnostics']['forecast_mcm_d'],
            expectation,package,model.get('simulation'))
        export_bundle['field_workspace']=field_scenarios.workspace_export(model)
        export_bundle['production']['forecast_overlays']=model['forecast_overlays']
        export_bundle['scenario_context']=review_methods.scope(bundle)
        export_bundle['production']['candidates'] = field_scenarios.screen(bundle,books,expectation)
        export_bundle['production']['candidate_coverage'] = export_bundle['production']['candidates'][0]['candidate_coverage']
        # A draft outlook is a new immutable evidence run, never an overwrite of
        # the calculation run to which existing proposals refer.
        export_bundle = {**export_bundle, 'source_run_id': bundle['run_id'], 'run_id': str(uuid.uuid4()),
                         'generated_at': datetime.now(timezone.utc).isoformat(), 'code_version': review.code_version()}
        path = review.export(state, export_bundle)
        st.session_state['prepared_bundle'] = {'run_id': bundle['run_id'], 'name': path.name,
                                               'field_method_scope':review_methods.scope(bundle),
                                               'export_run_id': export_bundle['run_id'],
                                               'payload': path.read_text(encoding='utf-8')}
    prepared = st.session_state.get('prepared_bundle')
    prepared_method=prepared.get('field_method_scope') if prepared else None
    method_matches=(prepared_method==review_methods.scope(bundle) or
        prepared_method is None and review_methods.selected(bundle)=='legacy')
    if prepared and prepared['run_id'] == bundle['run_id'] and method_matches:
        st.download_button('Download ChatGPT analysis', prepared['payload'], file_name=prepared['name'],
                           mime='application/json', on_click='ignore')
    with st.expander('Import proposed adjustments'):
        st.caption('Returned recommendations are checked against the reporting period, workbook hashes and allowed inputs. They enter Reviews as proposals for analyst review.')
        feedback = st.file_uploader('Proposed adjustments file', type='json')
        if feedback and st.button('Import as new proposals'):
            try:
                target_run = prepared['export_run_id'] if prepared and prepared['run_id'] == bundle['run_id'] else bundle['run_id']
                ids = history.import_feedback(state, target_run, json.loads(feedback.getvalue().decode('utf-8-sig')))
                st.success(f'{len(ids)} checked proposals saved in Reviews. Not applied or published.')
                ui.table([{'Proposal': identifier[:8], 'Reason': history.proposal(state, identifier)[0]['reason'],
                    'Status': 'Proposed only'} for identifier in ids])
            except (ValueError, TypeError) as exc:
                st.error(str(exc))
    with st.expander('Review history and evidence'):
        ui.table([{'Time (UTC)': datetime.fromisoformat(e['created']).strftime('%d %b %H:%M'),
                   'Status': e['status'], 'Reason': e['reason']} for e in events[-40:]])


if __name__ == '__main__':
    main()
