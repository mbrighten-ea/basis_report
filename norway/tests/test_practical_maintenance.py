"""Pragmatic headroom screening and non-duplicated downside scenarios."""
import calendar
import copy
import unittest
from unittest.mock import patch

from norway.tests.test_maintenance_residual import dated_scenario, flat_calendar
from norway import forecast,production,ui
from norway.tests import test_workflow_visuals as fixtures
from streamlit.testing.v1 import AppTest


class PracticalMaintenanceTests(unittest.TestCase):
    def setUp(self):
        fixture=fixtures.WorkflowVisualTests()
        fixture.setUp()
        self.bundle,self.d,self.daily=fixture.bundle,fixture.d,fixture.daily
        self.risk={'supported':True,'central_remaining_mcm_d':2.8741,
            'empirical_10_90_remaining_mcm_d':[.8153333333333334,5.959716666666666]}
        self.headroom={'asset':'Illustrative bottleneck, not an observed asset',
            'effective_capacity_mcm_d':100.,'normal_throughput_mcm_d':75.,
            'baseline_unavailability_mcm_d':20.,'future_known_unavailability_mcm_d':20.,
            'exposure_share_pct':100.,'basis':'Illustrative analyst inputs; effective capacity includes routing alternatives'}

    def test_headroom_absorbs_nonbinding_outages_then_limits_output(self):
        a=forecast.capacity_headroom(100,75,20,0)
        self.assertEqual(a['known_available_capacity_mcm_d'],80)
        self.assertEqual(a['known_potential_loss_mcm_d'],0)
        self.assertEqual(forecast.capacity_headroom(100,75,20,2.87)['incremental_production_loss_mcm_d'],0)
        b=forecast.capacity_headroom(100,75,20,10)
        self.assertEqual(b['available_after_addition_mcm_d'],70)
        self.assertEqual(b['incremental_production_loss_mcm_d'],5)
        self.assertEqual(forecast.capacity_headroom(100,75,40,10)['incremental_production_loss_mcm_d'],10)
        self.assertEqual(forecast.capacity_headroom(100,75,20,200)['incremental_production_loss_mcm_d'],75)
        for args in ((100,101,0,2),(100,75,101,2),(0,0,0,1),(100,75,-1,1),(100,75,20,float('nan'))):
            with self.assertRaises(ValueError): forecast.capacity_headroom(*args)

    def test_short_binding_outages_are_screened_before_averaging(self):
        samples=[]
        for year in (2023,2024,2025):
            samples.append({'month':f'{year}-10','origin_cutoff':f'{year}-10-27T23:59:59',
                'outcome_cutoff':f'{year}-11-07T23:59:59','complete':True,'remaining_days':4,
                'classification':{'daily_envelope_mcm_d':{f'{year}-10-{i}':v for i,v in zip(range(28,32),(10,0,0,0))}}})
        risk={**self.risk,'central_remaining_mcm_d':2.5,'samples':samples,'sample_count':3,'method':'Mean'}
        e=forecast.maintenance_production_assumption(risk,method='Capacity headroom',headroom=self.headroom)
        self.assertEqual(forecast.capacity_headroom(100,75,20,2.5)['incremental_production_loss_mcm_d'],0)
        self.assertEqual(e['central_production_loss_remaining_mcm_d'],1.25)
        self.assertIn('screened before averaging',e['headroom_timing_basis'])

    def test_headroom_and_known_schedule_are_incremental_to_baseline(self):
        h={**self.headroom,'future_known_unavailability_mcm_d':30.}
        controls={'maintenance_impact_method':'Capacity headroom','maintenance_headroom':h}
        r=dated_scenario(self.d,self.daily,{},self.risk,controls)
        effect=r['maintenance_production_assumption']
        self.assertEqual(effect['scheduled_change_remaining_mcm_d'],5.)
        self.assertAlmostEqual(effect['assumed_production_loss_remaining_mcm_d'],2.8741)
        self.assertAlmostEqual(r['remaining_difference_mcm_d'],(4.651552247112932*19/31)-(5+2.8741)*12/31)
        with self.assertRaises(ValueError): dated_scenario(self.d,self.daily,{},self.risk,{**controls,'scheduled_loss_mcm_d':5})
        h['baseline_unavailability_mcm_d']=30.
        same=dated_scenario(self.d,self.daily,{},self.risk,controls)
        self.assertEqual(same['maintenance_production_assumption']['scheduled_change_remaining_mcm_d'],0)
        self.assertAlmostEqual(same['remaining_difference_mcm_d'],(4.651552247112932*19/31)-2.8741*12/31)

    def test_scheduled_recovery_is_a_positive_independent_operating_change(self):
        h={**self.headroom,'baseline_unavailability_mcm_d':40.}
        c={'maintenance_impact_method':'Capacity headroom','maintenance_headroom':h}
        r=dated_scenario(self.d,self.daily,{},self.risk,c)
        self.assertEqual(r['maintenance_production_assumption']['scheduled_change_remaining_mcm_d'],-15)
        self.assertAlmostEqual(r['known_incremental_production_change_mcm_d'],15*12/31)
        self.assertAlmostEqual(r['remaining_difference_mcm_d'],(4.651552247112932*19/31)+15*12/31)
        self.assertTrue(any(v['full_month_change_mcm_d']>0 for v in r['production_change_components']))

    def test_higher_case_replaces_mean_and_only_increment_is_prudential(self):
        c={'maintenance_loss_share_pct':50.,'maintenance_capacity_case':'Higher'}
        r=dated_scenario(self.d,self.daily,{},self.risk,c,1.)
        e=r['maintenance_production_assumption']
        self.assertAlmostEqual(e['central_production_loss_remaining_mcm_d'],2.8741*.5)
        self.assertAlmostEqual(e['prudential_increment_mcm_d'],(5.959716666666666-2.8741)*.5)
        self.assertAlmostEqual(r['remaining_difference_mcm_d'],(4.651552247112932*19/31)-5.959716666666666*.5*12/31)
        self.assertAlmostEqual(r['central_outlook']['difference_from_workbook_mcm_d'],(4.651552247112932*19/31)-2.8741*.5*12/31)
        self.assertAlmostEqual(r['unexplained_residual_mcm_d'],r['remaining_difference_mcm_d']-1)
        labels=list(ui.bridge_chart(r).layout.xaxis.ticktext)
        self.assertEqual(labels.count('Incremental<br>known maintenance'),1)
        self.assertEqual(labels.count('Unplanned<br>maintenance'),1)
        self.assertNotIn('Outage downside<br>allowance',labels)
        self.assertEqual(labels.count('Field<br>adjustments'),0)
        self.assertAlmostEqual(sum(v['full_month_change_mcm_d'] for v in r['production_change_components']),r['remaining_difference_mcm_d']-r['calendar_comparison']['observed_full_month_effect_mcm_d'])

    def test_direct_loss_fallback_without_history_and_no_selection_are_distinct(self):
        missing={'supported':False,'central_remaining_mcm_d':None}
        c={'maintenance_impact_method':'Direct production loss','maintenance_direct_loss_mcm_d':5.}
        r=dated_scenario(self.d,self.daily,{},missing,c)
        self.assertAlmostEqual(r['remaining_difference_mcm_d'],(4.651552247112932*19/31-5*12/31))
        no=dated_scenario(self.d,self.daily,{},missing,{})
        self.assertIsNone(no['maintenance_production_assumption']['assumed_production_loss_remaining_mcm_d'])
        self.assertIsNone(no['maintenance_cases']['unknown_unplanned']['full_month_change_mcm_d'])
        self.assertFalse(no['maintenance_cases']['unknown_unplanned']['quantified'])
        zero=dated_scenario(self.d,self.daily,{},missing,{**c,'maintenance_direct_loss_mcm_d':0.})
        self.assertEqual(zero['maintenance_production_assumption']['assumed_production_loss_remaining_mcm_d'],0)

    def test_generic_horizons_months_and_field_independence(self):
        for year,month,day in ((2024,2,15),(2026,4,18),(2026,12,24)):
            daily=[{'date':f'{year}-{month:02}-{i:02}','actual_mcm_d':310.} for i in range(1,day+1)]
            d=production.diagnostics(320.,310.,f'{year}-{month:02}',[r['date'] for r in daily])
            controls={'maintenance_impact_method':'Direct production loss','maintenance_direct_loss_mcm_d':5.}
            a=dated_scenario(d,daily,{},self.risk,controls)
            b=dated_scenario(d,daily,{},self.risk,controls,-2.)
            days=calendar.monthrange(year,month)[1]
            self.assertAlmostEqual(a['remaining_difference_mcm_d'],-10*day/days-5*(days-day)/days)
            self.assertEqual(a['scenario_outlook'],b['scenario_outlook'])
            self.assertEqual(a['central_outlook'],b['central_outlook'])
            self.assertAlmostEqual(b['unexplained_residual_mcm_d'],a['remaining_difference_mcm_d']+2)

    def test_headroom_draft_inputs_and_outcomes_roundtrip(self):
        with patch('norway.ui.st.session_state',{}):
            controls=ui.forecast_draft(self.bundle)
            controls.update(maintenance_impact_method='Capacity headroom',maintenance_headroom=self.headroom)
            before=ui.production_outlook(self.bundle)
            snapshot=copy.deepcopy(ui.maintenance_snapshot(self.bundle))
            saved={'registration_id':'snapshot','reporting_month':'2026-10','source_hashes':{'production':'abc'},'maintenance_scenario':snapshot}
            controls.update(maintenance_impact_method='No loss selected',maintenance_headroom=None)
            ui.use_maintenance_draft(self.bundle,saved)
            self.assertEqual(ui.production_outlook(self.bundle),before)
            self.assertEqual(controls['maintenance_headroom'],self.headroom)
            saved['maintenance_scenario']['controls']['maintenance_headroom']['normal_throughput_mcm_d']=200
            with self.assertRaises(ValueError): ui.use_maintenance_draft(self.bundle,saved)

    def test_native_direct_and_headroom_controls_update_reconciliation(self):
        script='''import streamlit as st
from norway import ui
bundle=%r
ui.maintenance_loss_control(bundle,detailed=True)
result=ui.production_outlook(bundle)
value=result['unexplained_residual_mcm_d']
st.metric('Residual',f"{value:+.2f}" if value is not None else 'Incomplete')
''' % self.bundle
        at=AppTest.from_string(script).run(timeout=30)
        method=next(x for x in at.selectbox if x.label=='Forecast additional maintenance: gas-impact method')
        method.select('Direct production loss').run(timeout=30)
        self.assertIsNone(at.number_input[0].value)
        at.number_input[0].set_value(5.).run(timeout=30)
        self.assertEqual(at.metric[0].value,f"{self.d['observed_discrepancy_mcm_d']-5.*12/31:+.2f}")
        next(x for x in at.selectbox if x.label=='Forecast additional maintenance: gas-impact method').select('Capacity headroom').run(timeout=30)
        for control in at.text_input:
            control.set_value('Illustrative asset' if control.label=='Asset / shared bottleneck' else 'Analyst inputs; routing included')
        values={'Effective capacity (mcm/d)':100.,'Normal operating throughput (mcm/d)':75.,
            'Restrictions already in MTD baseline (mcm/d)':20.,'Known remaining restrictions (mcm/d)':30.,
            'Unplanned envelope assigned to this asset (%)':100.}
        for control in at.number_input:
            control.set_value(values[control.label])
        next(x for x in at.button if x.label=='Use headroom inputs').click().run(timeout=30)
        self.assertFalse(list(at.exception))
        self.assertFalse(list(at.error))
        self.assertEqual(at.metric[0].value,f"{self.d['observed_discrepancy_mcm_d']-(5.+2.8741)*12/31:+.2f}")
