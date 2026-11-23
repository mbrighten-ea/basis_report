"""Evidence presentation and maintenance dimensions reuse the accepted engines."""
from copy import deepcopy
import json
import sqlite3
import unittest
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from norway.tests.test_maintenance_residual import dated_scenario, flat_calendar
from norway import candidates, field_evidence, field_scenarios, forecast, maintenance_forecast, observation_quality, production, production_page, total_maintenance, ui
from norway.tests.test_candidates import fixture
from norway.tests.test_total_maintenance import fixture as capacity_fixture
from norway.workbooks import DEFAULT_STATE, opened


OCTOBER_RUN='c5ce3eb2-1b74-4745-8f75-39c51ea34f45'


def evaluate(f,residual=4.):
    options=field_scenarios.catalogue(candidates.generate(f[0],100,f[2],f[1],f[3],{'difference_from_workbook_mcm_d':residual}))
    return f[1][0],options[f[1][0]['column']]['field_evaluations'][0]




class MaintenanceUnitsTests(unittest.TestCase):
    def calculate(self,month='2026-10',day=26,capacity=1.2,override=None):
        daily=[{'date':month+f'-{day_number:02}','actual_mcm_d':330.} for day_number in range(1,day+1)]
        d=production.diagnostics(320.,330.,month,[row['date'] for row in daily])
        controls={'maintenance_impact_method':'Effective loss share','maintenance_loss_share_pct':50.}
        if not d['remaining_days']:
            controls=forecast.standard_maintenance({},d,{'supported':True,'central_remaining_mcm_d':capacity})['controls']
        if override is not None:
            controls['maintenance_total_loss_override_mcm_d']=override
        risk={'supported':True,'central_remaining_mcm_d':capacity}
        return d,daily,dated_scenario(d,daily,{},risk,controls)

    def test_rate_volume_month_denominators_and_waterfall(self):
        for month,day in (('2026-10',26),('2026-10',25),('2026-11',26),('2028-02',24),('2026-10',31)):
            with self.subTest(month=month,day=day):
                d,daily,result=self.calculate(month,day)
                rates=result['maintenance_impact_summary']
                self.assertAlmostEqual(rates['total_lost_volume_mcm'],.6*d['remaining_days'])
                self.assertAlmostEqual(rates['full_month_production_effect_mcm_d'],-.6*d['remaining_days']/d['days_in_month'])
                self.assertAlmostEqual(result['maintenance_full_month_change_mcm_d'],rates['full_month_production_effect_mcm_d'])
                self.assertAlmostEqual(result['scenario_outlook']['expected_month_end_mcm_d'],
                    320.+10.*d['elapsed_days']/d['days_in_month']+rates['full_month_production_effect_mcm_d'])
                if d['remaining_days']:
                    self.assertAlmostEqual(rates['net_remaining_production_loss_mcm_d'],.6)
                    self.assertNotIn(d['data_as_of'],result['scenario_outlook']['inputs']['remaining_dates'])
                else:
                    self.assertEqual(rates['total_lost_volume_mcm'],0.)
                fig=ui.bridge_chart(result)
                if d['remaining_days']:self.assertIn('Full-month',fig.layout.yaxis.title.text)
        d,_,result=self.calculate()
        text=ui.maintenance_reconciliation_text(result['maintenance_impact_summary'])
        self.assertIn('5 remaining days',text)
        self.assertIn('3.00 mcm total',text)
        self.assertIn('-0.10 mcm/d full-month',text)

    def test_zero_and_manual_override_keep_units_and_other_losses_separate(self):
        _,_,zero=self.calculate(capacity=0.)
        self.assertEqual(zero['maintenance_impact_summary']['total_lost_volume_mcm'],0.)
        d,daily,result=self.calculate(override=1.07)
        self.assertAlmostEqual(result['maintenance_impact_summary']['total_lost_volume_mcm'],1.07*5)
        other=dated_scenario(d,daily,{}, {'supported':True,'central_remaining_mcm_d':1.2},
            {'maintenance_total_loss_override_mcm_d':1.07,'additional_loss_mcm_d':2.})
        for key in ('daily_production_loss_mcm_d','total_lost_volume_mcm','remaining_days_mean_loss_mcm_d','full_month_production_effect_mcm_d'):
            self.assertEqual(other['maintenance_impact_summary'][key],result['maintenance_impact_summary'][key])
        self.assertAlmostEqual(other['maintenance_impact_summary']['forecast_remaining_production_mcm_d'],
            result['maintenance_impact_summary']['forecast_remaining_production_mcm_d']-2.)
        self.assertAlmostEqual(other['manual_full_month_change_mcm_d'],-2.*5/31)

    def test_date_policy_unverified_and_missing_days_remain_explicit(self):
        d,daily,result=self.calculate()
        bundle={'production':{'diagnostics':d,'daily_comparison':daily}}
        self.assertEqual(observation_quality.summary(bundle)['status'],'Unverified')
        note=ui.production_period_note(bundle)
        self.assertIn('through 26 Oct',note)
        self.assertIn('27 Oct–31 Oct',note)
        self.assertNotIn('unverified',note.lower())
        self.assertEqual(result['scenario_outlook']['confirmed_volume_mcm'],330.*26)
        incomplete=daily[1:]
        missing=dated_scenario(d,incomplete,{}, {'supported':True,'central_remaining_mcm_d':1.2},
            {'maintenance_impact_method':'Effective loss share','maintenance_loss_share_pct':50.})
        self.assertFalse(missing['complete'])
        self.assertIsNone(missing['scenario_outlook']['expected_month_end_mcm_d'])

    def test_later_maintenance_capture_does_not_shift_production_forecast_window(self):
        evidence,d,net,risk=capacity_fixture(day=25,known=25.)
        evidence['effective_as_of']='2026-10-26'
        evidence['remaining_scheduled_mean_mcm_d']=25.
        evidence['daily_unavailability'][25]['unavailability_mcm_d']=100.
        evidence.update(historical_additions={'summary_supported':False},events={'data':None})
        accounting=total_maintenance.reconcile(evidence,d,net,risk)
        self.assertEqual(accounting['announced_future_exposure_mcm'],225.)
        self.assertEqual(accounting['announced_remaining_mean_mcm_d'],37.5)
        self.assertNotEqual(accounting['announced_remaining_mean_mcm_d'],evidence['remaining_scheduled_mean_mcm_d'])
        chart=ui.maintenance_chart(evidence,d,historical_context=False)
        scheduled=next(trace for trace in chart.data if trace.name=='Known schedule')
        points={pd.Timestamp(day).strftime('%Y-%m-%d'):value for day,value in zip(scheduled.x,scheduled.y)}
        self.assertEqual(points['2026-10-26'],100.)
        self.assertTrue(pd.isna(points['2026-10-25']))

    def test_signed_net_capacity_revision_is_not_added_to_positive_risk(self):
        evidence,d,net,risk=capacity_fixture(day=26,known=25.,net=-2.,risk=1.2)
        accounting=total_maintenance.reconcile(evidence,d,net,risk)
        self.assertAlmostEqual(accounting['further_net_exposure_mcm'],-10.)
        self.assertAlmostEqual(accounting['expected_final_month_exposure_mcm'],26*30.+125.-10.)
        self.assertEqual(accounting['new_unplanned_envelope_exposure_mcm'],6.)

    def test_higher_case_total_reconciles_across_maintenance_and_downside_bars(self):
        d,daily,_=self.calculate()
        risk={'supported':True,'central_remaining_mcm_d':1.2,'empirical_10_90_remaining_mcm_d':[.6,2.4]}
        result=dated_scenario(d,daily,{},risk,{'maintenance_impact_method':'Effective loss share',
            'maintenance_loss_share_pct':50.,'maintenance_capacity_case':'Higher'})
        effect=result['maintenance_full_month_change_mcm_d']+result['prudential_full_month_change_mcm_d']
        self.assertAlmostEqual(result['maintenance_impact_summary']['full_month_production_effect_mcm_d'],effect)
        self.assertAlmostEqual(result['maintenance_impact_summary']['total_lost_volume_mcm'],6.)
        self.assertAlmostEqual(result['maintenance_full_month_change_mcm_d'],-3./31)
        self.assertAlmostEqual(result['prudential_full_month_change_mcm_d'],-3./31)

    def test_recovery_is_named_as_recovery_instead_of_negative_lost_gas(self):
        rates={'remaining_days':5,'calendar_days':31,'total_lost_volume_mcm':-3.,'full_month_production_effect_mcm_d':3./31}
        text=ui.maintenance_reconciliation_text(rates)
        self.assertIn('3.00 mcm total estimated gas recovery',text)
        self.assertIn('+0.10 mcm/d full-month',text)

    def test_override_widget_reset_and_saved_units_match_the_rate_definition(self):
        app=AppTest.from_string('''
import streamlit as st
from norway import ui
from norway.tests.test_daily_maintenance import DailyMaintenanceTests
f=DailyMaintenanceTests(); f.setUp()
ui.maintenance_impact_control(f.bundle)
snapshot=ui.maintenance_snapshot(f.bundle)
st.session_state['snapshot']=snapshot
st.caption(ui.maintenance_reconciliation_text(snapshot['production_rates']))
''').run(timeout=30)
        self.assertFalse(app.exception,list(app.exception))
        before=app.session_state['snapshot']['production_rates']['total_lost_volume_mcm']
        control=next(control for control in app.number_input if 'Expected production loss' in control.label)
        self.assertIn('mcm/d over remaining days',control.label)
        control.set_value(1.07).run(timeout=30)
        self.assertFalse(app.exception,list(app.exception))
        saved=app.session_state['snapshot']
        self.assertEqual(saved['controls']['maintenance_total_loss_override_mcm_d'],1.07)
        self.assertIsNone(saved['production_outlook']['expected_month_end_mcm_d'])
        self.assertIn('Legacy operating/combined overrides',saved['production_outlook']['status'])
        self.assertAlmostEqual(saved['production_rates']['total_lost_volume_mcm'],before)
        self.assertIn('mcm/d over remaining days',saved['unit_conventions']['maintenance_total_loss_override_mcm_d'])
        next(button for button in app.button if button.label=='Reset to automatic').click().run(timeout=30)
        self.assertIsNone(app.session_state['snapshot']['controls']['maintenance_total_loss_override_mcm_d'])
        self.assertAlmostEqual(app.session_state['snapshot']['production_rates']['total_lost_volume_mcm'],before)


class SavedOctoberAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path=DEFAULT_STATE/'.state/review.sqlite'
        if not path.is_file():
            raise unittest.SkipTest('Private October audit snapshot unavailable')
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
            row=db.execute('SELECT payload FROM runs WHERE id=?',(OCTOBER_RUN,)).fetchone()
        if not row:
            raise unittest.SkipTest('Pinned 26 October audit snapshot unavailable')
        cls.bundle=json.loads(row[0])
        d=cls.bundle['production']['diagnostics']
        with patch('norway.sources.connection',side_effect=AssertionError('Audit must be offline')):
            cls.estimate=maintenance_forecast.assessment(cls.bundle['maintenance'],d)
            cls.inputs=cls.bundle['production'].get('operating_assumptions',cls.bundle['production']['conditional_forecast']['inputs']['assumptions'])
            cls.standard=forecast.standard_maintenance(cls.bundle['maintenance'],d,cls.estimate['new_unplanned'],operating_assumptions=cls.inputs)
            cls.bridge=forecast.practical_reconciliation(d,cls.bundle['production']['daily_comparison'],cls.inputs,
                cls.estimate['new_unplanned'],cls.standard['controls'],site_impact=cls.bundle['maintenance'].get('site_impact'))
            with opened(DEFAULT_STATE,cls.bundle['registration_id']) as (_,cls.books):
                cls.options=field_scenarios.screen(cls.bundle,cls.books,cls.bridge['scenario_outlook'])

    def test_actual_october_rates_volumes_and_boundaries(self):
        d=self.bundle['production']['diagnostics']
        rates=self.bridge['maintenance_impact_summary']
        self.assertEqual((d['elapsed_days'],d['remaining_days'],d['days_in_month']),(26,5,31))
        self.assertAlmostEqual(self.estimate['new_unplanned']['central_remaining_mcm_d'],1.204)
        self.assertAlmostEqual(self.estimate['monthly_reconciliation']['new_unplanned_envelope_exposure_mcm'],6.02)
        self.assertEqual(self.standard['controls']['maintenance_loss_share_pct'],50.)
        self.assertAlmostEqual(rates['total_lost_volume_mcm'],3.01)
        self.assertAlmostEqual(rates['net_remaining_production_loss_mcm_d'],.602)
        self.assertAlmostEqual(rates['full_month_production_effect_mcm_d'],-3.01/31)
        self.assertAlmostEqual(self.bridge['observed_mtd_discrepancy_mcm_d'],.3187914534381662)
        self.assertIsNone(self.bridge['remaining_difference_mcm_d'])
        self.assertEqual(self.bridge['scenario_outlook']['inputs']['remaining_dates'],[f'2026-10-{day}' for day in range(27,32)])
        self.assertEqual(self.bridge['scenario_outlook']['confirmed_volume_mcm'],8534.61)
        self.assertEqual(observation_quality.summary(self.bundle)['status'],'Unverified')


    def test_controlled_field_revision_keeps_waterfall_monthly_signs_and_precision(self):
        field=next(field for field in self.bundle['production']['field_registry'] if field['column']=='GK')
        # Explicit review scenario, not an assertion about unsaved browser edits.
        choice={'GK':{'include':True,'forecast':field['cached_mcm_d']+.23}}
        simulation=field_scenarios.simulate_choices(self.bundle,self.books,choice,field_scenarios.catalogue(self.options))
        result=forecast.practical_reconciliation(self.bundle['production']['diagnostics'],
            self.bundle['production']['daily_comparison'],self.inputs,self.estimate['new_unplanned'],
            self.standard['controls'],field_revision_mcm_d=simulation['gassco_change_mcm_d'],
            site_impact=self.bundle['maintenance'].get('site_impact'))
        self.assertAlmostEqual(simulation['gassco_change_mcm_d'],.23,places=10)
        self.assertIsNone(result['unexplained_residual_mcm_d'])
        fig=ui.bridge_chart(result)
        self.assertIsNone(fig)

    def test_compact_capacity_summary_retains_units_and_volume_reconciliation(self):
        app=AppTest.from_string('from norway.production_page import maintenance\nfrom norway import ui\n_,bundle,_=ui.context()\nmaintenance(bundle,ui.forecast_draft(bundle))')
        with patch('norway.ui.context',return_value=(DEFAULT_STATE,self.bundle,self.books)),patch('norway.sources.connection',side_effect=AssertionError('No UI request')):
            app.run(timeout=90)
        self.assertFalse(app.exception,list(app.exception))
        self.assertFalse(app.metric)
        self.assertIn('Known 25 · additional unplanned 1.2 mcm/d.',app.markdown[0].proto.help)
        self.assertFalse(any('Other required dated inputs remain unavailable' in c.value for c in app.caption))
        self.assertIn('Remaining-day unavailable capacity, not gas loss',app.markdown[0].proto.help)
        self.assertFalse(app.caption)
        rates=self.bridge['maintenance_impact_summary']
        self.assertAlmostEqual(rates['net_remaining_production_loss_mcm_d']*5,rates['total_lost_volume_mcm'])
        self.assertAlmostEqual(-rates['total_lost_volume_mcm']/31,rates['full_month_production_effect_mcm_d'])


if __name__=='__main__':
    unittest.main()
