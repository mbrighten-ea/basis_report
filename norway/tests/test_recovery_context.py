"""Source windows, dependent estimates, recovery scenarios and signed controls."""
from report_outputs import temporary_directory
from copy import deepcopy
import unittest
from unittest.mock import patch

from norway import case_review,field_construction,field_allocation,field_scenarios,candidate_options
from norway import mtd_reconciliation,production,review
from norway import ui,review_methods,ui_session
from norway.tests.test_case_catalogue import example,run
from norway.tests.test_candidates import fixture
from norway.tests.test_field_workflow import model_for
from norway.tests.test_field_allocation import candidate,simulator


def mtd_books():
    def c(value,formula=None): return {'value':value,'formula':formula}
    expr='=({{sid=gassco\\A}})'
    return {'production':{'sheets':{'Production mcm_d':{'E50':c('2026-10-01T00:00:00'),'E18':c('2026-10-01T00:00:00'),
        'HN50':c(120.),'HP50':c(110.,'=IF($E50=$E$18,INDEX(Gassco_raw!$C$6:$C$6,MATCH($E50,Gassco_raw!$A$6:$A$6,0)),"")')},
        'Gassco_raw':{'A6':c('2026-10-01T00:00:00'),'B5':c('bcm/m'),'B6':c(.33),'C6':c(110.),'B2':c(expr+'@A:d@A:M')}}},
        'flows':{'sheets':{'Tracking':{'B1':c(expr+'@A:d')}}}}


class MTDContextTests(unittest.TestCase):
    def test_same_workbook_hashes_do_not_reuse_an_old_calculation_identity(self):
        from norway.workbooks import ROOT
        with temporary_directory('norway') as folder:
            # A calculated bundle always records its workbook sources; the
            # same-bytes comparison requires them.
            bundle={'code_version':{'files_sha256':{'review.py':'old'}},'reporting_month':'2026-10',
                'requested_as_of':'2026-10-29','registration_id':'original',
                'sources':{'production':{'sha256':'unchanged'},'flows':{'sha256':'unchanged'}}}
            hashes={'production':'unchanged','flows':'unchanged'}
            with patch('norway.ui_session.digest',return_value='unchanged'), \
                patch('norway.review.code_version',return_value={'files_sha256':{'review.py':'new'}}), \
                patch('norway.ui_session.calculate',return_value={'fresh':True}) as calculate:
                result,_,warning,_=ui_session.current_workbooks(folder,bundle,hashes)
            self.assertEqual(result,{'fresh':True});self.assertIsNone(warning)
            calculate.assert_called_once()
    def test_independent_refresh_and_revision_are_attributed_in_volumes(self):
        books=mtd_books(); before=deepcopy(books)
        daily=[{'date':'2026-10-01','total':100.},{'date':'2026-10-02','total':120.}]
        capture={'data':{'points':{'2026-10-01':100.,'2026-10-02':110.,'2026-10-03':120.},'cutoff':'2026-10-03'}}
        r=mtd_reconciliation.assess(books,'2026-10','2026-10-02',daily,capture)
        self.assertEqual(r['workbook_reproduced_mcm_d'],110.)
        self.assertEqual(r['workbook_implied_days'],3)
        self.assertEqual(r['matched_workbook_mcm_d'],105.)
        self.assertEqual(r['matched_dashboard_mcm_d'],110.)
        self.assertEqual(r['refresh_effect_mcm_d'],-5.)
        self.assertEqual(r['additional_dates_effect_mcm_d'],5.)
        self.assertTrue(r['explained']); self.assertEqual(books,before)

    def test_different_route_scope_cannot_be_explained_by_equal_numbers(self):
        books=mtd_books(); books['flows']['sheets']['Tracking']['B1']['value']='={{sid=gassco\\Other}}@A:d'
        r=mtd_reconciliation.assess(books,'2026-10','2026-10-02',[{'date':'2026-10-01','total':110.}])
        self.assertFalse(r['explained']); self.assertFalse(r['same_route_scope'])
        self.assertIn('unvalidated',r['notice'])

    def test_real_zero_and_missing_raw_components_have_different_meaning(self):
        cells={}
        for i,total in [(1,0.),(2,8.)]:
            for col,v in [('B',f'2026-10-{i:02}'),('C',total),*[(c,total/8) for c in 'DEFGHIJK']]:
                cells[col+str(i)]={'value':v,'formula':None}
        cells['K2']['value']=None
        daily=review.daily_observations({'sheets':{'Tracking':cells}},'2026-10','2026-10-02')
        self.assertEqual(daily,[{'date':'2026-10-01','UK':0.,'FR_BE':0.,'NL_DE':0.,'DK_PL':0.,'total':0.}])


