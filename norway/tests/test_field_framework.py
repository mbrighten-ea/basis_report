"""Accounting and evidence tests independent of private workbook availability."""
import unittest
from copy import deepcopy
from norway import field_ranges, field_scenarios, net_field_scenarios, field_allocation, case_review
from norway.tests.test_field_workflow import model_for
from norway.tests.test_candidates import fixture
from norway.tests.test_case_catalogue import example, run


def observations(count=24,decline=False):
    points=[]
    for i in range(count):
        expected=10.-i*.1 if decline else 10.
        points.append({'month':f'{2024+i//12}-{i%12+1:02}',
            'expected_profile_mcm_d':expected,'mcm_d':expected*(.9+(i%5)*.05),
            'source_type':'Reported actuals','independent_observation':True})
    return points


class ProfileRanges(unittest.TestCase):
    def test_reported_percentiles_and_narrower_sensitivity(self):
        r=field_ranges.comparable_range(observations(),10.,'2026-01')
        self.assertTrue(r['available']);self.assertEqual(r['count'],24)
        self.assertLess(r['lower_mcm_d'],10.);self.assertGreater(r['upper_mcm_d'],10.)
        self.assertGreaterEqual(r['sensitivity']['lower_mcm_d'],r['lower_mcm_d'])
        self.assertLessEqual(r['sensitivity']['upper_mcm_d'],r['upper_mcm_d'])

    def test_estimates_and_maintenance_never_supply_required_observations(self):
        points=observations(14)
        points[0]['source_type']='Estimated actuals';points[1]['independent_observation']=False
        points[2]['maintenance_disruption']=True
        r=field_ranges.comparable_range(points,10.,'2026-01')
        self.assertEqual(r['count'],11);self.assertFalse(r['available']);self.assertIsNone(r['lower_mcm_d'])

    def test_event_and_regime_filter_is_explicit(self):
        r=field_ranges.comparable_range(observations(),10.,'2026-01',
            [{'regime_from':'2024-06'}],[{'start':'2025-01-01','end_inclusive':'2025-03-02'}])
        self.assertEqual(r['count'],16)
        self.assertEqual(len(r['excluded']),8)

    def test_actual_depletion_profile_not_replaced_with_generic_decline(self):
        points=observations(decline=True)
        for p in points:p['mcm_d']=p['expected_profile_mcm_d']
        r=field_ranges.comparable_range(points,7.,'2026-01')
        self.assertEqual(r['lower_mcm_d'],7.);self.assertEqual(r['upper_mcm_d'],7.)

    def test_manual_included_once_and_asymmetric_or_one_sided_range(self):
        points=observations()
        for i,p in enumerate(points):p['mcm_d']=p['expected_profile_mcm_d']*(1.05+i*.001)
        r=field_ranges.comparable_range(points,12.,'2026-01',manual=2.)
        self.assertGreater(r['lower_mcm_d'],12.)
        self.assertAlmostEqual(r['lower_mcm_d'],10.*(1.05+2.3*.001)+2.)

    def test_unknown_profile_never_becomes_zero(self):
        points=observations()
        for p in points:p.pop('expected_profile_mcm_d')
        r=field_ranges.comparable_range(points,10.,'2026-01')
        self.assertFalse(r['available']);self.assertIsNone(r['upper_mcm_d'])

    def test_historical_actual_branches_are_not_used_as_profile_predictions(self):
        f=fixture(values=(6.,))
        model,bundle,books,options=model_for(f)
        record=bundle['production']['field_reviews'][0]
        points=record['generated_evidence']['source']['profile_comparisons']
        self.assertTrue(points)
        self.assertTrue(all(p['expected_profile_mcm_d']==6. for p in points))
        self.assertTrue(any(p['mcm_d']!=p['expected_profile_mcm_d'] for p in points))

    def test_delayed_recovery_daily_profile_is_volume_weighted_and_reconciled(self):
        e=example([10.]*32,10.)
        baseline={f'2026-10-{d:02}':10. for d in range(1,32)}
        revised={d:(4. if int(d[-2:])<=5 else 10.) for d in baseline}
        fact={'id':'dated','published_at':'2026-10-01','effective_from':'2026-10-01',
            'scope':'licence-field gas','unit':'mcm/d','source':'Synthetic dated gas evidence',
            'net_daily_alternatives':[{'id':'delayed','baseline_daily_mcm_d':baseline,
                'alternative_daily_mcm_d':revised,'baseline_reconciled':True,'overlap_reconciled':True,
                'basis':'Five-day delay at measured 4 mcm/d rather than 10'}]}
        e[3].append(fact);r=run(e)
        case=next(c for c in r['decision']['cases'] if c['id']=='daily-operating-dated-delayed')
        self.assertAlmostEqual(case['forecast_mcm_d'],10.-30/31)
        self.assertEqual(r['decision']['suggested_change_mcm_d'],0.)
        self.assertFalse(case['allocation_eligible'])
        fact['net_daily_alternatives'][0]['baseline_reconciled']=False
        self.assertFalse(any(c['id'].startswith('daily-operating') for c in run(e)['decision']['cases']))

    def test_seasonal_weighting_keeps_manual_and_reported_scope(self):
        e=example([10.]*32,8.5)
        e[1].update(forecast_construction='historical seasonal average',existing_manual_mcm_d=.5,
            historical_references=[{'month':m,'value':v} for m,v in [('2024-01',6.),('2024-02',8.),('2024-03',10.)]])
        for p in e[2]['history']:
            if p['month'] in ('2024-01','2024-02','2024-03'):p['mcm_d']={'2024-01':6.,'2024-02':8.,'2024-03':10.}[p['month']]
        r=run(e);cases=[c for c in r['decision']['cases'] if c['id'].startswith('seasonal-omit')]
        self.assertEqual(sorted(c['forecast_mcm_d'] for c in cases),[7.5,8.5,9.5])
        self.assertTrue(all(c['scenario_eligible'] and not c['allocation_eligible'] for c in cases))


