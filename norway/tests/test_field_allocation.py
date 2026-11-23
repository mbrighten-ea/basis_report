"""Suitability, bounded exact allocation, maintenance reconciliation and profiles."""
from copy import deepcopy
import unittest

from norway import case_review,field_allocation as allocation,field_construction,field_maintenance
from norway.tests.test_case_catalogue import example,run


def candidate(col='A',maximum=.7,priority=2,mode='continuous',current=5.):
    return {'column':col,'field':col,'case_id':col+'-case','priority':priority,'mode':mode,
        'workbook_mcm_d':current,'endpoint_mcm_d':current+maximum,'maximum_change_mcm_d':maximum,
        'ranking_key':[priority,col],'ranking_reason':'Synthetic suitability evidence'}


def simulator(limit=None,nonlinear=False):
    def simulate(values):
        deltas={col:v-5. for col,v in values.items()}
        if limit is not None and sum(deltas.values())>limit+1e-10: raise ValueError('Verified shared headroom exceeded')
        total=sum(deltas.values())
        effect=total+.15*total**2 if nonlinear else total
        return {'gassco_change_mcm_d':effect,'gassco_mcm_d':100.+effect}
    return simulate


def ranked_example(name='A',values=None,forecast=6.,manual=0.):
    e=example(values or [10.]*32,forecast)
    e[0].update(field=name,column=name,pipeline_coefficient=1.)
    e[1]['existing_manual_mcm_d']=manual
    record=run(e)
    record['decision']['executable_control_range']={'minimum_forecast_mcm_d':forecast*.75,'maximum_forecast_mcm_d':forecast*1.25}
    option={'changes':[{'cell':name,'after':0.}],'scenario_available':True}
    return e[0],record,option