class EstimatedRecoveryTests(unittest.TestCase):
    def test_original_estimate_retains_type_and_reported_value_replaces_it(self):
        book=fixture()[0]; rows={'2026-08':98,'2026-09':99,'quarter heading':90}
        rows.pop('quarter heading')
        estimates=field_construction.completed_estimates(book,'J',rows,'2026-10',[{'month':'2026-08'}])
        self.assertEqual([p['month'] for p in estimates],['2026-09'])
        self.assertEqual(estimates[0]['original_value'],10.)
        self.assertFalse(estimates[0]['independent_observation'])
        self.assertEqual(field_construction.completed_estimates(book,'J',rows,'2026-10',
            [{'month':'2026-08'},{'month':'2026-09'}]),[])

    def test_source_blank_zero_formula_is_not_an_estimated_actual(self):
        book=fixture()[0]; book['sheets'][production.SHEET]['J99']['formula']='=IF(NPD_raw!E99="",0,NPD_raw!E99)'
        self.assertEqual(field_construction.completed_estimates(book,'J',{'2026-09':99},'2026-10',[]),[])

    def evidence(self,estimate=9.,forecast=10.):
        e=example([10.]*31+[4.],forecast)
        estimated={'month':'2026-09','mcm_d':estimate,'model_value':estimate,'model_state':'numeric',
            'model_is_actual':False,'source_type':'Estimated actuals','independent_observation':False,
            'estimate_origin':'Carried-forward formula; prior-year net output'}
        e[2].update(estimated_history=[estimated],effective_history=e[2]['history']+[estimated])
        return e

    def test_recent_estimate_affects_recovery_and_dependent_inputs_do_not_validate_themselves(self):
        e=self.evidence(); r=run(e); recovery=r['generated_evidence']['recovery']
        self.assertEqual(recovery['latest_completed']['mcm_d'],9.)
        self.assertEqual(recovery['reported_latest']['mcm_d'],4.)
        self.assertTrue(recovery['workbook_rebound'])
        self.assertEqual(recovery['independent_observations_added'],0)
        scenarios={c['id']:c for c in r['decision']['cases']}
        self.assertEqual(scenarios['completed-estimate-persistence']['forecast_mcm_d'],9.)
        self.assertFalse(scenarios['latest']['allocation_eligible'])
        self.assertEqual(r['generated_evidence']['operating']['estimated_months'],['2026-09'])

    def test_supported_recovery_rejects_old_cut_for_any_field_name(self):
        for name in ('Unnamed subsea field','Different host satellite'):
            e=self.evidence(); e[0]['field']=name
            e[3].append({'id':'operator','published_at':'2026-10-20','effective_from':'2026-07-01',
                'recovery_supported':True,'source':'https://operator.example/report'})
            r=run(e)
            self.assertFalse(any(c.get('allocation_eligible',True) and c['kind']!='baseline' and c['forecast_mcm_d']<10.
                                 for c in r['decision']['cases']))

    def test_delayed_restart_is_a_sensitivity_and_end_date_is_not_confirmation(self):
        e=self.evidence(estimate=5.)
        e[1]['operating_events']={'event_read_available':True,'matching_events':[
            {'start':'2026-09-01','end_inclusive':'2026-09-25','asset':'Synthetic field'}]}
        r=run(e)
        self.assertIn('restart not confirmed',r['generated_evidence']['recovery']['status'])
        self.assertEqual(next(c['forecast_mcm_d'] for c in r['decision']['cases'] if c['id']=='completed-estimate-persistence'),5.)

    def test_direction_comparison_changes_with_estimate_without_creating_an_observation(self):
        e=example([7.]*32,8.)
        estimate={'month':'2026-09','mcm_d':9.,'model_state':'numeric','model_is_actual':False,
            'model_value':9.,'source_type':'Estimated actuals','independent_observation':False,'estimate_origin':'Analyst estimate'}
        e[2].update(estimated_history=[estimate],effective_history=e[2]['history']+[estimate])
        recovery=run(e)['generated_evidence']['recovery']
        self.assertEqual(recovery['reported_only_directions'],[-1])
        self.assertIn(1,recovery['effective_directions'])


