"""Acceptance IDs from the supplied DESIGN_AND_TESTS.md; synthetic counterexamples.

Names are deliberately synthetic: classifications and calculations may not depend
on a desired answer associated with a particular real field name.
"""
import calendar
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from norway import case_review as cases, candidate_rules as rules, candidates, field_case_adapter as adapter
from norway import field_construction as construction, field_knowledge, production
from norway.tests.test_candidates import fixture


def example(values=None,forecast=10.):
    values=values if values is not None else [12.-i*.05 for i in range(32)]
    history=[{'month':f'{2024+i//12}-{i%12+1:02}','mcm_d':v,'model_value':v,
        'model_state':'numeric','model_is_actual':True,'quality':'unverified'} for i,v in enumerate(values)]
    f={'field':'Synthetic field','column':'J','cell':'Production mcm_d!J100','cached_mcm_d':forecast,
        'pipeline_coefficient':1.,'formula':'=J88','profile_diagnostics':{},'independent_accounting':True}
    c={'forecast_construction':'annual net recurrence','maintenance_mechanism':'implicit interruption in a net historical reference',
        'explicit_deduction':None,'existing_manual_mcm_d':0.,'historical_references':[],
        'parameters':{'6':{'value':'2000-01-01'}},'reproduction':{'verified':True}}
    s={'history':history,'scope':['Synthetic field'],'missing':[]}
    d={'data_as_of':'2026-10-28','review_as_of':'2026-10-28','remaining_days':3,'days_in_month':31,'forecast_mcm_d':100.}
    return f,c,s,[],d


def run(e):
    return cases.review_field(*e)


