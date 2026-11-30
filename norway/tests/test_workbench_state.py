"""Session-owned edits, package actions and explicit historical reapplication."""
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from norway import field_scenarios as scenarios,review_methods,ui,ui_session,policy,history
from norway.experiments import workbench
from report_outputs import temporary_directory
from norway.tests.test_candidates import fixture
from norway.tests.test_field_workflow import model_for


def workspace():
    model,bundle,books,options=model_for(fixture(values=(6.,6.,6.)))
    bundle.update(sources={'production':{'sha256':'synthetic-p'},'flows':{'sha256':'synthetic-f'}},
        flows={'baseline':{'controls':{'AA':0.},'total_supply':18.}},data_as_of=bundle['requested_as_of'])
    bundle=review_methods.activate(bundle,books)
    options=scenarios.catalogue(bundle['production']['candidates'])
    expectation={'difference_from_workbook_mcm_d':2.}
    package=scenarios.recommended_package(bundle,books,expectation)
    package={**package,'expectation':expectation}
    model={}; scenarios.prepare(model,options,package)
    return model,bundle,books,options,package


class WorkbenchStateTests(unittest.TestCase):
    def setUp(self):
        scenarios._package.clear(); scenarios.field_simulation.clear()

    def test_legacy_restore_skips_empty_excel_mapping_before_a_valid_field(self):
        _,bundle,_,options,_=workspace()
        unmapped=options.pop('M')
        unmapped.update(changes=[],excel_mapping={'changes':[]})
        options={'M':unmapped,**options}
        model={'simulation':{'changes':[{'cell':'Production mcm_d!J100','after':.125}],
            'predicted_cells':{'Production mcm_d!J100':6.125}}}
        scenarios.restore_choices(model,bundle,options)
        self.assertTrue(model['field_choices']['J']['include'])
        self.assertEqual(model['field_choices']['J']['forecast'],6.125)
        self.assertFalse(model['field_choices']['M']['include'])

    def test_handoff_preserves_results_and_records_code_without_copying_source(self):
        with temporary_directory('norway') as folder:
            folder=Path(folder)
            data=b'{"recommended_total_mcm_d": 2.0}'
            (folder/'package.json').write_bytes(data)
            version={'commit':'synthetic-revision','working_tree_dirty':False,'files_sha256':{}}
            with patch.object(workbench.review,'code_version',return_value=version):
                result=workbench.package(folder)
            with ZipFile(result) as archive:
                self.assertEqual(archive.read('package.json'),data)
                self.assertEqual(json.loads(archive.read('code-version.json'))['commit'],'synthetic-revision')
                self.assertTrue(json.loads(archive.read('code-version.json'))['files_sha256'])
                self.assertFalse(any(name.endswith(('.py','.pyc','.pyo','.py.txt')) for name in archive.namelist()))

    def test_package_is_displayed_without_automatic_selection(self):
        model,bundle,books,options,package=workspace()
        self.assertFalse(any(c['include'] for c in model['field_choices'].values()))
        self.assertAlmostEqual(package['recommended_total_mcm_d'],2.)
        scenarios.update(model,bundle,books,options)
        self.assertEqual(model['simulation']['gassco_change_mcm_d'],0.)

    def test_optional_scenario_does_not_populate_independent_changes(self):
        model,bundle,books,options,package=workspace()
        self.assertTrue(package['balancing_forecasts'])
        for column in package['selected_forecasts']:
            choice=model['field_choices'][column]
            self.assertEqual(choice['forecast'],package['independent_forecasts'].get(column,choice['workbook_mcm_d']))
            self.assertFalse(choice['optional_allocation'])
        scenarios.update(model,bundle,books,options)
        self.assertFalse(model['active_fields'])
        with patch('norway.field_scenarios.st.session_state',{}):
            scenarios.use_recommended(model,bundle,books,options,package,fill=True)
        self.assertNotEqual(model['simulation']['gassco_change_mcm_d'],0.)
        self.assertTrue(all(model['field_choices'][column]['optional_allocation'] for column in model['active_fields']))

    def test_field_suggestions_and_default_values_ignore_target_sign_size_and_absence(self):
        _,bundle,books,options,_=workspace()
        decision=next(record['decision'] for record in bundle['production']['field_reviews'] if record['column']=='J')
        case={**decision['cases'][0],'id':'field-only-cut','kind':'operating-reference revision',
            'forecast_mcm_d':5.8,'evidence_role':'independent operating correction','allocation_eligible':True}
        decision['cases'].append(case)
        decision.update(selected_case=case['id'],suggested_forecast_mcm_d=5.8,suggested_change_mcm_d=-.2)
        views=[]
        for target in (None,-.1,0.,.1,20.):
            package=scenarios._calculate_package(bundle,books,target,(),())
            self.assertEqual(package['independent_forecasts']['J'],5.8)
            model={}; scenarios.prepare(model,options,package)
            views.append((package['independent_forecasts'],
                {row['column']:row['independent_change_mcm_d'] for row in package['inventory']},
                {column:choice['forecast'] for column,choice in model['field_choices'].items()}))
        self.assertTrue(all(view==views[0] for view in views))

    def test_residual_scenario_leaves_negligible_remainder_open(self):
        from norway import field_allocation
        from norway.tests.test_field_allocation import candidate,simulator
        package=field_allocation.allocate([candidate('A',1.),candidate('B',1.)],1.01,simulator())
        self.assertEqual(set(package['selected_forecasts']),{'A'})
        self.assertAlmostEqual(package['remaining_mcm_d'],.01)

    def test_residual_scenario_tries_larger_changes_first_within_evidence_tier(self):
        _,bundle,books,_,_=workspace()
        candidates=[{'column':'J','case_id':'small','priority':4,'suggested_change_mcm_d':.1,'ranking_key':[4,'A']},
            {'column':'K','case_id':'large','priority':4,'suggested_change_mcm_d':1.,'ranking_key':[4,'B']},
            {'column':'M','case_id':'strong','priority':2,'suggested_change_mcm_d':.2,'ranking_key':[2,'C']}]
        result={'selected_forecasts':{},'allocations':{},'recommended_total_mcm_d':0.,'remaining_mcm_d':2.}
        with patch('norway.field_scenarios.field_allocation.rank',return_value=(candidates,[])), \
                patch('norway.field_scenarios.field_allocation.allocate',return_value=result) as allocate:
            scenarios._calculate_package(bundle,books,2.,(),())
        self.assertEqual([case['case_id'] for case in allocate.call_args.args[0]],['strong','large','small'])

    def test_missing_target_keeps_independent_suggestions_without_optional_allocation(self):
        _,bundle,books,options,_=workspace()
        package=scenarios.recommended_package(bundle,books,{'difference_from_workbook_mcm_d':None})
        model={}; scenarios.prepare(model,options,package)
        self.assertFalse(package['balancing_forecasts'])
        for column,choice in model['field_choices'].items():
            self.assertEqual(choice['forecast'],package['independent_forecasts'].get(column,choice['workbook_mcm_d']))
            self.assertFalse(choice['include'])

    def test_suggestion_refresh_preserves_selected_manual_and_excluded_choices(self):
        model,_,_,options,package=workspace()
        for flag,value in (('include',6.25),('edited',6.123456789),('excluded',6.4321)):
            with self.subTest(flag=flag):
                model['field_choices']['J'].update(include=False,edited=False,excluded=False,forecast=value)
                model['field_choices']['J'][flag]=True
                before=deepcopy(model['field_choices'])
                scenarios.prepare(model,options,package)
                self.assertEqual(model['field_choices'],before)

    def test_use_recommended_is_one_explicit_action_and_reset_returns_initial_values(self):
        model,bundle,books,options,package=workspace(); initial=deepcopy(model['field_choices'])
        with patch('norway.field_scenarios.st.session_state',{}):
            scenarios.use_recommended(model,bundle,books,options,package)
            self.assertEqual(model['active_fields'],package['independent_forecasts'])
            self.assertAlmostEqual(model['simulation']['gassco_change_mcm_d'],package['independent_total_mcm_d'])
            self.assertTrue(set(package['balancing_forecasts']).isdisjoint(model['active_fields']))
            scenarios.reset(model,bundle,options,package)
        self.assertEqual(model['field_choices'],initial)
        self.assertEqual(model['active_fields'],{})

    def test_fill_remainder_preserves_manual_pins_exclusions_and_unticked_values(self):
        model,bundle,books,options,package=workspace()
        model['field_choices']['J'].update(include=True,forecast=6.25,edited=True)
        model['field_choices']['K'].update(include=False,forecast=6.54321,edited=True,excluded=True)
        preview=scenarios.residual_package(model,bundle,books,package)
        with patch('norway.field_scenarios.st.session_state',{}):
            scenarios.use_recommended(model,bundle,books,options,package,True)
        self.assertEqual(model['active_fields'],preview['selected_forecasts'])
        self.assertEqual(model['active_fields']['J'],6.25)
        self.assertEqual(model['field_choices']['K']['forecast'],6.54321)
        self.assertNotIn('K',model['active_fields'])
        self.assertAlmostEqual(model['simulation']['gassco_change_mcm_d'],2.)
        allocated = set(model['active_fields']) - {'J'}
        self.assertTrue(allocated)
        self.assertTrue(all(model['field_choices'][col]['optional_allocation'] for col in allocated))

        with patch('norway.field_scenarios.st.session_state',{}):
            selected = dict(model['active_fields'])
            scenarios.use_recommended(model,bundle,books,options,package,True)
        self.assertEqual(model['active_fields'],selected)

    def test_untick_keeps_manual_forecast_and_retick_recovers_it(self):
        model,bundle,books,options,package=workspace()
        scenarios.editor_changes(model,['J'],{0:{'Include':True,'My forecast':6.321}})
        scenarios.update(model,bundle,books,options)
        scenarios.editor_changes(model,['J'],{0:{'Include':False}})
        scenarios.update(model,bundle,books,options)
        scenarios.prepare(model,options,package)
        self.assertEqual(model['field_choices']['J']['forecast'],6.321); self.assertNotIn('J',model['active_fields'])
        scenarios.editor_changes(model,['J'],{0:{'Include':True}})
        scenarios.update(model,bundle,books,options)
        self.assertEqual(model['active_fields']['J'],6.321)

    def test_sessions_and_incompatible_source_date_method_contexts_do_not_share_edits(self):
        model,bundle,books,options,package=workspace(); a={}; b={}
        with patch('norway.ui.st.session_state',a):
            original=ui.draft(bundle); original['sentinel']=8.5
            for changes in ({'requested_as_of':'2026-10-19'},{'registration_id':'different-workbooks'}):
                self.assertNotIn('sentinel',ui.draft({**bundle,**changes}))
            revised=deepcopy(bundle); revised['production']['field_method']['implementation_identity']='different-method'
            self.assertNotIn('sentinel',ui.draft(revised))
            self.assertEqual(ui.draft(bundle)['sentinel'],8.5)
        with patch('norway.ui.st.session_state',b): self.assertNotIn('sentinel',ui.draft(bundle))

    def test_revised_maintenance_invalidates_cases_even_when_run_id_is_unchanged(self):
        _,bundle,books,_,_=workspace()
        scenarios._method_bundle.clear()
        first=scenarios.method_bundle(bundle,books)
        revised=deepcopy(bundle)
        revised['maintenance']['requested_vintage_cutoff']='2026-10-20T23:59:59'
        second=scenarios.method_bundle(revised,books)
        self.assertNotEqual(review_methods.identity(first)['maintenance_identity'],
            review_methods.identity(second)['maintenance_identity'])
        self.assertEqual(review_methods.identity(first)['maintenance_identity'],
            review_methods.identity(bundle)['maintenance_identity'])
        self.assertNotEqual(review_methods.scope(first),review_methods.scope(second))

    def test_save_and_explicit_restore_keep_selected_and_unticked_exact_values(self):
        model,bundle,books,options,package=workspace()
        model['field_choices']['J'].update(include=True,forecast=6.321,edited=True)
        model['field_choices']['K'].update(include=False,forecast=6.54321,edited=True)
        scenarios.update(model,bundle,books,options)
        scenario={**model['simulation'],'field_workspace':{'field_choices':deepcopy(model['field_choices'])}}
        with patch('norway.history.propose',return_value='draft') as save:
            ui_session.save_scenario(None,bundle,scenario,'Test draft')
        proposal=save.call_args.args[2]
        @contextmanager
        def opened(*args,**kwargs): yield {},books
        before=deepcopy(bundle)
        with patch('norway.history.proposal',return_value=(proposal,bundle)),patch('norway.ui_session.opened',opened), \
                patch('norway.candidates.generate',side_effect=AssertionError('Legacy discovery must not run')):
            restored,calculated=ui_session.reopen_scenario(None,'draft')
        self.assertEqual(calculated['field_workspace']['field_choices']['K']['forecast'],6.54321)
        self.assertEqual(calculated['field_assumptions'][0]['forecast_mcm_d'],6.321)
        self.assertEqual(before,bundle)

    def test_legacy_reapplication_is_explicit_and_rejects_incompatible_controls(self):
        model,bundle,books,options,package=workspace()
        original=deepcopy(bundle); original['production'].pop('field_method')
        proposal={'kind':'production','changes':[{'cell':'Production mcm_d!J100','after':100.}],
            'predicted_cells':{'Production mcm_d!J100':-1.}}
        @contextmanager
        def opened(*args,**kwargs): yield {},books
        before=deepcopy(original)
        with patch('norway.history.proposal',return_value=(proposal,original)),patch('norway.ui_session.opened',opened):
            with self.assertRaisesRegex(ValueError,'nonnegative'): ui_session.reopen_scenario(None,'old-draft')
        self.assertEqual(original,before)

    def test_saved_operating_and_maintenance_assumptions_restore_together(self):
        bundle={'registration_id':'p','reporting_month':'2026-10','requested_as_of':'2026-10-29',
            'sources':{'production':{'sha256':'p'},'flows':{'sha256':'f'}},'maintenance':{},
            'production':{'diagnostics':{},'daily_comparison':[]}}
        controls=deepcopy(policy.MAINTENANCE_CONTROLS)
        proposal={'registration_id':'p','reporting_month':'2026-10','source_hashes':{'production':'p','flows':'f'},
            'maintenance_scenario':{'as_of':'2026-10-29','controls':controls,'operating_assumptions':{'remaining_net_rate_mcm_d':312.}}}
        outlook={'forecast_inputs':{'remaining_net_rate_mcm_d':300.}}
        with patch('norway.ui.forecast_draft',return_value=outlook),patch('norway.ui.st.session_state',{}), \
                patch('norway.ui.maintenance_forecast.assessment',return_value={'new_unplanned':{}}), \
                patch('norway.ui.forecast.monthly_review') as calculate:
            ui.use_maintenance_draft(bundle,proposal)
        self.assertEqual(outlook['forecast_inputs']['remaining_net_rate_mcm_d'],312.)
        self.assertEqual(calculate.call_args.args[2]['remaining_net_rate_mcm_d'],312.)