class SignedAdjustmentTests(unittest.TestCase):
    def test_additional_minus_point_three_preserves_existing_plus_point_five(self):
        f=fixture(values=(2.36,)); f[0]['sheets'][production.SHEET]['J100']['formula']='=1.86+0.5'
        f[1][:]=production.registry(f[0],100)
        model,bundle,books,options=model_for(f)
        before=deepcopy(books)
        field_scenarios.editor_changes(model,['J'],{0:{'Include':True,'Your adjustment (mcm/d)':-.30}})
        self.assertTrue(field_scenarios.update(model,bundle,books,options))
        self.assertAlmostEqual(model['active_fields']['J'],2.06)
        self.assertEqual(model['simulation']['changes'],[])
        self.assertAlmostEqual(model['simulation']['gassco_change_mcm_d'],-.30)
        self.assertEqual(books,before)
        export=field_scenarios.workspace_export(model)
        self.assertEqual(export['input_semantics'],field_scenarios.INPUT_SEMANTICS)
        self.assertAlmostEqual(export['field_choices']['J']['adjustment_mcm_d'],-.30)

    def test_nonlinear_inverse_uses_simulator_and_named_bounds(self):
        def calculate(changes): return {'predicted_cells':{'net':changes[0]['after']**2}}
        control=candidate_options.solve_output('input','net',2.06,0.,2.,calculate,1.4)
        self.assertAlmostEqual(control**2,2.06,places=9)
        with self.assertRaisesRegex(ValueError,'nonlinear control range'):
            candidate_options.solve_output('input','net',5.,0.,2.,calculate)

    def test_compatible_absolute_session_draft_uses_its_original_registration_baseline(self):
        model,bundle,books,options=model_for(fixture(values=(6.,)))
        bundle['flows']={'baseline':{'controls':{},'total_supply':6.}}
        prefix=bundle['registration_id']+':'+bundle['reporting_month']+':'+bundle['requested_as_of']+':'
        old={'field_choices':{'J':{'include':False,'forecast':6.3,'edited':True}},'sentinel':'original draft'}
        state={'scenario_drafts':{prefix+'old-construction':deepcopy(old)}}
        with patch('norway.ui.st.session_state',state):
            converted=ui.draft(bundle)
            field_scenarios.prepare(converted,options)
            export=field_scenarios.workspace_export(converted)
            self.assertAlmostEqual(export['field_choices']['J']['adjustment_mcm_d'],.3)
            self.assertFalse(export['field_choices']['J']['include'])
            self.assertEqual(state['scenario_drafts'][prefix+'old-construction'],old)
            other=ui.draft({**bundle,'registration_id':'new-workbook'})
            self.assertNotIn('field_choices',other)

    def test_signed_restore_checks_baseline_plus_input_and_keeps_unticked_drafts(self):
        model,bundle,books,options=model_for(fixture(values=(6.,6.)))
        field_scenarios.editor_changes(model,['J','K'],{0:{'Include':True,'Your adjustment (mcm/d)':.2},
            1:{'Your adjustment (mcm/d)':-.3}})
        self.assertTrue(field_scenarios.update(model,bundle,books,options))
        saved={**model['simulation'],'field_workspace':field_scenarios.workspace_export(model)}
        restored={'simulation':deepcopy(saved)}
        field_scenarios.restore_choices(restored,bundle,options)
        self.assertTrue(field_scenarios.update(restored,bundle,books,options))
        self.assertAlmostEqual(restored['active_fields']['J'],6.2)
        self.assertNotIn('K',restored['active_fields'])
        bad=deepcopy(saved);bad['field_workspace']['field_choices']['J']['adjustment_mcm_d']=1.
        with self.assertRaisesRegex(ValueError,'do not reconcile'):
            field_scenarios.restore_choices({'simulation':bad},bundle,options)

    def test_unticked_signed_draft_persists_and_incompatible_baseline_is_rejected(self):
        model,bundle,books,options=model_for(fixture(values=(6.,6.)))
        field_scenarios.editor_changes(model,['J'],{0:{'Your adjustment (mcm/d)':-.3}})
        self.assertTrue(field_scenarios.update(model,bundle,books,options)); self.assertEqual(model['active_fields'],{})
        field_scenarios.editor_changes(model,['J'],{0:{'Include':True}})
        self.assertTrue(field_scenarios.update(model,bundle,books,options)); self.assertAlmostEqual(model['active_fields']['J'],5.7)
        saved=deepcopy(model['simulation'])
        model['field_choices']['J']['workbook_mcm_d']=5.
        self.assertFalse(field_scenarios.update(model,bundle,books,options))
        self.assertEqual(model['simulation'],saved)