class NetFieldScenarios(unittest.TestCase):
    def test_no_excel_control_signed_delta_and_exact_aggregate(self):
        f=fixture(values=(6.,6.));f[1][0].pop('sensitivity_mcm_d_per_unit',None)
        model,b,books,o=model_for(f)
        self.assertFalse(o['J']['excel_mapping']['verified']);self.assertTrue(field_scenarios.executable(o['J']))
        model['field_choices']['J'].update(include=True,forecast=5.7)
        self.assertTrue(field_scenarios.update(model,b,books,o))
        self.assertAlmostEqual(model['simulation']['gassco_change_mcm_d'],-.3)
        self.assertEqual(model['simulation']['changes'],[])
        self.assertEqual(model['simulation']['scenario_accounting'],net_field_scenarios.VERSION)

    def test_wider_edit_has_no_fictitious_25_percent_physical_bound(self):
        model,b,books,o=model_for(fixture(values=(6.,)))
        model['field_choices']['J'].update(include=True,forecast=20.)
        self.assertTrue(field_scenarios.update(model,b,books,o))
        self.assertIn('Wider exploratory',model['simulation']['field_assumptions'][0]['range_classification'])
        self.assertIsNone(o['J']['field_evaluations'][0]['adjustment_range']['maximum_forecast_mcm_d'])

    def test_duplicate_or_signed_aggregate_scope_blocks_scenarios(self):
        for factor in (0.,-1.,2.):
            model,b,books,o=model_for(fixture(values=(6.,),factor=factor))
            self.assertFalse(field_scenarios.executable(o.get('J',{})))
        model,b,books,o=model_for(fixture(values=(6.,)))
        b['production']['field_registry'][0]['independent_accounting']=False
        model['field_choices']['J'].update(include=True,forecast=5.7)
        self.assertFalse(field_scenarios.update(model,b,books,o))

    def test_scenario_aggregate_matches_full_publication_path_without_expanding_it(self):
        from norway import production
        f=fixture(values=(6.,6.));model,b,books,o=model_for(f)
        model['field_choices']['J'].update(include=True,forecast=5.7)
        self.assertTrue(field_scenarios.update(model,b,books,o))
        full=production.downstream(books['production'],100,{'J100':5.7})
        self.assertAlmostEqual(model['simulation']['gassco_mcm_d'],full['HN100'])
        # An irrelevant publication-only UDF must still be rejected by the full
        # verifier, while net-field accounting remains independently verifiable.
        books['production']['sheets']['Production mcm_d']['IB100']={'value':0.,'formula':'=UNSUPPORTED_PUBLICATION_FUNCTION(1)'}
        self.assertFalse(production.aggregate_check(books['production'],100)['verified'])
        self.assertTrue(production.aggregate_check(books['production'],100,include_publication=False)['verified'])
        self.assertTrue(field_scenarios.update(model,b,books,o))

    def test_literal_national_cap_uses_actual_joint_formula(self):
        f=fixture(values=(6.,));s=f[0]['sheets']['Production mcm_d']
        s['HN100']['formula']='=MIN(HG100,7)'
        model,b,books,o=model_for(f)
        model['field_choices']['J'].update(include=True,forecast=8.)
        self.assertTrue(field_scenarios.update(model,b,books,o))
        self.assertAlmostEqual(model['simulation']['gassco_change_mcm_d'],1.)
        self.assertEqual(model['active_fields']['J'],8.)

    def test_saved_signed_workspace_roundtrip_and_unselected_values(self):
        model,b,books,o=model_for(fixture(values=(6.,6.)))
        model['field_choices']['J'].update(include=True,forecast=5.7)
        model['field_choices']['K'].update(include=False,forecast=8.)
        self.assertTrue(field_scenarios.update(model,b,books,o))
        saved=deepcopy(model['simulation']);saved['field_workspace']=field_scenarios.workspace_export(model)
        restored={'simulation':saved};field_scenarios.restore_choices(restored,b,o)
        self.assertTrue(field_scenarios.update(restored,b,books,o))
        self.assertEqual(restored['active_fields'],{'J':5.7})
        self.assertEqual(restored['field_choices']['K']['forecast'],8.)
        self.assertAlmostEqual(restored['simulation']['gassco_change_mcm_d'],-.3)

    def test_manual_snapshot_verification_accepts_net_outputs_without_input_mapping(self):
        from contextlib import contextmanager
        from unittest.mock import patch
        from norway import review, policy
        model,b,books,o=model_for(fixture(values=(6.,)))
        model['field_choices']['J'].update(include=True,forecast=5.7)
        self.assertTrue(field_scenarios.update(model,b,books,o))
        proposal={**model['simulation'],'policy_version':policy.VERSION}
        run={'sources':{'production':{'sha256':'original'}},'reporting_month':'2026-10'}
        changed=deepcopy(books)
        for ref,v in proposal['predicted_cells'].items():
            sheet,address=ref.rsplit('!',1);changed['production']['sheets'][sheet][address]['value']=v
        @contextmanager
        def opened(*args,**kwargs):yield {'id':'edited','sources':{'production':{'sha256':'edited'}}},changed
        with patch('norway.review.history.proposal',return_value=(proposal,run)),patch('norway.review.opened',opened),patch('norway.review.validate',return_value={'production_aggregate':{'verified':True}}):
            result=review.verify(None,'draft')
        self.assertTrue(result['matches']);self.assertFalse(result['publication_verified'])
        self.assertIn('input implementation unverified',result['scope'])

    def test_independent_upward_correction_keeps_separate_downward_alternative(self):
        from norway.tests.test_field_allocation import ranked_example
        f,r,o=ranked_example(forecast=6.)
        r['decision']['suggested_change_mcm_d']=.5
        r['decision']['cases'].append({'id':'weak-down','kind':'operating-reference revision',
            'forecast_mcm_d':5.,'support':['Synthetic'],'counter_evidence':[], 'assumption_replaced':'Synthetic'})
        self.assertTrue(field_allocation.directional_cases(f,r,o,-1)[0])
        self.assertEqual(r['decision']['suggested_change_mcm_d'],.5)
        self.assertTrue(field_allocation.directional_cases(f,r,o,-1,False)[0])

    def test_independent_correction_survives_opposite_national_residual(self):
        model,b,books,o=model_for(fixture(values=(6.,)))
        r=b['production']['field_reviews'][0];r['decision'].update(suggested_forecast_mcm_d=6.4,suggested_change_mcm_d=.4,selected_case='synthetic-independent')
        r['decision']['cases'].append({'id':'synthetic-independent','kind':'construction correction',
            'forecast_mcm_d':6.4,'support':['Synthetic dated input error'],'counter_evidence':[],
            'assumption_replaced':'Synthetic input correction'})
        p=field_scenarios.recommended_package(b,books,{'difference_from_workbook_mcm_d':-10.,
            'recommendation_context':{'automatic_balancing_allowed':False}})
        self.assertAlmostEqual(p['recommended_total_mcm_d'],.4)
        self.assertAlmostEqual(p['remaining_mcm_d'],-10.4)
        self.assertAlmostEqual(p['independent_total_mcm_d'],.4)
        self.assertEqual(p['optional_balancing_total_mcm_d'],0.)

    def test_independent_overshoot_does_not_flip_directional_alternatives(self):
        model,b,books,o=model_for(fixture(values=(6.,)))
        r=b['production']['field_reviews'][0]
        r['decision'].update(suggested_forecast_mcm_d=6.4,suggested_change_mcm_d=.4,selected_case='synthetic-independent')
        r['decision']['cases'].append({'id':'synthetic-independent','kind':'construction correction',
            'forecast_mcm_d':6.4,'support':['Synthetic input error'],'counter_evidence':[],
            'assumption_replaced':'Synthetic input correction'})
        p=field_scenarios.recommended_package(b,books,{'difference_from_workbook_mcm_d':.1})
        self.assertAlmostEqual(p['recommended_total_mcm_d'],.4)
        self.assertAlmostEqual(p['remaining_mcm_d'],-.3)
        self.assertTrue(all(row['direction']==1 for row in p['inventory']))


if __name__=='__main__':unittest.main()
