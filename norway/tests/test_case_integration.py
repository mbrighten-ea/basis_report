"""Frozen workbook cases and method/UI invariants; no active review writes."""
from report_outputs import temporary_directory
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
import time
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from norway import field_case_adapter, field_construction, field_scenarios, flows, maintenance, review, review_methods, ui, ui_session
from norway.experiments.compare_cases import AUDITED_SHA, saved_context
from norway.workbooks import DEFAULT_STATE, ROOT, digest, opened


class FrozenCaseIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.legacy=saved_context()
        if cls.legacy['sources']['production']['sha256']!=AUDITED_SHA:
            raise unittest.SkipTest('Audited production snapshot is not the selected saved context')
        with opened(DEFAULT_STATE,cls.legacy['registration_id']) as (record,books):
            cls.record=record; cls.books=books
            cls.before={r:digest(ROOT/'excel_files'/s['name']) for r,s in record['sources'].items()}
            with patch('norway.sources.connection',side_effect=AssertionError('Frozen case requested live data')):
                start=time.perf_counter()
                cls.case=field_scenarios.method_bundle(cls.legacy,books,'case-based')
                cls.cold=time.perf_counter()-start
                start=time.perf_counter()
                field_scenarios.method_bundle(cls.legacy,books,'case-based')
                cls.warm=time.perf_counter()-start
        cls.records={r['column']:r for r in cls.case['production']['field_reviews']}

    @classmethod
    def tearDownClass(cls):
        assert cls.before=={r:digest(ROOT/'excel_files'/s['name']) for r,s in cls.record['sources'].items()}

    def test_frozen_Aasta_and_nonnamed_case_no_answer_overrides(self):
        a=self.records['AC']
        self.assertEqual(a['decision']['suggested_change_mcm_d'],0.)
        self.assertEqual(a['generated_evidence']['construction']['explicit_deduction']['effective_deduction_mcm_d'],0.)
        self.assertTrue(all(t['slope_mcm_d_per_month']<0 for t in a['generated_evidence']['operating']['trends'].values() if t))
        self.assertNotAlmostEqual(a['decision']['suggested_forecast_mcm_d'],20.037772,places=3)

    def test_frozen_Heidrun_current_and_other_month_fallback(self):
        c=self.records['AQ']['generated_evidence']['construction']
        self.assertEqual(c['active_maintenance_branch'],'current source')
        self.assertAlmostEqual(c['explicit_deduction']['effective_deduction_mcm_d'],1.4784946236559133)
        fallback=next(d for d in maintenance.field_deductions(self.books['production'],477,'2027-10') if d['column']=='AQ')
        f=next(f for f in self.case['production']['field_registry'] if f['column']=='AQ')
        actual=field_construction.construction(self.books['production'],477,f,fallback,{'trace':{}})
        self.assertEqual(actual['active_maintenance_branch'],'historical fallback')

    def test_frozen_Halten_repair_manual_once_and_executable(self):
        r=self.records['GK']; d=r['decision']
        self.assertAlmostEqual(d['suggested_forecast_mcm_d'],8.746359920260412,places=9)
        self.assertAlmostEqual(d['suggested_change_mcm_d'],1.7433391095008037,places=9)
        self.assertEqual(r['generated_evidence']['construction']['existing_manual_mcm_d'],5.)
        self.assertEqual(d['execution_status'],'Conditional net field scenario')

    def test_frozen_additions_offsets_and_existing_manuals(self):
        ormen=self.records['BI']['generated_evidence']['construction']['explicit_deduction']
        self.assertAlmostEqual(ormen['manual_offset_mcm_d'],-4.)
        self.assertEqual(self.records['BL']['generated_evidence']['construction']['existing_manual_mcm_d'],-2.)
        for col,manual in [('FU',2.5),('DW',2.),('CV',.5)]:
            self.assertEqual(self.records[col]['generated_evidence']['construction']['existing_manual_mcm_d'],manual)
            self.assertNotEqual(self.records[col]['decision']['suggested_change_mcm_d'],manual)

    def test_frozen_scope_coverage_and_nonpipeline_components(self):
        self.assertEqual(len(self.records),133)
        self.assertIn('GD',self.records); self.assertIn('GE',self.records)
        self.assertEqual(self.records['GD']['generated_evidence']['pipeline_coefficient'],0)
        self.assertEqual(self.records['EB']['generated_evidence']['pipeline_coefficient'],-1)
        for col in ('AI','GR','GS','GT','GN','FE'):
            self.assertIsNone(self.records[col]['decision']['suggested_change_mcm_d'],col)
        self.assertTrue(self.records['GN']['generated_evidence']['source']['scope'])
        coverage=self.case['production']['source_coverage']
        self.assertEqual(coverage['month'],'2026-08')
        self.assertAlmostEqual(coverage['raw_sum_mcm_d'],341.64393548387096)
        self.assertAlmostEqual(coverage['workbook_minus_raw_mcm_d'],-3.3822580645161)

    def test_frozen_annual_helper_retained_with_day_weighted_diagnostic(self):
        annual=self.records['L']['generated_evidence']['construction']['annual_diagnostics']
        self.assertTrue(annual)
        self.assertAlmostEqual(annual[0]['difference_bcm'],.01425732971654,places=9)
        self.assertFalse(annual[0]['source_repaired'])

    def test_every_component_has_three_layers_and_a_reproducible_path(self):
        for r in self.records.values():
            self.assertIn('curated_context',r); self.assertIn('generated_evidence',r); self.assertIn('decision',r)
            self.assertTrue(r['decision']['reason'])
            self.assertIn('reproduction',r['generated_evidence']['construction'])
            if not r['generated_evidence']['construction']['reproduction']['verified']:
                self.assertIsNone(r['decision']['suggested_change_mcm_d'])
                self.assertIsNone(r['decision']['suggested_change_mcm_d'])
                self.assertTrue(r['decision'].get('scenario_range') or r['decision'].get('scenario_blockers') or r['decision']['execution_status'].startswith('No numeric'))

    def test_residual_field_order_and_offline_replay_invariance(self):
        legacy=deepcopy(self.legacy)
        legacy['production']['diagnostics']['observed_discrepancy_mcm_d']=-100.
        legacy['production']['conditional_forecast']['difference_from_workbook_mcm_d']=-100.
        legacy['production']['field_registry'].reverse()
        with patch('norway.sources.connection',side_effect=AssertionError('Replay requested data')):
            repeat=review_methods.activate(legacy,self.books,'case-based')
        a={r['column']:r['decision'] for r in self.case['production']['field_reviews']}
        b={r['column']:r['decision'] for r in repeat['production']['field_reviews']}
        self.assertEqual(a,b)

    def test_joint_simulation_and_method_specific_drafts(self):
        options=field_scenarios.catalogue(self.case['production']['candidates'])
        model={}; field_scenarios.prepare(model,options)
        self.assertFalse(any(c['include'] for c in model['field_choices'].values()))
        self.assertEqual(model['field_choices']['FU']['forecast'],next(f['cached_mcm_d'] for f in self.case['production']['field_registry'] if f['column']=='FU'))
        self.assertEqual(options['FU']['field_evaluations'][0]['proposed_output_mcm_d'],model['field_choices']['FU']['forecast'],
            'The reproduced workbook is retained independently of its optional balancing scenarios')
        self.assertEqual(options['FU']['field_evaluations'][0]['field_change_mcm_d'],0.)
        model['field_choices']['GK']['include']=True
        result=field_scenarios.simulate_choices(self.case,self.books,model['field_choices'],options)
        self.assertAlmostEqual(result['gassco_change_mcm_d'],1.7433391095008037,places=9)
        self.assertEqual(result['method_identity']['id'],'case-based')
        with patch('norway.ui.st.session_state',{}):
            legacy=ui.draft(self.legacy); experimental=ui.draft(self.case)
            experimental['sentinel']='retained'
            self.assertNotIn('sentinel',legacy)
            self.assertEqual(ui.draft(self.case)['sentinel'],'retained')
            self.assertIsNot(ui.forecast_draft(self.legacy),ui.forecast_draft(self.case))

    def test_compact_export_is_same_method_and_all_components(self):
        exported=review.compact_bundle(self.case)
        self.assertEqual(review_methods.selected(exported),'case-based')
        self.assertNotIn('_legacy_review_bundle',exported)
        self.assertEqual(exported['production']['field_reviews'],self.case['production']['field_reviews'])
        with self.assertRaisesRegex(ValueError,'retired'): review_methods.activate(self.case,self.books,'legacy')

    def test_51_current_flow_cases_are_unchanged(self):
        result=flows.benchmark(self.books['flows'])
        self.assertEqual(len(result),51)
        self.assertTrue(all(r['verified'] for r in result))

    def test_AppTest_session_scenario_navigation_chart_untick_retick_and_export(self):
        @contextmanager
        def cached_opened(*args,**kwargs): yield self.record,self.books
        def current(*args,**kwargs):
            return self.case,{r:s['sha256'] for r,s in self.record['sources'].items()},None,False
        def edit(app,col,updates):
            next(w for w in app.checkbox if w.label=='Show all eligible fields').check().run(timeout=90)
            table=next(t for t in app.dataframe if t.key and t.key.startswith('_field_editor_') and col in t.value.index)
            if 'My forecast' in updates:
                updates=dict(updates)
                updates['Your adjustment (mcm/d)']=updates.pop('My forecast')-table.value.loc[col,'Workbook']
            updates={('Apply' if k=='Include' else 'Change' if k=='Your adjustment (mcm/d)' else k):v for k,v in updates.items()}
            position=table.value.index.tolist().index(col)
            state=dict(app.session_state[table.key]); edited={int(k):dict(v) for k,v in state.get('edited_rows',{}).items()}
            edited.setdefault(position,{}).update(updates)
            app.session_state[table.key]={'edited_rows':edited,'added_rows':[],'deleted_rows':[]}
            app.run(timeout=90)
            self.assertFalse(app.exception,list(app.exception))
        with patch('norway.ui_session.current_workbooks',side_effect=current), \
             patch('norway.dashboard.opened',cached_opened), \
             patch('norway.maintenance_loading.ensure',side_effect=lambda state,bundle,*args,**kw:bundle), \
             patch('norway.workbooks.parse',side_effect=AssertionError('UI reparsed Excel')), \
             patch('norway.ui_session.ingest',side_effect=AssertionError('UI registered sources')), \
             patch('norway.sources.connection',side_effect=AssertionError('UI requested external data')):
            app=AppTest.from_file(str(ROOT/'norway/dashboard.py'),default_timeout=90).run(timeout=90)
            self.assertFalse(app.exception,list(app.exception))
            model=app.session_state['scenario_drafts'][app.session_state['active_draft_scope']]
            self.assertFalse(any(c['include'] for c in model['field_choices'].values()))
            self.assertEqual(model['simulation']['gassco_change_mcm_d'],0.)
            edit(app,'GK',{'Include':True,'My forecast':8.5})
            edit(app,'FU',{'Include':True,'My forecast':3.5})
            self.assertAlmostEqual(model['active_fields']['GK'],8.5)
            self.assertAlmostEqual(model['active_fields']['FU'],3.5)
            app.switch_page('fields_page.py').run(timeout=90)
            next(s for s in app.selectbox if s.label=='Field').select('GK').run(timeout=90)
            self.assertFalse(app.exception,list(app.exception))
            self.assertFalse(app.get('data_editor'))
            charts=[json.loads(e.proto.spec) for e in app.get('plotly_chart')]
            active=next(t for fig in charts for t in fig['data'] if t.get('name')=='Selected adjusted forecast')
            self.assertIn(8.5,active['y'])
            independent=next(t for fig in charts for t in fig['data'] if t.get('name','').startswith('Suggested scenario') and 'independent' in t['name'])
            self.assertNotEqual(active['y'],independent['y'])
            # Unquantified known-event recovery withholds weak balancing cases;
            # the independent field view and selected analyst value stay visible.
            self.assertFalse(any('optional balancing' in t.get('name','') for fig in charts for t in fig['data']))
            self.assertTrue(any('independent correction' in t.get('name','') for fig in charts for t in fig['data']))
            self.assertEqual(active['line']['color'],ui.RED)
            self.assertEqual(independent['line']['color'],ui.GREEN)
            history=next(f['profile_diagnostics']['history'] for f in self.case['production']['field_registry'] if f['column']=='GK')
            original={p['month']:p['cached_mcm_d'] for p in history}
            for month,value in zip(active['x'],active['y']):
                if str(month)[:7]>'2026-10': self.assertAlmostEqual(value,original[str(month)[:7]])
            app.switch_page('maintenance_page.py').run(timeout=90)
            app.switch_page('reviews_page.py').run(timeout=90)
            app.switch_page('production_page.py').run(timeout=90)
            self.assertFalse(app.exception,list(app.exception))
            self.assertEqual(model['field_choices']['GK']['forecast'],8.5)
            self.assertTrue(model['field_choices']['GK']['include'])
            edit(app,'GK',{'Include':False})
            self.assertNotIn('GK',model['active_fields']); self.assertEqual(model['field_choices']['GK']['forecast'],8.5)
            app.switch_page('fields_page.py').run(timeout=90)
            charts=[json.loads(e.proto.spec) for e in app.get('plotly_chart')]
            self.assertFalse(any(t.get('name')=='Selected adjusted forecast' for fig in charts for t in fig['data']))
            app.switch_page('production_page.py').run(timeout=90)
            self.assertEqual(model['field_choices']['GK']['forecast'],8.5)
            start=time.perf_counter(); edit(app,'GK',{'Include':True}); elapsed=time.perf_counter()-start
            self.assertAlmostEqual(model['active_fields']['GK'],8.5)
            next(b for b in app.button if b.label=='Settings').click().run(timeout=90)
            self.assertFalse(any(s.label=='Field review method' for s in app.selectbox))
            app.session_state['settings_open']=False
            app.switch_page('reviews_page.py').run(timeout=90)
            with patch('norway.review.export') as export:
                with temporary_directory('norway') as folder:
                    path=Path(folder)/'export.json'; path.write_text('{}'); export.return_value=path
                    next(b for b in app.button if b.label=='Export analysis for ChatGPT').click().run(timeout=90)
                    self.assertFalse(app.exception,list(app.exception))
                    sent=export.call_args.args[1]
                    self.assertEqual(review_methods.selected(sent),'case-based')
                    self.assertEqual(len(sent['production']['field_reviews']),133)
                    self.assertIn('recommended_package',sent['production'])
                    self.assertAlmostEqual(sent['current_simulation']['field_assumptions'][1]['forecast_mcm_d'],8.5)
            # Timings are diagnostics for this test, not persistent recovery evidence.
            self.timings={'cold_method_seconds':self.cold,
                'warm_method_seconds':self.warm,'scenario_rerun_seconds':elapsed}


if __name__=='__main__': unittest.main()