class AllocationTests(unittest.TestCase):
    def test_exact_target_and_partial_continuous_final_field(self):
        p=allocation.allocate([candidate('A',.7),candidate('B',.8),candidate('C',.3)],1.2,simulator())
        self.assertTrue(p['complete']); self.assertAlmostEqual(p['recommended_total_mcm_d'],1.2,places=8)
        self.assertAlmostEqual(p['allocations']['A']['change_mcm_d'],.7)
        self.assertAlmostEqual(p['allocations']['B']['change_mcm_d'],.5)
        self.assertNotIn('C',p['selected_forecasts'])

    def test_discrete_correction_is_not_sliced_to_fill(self):
        p=allocation.allocate([candidate('A',.7,1,'discrete'),candidate('B',.8)],.5,simulator())
        self.assertNotIn('A',p['allocations']); self.assertAlmostEqual(p['allocations']['B']['change_mcm_d'],.5)
        self.assertTrue(p['trace'])

    def test_insufficient_capacity_reports_gap(self):
        p=allocation.allocate([candidate('A',.7)],1.2,simulator())
        self.assertFalse(p['complete']); self.assertAlmostEqual(p['remaining_mcm_d'],.5)

    def test_negative_target_is_symmetric(self):
        p=allocation.allocate([candidate('A',-.7),candidate('B',-.8)],-1.2,simulator())
        self.assertTrue(p['complete']); self.assertAlmostEqual(p['allocations']['B']['change_mcm_d'],-.5)

    def test_nonlinear_joint_response_uses_exact_simulation(self):
        p=allocation.allocate([candidate('A',.7),candidate('B',.8)],1.2,simulator(nonlinear=True))
        self.assertTrue(p['complete']); self.assertAlmostEqual(p['recommended_total_mcm_d'],1.2,places=8)
        self.assertNotAlmostEqual(sum(a['change_mcm_d'] for a in p['allocations'].values()),1.2,places=3)

    def test_shared_limit_exhaustion_not_invented_capacity(self):
        p=allocation.allocate([candidate('A',.7),candidate('B',.8)],1.2,simulator(limit=.9))
        self.assertAlmostEqual(p['recommended_total_mcm_d'],.9,places=7)
        self.assertAlmostEqual(p['remaining_mcm_d'],.3,places=7)

    def test_manual_exclusion_and_pinned_value_are_preserved(self):
        p=allocation.allocate([candidate('A',.7),candidate('B',.8),candidate('C',.8)],1.2,simulator(),{'B':5.3},['A'])
        self.assertEqual(p['selected_forecasts']['B'],5.3); self.assertNotIn('A',p['selected_forecasts'])
        self.assertAlmostEqual(p['remaining_mcm_d'],.1)

    def test_duplicate_case_cannot_allocate_same_field_twice(self):
        p=allocation.allocate([candidate('A',.7),candidate('A',.8)],1.2,simulator())
        self.assertEqual(len(p['allocations']),1); self.assertAlmostEqual(p['recommended_total_mcm_d'],.7)

    def test_small_combination_retry_can_leave_out_discrete_blocker(self):
        def simulate(values):
            if 'A' in values and 'B' in values: raise ValueError('Incompatible shared programme')
            return simulator()(values)
        p=allocation.allocate([candidate('A',.7,1,'discrete'),candidate('B',1.2)],1.2,simulate)
        self.assertTrue(p['complete']); self.assertNotIn('A',p['allocations']); self.assertIn('B',p['allocations'])

    def test_stronger_evidence_ranks_above_larger_balancing_option(self):
        a=ranked_example('Strong',forecast=6.)
        b=ranked_example('Large',forecast=100.,values=[110.]*32,manual=10.)
        ranked,rows=allocation.rank([b[0],a[0]],[b[1],a[1]],{'Large':b[2],'Strong':a[2]},1.)
        self.assertEqual(ranked[0]['column'],'Strong'); self.assertEqual(ranked[0]['priority'],2)
        self.assertGreater(max(c['maximum_change_mcm_d'] for c in ranked if c['column']=='Large'),ranked[0]['maximum_change_mcm_d'])

    def test_unresolved_scope_and_unsafe_controls_are_excluded(self):
        a=ranked_example(); a[1]['generated_evidence']['scope_issues']=['Licence versus host scope unresolved']
        choices,reason=allocation.directional_cases(*a,1)
        self.assertFalse(choices); self.assertIn('scope',reason[0])
        a=ranked_example(); a[2]['scenario_available']=False
        self.assertFalse(allocation.directional_cases(*a,1)[0])

    def test_rank_stable_and_independent_cases_do_not_change_with_residual(self):
        a=ranked_example('A'); b=ranked_example('B'); before=deepcopy(a[1])
        r1,_=allocation.rank([a[0],b[0]],[a[1],b[1]],{'A':a[2],'B':b[2]},1.)
        r2,_=allocation.rank([b[0],a[0]],[b[1],a[1]],{'B':b[2],'A':a[2]},100.)
        self.assertEqual(r1,r2); self.assertEqual(before,a[1])

    def test_stale_or_opposite_evidence_is_not_directional_capacity(self):
        a=ranked_example(values=[4.]*32,forecast=6.)
        self.assertFalse(allocation.directional_cases(*a,1)[0]); self.assertTrue(a[1]['decision']['cases'])
        a=ranked_example(); a[1]['generated_evidence']['operating']['source_lag_months']=10
        self.assertFalse(allocation.directional_cases(*a,1)[0])

    def test_provisional_and_existing_manual_evidence_lower_suitability(self):
        a=ranked_example()
        for p in a[1]['generated_evidence']['operating']['eligible_history']: p['quality']='provisional'
        self.assertEqual(allocation.directional_cases(*a,1)[0][0]['priority'],3)
        b=ranked_example(manual=2.)
        self.assertEqual(allocation.directional_cases(*b,1)[0][0]['priority'],4)

    def test_genuine_seasonal_construction_is_not_resized_to_summer_output(self):
        e=example(([8.,8.,8.,6.,4.,4.,4.,5.,6.,7.,8.,9.]*3)[:32],forecast=11.)
        e[1]['forecast_construction']='historical seasonal average'
        r=run(e)
        self.assertEqual(r['generated_evidence']['operating']['operating_behaviour'],'seasonal/swing operation')
        seasonal=next(c for c in r['decision']['cases'] if c['id']=='seasonal-programme-sensitivity')
        self.assertFalse(seasonal['allocation_eligible'])
        r['decision']['executable_control_range']={'minimum_forecast_mcm_d':8.25,'maximum_forecast_mcm_d':13.75}
        option={'changes':[{'cell':'J','after':0.}],'scenario_available':True}
        self.assertFalse(allocation.directional_cases(e[0],r,option,-1)[0])


