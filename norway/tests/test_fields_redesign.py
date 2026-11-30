"""Fields presentation preserves the authoritative signed simulation and evidence."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from norway import field_evidence, field_scenarios, production_page, ui, history
from norway.tests import test_workbook_refresh as workbook_tests
from norway.tests.test_recovery_ranges import recovery_example, with_controls
from norway.workbooks import ROOT, digest


@pytest.mark.parametrize('change',[-.123456789,0.,.123456789])
def test_scenario_lines_change_only_review_month_and_rejoin_workbook(change):
    example=recovery_example(); field=example[0]; record,_=with_controls(example)
    before=deepcopy((field,record))
    current=field['cached_mcm_d']
    fig=field_evidence.monthly_chart(field,'2026-10',record,current+change,package_value=current+change)
    traces={t.name:t for t in fig.data}
    workbook=traces['Workbook forecast']
    assert list(workbook.y)==[10.,9.9]
    assert workbook.line.color==ui.BLUE
    assert traces['Reported actuals'].line.color==ui.NAVY
    assert traces['Workbook estimates'].line.color==ui.PURPLE
    if change:
        for name,color in [('Selected adjusted forecast',ui.RED),('Suggested scenario · optional balancing',ui.GREEN)]:
            trace=traces[name]
            assert trace.mode=='lines+markers' and trace.line.color==color
            assert list(trace.x)==list(workbook.x)
            assert list(trace.y)==[current+change,9.9]
            assert 'Review month only' in trace.customdata[0]
            assert 'unchanged' in trace.customdata[1]
        assert traces['Selected adjusted forecast'].line.dash!=traces['Suggested scenario · optional balancing'].line.dash
    else:
        assert 'Selected adjusted forecast' not in traces
        assert 'Selected adjustment +0' in workbook.customdata[0]
    assert (field,record)==before


def test_missing_history_and_unsupported_suggestion_do_not_invent_observations():
    example=recovery_example(); field=example[0]; record,_=with_controls(example)
    field['profile_diagnostics']={'history':[]}
    record['generated_evidence']['source'].update(history=[],estimated_history=[])
    record['decision']['suggested_forecast_mcm_d']=None
    fig=field_evidence.monthly_chart(field,'2026-10',record)
    assert not any(t.name in ('Reported actuals','Workbook estimates','Selected adjusted forecast') or t.name.startswith('Suggested scenario') for t in fig.data)
    assert list(next(t for t in fig.data if t.name=='Workbook forecast').y)==[10.]
    # A selected sparse one-month scenario is a rate segment within that month.
    active=next(t for t in field_evidence.monthly_chart(field,'2026-10',record,9.).data if t.name=='Selected adjusted forecast')
    assert list(active.y)==[9.,9.]
    assert active.x[0]==pd.Timestamp('2026-10-01')
    assert active.x[-1]==pd.Timestamp('2026-10-31')


def unsupported_editor(field):
    from norway.fields_page import adjustment_editor
    adjustment_editor(field,{},None,None,{}, {})


def test_unsupported_field_retains_evidence_without_an_executable_editor():
    example=recovery_example(); field=example[0]; record,_=with_controls(example)
    record['decision']['suggested_forecast_mcm_d']=None
    field['case_review']=record
    app=AppTest.from_function(unsupported_editor,args=(field,)).run()
    assert not app.exception,list(app.exception)
    assert not app.number_input and not app.button
    assert any('Workbook forecast' in c.value for c in app.caption)
    assert not any('Independent recommendation' in c.value for c in app.caption)
    assert any('Discovery only' in c.value for c in app.caption)


def test_displayed_ranges_preserve_zero_and_distinguish_investigative_evidence():
    row={'adjustment_ranges':{'down':{'scenario_endpoint_mcm_d':0.,'investigative_endpoint_mcm_d':-1.},
        'up':{'scenario_endpoint_mcm_d':None,'investigative_endpoint_mcm_d':12.3456789}}}
    assert production_page.displayed_range(row,'down')==(0.,False)
    assert production_page.displayed_range(row,'up')==(12.3456789,True)
    assert production_page.displayed_range({},'down')==(None,False)


def additional_ranges_script(package,search):
    from norway.production_page import additional_field_ranges
    additional_field_ranges(package,{},search)


def test_unexecutable_field_ranges_remain_visible_and_read_only():
    package={'inventory':[{'column':'J','field':'Unmapped field','coverage_reasons':[
        'Net field accounting unavailable','No optional mapped Excel input',
        'Shared control or licence/host scope unresolved','No supported executable operating case'],
        'adjustment_ranges':{'down':{'investigative_endpoint_mcm_d':0.},
            'up':{'investigative_endpoint_mcm_d':12.3456789}}}]}
    app=AppTest.from_function(additional_ranges_script,args=(package,''),default_timeout=30).run()
    assert not app.exception,list(app.exception)
    assert app.dataframe[0].value.iloc[0]['Evidence lower']==0.
    assert app.dataframe[0].value.iloc[0]['Evidence upper']==12.3456789
    assert app.dataframe[0].value.iloc[0]['Basis']=='Independent field evidence'
    assert app.dataframe[0].value.iloc[0]['Status']=='Inspect only: shared field/host scope unresolved'
    assert 'Excel' not in app.dataframe[0].value.to_string()
    assert not app.number_input and not app.button
    assert app.expander[0].proto.expanded
    filtered=AppTest.from_function(additional_ranges_script,args=(package,'other'),default_timeout=30).run()
    assert not filtered.dataframe


def suggested_table_script():
    from unittest.mock import patch
    import streamlit as st
    from norway import production_page
    from norway.tests.test_workbench_state import workspace
    model,bundle,books,options,package=workspace()
    st.session_state['package']=package
    with patch('norway.ui.context',return_value=(None,bundle,books)):
        production_page.field_table(list(options.values()),model,bundle,'suggestions',package)
        production_page.residual_scenario(package)


def test_table_separates_independent_field_suggestions_from_residual_scenario():
    app=AppTest.from_function(suggested_table_script,default_timeout=30).run()
    assert not app.exception,list(app.exception)
    package=app.session_state['package']
    editor=app.dataframe[0].value
    assert package['balancing_forecasts']
    inventory={row['column']:row for row in package['inventory']}
    for column,value in package['selected_forecasts'].items():
        expected=inventory[column]['independent_change_mcm_d']
        if expected is not None:
            assert editor.loc[column,'Suggested']==expected
        assert not editor.loc[column,'Apply']
        if column in package['balancing_forecasts']:
            assert editor.loc[column,'Change']==0.
            assert editor.loc[column,'Basis'].startswith('Field-based recommendation:')
    assert not any(editor['Apply'])
    scenario=next(table.value for table in app.dataframe if 'Scenario change' in table.value.columns)
    assert all(scenario['Scenario change']!=0.)
    assert list(scenario['Scenario change'].abs())==sorted(scenario['Scenario change'].abs(),reverse=True)
    assert any(expander.label=='Residual scenario (optional)' for expander in app.expander)


class FieldsEditorTests(unittest.TestCase):
    setUp=workbook_tests.WorkbookRefreshTests.setUp
    write=workbook_tests.WorkbookRefreshTests.write
    load=workbook_tests.WorkbookRefreshTests.load

    def test_imported_scenario_loads_from_reviews_into_production_and_fields(self):
        workbook_hashes={role:digest(path) for role,path in self.paths.items()}
        with patch('norway.workbooks.DEFAULT_STATE',self.state), \
             patch('norway.maintenance_loading.load',side_effect=lambda state,bundle,**kw:bundle):
            bundle,hashes,_=self.load()
            context={'registration_id':bundle['registration_id'],'reporting_month':bundle['reporting_month'],
                'source_hashes':{role:source['sha256'] for role,source in bundle['sources'].items()}}
            change=-.123456789
            document={
                'schema_version':'1.2','run_id':bundle['run_id'],'context':context,
                'recommendations':[{'reason':'Imported production review',
                    'field_adjustments':[{'field':'Synthetic field 0','adjustment_mcm_d':change}]}]}
            app=AppTest.from_file(str(ROOT/'norway/dashboard.py'),default_timeout=60)
            app.session_state['review_bundle']=bundle
            app.session_state['verified_workbook_hashes']=hashes
            app.run()
            app.switch_page('fields_page.py').run()
            next(widget for widget in app.selectbox if widget.label=='Field').select('J').run()
            next(widget for widget in app.number_input if widget.label=='Signed adjustment (mcm/d)').set_value(.45).run()
            next(button for button in app.button if button.label=='Apply field change').click().run()
            app.switch_page('reviews_page.py').run()
            self.assertFalse(app.exception,list(app.exception))
            from io import BytesIO
            with patch('streamlit.file_uploader',return_value=BytesIO(json.dumps(document).encode('utf-8'))):
                app.run()
                next(button for button in app.button if button.label=='Import as new proposals').click().run()
            self.assertFalse(app.exception,list(app.exception))
            identifier=history.proposals(self.state)[-1]['proposal_id']
            next(widget for widget in app.selectbox if widget.label=='Saved scenario').select(identifier).run()
            next(button for button in app.button if button.label=='Load imported scenario').click().run()
            self.assertFalse(app.exception,list(app.exception))
            self.assertFalse(any(button.label=='Verify manually changed snapshot' for button in app.button))
            self.assertFalse(app.dataframe)
            scope=app.session_state['active_draft_scope']
            model=app.session_state['scenario_drafts'][scope]
            self.assertEqual(model['active_fields'],{'J':6.+change})
            self.assertEqual(history.proposals(self.state)[-1]['review_status'],'proposed')
            app.switch_page('production_page.py').run()
            self.assertFalse(app.exception,list(app.exception))
            editor=next(table.value for table in app.dataframe if table.key and table.key.startswith('_field_editor_'))
            self.assertTrue(editor.loc['J','Apply'])
            self.assertAlmostEqual(editor.loc['J','Change'],change)
            figures=[json.loads(item.proto.spec) for item in app.get('plotly_chart')]
            bridge=next(figure['layout']['meta'] for figure in figures if 'review_steps' in figure.get('layout',{}).get('meta',{}))
            self.assertAlmostEqual(bridge['selected_mcm_d'],change)
            self.assertTrue(any(ui.FIELD_SCENARIO_LABEL+' **'+ui.analytical_number(14.5+change)+' mcm/d**'
                in item.value for item in app.markdown))
            app.switch_page('fields_page.py').run()
            next(widget for widget in app.selectbox if widget.label=='Field').select('J').run()
            self.assertFalse(app.exception,list(app.exception))
            figure=json.loads(app.get('plotly_chart')[0].proto.spec)
            self.assertEqual(figure['layout']['meta']['selected_forecast_mcm_d'],6.+change)
            self.assertAlmostEqual(next(widget.value for widget in app.number_input if widget.label=='Signed adjustment (mcm/d)'),change)
            self.assertEqual(next(trace for trace in figure['data'] if trace['name']=='Workbook forecast')['y'][0],6.)
            app.switch_page('reviews_page.py').run()
            before=deepcopy(model)
            with patch('norway.ui_session.reopen_scenario',side_effect=ValueError('Source workbook changed')):
                next(button for button in app.button if button.label=='Load imported scenario').click().run()
            self.assertTrue(app.error)
            self.assertEqual(model,before)
            app.switch_page('production_page.py').run()
            next(button for button in app.button if button.label=='Reset').click().run()
            app.switch_page('fields_page.py').run()
            self.assertFalse(model['active_fields'])
            self.assertFalse(any(trace['name']=='Selected adjusted forecast' for trace in json.loads(app.get('plotly_chart')[0].proto.spec)['data']))
            app.switch_page('reviews_page.py').run()
            next(button for button in app.button if button.label=='Export analysis for ChatGPT').click().run()
            self.assertFalse(app.exception,list(app.exception))
            exported=json.loads(app.session_state['prepared_bundle']['payload'])
            self.assertEqual(exported['adjustment_import_template'],history.field_import_template(exported))
        self.assertEqual(workbook_hashes,{role:digest(path) for role,path in self.paths.items()})

    def test_legacy_flows_remain_in_history_but_not_dashboard_navigation(self):
        with patch('norway.workbooks.DEFAULT_STATE',self.state), \
             patch('norway.maintenance_loading.load',side_effect=lambda state,bundle,**kw:bundle):
            bundle,hashes,_=self.load()
            identifier=history.import_feedback(self.state,bundle['run_id'],{
                'schema_version':'1.0','run_id':bundle['run_id'],
                'recommendations':[{'reason':'Imported destination scenario',
                    'changes':[{'cell':'Forecasts!AA100','after':-2.}]}]})[0]
            app=AppTest.from_file(str(ROOT/'norway/dashboard.py'),default_timeout=60)
            app.session_state['review_bundle']=bundle
            app.session_state['verified_workbook_hashes']=hashes
            app.run()
            with self.assertRaises(ValueError):
                app.switch_page('flows_page.py')
            app.switch_page('reviews_page.py').run()
            self.assertFalse(app.exception,list(app.exception))
            self.assertFalse(any(widget.label=='Saved scenario' for widget in app.selectbox))
            from norway import ui_session
            _,scenario=ui_session.reopen_scenario(self.state,identifier)
            self.assertEqual(scenario['controls']['AA'],-2.)
            self.assertEqual(history.proposals(self.state)[-1]['proposal_id'],identifier)

    def test_missing_monthly_target_retains_field_ranges_selection_and_reset(self):
        with patch('norway.workbooks.DEFAULT_STATE',self.state), \
             patch('norway.maintenance_loading.load',side_effect=lambda state,bundle,**kw:bundle):
            bundle,hashes,_=self.load()
            app=AppTest.from_file(str(ROOT/'norway/dashboard.py'),default_timeout=60)
            app.session_state['review_bundle']=bundle
            app.session_state['verified_workbook_hashes']=hashes
            app.run()
            assert not app.exception,list(app.exception)
            _,active,books=app.session_state['_review_context']
            package=active['production']['recommended_package']
            assert package['target_mcm_d'] is None
            assert any('Field ranges and selected changes remain available' in warning.value for warning in app.warning)
            editor=next(frame.value for frame in app.dataframe if 'Apply' in frame.value.columns)
            inventory={row['column']:row for row in package['inventory']}
            for column in editor.index:
                for label,side in (('Lower','down'),('Upper','up')):
                    expected,_=production_page.displayed_range(inventory[column],side)
                    if expected is not None:
                        assert editor.loc[column,label]==expected
            model=app.session_state['scenario_drafts'][app.session_state['active_draft_scope']]
            field_scenarios.editor_changes(model,['J'],{0:{'Apply':True,'Change':.01}})
            assert field_scenarios.update(model,active,books,field_scenarios.catalogue(active['production']['candidates']))
            app.run()
            assert not app.exception,list(app.exception)
            figures=[json.loads(item.proto.spec) for item in app.get('plotly_chart')]
            bridge=next(figure['layout']['meta'] for figure in figures if 'review_steps' in figure.get('layout',{}).get('meta',{}))
            assert bridge['target_mcm_d'] is None and bridge['residual_mcm_d'] is None
            assert bridge['selected_mcm_d']==pytest.approx(.01)
            next(button for button in app.button if button.label=='Reset').click().run()
            assert not app.exception,list(app.exception)
            assert model['simulation']['gassco_change_mcm_d']==0.

    def test_preview_apply_signed_values_alternative_navigation_and_reset(self):
        with patch('norway.workbooks.DEFAULT_STATE',self.state), \
             patch('norway.maintenance_loading.load',side_effect=lambda state,bundle,**kw:bundle):
            bundle,hashes,_=self.load()
            bundle['sources']['production']['registered_at']='2026-10-01T00:00:00+00:00'
            app=AppTest.from_file(str(ROOT/'norway/dashboard.py'),default_timeout=60)
            app.session_state['review_bundle']=bundle
            app.session_state['verified_workbook_hashes']=hashes
            app.run()
            scope=app.session_state['active_draft_scope']
            model=app.session_state['scenario_drafts'][scope]
            app.switch_page('fields_page.py').run()
            next(w for w in app.selectbox if w.label=='Field').select('J').run()
            assert not app.exception,list(app.exception)
            assert len(app.get('plotly_chart'))==1
            base=6.
            for change in (.123456789,-.2,0.):
                before=deepcopy(model['simulation'])
                selected=deepcopy(model['active_fields'])
                next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').set_value(change).run()
                assert next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').proto.format=='%.16g'
                assert model['simulation']==before and model['active_fields']==selected
                assert any('Preview · not applied' in c.value for c in app.caption)
                figure=json.loads(app.get('plotly_chart')[0].proto.spec)
                assert figure['layout']['meta']['selected_forecast_mcm_d']==selected.get('J')
                next(b for b in app.button if b.label=='Apply field change').click().run()
                assert not app.exception,list(app.exception)
                assert model['active_fields']['J']==base+change
                assert next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').value==change
                assert model['simulation']['gassco_change_mcm_d']==pytest.approx(change)
                figure=json.loads(app.get('plotly_chart')[0].proto.spec)
                assert figure['layout']['meta']['selected_forecast_mcm_d']==base+change
                assert next(t for t in figure['data'] if t['name']=='Workbook forecast')['y'][0]==base
                assert any('Applied '+ui.analytical_number(change,True) in c.value for c in app.caption)
            # Invalid preview must retain the whole last valid national scenario.
            before=deepcopy(model['simulation'])
            next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').set_value(-100.).run()
            next(b for b in app.button if b.label=='Apply field change').click().run()
            assert app.error and model['simulation']==before
            # Existing bounded alternatives still use the authoritative endpoint.
            alternative=next(w for w in app.selectbox if w.label=='Field alternative')
            assert 'Upper bound' in alternative.options
            alternative.select('Upper bound').run()
            endpoint=next(f for f in app.session_state['_review_context'][1]['production']['field_registry'] if f['column']=='J')['case_review']['decision']['adjustment_ranges']['up']['scenario_endpoint_mcm_d']
            next(b for b in app.button if b.label=='Apply field change').click().run()
            assert not app.exception,list(app.exception)
            assert model['active_fields']['J']==endpoint
            assert next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').proto.format=='%.3g'
            app.switch_page('production_page.py').run()
            assert not app.exception,list(app.exception)
            assert model['active_fields']['J']==endpoint
            figures=[json.loads(item.proto.spec) for item in app.get('plotly_chart')]
            bridge=next(f['layout']['meta'] for f in figures if 'review_steps' in f.get('layout',{}).get('meta',{}))
            assert bridge['selected_mcm_d']==pytest.approx(model['simulation']['gassco_change_mcm_d'])
            # This fixture has no maintenance outlook. Keep its gap unavailable,
            # rather than manufacturing a zero target to reconcile the editor.
            assert bridge['target_mcm_d'] is None and bridge['residual_mcm_d'] is None
            next(b for b in app.button if b.label=='Reset').click().run()
            app.switch_page('fields_page.py').run()
            assert not app.exception,list(app.exception)
            assert not model['active_fields']
            assert not any(t['name']=='Selected adjusted forecast' for t in json.loads(app.get('plotly_chart')[0].proto.spec)['data'])


def test_fields_apply_updates_accepted_national_forecast_and_bridge():
    path=ROOT/'outputs/norway_review/forecast-repair_20261109-01/prepared.json'
    if not path.is_file():
        pytest.skip('Private accepted November replay unavailable')
    app=AppTest.from_file(str(ROOT/'norway/tests/production_ui_replay.py'),default_timeout=90).run()
    assert not app.exception,list(app.exception)
    def figures():
        return [json.loads(item.proto.spec) for item in app.get('plotly_chart')]
    original=next(f['layout']['meta'] for f in figures() if 'review_steps' in f.get('layout',{}).get('meta',{}))
    bundle=app.session_state['review_bundle']
    field=next(f for f in bundle['production']['field_registry'] if f['field'].casefold()=='duva')
    for change in (.01,-.01,0.):
        app.switch_page('../fields_page.py').run()
        next(w for w in app.selectbox if w.label=='Field').select(field['column']).run()
        next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').set_value(change).run()
        next(b for b in app.button if b.label=='Apply field change').click().run()
        assert not app.exception,list(app.exception)
        assert next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').value==change
        app.switch_page('../production_page.py').run()
        assert not app.exception,list(app.exception)
        bridge=next(f['layout']['meta'] for f in figures() if 'review_steps' in f.get('layout',{}).get('meta',{}))
        production=next(f['layout']['meta'] for f in figures() if 'adjusted_forecast_mcm_d' in f.get('layout',{}).get('meta',{}))
        assert bridge['selected_mcm_d']==pytest.approx(change,abs=1e-10)
        # No notice capture exists for this replay's cutoff, so the target stays
        # unavailable rather than being reconciled from selected field changes.
        assert original['target_mcm_d'] is None
        assert bridge['target_mcm_d'] is None
        assert bridge['conditional_outlook_mcm_d'] is None
        assert bridge['residual_mcm_d'] is None
        assert production['adjusted_forecast_mcm_d']==pytest.approx(bundle['production']['diagnostics']['forecast_mcm_d']+change)


def test_automatic_display_retains_precision_and_fields_maintenance_controls():
    path=ROOT/'outputs/norway_review/forecast-repair_20261109-01/prepared.json'
    if not path.is_file():
        pytest.skip('Private accepted November replay unavailable')
    app=AppTest.from_file(str(ROOT/'norway/tests/production_ui_replay.py'),default_timeout=90).run()
    app.switch_page('../fields_page.py').run()
    bundle=app.session_state['_review_context'][1]
    field=next(f for f in bundle['production']['field_registry'] if f['field'].casefold()=='duva')
    next(w for w in app.selectbox if w.label=='Field').select(field['column']).run()
    assert not app.exception,list(app.exception)
    number=next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)')
    assert number.proto.format=='%.3g'
    automatic=number.value
    assert automatic!=float(format(automatic,'.3g'))
    figures=lambda:[json.loads(item.proto.spec) for item in app.get('plotly_chart')]
    original=figures()[0]['layout']['meta']
    assert original['selected_forecast_mcm_d'] is None
    scope=app.session_state['active_draft_scope']
    model=app.session_state['scenario_drafts'][scope]
    before=deepcopy(model['simulation'])
    app.run()  # An ordinary rerun must not parse the compact display value.
    assert next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').value==automatic
    assert model['simulation']==before
    next(b for b in app.button if b.label=='Apply field change').click().run()
    assert not app.exception,list(app.exception)
    assert model['active_fields'][field['column']]==field['cached_mcm_d']+automatic
    assert next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').value==automatic
    assert next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').proto.format=='%.3g'
    # Maintenance disclosure changes placement only; its existing explicit retry
    # still calls the replay provider boundary once, never on page visits/reruns.
    assert not app.get('popover')
    from norway import maintenance_loading
    assert any(button.label=='Retry maintenance forecast' for button in app.button)==bool(maintenance_loading.missing(app.session_state['review_bundle']))
    notice=maintenance_loading.coverage_notice(app.session_state['review_bundle'])
    assert notice
    assert any(notice==caption.value for caption in app.caption)
    assert '_replay_maintenance_refreshes' not in app.session_state
    assert '_replay_actuals_refreshes' not in app.session_state
    active=deepcopy(model['active_fields'])
    with patch('norway.maintenance_loading.missing',return_value=['known event details']):
        app.run()
        assert any(b.label=='Retry maintenance forecast' for b in app.button)
        next(b for b in app.button if b.label=='Retry maintenance forecast').click().run()
    assert app.session_state['_replay_maintenance_refreshes']==1
    assert model['active_fields']==active
    next(b for b in app.button if b.label=='Settings').click().run()
    assert not app.exception,list(app.exception)