class ImportedScenarioTests(unittest.TestCase):
    def setUp(self):
        scenarios.field_simulation.clear()
        _,self.bundle,self.books,_,_=workspace()
        self.bundle['validation']['flows_row']=100
        from norway.tests.test_workbook_refresh import fixture as workbook_fixture
        self.books['flows']=workbook_fixture()['flows']
        self.record={'id':self.bundle['registration_id'],'sources':self.bundle['sources'],
            'original_file_status':{'production':'unchanged since registration','flows':'unchanged since registration'}}
        self.before=deepcopy(self.books)
        self.folder=temporary_directory('norway')
        self.addCleanup(self.folder.cleanup)
        self.state=self.folder.name
        history.save_run(self.state,self.bundle)
        @contextmanager
        def opened(*args,**kwargs): yield self.record,self.books
        for target in ('norway.history.opened','norway.ui_session.opened'):
            mock=patch(target,opened)
            mock.start(); self.addCleanup(mock.stop)
        network=patch('norway.sources.connection',side_effect=AssertionError('Loading an import must remain offline'))
        network.start(); self.addCleanup(network.stop)

    def imported(self,changes):
        context={'registration_id':self.bundle['registration_id'],'reporting_month':self.bundle['reporting_month'],
            'source_hashes':{role:source['sha256'] for role,source in self.bundle['sources'].items()}}
        document={'schema_version':'1.1','run_id':self.bundle['run_id'],'context':context,
            'recommendations':[{'reason':'Imported field evidence','changes':changes}]}
        return history.import_feedback(self.state,self.bundle['run_id'],document)[0]

    def test_imported_production_recalculates_and_restores_signed_field_choices(self):
        for delta in (.123456789,-.2,0.):
            with self.subTest(delta=delta):
                identifier=self.imported([{'cell':'Production mcm_d!J100','after':delta},
                    {'cell':'Production mcm_d!K100','after':-.3}])
                before=history.proposal(self.state,identifier)
                restored,scenario=ui_session.reopen_scenario(self.state,identifier)
                self.assertEqual(scenario['kind'],'production')
                self.assertTrue(restored['actuals_replay'])
                self.assertEqual(scenario['source_proposal_id'],identifier)
                self.assertAlmostEqual(scenario['gassco_change_mcm_d'],delta-.3)
                choices=scenario['field_workspace']['field_choices']
                self.assertEqual(choices['J']['forecast'],6.+delta)
                self.assertTrue(choices['J']['include'])
                self.assertEqual(choices['K']['forecast'],5.7)
                self.assertFalse(choices['M']['include'])
                self.assertFalse(scenario['applied'] or scenario['published'])
                self.assertEqual(history.proposal(self.state,identifier),before)
        self.assertEqual(self.books,self.before)
        self.assertTrue(all(row['status']=='proposed' for row in history.history(self.state)))

    def test_imported_no_change_restores_an_empty_production_selection(self):
        restored,scenario=ui_session.reopen_scenario(self.state,self.imported([]))
        self.assertEqual(scenario['kind'],'production')
        self.assertEqual(scenario['gassco_change_mcm_d'],0.)
        self.assertFalse(any(choice['include'] for choice in scenario['field_workspace']['field_choices'].values()))

    def test_import_skips_unmapped_net_fields_before_matching_its_control(self):
        identifier=self.imported([{'cell':'Production mcm_d!J100','after':.125}])
        before=history.proposal(self.state,identifier)
        for mapping in ({'changes':[]},{},None):
            with self.subTest(mapping=mapping):
                activated=deepcopy(self.bundle)
                options=scenarios.catalogue(activated['production']['candidates'])
                unmapped=options.pop('M')
                unmapped.update(changes=[],excel_mapping=mapping)
                self.assertTrue(scenarios.executable(unmapped))
                activated['production']['candidates']=[unmapped,*options.values()]
                with patch('norway.review_methods.activate',return_value=activated):
                    _,scenario=ui_session.reopen_scenario(self.state,identifier)
                choices=scenario['field_workspace']['field_choices']
                self.assertEqual(choices['J']['forecast'],6.125)
                self.assertTrue(choices['J']['include'])
                self.assertFalse(choices['M']['include'])
                self.assertEqual(scenario['gassco_change_mcm_d'],.125)
                self.assertEqual(history.proposal(self.state,identifier),before)
        self.assertEqual(self.books,self.before)

    def test_import_restores_verified_outputs_without_an_excel_mapping(self):
        identifier=self.imported([{'cell':'Production mcm_d!M100','after':.125}])
        before=history.proposal(self.state,identifier)
        activated=deepcopy(self.bundle)
        options=scenarios.catalogue(activated['production']['candidates'])
        options['M'].update(changes=[],excel_mapping={'changes':[]})
        activated['production']['candidates']=list(options.values())
        with patch('norway.review_methods.activate',return_value=activated):
            _,scenario=ui_session.reopen_scenario(self.state,identifier)
        self.assertEqual(scenario['field_workspace']['field_choices']['M']['forecast'],6.125)
        self.assertEqual(scenario['gassco_change_mcm_d'],.125)
        self.assertEqual(history.proposal(self.state,identifier),before)
        self.assertEqual(self.books,self.before)

    def test_loading_import_checks_saved_identity_not_original_excel_files(self):
        identifier=self.imported([{'cell':'Production mcm_d!J100','after':.2}])
        self.record['id']='new-registration'
        with self.assertRaisesRegex(ValueError,'snapshot identity mismatch'):
            ui_session.reopen_scenario(self.state,identifier)
        self.record['id']=self.bundle['registration_id']
        self.record['original_file_status']['production']='changed'
        _,scenario=ui_session.reopen_scenario(self.state,identifier)
        self.assertEqual(scenario['field_workspace']['field_choices']['J']['forecast'],6.2)
        self.assertEqual(self.books,self.before)

    def test_named_field_json_loads_signed_dashboard_changes_without_excel_controls(self):
        document=history.field_import_template(self.bundle)
        document['recommendations'][0]['field_adjustments']=[
            {'field':'Synthetic field 0','adjustment_mcm_d':.123456789},
            {'field':'Synthetic field 1','adjustment_mcm_d':-.25},
            {'field':'Synthetic field 2','adjustment_mcm_d':0.}]
        activated=deepcopy(self.bundle)
        for option in scenarios.catalogue(activated['production']['candidates']).values():
            option.update(changes=[],excel_mapping=None)
        self.record['original_file_status']={'production':'missing','flows':'changed'}
        with patch('norway.review_methods.activate',return_value=activated), \
             patch('norway.candidates.simulate',side_effect=AssertionError('No Excel-input simulator required')):
            identifier=history.import_feedback(self.state,self.bundle['run_id'],document)[0]
            before=history.proposal(self.state,identifier)
            _,scenario=ui_session.reopen_scenario(self.state,identifier)
        choices=scenario['field_workspace']['field_choices']
        for column,delta in (('J',.123456789),('K',-.25),('M',0.)):
            self.assertTrue(choices[column]['include'])
            self.assertEqual(choices[column]['forecast'],6.+delta)
        self.assertAlmostEqual(scenario['gassco_change_mcm_d'],.123456789-.25)
        self.assertEqual(history.proposal(self.state,identifier),before)
        self.assertEqual(self.books,self.before)
        self.assertEqual(history.history(self.state)[-1]['status'],'proposed')

    def test_named_field_import_rejects_bad_identity_values_and_constraints_atomically(self):
        before=history.history(self.state)
        for adjustments in (
                [{'field':'Unknown','adjustment_mcm_d':.1}],
                [{'field':'Synthetic field 0','adjustment_mcm_d':True}],
                [{'field':'Synthetic field 0','adjustment_mcm_d':float('nan')}],
                [{'field':'Synthetic field 0','adjustment_mcm_d':-100.}],
                [{'field':'Synthetic field 0','adjustment_mcm_d':.1}]*2):
            with self.subTest(adjustments=adjustments):
                document=history.field_import_template(self.bundle)
                document['recommendations'][0]['field_adjustments']=[{'field':'Synthetic field 1','adjustment_mcm_d':.1}]
                document['recommendations'].append({'reason':'Invalid alternative','field_adjustments':adjustments})
                with self.assertRaises(ValueError):
                    history.import_feedback(self.state,self.bundle['run_id'],document)
                self.assertEqual(history.history(self.state),before)
        document=history.field_import_template(self.bundle)
        document['context']['reporting_month']='2026-09'
        with self.assertRaisesRegex(ValueError,'reporting period mismatch'):
            history.import_feedback(self.state,self.bundle['run_id'],document)
        self.assertEqual(history.history(self.state),before)

    def test_empty_named_field_import_clears_only_the_dashboard_selection(self):
        identifier=history.import_feedback(self.state,self.bundle['run_id'],history.field_import_template(self.bundle))[0]
        _,scenario=ui_session.reopen_scenario(self.state,identifier)
        self.assertEqual(scenario['gassco_change_mcm_d'],0.)
        self.assertFalse(any(choice['include'] for choice in scenario['field_workspace']['field_choices'].values()))
        self.assertEqual(self.books,self.before)

    def test_named_import_acceptance_is_only_a_dashboard_decision(self):
        document=history.field_import_template(self.bundle)
        document['recommendations'][0]['field_adjustments']=[{'field':'Synthetic field 0','adjustment_mcm_d':.1}]
        identifier=history.import_feedback(self.state,self.bundle['run_id'],document)[0]
        history.decide(self.state,identifier,'accepted','Reviewed scenario')
        self.assertEqual(history.history(self.state)[-1]['status'],'accepted')
        for status in ('manually applied','verified','manually submitted'):
            with self.subTest(status=status), self.assertRaisesRegex(ValueError,'cannot attest Excel'):
                history.decide(self.state,identifier,status,'Not an Excel operation')
        self.assertEqual(self.books,self.before)

    def test_loading_import_does_not_trust_saved_predictions(self):
        identifier=self.imported([{'cell':'Production mcm_d!J100','after':.2}])
        proposal,original=history.proposal(self.state,identifier)
        proposal['predicted_cells']['Production mcm_d!J100']=999.
        with patch('norway.history.proposal',return_value=(proposal,original)):
            _,scenario=ui_session.reopen_scenario(self.state,identifier)
        self.assertEqual(scenario['field_workspace']['field_choices']['J']['forecast'],6.2)

    def test_unverifiable_legacy_import_cannot_be_loaded(self):
        proposal={'kind':'imported','changes':[]}
        with patch('norway.history.proposal',return_value=(proposal,{'run_id':'legacy'})):
            with self.assertRaisesRegex(ValueError,'no verifiable workbook context'):
                ui_session.reopen_scenario(self.state,'legacy-import')
        self.assertEqual(self.books,self.before)

    def test_imported_flows_loads_recalculated_destination_controls(self):
        _,scenario=ui_session.reopen_scenario(self.state,self.imported([{'cell':'Forecasts!AA100','after':-2.}]))
        self.assertEqual(scenario['kind'],'flows')
        self.assertEqual(scenario['controls']['AA'],-2.)
        self.assertEqual(self.books,self.before)


if __name__=='__main__': unittest.main()