class MaintenanceAndProfileTests(unittest.TestCase):
    def test_net_history_is_not_deducted_twice(self):
        e=example([10.]*32,forecast=8.)
        e[1]['explicit_deduction']={'gross_mcm_d':10.,'effective_deduction_mcm_d':2.}
        r=run(e)
        self.assertEqual(next(c for c in r['decision']['cases'] if c['id']=='latest')['forecast_mcm_d'],10.)
        self.assertFalse(r['generated_evidence']['historical_evidence_range']['directly_comparable_to_forecast'])
        self.assertIsNone(r['decision']['lower_review_mcm_d'])

    def test_remaining_loss_revision_preserves_elapsed_and_aggregate_overlap(self):
        field={'column':'J','verified_maintenance_reconciliation':{'verified':True,'scope':'licence-field gas',
            'column':'J','unit':'mcm/d','month':'2026-10','available_at':'2026-10-28','evidence':'Metered loss and agreed embedded attribution',
            'aggregate_overlap_resolved':True,'included_in_aggregate_outlook':False,
            'daily_revised_loss_mcm_d':{'2026-10-30':3.,'2026-10-31':3.},
            'daily_embedded_loss_mcm_d':{'2026-10-30':1.,'2026-10-31':1.}}}
        loss=field_maintenance.incremental_loss(field,'2026-10-29')
        self.assertEqual(loss['loss_volume_mcm'],4.); self.assertAlmostEqual(loss['full_month_change_mcm_d'],-4/31)
        field['verified_maintenance_reconciliation']['included_in_aggregate_outlook']=True
        self.assertIn('blocked',field_maintenance.incremental_loss(field,'2026-10-29'))
        field['verified_maintenance_reconciliation']['available_at']='2026-10-30'
        self.assertIsNone(field_maintenance.incremental_loss(field,'2026-10-29'))

    def test_verified_maintenance_revision_changes_case_not_baseline(self):
        e=example(forecast=8.); e[1]['maintenance_comparison']={'verified_incremental_loss':{
            'full_month_change_mcm_d':-.3,'basis':'Remaining matched loss after embedded amount','evidence':'Verified field gas loss'}}
        r=run(e)
        self.assertEqual(r['decision']['cases'][0]['forecast_mcm_d'],8.)
        self.assertAlmostEqual(r['decision']['suggested_forecast_mcm_d'],7.7)

    def test_capacity_notice_is_not_gas_loss_and_future_facts_excluded(self):
        field={'column':'J','verified_maintenance_reconciliation':{'verified':True,'scope':'capacity','unit':'mcm/d'}}
        self.assertIsNone(field_maintenance.incremental_loss(field,'2026-10-29'))

    def test_different_workbook_profiles_ages_scales_and_manuals_reproduce(self):
        def c(value,formula=None): return {'value':value,'formula':formula}
        book={'sheets':{'Production mcm_d':{},'Depletion Profiles':{'B1':c(1.),'B2':c(.8),'C1':c(.9),'C2':c(.6)}}}
        sheet=book['sheets']['Production mcm_d']
        for col,profile,age,scale,manual in [('J','B',1,10.,2.),('K','C',2,8.,-1.)]:
            value=book['sheets']['Depletion Profiles'][profile+str(age)]['value']*scale+manual
            sheet.update({col+'6':c('2025-01-01'),col+'7':c(scale),col+'8':c(age),
                col+'100':c(value,f"=${col}$7*INDEX('Depletion Profiles'!${profile}$1:${profile}$2,${col}$8){manual:+g}")})
            field={'column':col,'cached_mcm_d':value,'formula':sheet[col+'100']['formula']}
            reproduced=field_construction.reproduce(book,100,field)
            self.assertTrue(reproduced['verified']); self.assertAlmostEqual(reproduced['recalculated_mcm_d'],value)
            self.assertIn('Depletion Profiles!'+profile+str(age),reproduced['trace'])

    def test_source_boundary_revision_preserves_offsets_once(self):
        def c(value,formula=None): return {'value':value,'formula':formula}
        book={'sheets':{'Production mcm_d':{'J100':c(8.,'=MAX(L100-K100,0)'),
            'L100':c(10.),'K100':c(2.,'=maintenance!B1+3-2')},'maintenance':{'B1':c(1.)}}}
        field={'column':'J','cached_mcm_d':8.}
        self.assertTrue(field_construction.reproduce(book,100,field)['verified'])
        revised=field_construction.reproduce(book,100,field,{'maintenance!B1':.5})
        self.assertAlmostEqual(revised['recalculated_mcm_d'],8.5)


if __name__=='__main__': unittest.main()