class AcceptanceCatalogue(unittest.TestCase):
    def setUp(self):
        self.network=patch('norway.sources.connection',side_effect=AssertionError('Frozen/synthetic tests must stay offline'))
        self.network.start(); self.addCleanup(self.network.stop)

    def test_S01_commissioning_precedes_model(self):
        e=example(); e[1]['parameters']['6']['value']='2027-01-01'
        r=run(e); self.assertIsNone(r['decision']['suggested_change_mcm_d']); self.assertTrue(r['generated_evidence']['scope_issues'])

    def test_S02_blank_component_is_not_zero(self):
        e=example(); e[2]['history'][-1]['model_state']='missing'; e[2]['history'][-1]['model_value']=None
        self.assertIn('blank historical',run(e)['decision']['reason'])

    def test_S03_duplicate_host_satellite_mapping_blocks_quantification(self):
        e=example(); e[2]['duplicate_mapping']=True
        r=run(e); self.assertIsNone(r['decision']['suggested_forecast_mcm_d']); self.assertIn('multiple components',r['decision']['reason'])

    def test_S04_nonpositive_aggregate_coefficients(self):
        for coefficient in (0,-1):
            e=example(); e[0]['pipeline_coefficient']=coefficient
            self.assertEqual(run(e)['decision']['status'],'Outside target / inactive')

    def test_S05_missing_and_zero_history_preserved(self):
        e=example(); e[2]['history'][-1]['mcm_d']=0.; e[2]['missing']=[{'month':'2026-09','state':'missing'}]
        r=run(e); self.assertEqual(r['generated_evidence']['source']['history'][-1]['mcm_d'],0.)
        self.assertEqual(r['generated_evidence']['source']['missing'][0]['state'],'missing')
        e=example(); e[0]['cached_mcm_d']=None
        r=run(e); self.assertIsNone(r['decision']['cases'][0]['forecast_mcm_d'])
        self.assertEqual(r['decision']['cases'][0]['value_state'],'missing')

    def test_M01_only_active_maintenance_branch_is_described(self):
        book={'sheets':{'Production mcm_d':{'J100':{'value':4.,'formula':'=MAX(L100-K100,0)'},
            'K100':{'value':1.,'formula':'=IF(E100<E18,maintenance!B1,AVERAGE(K88,K76))'}}}}
        field={'column':'J','formula':'=MAX(L100-K100,0)'}
        for active,trace,expected in [('current',{'maintenance!B1':{'cached':1.}},'current source'),('fallback',{},'historical fallback')]:
            d={'gross_cell':'Production mcm_d!L100','evidence':trace}
            c=construction.construction(book,100,field,d,{'trace':{}})
            self.assertEqual(c['active_maintenance_branch'],expected)

    def test_M02_effective_known_loss_is_not_released(self):
        e=example(forecast=8.); e[1].update(forecast_construction='explicit underlying production minus maintenance',
            explicit_deduction={'effective_deduction_mcm_d':2.})
        r=run(e); self.assertEqual(r['decision']['suggested_change_mcm_d'],0.)
        self.assertFalse(any(c['id']=='maintenance-release' for c in r['decision']['cases']))

    def test_M03_verified_lost_gas_normalizes_net_reference_once(self):
        e=example([5.]*32,forecast=5.)
        for p in e[2]['history'][-3:]: p.update(verified_lost_gas_mcm_d=2.,loss_evidence='Synthetic field meter loss',loss_available_at='2026-09-01')
        r=run(e); self.assertEqual(r['decision']['suggested_forecast_mcm_d'],7.)
        self.assertEqual(r['decision']['selected_case'],'verified-loss-normalization')

    def test_M04_unexplained_low_is_only_a_sensitivity(self):
        e=example([10.]*32,forecast=5.); e[2]['history'][21]['mcm_d']=5.
        e[1]['historical_references']=[{'month':e[2]['history'][21]['month']}]
        r=run(e); alternative=next(c for c in r['decision']['cases'] if c['id']=='reference-low-sensitivity')
        self.assertIn('Cause unverified',alternative['counter_evidence'][0]); self.assertNotEqual(r['decision']['selected_case'],alternative['id'])

    def test_M05_manual_relief_already_in_effective_deduction(self):
        e=example(forecast=8.); e[1]['explicit_deduction']={'effective_deduction_mcm_d':2.,'additions':5.,'manual_offset_mcm_d':-3.}
        r=run(e); latest=next(c for c in r['decision']['cases'] if c['id']=='latest')
        self.assertEqual(latest['forecast_mcm_d'],e[2]['history'][-1]['mcm_d'])
        self.assertFalse(latest['allocation_eligible'],'Historical net gas must not have current effective loss deducted twice')

    def test_M06_overlapping_restrictions_are_not_added_as_gas(self):
        e=example(); e[0]['operational_evidence']={'matching_events':[{'asset':'host','unavailable_mcm_d':5.},{'asset':'field','unavailable_mcm_d':5.}]}
        r=run(e); self.assertTrue(all(not c['includes_aggregate_unplanned'] for c in r['decision']['cases']))
        self.assertEqual(r['decision'],run(example())['decision'])

    def test_M07_nonbinding_restriction_below_headroom(self):
        self.assertEqual(cases.capacity_loss(5.,7.),0.); self.assertIsNone(cases.capacity_loss(5.,None))

    def test_R01_nonnamed_decline_rejects_old_seasonal_uplift(self):
        e=example(forecast=10.35); r=run(e)
        self.assertEqual(r['generated_evidence']['operating']['operating_behaviour'],'persistent decline')
        self.assertEqual(r['decision']['suggested_change_mcm_d'],0.)

    def test_R02_verified_recovery_opposes_raw_decline(self):
        e=example([10.-i*.1 for i in range(32)],forecast=7.)
        for p in e[2]['history'][-3:]: p.update(verified_lost_gas_mcm_d=3.,loss_evidence='Metered temporary shutdown loss',loss_available_at='2026-09-01')
        self.assertGreater(run(e)['decision']['suggested_change_mcm_d'],0.)

    def test_R03_young_ramp_does_not_continue_early_slope(self):
        e=example([0.]*24+[1.,2.,3.,4.,5.,5.,5.,5.],forecast=5.)
        r=run(e); c=next(c for c in r['decision']['cases'] if c['id']=='recent-plateau')
        self.assertEqual(c['forecast_mcm_d'],5.); self.assertNotEqual(r['decision']['selected_case'],'trend-6')
        self.assertEqual(r['generated_evidence']['operating']['operating_behaviour'],'recent plateau')
        ramp=run(example([0.]*24+[1.,2.,3.,4.,5.,6.,7.,8.],forecast=8.))
        self.assertEqual(ramp['generated_evidence']['operating']['operating_behaviour'],'commissioning/ramp-up')

    def test_R04_dated_scope_matched_new_operating_case(self):
        e=example([5.]*32,forecast=5.)
        e[3].append({'id':'new-well','published_at':'2026-10-01','effective_from':'2026-10-01',
            'source':'Synthetic verified well test','structural_change':True,'scope':'licence-field gas','unit':'mcm/d','operating_case_mcm_d':8.})
        self.assertEqual(run(e)['decision']['suggested_forecast_mcm_d'],8.)

    def test_R05_specialised_swing_model_retains_winter_programme(self):
        e=example([5.]*32,forecast=15.); e[1]['forecast_construction']='specialised model'
        self.assertEqual(run(e)['decision']['suggested_forecast_mcm_d'],15.)

    def test_R06_disagreeing_windows_do_not_create_precise_central(self):
        e=example([10.]*26+[5.,6.,7.,8.,9.,10.],forecast=12.)
        self.assertIn(run(e)['decision']['suggested_change_mcm_d'],(None,0.))

    def test_R07_baseline_inside_reference_spread_is_retained(self):
        e=example(forecast=10.35)
        self.assertEqual(run(e)['decision']['selected_case'],'workbook')

    def test_consistent_reported_levels_support_changes_in_both_directions(self):
        for forecast,expected in ((8.,2.),(12.,-2.)):
            e=example([10.]*32,forecast=forecast)
            decision=run(e)['decision']
            self.assertEqual(decision['selected_case'],'reported-operating-adjustment')
            self.assertEqual(decision['suggested_change_mcm_d'],expected)
            selected=next(case for case in decision['cases'] if case['id']==decision['selected_case'])
            self.assertEqual(selected['estimated_months'],[])
            self.assertIn('not proof',selected['counter_evidence'][0])

    def test_nearest_consistent_reference_not_extreme_or_national_target(self):
        e=example([8.+index*.05 for index in range(32)],forecast=7.)
        decision=run(e)['decision']
        selected=next(case for case in decision['cases'] if case['id']==decision['selected_case'])
        self.assertEqual(selected['id'],'reported-operating-adjustment')
        self.assertAlmostEqual(selected['forecast_mcm_d'],9.5)
        for total in (-100.,0.,100.):
            e[4]['forecast_mcm_d']=total
            self.assertEqual(run(e)['decision']['suggested_forecast_mcm_d'],9.5)

    def test_estimated_or_stale_history_cannot_establish_operating_adjustment(self):
        for dependence in ('source_type','independent_observation'):
            e=example([10.]*32,forecast=8.)
            for point in e[2]['history']:
                point[dependence]='Estimated actuals' if dependence=='source_type' else False
            self.assertEqual(run(e)['decision']['suggested_change_mcm_d'],0.)
        e=example([10.]*32,forecast=8.)
        e[2]['history']=e[2]['history'][:-2]
        self.assertEqual(run(e)['decision']['suggested_change_mcm_d'],0.)

    def test_broad_recommendation_preserves_manual_seasonal_and_recovery_judgements(self):
        for family in ('historical seasonal average','manual or bespoke growth assumption',
                'unresolved custom construction','specialised model'):
            e=example([10.]*32,forecast=8.)
            e[1]['forecast_construction']=family
            self.assertEqual(run(e)['decision']['suggested_change_mcm_d'],0.)
        e=example([10.]*32,forecast=8.)
        e[1]['existing_manual_mcm_d']=-2.
        self.assertEqual(run(e)['decision']['suggested_change_mcm_d'],0.)
        e=example([10.]*30+[5.,5.],forecast=10.)
        self.assertEqual(run(e)['decision']['suggested_change_mcm_d'],0.)

    def test_P01_core_repair_retains_unequal_manual_offsets(self):
        e=example(forecast=7.)
        e[0]['profile_diagnostics']={'forecast_profile':{'isolated_forecast_dip':True,
            'lookup_cells':[{'value':.58},{'value':.30},{'value':.56}],
            'scale_mcm_d':6.55,'manual_component_mcm_d':5.}}
        r=run(e); self.assertAlmostEqual(r['decision']['suggested_forecast_mcm_d'],(.58+.56)/2*6.55+5.)

    def test_P02_documented_dip_is_not_smoothed(self):
        e=example(); e[0]['profile_diagnostics']={'forecast_profile':{'isolated_forecast_dip':True}}
        e[3].append({'id':'planned','published_at':'2026-09-01','effective_from':'2026-10-01','profile_dip_explained':True})
        r=run(e); self.assertEqual(r['decision']['suggested_change_mcm_d'],0.)
        self.assertFalse(any(c['id']=='profile-core-repair' for c in r['decision']['cases']))

    def test_A01_helper_is_not_promoted_to_actual(self):
        e=example(); e[2]['history'][-1].update(model_is_actual=False,model_value=20.,model_cell='helper')
        e[3].append({'id':'scope','published_at':'2026-10-01','effective_from':'2026-10-01','comparison_scope_unresolved':True})
        r=run(e); self.assertIsNone(r['decision']['suggested_change_mcm_d'])
        self.assertTrue(any('remains modelled' in c for c in r['generated_evidence']['counter_evidence']))

    def test_A02_existing_addition_is_compared_in_adjusted_baseline(self):
        e=example([10.]*32,forecast=10.); e[1]['existing_manual_mcm_d']=2.5
        r=run(e); self.assertEqual(r['decision']['suggested_change_mcm_d'],0.)
        self.assertEqual(next(c for c in r['decision']['cases'] if c['id']=='manual-input-review')['forecast_mcm_d'],7.5)

    def test_A03_analytical_recovery_is_not_capped_at_25_percent(self):
        e=example([4.]*32,forecast=1.)
        self.assertGreater(run(e)['decision']['upper_review_mcm_d'],1.25)

    def test_F01_compatible_capacity_limits_the_case(self):
        e=example([12.]*32,forecast=10.); r=run(e)
        e[0]['verified_operating_limits']={'evidence':'Synthetic capacity','unit':'mcm/d','month':'2026-10','maximum_mcm_d':11.}
        r=adapter.constrained(e[0],r,e[4],{'events':{'available':False,'data':None}})
        self.assertEqual(r['decision']['upper_review_mcm_d'],11.); self.assertIsNotNone(r['decision']['physical_limit'])
        latest=next(c for c in r['decision']['cases'] if c['id']=='latest')
        self.assertEqual(latest['trace']['requested_rate_mcm_d'],12.)
        self.assertEqual(latest['trace']['rate_mcm_d'],11.)
        self.assertEqual(latest['trace']['full_month_volume_mcm'],11.*31)

    def test_F02_missing_capacity_remains_conditional_not_zero(self):
        r=run(example()); self.assertIsNone(r['decision']['physical_limit']); self.assertGreater(r['decision']['upper_review_mcm_d'],0.)

    def test_F03_shared_headroom_checked_jointly(self):
        def e(change): return {'field_change_mcm_d':change,'feasibility':{'shared_capacity_checks':[
            {'asset':'Shared','available_headroom_mcm_d':2.,'field_response_mcm_d_per_mcm_d':1.}]}}
        self.assertTrue(rules.joint_capacity_supported([e(1.5)])); self.assertFalse(rules.joint_capacity_supported([e(1.5),e(1.5)]))

    def test_F04_unsafe_control_keeps_numeric_cases(self):
        e=example(); r=adapter.constrained(e[0],run(e),e[4],{'events':{'available':False,'data':None}})
        adapter.control_option({},100,e[0],r,e[4],{'field_maintenance':[]})
        self.assertTrue(r['decision']['cases']); self.assertEqual(r['decision']['execution_status'],'Conditional net field scenario')
        self.assertIsNone(r['decision']['excel_control_range'])

    def test_F05_nonlinear_aggregate_uses_simulator(self):
        book,fields,d,e=fixture(values=(6.,),factor=2.)
        changed=candidates.simulate(book,100,[{'cell':fields[0]['cell'],'after':fields[0]['manual_component_mcm_d']+1.}],fields,[])
        self.assertAlmostEqual(changed['gassco_change_mcm_d'],2.)
        # The same simulator preserves a clipped aggregate's nonlinear response.
        book['sheets'][production.SHEET]['HN100'].update(formula='=MIN(HG100*2,13)',value=12.)
        book['sheets'][production.SHEET]['HM100'].update(value=12.*31/1000)
        changed=candidates.simulate(book,100,[{'cell':fields[0]['cell'],'after':fields[0]['manual_component_mcm_d']+1.}],fields,[])
        self.assertAlmostEqual(changed['gassco_change_mcm_d'],1.)

    def test_T01_full_month_and_remaining_rates_differ(self):
        self.assertAlmostEqual(cases.integrated_rate({'2026-10-29':3.,'2026-10-30':3.,'2026-10-31':3.},'2026-10'),9/31)

    def test_T02_unknown_gas_day_finality_not_promoted(self):
        e=example(); r=run(e)
        self.assertEqual(r['generated_evidence']['source']['history'][-1]['quality'],'unverified')
        with self.assertRaises(ValueError): cases.integrated_rate({'2026-11-01':3.},'2026-10')

    def test_T03_leap_month_day_weighting(self):
        self.assertEqual(cases.integrated_rate({f'2024-02-{i:02}':2. for i in range(1,30)},'2024-02'),2.)
        self.assertAlmostEqual(sum(10.*calendar.monthrange(2024,m)[1] for m in range(1,13))/1000,3.66)

    def test_V01_future_fact_is_not_available_at_origin(self):
        facts={'facts':[{'id':'future','fields':['Synthetic field'],'published_at':'2026-11-01','effective_from':'2026-10-01'}]}
        self.assertEqual(field_knowledge.applicable('Synthetic field','2026-10-28',facts),[])

    def test_V02_revised_source_label_is_preserved(self):
        self.assertIn('Revised',run(example())['generated_evidence']['operating']['information_timing'])

    def test_V03_aggregate_actuals_are_not_field_actuals(self):
        e=example(); self.assertIsNone(rules.remaining(e[0],e[4],12.)['field_remaining_days_rate_mcm_d'])

    def test_X01_conflicting_dated_facts_are_retained(self):
        e=example(); e[3].extend([{'id':'a','published_at':'2026-01-01','effective_from':'2026-01-01','text':'plateau'},
            {'id':'b','published_at':'2026-02-01','effective_from':'2026-02-01','text':'decline'}])
        self.assertEqual(len(run(e)['curated_context']),2)

    def test_X02_no_notice_is_not_zero_loss(self):
        self.assertIsNone(cases.capacity_loss(None,None)); self.assertIsNone(cases.capacity_loss(4.,None))

    def test_I01_residual_does_not_size_or_direct_independent_cases(self):
        a=example(); b=deepcopy(a); a[4]['national_residual']=100.; b[4]['national_residual']=-100.
        self.assertEqual(run(a),run(b))

    def test_I02_display_rounding_does_not_enter_calculation(self):
        e=example(); a=run(e); display=f"{a['decision']['upper_review_mcm_d']:.2f}"
        self.assertTrue(display); self.assertEqual(a,run(deepcopy(e)))

    def test_I03_aggregate_unplanned_is_not_deducted_again(self):
        r=run(example()); self.assertTrue(all(c['includes_aggregate_unplanned'] is False for c in r['decision']['cases']))

    def test_I04_offline_replay_is_byte_deterministic(self):
        e=example(); self.assertEqual(json.dumps(run(e),sort_keys=True),json.dumps(run(deepcopy(e)),sort_keys=True))

    def test_I05_fact_change_changes_identity_without_changing_old_record(self):
        e=example(); old=run(e); saved=json.dumps(old,sort_keys=True)
        e[3].append({'id':'changed','published_at':'2026-10-01','effective_from':'2026-10-01','comparison_scope_unresolved':True})
        self.assertNotEqual(run(e),old); self.assertEqual(json.dumps(old,sort_keys=True),saved)


if __name__=='__main__': unittest.main()
