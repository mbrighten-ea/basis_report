"""Daily gas-loss units, single weighting, shared state and explicit overrides."""
import calendar
import copy
import unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from norway.tests.test_maintenance_residual import dated_scenario, flat_calendar
from norway import forecast,production,ui
from norway.tests.test_workflow_visuals import WorkflowVisualTests


class DailyMaintenanceTests(unittest.TestCase):
    def setUp(self):
        fixture=WorkflowVisualTests(); fixture.setUp()
        self.bundle=fixture.bundle
        self.daily=[{'date':f'2026-10-{i:02}','actual_mcm_d':330.12863636363636} for i in range(1,23)]
        self.d=production.diagnostics(326.379112089087,330.12863636363636,'2026-10',[r['date'] for r in self.daily])
        self.risk={'supported':True,'central_remaining_mcm_d':1.0711111111111111}
        self.controls=forecast.standard_maintenance({},self.d,self.risk)['controls']

    def calc(self,controls=None,site=None,fields=0.,inputs=None):
        return dated_scenario(self.d,self.daily,inputs or {},self.risk,controls or self.controls,fields,site)

    def test_october22_standard_and_daily_override(self):
        auto=self.calc(); rates=auto['maintenance_impact_summary']
        self.assertEqual(rates['remaining_days'],9)
        self.assertAlmostEqual(rates['net_remaining_production_loss_mcm_d'],.5355555555555556)
        self.assertAlmostEqual(rates['total_lost_volume_mcm'],4.82)
        self.assertAlmostEqual(rates['full_month_production_effect_mcm_d'],-4.82/31)
        override=self.calc({**self.controls,'maintenance_total_loss_override_mcm_d':1.07})
        rate=override['maintenance_impact_summary']
        self.assertAlmostEqual(rate['total_lost_volume_mcm'],9.63)
        self.assertAlmostEqual(rate['full_month_production_effect_mcm_d'],-9.63/31)
        self.assertAlmostEqual(rate['forecast_remaining_production_mcm_d'],self.d['forecast_mcm_d']-1.07)
        self.assertIsNone(override['scenario_outlook']['expected_month_end_mcm_d'])
        self.assertEqual(f"{override['required_remaining_rate_mcm_d']:.2f}",'317.21')
        self.assertEqual(override['required_remaining_rate_mcm_d'],auto['required_remaining_rate_mcm_d'])
        self.assertAlmostEqual(override['quantified_subtotal_outlook_mcm_d']*31,
            sum(r['actual_mcm_d'] for r in self.daily)+(self.d['forecast_mcm_d']-1.07)*9)
        self.assertAlmostEqual(override['quantified_subtotal_mcm_d'],self.d['observed_discrepancy_mcm_d']*22/31-9.63/31)
        simulated=self.calc({**self.controls,'maintenance_total_loss_override_mcm_d':1.07},fields=2.)
        self.assertEqual(simulated['scenario_outlook'],override['scenario_outlook'])
        self.assertIsNone(simulated['unexplained_residual_mcm_d'])

    def test_variable_known_profile_and_recoveries_are_not_flattened_or_counted_twice(self):
        dates=[r['date'] for r in self.calc()['scenario_outlook']['remaining_daily_production']]
        for values in ([0,1,2,3,4,5,6,7,8],[-2,-2,-2,0,0,1,1,1,1],[0]*9):
            with self.subTest(values=values):
                site={'known_incremental_daily_loss_mcm_d':dict(zip(dates,values)),'complete':True}
                result=self.calc(site=site)
                rates=result['maintenance_impact_summary']
                expected=[v+self.risk['central_remaining_mcm_d']*.5 for v in values]
                for actual,want in zip(rates['daily_production_loss_mcm_d'].values(),expected): self.assertAlmostEqual(actual,want)
                self.assertAlmostEqual(rates['total_lost_volume_mcm'],sum(expected))
                self.assertAlmostEqual(result['remaining_difference_mcm_d'],self.d['observed_discrepancy_mcm_d']*22/31-sum(expected)/31)
                self.assertAlmostEqual(result['maintenance_full_month_change_mcm_d'],rates['full_month_production_effect_mcm_d'])
                # Primary total override replaces the full known/unplanned package.
                replaced=self.calc({**self.controls,'maintenance_total_loss_override_mcm_d':1.07},site=site)
                self.assertAlmostEqual(replaced['maintenance_impact_summary']['total_lost_volume_mcm'],9.63)
        # Custom net baseline must explicitly reconcile known impact before applying it.
        base={'remaining_net_rate_mcm_d':320.,'basis':'Synthetic already-net forward operating baseline'}
        custom=self.calc(site=site,inputs=base)
        self.assertFalse(custom['complete'])
        self.assertIsNone(custom['remaining_difference_mcm_d'])
        self.assertEqual(custom['scenario_outlook']['remaining_daily_production'],self.calc(inputs=base)['scenario_outlook']['remaining_daily_production'])

    def test_daily_override_replaces_unusable_legacy_method(self):
        controls={'maintenance_total_loss_override_mcm_d':1.07,'maintenance_impact_method':'Capacity headroom',
            'maintenance_headroom':None,'maintenance_capacity_case':'Higher'}
        r=dated_scenario(self.d,self.daily,{}, {'supported':False},controls)
        self.assertAlmostEqual(r['maintenance_impact_summary']['total_lost_volume_mcm'],9.63)

    def test_other_operating_losses_are_separate_and_missing_evidence_is_not_zero(self):
        result=self.calc({**self.controls,'additional_loss_mcm_d':2.})
        self.assertAlmostEqual(result['maintenance_impact_summary']['total_lost_volume_mcm'],4.82)
        self.assertAlmostEqual(result['scenario_outlook']['expected_remaining_days_mcm_d'],self.d['forecast_mcm_d']-2.-.5355555555555556)
        self.assertFalse(result['maintenance_impact_summary']['known_site_coverage_complete'])
        fig=ui.bridge_chart(result)
        labels=list(fig.layout.xaxis.ticktext)
        self.assertIn('Unplanned<br>maintenance',labels)
        self.assertIn('4.820 mcm lost volume',fig.data[0].customdata[labels.index('Unplanned<br>maintenance')])

    def test_calendar_cutoffs_month_end_and_incomplete_actuals(self):
        for month in ('2026-01','2026-07','2026-10','2026-12'):
            for day in (2,15,22,calendar.monthrange(int(month[:4]),int(month[5:]))[1]):
                daily=[{'date':month+f'-{i:02}','actual_mcm_d':330.} for i in range(1,day+1)]
                d=production.diagnostics(320.,330.,month,[r['date'] for r in daily])
                r=dated_scenario(d,daily,{},self.risk,{'maintenance_total_loss_override_mcm_d':1.07})
                self.assertAlmostEqual(r['maintenance_impact_summary']['total_lost_volume_mcm'],1.07*d['remaining_days'])
                if d['remaining_days']:
                    self.assertIsNone(r['scenario_outlook']['expected_month_end_mcm_d'])
                    self.assertAlmostEqual(r['quantified_subtotal_outlook_mcm_d'],320.+10.*day/d['days_in_month']-1.07*d['remaining_days']/d['days_in_month'])
                else:self.assertAlmostEqual(r['scenario_outlook']['expected_month_end_mcm_d'],330.)
                if not d['remaining_days']:
                    self.assertIsNone(r['required_remaining_rate_mcm_d'])
                    self.assertIsNone(r['maintenance_impact_summary']['forecast_remaining_production_mcm_d'])
        incomplete=self.daily[1:]
        r=dated_scenario(self.d,incomplete,{},self.risk,self.controls)
        self.assertIsNone(r['scenario_outlook']['expected_month_end_mcm_d'])
        self.assertFalse(r['complete'])

    def test_override_save_restore_reset_and_date_scope(self):
        with patch('norway.ui.st.session_state',{}) as state:
            controls=ui.forecast_draft(self.bundle)
            state['override']=1.07; ui.maintenance_override_changed(self.bundle,'override')
            self.assertEqual(controls['maintenance_total_loss_override_mcm_d'],1.07)
            snapshot=ui.maintenance_snapshot(self.bundle); expected=ui.production_outlook(self.bundle)
            proposal={'registration_id':'snapshot','reporting_month':'2026-10','source_hashes':{'production':'abc'},'maintenance_scenario':snapshot}
            other=copy.deepcopy(self.bundle); other['requested_as_of']='2026-10-15'
            self.assertIsNone(ui.forecast_draft(other)['maintenance_total_loss_override_mcm_d'])
            self.assertEqual(ui.production_outlook(self.bundle),expected)
            ui.reset_maintenance_standard(self.bundle)
            self.assertIsNone(controls['maintenance_total_loss_override_mcm_d'])
            ui.use_maintenance_draft(self.bundle,proposal)
            self.assertEqual(ui.production_outlook(self.bundle),expected)
            reopened=copy.deepcopy(self.bundle); reopened['maintenance']['selected_scenario']=snapshot
            reopened['production']['conditional_forecast']=expected['scenario_outlook']
        with patch('norway.ui.st.session_state',{}):
            self.assertEqual(ui.production_outlook(reopened)['scenario_outlook'],expected['scenario_outlook'])

    def test_simple_override_widget_and_reset(self):
        app=AppTest.from_string('''
import streamlit as st
from norway import ui
from norway.tests.test_workflow_visuals import WorkflowVisualTests
f=WorkflowVisualTests(); f.setUp()
ui.maintenance_impact_control(f.bundle)
value=ui.production_outlook(f.bundle)['scenario_outlook']['expected_remaining_days_mcm_d']
st.metric('Forecast remaining',value if value is not None else 'Incompatible legacy override')
''').run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.number_input),1)
        app.number_input[0].set_value(1.07).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.metric[0].value,'Incompatible legacy override')
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertIsNone(app.number_input[0].value)
