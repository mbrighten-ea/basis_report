"""Session-owned edits, package actions and explicit historical reapplication."""
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from norway import field_scenarios as scenarios,review_methods,ui,ui_session,policy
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
        with patch('norway.field_scenarios.st.session_state',{}):
            scenarios.use_recommended(model,bundle,books,options,package,True)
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


if __name__=='__main__': unittest.main()