class AllocationReasonTests(unittest.TestCase):
    def test_indivisible_correction_cannot_be_diluted_by_an_operating_bound(self):
        e=example(forecast=10.);r=run(e)
        r['decision']['executable_control_range']={'minimum_forecast_mcm_d':7.5,'maximum_forecast_mcm_d':12.5}
        r['decision']['cases'].append({'id':'coherent-repair','kind':'construction correction',
            'forecast_mcm_d':11.,'unbounded_forecast_mcm_d':12.,'assumption_replaced':'Specific model repair',
            'support':['Reproduced assumption'],'counter_evidence':['Operating cap binds below complete repair']})
        options,_=field_allocation.directional_cases(e[0],r,{'scenario_available':True,'changes':[{}]},1)
        self.assertNotIn('coherent-repair',[c['case_id'] for c in options])

    def test_pinned_overshoot_can_fill_remainder_in_the_opposite_direction(self):
        r=field_allocation.allocate([candidate('B',-.8)],1.,simulator(),{'A':6.5})
        self.assertTrue(r['complete'])
        self.assertEqual(r['selected_forecasts']['A'],6.5)
        self.assertAlmostEqual(r['selected_forecasts']['B'],4.5)

    def test_software_endpoint_retains_unbounded_case_and_unknown_physical_limit(self):
        e=EstimatedRecoveryTests().evidence(estimate=3.)
        r=run(e)
        r['decision']['executable_control_range']={'minimum_forecast_mcm_d':7.5,'maximum_forecast_mcm_d':12.5,
            'software_minimum_mcm_d':7.5,'software_maximum_mcm_d':12.5,'legacy_continuity_fraction':.25}
        options,_=field_allocation.directional_cases(e[0],r,{'scenario_available':True,'changes':[{}]},-1,False)
        persistence=next(c for c in options if c['case_id']=='completed-estimate-persistence')
        self.assertEqual(persistence['unbounded_forecast_mcm_d'],3.)
        self.assertEqual(persistence['endpoint_mcm_d'],7.5)
        self.assertEqual(persistence['maximum_change_mcm_d'],-2.5)
        self.assertIn('Software continuity limit',persistence['limiting_factor'])
        self.assertIsNone(persistence['physical_limit'])
        self.assertIsNone(persistence['shared_restriction'])

    def test_outer_case_does_not_silently_enlarge_coherent_case(self):
        a=candidate('A',.3,priority=2); outer=candidate('A',.8,priority=4); outer['case_id']='outer'
        b=candidate('B',.4,priority=2)
        r=field_allocation.allocate([a,b,outer],1.,simulator())
        self.assertTrue(r['complete']); self.assertEqual(len(r['allocations']['A']['stages']),2)
        self.assertAlmostEqual(r['selected_forecasts']['B'],5.4)
        self.assertIn('Residual-limited',r['allocations']['A']['allocation_reason'])

    def test_bounded_alternative_search_can_undo_a_blocking_continuous_first_choice(self):
        def simulate(values):
            deltas={k:v-5. for k,v in values.items()}
            if deltas.get('A',0.)+deltas.get('B',0.)/2>1.+1e-8: raise ValueError('Shared limit')
            return {'gassco_change_mcm_d':sum(deltas.values())}
        r=field_allocation.allocate([candidate('A',1.),candidate('B',2.)],2.,simulate)
        self.assertTrue(r['complete']); self.assertNotIn('A',r['selected_forecasts'])
        self.assertTrue(r['combination_checks'])


if __name__=='__main__': unittest.main()
