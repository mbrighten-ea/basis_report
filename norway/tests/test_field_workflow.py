"""Manual field choices reuse the authoritative simulator and retained evidence."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from norway import candidates, field_evidence, field_scenarios as scenarios, history, profiles, ui
from norway.tests.test_candidates import fixture, maintenance_fixture
from norway.tests import test_workbook_refresh as workbook_tests
from norway.workbooks import ROOT


def field_edit(app, field, updates):
    """AppTest has no data-editor setter; send its documented committed state."""
    if not any(table.key and table.key.startswith('_field_editor_') and field in list(table.value['Field']) for table in app.dataframe):
        next(w for w in app.checkbox if w.label=='Show all eligible fields').check().run(timeout=60)
    table = next(table for table in app.dataframe if table.key and table.key.startswith('_field_editor_')
        and field in list(table.value['Field']))
    updates={('Apply' if k=='Include' else 'Change' if k=='Your adjustment (mcm/d)' else k):v for k,v in updates.items()}
    position = list(table.value['Field']).index(field)
    state = json.loads(json.dumps(app.session_state[table.key]))
    state['edited_rows'] = {int(row):dict(values) for row,values in state.get('edited_rows',{}).items()}
    state.setdefault('edited_rows',{}).setdefault(position,{}).update(updates)
    app.session_state[table.key] = state
    return app.run(timeout=60)


def model_for(f):
    for field in f[1]:
        field.setdefault('profile_diagnostics',profiles.inspect(f[0],100,field,'2026-10-15'))
    options = scenarios.catalogue(candidates.generate(f[0],100,f[2],f[1],f[3],{'difference_from_workbook_mcm_d':4.}))
    bundle = {'registration_id':'fixture','run_id':'fixture','reporting_month':'2026-10','requested_as_of':'2026-10-15',
        'validation':{'production_row':100},'production':{'diagnostics':f[2],'field_registry':f[1],
        'field_reviews':[x['case_review'] for x in f[1]],'candidates':list(options.values()),'field_method':{'id':'case-based'}},'maintenance':f[3]}
    model = {}
    scenarios.prepare(model,options)
    return model,bundle,{'production':f[0]},options


class FieldScenarioTests(unittest.TestCase):
    def setUp(self):
        scenarios.field_simulation.clear()

    def test_defaults_toggle_manual_values_joint_simulation_and_reset(self):
        model,bundle,books,options = model_for(fixture(values=(6.,6.)))
        self.assertTrue(scenarios.update(model,bundle,books,options))
        self.assertEqual(model['simulation']['gassco_mcm_d'],bundle['production']['diagnostics']['forecast_mcm_d'])
        self.assertEqual(model['simulation']['gassco_change_mcm_d'],0.)
        scenarios.editor_changes(model,['J','K'],{0:{'Include':True}})
        self.assertTrue(scenarios.update(model,bundle,books,options))
        suggested = model['field_choices']['J']['forecast']
        self.assertEqual(model['active_fields']['J'],suggested)
        target = 6.123456789
        scenarios.editor_changes(model,['J','K'],{0:{'My forecast':target},1:{'Include':True}})
        self.assertTrue(scenarios.update(model,bundle,books,options))
        simulation = model['simulation']
        self.assertEqual(simulation['changes'],[])
        self.assertEqual(len(simulation['net_field_overrides']),2)
        self.assertAlmostEqual(simulation['field_assumptions'][0]['change_mcm_d'],target-6.,places=12)
        self.assertAlmostEqual(simulation['gassco_change_mcm_d'],target-6.+model['field_choices']['K']['forecast']-6.,places=12)
        scenarios.editor_changes(model,['J','K'],{0:{'Include':False}})
        self.assertTrue(scenarios.update(model,bundle,books,options))
        self.assertNotIn('J',model['active_fields'])
        scenarios.editor_changes(model,['J','K'],{0:{'Include':True}})
        self.assertTrue(scenarios.update(model,bundle,books,options))
        self.assertEqual(model['active_fields']['J'],target)
        scenarios.reset(model,bundle,options)
        self.assertFalse(any(choice['include'] for choice in model['field_choices'].values()))
        self.assertEqual(model['field_choices']['J']['forecast'],suggested)
        self.assertEqual(model['simulation']['gassco_change_mcm_d'],0.)

    def test_invalid_input_retains_whole_last_valid_scenario_without_clamping(self):
        model,bundle,books,options = model_for(fixture(values=(6.,6.)))
        model['field_choices']['J']['include'] = True
        self.assertTrue(scenarios.update(model,bundle,books,options))
        before = deepcopy(model['simulation'])
        for value in (-1.,None,float('nan'),float('inf')):
            with self.subTest(value=value):
                model['field_choices']['K'].update(include=True,forecast=value)
                self.assertFalse(scenarios.update(model,bundle,books,options))
                self.assertEqual(model['simulation'],before)
                self.assertIn('synthetic field 1',model['field_error'].lower())
        model['field_choices']['K'].update(include=False)
        self.assertTrue(scenarios.update(model,bundle,books,options))

    def test_joint_capacity_check_preserves_last_valid_combination(self):
        f = fixture(values=(6.,6.))
        model,bundle,books,options = model_for(f)
        for field in bundle['production']['field_registry']:
            field['shared_facility_capacity']=[{'asset':'Verified shared test facility','verified':True,
                'evidence':'Synthetic metered capacity','month':'2026-10','unit':'mcm/d','rate_basis':'monthly_average',
                'effective_capacity_mcm_d':12.5,'expected_throughput_mcm_d':12.,'field_response_mcm_d_per_mcm_d':1.}]
        model['field_choices']['J'].update(include=True,forecast=6.3)
        self.assertTrue(scenarios.update(model,bundle,books,options))
        before = deepcopy(model['simulation'])
        model['field_choices']['K'].update(include=True,forecast=6.3)
        self.assertFalse(scenarios.update(model,bundle,books,options))
        self.assertIn('shared-facility',model['field_error'])
        self.assertEqual(model['simulation'],before)

    def test_maintenance_control_and_legacy_saved_scenario_restore(self):
        model,bundle,books,options = model_for(maintenance_fixture())
        model['field_choices']['J'].update(include=True,forecast=6.3)
        self.assertTrue(scenarios.update(model,bundle,books,options))
        saved = deepcopy(model['simulation'])
        self.assertEqual(saved['changes'],[])
        self.assertTrue(options['J']['excel_mapping']['verified'])
        self.assertAlmostEqual(saved['predicted_cells']['Production mcm_d!J100'],6.3)
        saved.pop('field_assumptions')
        saved['changes']=[{'cell':'Production mcm_d!Q100','after':1.7}]  # Explicit legacy control record.
        restored = {'simulation':saved}
        scenarios.restore_choices(restored,bundle,options)
        self.assertTrue(scenarios.update(restored,bundle,books,options))
        self.assertEqual(restored['active_fields'],{'J':6.3})
        self.assertNotIn('field_assumptions',saved,'Reading a legacy record must not rewrite it')

    def test_missing_excel_input_does_not_block_verified_net_field_scenario(self):
        f = fixture(values=(6.,7.))
        f[1][1].pop('sensitivity_mcm_d_per_unit',None)
        f[1][1]['eligible_for_sensitivity'] = False
        f[0]['sheets']['Production mcm_d']['K100']['fill'] = {}
        model,bundle,books,options = model_for(f)
        self.assertIn('K',options)
        self.assertTrue(scenarios.executable(options['K']))
        self.assertFalse(options['K']['excel_mapping']['verified'])
        model['field_choices']['K'].update(include=True,forecast=6.7)
        self.assertTrue(scenarios.update(model,bundle,books,options))
        self.assertAlmostEqual(model['simulation']['gassco_change_mcm_d'],-.3)
        self.assertEqual(model['simulation']['changes'],[])
        # Scope failure still blocks a numerically valid edit.
        field=bundle['production']['field_registry'][1]
        field['case_review']['generated_evidence']['source']['duplicate_mapping']=True
        self.assertFalse(scenarios.update(model,bundle,books,options))
        self.assertIn('multiple',model['field_error'])

    def test_rule_evidence_charts_and_exact_sizing_inputs(self):
        for f in (fixture(values=(6.,)),fixture(values=(8.9,)),maintenance_fixture()):
            _,bundle,_,options=model_for(f)
            field=bundle['production']['field_registry'][0]
            chart=field_evidence.monthly_chart(field,'2026-10',field['case_review'],6.1)
            traces={t.name:t for t in chart.data}
            self.assertIn('Workbook forecast',traces)
            active=traces['Selected adjusted forecast']
            self.assertEqual(active.y[next(i for i,m in enumerate(active.x) if str(m)[:7]=='2026-10')],6.1)
            self.assertIsNotNone(field_evidence.supporting_chart(field['case_review']))


    def test_adjusted_rule_inputs_do_not_masquerade_as_realised_production(self):
        _,bundle,_,_=model_for(fixture(values=(8.9,)))
        field=bundle['production']['field_registry'][0]
        record=deepcopy(field['case_review'])
        for ref in record['generated_evidence']['operating']['references']: ref['value_mcm_d']-=2.
        chart=field_evidence.monthly_chart(field,'2026-10',record)
        actual=next(t for t in chart.data if t.name=='Reported actuals')
        source={p['month']:p['observed_mcm_d'] for p in field['profile_diagnostics']['history']}
        for month,value in zip(actual.x,actual.y): self.assertEqual(value,source[str(month)[:7]])


    def test_no_unique_operating_case_does_not_invent_a_midpoint(self):
        f=fixture(values=(6.,)); _,bundle,_,options=model_for(f)
        # Retain the reproduced baseline rather than inventing a midpoint or
        # treating optional balancing references as an independent correction.
        self.assertEqual(options['J']['field_evaluations'][0]['proposed_output_mcm_d'],6.)
        record=bundle['production']['field_registry'][0]['case_review']
        self.assertTrue(record['decision']['cases'])
        self.assertEqual(record['decision']['status'],'No change supported')
        self.assertEqual(record['decision']['suggested_change_mcm_d'],0.)


    def test_contradicted_control_is_not_explained_as_an_analytical_boundary(self):
        f=fixture(); f[1][0]['verified_operating_limits']={'maximum_mcm_d':6.,'evidence':'Synthetic binding limit'}
        model,bundle,books,options=model_for(f)
        model['field_choices']['J'].update(include=True,forecast=6.1)
        self.assertFalse(scenarios.update(model,bundle,books,options))
        self.assertEqual(model['simulation']['gassco_change_mcm_d'],0.)



class FieldWorkflowAppTests(unittest.TestCase):
    setUp = workbook_tests.WorkbookRefreshTests.setUp
    write = workbook_tests.WorkbookRefreshTests.write
    load = workbook_tests.WorkbookRefreshTests.load

    def test_editor_navigation_invalid_values_save_reset_and_cache_reuse(self):
        with patch('norway.workbooks.DEFAULT_STATE',self.state), \
             patch('norway.maintenance_loading.load',side_effect=lambda state,bundle,**kw:bundle):
            bundle,hashes,_ = self.load()
            # Fabricated fixture vintage predates the synthetic review cutoff.
            bundle['sources']['production']['registered_at'] = '2026-10-01T00:00:00+00:00'
            app = AppTest.from_file(str(ROOT/'norway/dashboard.py'))
            app.session_state['review_bundle'] = bundle
            app.session_state['verified_workbook_hashes'] = hashes
            app.run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            self.assertFalse(any(box.label=='Assumption to test' for box in app.selectbox))
            next(w for w in app.checkbox if w.label=='Show all eligible fields').check().run(timeout=60)
            table = next(table for table in app.dataframe if table.key and table.key.startswith('_field_editor_'))
            field, column = table.value.iloc[0]['Field'],table.value.index[0]
            original = table.value.iloc[0]['Workbook']
            suggested = original+table.value.iloc[0]['Change']
            self.assertFalse(table.value['Apply'].any())
            with patch('norway.workbooks.parse',side_effect=AssertionError('Interaction parsed Excel')), \
                 patch('norway.ui_session.ingest',side_effect=AssertionError('Interaction registered sources')), \
                 patch('norway.candidates.generate',side_effect=AssertionError('Interaction rebuilt candidates')), \
                 patch('norway.maintenance_forecast.assessment',side_effect=AssertionError('Interaction recalculated maintenance')), \
                 patch('norway.profiles.inspect',side_effect=AssertionError('Interaction rebuilt field history')), \
                 patch('norway.sources.connection',side_effect=AssertionError('Interaction requested data')):
                field_edit(app,field,{'Include':True})
                self.assertFalse(app.exception,list(app.exception))
                scope = app.session_state['active_draft_scope']
                model = app.session_state['scenario_drafts'][scope]
                self.assertEqual(model['active_fields'][column],suggested)
                target = original+.123456789
                field_edit(app,field,{'Your adjustment (mcm/d)':target-original})
                self.assertEqual(model['active_fields'][column],target)
                before = deepcopy(model['simulation'])
                field_edit(app,field,{'Your adjustment (mcm/d)':-original-1.})
                self.assertEqual(model['simulation'],before)
                self.assertTrue(any('Last valid whole scenario' in error.value for error in app.error))
                self.assertTrue(next(button for button in app.button if button.label=='Save draft').disabled)
                field_edit(app,field,{'Your adjustment (mcm/d)':target-original})
                field_edit(app,field,{'Include':False})
                self.assertEqual(model['simulation']['gassco_change_mcm_d'],0.)
                field_edit(app,field,{'Include':True})
                self.assertEqual(model['active_fields'][column],target)
            app.session_state['inspection_column'] = column
            app.session_state['_inspect_field'] = column
            app.switch_page('fields_page.py').run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            self.assertEqual(next(box for box in app.selectbox if box.label=='Field').value,column)
            self.assertEqual(model['active_fields'][column],target)
            figure = json.loads(app.get('plotly_chart')[0].proto.spec)
            trace=next(t for t in figure['data'] if t['name']=='Selected adjusted forecast')
            self.assertAlmostEqual(trace['y'][next(i for i,m in enumerate(trace['x']) if str(m)[:7]=='2026-10')],target)
            app.switch_page('production_page.py').run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            self.assertEqual(model['active_fields'][column],target)
            other = next(field['column'] for field in bundle['production']['field_registry'] if field['column']!=column)
            app.switch_page('fields_page.py').run(timeout=60)
            next(box for box in app.selectbox if box.label=='Field').select(other).run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            self.assertEqual(model['active_fields'][column],target)
            figure = json.loads(app.get('plotly_chart')[0].proto.spec)
            self.assertFalse(any(trace['name']=='Selected adjusted forecast' for trace in figure['data']))
            app.switch_page('production_page.py').run(timeout=60)
            next(button for button in app.button if button.label=='Save draft').click().run(timeout=60)
            saved = history.proposals(self.state)[-1]
            self.assertEqual(saved['field_assumptions'][0]['forecast_mcm_d'],target)
            self.assertEqual(saved['field_assumptions'][0]['change_mcm_d'],target-original)
            next(button for button in app.button if button.label=='Reset').click().run(timeout=60)
            self.assertFalse(any(choice['include'] for choice in model['field_choices'].values()))
            self.assertEqual(model['simulation']['gassco_change_mcm_d'],0.)
            self.assertFalse(app.exception,list(app.exception))

    def test_replacement_resets_selected_fields_and_refreshes_profile_contents(self):
        with patch('norway.workbooks.DEFAULT_STATE',self.state), \
             patch('norway.maintenance_loading.load',side_effect=lambda state,bundle,**kw:bundle):
            bundle,hashes,_ = self.load()
            bundle['sources']['production']['registered_at']='2026-10-01T00:00:00+00:00'
            app = AppTest.from_file(str(ROOT/'norway/dashboard.py'))
            app.session_state['review_bundle']=bundle
            app.session_state['verified_workbook_hashes']=hashes
            app.run(timeout=60)
            field_edit(app,'Synthetic Field 0',{'Include':True,'Your adjustment (mcm/d)':.1})
            old_scope=app.session_state['active_draft_scope']
            old_model=app.session_state['scenario_drafts'][old_scope]
            self.assertEqual(old_model['active_fields']['J'],6.1)
            app.switch_page('fields_page.py').run(timeout=60)
            next(box for box in app.selectbox if box.label=='Field').select('J').run(timeout=60)
            before=json.loads(app.get('plotly_chart')[0].proto.spec)
            trace=next(t for t in before['data'] if t['name']=='Workbook forecast')
            self.assertEqual(trace['y'][next(i for i,m in enumerate(trace['x']) if str(m)[:7]=='2026-10')],6.)
            self.books=workbook_tests.fixture(field=7.,last=22)
            self.write(('production',))
            app.switch_page('production_page.py').run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            self.assertEqual(app.session_state['active_draft_scope'],old_scope)
            self.assertEqual(app.session_state['scenario_drafts'][old_scope]['active_fields']['J'],6.1)
            next(x for x in app.button if x.label=='Settings').click().run(timeout=60)
            next(x for x in app.button if x.label=='Reload forecast').click().run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            self.assertIn(old_scope,app.session_state['scenario_drafts'])
            self.assertEqual(app.session_state['scenario_drafts'][old_scope]['field_choices']['J']['forecast'],6.1)
            model=app.session_state['scenario_drafts'][app.session_state['active_draft_scope']]
            self.assertFalse(model['active_fields'])
            self.assertEqual(model['simulation']['gassco_change_mcm_d'],0.)
            app.switch_page('fields_page.py').run(timeout=60)
            next(box for box in app.selectbox if box.label=='Field').select('J').run(timeout=60)
            after=json.loads(app.get('plotly_chart')[0].proto.spec)
            trace=next(t for t in after['data'] if t['name']=='Workbook forecast')
            self.assertEqual(trace['y'][next(i for i,m in enumerate(trace['x']) if str(m)[:7]=='2026-10')],7.)
            self.assertFalse(any(trace['name']=='Selected adjusted forecast' for trace in after['data']))
            self.assertFalse(app.exception,list(app.exception))


if __name__=='__main__':
    unittest.main()
